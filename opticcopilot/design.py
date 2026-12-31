"""按镜头数据表的面号（从 1 开始）优化和抽样，始终保留原始设计。"""

import math
import operator
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.optimize import brentq, differential_evolution, least_squares, minimize

from .asphere_limits import SHAPE_METRICS, shape_value
from .assembly import (
    BoreFields,
    axial_envelope,
    bore_clearance,
    check_blank,
    glass_surfaces,
    minimum_thickness,
    spacer_capacity,
)
from .dls import damped_least_squares
from .imaging import normalized_field_xy, optic, polychromatic, shared_aperture, trace
from .jobs import preview_lens, progress
from .materials_catalog import C_LINE, D_LINE, F_LINE
from .model import (
    Glass,
    Lens,
    Model,
    Positive,
    SurfaceParameter,
    element_power_terms,
    field_identity,
    glass_indices,
    _rotation_x,
    _rotation_y,
    minimum_gap,
    optical_elements,
    require_coaxial,
    require_transmissive,
)
from .orthogonal import orthogonal_descent
from .pupil import PupilSampling, working_field
from .zernike import ZernikeSettings


QParameter = Literal["q0", "q1", "q2", "q3", "q4", "q5", "q6", "q7"]


class Parameter(Model):
    surface: int = Field(ge=1)
    parameter: SurfaceParameter | QParameter | Literal["radius_x", "a2", "a12", "a14"]

    def read(self, lens):
        if self.surface > len(lens.surfaces):
            raise ValueError("面号超出当前设计。")
        if lens.is_solved(self.surface, self.parameter):
            raise ValueError(f"S{self.surface}.{self.parameter} 由求解控制，请改动源参数或解除求解。")
        s = lens.surfaces[self.surface - 1]
        if (self.parameter.startswith("q") and not s.is_q
                or s.is_q and self.parameter.startswith("a") and self.parameter[1:].isdigit()):
            raise ValueError(f"S{self.surface}.{self.parameter} 与当前面型不匹配。")
        if self.parameter in ("radius_x", "a2", "a12", "a14") and not s.is_toroidal:
            raise ValueError(f"S{self.surface}.{self.parameter} 仅适用于柱面或环曲面。")
        if s.is_toroidal and self.parameter in ("a3", "a5", "a7", "a9"):
            raise ValueError(f"S{self.surface} 环曲面不含奇次系数。")
        v = getattr(s, self.parameter)
        if v is None:
            raise ValueError("平面没有有限曲率半径。")
        return v


class Variable(Parameter):
    lower: float
    upper: float


class Offset(Parameter):
    parameter: SurfaceParameter
    delta: float = Field(description="相对基准的增量，拾取时为附加偏移")
    group_end: int | None = Field(default=None, ge=2, description="刚性镜组末面，surface 为首面，正向移向像方")
    lower: float | None = None
    upper: float | None = None
    pickup: str | None = Field(default=None, min_length=1, max_length=60, description="拾取另一结构相同参数或镜组的增量")
    factor: float = 1

    @property
    def key(self):
        return self.surface, self.parameter, self.group_end

    @model_validator(mode="after")
    def check_offset(self):
        if self.group_end is not None and (self.parameter != "gap" or not 2 <= self.surface <= self.group_end):
            raise ValueError("镜组平移须选择间隔，首面从 S2 起，末面不早于首面。")
        if (self.lower is None) != (self.upper is None):
            raise ValueError("独立增量变量须同时指定上下界。")
        if self.lower is not None:
            if self.pickup is not None:
                raise ValueError("跨结构拾取的增量不能再设为独立变量。")
            if self.lower >= self.upper or not self.lower <= self.delta <= self.upper:
                raise ValueError(f"S{self.surface} 增量初值须在有效上下界内。")
        if self.pickup is None and self.factor != 1:
            raise ValueError("倍率只适用于跨结构拾取。")
        return self


class Configuration(Model):
    name: str = Field(min_length=1, max_length=60, pattern=r"\S")
    weight: Positive = 1
    object_distance_mm: float | None = Field(default=None, ge=0, description="空白继承，0 表示无穷远")
    aperture: Positive | None = None
    temperature_c: float | None = Field(default=None, gt=-273.15)
    pressure_atm: float | None = Field(default=None, ge=0)
    expansion_ppm_k: float = 0
    efl_mm: float | None = None
    efl_tolerance_mm: Positive | None = None
    max_rms_um: Positive | None = None
    max_distortion_pct: Positive | None = None
    min_ray_fraction: float | None = Field(default=None, gt=0, le=1)
    min_mtf: float | None = Field(default=None, ge=0, le=1)
    frequency_lp_mm: Positive | None = None
    offsets: list[Offset] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def check(self):
        if (self.efl_mm is None) != (self.efl_tolerance_mm is None):
            raise ValueError("单独设定结构焦距时，须同时给出容差。")
        if self.temperature_c is None and (self.expansion_ppm_k or self.pressure_atm is not None):
            raise ValueError("温压与热膨胀工况需要明确指定温度。")
        if (self.min_mtf is None) != (self.frequency_lp_mm is None):
            raise ValueError(f"结构 {self.name} 的 MTF 下限与频率须成对填写。")
        if len({p.key for p in self.offsets}) != len(self.offsets):
            raise ValueError(f"结构 {self.name} 内同一参数或镜组只能设置一个增量。")
        groups = sorted((o.surface, o.group_end) for o in self.offsets if o.group_end is not None)
        for (_, last), (first, _) in zip(groups, groups[1:]):
            if first <= last:
                raise ValueError(f"结构 {self.name} 的平移镜组重叠。")
        for o in self.offsets:
            if o.group_end is None and o.parameter == "gap" and any(a-1 <= o.surface <= b for a, b in groups):
                raise ValueError(f"结构 {self.name} 的 S{o.surface} 间隔与镜组平移冲突。")
        return self

    def local_limits(self, limits):
        fields = ("efl_mm", "efl_tolerance_mm", "max_rms_um", "max_distortion_pct",
                  "min_ray_fraction", "min_mtf", "frequency_lp_mm")
        return limits.model_copy(update={k: getattr(self, k) for k in fields if getattr(self, k) is not None})

    def build(self, lens):
        data = lens.model_dump()
        scale = 1.0
        if self.object_distance_mm is not None:
            data["object_distance_mm"] = self.object_distance_mm or None
        if self.aperture is not None:
            if lens.aperture_type == "float_by_stop_size":
                raise ValueError("随光阑浮动时请设置光阑面的 clear 增量。")
            data["epd" if lens.aperture_type == "EPD" else "aperture_value"] = self.aperture
        # 相邻镜组共享的空气间隔取两个位移之差，合并后才判定间隔是否有效。
        motion = {}
        for offset in self.offsets:
            if offset.pickup is not None:
                raise ValueError("请先在完整结构表中解析跨结构拾取。")
            if offset.group_end is not None:
                for face, sign in ((offset.surface-1, 1), (offset.group_end, -1)):
                    Parameter(surface=face, parameter="gap").read(lens)
                    if any(lens.surfaces[face-1].index(i) != 1 for i in range(len(lens.wavelengths))):
                        raise ValueError(f"S{face} 后不是空气，不能作为平移镜组的分界。")
                    motion[face] = motion.get(face, 0.0) + sign*offset.delta
                continue
            start = offset.read(lens)
            value = start + offset.delta
            if offset.parameter == "radius" and start*value <= 0:
                raise ValueError(f"面 {offset.surface} 的曲率半径增量跨越零。")
            data["surfaces"][offset.surface-1][offset.parameter] = value
        for face, delta in motion.items():
            data["surfaces"][face-1]["gap"] += delta
            if data["surfaces"][face-1]["gap"] <= 0:
                raise ValueError(f"镜组移动后 S{face} 的空气间隔非正。")
        if self.temperature_c is not None:
            reference = lens.environment.temperature_c if lens.environment else 20
            pressure = lens.environment.pressure_atm if lens.environment else 1
            data["environment"] = dict(temperature_c=self.temperature_c,
                                       pressure_atm=pressure if self.pressure_atm is None else self.pressure_atm)
            # 各向同性相似缩放满足 z_new(r) = scale * z_old(r/scale)。
            scale = 1 + (self.temperature_c-reference)*self.expansion_ppm_k*1e-6
            if not math.isfinite(scale) or scale <= 0:
                raise ValueError("热膨胀比例必须为有限正数。")
            # 增量与目标尺寸和镜头一同缩放，避免重新求解时恢复室温尺寸。
            for rule in data["solves"]:
                if rule["kind"] == "pickup":
                    key = rule["parameter"]
                    if key in ("gap", "clear", "radius"):
                        rule["offset"] *= scale
                    elif key.startswith("a"):
                        rule["offset"] *= scale**(1-int(key[1:]))
                elif rule["kind"] in ("edge", "length"):
                    rule["target_mm"] *= scale
                    if rule.get("height_mm") is not None:
                        rule["height_mm"] *= scale
            for surface in data["surfaces"]:
                if surface["surface_type"] in ("qcon", "qbfs"):
                    surface["norm_radius"] *= scale
                    for n in range(8):
                        surface[f"q{n}"] *= scale
                for key in ("gap", "clear", "mech", "radius", "radius_x"):
                    if surface[key] is not None:
                        surface[key] *= scale
                for region in surface["apertures"]:
                    for key, value in region.items():
                        if key == "vertices_mm":
                            region[key] = [(x*scale, y*scale) for x, y in value]
                        elif key.endswith("_mm"):
                            region[key] *= scale
                for order in (*range(2, 11), 12, 14):
                    surface[f"a{order}"] *= scale**(1-order)
        result = Lens.model_validate(data)
        for o in self.offsets:
            if o.group_end is not None:
                for j in range(o.surface-1, o.group_end-1):
                    if not math.isclose(result.surfaces[j].gap, lens.surfaces[j].gap*scale, abs_tol=1e-10):
                        raise ValueError(f"S{j+1} 间隔求解改变了镜组内部间距。")
        return result


def resolved_configurations(configs):
    """按单个增量解析跨结构依赖，保留用户录入顺序，不修改原方案。"""
    from graphlib import CycleError, TopologicalSorter

    names = [c.name.strip() for c in configs]
    if "基准" in names or len(set(names)) != len(names):
        raise ValueError("各结构名称必须唯一，基准为保留名。")
    rows = {(c.name.strip(), o.key): o for c in configs for o in c.offsets}
    graph = TopologicalSorter()
    for key, row in rows.items():
        if row.pickup is None:
            graph.add(key)
            continue
        source = (row.pickup.strip(), row.key)
        if source not in rows:
            raise ValueError(f"结构 {key[0]} 在 {row.pickup} 找不到 S{row.surface} 对应的参数增量或镜组。")
        graph.add(key, source)
    try:
        for key in graph.static_order():
            row = rows[key]
            if row.pickup is not None:
                delta = row.delta + row.factor*rows[row.pickup.strip(), row.key].delta
                if not math.isfinite(delta):
                    raise ValueError(f"结构 {key[0]} 的拾取增量非有限值。")
                rows[key] = row.model_copy(update=dict(delta=delta, pickup=None, factor=1))
    except CycleError as exc:
        raise ValueError("跨结构拾取循环依赖，" + " → ".join(k[0] for k in exc.args[1])) from exc
    return [c.model_copy(update={"offsets": [rows[c.name.strip(), o.key] for o in c.offsets]}) for c in configs]


DECENTER_TILT_PARAMS = ("decenter_x_mm", "decenter_y_mm", "tilt_x_deg", "tilt_y_deg", "tilt_z_deg")
WEDGE_PARAMS = ("wedge_x_mm", "wedge_y_mm")
ELEMENT_DECENTER_TILT_PARAMS = (
    "element_decenter_x_mm", "element_decenter_y_mm",
    "element_tilt_x_deg", "element_tilt_y_deg",
)
SURFACE_FIGURE_PARAMS = ("irregularity_fringes", "zernike_mm")
MELT_PARAMS = ("index_nd", "abbe_vd_pct")
NON_COAXIAL_TOL_PARAMS = DECENTER_TILT_PARAMS + WEDGE_PARAMS + ELEMENT_DECENTER_TILT_PARAMS + SURFACE_FIGURE_PARAMS
# ISO 10110-5 / Zemax TIRR 默认测试波长 546.07 nm（e 线），1 光圈 = λ/2 表面矢高 PV
TIRR_REF_WAVELENGTH_MM = 0.00054607

ToleranceParameter = (
    SurfaceParameter | QParameter
    | Literal[
        "radius_x", "a2", "a12", "a14",
        "decenter_x_mm", "decenter_y_mm", "tilt_x_deg", "tilt_y_deg", "tilt_z_deg",
        "wedge_x_mm", "wedge_y_mm",
        "element_decenter_x_mm", "element_decenter_y_mm", "element_tilt_x_deg", "element_tilt_y_deg",
        "irregularity_fringes", "zernike_mm",
        "index_nd", "abbe_vd_pct",
    ]
)
CompensatorParameter = (
    SurfaceParameter | QParameter
    | Literal["radius_x", "a2", "a12", "a14", "decenter_x_mm", "decenter_y_mm", "tilt_x_deg", "tilt_y_deg", "tilt_z_deg"]
)


class Deviation(Parameter):
    parameter: ToleranceParameter
    sigma: Positive
    distribution: Literal["normal", "uniform", "triangular"] = "normal"
    group: int = Field(default=0, ge=-1000, le=1000, description="0 独立，相同绝对组号共用一次抽样，负号反向")
    bias: float = 0
    end_surface: int | None = Field(default=None, ge=1, description="元件/镜组刚体公差末面（含），留空自动按所属透镜元件识别")
    zernike_j: int | None = Field(default=None, ge=1, le=37, description="Fringe Zernike 项号 j（1–37，仅用于 zernike_mm 扰动）")

    @model_validator(mode="after")
    def check_deviation(self):
        if self.end_surface is not None:
            if self.parameter not in ELEMENT_DECENTER_TILT_PARAMS:
                raise ValueError("仅元件/镜组偏心倾斜公差（element_*）可指定末面 end_surface。")
            if self.end_surface < self.surface:
                raise ValueError("元件/镜组公差末面 end_surface 不能早于首面 surface。")
        if self.parameter == "zernike_mm" and self.zernike_j is None:
            raise ValueError("zernike_mm 公差必须指定 Fringe Zernike 项号 zernike_j（1–37）。")
        if self.parameter != "zernike_mm" and self.zernike_j is not None:
            raise ValueError("仅 zernike_mm 公差可指定 zernike_j。")
        return self

    def element_range(self, lens) -> tuple[int, int]:
        if self.end_surface is not None:
            if self.end_surface > len(lens.surfaces):
                raise ValueError(f"元件/镜组末面 S{self.end_surface} 超出当前设计。")
            for k in range(self.surface - 1, self.end_surface):
                if lens.surfaces[k].is_coordinate_break:
                    raise ValueError(f"S{self.surface}–S{self.end_surface} 包含坐标断点 S{k + 1}，不能作为单一刚体元件组。")
            return (self.surface, self.end_surface)
        for elem in optical_elements(lens):
            if self.surface in elem["surfaces"]:
                return (elem["surfaces"][0], elem["surfaces"][-1])
        raise ValueError(f"S{self.surface} 不属于玻璃透镜元件，请指定元件面号或显式填写 end_surface。")

    def read(self, lens):
        if self.surface > len(lens.surfaces):
            raise ValueError("面号超出当前设计。")
        s = lens.surfaces[self.surface - 1]
        if s.is_coordinate_break:
            raise ValueError(f"S{self.surface} 为坐标断点，暂不支持作为公差扰动面。")
        if self.parameter in ELEMENT_DECENTER_TILT_PARAMS:
            self.element_range(lens)
            return 0.0
        if self.parameter in SURFACE_FIGURE_PARAMS:
            if s.clear is None or s.clear <= 0:
                raise ValueError(f"S{self.surface} 缺少有效净半口径，无法施加面形不规则度或 Zernike 扰动。")
            if s.is_toroidal or s.is_polynomial or s.is_q or any(s.asphere):
                raise ValueError(f"S{self.surface} 为非球面、环曲面或 XY 多项式面，面形不规则度/Zernike 扰动当前支持标准球面、圆锥面与 Zernike 面。")
            if s.is_zernike and s.zernike_type != "fringe":
                raise ValueError(f"S{self.surface} 为 {s.zernike_type} 排序 Zernike 面，不规则度/Fringe 扰动需使用 fringe 排序。")
            return 0.0
        if self.parameter in WEDGE_PARAMS:
            if s.clear is None or s.clear <= 0:
                raise ValueError(f"S{self.surface} 缺少有效净半口径，无法按跳动量换算楔形倾角。")
            return 0.0
        if self.parameter == "index_nd":
            if s.is_mirror or s.n is None or (isinstance(s.n, (int, float)) and s.n == 1):
                raise ValueError(f"S{self.surface} 后为空气或反射面，不能设置折射率熔炼误差 index_nd。")
            return 0.0
        if self.parameter == "abbe_vd_pct":
            if s.is_mirror or s.n is None or isinstance(s.n, (int, float)):
                raise ValueError(f"S{self.surface} 不是色散玻璃介质，不能设置阿贝数熔炼误差 abbe_vd_pct。")
            return 0.0
        if self.parameter in DECENTER_TILT_PARAMS:
            return float(getattr(s, self.parameter))
        return super().read(lens)


class FieldRmsLimit(Model):
    field_number: int | None = Field(default=None, ge=1, description="系统场号，从 1 开始")
    field_deg: float | None = Field(default=None, description="兼容旧方案，仅限视场表中唯一的 Y 值")
    max_rms_um: Positive

    @model_validator(mode="after")
    def check_field(self):
        if (self.field_number is None) == (self.field_deg is None):
            raise ValueError("逐场 RMS 上限需指定一个系统场号或唯一的视场 Y 值。")
        return self


def field_label(field):
    x, y = (str(field[k]).removesuffix(".0") for k in ("field_x", "field_deg"))
    return f"F{field['field_number']} ({x}, {y}){field['field_unit']}"


MAX_OPERANDS = 80
THICKNESS_METRICS = {"MINTH", "MINEDGE"}
FACE_METRICS = SHAPE_METRICS | {"IMGDIST", "EDGE", "GAP", "MINGAP", "BOREGAP", "SPACER", "CURV", "CONIC"} | THICKNESS_METRICS
SIZE_METRICS = {"IMGDIST", "TTL", "AXSPAN", "GAP", "EDGE", "MINGAP", "BOREGAP", "SPACER"} | THICKNESS_METRICS
RAY_METRICS = {"REAR": ("xyz_mm", None), "REAX": ("xyz_mm", 0), "REAY": ("xyz_mm", 1), "REAZ": ("xyz_mm", 2),
               "REAA": ("lmn", 0), "REAB": ("lmn", 1), "REAC": ("lmn", 2),
               "OPL": ("opl_mm", None), "AOI": ("incidence_deg", None)}
TELECENTRIC_METRICS = {"TCOB", "TCIM"}
VIGNETTING_METRICS = {"VCX", "VCY", "VDX", "VDY", "VIGN"}
ROW_METRICS = {"ADD", "SUB", "MUL", "DIV", "MIN", "MAX", "IF"}
AXIS_FOCALS = {"EFLX", "EFLY", "BFLX", "BFLY"}
WORKING_FNOS = {"WFNO": "working_fno", "SFNO": "x", "TFNO": "y"}
SPOT_KEYS = {"RMS": "rms_um", "RMSX": "rms_x_um", "RMSY": "rms_y_um", "R80": "ee80_um", "GEO": "geo_um"}
OPERAND_UNITS = {
    **dict.fromkeys((*SIZE_METRICS, *AXIS_FOCALS, "EFL", "BFL", "FOCUS_OFFSET", "EPD", "CHIEF", "CHRD", "YNIP",
                     "REAX", "REAY", "REAZ", "REAR", "OPL"), "mm"),
    **dict.fromkeys((*SPOT_KEYS, "AIMERR", "BFSDEV", "BFSRMS"), "μm"),
    **dict.fromkeys(("AOI", "CRA", "TCOB", "TCIM"), "°"),
    **dict.fromkeys(("DIST", "PUPX", "PUPY"), "%"),
    "CURV": "mm⁻¹", "WFE": "λ", "ZERN": "λ",
}


class ShadowImage(Model):
    width: int = Field(ge=2, le=512)
    height: int = Field(ge=2, le=512)
    gray_u8: str = Field(max_length=349528, description="从左上起逐行的 8 位灰度字节，使用 Base64 编码")
    name: str = Field(default="", max_length=255)


class WaveSettings(Model):
    grid: Literal[64, 128, 256, 512] = 128
    remove_tilt: bool = Field(default=False, description="在每束实光线的参考球坐标上按强度去活塞和倾斜")
    block_side: Literal["left", "right", "above", "below"] = "left"
    knife_um: float = Field(default=0, description="相对像面主光线的刀口位置 μm")
    shadow_image: ShadowImage | None = None
    shift_x: float = Field(default=0, description="实测阴影偏心，单位为图幅宽度，向右为正")
    shift_y: float = Field(default=0, description="实测阴影偏心，单位为图幅高度，向上为正")
    scale_x: Positive = 1
    scale_y: Positive = 1


CONTRAST_METRICS = {"MECS", "MECT", "MECA"}
WAVE_METRICS = CONTRAST_METRICS | {"FOUC"}
MTF_METRICS = CONTRAST_METRICS | {"MTFT", "MTFS", "POLYT", "POLYS"}


class Operand(BoreFields):
    metric: Literal[
        "RMSX", "RMSY", "EFLX", "EFLY", "BFLX", "BFLY", "WFNO", "SFNO", "TFNO",
        "RMS", "R80", "GEO", "PASS", "FLUX", "POLYT", "POLYS", "MTFT", "MTFS", "DIST", "CHIEF", "CRA",
        "REAR", "REAX", "REAY", "REAZ", "REAA", "REAB", "REAC", "OPL", "AOI", "TCOB", "TCIM", "ZERN",
        "CHRD", "AIMERR", "YNIP", "VCX", "VCY", "VDX", "VDY", "VIGN", "PUPX", "PUPY",
        "ADD", "SUB", "MUL", "DIV", "MIN", "MAX", "IF",
        "EPD", "EFL", "BFL", "FOCUS_OFFSET", "FNO", "TTL", "IMGDIST", "EDGE", "GAP", "MINGAP", "MINTH", "MINEDGE", "AXSPAN", "SPACER", "BOREGAP",
        "MAXSLOPE", "INFLECT", "SLOPEREV", "BFSDEV", "BFSRMS",
        "CURV", "CONIC", "WFE", "STREHL", "MECS", "MECT", "MECA", "FOUC",
    ]
    field_number: int | None = Field(default=None, ge=1, description="系统场号，从 1 开始。场号与 Y 均省略时逐场展开")
    field_deg: float | None = Field(default=None, description="兼容旧方案，仅限视场表中唯一的 Y 值")
    wavelength_nm: Positive | None = None
    surface: int | None = Field(default=None, ge=1)
    inner_radius_mm: float | None = Field(default=None, ge=0, description="MINEDGE 环带内半径，或 SPACER 隔圈内半径（mm）")
    outer_radius_mm: Positive | None = Field(default=None, description="仅 SPACER，隔圈外半径（mm）")
    frequency_lp_mm: Positive | None = None
    zernike_j: int | None = Field(default=None, ge=0, le=231, description="仅 ZERN 使用，按所选制式编号")
    wave_settings: WaveSettings | None = Field(default=None, description="MECS/T/A 的网格与去项，FOUC 另需实测灰度图、刀口及配准")
    zernike_settings: ZernikeSettings | None = Field(default=None, description="ZERN 拟合基，默认 OSA/ANSI 28 项")
    pupil_sampling: PupilSampling | None = Field(default=None, description="仅渐晕操作数，环数沿用评价方案")
    px: float = 0
    py: float = 0
    relation: Literal["=", "<=", ">="] = "="
    target: float
    scale: Positive = 1
    weight: float = Field(default=1, ge=0, description="零权重仅监视，不参与优化或约束")
    hard: bool = False
    configuration: str | None = Field(default=None, min_length=1, max_length=60, pattern=r"\S",
                                      description="留空适用全部结构，或填基准、附加结构名")
    row_a: int | None = Field(default=None, ge=1, description="引用前行原始实算值，行号从 1 开始")
    row_b: int | None = Field(default=None, ge=1, description="第二来源行，MIN/MAX 只填 row_a")
    condition_row: int | None = Field(default=None, ge=1, description="仅 IF，条件行满足自身关系时选 A，否则选 B")

    def field_indices(self, lens):
        if self.field_number is None and self.field_deg is None:
            return range(len(lens.fields))
        return (lens.field_index(self.field_deg, self.field_number),)

    @model_validator(mode="after")
    def check_scope(self):
        if self.field_number is not None and self.field_deg is not None:
            raise ValueError("操作数的 field_number 与 field_deg 只能指定一个。")
        has_field = self.field_number is not None or self.field_deg is not None
        if self.configuration is not None:
            self.configuration = self.configuration.strip()
        if self.metric in ROW_METRICS:
            if self.row_a is None or (self.row_b is None) != (self.metric in ("MIN", "MAX")):
                raise ValueError("MIN/MAX 只引用行 A，其他组合运算须指定行 A 和行 B。")
            if (self.metric == "IF") != (self.condition_row is not None):
                raise ValueError("仅 IF 必须指定条件行。")
            if self.wavelength_nm is not None or has_field:
                raise ValueError("组合运算的谱线和视场由来源行指定。")
        elif any(ref is not None for ref in (self.row_a, self.row_b, self.condition_row)):
            raise ValueError("仅组合运算可以引用评价行。")
        if self.metric == "ZERN":
            basis = self.zernike_settings or ZernikeSettings()
            if self.zernike_j is None or not basis.first <= self.zernike_j < basis.first+basis.count:
                raise ValueError(f"ZERN · {basis.basis} 需要序号 j（{basis.first} 至 {basis.first+basis.count-1}）。")
        elif self.zernike_j is not None or self.zernike_settings is not None:
            raise ValueError("仅 ZERN 可指定 Zernike 序号和拟合设置。")
        if self.pupil_sampling is not None and self.metric not in VIGNETTING_METRICS:
            raise ValueError("仅 VIGN、VCX、VCY、VDX、VDY 可指定有效入瞳采样。")
        if self.metric == "FOUC":
            if self.wave_settings is None or self.wave_settings.shadow_image is None:
                raise ValueError("FOUC 需要实测灰度图，请先在傅科分析或评价行载入。")
        elif self.wave_settings is not None:
            if self.metric not in CONTRAST_METRICS:
                raise ValueError("仅 FOUC、MECS、MECT、MECA 可指定 wave_settings。")
            changes = self.wave_settings.model_dump(exclude_defaults=True)
            if changes.keys() - {"grid", "remove_tilt"}:
                raise ValueError("剪切 MTF 只使用网格和去项设置，请移除刀口与实测图参数。")
            if not changes:
                self.wave_settings = None
        if (self.metric in MTF_METRICS) != (self.frequency_lp_mm is not None):
            raise ValueError("仅 MTF 操作数需要指定空间频率。")
        if self.metric in ("POLYT", "POLYS") and self.wavelength_nm is not None:
            raise ValueError("多色 MTF 使用镜头数据的全部谱线。")
        if self.metric in ("CHRD", "AIMERR"):
            if self.px or self.py:
                raise ValueError(f"{self.metric} 固定使用瞳中心光线，瞳坐标须为 (0, 0)。")
            if self.metric == "AIMERR" and self.surface is not None:
                raise ValueError("AIMERR 自动使用当前光阑，请勿指定面号。")
        elif self.metric in RAY_METRICS:
            if self.px**2 + self.py**2 > 1:
                raise ValueError("实光线操作数的瞳坐标超出单位圆。")
        elif (self.metric in FACE_METRICS | {"YNIP"}) != (self.surface is not None) or self.px or self.py:
            raise ValueError("请核对操作数的面号和瞳坐标。")
        self.check_bore(self.metric == "BOREGAP")
        if self.metric == "BOREGAP":
            if self.relation != ">=" or not 0 <= self.target < self.inner_diameter_mm/2:
                raise ValueError("BOREGAP 要求单边间隙下限 ≥ 0 且小于筒段内半径，请选择 ≥。")
        if self.metric == "SPACER":
            if not self.inner_radius_mm or not self.outer_radius_mm or self.inner_radius_mm >= self.outer_radius_mm:
                raise ValueError("SPACER 要求隔圈外半径大于内半径，且两者均为正数。")
        elif self.outer_radius_mm is not None:
            raise ValueError("仅 SPACER 可以指定隔圈外半径。")
        elif self.inner_radius_mm is not None and self.metric != "MINEDGE":
            raise ValueError("仅 MINEDGE 和 SPACER 可以指定内半径。")
        if self.metric in FACE_METRICS | SIZE_METRICS and self.wavelength_nm is not None:
            raise ValueError("结构尺寸不指定谱线。")
        if self.metric in FACE_METRICS | SIZE_METRICS | AXIS_FOCALS | {"EPD", "EFL", "BFL", "FOCUS_OFFSET", "FNO", "YNIP"} and has_field:
            raise ValueError("结构和近轴量不指定视场。")
        if self.hard and not self.weight:
            raise ValueError("零权重仅监视，不能设为硬约束。")
        if self.hard and self.relation == "=":
            raise ValueError("硬约束请选择上限或下限，公差带请设两行。")
        return self


def _row_unit(number, op, units):
    if op.metric not in ROW_METRICS:
        return OPERAND_UNITS.get(op.metric, "1")
    a = units[op.row_a]
    if op.metric in ("MIN", "MAX"):
        return a
    b = units[op.row_b]
    if op.metric == "DIV":
        if a == b:
            return "1"
        if b == "1":
            return a
    elif op.metric == "MUL":
        if "1" in (a, b):
            return b if a == "1" else a
    elif a == b:
        return a
    raise ValueError(f"第 {number} 行 {op.metric} 的单位不兼容，行 {op.row_a} 为 {a}，行 {op.row_b} 为 {b}。")


def _combine_rows(number, op, history):
    """只读取本结构中前行的原始值，避免把残差或不同工况按顺序配对。"""
    for ref in (op.row_a, op.row_b, op.condition_row):
        if ref and history[ref][0]["value"] is None:
            raise ValueError(f"第 {number} 行引用的第 {ref} 行镜片与筒段轴向分离，没有可参与运算的径向间隙。")

    def scalar(ref):
        samples = history[ref]
        if len(samples) != 1:
            raise ValueError(f"第 {number} 行引用的第 {ref} 行有 {len(samples)} 个结果，请限定工况或先取 MIN/MAX。")
        return samples[0]

    key = op.metric
    if key in ("MIN", "MAX"):
        select = min if key == "MIN" else max
        item = select(history[op.row_a], key=lambda row: row["value"])
        return f"{key}(#{op.row_a})", item["value"], item["scope"]
    a, b = scalar(op.row_a)["value"], scalar(op.row_b)["value"]
    if key == "IF":
        test = scalar(op.condition_row)
        value, target = test["value"], test["target"]
        passed = {"=": value == target, "<=": value <= target, ">=": value >= target}[test["relation"]]
        chosen = op.row_a if passed else op.row_b
        return f"IF(#{op.condition_row}, #{op.row_a}, #{op.row_b})", a if passed else b, f"选用第 {chosen} 行"
    if key == "DIV" and b == 0:
        raise ValueError(f"第 {number} 行 DIV 的分母（第 {op.row_b} 行）为零。")
    operation = {"ADD": operator.add, "SUB": operator.sub, "MUL": operator.mul, "DIV": operator.truediv}
    return f"{key}(#{op.row_a}, #{op.row_b})", operation[key](a, b), None


def _operand_values(lens, rows, operand, combined, paths, analyses, rings, grid):
    from .aberrations import (
        Diffraction,
        Wavefront,
        ZernikeAnalysis,
        diffraction,
        wavefront,
        yni_contributions,
        zernike,
    )

    # 极值来源和 CSV 用工况文字匹配，不能把相近的视场或波长舍入到同名。
    def display(value):
        return str(value).removesuffix(".0")

    key = operand.metric
    if key in ("POLYT", "POLYS"):
        freq = operand.frequency_lp_mm
        for index in operand.field_indices(lens):
            sample = combined[index, freq]
            label = field_label(lens.field_info(index))
            yield f"多色 / {label} / {display(freq)} lp/mm", sample[key[-1]][0], index
        return
    if key in ("TTL", "IMGDIST"):
        start = operand.surface or 1
        label = "首面至像面" if key == "TTL" else f"S{start} 顶点至像面"
        yield label, sum(s.gap for s in lens.surfaces[start - 1:])
        return
    if key in FACE_METRICS:
        i = operand.surface
        s = lens.surfaces[i - 1]
        if key in SHAPE_METRICS:
            yield shape_value(s, i, key, analyses)
            return
        if key in ("CURV", "CONIC"):
            curvature = s.vertex_curvature
            yield f"面 {i}", curvature if key == "CURV" else s.conic
            return
        distance = s.gap
        if key == "EDGE":
            following = lens.surfaces[i] if i < len(lens.surfaces) else None
            h = min(s.clear, following.clear) if following else s.clear
            distance += (following.sag(h) if following else 0) - s.sag(h)
        yield f"面 {i}", distance
        return
    for i, line in enumerate(rows):
        wave = line["wavelength_nm"]
        if operand.wavelength_nm not in (None, wave):
            continue
        if key == "YNIP":
            if (key, i) not in analyses:
                analyses[key, i] = yni_contributions(lens, i, optic(lens, i))
            yield f"{display(wave)} nm / S{operand.surface}", analyses[key, i][operand.surface - 1]["yni_mm"]
            continue
        if key == "EPD":
            yield f"{display(wave)} nm", line["epd_mm"]
            continue
        if key in AXIS_FOCALS:
            # 旋转对称镜头共用同一个近轴结果。
            if lens.has_toroid and "paraxial_axes" not in line:
                raise ValueError(f"{display(wave)} nm · {key} 无法评价，{line['paraxial_note']}")
            focus = line["paraxial_axes"][key[-1].lower()] if lens.has_toroid else line
            value = focus["efl_mm" if key.startswith("EFL") else "bfl_mm"]
            if value is None:
                raise ValueError(f"{display(wave)} nm · {key[-1]} 方向无焦或近无焦，无法评价 {key}。")
            yield f"{display(wave)} nm / {key[-1]} 方向", value
            continue
        if key == "FOCUS_OFFSET":
            from .model import ParaxialFocus
            from .optical_solves import solve_image

            rule = ParaxialFocus(kind="paraxial_focus", surface=len(lens.surfaces), wavelength_nm=wave)
            gap = solve_image(lens, rule).gap
            yield f"{display(wave)} nm / 近轴像面相对当前像面", gap - lens.surfaces[-1].gap
            continue
        if key in ("EFL", "BFL", "FNO"):
            value = line["bfl_mm"] if key == "BFL" else line["efl_mm"]
            yield f"{display(wave)} nm", abs(value) / line["epd_mm"] if key == "FNO" else value
            continue
        for index in operand.field_indices(lens):
            f = line["fields"][index]
            angle = f["field_deg"]
            if key == "DIST" and not angle:
                continue
            label = f"{display(wave)} nm / {field_label(f)}"
            if key in RAY_METRICS or key in TELECENTRIC_METRICS or key == "CHRD":
                from .aberrations import SingleRay, single_ray

                ray = (i, index, operand.px, operand.py)
                if ray not in paths:
                    spec = SingleRay(line=i, field_number=index+1, px=operand.px, py=operand.py)
                    paths[ray] = single_ray(lens, spec)["path"]
                if key == "CHRD":
                    # 按处方面数展开，不能因主光线中途被挡而漏掉后续约束。
                    path = paths[ray]
                    faces = (operand.surface,) if operand.surface else range(1, len(lens.surfaces) + 1)
                    for face in faces:
                        if face > len(path) or not path[face - 1]["passed"]:
                            raise ValueError(
                                f"{label} · CHRD 主光线未通过 S{path[-1]['surface']}，无法评价 S{face}。"
                            )
                        yield f"{label} / S{face} / {lens.aiming} / mm", math.hypot(*path[face - 1]["xyz_mm"][:2]), index
                    continue
                dest = operand.surface or "image"
                label += f" / {dest} / P({display(operand.px)},{display(operand.py)})"
                hit = next((row for row in paths[ray] if row["surface"] == dest and row["passed"]), None)
                if hit is None:
                    raise ValueError(f"{label} 光线未通过目标面。")
                if key == "REAR":
                    value = math.hypot(*hit["xyz_mm"][:2])
                elif key in TELECENTRIC_METRICS:
                    # 仅对完整到达像面的中心瞳光线判定物方、像方远心偏差。
                    label = f"{display(wave)} nm / {field_label(f)} / " + ("物方" if key == "TCOB" else "像方")
                    value = (paths[ray][0] if key == "TCOB" else hit)["axis_angle_deg"]
                else:
                    group, axis = RAY_METRICS[key]
                    value = hit[group] if axis is None else hit[group][axis]
            elif key in WORKING_FNOS:
                # X/Y 为固定瞳轴。仅在本轮、本结构内复用光束。
                model = ("working_fno", i)
                scope = ("working_fno", i, index)
                if model not in analyses:
                    analyses[model] = optic(lens, i, ignore_apertures=True)
                if scope not in analyses:
                    system = analyses[model]
                    analyses[scope] = working_field(system, lens, angle, normalized_field_xy(system, index))
                row = analyses[scope]
                value = row[WORKING_FNOS[key]]
                if value is None:
                    raise ValueError(f"{label} · {key} 无法评价，{row['error']}")
            elif key in ("MTFT", "MTFS"):
                freq = operand.frequency_lp_mm
                label += f" / {display(freq)} lp/mm"
                value = next((s["value"] for s in f["mtf"][key[-1]]["samples"]
                              if s["frequency"] == freq), None)
            elif key == "DIST":
                value = f["distortion_pct"]
                if value is not None:
                    value = abs(value)
            elif key in ("CHIEF", "CRA"):
                value = f["chief"] and f["chief"]["angle_deg" if key == "CRA" else "height_mm"]
            elif key in VIGNETTING_METRICS or key == "AIMERR":
                sampling = operand.pupil_sampling or PupilSampling()
                scope = ("vignetting", i, index, *sampling.model_dump().values())
                if scope not in analyses:
                    boundary = sampling.boundary(lens, i, [index], rings)
                    # 同一轮评价只复用判据，避免跨色跨场缓存全部边缘光线和通光区间。
                    pupil = boundary["fields"][0]
                    analyses[scope] = dict(stop=boundary["stop"], **{
                        k: v for k, v in pupil.items() if k not in ("edges", "bands", "history")})
                pupil = analyses[scope]
                if key == "AIMERR":
                    label += f" / 光阑 S{pupil['stop']} / {lens.aiming} / μm"
                else:
                    label += f" / {sampling.pupil_spokes} 方位 × {rings} 环"
                    if operand.pupil_sampling:
                        label += f" · 半径容差 {sampling.pupil_tolerance:g}"
                if "error" in pupil:
                    raise ValueError(f"{label} · {key} 求解失败，{pupil['error']}")
                if sampling.pupil_refinements:
                    label += (f" / 加密至 {pupil['actual_spokes']} 方位"
                              f" · 面积误差估计 {pupil['estimated_error']:.4g}")
                    if not pupil["converged"]:
                        reason = ("未找到正面积通光区间" if pupil["area_fraction"] == 0 else
                                  f"未达到面积容差 {sampling.pupil_area_tolerance:g}")
                        raise ValueError(f"{label} · {key} {reason}，请复核有效入瞳。")
                if key == "AIMERR":
                    if pupil["center"] is None:
                        raise ValueError(f"{label} · AIMERR 瞳中心光线未到达像面，无法评价。")
                    value = pupil["center"]["aim_error_um"]
                elif key == "VIGN":
                    value = 1 - pupil["area_fraction"]
                elif pupil["simple"]:
                    value = pupil["factors"][key.lower()]
                else:
                    raise ValueError(f"{label} · {key} 要求中心通光且每个方位只有一个外边界。")
            elif key in ("PUPX", "PUPY"):
                from .pupil import pupil_aberrations

                scope = ("pupil", i, index)
                if scope not in analyses:
                    system = optic(lens, i)
                    field = normalized_field_xy(system, index)
                    _, peaks = pupil_aberrations(system, [field])
                    analyses[scope] = peaks[0]
                label += " / 257 点 / %"
                value = analyses[scope][key]
                if value is None:
                    raise ValueError(f"{label} · {key} 光阑截面有光线被挡或无效。")
            elif key == "ZERN":
                basis = operand.zernike_settings or ZernikeSettings()
                scope = ("ZERN", i, index, basis.basis, basis.count, basis.obscuration)
                if scope not in analyses:
                    spec = ZernikeAnalysis(line=i, field_number=index+1, rings=rings, **basis.model_dump())
                    try:
                        analyses[scope] = zernike(lens, spec)["coefficients"]
                    except ValueError as exc:
                        raise ValueError(f"ZERN · {basis.basis} {basis.count} 项 {rings} 环拟合失败，{exc}") from exc
                term = analyses[scope][operand.zernike_j-basis.first]
                label += (f" / {basis.basis.upper()} j={term['j']} (n={term['n']}, m={term['m']})"
                          f" / {basis.count} 项 · {rings} 环")
                if basis.basis == "annular":
                    label += f" · ε={basis.obscuration:g}"
                value = term["waves"]
            elif key in ("WFE", "STREHL"):
                scope = (key, i, index)
                if scope not in analyses:
                    if key == "WFE":
                        spec = Wavefront(line=i, field_number=index+1, remove_tilt=True, rings=rings)
                        analyses[scope] = wavefront(lens, spec, False)["rms_waves"]
                    else:
                        spec = Diffraction(line=i, field_number=index+1, grid=grid)
                        analyses[scope] = diffraction(lens, spec, False)["strehl"]
                value = analyses[scope]
                label += f" / {rings} 环" if key == "WFE" else f" / 瞳面 {grid} × {grid}"
            elif key == "FLUX":
                value = f["mean_intensity"]
            elif key == "PASS":
                value = f["arrived"] / f["launched"]
            else:
                value = f[SPOT_KEYS[key]]
            yield label, value, index


def _operand_report(lens, rows, operands, rings, grid=128):
    report = []
    history, units = {}, {}
    combined, paths, analyses = {}, {}, {}
    wave_rows = {i: op for i, op in operands.items() if op.metric in WAVE_METRICS}
    if wave_rows:
        from .wave_optics import wave_operand_values

        wave_values = wave_operand_values(lens, wave_rows)
    for op in operands.values():
        if op.metric in ("POLYT", "POLYS"):
            for index in op.field_indices(lens):
                key = (index, op.frequency_lp_mm)
                if key not in combined:
                    combined[key] = polychromatic(lens, lens.fields[index], [op.frequency_lp_mm],
                                                 rings, grid, field_number=index+1)["mtf"]
    for number, operand in operands.items():
        unit = units[number] = _row_unit(number, operand, units)
        extra = {}
        if operand.metric in ROW_METRICS:
            formula, value, source = _combine_rows(number, operand, history)
            if source is not None:
                extra["source_scope"] = source
            values = [(f"{formula} / {unit}", value)]
        elif operand.metric in WAVE_METRICS:
            values = wave_values[number]
        elif operand.metric == "MINGAP":
            gap = minimum_gap(lens, operand.surface)
            extra["height_mm"] = gap["height_mm"]
            method = ("双轴网格与局部极值" if any(s.is_toroidal for s in lens.surfaces[operand.surface-1:operand.surface+1])
                      else "129 点与区间极值")
            extra["source_scope"] = f"半径 {gap['height_mm']:.10g} mm / {method}"
            values = [(f"面 {operand.surface}", gap["mm"])]
        elif operand.metric in THICKNESS_METRICS:
            thickness = minimum_thickness(lens, operand.surface, rim=operand.metric == "MINEDGE",
                                          inner_radius_mm=operand.inner_radius_mm)
            extra.update({k: thickness[k] for k in ("height_mm", "start_mm", "end_mm")})
            extra["source_scope"] = (f"半径 {thickness['height_mm']:.10g} mm · "
                                     f"范围 {thickness['start_mm']:g}–{thickness['end_mm']:g} mm")
            values = [(f"S{operand.surface}–S{operand.surface+1}", thickness["mm"])]
        elif operand.metric == "BOREGAP":
            fit = bore_clearance(lens, operand)
            gap = fit.pop("mm")
            extra.update(fit)
            label = (f"S{operand.surface} 外径 {operand.diameter_mm:g} mm · "
                     f"筒段 Z {operand.start_mm:g}–{operand.end_mm:g} mm 内径 {operand.inner_diameter_mm:g} mm")
            if fit["applicable"]:
                state = "干涉" if gap < 0 else "接触" if gap == 0 else "有间隙"
                extra["source_scope"] = (f"{state} · r={fit['height_mm']:.10g} mm Z={fit['z_mm']:.10g} mm"
                                         + (" · 等高边台" if fit["uses_land"] else ""))
            else:
                extra["source_scope"] = f"轴向分离 {fit['axial_gap_mm']:.10g} mm，径向间隙不适用"
            values = [(label, gap)]
        elif operand.metric == "SPACER":
            seat = spacer_capacity(lens, operand.surface, operand.inner_radius_mm, operand.outer_radius_mm)
            span = seat.pop("mm")
            extra.update(seat)
            location = " → ".join(
                f"S{p['surface']} Z={p['z_mm']:.10g} mm r={p['height_mm']:.10g} mm"
                for p in (seat["front"], seat["back"]))
            if seat["uses_land"]:
                location += " · 按等高边台外延"
            if seat["overlaps_clear"]:
                location += " · 侵入通光口径，须核对遮光"
            extra["source_scope"] = location
            values = [(f"S{operand.surface}–S{operand.surface+1} · r {operand.inner_radius_mm:g}–{operand.outer_radius_mm:g} mm", span)]
        elif operand.metric == "AXSPAN":
            envelope = axial_envelope(lens)
            extra.update(front=envelope["front"], back=envelope["back"])
            extra["source_scope"] = " → ".join(
                f"S{p['surface']} Z={p['z_mm']:.10g} mm r={p['height_mm']:.10g} mm"
                for p in (envelope["front"], envelope["back"]))
            values = [("实体镜组", envelope["mm"])]
        else:
            values = list(_operand_values(lens, rows, operand, combined, paths, analyses, rings, grid))
        if not values:
            raise ValueError(f"第 {number} 行 {operand.metric} 没有匹配的分析条件。")
        start = len(report)
        for label, value, *field_index in values:
            if extra.get("applicable") is False:
                # 未进入筒段，不存在径向间隙。保留固定长度残差向量，不给实测值补零。
                error = 0.0
            elif value is None or not math.isfinite(value):
                raise ValueError(f"第 {number} 行 {operand.metric} 在 {label} 无有效数据。")
            else:
                error = value - operand.target
            if operand.relation == "<=":
                error = max(error, 0)
            elif operand.relation == ">=":
                error = min(error, 0)
            residual = error * math.sqrt(operand.weight) / operand.scale
            if not math.isfinite(residual * residual):
                raise ValueError(f"第 {number} 行 {operand.metric} 在 {label} 的平方贡献超出范围。")
            report.append({
                "number": number, "metric": operand.metric, "scope": label,
                **(lens.field_info(field_index[0]) if field_index else {}),
                "unit": unit, **extra,
                "value": value, "target": operand.target, "relation": operand.relation,
                "residual": residual, "contribution": residual**2,
                "hard": operand.hard, "violated": operand.hard and error != 0,
            })
        history[number] = report[start:]
    return report


class Limits(Model):
    rms_axis: Literal["radial", "x", "y"] = Field(default="radial", description="无操作数时的加权质心 RMS 目标方向。全局和逐视场 RMS 上限仍约束径向半径")
    verification_rings: int = Field(default=12, ge=2, le=64, description="评价函数及优化复核的六角瞳采样环数")
    configurations: list[Configuration] = Field(default_factory=list, max_length=30)
    operands: list[Operand] = Field(default_factory=list, max_length=MAX_OPERANDS)
    max_rms_um: Positive | None = None
    max_distortion_pct: Positive | None = Field(
        default=None, description="各离轴视场 f-tan 畸变绝对值上限，单位 %"
    )
    field_rms: list[FieldRmsLimit] = Field(
        default_factory=list,
        description="逐视场 RMS 半径上限，适用于每条谱线。与全局上限同时设置时取较严值。",
    )
    min_ray_fraction: float = Field(gt=0, le=1, default=1.0)
    efl_mm: float | None = None
    efl_tolerance_mm: Positive | None = None
    min_mtf: float | None = Field(default=None, ge=0, le=1)
    frequency_lp_mm: Positive | None = None

    @model_validator(mode="after")
    def validate_limits(self):
        if self.operands and self.rms_axis != "radial":
            raise ValueError("已有评价行时请用 RMSX 或 RMSY 指定方向，不再设置默认目标 rms_axis。")
        resolved_configurations(self.configurations)
        names = {"基准", *(c.name.strip() for c in self.configurations)}
        units = {}
        for number, op in enumerate(self.operands, 1):
            if op.configuration is not None and op.configuration not in names:
                raise ValueError(f"第 {number} 行指定了不存在的结构 {op.configuration}。")
            for ref in (op.row_a, op.row_b, op.condition_row):
                if ref is None:
                    continue
                if ref >= number:
                    raise ValueError(f"第 {number} 行只能引用前行，不能引用第 {ref} 行。")
                if self.operands[ref - 1].configuration not in (None, op.configuration):
                    raise ValueError(f"第 {number} 行与来源行 {ref} 的结构范围不匹配。")
            units[number] = _row_unit(number, op, units)
        if len({(item.field_number, item.field_deg) for item in self.field_rms}) != len(self.field_rms):
            raise ValueError("同一视场不能重复指定 RMS 上限。")
        if (self.efl_mm is None) != (self.efl_tolerance_mm is None):
            raise ValueError("请同时指定焦距及允许偏差。")
        if (self.min_mtf is None) != (self.frequency_lp_mm is None):
            raise ValueError("请同时指定 MTF 下限和空间频率。")
        return self

    def check_configurations(self, lens):
        self.check_fields(lens)
        states = [("基准", lens)]
        for cfg in resolved_configurations(self.configurations):
            try:
                variant = cfg.build(lens)
                cfg.local_limits(self).check_fields(variant, cfg.name.strip())
                states.append((cfg.name.strip(), variant))
            except ValueError as exc:
                raise ValueError(f"结构 {cfg.name} 无效，{exc}") from exc
        return states

    def check_fields(self, lens: Lens, configuration="基准"):
        if lens.has_toroid:
            if self.efl_mm is not None:
                raise ValueError("柱面或环曲面请用 EFLX、EFLY 评价行指定方向焦距。")
            if self.max_distortion_pct is not None:
                raise ValueError("柱面或环曲面不支持旋转对称畸变限值。")
            for i, op in enumerate(self.operands, 1):
                if op.metric in WAVE_METRICS | VIGNETTING_METRICS | {
                    "EFL", "BFL", "FNO", "FOCUS_OFFSET", "DIST", "YNIP", "PUPX", "PUPY", "AIMERR",
                    "EDGE", "BOREGAP", "AXSPAN",
                }:
                    raise ValueError(f"第 {i} 行 {op.metric} 不适用于柱面或环曲面。焦距用 EFLX/Y、BFLX/Y，间隙用 MINGAP。")
        if not lens.has_axial_y_fields and (self.max_distortion_pct is not None or any(op.metric == "DIST" for op in self.operands)):
            raise ValueError("f-tan 畸变评价需要从轴上开始的一维角度视场。")
        if self.max_distortion_pct is not None and len(lens.fields) == 1:
            raise ValueError("畸变约束至少需要一个离轴视场。")
        glass = glass_surfaces(lens) if any(op.metric in THICKNESS_METRICS | {"AXSPAN", "SPACER"} for op in self.operands) else []
        diameters = {}
        for i, op in enumerate(self.operands, 1):
            if op.surface and op.surface > len(lens.surfaces):
                raise ValueError(f"第 {i} 行面号超出当前设计。")
            if op.metric == "BOREGAP" and op.configuration in (None, configuration):
                if op.surface not in diameters:
                    check_blank(lens, op.surface, op.diameter_mm)
                    diameters[op.surface] = op.diameter_mm
                elif diameters[op.surface] != op.diameter_mm:
                    raise ValueError(f"第 {i} 行 S{op.surface} 与同一结构的其他筒段指定了不同镜片外径。")
            if op.metric == "SPACER" and (
                op.surface in glass or op.surface-1 not in glass or op.surface+1 not in glass
            ):
                raise ValueError(f"第 {i} 行 S{op.surface} 后须为两片玻璃直接相邻的空气间隔，不能跨越独立光阑。")
            if op.metric == "AXSPAN" and not glass:
                raise ValueError(f"第 {i} 行轴向包络需要实体镜片。")
            if op.metric in THICKNESS_METRICS:
                if op.surface not in glass:
                    raise ValueError(f"第 {i} 行 S{op.surface} 后需要有实体镜片和后表面。")
                if op.inner_radius_mm is not None and op.configuration in (None, configuration):
                    outer = max(s.clear for s in lens.surfaces[op.surface-1:op.surface+1])
                    if op.inner_radius_mm > outer:
                        raise ValueError(f"第 {i} 行 S{op.surface} 环带内半径超过 {outer:g} mm。")
            try:
                indices = op.field_indices(lens)
            except ValueError as exc:
                raise ValueError(f"第 {i} 行视场无效，{exc}") from exc
            if op.wavelength_nm is not None and op.wavelength_nm not in lens.wavelengths:
                raise ValueError(f"第 {i} 行波长不在当前设计中。")
            if op.metric == "DIST" and not any(lens.fields[k] for k in indices):
                raise ValueError(f"第 {i} 行畸变需要离轴视场。")
        if len({lens.field_index(item.field_deg, item.field_number) for item in self.field_rms}) != len(self.field_rms):
            raise ValueError("场号和视场 Y 指向了同一场点，不能重复指定 RMS 上限。")

    def rms_limit(self, field_deg: float, field_number: int | None = None) -> float | None:
        # 局部要求只能收紧已有的全局要求。
        for item in self.field_rms:
            if (item.field_number == field_number if item.field_number is not None else item.field_deg == field_deg):
                if self.max_rms_um is None:
                    return item.max_rms_um
                return min(self.max_rms_um, item.max_rms_um)
        return self.max_rms_um


class Stages(Model):
    glass_surfaces: list[int] = Field(default_factory=list, description="同时优化 nd/Vd 的玻璃入射面号")
    catalog: str | None = Field(default=None, description="吸附目录，例如 agf:SCHOTT")
    nd_range: tuple[Positive, Positive] = (1.4, 2.1)
    vd_range: tuple[Positive, Positive] = (15, 100)
    neighbors: int = Field(default=3, ge=1, le=50, description="每片按实际色散挑选的候选数")
    asphere_surfaces: list[int] = Field(default_factory=list, description="多面同步逐阶放开，普通面至 A10，Q 型面至 Q7")
    basis: Literal["keep", "qcon", "qbfs"] = Field(default="keep", description="保留面型，或在升阶时将指定面转为 Qcon / Qbfs")
    max_order: Literal[4, 6, 8, 10, 12, 14, 16, 18] = Field(default=8, description="Qn 的升阶序号为 4+2n")
    edge_um: Positive = Field(default=10, description="每项在起始净口径内的轴向矢高峰值变化 μm")


class Optimization(Model):
    stages: Stages | None = Field(default=None, description="按曲率与焦面、间隔与模型玻璃、实材、多面升阶、完整评价分阶段执行")
    search_rings: int = Field(default=6, ge=2, le=64, description="优化搜索的六角瞳采样环数，不超过复核环数")
    method: Literal["least_squares", "dls", "orthogonal", "hammer", "differential_evolution"] = "least_squares"
    hammer_radius: float = Field(default=0.15, gt=0, le=1, description="本地 Hammer 初始扰动半径占变量区间的比例")
    direction_step: float = Field(default=0.2, gt=0, le=1, description="正交方向初始步长，按变量区间归一")
    direction_tolerance: float = Field(default=1e-5, ge=1e-10, lt=1, description="正交轮询停止步长")
    initial_damping: float = Field(default=0.01, ge=1e-12, le=1e12, description="DLS 初始无量纲阻尼")
    difference_step: float = Field(default=1e-5, ge=1e-10, le=0.1, description="DLS 差分步长占变量区间的比例")
    # ZMX 变量标记只指定参数。缺边界的变量可保存、编辑和回写，但不能进入求解器。
    variables: list[Variable | Parameter] = Field(default_factory=list)
    limits: Limits = Field(default_factory=Limits)
    starts: int = Field(default_factory=lambda data: 6 if data.get("method") == "hammer" else 1,
                        ge=1, le=32, description="起点总数含当前设计，Hammer 默认 6，其他默认 1")
    seed: int = Field(default=42, ge=0, description="生成额外起点的随机种子")
    max_evaluations: int = Field(default=40, ge=2, le=500)
    rms_scale_um: Positive = 10

    @property
    def local_variables(self):
        return [(c, o) for c in self.limits.configurations for o in c.offsets if o.lower is not None]

    @property
    def variable_labels(self):
        return [f"S{v.surface}.{v.parameter}" for v in self.variables] + [
            f"{c.name} ΔS{o.surface}.{o.parameter}" for c, o in self.local_variables
        ]

    def check_variables(self, lens, *, require_bounds=False):
        shared = initial(lens, self.variables)
        for p, x0 in zip(self.variables, shared, strict=True):
            if not isinstance(p, Variable):
                if require_bounds:
                    raise ValueError(f"S{p.surface}.{p.parameter} 尚未设置上下限，请先在优化表中补齐。")
                continue
            if not p.lower <= x0 <= p.upper or p.lower >= p.upper:
                raise ValueError(f"第 {p.surface} 面 {p.parameter} 初值须在有效的上下界内。")
            if p.parameter in ("radius", "radius_x") and p.lower <= 0 <= p.upper:
                raise ValueError("曲率半径的区间不能跨越零。")
        return shared

    def bounds(self, lens):
        shared = self.check_variables(lens, require_bounds=True)
        local = [o for _, o in self.local_variables]
        params = [*self.variables, *local]
        if not params:
            raise ValueError("请设置共享变量或结构独立变量。")
        x = np.array([*shared, *(o.delta for o in local)])
        return x, ([p.lower for p in params], [p.upper for p in params])

    def at_point(self, lens, point):
        n = len(self.variables)
        candidate = modified(lens, self.variables, point[:n]) if n else lens
        if len(point) == n:
            return candidate, self.limits
        # 只修改副本中的独立增量，拾取行在展开结构时计算。
        limits = self.limits.model_copy(deep=True)
        rows = (o for c in limits.configurations for o in c.offsets if o.lower is not None)
        for offset, value in zip(rows, point[n:], strict=True):
            offset.delta = float(value)
        return candidate, limits

    @model_validator(mode="after")
    def check_population(self):
        if self.search_rings > self.limits.verification_rings:
            raise ValueError("搜索环数不能超过复核环数。")
        # 差分进化必须有初始种群和至少一代试验向量。
        count = len(self.variables) + len(self.local_variables)
        if self.method == "orthogonal" and self.direction_tolerance >= self.direction_step:
            raise ValueError("正交下降的停止步长须小于初始步长。")
        if self.method == "hammer" and self.starts < 2:
            raise ValueError("本地 Hammer 至少需要 2 个起点，单起点请使用 DLS。")
        if self.method in ("dls", "hammer") and count and self.max_evaluations < count + 2:
            raise ValueError(f"DLS 每个起点至少需要 {count+2} 次评价，包含初值、差分和试步。")
        if self.method == "differential_evolution" and self.max_evaluations < 10 * count:
            raise ValueError("差分进化每个起点的计算预算至少为变量数的 10 倍。")
        return self


class Compensator(Parameter):
    parameter: CompensatorParameter
    span: Positive | None = Field(default=None, description="以制造后参数为中心，两侧各允许的对称调节量（与 lower/upper 二选一）")
    lower: float | None = Field(default=None, description="相对制造后参数的调节下限（可非对称，须 ≤ 0）")
    upper: float | None = Field(default=None, description="相对制造后参数的调节上限（可非对称，须 ≥ 0）")
    steps: int = Field(default=4, ge=1, le=32, description="单侧等距步数")
    resolution: Positive | None = Field(default=None, description="装调分辨率（最小步进量，留空表示连续可调）")
    configuration: str | None = Field(default=None, min_length=1, max_length=60, description="留空为全结构共享调节，指定结构名则仅在该结构调节")

    @model_validator(mode="after")
    def check_bounds(self):
        has_asym = self.lower is not None or self.upper is not None
        if self.span is None and not has_asym:
            raise ValueError("补偿器必须指定对称行程 span，或同时指定 lower 与 upper。")
        if self.span is not None and has_asym:
            raise ValueError("补偿器不能同时指定 span 与 lower/upper。")
        if has_asym:
            if self.lower is None or self.upper is None:
                raise ValueError("非对称补偿器须同时指定 lower 和 upper。")
            if not (self.lower < self.upper and self.lower <= 0 <= self.upper):
                raise ValueError("补偿器调节范围必须满足 lower ≤ 0 ≤ upper 且 lower < upper。")
        if self.resolution is not None:
            lo, hi = self.bounds_pair
            if self.resolution > (hi - lo) + 1e-12:
                raise ValueError("补偿器分辨率不能大于总调节行程。")
        return self

    @property
    def bounds_pair(self) -> tuple[float, float]:
        if self.span is not None:
            return (-float(self.span), float(self.span))
        return (float(self.lower), float(self.upper))

    def quantize(self, shift: float) -> float:
        lo, hi = self.bounds_pair
        clamped = min(hi, max(lo, float(shift)))
        if self.resolution is None:
            return clamped
        snapped = round(clamped / self.resolution) * self.resolution
        return min(hi, max(lo, snapped))

    def read(self, lens):
        if self.surface > len(lens.surfaces):
            raise ValueError("面号超出当前设计。")
        if self.parameter in DECENTER_TILT_PARAMS:
            s = lens.surfaces[self.surface - 1]
            if s.is_coordinate_break:
                raise ValueError(f"S{self.surface} 为坐标断点，不能直接作为偏心/倾斜补偿器。")
            return float(getattr(s, self.parameter))
        return super().read(lens)


class Sensitivity(Model):
    deviations: list[Deviation] = Field(min_length=1, max_length=120)
    limits: Limits = Field(default_factory=Limits)
    compensator: Compensator | None = None
    compensators: list[Compensator] = Field(default_factory=list, max_length=8)

    def active_compensators(self) -> list[Compensator]:
        if self.compensators:
            return list(self.compensators)
        return [self.compensator] if self.compensator is not None else []

    @model_validator(mode="after")
    def check_groups(self):
        if self.compensator is not None and self.compensators:
            raise ValueError("请勿同时指定单个 compensator 和多个 compensators。")
        comps = self.active_compensators()
        if len({(c.surface, c.parameter, c.configuration) for c in comps}) != len(comps):
            raise ValueError("同一结构下的同一补偿器参数不能重复指定。")
        groups = {}
        for d in self.deviations:
            if d.group and groups.setdefault(abs(d.group), d.distribution) != d.distribution:
                raise ValueError("共用随机偏差的误差项必须使用同一种分布。")
        return self


class Tolerance(Sensitivity):
    limits: Limits = Field(...)
    trials: int = Field(gt=0, le=100000)
    seed: int = Field(ge=0)
    keep_samples: bool = False
    covariance: list[list[float]] | None = Field(
        default=None, description="制造误差协方差矩阵，按 deviations 行顺序，单位为两参数单位之积；对角线等于 sigma²，限正态、组号为 0"
    )

    @model_validator(mode="after")
    def check_covariance(self):
        if self.covariance is not None:
            if any(d.distribution != "normal" or d.group for d in self.deviations):
                raise ValueError("一般协方差矩阵仅支持所有误差为正态且组号为 0，不可与分组或非正态分布混用。")
            _covariance_factor(self.covariance, self.deviations)
        return self


class TrialReplay(Model):
    plan: Tolerance
    sample: int = Field(ge=1)


def _evaluate(lens, limits, ops, rings, observation=None, *, grid=128, report=False):
    freqs = sorted({o.frequency_lp_mm for o in ops if o.metric in ("MTFT", "MTFS")})
    if observation is not None and observation not in freqs:
        freqs.append(observation)
    coaxial = lens.is_coaxial and not lens.has_toroid and not lens.has_freeform
    return trace(
        lens, rings=rings, grid=grid,
        frequency=limits.frequency_lp_mm or observation or (freqs[0] if freqs else None),
        extra_frequencies=freqs,
        with_chief=report or any(o.metric in ("CHIEF", "CRA", "GEO", "R80") for o in ops),
        with_distortion=(coaxial and report and lens.has_axial_y_fields) or limits.max_distortion_pct is not None
                        or any(o.metric == "DIST" for o in ops),
    )


def _distortion_ratio(field, limits):
    if not field["field_deg"] or limits.max_distortion_pct is None:
        return None
    if field["distortion_pct"] is None:
        raise ValueError(f"{field['field_deg']}° 主光线或参考像高无效，无法判定畸变。")
    return abs(field["distortion_pct"]) / limits.max_distortion_pct


def assess(results, limits, operands=()):
    failures = [
        f"第 {row['number']} 行 {row['metric']} · {row['scope']} 超限"
        for row in operands if row["violated"]
    ]
    for line in results:
        wave = line["wavelength_nm"]
        if limits.efl_mm is not None:
            if line["efl_mm"] is None:
                raise ValueError("非同轴或非旋转对称样本无单一近轴焦距，不能使用同轴 efl_mm 硬约束。")
            if abs(line["efl_mm"] - limits.efl_mm) > limits.efl_tolerance_mm:
                failures.append(f"{wave} nm 焦距超差")
        for f in line["fields"]:
            label = f"{wave:.12g} nm / {field_label(f)}"
            ratio = _distortion_ratio(f, limits)
            if ratio is not None and ratio > 1:
                failures.append(f"{label} 畸变 {f['distortion_pct']:.6g}% 超限")
            if f["arrived"] / f["launched"] < limits.min_ray_fraction:
                failures.append(label + " 通光比例不足")
            limit = limits.rms_limit(f["field_deg"], f["field_number"])
            if limit is not None and f["rms_um"] > limit:
                failures.append(
                    f"{label} RMS 半径 {f['rms_um']:.6g} μm 超过上限 {limit:g} μm"
                )
            if limits.min_mtf is not None:
                for direction in ("T", "S"):
                    item = f["mtf"][direction]
                    if (
                        item["at_lp_mm"] != limits.frequency_lp_mm
                        or item["value"] is None
                    ):
                        raise ValueError(label + " 缺少指定频率的 MTF 数据。")
                    if item["value"] < limits.min_mtf:
                        failures.append(label + f" {direction} 方向 MTF 不足")
    return failures


def initial(lens, params):
    keys = [
        (v.surface, v.parameter, getattr(v, "end_surface", None), getattr(v, "zernike_j", None))
        for v in params
    ]
    if len(set(keys)) != len(params):
        raise ValueError("同一变量或公差项不能重复指定。")
    return np.array([p.read(lens) for p in params])


def modified(lens, params, values):
    data = lens.model_dump()
    melt_nd: dict[int, float] = {}
    melt_vd_pct: dict[int, float] = {}
    elem_rigid: dict[tuple[int, int], list[float]] = {}
    zernike_delta: dict[int, dict[int, float]] = {}
    for p, x in zip(params, values, strict=True):
        idx = p.surface - 1
        val = float(x)
        if p.parameter == "wedge_x_mm":
            clear = lens.surfaces[idx].clear
            data["surfaces"][idx]["tilt_y_deg"] = float(data["surfaces"][idx].get("tilt_y_deg", 0.0)) + math.degrees(math.atan(val / (2.0 * clear)))
        elif p.parameter == "wedge_y_mm":
            clear = lens.surfaces[idx].clear
            data["surfaces"][idx]["tilt_x_deg"] = float(data["surfaces"][idx].get("tilt_x_deg", 0.0)) + math.degrees(math.atan(val / (2.0 * clear)))
        elif p.parameter in ELEMENT_DECENTER_TILT_PARAMS:
            span = p.element_range(lens)
            acc = elem_rigid.setdefault(span, [0.0, 0.0, 0.0, 0.0])  # dx, dy, rx_deg, ry_deg
            if p.parameter == "element_decenter_x_mm":
                acc[0] += val
            elif p.parameter == "element_decenter_y_mm":
                acc[1] += val
            elif p.parameter == "element_tilt_x_deg":
                acc[2] += val
            elif p.parameter == "element_tilt_y_deg":
                acc[3] += val
        elif p.parameter == "irregularity_fringes":
            # Zemax TIRR 约定：PV 光圈（e 线 546.07 nm，1 光圈 = λ/2 矢高），50% 像散 Z5 (PV=2) + 50% 球差 Z9 (PV=1.5)
            pv_mm = val * (TIRR_REF_WAVELENGTH_MM / 2.0)
            zmap = zernike_delta.setdefault(idx, {})
            zmap[4] = zmap.get(4, 0.0) + 0.25 * pv_mm
            zmap[8] = zmap.get(8, 0.0) + pv_mm / 3.0
        elif p.parameter == "zernike_mm":
            j_idx = int(p.zernike_j) - 1
            zmap = zernike_delta.setdefault(idx, {})
            zmap[j_idx] = zmap.get(j_idx, 0.0) + val
        elif p.parameter == "index_nd":
            melt_nd[idx] = melt_nd.get(idx, 0.0) + val
        elif p.parameter == "abbe_vd_pct":
            melt_vd_pct[idx] = melt_vd_pct.get(idx, 0.0) + val
        else:
            data["surfaces"][idx][p.parameter] = val
    for (s_start, s_end), (dx, dy, rx_deg, ry_deg) in elem_rigid.items():
        rot = _rotation_x(math.radians(rx_deg)) @ _rotation_y(math.radians(ry_deg))
        dz = 0.0
        for surf_no in range(s_start, s_end + 1):
            k = surf_no - 1
            v_rot = rot @ np.array([0.0, 0.0, dz], dtype=float)
            sd = data["surfaces"][k]
            sd["decenter_x_mm"] = float(sd.get("decenter_x_mm", 0.0)) + dx + float(v_rot[0])
            sd["decenter_y_mm"] = float(sd.get("decenter_y_mm", 0.0)) + dy + float(v_rot[1])
            sd["tilt_x_deg"] = float(sd.get("tilt_x_deg", 0.0)) + rx_deg
            sd["tilt_y_deg"] = float(sd.get("tilt_y_deg", 0.0)) + ry_deg
            if surf_no < s_end:
                dz += float(lens.surfaces[k].gap)
    for idx, zmap in zernike_delta.items():
        if not any(abs(v) > 0 for v in zmap.values()):
            continue
        sd = data["surfaces"][idx]
        if sd.get("surface_type", "standard") == "standard":
            sd["surface_type"] = "zernike"
            sd["zernike_type"] = "fringe"
            if sd.get("norm_radius") is None:
                sd["norm_radius"] = float(lens.surfaces[idx].clear)
        coeffs = list(sd.get("zernike_coeffs") or [])
        need = max(zmap) + 1
        if len(coeffs) < need:
            coeffs.extend([0.0] * (need - len(coeffs)))
        for j_idx, delta_v in zmap.items():
            coeffs[j_idx] = float(coeffs[j_idx]) + float(delta_v)
        sd["zernike_coeffs"] = coeffs
    env = lens.environment
    for idx in sorted(set(melt_nd) | set(melt_vd_pct)):
        s = lens.surfaces[idx]
        n_list = [float(s.index(k)) for k in range(len(lens.wavelengths))]
        if idx in melt_vd_pct:
            pct = melt_vd_pct[idx]
            denom = 1.0 + pct / 100.0
            if denom <= 0:
                raise ValueError(f"第 {idx + 1} 面阿贝数熔炼误差 {pct:g}% 使 Vd 非正。")
            if isinstance(s.n, str):
                nd_nom = glass_indices(
                    s.n, (D_LINE,),
                    env.temperature_c if env else None,
                    env.pressure_atm if env else 1.0,
                )[0]
            else:
                nd_nom = n_list[0]
            scale = 1.0 / denom
            n_list = [nd_nom + (nk - nd_nom) * scale for nk in n_list]
        if idx in melt_nd:
            dn = melt_nd[idx]
            n_list = [nk + dn for nk in n_list]
        if any(nk <= 1.0 for nk in n_list):
            raise ValueError(f"第 {idx + 1} 面熔炼误差后折射率非物理（≤ 1）。")
        data["surfaces"][idx]["n"] = n_list
    return Lens.model_validate(data)


class InvalidConfiguration(ValueError):
    """结构增量使当前实物无法装配。"""


def summary(lens, limits, rings=None, *, observation=None, grid=128, report=False, allow_decentered=False):
    if not allow_decentered:
        require_coaxial(lens, "同轴评价函数与指标核查", allow_toroidal=True)
    require_transmissive(lens, "评价函数与指标核查")
    if rings is None:
        rings = limits.verification_rings
    base = _single_summary(lens, limits, rings, observation, grid=grid, report=report)
    if not limits.configurations:
        return base
    states = [dict(base, name="基准", weight=1, lens=lens.model_dump(),
                   efl_target=limits.efl_mm, efl_tolerance=limits.efl_tolerance_mm)]
    for i, cfg in enumerate(resolved_configurations(limits.configurations), 1):
        progress("追迹结构 · " + cfg.name, i, len(limits.configurations))
        local = cfg.local_limits(limits)
        try:
            variant = cfg.build(lens)
        except ValueError as exc:
            raise InvalidConfiguration(f"结构 {cfg.name} 无效，{exc}") from exc
        try:
            state_report = _single_summary(variant, local, rings, observation, grid=grid, report=report,
                                           configuration=cfg.name.strip())
        except (ValueError, ArithmeticError) as exc:
            raise ValueError(f"结构 {cfg.name} 无法评价，{exc}") from exc
        states.append(dict(state_report, name=cfg.name, weight=cfg.weight, lens=variant.model_dump(),
                           offsets=[o.model_dump(exclude_none=True) for o in cfg.offsets],
                           efl_target=local.efl_mm, efl_tolerance=local.efl_tolerance_mm))
    weights = [r["weight"] for r in states]
    return dict(base, configurations=states,
                soft_residual_count=sum(r["soft_residual_count"] for r in states),
                merit=float(np.average([r["merit"] for r in states], weights=weights)),
                weighted_rms_um=math.sqrt(np.average([r["weighted_rms_um"]**2 for r in states], weights=weights)),
                rms_um=math.sqrt(np.mean([r["rms_um"]**2 for r in states])),
                violations=[r["name"]+" · "+v for r in states for v in r["violations"]])


def _single_summary(lens, limits, rings, observation=None, *, grid=128, report=False, configuration="基准"):
    limits.check_fields(lens, configuration)
    lens = shared_aperture(lens)
    active = {i: op for i, op in enumerate(limits.operands, 1) if op.configuration in (None, configuration)}
    values = _evaluate(lens, limits, active.values(), rings, observation, grid=grid, report=report)
    operands = _operand_report(lens, values, active, rings, grid)
    fields = [f for v in values for f in v["fields"]]
    rms = [f["rms_um"] for f in fields]
    weights = np.outer(lens.wavelength_weights or [1]*len(values),
                       lens.field_weights or [1]*len(lens.fields)).ravel()
    weighted = float(np.average(np.square(rms), weights=weights))
    if limits.operands:
        merit = sum(row["contribution"] for row in operands)
    elif limits.rms_axis == "radial":
        merit = weighted
    else:
        merit = float(np.average([f[f"rms_{limits.rms_axis}_um"]**2 for f in fields], weights=weights))
    return {
        "lines": values,
        "rings": rings,
        "requirements": limits.model_dump(exclude={"configurations", "operands", "verification_rings"}, exclude_none=True),
        "violations": assess(values, limits, operands),
        "soft_residual_count": sum(not r["hard"] and r["residual"] != 0 for r in operands),
        "operands": operands,
        "merit": merit,
        "weighted_rms_um": math.sqrt(weighted),
        "rms_um": float(np.sqrt(np.mean(np.square(rms)))),
    }


def _optimization_point(plan, stage, values, *, start=None, evaluation=None, lens=None, report=None, error=None,
                        source=None):
    """Record the actual objective call, including invalid geometry before the solver applies a penalty."""
    point = dict(stage=stage, start=start, evaluation=evaluation,
                 values=[float(v) if math.isfinite(v) else None for v in values],
                 rings=plan.search_rings if stage == "搜索试算" else plan.limits.verification_rings)
    if source is not None:
        point["source"] = source
    if error is not None:
        point["error"] = str(error) or type(error).__name__
    else:
        state, line, field = max(
            ((s, line, f) for s in report.get("configurations", [report])
             for line in s["lines"] for f in line["fields"]),
            key=lambda item: item[2]["rms_um"],
        )
        point.update(merit=report["merit"], rms_um=report["weighted_rms_um"],
                     violations=len(report["violations"]),
                     worst_rms=dict(configuration=state.get("name", "基准"), wavelength_nm=line["wavelength_nm"],
                                    **field_identity(field), rms_um=field["rms_um"]))
        if report["violations"]:
            point["first_violation"] = report["violations"][0]
    preview_lens(lens, stage, plan=plan, trial=point)
    return point


def _solve_start_worker(lens_dict, plan_dict, x_list, start_list, bounds_tuple, before, run_number, record_trace):
    lens_obj = Lens.model_validate(lens_dict)
    plan_obj = Optimization.model_validate(plan_dict)
    x_arr = np.asarray(x_list, dtype=float)
    start_arr = np.asarray(start_list, dtype=float)
    bounds_arr = (np.asarray(bounds_tuple[0], dtype=float), np.asarray(bounds_tuple[1], dtype=float))
    return _solve(lens_obj, plan_obj, x_arr, start_arr, bounds_arr, before, np.random.default_rng(plan_obj.seed),
                  run_number, record_trace)


def optimize(lens: Lens, plan: Optimization, *, record_trace=True):
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from . import compute_pool, jobs

    require_coaxial(lens, "同轴优化", allow_toroidal=True)
    require_transmissive(lens, "优化")
    plan.limits.check_fields(lens)
    if plan.limits.operands and not any(op.weight for op in plan.limits.operands):
        raise ValueError("评价表只有零权重监视行，优化前请设置正权重目标。")
    if plan.stages is not None:
        from .stages import staged_optimize

        return staged_optimize(lens, plan, record_trace=record_trace)
    x, bounds = plan.bounds(lens)
    before = summary(lens, plan.limits)
    baseline = _optimization_point(plan, "优化基准", x, lens=lens, report=before)
    points = [baseline]
    rng = np.random.default_rng(plan.seed)
    runs = []
    best_merit = math.inf
    selected = None
    hammer = plan.method == "hammer"

    # 独立多起点（非 Hammer 且非 DE）可预先按同一种子采样全部起点并在进程池并行求解。
    parallel_starts = (
        plan.starts > 1
        and plan.method in ("dls", "orthogonal", "least_squares")
        and not compute_pool.is_inprocess_mode()
        and not jobs.is_worker_process()
    )
    if parallel_starts:
        starts_vec = [x if i == 0 else rng.uniform(*bounds) for i in range(plan.starts)]
        lens_dump = lens.model_dump(mode="json")
        plan_dump = plan.model_dump(mode="json")
        x_list = x.tolist()
        bounds_lists = (np.asarray(bounds[0]).tolist(), np.asarray(bounds[1]).tolist())
        pool = compute_pool.get_pool()
        cancel_check = jobs.bound_cancel_check()
        preview = jobs.bound_raw_preview()

        def forward(kind, payload):
            if kind == "lens_preview":
                preview(payload)

        def _run_one(idx: int):
            return pool.run_callable(
                "opticcopilot.design:_solve_start_worker",
                lens_dump,
                plan_dump,
                x_list,
                starts_vec[idx].tolist(),
                bounds_lists,
                before,
                idx + 1,
                record_trace,
                on_event=forward,
                cancel_check=cancel_check,
            )

        progress("并行优化 · 已完成起点", 0, plan.starts)
        results = [None] * plan.starts
        with ThreadPoolExecutor(max_workers=min(plan.starts, pool.max_workers)) as ex:
            pending = {ex.submit(_run_one, i): i for i in range(plan.starts)}
            # Update progress in finish order, but keep selection and replay in start order.
            for count, future in enumerate(as_completed(pending), 1):
                results[pending[future]] = future.result()
                progress("并行优化 · 已完成起点", count, plan.starts)
        for i, (start, result) in enumerate(zip(starts_vec, results, strict=True)):
            points.extend(result.pop("points"))
            runs.append(
                {
                    "initial": start.tolist(),
                    "solver_status": result["solver_status"],
                    "evaluations": result["evaluations"],
                    "invalid": result["invalid"],
                    "verification_evaluations": result["verification_evaluations"],
                    "converged": result["converged"],
                    "improved": result["improved"],
                    "candidate_merit": result["after"]["merit"] if result["improved"] else None,
                    "candidate_rms_um": result["after"]["rms_um"]
                    if result["improved"]
                    else None,
                }
            )
            for key in ("dls", "orthogonal", "verification", "alternative"):
                if key in result:
                    runs[-1][key] = result.pop(key)
            if i == 0:
                best = result
            if result["improved"] and result["after"]["merit"] < best_merit:
                best = result
                best_merit = result["after"]["merit"]
                selected = i + 1
    else:
        if hammer:
            from scipy.stats import qmc

            lower, upper = np.asarray(bounds)
            anchor, radius = x, plan.hammer_radius
            # 每第三个起点从整个盒内分层抽样，其他起点围绕已复核的最优解。
            if plan.starts >= 3:
                design = qmc.LatinHypercube(d=len(x), rng=rng)
                global_points = qmc.scale(design.random(plan.starts // 3), lower, upper)
        for i in range(plan.starts):
            if i == 0:
                start = x
                origin = dict(kind="original")
            elif not hammer:
                start = rng.uniform(*bounds)
            elif (i+1) % 3 == 0:
                # 从未用分层起点中，优先走向离已访问起点和局部解最远的位置。
                known = [r["initial"] for r in runs] + [r["alternative"]["point"] for r in runs if r["alternative"]]
                distances = np.linalg.norm((global_points[:, None, :] - known)/(upper-lower), axis=2).min(axis=1)
                pick = int(np.argmax(distances))
                start = global_points[pick]
                global_points = np.delete(global_points, pick, axis=0)
                origin = dict(kind="latin_hypercube", separation=float(distances[pick]))
            else:
                span = radius * (upper-lower)
                start = rng.uniform(np.maximum(lower, anchor-span), np.minimum(upper, anchor+span))
                origin = dict(kind="local", radius=radius, parent=selected, center=anchor.tolist())
                # 全域探索未改善时，从新盆地的合格解朝当前最优解的反向外推。
                previous = runs[-1]
                if previous["origin"]["kind"] == "latin_hypercube" and previous["alternative"] and selected != i:
                    other = np.asarray(previous["alternative"]["point"])
                    delta = other-anchor
                    if np.linalg.norm(delta/(upper-lower)) > radius:
                        start = np.clip(start + delta*(1+rng.uniform()), lower, upper)
                        origin.update(extrapolated_from=i)
            result = _solve(lens, plan, x, start, bounds, before, rng, i + 1, record_trace)
            points.extend(result.pop("points"))
            runs.append(
                {
                    "initial": start.tolist(),
                    "solver_status": result["solver_status"],
                    "evaluations": result["evaluations"],
                    "invalid": result["invalid"],
                    "verification_evaluations": result["verification_evaluations"],
                    "converged": result["converged"],
                    "improved": result["improved"],
                    "candidate_merit": result["after"]["merit"] if result["improved"] else None,
                    "candidate_rms_um": result["after"]["rms_um"]
                    if result["improved"]
                    else None,
                }
            )
            for key in ("dls", "orthogonal", "verification", "alternative"):
                if key in result:
                    runs[-1][key] = result.pop(key)
            if i == 0:
                best = result
            if result["improved"] and result["after"]["merit"] < best_merit:
                best = result
                best_merit = result["after"]["merit"]
                selected = i + 1
            if hammer:
                run = runs[-1]
                if selected == i+1:
                    anchor = np.asarray(run["alternative"]["point"])
                    radius = max(plan.hammer_radius / 16, radius * 0.7)
                elif origin["kind"] == "local":
                    if run["alternative"] is None:
                        radius = max(plan.hammer_radius / 16, radius / 2)
                    else:
                        radius = min(1.0, radius * 1.5)
                run.update(origin=origin, incumbent=selected, incumbent_merit=(
                    best["after"]["merit"] if best["feasible"] else None
                ))
    for key in ("evaluations", "invalid", "verification_evaluations"):
        best[key] = sum(run[key] for run in runs)
    chosen_point = best.pop("chosen_point")
    if chosen_point is not None:
        chosen_point["selected"] = True
    return {
        **best,
        "method": plan.method,
        "search_rings": plan.search_rings,
        **({"trajectory": dict(labels=plan.variable_labels, points=points)} if record_trace else {}),
        **({"hammer": dict(search_budget=plan.starts * plan.max_evaluations,
                           per_start=plan.max_evaluations, initial_radius=plan.hammer_radius,
                           baseline_evaluations=1, search_rings=plan.search_rings,
                           verification_rings=plan.limits.verification_rings)}
           if hammer else {}),
        "seed": plan.seed,
        "runs": runs,
        "selected_start": selected,
        "variable_order": [
            *[dict(configuration="基准", **v.model_dump()) for v in plan.variables],
            *[dict(configuration=c.name, **o.model_dump(exclude_none=True)) for c, o in plan.local_variables],
        ],
    }


def _probe(lens, plan, point):
    try:
        candidate, settings = plan.at_point(lens, point)
        return candidate, summary(candidate, settings, plan.search_rings)
    except (ValueError, ArithmeticError) as exc:
        return None, str(exc)


def _solve(lens, plan, x, start, bounds, before, rng, run_number, record_trace):
    limits = plan.limits
    counts = {"evaluations": 0, "invalid": 0}
    points = []

    def record(stage, point, number, **result):
        sample = _optimization_point(plan, stage, point, start=run_number, evaluation=number, **result)
        if record_trace:
            points.append(sample)
            return sample

    requirements = [limits, *(c.local_limits(limits) for c in limits.configurations)]

    def residual(report):
        states = report.get("configurations")
        if not states:
            return single_residual(report, limits, 1)
        total = sum(s["weight"] for s in states)
        return np.concatenate([single_residual(s, local, math.sqrt(s["weight"]/total))
                               for s, local in zip(states, requirements, strict=True)])

    def single_residual(report, local, factor):
        target, tolerance = local.efl_mm, local.efl_tolerance_mm
        spot = "rms_um" if local.rms_axis == "radial" else f"rms_{local.rms_axis}_um"
        values = report["lines"]
        result = [r["residual"] * (100 if r["hard"] else factor) for r in report["operands"]]
        for line_no, v in enumerate(values):
            if target is not None:
                deviation = (v["efl_mm"] - target) / tolerance
                result.append(100 * max(0, abs(deviation) - 1) if local.operands else deviation)
            for field_no, f in enumerate(v["fields"]):
                weight = ((lens.wavelength_weights[line_no] if lens.wavelength_weights else 1)
                          * (lens.field_weights[field_no] if lens.field_weights else 1))
                result.extend(
                    [
                        *([] if local.operands else [factor * math.sqrt(weight) * f[spot] / plan.rms_scale_um]),
                        1e3
                        * max(
                            0.0, local.min_ray_fraction - f["arrived"] / f["launched"]
                        ),
                    ]
                )
                limit = local.rms_limit(f["field_deg"], f["field_number"])
                if limit is not None:
                    result.append(100 * max(0.0, f["rms_um"] / limit - 1))
                ratio = _distortion_ratio(f, local)
                if ratio is not None:
                    result.append(100 * max(0.0, ratio - 1))
                if local.min_mtf is not None:
                    for item in f["mtf"].values():
                        if item["value"] is None:
                            raise ValueError("缺少目标频率。")
                        result.append(100 * max(0.0, local.min_mtf - item["value"]))
        return np.array(result)

    size = len(residual(before))

    feasible_points = {}

    def evaluate(y, computed=None):
        progress(f"起点 {run_number}/{plan.starts} · 已评价", counts["evaluations"])
        counts["evaluations"] += 1
        try:
            candidate, report = computed if computed is not None else _probe(lens, plan, y)
            if candidate is None:
                raise ValueError(report)
            values = residual(report)
            if not np.isfinite(values).all():
                raise ValueError("优化残差非有限值。")
        except (ValueError, ArithmeticError) as exc:
            counts["invalid"] += 1
            record("搜索试算", y, counts["evaluations"], error=exc)
            raise
        record("搜索试算", y, counts["evaluations"], lens=candidate, report=report)
        return values, None if report["violations"] else report["merit"]

    def objective(y):
        try:
            values, merit = evaluate(y)
        except (ValueError, ArithmeticError):
            return np.full(size, 1e8)
        if merit is not None:
            feasible_points[tuple(y)] = merit
        return values

    if plan.method in ("dls", "hammer"):
        from concurrent.futures import ThreadPoolExecutor
        from . import compute_pool, jobs

        parallel = len(x) > 1 and not jobs.is_worker_process() and not compute_pool.is_inprocess_mode()
        if parallel:
            pool = compute_pool.get_pool()
            check = jobs.bound_cancel_check()

            def parallel_probe(point):
                return pool.run_callable("opticcopilot.design:_probe", lens, plan, point, cancel_check=check)

            with ThreadPoolExecutor(max_workers=min(pool.max_workers, len(x))) as executor:
                solution = damped_least_squares(evaluate, start, bounds, plan, feasible_points,
                                                batch=lambda probes: executor.map(parallel_probe, probes))
        else:
            solution = damped_least_squares(evaluate, start, bounds, plan, feasible_points)
    elif plan.method == "orthogonal":
        solution = orthogonal_descent(evaluate, start, bounds, plan, feasible_points)
    elif plan.method == "differential_evolution":

        def merit(y):
            errors = objective(y)
            return float(errors @ errors)

        solution = differential_evolution(
            merit,
            list(zip(*bounds, strict=True)),
            x0=start,
            rng=rng,
            popsize=5,
            maxiter=plan.max_evaluations // (5 * len(x)) - 1,
            polish=False,
        )
    else:
        # 在单位区间求导，避免高阶系数的数值差分步长超过整个可调区间。
        lower = np.asarray(bounds[0])
        width = np.asarray(bounds[1]) - lower
        solution = least_squares(
            lambda u: objective(lower + width * u),
            np.clip((start - lower) / width, 0, 1),
            bounds=(0, 1),
            max_nfev=plan.max_evaluations,
        )
        solution.x = lower + width * solution.x
    # 参数在边界内也可能违反光学要求。复核末点和粗采样下表现最好的可行点。
    candidate, after, chosen = lens, before, limits
    chosen_point = None
    checked = {}
    hammer = plan.method == "hammer"
    verification, alternative = [], None

    def consider(point, source):
        nonlocal candidate, after, chosen, alternative, chosen_point
        key = tuple(point)
        if key in checked:
            return checked[key]
        progress(f"起点 {run_number}/{plan.starts} · 复核", len(checked))
        if hammer:
            check = dict(source=source, point=list(map(float, point)))
            verification.append(check)
        try:
            design, settings = plan.at_point(lens, point)
            report = summary(design, settings)
        except (ValueError, ArithmeticError) as exc:
            record("加密复核", point, len(checked) + 1, error=exc, source=source)
            checked[key] = None
            if hammer:
                check.update(state="invalid", error=str(exc))
            return None
        sample = record("加密复核", point, len(checked) + 1, lens=design, report=report, source=source)
        # 回退二分可能命中已复核的点，仅缓存判定所需的状态。
        checked[key] = {"violations": report["violations"]}
        if hammer:
            check.update(state="fail" if report["violations"] else "pass",
                         violations=report["violations"], merit=report["merit"], rms_um=report["rms_um"])
            if not report["violations"] and (alternative is None or report["merit"] < alternative["merit"]):
                alternative = dict(index=len(verification), point=check["point"], merit=report["merit"],
                                   rms_um=report["rms_um"], lens=design.model_dump(),
                                   candidate_plan=plan.model_copy(update={"limits": settings}).model_dump()
                                   if plan.local_variables else None,
                                   configurations=[dict(name=c["name"], merit=c["merit"], rms_um=c["rms_um"])
                                                   for c in report.get("configurations", [])])
        if not report["violations"] and (
            after["violations"] or report["merit"] < after["merit"]
        ):
            candidate, after, chosen = design, report, settings
            chosen_point = sample
        return report

    final = consider(solution.x, "terminal")
    for point in sorted(feasible_points, key=feasible_points.get)[:4]:
        consider(point, "shortlist")
    if not before["violations"] and (final is None or final["violations"]):
        # 沿本次优化的位移回退。只接受在较密采样下验证通过的参数。
        lo, hi = 0.0, 1.0
        for _ in range(10):
            step = (lo + hi) / 2
            report = consider(x + (solution.x - x) * step, "backtrack")
            if report is not None and not report["violations"]:
                lo = step
            else:
                hi = step
    return {
        "candidate": candidate.model_dump(),
        "candidate_plan": plan.model_copy(update={"limits": chosen}).model_dump() if plan.local_variables else None,
        "points": points,
        "chosen_point": chosen_point,
        "before": before,
        "after": after,
        **counts,
        "converged": bool(solution.success)
        and counts["invalid"] < counts["evaluations"],
        **{k: solution[k] for k in ("dls", "orthogonal") if k in solution},
        **(dict(verification=verification, alternative=alternative) if hammer else {}),
        "solver_status": solution.status
        if plan.method == "least_squares"
        else solution.message,
        "solver_violations": final["violations"] if final else ["求解器末点无法复核"],
        "verification_evaluations": len(checked),
        "feasible": not after["violations"],
        "improved": not after["violations"]
        and (bool(before["violations"]) or after["merit"] < before["merit"]),
    }


def _covariance_factor(covariance, deviations):
    """在无量纲相关系数尺度上检查物理可行性，允许精确半正定矩阵。"""
    n = len(deviations)
    if len(covariance) != n or any(len(row) != n for row in covariance):
        raise ValueError("协方差矩阵的行列数必须等于误差项数。")
    sigma = np.array([d.sigma for d in deviations])
    matrix = np.asarray(covariance, dtype=float)
    correlation = matrix / sigma[:, None] / sigma[None, :]
    if not np.isfinite(correlation).all():
        raise ValueError("协方差矩阵在标准差尺度上必须为有限值。")
    if not np.allclose(np.diag(correlation), 1, rtol=1e-9, atol=1e-12):
        raise ValueError("协方差对角线必须等于对应误差项的 sigma²。")
    if not np.allclose(correlation, correlation.T, rtol=1e-9, atol=1e-12):
        raise ValueError("协方差矩阵必须对称。")
    eigenvalues, vectors = np.linalg.eigh((correlation + correlation.T) / 2)
    if eigenvalues[0] < -1e-10:
        raise ValueError("协方差矩阵必须半正定；给定误差相关关系不可实现。")
    # 仅舍去特征分解的浮点负零；秩亏矩阵（完全相关）仍可抽样。
    return sigma[:, None] * (vectors * np.sqrt(np.maximum(eigenvalues, 0)))


def _target_error_covariance(plan):
    if plan.covariance is not None:
        return np.asarray(plan.covariance, dtype=float)
    sigma = np.array([d.sigma for d in plan.deviations])
    groups = np.array([d.group for d in plan.deviations])
    correlation = np.eye(len(groups))
    shared = (groups[:, None] != 0) & (np.abs(groups[:, None]) == np.abs(groups[None, :]))
    signs = np.sign(groups)
    correlation[shared] = (signs[:, None] * signs[None, :])[shared]
    return correlation * sigma[:, None] * sigma[None, :]


class _ErrorStatistics:
    """所有实际制造偏差（包括几何无效工件）的在线样本统计，不依赖保留逐件数据。"""

    def __init__(self, plan):
        self.plan = plan
        self.n = 0
        self.bias = np.array([d.bias for d in plan.deviations])
        self.sigma = np.array([d.sigma for d in plan.deviations])
        self.mean = np.zeros(len(self.sigma))
        self.m2 = np.zeros((len(self.sigma), len(self.sigma)))

    def add(self, errors):
        z = (np.asarray(errors) - self.bias) / self.sigma
        self.n += 1
        delta = z - self.mean
        self.mean += delta / self.n
        self.m2 += np.outer(delta, z - self.mean)

    def report(self):
        target = _target_error_covariance(self.plan)
        out = {
            "mode": "covariance" if self.plan.covariance is not None else
                    "groups" if any(d.group for d in self.plan.deviations) else "independent",
            "count": self.n,
            "parameters": [{"surface": d.surface, "parameter": d.parameter} for d in self.plan.deviations],
            "target_mean": self.bias.tolist(),
            "target_std": self.sigma.tolist(),
            "target_covariance": target.tolist(),
            "target_correlation": (target / self.sigma[:, None] / self.sigma[None, :]).tolist(),
            "sample_mean": (self.bias + self.sigma * self.mean).tolist(),
            "sample_std": None, "sample_covariance": None, "sample_correlation": None,
        }
        if self.n > 1:
            covariance = (self.m2 + self.m2.T) / (2 * (self.n - 1))
            std = np.sqrt(np.maximum(np.diag(covariance), 0))
            denom = std[:, None] * std[None, :]
            correlation = np.divide(covariance, denom, out=np.zeros_like(covariance), where=denom > 0)
            out.update(
                sample_std=(std * self.sigma).tolist(),
                sample_covariance=(covariance * self.sigma[:, None] * self.sigma[None, :]).tolist(),
                sample_correlation=[[float(correlation[i, j]) if denom[i, j] > 0 else None
                                     for j in range(len(std))] for i in range(len(std))],
            )
        return out


def _draw_errors(rng, deviations, factor=None):
    if factor is not None:
        return (np.array([d.bias for d in deviations]) + factor @ rng.standard_normal(len(deviations))).tolist()
    groups = {}
    values = []
    for d in deviations:
        group = abs(d.group)
        if group and group in groups:
            z = groups[group]
        else:
            # 三种分布均按单位标准差归一，sigma 始终是实际标准差。
            if d.distribution == "uniform":
                z = rng.uniform(-math.sqrt(3), math.sqrt(3))
            elif d.distribution == "triangular":
                z = rng.triangular(-math.sqrt(6), 0, math.sqrt(6))
            else:
                z = rng.standard_normal()
            if group:
                groups[group] = z
        values.append(d.bias + d.sigma * (-z if d.group < 0 else z))
    return values


def _apply_compensators(lens, limits, compensators, centers, shifts):
    shared_params, shared_vals = [], []
    config_deltas: dict[str, list[tuple[Compensator, float]]] = {}
    for comp, center, shift in zip(compensators, centers, shifts, strict=True):
        if not shift:
            continue
        if comp.configuration is None:
            if comp.parameter in ("radius", "radius_x") and center * (center + shift) <= 0:
                raise ValueError("补偿后的半径跨越零。")
            shared_params.append(comp)
            shared_vals.append(center + shift)
        else:
            config_deltas.setdefault(comp.configuration.strip(), []).append((comp, float(shift)))
    variant = modified(lens, shared_params, shared_vals) if shared_params else lens
    if not config_deltas:
        return variant, limits
    adj_limits = limits.model_copy(deep=True)
    for cfg in adj_limits.configurations:
        items = config_deltas.get(cfg.name.strip())
        if not items:
            continue
        for comp, delta in items:
            existing = next(
                (o for o in cfg.offsets if o.surface == comp.surface and o.parameter == comp.parameter and o.group_end is None),
                None,
            )
            if existing is not None:
                existing.delta = float(existing.delta) + delta
            else:
                cfg.offsets.append(Offset(surface=comp.surface, parameter=comp.parameter, delta=delta))
    return variant, adj_limits


def _adjust(lens, limits, compensator, rings, replay=False, *, allow_decentered=False):
    """支持单补偿器网格搜索与多补偿器有界联合装调。优先可行，再比较评价函数。"""
    comps = (
        list(compensator) if isinstance(compensator, (list, tuple))
        else ([compensator] if compensator is not None else [])
    )
    centers = [c.read(lens) for c in comps]
    use_decentered = allow_decentered or not lens.is_coaxial
    best = best_key = None
    incomplete = []
    trials = []

    def evaluate_shifts(raw_shifts, is_initial=False):
        nonlocal best, best_key
        q_shifts = [c.quantize(s) for c, s in zip(comps, raw_shifts, strict=True)] if comps else []
        shift0 = q_shifts[0] if q_shifts else 0.0
        try:
            variant, adj_limits = _apply_compensators(lens, limits, comps, centers, q_shifts) if any(q_shifts) else (lens, limits)
        except ValueError as exc:
            entry = dict(shift=shift0, state="invalid", error=str(exc)[:400])
            if len(comps) > 1:
                entry["shifts"] = q_shifts
            trials.append(entry)
            return 1e18
        try:
            report = summary(variant, adj_limits, rings, allow_decentered=use_decentered or not variant.is_coaxial)
        except InvalidConfiguration as exc:
            entry = dict(shift=shift0, state="invalid", error=str(exc)[:400])
            if len(comps) > 1:
                entry["shifts"] = q_shifts
            trials.append(entry)
            return 1e18
        except (ValueError, ArithmeticError) as exc:
            entry = dict(shift=shift0, state="unknown", error=str(exc)[:400])
            if len(comps) > 1:
                entry["shifts"] = q_shifts
            trials.append(entry)
            incomplete.append(str(exc))
            return 1e18
        fail = bool(report["violations"])
        entry = dict(shift=shift0, state="fail" if fail else "pass",
                     merit=report["merit"], rms_um=report["rms_um"],
                     reason=next(iter(report["violations"]), None))
        if len(comps) > 1:
            entry["shifts"] = q_shifts
        trials.append(entry)
        if replay and is_initial:
            trials[0]["report"] = report
        key = (fail, report["merit"], sum(abs(s) for s in q_shifts))
        if best_key is None or key < best_key:
            best_key = key
            best = dict(lens=variant, report=report, state=entry["state"], shift=shift0, shifts=q_shifts)
        return float(report["merit"]) + (1e6 if fail else 0.0)

    if not comps:
        evaluate_shifts([], is_initial=True)
    elif len(comps) == 1 and comps[0].span is not None and comps[0].configuration is None:
        c0 = comps[0]
        points = [0.0]
        for i in range(1, c0.steps + 1):
            delta = c0.span * i / c0.steps
            points.extend([-delta, delta])
        seen = set()
        for idx, sh in enumerate(points):
            q = c0.quantize(sh)
            if idx > 0 and q in seen:
                continue
            seen.add(q)
            if idx > 0:
                progress("补偿器搜索", len(trials), len(points))
            evaluate_shifts([q], is_initial=(idx == 0))
    else:
        cache: dict[tuple[float, ...], float] = {}
        bounds = [c.bounds_pair for c in comps]
        budget = min(120, 24 * len(comps) + 16)

        def objective(vec):
            q = tuple(c.quantize(v) for c, v in zip(comps, vec, strict=True))
            if q in cache:
                return cache[q]
            if len(trials) > 0:
                progress("多补偿器联合装调", len(trials), budget)
            val = evaluate_shifts(list(q), is_initial=(len(trials) == 0))
            cache[q] = val
            return val

        objective([0.0] * len(comps))
        minimize(
            objective,
            np.zeros(len(comps), dtype=float),
            method="Powell",
            bounds=bounds,
            options={"maxfev": budget, "xtol": 1e-4, "ftol": 1e-4},
        )

    if best is None and not incomplete:
        return dict(state="invalid", error=trials[0]["error"], positions=trials)
    if best is None or best["state"] == "fail" and incomplete:
        return dict(state="unknown", error=incomplete[0][:400], positions=trials)
    return dict(best, positions=trials)


def _uses_non_coaxial_tolerance(plan) -> bool:
    return (
        any(d.parameter in NON_COAXIAL_TOL_PARAMS for d in plan.deviations)
        or any(c.parameter in DECENTER_TILT_PARAMS for c in plan.active_compensators())
    )


def _check_decentered_limits(limits):
    if limits.efl_mm is not None or limits.max_distortion_pct is not None or limits.min_mtf is not None or limits.frequency_lp_mm is not None:
        raise ValueError("含偏心、倾斜、楔形或面形不规则度公差时，扰动后为非同轴或非旋转对称光路，请移除同轴焦距、畸变和 FFT MTF 约束，改用几何 RMS、通光比例或实光线评价行。")
    for cfg in limits.configurations:
        if cfg.efl_mm is not None or cfg.max_distortion_pct is not None or cfg.min_mtf is not None or cfg.frequency_lp_mm is not None:
            raise ValueError(f"结构 {cfg.name} 在含偏心/倾斜/楔形公差时不支持同轴焦距、畸变或 FFT MTF 约束。")


def _trial(lens, plan, x, errors, index, replay=False, *, allow_decentered=False):
    row = dict(sample=index, errors=errors)
    try:
        values = x + errors
        for d, a, b in zip(plan.deviations, x, values, strict=True):
            if d.parameter in ("radius", "radius_x") and a*b <= 0:
                raise ValueError(f"面 {d.surface} 制造后的曲率半径跨越零。")
        piece = modified(lens, plan.deviations, values)
    except ValueError as exc:
        return dict(row, state="invalid", raw_state="invalid", error=str(exc)[:400])
    comps = plan.active_compensators()
    result = _adjust(piece, plan.limits, comps, 8, replay, allow_decentered=allow_decentered)
    raw = result["positions"][0]
    row.update(state=result["state"], raw_state=raw["state"], raw_merit=raw.get("merit"),
               missing_positions=sum(p["state"] == "unknown" for p in result["positions"]))
    if replay:
        row.update(unadjusted=piece.model_dump(), positions=result["positions"],
                   raw_report=raw.pop("report", None))
    if result["state"] in ("unknown", "invalid"):
        return dict(row, error=result["error"])
    report = result["report"]
    row.update(shift=result["shift"], merit=report["merit"], rms_um=report["rms_um"],
               reason=next(iter(report["violations"]), None))
    if len(comps) > 1:
        row["shifts"] = result.get("shifts", [])
    if replay:
        row.update(adjusted=result["lens"].model_dump(), report=report)
    return row


def manufacturing_lens(lens):
    # 光学求解确定名义制造尺寸。误差传播时，只有指定的装调补偿器能重新调焦。
    mechanical = [r for r in lens.solves if r.kind in ("pickup", "material", "length", "edge")]
    return lens.model_copy(update={"solves": mechanical})


def tolerance_inputs(lens, plan):
    plan.limits.check_configurations(lens)
    config_names = {c.name.strip() for c in plan.limits.configurations}
    for comp in plan.active_compensators():
        comp.read(lens)
        if comp.configuration is not None:
            if comp.configuration.strip() not in config_names:
                raise ValueError(f"补偿器指定的结构「{comp.configuration}」不在当前结构表中。")
            if comp.parameter in DECENTER_TILT_PARAMS:
                raise ValueError("结构专属补偿器暂仅支持常规面参数（如 gap、radius），偏心/倾斜请设为全结构共享。")
    if _uses_non_coaxial_tolerance(plan):
        if lens.aperture_type in ("imageFNO", "workingFNO"):
            raise ValueError("含偏心、倾斜、楔形或面形不规则度公差时，孔径类型不能为 imageFNO / workingFNO，请先改用 EPD、浮动光阑、物方 NA 或物方锥角。")
        _check_decentered_limits(plan.limits)
    return initial(lens, plan.deviations)


def replay_trial(lens: Lens, spec: TrialReplay):
    plan = spec.plan
    allow_decentered = _uses_non_coaxial_tolerance(plan)
    if not allow_decentered:
        require_coaxial(lens, "同轴公差单件复算", allow_toroidal=True)
    require_transmissive(lens, "公差单件复算")
    lens = manufacturing_lens(lens)
    if spec.sample > plan.trials:
        raise ValueError("样本号超过本次抽样次数。")
    rng = np.random.default_rng(plan.seed)
    x = tolerance_inputs(lens, plan)
    factor = _covariance_factor(plan.covariance, plan.deviations) if plan.covariance is not None else None
    for i in range(spec.sample):
        if i % 500 == 0:
            progress("定位公差样本", i, spec.sample)
        errors = _draw_errors(rng, plan.deviations, factor)
    return _trial(lens, plan, x, errors, spec.sample, replay=True, allow_decentered=allow_decentered)


def tolerance(lens: Lens, plan: Tolerance):
    allow_decentered = _uses_non_coaxial_tolerance(plan)
    if not allow_decentered:
        require_coaxial(lens, "同轴公差分析", allow_toroidal=True)
    require_transmissive(lens, "公差分析")
    nominal = lens
    lens = manufacturing_lens(lens)
    rng = np.random.default_rng(plan.seed)
    x = tolerance_inputs(lens, plan)
    comps = plan.active_compensators()
    n = plan.trials
    factor = _covariance_factor(plan.covariance, plan.deviations) if plan.covariance is not None else None
    statistics = _ErrorStatistics(plan)
    passed = failed = invalid = raw_passed = raw_unknown = rescued = incomplete = 0
    merits, errors, samples, shifts, multi_shifts = [], [], [], [], []
    for i in range(n):
        progress("蒙特卡洛", i, n)
        draw = _draw_errors(rng, plan.deviations, factor)
        statistics.add(draw)
        row = _trial(lens, plan, x, draw, i+1, allow_decentered=allow_decentered)
        if plan.keep_samples:
            samples.append(row)
        raw_passed += row["raw_state"] == "pass"
        raw_unknown += row["raw_state"] == "unknown"
        incomplete += bool(row.get("missing_positions"))
        if row["state"] == "pass":
            passed += 1
            rescued += row["raw_state"] == "fail"
        elif row["state"] in ("fail", "invalid"):
            failed += 1
            invalid += row["state"] == "invalid"
        elif len(errors) < 5:
            errors.append({"sample": i+1, "error": row["error"]})
        if "merit" in row:
            merits.append(row["merit"])
            shifts.append(row["shift"])
            if len(comps) > 1 and "shifts" in row:
                multi_shifts.append(row["shifts"])
    unknown = n - passed - failed
    out = dict(frozen_solves=[r.model_dump() for r in nominal.solves if r not in lens.solves],
               seed=plan.seed, trials=n, passed=passed, failed=failed, unknown=unknown,
               error_statistics=statistics.report(),
               errors=errors, invalid=invalid, yield_fraction=None, wilson95=None,
               possible_range=[passed/n, (passed+unknown)/n], raw_passed=raw_passed,
               raw_unknown=raw_unknown, rescued=rescued, incomplete_searches=incomplete)
    if plan.keep_samples:
        out["samples"] = samples
    if len(comps) == 1 and shifts:
        values, counts = np.unique(shifts, return_counts=True)
        out["adjustments"] = dict(values=values.tolist(), counts=counts.tolist())
    elif len(comps) > 1 and multi_shifts:
        arr = np.asarray(multi_shifts, dtype=float)
        out["compensator_summary"] = [
            {
                "surface": c.surface,
                "parameter": c.parameter,
                "configuration": c.configuration,
                "bounds": list(c.bounds_pair),
                "resolution": c.resolution,
                "min": float(np.min(arr[:, j])),
                "median": float(np.median(arr[:, j])),
                "max": float(np.max(arr[:, j])),
                "std": float(np.std(arr[:, j])),
            }
            for j, c in enumerate(comps)
        ]
    if merits:
        counts, edges = np.histogram(merits, bins=min(40, math.ceil(math.sqrt(len(merits)))))
        out["histogram"] = {"counts": counts.tolist(), "edges": edges.tolist(),
                            "percentiles": np.percentile(merits, [5, 50, 95]).tolist(),
                            "cdf": (counts.cumsum()/len(merits)).tolist()}
    if not unknown:
        p = passed / n
        z = 1.959963984540054
        center = (p + z*z/(2*n)) / (1 + z*z/n)
        half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / (1 + z*z/n)
        out.update(yield_fraction=p, wilson95=[max(0.0, center-half), min(1.0, center+half)])
    return out


class Scan(Model):
    variable: Variable
    limits: Limits = Field(default_factory=Limits)
    points: int = Field(default=21, ge=2, le=201)


def _sample(lens, parameter, value, limits, compensator=None, *, allow_decentered=False):
    row = {"value": float(value)}
    try:
        if isinstance(parameter, Deviation) and parameter.parameter in ("radius", "radius_x") and parameter.read(lens)*value <= 0:
            raise ValueError("扰动半径跨越零。")
        variant = modified(lens, [parameter], [value])
    except ValueError as exc:
        return dict(row, state="invalid", error=str(exc))
    try:
        result = _adjust(variant, limits, compensator, limits.verification_rings, allow_decentered=allow_decentered)
        if result["state"] in ("unknown", "invalid"):
            return dict(row, state=result["state"], error=result["error"])
        report = result["report"]
        row.update(shift=result["shift"], positions=result["positions"])
        if result.get("shifts") and len(result["shifts"]) > 1:
            row["shifts"] = result["shifts"]
    except (ValueError, ArithmeticError) as exc:
        return dict(row, state="unknown", error=str(exc))
    return dict(row, state="fail" if report["violations"] else "pass",
                merit=report["merit"], rms_um=report["rms_um"],
                violations=report["violations"], operands=report["operands"])


def scan(lens: Lens, spec: Scan):
    require_coaxial(lens, "同轴参数扫描", allow_toroidal=True)
    require_transmissive(lens, "参数扫描")
    v = spec.variable
    v.read(lens)
    spec.limits.check_fields(lens)
    if v.lower >= v.upper or v.parameter in ("radius", "radius_x") and v.lower <= 0 <= v.upper:
        raise ValueError("扫描范围必须递增，曲率半径不可跨零。")
    samples = []
    for i, x in enumerate(np.linspace(v.lower, v.upper, spec.points)):
        progress("变量扫描", i, spec.points)
        samples.append(_sample(lens, v, x, spec.limits))
    best = min((r for r in samples if r["state"] == "pass"),
               key=lambda row: row["merit"], default=None)
    return {"variable": v.model_dump(), "samples": samples, "best": best, "rings": spec.limits.verification_rings}


def _rss_budget(nominal: dict, rows: list[dict]) -> dict:
    nom_merit = float(nominal["merit"])
    nom_rms = nominal.get("rms_um")
    deg_sq = 0.0
    abs_sq = 0.0
    rms_sq = 0.0
    valid = 0
    scored = []
    for idx, row in enumerate(rows, 1):
        deg = row.get("degradation")
        w_abs = row.get("max_abs_change")
        w_rms = row.get("rms_change_um")
        if w_abs is not None:
            valid += 1
            abs_sq += float(w_abs) ** 2
        if deg is not None:
            deg_sq += float(deg) ** 2
        if w_rms is not None:
            rms_sq += float(w_rms) ** 2
        score = float(deg) if deg is not None else (float(w_abs) if w_abs is not None else -1.0)
        scored.append((idx, row, score))
    denom = deg_sq if deg_sq > 0 else abs_sq
    ranked = sorted([item for item in scored if item[2] >= 0], key=lambda item: item[2], reverse=True)
    top_contributors = []
    cum_pct = 0.0
    for rank, (idx, row, _) in enumerate(ranked, 1):
        val = float(row["degradation"]) if deg_sq > 0 and row.get("degradation") is not None else float(row.get("max_abs_change") or 0.0)
        pct = (val * val / denom * 100.0) if denom > 0 else 0.0
        cum_pct = min(100.0, cum_pct + pct)
        row["contribution_pct"] = pct
        row["rank"] = rank
        if rank <= 10:
            top_contributors.append({
                "rank": rank,
                "index": idx,
                "surface": row["surface"],
                "end_surface": row.get("end_surface"),
                "zernike_j": row.get("zernike_j"),
                "parameter": row["parameter"],
                "sigma": row["sigma"],
                "degradation": row.get("degradation"),
                "max_abs_change": row.get("max_abs_change"),
                "rms_change_um": row.get("rms_change_um"),
                "contribution_pct": pct,
                "cumulative_pct": cum_pct,
            })
    rss_deg = math.sqrt(deg_sq)
    rss_abs = math.sqrt(abs_sq)
    rss_rms = math.sqrt(rms_sq)
    return {
        "nominal_merit": nom_merit,
        "nominal_rms_um": float(nom_rms) if nom_rms is not None else None,
        "rss_degradation": rss_deg,
        "rss_abs_change": rss_abs,
        "predicted_merit": nom_merit + rss_deg,
        "rss_rms_change_um": rss_rms,
        "predicted_rms_um": (float(nom_rms) + rss_rms) if nom_rms is not None else None,
        "valid_count": valid,
        "total_count": len(rows),
        "top_contributors": top_contributors,
    }


def sensitivity(lens: Lens, spec: Sensitivity):
    allow_decentered = _uses_non_coaxial_tolerance(spec)
    if not allow_decentered:
        require_coaxial(lens, "同轴灵敏度分析", allow_toroidal=True)
    require_transmissive(lens, "灵敏度分析")
    lens = manufacturing_lens(lens)
    center = tolerance_inputs(lens, spec)
    comps = spec.active_compensators()
    adjusted = _adjust(lens, spec.limits, comps, spec.limits.verification_rings, allow_decentered=allow_decentered)
    if adjusted["state"] in ("unknown", "invalid"):
        raise ValueError("名义设计无法评价，" + adjusted["error"])
    nominal = adjusted["report"]
    nom_merit = float(nominal["merit"])
    nom_rms = nominal.get("rms_um")
    rows = []
    for d, x in zip(spec.deviations, center, strict=True):
        progress("灵敏度", len(rows), len(spec.deviations))
        sides = [_sample(lens, d, x + sign * d.sigma, spec.limits, comps, allow_decentered=allow_decentered) for sign in (-1, 1)]
        slope = worst = delta_m = delta_p = degradation = rms_change = None
        if "merit" in sides[0]:
            delta_m = float(sides[0]["merit"]) - nom_merit
        if "merit" in sides[1]:
            delta_p = float(sides[1]["merit"]) - nom_merit
        if delta_m is not None and delta_p is not None:
            slope = (sides[1]["merit"] - sides[0]["merit"]) / (2 * d.sigma)
            worst = max(abs(delta_m), abs(delta_p))
            degradation = max(0.0, delta_m, delta_p)
        elif delta_m is not None or delta_p is not None:
            avail = [v for v in (delta_m, delta_p) if v is not None]
            worst = max(abs(v) for v in avail)
            degradation = max(0.0, *avail)
        if nom_rms is not None:
            rms_diffs = [abs(float(s["rms_um"]) - float(nom_rms)) for s in sides if s.get("rms_um") is not None]
            if rms_diffs:
                rms_change = max(rms_diffs)
        rows.append({
            **d.model_dump(),
            "minus": sides[0],
            "plus": sides[1],
            "delta_minus": delta_m,
            "delta_plus": delta_p,
            "slope": slope,
            "max_abs_change": worst,
            "degradation": degradation,
            "rms_change_um": rms_change,
            "contribution_pct": None,
            "rank": None,
        })
    rss = _rss_budget(nominal, rows)
    out = {"nominal": nominal, "nominal_shift": adjusted["shift"], "rows": rows, "rss": rss}
    if len(comps) > 1:
        out["nominal_shifts"] = adjusted.get("shifts", [])
    return out


class InverseSensitivity(Sensitivity):
    mode: Literal["increment", "limit"] = Field(default="increment", description="increment 按允许恶化增量反推，limit 按目标评价上限反推")
    max_change: Positive | None = Field(default=None, description="mode=increment 时单项允许的最大评价函数增量")
    target_merit: Positive | None = Field(default=None, description="mode=limit 时单项允许的评价函数上限")
    max_scale: float = Field(default=5.0, gt=1.0, le=50.0, description="反推公差相对当前 σ 的最大放宽倍数")
    min_scale: float = Field(default=0.05, gt=0.0, lt=1.0, description="反推公差相对当前 σ 的最小收紧倍数")
    rtol: float = Field(default=0.02, gt=1e-4, lt=0.2, description="寻根相对容差")

    @model_validator(mode="after")
    def check_target(self):
        if self.mode == "increment" and self.max_change is None:
            raise ValueError("逆灵敏度增量模式（increment）必须指定 max_change。")
        if self.mode == "limit" and self.target_merit is None:
            raise ValueError("逆灵敏度上限模式（limit）必须指定 target_merit。")
        return self


def _solve_inverse_side(lens, d, x0, sign, target_merit, limits, comps, allow_decentered, min_scale, max_scale, rtol):
    cache: dict[float, dict] = {}

    def eval_alpha(alpha: float) -> tuple[float, dict]:
        key = round(float(alpha), 10)
        if key not in cache:
            cache[key] = _sample(lens, d, x0 + sign * float(alpha) * d.sigma, limits, comps, allow_decentered=allow_decentered)
        res = cache[key]
        if "merit" not in res:
            return float("inf"), res
        return float(res["merit"]) - target_merit, res

    def bisect_root(lo: float, hi: float) -> float:
        for _ in range(18):
            mid = 0.5 * (lo + hi)
            if (hi - lo) <= max(rtol * max(lo, 1e-12), 1e-6):
                return lo
            val_m, _ = eval_alpha(mid)
            if val_m <= 0.0:
                lo = mid
            else:
                hi = mid
        return lo

    f1, r1 = eval_alpha(1.0)
    if f1 <= 0.0:
        f_hi, r_hi = eval_alpha(max_scale)
        if f_hi <= 0.0:
            return max_scale * d.sigma, "at_max_bound", r_hi
        lo, hi = 1.0, max_scale
        if math.isfinite(f_hi) and math.isfinite(f1) and f1 < 0.0 < f_hi:
            try:
                alpha_star = float(brentq(lambda a: eval_alpha(a)[0], lo, hi, rtol=rtol, maxiter=20))
            except (ValueError, RuntimeError):
                alpha_star = bisect_root(lo, hi)
        else:
            alpha_star = bisect_root(lo, hi)
        _, r_star = eval_alpha(alpha_star)
        return alpha_star * d.sigma, "solved", r_star
    else:
        f_lo, r_lo = eval_alpha(min_scale)
        if f_lo > 0.0:
            return min_scale * d.sigma, "at_min_bound", r_lo
        lo, hi = min_scale, 1.0
        if math.isfinite(f_lo) and math.isfinite(f1) and f_lo < 0.0 < f1:
            try:
                alpha_star = float(brentq(lambda a: eval_alpha(a)[0], lo, hi, rtol=rtol, maxiter=20))
            except (ValueError, RuntimeError):
                alpha_star = bisect_root(lo, hi)
        else:
            alpha_star = bisect_root(lo, hi)
        _, r_star = eval_alpha(alpha_star)
        return alpha_star * d.sigma, "solved", r_star


def inverse_sensitivity(lens: Lens, spec: InverseSensitivity):
    allow_decentered = _uses_non_coaxial_tolerance(spec)
    if not allow_decentered:
        require_coaxial(lens, "同轴逆灵敏度分析", allow_toroidal=True)
    require_transmissive(lens, "逆灵敏度分析")
    lens = manufacturing_lens(lens)
    center = tolerance_inputs(lens, spec)
    comps = spec.active_compensators()
    adjusted = _adjust(lens, spec.limits, comps, spec.limits.verification_rings, allow_decentered=allow_decentered)
    if adjusted["state"] in ("unknown", "invalid"):
        raise ValueError("名义设计无法评价，" + adjusted["error"])
    nominal = adjusted["report"]
    nom_merit = float(nominal["merit"])
    if spec.mode == "increment":
        allowed_change = float(spec.max_change)
        target_merit = nom_merit + allowed_change
    else:
        target_merit = float(spec.target_merit)
        if target_merit <= nom_merit:
            raise ValueError(f"目标评价上限 {target_merit:g} 必须大于名义评价值 {nom_merit:g}。")
        allowed_change = target_merit - nom_merit
    rows = []
    recommended_deviations = []
    tightened = loosened = 0
    for d, x in zip(spec.deviations, center, strict=True):
        progress("逆灵敏度", len(rows), len(spec.deviations))
        m_lim, m_stat, m_res = _solve_inverse_side(
            lens, d, x, -1, target_merit, spec.limits, comps, allow_decentered,
            spec.min_scale, spec.max_scale, spec.rtol,
        )
        p_lim, p_stat, p_res = _solve_inverse_side(
            lens, d, x, +1, target_merit, spec.limits, comps, allow_decentered,
            spec.min_scale, spec.max_scale, spec.rtol,
        )
        rec_sigma = min(m_lim, p_lim)
        ratio = rec_sigma / d.sigma
        if rec_sigma < d.sigma * (1.0 - 1e-6):
            tightened += 1
        elif rec_sigma > d.sigma * (1.0 + 1e-6):
            loosened += 1
        delta_m = (float(m_res["merit"]) - nom_merit) if "merit" in m_res else None
        delta_p = (float(p_res["merit"]) - nom_merit) if "merit" in p_res else None
        avail = [v for v in (delta_m, delta_p) if v is not None]
        worst = max((abs(v) for v in avail), default=None)
        degradation = max(0.0, *avail) if avail else None
        nom_rms = nominal.get("rms_um")
        rms_diffs = [abs(float(s["rms_um"]) - float(nom_rms)) for s in (m_res, p_res) if nom_rms is not None and s.get("rms_um") is not None]
        row = {
            **d.model_dump(),
            "minus_limit": m_lim,
            "plus_limit": p_lim,
            "minus_status": m_stat,
            "plus_status": p_stat,
            "minus": m_res,
            "plus": p_res,
            "recommended_sigma": rec_sigma,
            "scale_ratio": ratio,
            "tightened": rec_sigma < d.sigma * (1.0 - 1e-6),
            "max_abs_change": worst,
            "degradation": degradation,
            "rms_change_um": max(rms_diffs) if rms_diffs else None,
            "contribution_pct": None,
            "rank": None,
        }
        rows.append(row)
        recommended_deviations.append({**d.model_dump(), "sigma": round(rec_sigma, 8)})
    rss = _rss_budget(nominal, rows)
    out = {
        "mode": spec.mode,
        "nominal": nominal,
        "nominal_shift": adjusted["shift"],
        "target_merit": target_merit,
        "allowed_change": allowed_change,
        "rows": rows,
        "rss": rss,
        "recommended_deviations": recommended_deviations,
        "tightened_count": tightened,
        "loosened_count": loosened,
    }
    if len(comps) > 1:
        out["nominal_shifts"] = adjusted.get("shifts", [])
    return out


WIZARD_GRADES = {
    "commercial": {
        "label": "商业级（Commercial）",
        "radius_pct": 0.002,
        "radius_min_mm": 0.02,
        "thickness_mm": 0.10,
        "air_gap_mm": 0.10,
        "irregularity_fringes": 1.0,
        "element_decenter_mm": 0.05,
        "element_tilt_deg": 0.05,
        "index_nd": 0.001,
        "abbe_vd_pct": 0.8,
        "comp_span_mm": 0.5,
    },
    "precision": {
        "label": "精密级（Precision）",
        "radius_pct": 0.001,
        "radius_min_mm": 0.01,
        "thickness_mm": 0.05,
        "air_gap_mm": 0.05,
        "irregularity_fringes": 0.5,
        "element_decenter_mm": 0.025,
        "element_tilt_deg": 0.02,
        "index_nd": 0.0005,
        "abbe_vd_pct": 0.5,
        "comp_span_mm": 0.25,
    },
    "high_precision": {
        "label": "高精度级（High Precision）",
        "radius_pct": 0.0005,
        "radius_min_mm": 0.005,
        "thickness_mm": 0.02,
        "air_gap_mm": 0.02,
        "irregularity_fringes": 0.2,
        "element_decenter_mm": 0.01,
        "element_tilt_deg": 0.01,
        "index_nd": 0.0002,
        "abbe_vd_pct": 0.2,
        "comp_span_mm": 0.15,
    },
}


class ToleranceWizard(Model):
    grade: Literal["commercial", "precision", "high_precision"] = "precision"
    distribution: Literal["normal", "uniform", "triangular"] = "normal"
    include_radius: bool = True
    include_thickness: bool = True
    include_melt: bool = True
    include_element_decenter: bool = True
    include_element_tilt: bool = True
    include_irregularity: bool = False
    add_compensator: bool = True


def tolerance_wizard(lens: Lens, spec: ToleranceWizard):
    require_transmissive(lens, "公差向导")
    mfg = manufacturing_lens(lens)
    preset = WIZARD_GRADES[spec.grade]
    elements = optical_elements(mfg)
    deviations: list[dict] = []
    skipped: list[str] = []

    def add_item(**kw):
        row = Deviation(distribution=spec.distribution, **kw)
        row.read(mfg)
        deviations.append(row.model_dump())

    for i, s in enumerate(mfg.surfaces, 1):
        if s.is_coordinate_break:
            continue
        is_glass = not s.is_mirror and s.n is not None and not (isinstance(s.n, (int, float)) and s.n == 1)
        if spec.include_radius and s.radius is not None and not mfg.is_solved(i, "radius"):
            sig = max(preset["radius_min_mm"], abs(float(s.radius)) * preset["radius_pct"])
            add_item(surface=i, parameter="radius", sigma=round(sig, 5))
        if spec.include_thickness and i < len(mfg.surfaces) and not mfg.is_solved(i, "gap"):
            sig = preset["thickness_mm"] if is_glass else preset["air_gap_mm"]
            add_item(surface=i, parameter="gap", sigma=sig)
        if spec.include_melt and is_glass:
            add_item(surface=i, parameter="index_nd", sigma=preset["index_nd"])
            if not isinstance(s.n, (int, float)):
                add_item(surface=i, parameter="abbe_vd_pct", sigma=preset["abbe_vd_pct"])
        if spec.include_irregularity:
            if s.is_toroidal or s.is_polynomial or s.is_q or any(s.asphere) or (s.is_zernike and s.zernike_type != "fringe"):
                skipped.append(f"S{i} 非标准球面/圆锥面，跳过 TIRR 面形不规则度。")
            elif s.clear and s.clear > 0:
                add_item(surface=i, parameter="irregularity_fringes", sigma=preset["irregularity_fringes"])

    for elem in elements:
        s_start, s_end = elem["surfaces"][0], elem["surfaces"][-1]
        if spec.include_element_decenter:
            add_item(surface=s_start, end_surface=s_end, parameter="element_decenter_x_mm", sigma=preset["element_decenter_mm"])
            add_item(surface=s_start, end_surface=s_end, parameter="element_decenter_y_mm", sigma=preset["element_decenter_mm"])
        if spec.include_element_tilt:
            add_item(surface=s_start, end_surface=s_end, parameter="element_tilt_x_deg", sigma=preset["element_tilt_deg"])
            add_item(surface=s_start, end_surface=s_end, parameter="element_tilt_y_deg", sigma=preset["element_tilt_deg"])

    compensators: list[dict] = []
    if spec.add_compensator:
        last_idx = next((k for k in range(len(mfg.surfaces), 0, -1) if not mfg.surfaces[k - 1].is_coordinate_break and not mfg.is_solved(k, "gap")), None)
        if last_idx is not None:
            compensators.append(Compensator(surface=last_idx, parameter="gap", span=preset["comp_span_mm"]).model_dump())

    uses_non_coaxial = spec.include_element_decenter or spec.include_element_tilt or spec.include_irregularity
    notes = []
    if uses_non_coaxial:
        notes.append("包含元件偏心/倾斜或面形不规则度，运行公差或灵敏度时请使用几何 RMS、通光比例或实光线评价行（自动避开同轴焦距/畸变/FFT MTF 硬约束）。")
        if mfg.aperture_type in ("imageFNO", "workingFNO"):
            notes.append("当前镜头孔径类型为 imageFNO/workingFNO，运行非同轴公差前请改为 EPD 或浮动光阑。")
    if len(deviations) > 120:
        deviations = deviations[:120]
        notes.append("生成的公差项超过 120 项上限，已截断至前 120 项，可按需精简。")

    return {
        "grade": spec.grade,
        "grade_label": preset["label"],
        "elements": elements,
        "deviations": deviations,
        "compensators": compensators,
        "skipped": skipped,
        "uses_non_coaxial": uses_non_coaxial,
        "notes": notes,
    }


class GlassOffer(Model):
    glass: Glass
    available: bool | None = None
    unit_cost: float | None = Field(default=None, ge=0)
    source: str = Field(min_length=1, max_length=300, pattern=r"\S")


class GlassConstraints(Model):
    catalogs: list[str] = Field(default_factory=list, max_length=50)
    require_available: bool = False
    max_unit_cost: float | None = Field(default=None, ge=0)
    cost_basis: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"\S",
                                  description="同一报价货币与计价单位，例如 CNY/件")
    offers: list[GlassOffer] = Field(default_factory=list, max_length=100)
    nd_min: Positive | None = None
    nd_max: Positive | None = None
    vd_min: Positive | None = None
    vd_max: Positive | None = None
    temperature_range_c: tuple[float, float] | None = None
    max_abs_mean_dn_dt_per_k: float | None = Field(
        default=None, ge=0, description="在指定温区端点之间，各工作谱线折射率平均变化率绝对值的上限"
    )

    @model_validator(mode="after")
    def check_constraints(self):
        if len({o.glass.casefold() for o in self.offers}) != len(self.offers):
            raise ValueError("同一牌号不能重复提供采购记录。")
        if (self.max_unit_cost is not None or any(o.unit_cost is not None for o in self.offers)) and not self.cost_basis:
            raise ValueError("有采购价格或成本上限时须填写统一计价单位。")
        for lo, hi in ((self.nd_min, self.nd_max), (self.vd_min, self.vd_max)):
            if lo is not None and hi is not None and lo > hi:
                raise ValueError("材料指标下限不得大于上限。")
        if self.temperature_range_c is not None:
            low, high = self.temperature_range_c
            if not -273.15 < low < high:
                raise ValueError("温区端点须有效并递增。")
        elif self.max_abs_mean_dn_dt_per_k is not None:
            raise ValueError("热色散变化率约束需要指定温区。")
        return self

    def inspect(self, glass, lens):
        """材料目录与采购记录分离；无法取得的属性不作合格判定。"""
        row = {
            "glass": glass, "catalog": None, "nd": None, "vd": None, "indices": None,
            "mean_dn_dt_per_k": None, "available": None, "unit_cost": None,
            "cost_basis": self.cost_basis, "procurement_source": None,
            "missing": [], "violations": [],
        }
        missing, violations = row["missing"], row["violations"]
        if isinstance(glass, str):
            row["catalog"] = glass.split(":")[-2]
            offer = next((o for o in self.offers if o.glass.casefold() == glass.casefold()), None)
            if offer is not None:
                row.update(available=offer.available, unit_cost=offer.unit_cost,
                           procurement_source=offer.source)
            try:
                n_f, n_d, n_c = glass_indices(glass, (486.1327, 587.5618, 656.2725))
                row["nd"] = n_d
                if n_f > n_c:
                    row["vd"] = (n_d - 1)/(n_f - n_c)
                else:
                    missing.append("可见光 F、d、C 谱线无有效正色散，无法确定阿贝数")
            except (ValueError, ArithmeticError) as exc:
                missing.append("F、d、C 色散数据不可用：" + str(exc))
            if row["nd"] is None:
                try:
                    row["nd"] = glass_indices(glass, (587.5618,))[0]
                except (ValueError, ArithmeticError):
                    pass
            e = lens.environment
            try:
                row["indices"] = list(glass_indices(
                    glass, tuple(lens.wavelengths), e.temperature_c if e else None,
                    e.pressure_atm if e else 1.0))
            except (ValueError, ArithmeticError) as exc:
                violations.append("工作谱线色散无法计算：" + str(exc))
            if self.temperature_range_c is not None:
                low, high = self.temperature_range_c
                pressure = e.pressure_atm if e else 1.0
                try:
                    n_low = np.asarray(glass_indices(glass, tuple(lens.wavelengths), low, pressure))
                    n_high = np.asarray(glass_indices(glass, tuple(lens.wavelengths), high, pressure))
                    rates = (n_high - n_low)/(high - low)
                    row.update(mean_dn_dt_per_k=rates.tolist(), temperature_range_c=[low, high])
                    if (self.max_abs_mean_dn_dt_per_k is not None
                            and np.max(np.abs(rates)) > self.max_abs_mean_dn_dt_per_k):
                        violations.append("指定温区的热折射率变化率超限")
                except (ValueError, ArithmeticError) as exc:
                    violations.append("指定温区热色散无法计算：" + str(exc))
        elif self.temperature_range_c is not None:
            violations.append("数值折射率没有可追溯热色散记录")
        if self.catalogs and (row["catalog"] is None or row["catalog"].casefold() not in
                              {c.casefold() for c in self.catalogs}):
            violations.append("不在允许目录中")
        if row["available"] is None:
            missing.append("无采购可用性记录")
        if row["unit_cost"] is None:
            missing.append("无采购价格记录")
        if self.require_available and row["available"] is not True:
            violations.append("未证实可供货" if row["available"] is None else "不可供货")
        if self.max_unit_cost is not None and (row["unit_cost"] is None
                                             or row["unit_cost"] > self.max_unit_cost):
            violations.append("未知报价，不能判定成本约束" if row["unit_cost"] is None else "成本超限")
        for name, lo, hi, label in (("nd", self.nd_min, self.nd_max, "nd"),
                                    ("vd", self.vd_min, self.vd_max, "Vd")):
            value = row[name]
            if lo is not None or hi is not None:
                if value is None:
                    violations.append(f"缺少 {label} 数据")
                elif (lo is not None and value < lo) or (hi is not None and value > hi):
                    violations.append(f"{label} 超限")
        return row


class Substitution(Model):
    surface: int = Field(ge=1)
    materials: list[Glass] = Field(min_length=1, max_length=50)
    preserve_power_nm: Positive | None = Field(default=None,
        description="在指定工作波长保持基准结构该片的近轴光焦度。仅在替换时调曲率，后续重优化可改变光焦度。")
    limits: Limits = Field(default_factory=Limits)
    optimization: Optimization | None = Field(default=None,
        description="为每个替换方案和原材料复用同一变量、预算及评价函数")
    material_constraints: GlassConstraints = Field(default_factory=GlassConstraints)

    @model_validator(mode="after")
    def same_limits(self):
        if self.optimization is not None:
            if "limits" in self.model_fields_set and self.limits != self.optimization.limits:
                raise ValueError("重优化的 limits 与替换 limits 不一致；请使用相同评价要求。")
            self.limits = self.optimization.limits
        return self


def _element_reading(lens, surface, line):
    """Optiland 的 u 是几何斜率，玻璃出射时也要用像方介质折射率换算约化斜率。"""
    front, back = lens.surfaces[surface-1:surface+1]
    matrix = optic(lens, line).paraxial.ray_transfer_matrix(surface, surface+1)
    power = -1000 * back.index(line) * float(matrix[1, 0])
    if not math.isfinite(power):
        raise ValueError(f"S{surface}–S{surface+1} 在 {lens.wavelengths[line]} nm 的光焦度无效。")
    return dict(front_radius_mm=front.radius, back_radius_mm=back.radius, power_dpt=power)


def _power_target(lens, surface, wave):
    if wave not in lens.wavelengths:
        raise ValueError(f"保光焦度的参考波长 {wave:g} nm 不在当前镜头波长表中。")
    glass = glass_surfaces(lens)
    if surface not in glass:
        raise ValueError(f"S{surface} 后为空气，请选择玻璃的前表面。")
    free = []
    if surface-1 not in glass:
        free.append(surface)
    if surface+1 not in glass:
        free.append(surface+1)
    if not free:
        raise ValueError(f"S{surface}–S{surface+1} 两侧都是胶合面，没有可独立调整的空气界面。")
    for i in free:
        if lens.is_solved(i, "radius"):
            raise ValueError(f"S{i} 半径已由求解控制，不能同时按光焦度调整。")
    line = lens.wavelengths.index(wave)
    return dict(wavelength_nm=wave, line=line, adjustable=free, tolerance_dpt=1e-8,
                **_element_reading(lens, surface, line))


def _match_element_power(lens, data, surface, indices, target):
    """空气单片保持形状因子，单侧胶合保留胶合面。只修改待验证的处方副本。"""
    line, free = target["line"], target["adjustable"]
    front, back = lens.surfaces[surface-1:surface+1]
    before = lens.surfaces[surface-2].index(line) if surface > 1 else 1.0
    n = indices[line]
    c1, c2 = front.vertex_curvature, back.vertex_curvature
    x = np.polynomial.Polynomial([0., 1.])
    if len(free) == 2:
        if c1 == c2 == 0:
            return
        c1, c2 = x*c1, x*c2
    elif surface in free:
        c1 = x
    else:
        c2 = x
    base, factor = element_power_terms((n-before)*c1, back.index(line)-n, front.gap, n)
    equation = (base + factor*c2 - target["power_dpt"]/1000).trim()
    roots = [float(r.real) for r in equation.roots()
             if np.isreal(r) and np.isfinite(r) and (len(free) == 1 or r.real > 0)]
    if not roots:
        raise ValueError(f"S{surface}–S{surface+1} 无可用的保光焦度曲率解。")
    value = min(roots, key=lambda r: abs(r-1))
    for number in free:
        curvature = (c1 if number == surface else c2)(value)
        curvature -= lens.surfaces[number-1].curvature_offset
        data["surfaces"][number-1]["radius"] = float(1/curvature) if curvature else None


def _optimization_details(result):
    return {key: result[key] for key in (
        "evaluations", "verification_evaluations", "invalid", "converged", "runs",
        "solver_violations", "selected_start", "variable_order", "feasible", "improved",
    )}


def _substitute_opt_worker(lens_dict, opt_plan_dict):
    return optimize(Lens.model_validate(lens_dict), Optimization.model_validate(opt_plan_dict), record_trace=False)


def compare_fields(reference, after):
    """Compare the verified fields without repeating the ray trace or copying solver data."""
    states = []
    worst = increase = None
    count = increased = 0
    # Material and geometry changes leave the configuration, wavelength and field axes fixed.
    for base, trial in zip(
        reference.get("configurations", [reference]), after.get("configurations", [after]), strict=True
    ):
        name = trial.get("name", "基准")
        lines = []
        for old, new in zip(base["lines"], trial["lines"], strict=True):
            fields = []
            for ref, field in zip(old["fields"], new["fields"], strict=True):
                delta = field["rms_um"] - ref["rms_um"]
                point = dict(
                    configuration=name, wavelength_nm=new["wavelength_nm"],
                    **field_identity(field),
                    reference_rms_um=ref["rms_um"], rms_um=field["rms_um"], delta_rms_um=delta,
                )
                count += 1
                if worst is None or point["rms_um"] > worst["rms_um"]:
                    worst = point
                if delta > 0:
                    increased += 1
                    if increase is None or delta > increase["delta_rms_um"]:
                        increase = point
                values = {k: field[k] for k in (
                    "field_number", "field_x", "field_deg", "field_unit", "field_type",
                    "rms_um", "arrived", "launched", "mean_intensity", "passed_weight", "distortion_pct", "mtf"
                ) if k in field}
                fields.append(dict(values, delta_rms_um=delta))
            lines.append(dict(wavelength_nm=new["wavelength_nm"], efl_mm=new["efl_mm"], fields=fields))
        states.append(dict(name=name, lines=lines, violations=trial["violations"]))
    return dict(configurations=states, condition_count=count, increased_count=increased,
                worst_rms=worst, largest_rms_increase=increase)


def substitute(lens: Lens, plan: Substitution):
    from concurrent.futures import ThreadPoolExecutor

    from . import compute_pool, jobs

    require_coaxial(lens, "同轴玻璃替换与重优化")
    require_transmissive(lens, "玻璃替换与重优化")
    if plan.surface >= len(lens.surfaces):
        raise ValueError("替换面号超出范围或位于像方空气间隔。")
    if lens.is_solved(plan.surface, "n"):
        raise ValueError(f"S{plan.surface} 的材料由拾取控制，请替换源面材料。")
    target = _power_target(lens, plan.surface, plan.preserve_power_nm) if plan.preserve_power_nm else None
    adjustments = {}
    before = summary(lens, plan.limits)
    reference, reference_search = before, None
    reference_material = plan.material_constraints.inspect(lens.surfaces[plan.surface-1].n, lens)

    unique_codes = list(dict.fromkeys(plan.materials))
    # 预先筛选材料约束，将原材料与全部通过材料筛选的候选玻璃并发提交进程池重优化。
    prechecked: list[tuple[str, dict, dict | None, str | None]] = []
    for code in unique_codes:
        material = plan.material_constraints.inspect(code, lens)
        if material["violations"]:
            prechecked.append((code, material, None, None))
            continue
        data = lens.model_dump()
        data["surfaces"][plan.surface-1]["n"] = code
        try:
            if target:
                _match_element_power(lens, data, plan.surface, material["indices"], target)
            changed = Lens.model_validate(data)
            if target:
                for number in (plan.surface, plan.surface+1):
                    if (number not in target["adjustable"]
                            and changed.surfaces[number-1].radius != lens.surfaces[number-1].radius):
                        raise ValueError(f"已有求解改变了胶合面 S{number} 的半径，无法保持原胶合面。")
                reading = _element_reading(changed, plan.surface, target["line"])
                residual = reading["power_dpt"] - target["power_dpt"]
                adjustments[code] = dict(**reading, residual_dpt=residual)
                if abs(residual) > target["tolerance_dpt"]:
                    raise ValueError(f"S{plan.surface} 换玻璃后光焦度残差 {residual:g} D 超限，请核对间隔或材料拾取。")
            prechecked.append((code, material, changed.model_dump(mode="json"), None))
        except (ValueError, ArithmeticError) as exc:
            prechecked.append((code, material, None, str(exc)[:600]))

    use_pool = (
        plan.optimization is not None
        and not compute_pool.is_inprocess_mode()
        and not jobs.is_worker_process()
    )
    opt_results: dict[int, tuple[dict | None, str | None]] = {}
    if use_pool and plan.optimization is not None:
        pool = compute_pool.get_pool()
        cancel_check = jobs.bound_cancel_check()
        bound_prog = jobs.bound_progress()
        opt_dump = plan.optimization.model_dump(mode="json")
        # key -1 表示原材料基准重优化，0..n-1 对应 prechecked 索引。
        tasks: list[tuple[int, dict]] = [(-1, lens.model_dump(mode="json"))]
        for idx, (_, _, changed_dump, _) in enumerate(prechecked):
            if changed_dump is not None:
                tasks.append((idx, changed_dump))
        done_count = 0

        def _run_sub(item: tuple[int, dict]):
            nonlocal done_count
            idx, l_dump = item
            try:
                res = pool.run_callable(
                    "opticcopilot.design:_substitute_opt_worker",
                    l_dump,
                    opt_dump,
                    cancel_check=cancel_check,
                )
                opt_results[idx] = (res, None)
            except (ValueError, ArithmeticError) as exc:
                opt_results[idx] = (None, str(exc)[:600])
            done_count += 1
            bound_prog(f"玻璃替换并行重优化 · {done_count}/{len(tasks)}", done_count, len(tasks))

        with ThreadPoolExecutor(max_workers=min(len(tasks), pool.max_workers)) as ex:
            futs = [ex.submit(_run_sub, t) for t in tasks]
            for fut in futs:
                fut.result()

        ref_res, ref_err = opt_results[-1]
        if ref_err is not None or ref_res is None:
            raise ValueError(ref_err or "原材料同条件重优化失败。")
        reference = ref_res["after"]
        reference_search = _optimization_details(ref_res)
    elif plan.optimization:
        progress("原材料 · 同条件重优化", 0, len(unique_codes)+1)
        original = optimize(lens, plan.optimization, record_trace=False)
        reference = original["after"]
        reference_search = _optimization_details(original)

    best, candidate, candidate_plan, best_glass = None, None, None, None
    rows = []
    for idx, (code, material, changed_dump, pre_err) in enumerate(prechecked):
        row = {"glass": code, "material": material}
        if code in adjustments:
            row["power_adjustment"] = adjustments[code]
        if material["violations"]:
            rows.append(dict(row, violations=material["violations"], state="material_fail"))
            continue
        if pre_err is not None or changed_dump is None:
            rows.append(dict(row, state="error", error=pre_err or "材料替换建模失败。"))
            continue
        try:
            if plan.optimization:
                if use_pool:
                    optimized, opt_err = opt_results[idx]
                    if opt_err is not None or optimized is None:
                        raise ValueError(opt_err or "替换后重优化失败。")
                else:
                    progress("玻璃替换 · " + code, len(rows), len(unique_codes))
                    optimized = optimize(Lens.model_validate(changed_dump), plan.optimization, record_trace=False)
                fixed = optimized["before"]
                after = optimized["after"]
                changed = Lens.model_validate(optimized["candidate"])
                if target:
                    row["optimized_element"] = _element_reading(changed, plan.surface, target["line"])
                local_plan = optimized["candidate_plan"] or plan.optimization.model_dump()
                row.update(fixed_merit=fixed["merit"], fixed_rms_um=fixed["weighted_rms_um"],
                           fixed_violations=fixed["violations"], optimization=_optimization_details(optimized))
            else:
                progress("玻璃替换 · " + code, len(rows), len(unique_codes))
                changed = Lens.model_validate(changed_dump)
                after = summary(changed, plan.limits)
                local_plan = None
        except (ValueError, ArithmeticError) as exc:
            rows.append(dict(row, state="error", error=str(exc)[:600]))
            continue
        row.update(merit=after["merit"], rms_um=after["weighted_rms_um"],
                   violations=after["violations"], efl_mm=[line["efl_mm"] for line in after["lines"]],
                   field_comparison=compare_fields(reference, after),
                   state="optical_fail" if after["violations"] else "pass")
        rows.append(row)
        if not after["violations"]:
            row["alternative"] = dict(lens=changed.model_dump(), candidate_plan=local_plan)
            if best is None or after["merit"] < best["merit"]:
                best, candidate, candidate_plan, best_glass = after, changed, local_plan, code
    optical_improved = best is not None and (bool(reference["violations"]) or best["merit"] < reference["merit"])
    improved = best is not None and (optical_improved or bool(reference_material["violations"]))
    result = {"surface": plan.surface, "before": before, "samples": rows, "improved": improved,
              "reference": reference, "reference_material": reference_material,
              "reference_optimization": reference_search, "reoptimized": plan.optimization is not None,
              "optical_improved": optical_improved}
    if target:
        result["power_target"] = target
    if improved:
        result.update(candidate=candidate.model_dump(), after=best, candidate_plan=candidate_plan,
                      selected_glass=best_glass,
                      improvement_reason="optical" if optical_improved else "material_constraints")
    return result

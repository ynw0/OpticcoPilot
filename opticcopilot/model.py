"""顺序光学系统（透射、反射、折反射与折叠光路）。长度用 mm，波长用 nm，视场为物方半角。"""

import math
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator
from scipy.optimize import brentq
from scipy.spatial.transform import Rotation

from .forbes import departure


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


MAX_WAVELENGTHS = 24
Positive = Annotated[float, Field(gt=0)]
Index = Annotated[float, Field(ge=1)]
Finite = Annotated[float, Field(allow_inf_nan=False)]


Glass = Annotated[str, Field(pattern=r"^(?:[\w.-]+:[\w+.-]+|agf:[^:/\\,，\r\n]+:[^:/\\,，\s]+)$", max_length=192)]


def glass_indices(code: str, wavelengths: tuple[float, ...], temperature=None, pressure=1.0):
    if code.startswith("agf:"):
        from .catalogs import indices

        return indices(code, wavelengths, temperature, pressure)
    return _catalog_indices(code, wavelengths, temperature, pressure)


@lru_cache(maxsize=1024)
def _catalog_indices(code, wavelengths, temperature, pressure):
    from optiland.materials import Material, MatchPolicy

    catalog, name = code.split(":")
    material = Material(
        name, catalog=catalog, match_policy=MatchPolicy.STRICT, bounds="raise",
        min_wavelength=min(wavelengths) / 1000, max_wavelength=max(wavelengths) / 1000,
    )
    if temperature is not None and (
        material._t0 is None or not any(material.thermdispcoef)
    ):
        raise ValueError(f"{code} 缺少参考温度或热色散系数，无法作温压修正。")
    values = []
    for wave in wavelengths:
        try:
            value = float(np.asarray(material.n(wave / 1000, temperature=temperature, pressure=pressure)).item())
        except ValueError as exc:
            raise ValueError(f"{code} 在 {wave:g} nm 不可用：{exc}") from exc
        if not math.isfinite(value) or value < 1:
            raise ValueError(f"{code} 在 {wave:g} nm 的折射率无效。")
        values.append(value)
    return tuple(values)


class Layer(Model):
    material: str | None = Field(default=None, min_length=1, max_length=192)
    n: Positive | None = None
    thickness_nm: Positive
    k: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_source(self):
        if (self.material is None) == (self.n is None) or (self.material and self.k):
            raise ValueError("请指定膜材名称或数值 n、k，两种来源不可混用。")
        return self

    def index(self, wave):
        if self.material:
            from .zemax_data import film_index

            return film_index(self.material, wave)
        return self.n, self.k


class Environment(Model):
    temperature_c: float = Field(default=20, gt=-273.15)
    pressure_atm: float = Field(default=1, ge=0)


TiltOrder = Literal["decenter_then_tilt", "tilt_then_decenter"]
CoordReturn = Literal["none", "orientation", "orientation_xy", "orientation_xyz"]


class ApertureRegion(Model):
    operation: Literal["intersect", "union", "subtract"] = "intersect"
    offset_x_mm: float = 0
    offset_y_mm: float = 0
    rotation_deg: float = 0


class CircularRegion(ApertureRegion):
    shape: Literal["circle"]
    radius_mm: Positive
    inner_mm: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_ring(self):
        if self.inner_mm >= self.radius_mm:
            raise ValueError("环形孔径的内半径必须小于外半径。")
        return self


class HalfWidthRegion(ApertureRegion):
    shape: Literal["rectangle", "ellipse"]
    half_x_mm: Positive
    half_y_mm: Positive


class PolygonRegion(ApertureRegion):
    shape: Literal["polygon"]
    vertices_mm: list[tuple[float, float]] = Field(min_length=3)

    @field_validator("vertices_mm")
    @classmethod
    def check_vertices(cls, vertices):
        x, y = np.asarray(vertices).T
        if x @ np.roll(y, 1) == y @ np.roll(x, 1):
            raise ValueError("多边形孔径需要按轮廓顺序给出非零面积的顶点。")
        return vertices


class SpiderRegion(ApertureRegion):
    shape: Literal["spider"]
    operation: Literal["intersect"] = "intersect"
    width_mm: Positive
    arms: int = Field(ge=1)


Region = Annotated[CircularRegion | HalfWidthRegion | PolygonRegion | SpiderRegion, Field(discriminator="shape")]


POLY_KEY_RE = re.compile(r"^[xX](\d+)[yY](\d+)$")


class Surface(Model):
    surface_type: Literal["standard", "qbfs", "qcon", "toroidal", "polynomial", "zernike", "coordinate_break"] = "standard"
    comment: str = Field(default="", max_length=160)
    radius: float | None = None
    radius_x: float | None = Field(default=None, description="Toroidal 的有符号旋转半径 mm，空为 X 平直。radius 为 Y 基圆半径")
    gap: float
    n: Index | list[Index] | Glass | Literal["mirror"] | None = None
    _indices: tuple[float, ...] = PrivateAttr(default=())
    clear: Positive | None = None
    apertures: list[Region] = Field(default_factory=list, description="面局部坐标 mm，依次组合，最终受净半口径限制")
    mech: Positive | None = Field(default=None, description="机械半直径 mm；留空按所属镜片或胶合组各面最大净半口径自动推导")
    clear_mode: Literal["fixed", "auto"] = Field(default="fixed", description="口径模式：fixed 为用户固定净半口径，auto 为自动口径")
    stop: bool = False
    conic: float = 0

    decenter_x_mm: float = 0.0
    decenter_y_mm: float = 0.0
    tilt_x_deg: float = 0.0
    tilt_y_deg: float = 0.0
    tilt_z_deg: float = 0.0
    tilt_order: TiltOrder = "decenter_then_tilt"
    coord_return: CoordReturn = "none"
    return_surface: int | None = Field(default=None, ge=0, description="坐标返回的目标面号，0 表示全局基准坐标系")

    coating: Literal["ideal", "fresnel", "film"] = "ideal"
    layers: list[Layer] = Field(default_factory=list, max_length=64)
    a2: float = 0
    a12: float = 0
    a14: float = 0
    a3: float = 0
    a5: float = 0
    a7: float = 0
    a9: float = 0
    a4: float = 0
    a6: float = 0
    a8: float = 0
    a10: float = 0
    q0: float = 0
    q1: float = 0
    q2: float = 0
    q3: float = 0
    q4: float = 0
    q5: float = 0
    q6: float = 0
    q7: float = 0
    q_count: int | None = Field(default=None, ge=0, le=100, description="ZMX 原始 Q 项数，超过 Q7 的项须为零")
    norm_radius: Positive | None = Field(
        default=None,
        description="归一化半径 mm（Q 型必填，XY 多项式可选，Zernike 留空默认取净半口径）",
    )
    poly_coeffs: dict[str, float] = Field(
        default_factory=dict,
        description="XY 多项式系数（键为 x{i}y{j}，如 x2y0、x1y1；设 norm_radius 时为归一化坐标系数 mm，否则为物理坐标系数 mm^(1-i-j)）",
    )
    zernike_type: Literal["noll", "fringe", "standard"] = Field(
        default="noll",
        description="Zernike 排序：noll 对应 Zemax Standard (SZERNIKE)，fringe 对应 Fringe (FZERNSAG)，standard 对应 OSA/ANSI",
    )
    zernike_coeffs: list[float] = Field(
        default_factory=list,
        max_length=66,
        description="Zernike 矢高系数列表（单位 mm），按 zernike_type 顺序从第 1 项起排列",
    )

    @field_validator("n", mode="before")
    @classmethod
    def _normalize_mirror(cls, value):
        if isinstance(value, str) and value.strip().lower() == "mirror":
            return "mirror"
        return value

    @field_validator("radius_x")
    @classmethod
    def _flat_x(cls, value):
        return None if value == 0 else value

    @field_validator("poly_coeffs")
    @classmethod
    def _normalize_poly_coeffs(cls, value):
        cleaned = {}
        for raw_key, coeff in (value or {}).items():
            m = POLY_KEY_RE.match(str(raw_key).strip())
            if not m:
                raise ValueError(f"XY 多项式系数键 {raw_key!r} 格式无效，请使用 x{{i}}y{{j}}（如 x2y0、x1y1）。")
            i, j = int(m.group(1)), int(m.group(2))
            if i + j > 10:
                raise ValueError(f"XY 多项式项 {raw_key} 阶次 {i+j} 超过上限 10 阶。")
            if not math.isfinite(coeff):
                raise ValueError(f"XY 多项式项 {raw_key} 系数必须为有限实数。")
            if coeff != 0:
                cleaned[f"x{i}y{j}"] = float(coeff)
        return cleaned

    @field_validator("zernike_coeffs")
    @classmethod
    def _validate_zernike_coeffs(cls, value):
        coeffs = [float(v) for v in (value or [])]
        if any(not math.isfinite(v) for v in coeffs):
            raise ValueError("Zernike 矢高系数必须为有限实数。")
        while coeffs and coeffs[-1] == 0.0:
            coeffs.pop()
        return coeffs

    @property
    def is_coordinate_break(self):
        return self.surface_type == "coordinate_break"

    @property
    def is_toroidal(self):
        return self.surface_type == "toroidal"

    def check_parameter(self, key, number):
        if key in ("radius_x", "a2", "a12", "a14") and not self.is_toroidal:
            raise ValueError(f"S{number}.{key} 仅适用于柱面或环曲面。")
        if self.is_toroidal and key in ("a3", "a5", "a7", "a9"):
            raise ValueError(f"S{number} 环曲面不含奇次系数。")
        if (key.startswith("q") and not self.is_q
                or (self.is_q or self.is_freeform) and key.startswith("a") and key[1:].isdigit()):
            raise ValueError(f"S{number}.{key} 与当前面型不匹配。")

    def parameter_value(self, key):
        """TOROIDAL 第 1 列用 0 表示 X 平直。拾取和结构表计算的是该列的数值。"""
        return (self.radius_x or 0.0) if key == "radius_x" else getattr(self, key)

    @property
    def is_polynomial(self):
        return self.surface_type == "polynomial"

    @property
    def is_zernike(self):
        return self.surface_type == "zernike"

    @property
    def is_freeform(self):
        return self.surface_type in ("polynomial", "zernike")

    @property
    def is_q(self):
        return self.surface_type in ("qbfs", "qcon")

    @property
    def q_coefficients(self):
        return self.q0, self.q1, self.q2, self.q3, self.q4, self.q5, self.q6, self.q7

    def native_q(self, variables=()):
        """保留文件项数。新增非零系数或零值变量时，展开到所需列。"""
        q = self.q_coefficients
        count = len(q) if self.q_count is None else self.q_count
        for n, value in enumerate(q):
            if value or f"q{n}" in variables:
                count = max(count, n+1)
        return q[:count] + (0.,)*max(0, count-len(q))

    @property
    def q_terms(self):
        if not self.norm_radius:
            raise ValueError("Q 型面需指定归一化半径。")
        return departure(self)

    @property
    def curvature_offset(self):
        if self.surface_type == "qbfs":
            return float(self.q_terms[2].coef[0])
        return 2*self.a2

    @property
    def vertex_curvature(self):
        return (1/self.radius if self.radius else 0.) + self.curvature_offset

    @property
    def effective_norm_radius(self):
        return self.norm_radius if self.norm_radius is not None else self.clear

    def polynomial_matrix(self) -> list[list[float]]:
        if not self.poly_coeffs:
            return [[0.0]]
        parsed = []
        for key, coeff in self.poly_coeffs.items():
            m = POLY_KEY_RE.match(key)
            parsed.append((int(m.group(1)), int(m.group(2)), float(coeff)))
        max_i = max(i for i, _, _ in parsed)
        max_j = max(j for _, j, _ in parsed)
        matrix = [[0.0] * (max_j + 1) for _ in range(max_i + 1)]
        norm = self.norm_radius
        for i, j, coeff in parsed:
            matrix[i][j] = coeff / (norm ** (i + j)) if norm is not None else coeff
        return matrix

    @property
    def y_coefficients(self):
        return [self.a2, self.a4, self.a6, self.a8, self.a10, self.a12, self.a14]

    def meridian_terms(self):
        if self.is_toroidal:
            return zip(range(2, 15, 2), self.y_coefficients, strict=True)
        return enumerate(self.asphere, 3)

    @property
    def is_mirror(self):
        return self.n == "mirror"

    @property
    def has_transform(self):
        return any((
            self.decenter_x_mm,
            self.decenter_y_mm,
            self.tilt_x_deg,
            self.tilt_y_deg,
            self.tilt_z_deg,
        ))

    @property
    def asphere(self):
        return [self.a3, self.a4, self.a5, self.a6, self.a7, self.a8, self.a9, self.a10]

    def geometry(self):
        if self.surface_type == "qbfs":
            return dict(surface_type="forbes_qbfs", radial_terms=dict(enumerate(self.q_coefficients)),
                        norm_radius=self.norm_radius, tol=1e-10)
        if self.surface_type == "qcon":
            coefficients = self.q_terms[0].coef[2::2].tolist()
            return dict(surface_type="even_asphere", coefficients=coefficients or [0.], tol=1e-10)
        if self.is_toroidal:
            return dict(surface_type="toroidal", radius_x=self.radius_x or np.inf,
                        radius_y=self.radius or np.inf, toroidal_coeffs_poly_y=self.y_coefficients,
                        tol=1e-10)
        if self.is_polynomial:
            return dict(surface_type="polynomial", coefficients=self.polynomial_matrix(), tol=1e-10)
        if self.is_zernike:
            return dict(surface_type="zernike", coefficients=list(self.zernike_coeffs) or [0.0],
                        zernike_type=self.zernike_type, norm_radius=float(self.effective_norm_radius or 1.0),
                        tol=1e-10)
        if any(self.asphere[::2]):
            return {"surface_type": "odd_asphere", "coefficients": [0.0, 0.0, *self.asphere]}
        if any(self.asphere):
            return {"surface_type": "even_asphere", "coefficients": [0.0, *self.asphere[1::2]]}
        return {"surface_type": "standard"}

    def local_geometry(self):
        """在局部坐标系复用与顺序追迹相同的 Optiland 几何工厂。"""
        from optiland.coordinate_system import CoordinateSystem
        from optiland.surfaces.factories.geometry_factory import GeometryFactory

        kw = self.geometry()
        if not self.is_toroidal:
            kw["radius"] = self.radius or np.inf
        return GeometryFactory.create(cs=CoordinateSystem(), conic=self.conic, **kw)

    def toroidal_geometry(self):
        return self.local_geometry()

    def index(self, line: int):
        if self.n is None or isinstance(self.n, str):
            return self._indices[line]
        return self.n[line] if isinstance(self.n, list) else self.n

    def sag_slope(self, height):
        """有符号子午截面的一阶导数，height 可为标量或采样数组。"""
        u = height / self.radius if self.radius else 0.0 * height
        slope = u / (1 - (1 + self.conic) * u**2)**0.5
        if self.is_q:
            _, first, _, a, b = self.q_terms
            return slope + first(height)/((1-a*height**2)**.5*(1-b*height**2)**1.5)
        for k, coefficient in self.meridian_terms():
            slope += k * coefficient * height * abs(height)**(k-2)
        return slope

    def sag(self, height):
        """局部 YZ 截面。环曲面与自由曲面在其他方位必须调用引擎的 sag(x, y)。"""
        if self.is_freeform:
            geom = self.local_geometry()
            if isinstance(height, np.ndarray):
                return np.asarray(geom.sag(np.zeros_like(height, dtype=float), height), dtype=float)
            return float(np.asarray(geom.sag(0.0, float(height))).item())
        r2 = height**2
        delta = r2**2 * (self.a4 + r2 * (self.a6 + r2 * (self.a8 + r2 * self.a10)))
        delta += abs(height)**3 * (self.a3 + r2 * (self.a5 + r2 * (self.a7 + r2 * self.a9)))
        if self.is_toroidal:
            delta += r2*self.a2 + r2**6 * (self.a12 + r2*self.a14)
        if self.is_q:
            p, _, _, a, b = self.q_terms
            delta = p(height)*((1-a*r2)/(1-b*r2))**.5
        if self.radius is None:
            return delta
        sqrt = np.sqrt if isinstance(height, np.ndarray) else math.sqrt
        return delta + (r2 / self.radius) / (
            1 + sqrt(1 - (1 + self.conic) * (height / self.radius) ** 2)
        )


SurfaceParameter = Literal["radius", "radius_x", "gap", "clear", "conic",
                           "a2", "a3", "a4", "a5", "a6", "a7", "a8", "a9", "a10", "a12", "a14"]


class Pickup(Model):
    kind: Literal["pickup"]
    surface: int = Field(ge=1)
    parameter: SurfaceParameter
    source: int = Field(ge=1)
    source_parameter: SurfaceParameter | None = Field(default=None, description="留空拾取同名参数")
    factor: float = 1
    offset: float = 0


class EdgeThickness(Model):
    kind: Literal["edge"]
    surface: int = Field(ge=1)
    parameter: Literal["gap"] = "gap"
    target_mm: Positive
    height_mm: Positive | None = Field(default=None, description="留空取相邻面的公共通光半径")


class TrackLength(Model):
    kind: Literal["length"]
    surface: int = Field(ge=1)
    parameter: Literal["gap"] = "gap"
    start: int = Field(ge=1, description="起始面")
    end: int = Field(ge=2, description="终止面，镜面数加一表示像面")
    target_mm: Positive


class MaterialPickup(Model):
    kind: Literal["material"]
    surface: int = Field(ge=1)
    parameter: Literal["n"] = "n"
    source: int = Field(ge=1)


class ParaxialFocus(Model):
    kind: Literal["paraxial_focus"]
    surface: int = Field(ge=1)
    parameter: Literal["gap"] = "gap"
    wavelength_nm: Positive


class MarginalSlope(Model):
    kind: Literal["marginal_slope"]
    surface: int = Field(ge=1)
    parameter: Literal["radius"] = "radius"
    wavelength_nm: Positive
    mode: Literal["slope", "f_number"] = "slope"
    target: float = Field(description="有符号近轴斜率，或 F 数（斜率为 −1/(2F)）")

    @property
    def slope(self):
        if self.mode == "slope":
            return self.target
        if self.target == 0:
            raise ValueError("近轴 F 数不能为零。")
        return -0.5 / self.target


class SurfacePower(Model):
    kind: Literal["power"]
    surface: int = Field(ge=1)
    parameter: Literal["radius"] = "radius"
    wavelength_nm: Positive
    scope: Literal["surface", "element"] = "surface"
    target_dpt: float


class ReferenceRay(Model):
    surface: int = Field(ge=1)
    wavelength_nm: Positive
    field_deg: float = Field(default=0, ge=0, lt=90)
    px: float = Field(default=0, ge=-1, le=1)
    py: float = Field(default=0.7, ge=-1, le=1)


class RayHeight(ReferenceRay):
    kind: Literal["ray_height"]
    parameter: Literal["gap"] = "gap"
    target_mm: float = 0


class RayAngle(ReferenceRay):
    kind: Literal["ray_angle"]
    parameter: Literal["radius"] = "radius"
    target_deg: float = Field(gt=-90, lt=90)
    lower_curvature: float = Field(description="曲率下限，1/mm")
    upper_curvature: float = Field(description="曲率上限，1/mm")


Solve = Annotated[
    Pickup | MaterialPickup | EdgeThickness | TrackLength | SurfacePower | MarginalSlope | ParaxialFocus | RayHeight | RayAngle,
    Field(discriminator="kind"),
]


def element_power_terms(front_power, back_index_change, thickness, index):
    """厚透镜光焦度的常数项和后表面曲率系数。长度使用 mm。"""
    return front_power, back_index_change * (1 - thickness * front_power / index)


def power_terms(surfaces, rule, line):
    """返回常数项和曲率系数，光焦度单位 1/mm。"""
    j = rule.surface - 1
    mid = surfaces[j-1].index(line) if j else 1.0
    delta = surfaces[j].index(line) - mid
    if rule.scope == "surface":
        return 0.0, delta
    front = surfaces[j-1]
    before = surfaces[j-2].index(line) if j > 1 else 1.0
    phi = (mid-before)*front.vertex_curvature
    return element_power_terms(phi, delta, front.gap, mid)


def _marginal_curvature(lens, surfaces, rule, line):
    """在目标面折射前，以 (y, n*u) 矩阵求边缘光线，再解 n' u' = n u − y(n'−n)c。"""
    i = rule.surface - 1
    distance = lens.object_distance_mm
    if lens.aperture_type == "EPD" and distance is None:
        height, slope = lens.epd/2, 0.0
    else:
        if lens.aperture_type in ("imageFNO", "workingFNO"):
            raise ValueError("出射斜率求解不能同时由像方 F 数定义入瞳。")
        stop = next(j for j, s in enumerate(surfaces) if s.stop)
        if stop > i:
            raise ValueError(f"S{i+1} 位于光阑之前，入瞳依赖待求曲率。")
        # 入瞳在首面顶点后 B/A 处。浮动孔径直接约束光阑上的边缘高度。
        a, b, _, _ = _matrix(surfaces[:stop], line, to_next=True)
        if lens.aperture_type == "float_by_stop_size":
            gain = a + (b/distance if distance else 0)
            if abs(gain) < 1e-14:
                raise ValueError("轴上光束在光阑处会聚，不能由光阑半径反推入射高度。")
            height = surfaces[stop].clear / gain
            slope = height/distance if distance else 0
        else:
            if abs(a) < 1e-14 or abs(distance+b/a) < 1e-14:
                raise ValueError("入瞳位于无穷远或物面，无法确定有限边缘光线。")
            pupil_distance = distance + b/a
            if lens.aperture_type == "EPD":
                slope = lens.epd/(2*pupil_distance)
            else:
                angle = (math.asin(lens.aperture_value) if lens.aperture_type == "objectNA"
                         else math.radians(lens.aperture_value))
                slope = math.copysign(math.tan(angle), pupil_distance)
            height = distance*slope
    a, b, c, d = _matrix(surfaces[:i], line, to_next=True)
    y, reduced = a*height+b*slope, c*height+d*slope
    n = surfaces[i-1].index(line) if i else 1
    after = surfaces[i].index(line)
    if abs(y*(after-n)) < 1e-14:
        raise ValueError(f"S{i+1} 的光线高度或折射率差为零，不能唯一确定曲率。")
    return (reduced-after*rule.slope)/(y*(after-n))


def resolve_surfaces(lens):
    from graphlib import CycleError, TopologicalSorter

    surfaces, solves, wavelengths = lens.surfaces, lens.solves, lens.wavelengths
    # 只复制输出面，避免改写传入的 Surface 或候选设计。
    result = list(surfaces)
    n = len(result)
    rules = {(s.surface, s.parameter): s for s in solves}
    if len(rules) != len(solves):
        raise ValueError("同一参数只能有一条求解规则。")
    graph = TopologicalSorter()
    for key, rule in rules.items():
        i, param = key
        if i > n:
            raise ValueError(f"求解目标 S{i} 超出范围。")
        if isinstance(rule, (Pickup, MaterialPickup)):
            if rule.source > n:
                raise ValueError(f"S{i} 的拾取源 S{rule.source} 超出范围。")
            source = (rule.source_parameter or param) if isinstance(rule, Pickup) else param
            surfaces[i-1].check_parameter(param, i)
            surfaces[rule.source-1].check_parameter(source, rule.source)
            if source != param and not {source, param} <= {"radius", "gap", "clear"}:
                raise ValueError(f"S{i}.{param} 与源参数 {source} 的量纲不同。")
            deps = [(rule.source, source)]
        elif isinstance(rule, MarginalSlope):
            deps = [(j, k) for j, k in rules if j < i and k in ("n", "radius", "gap")]
            deps.append((i, "n"))
            if lens.aperture_type == "float_by_stop_size":
                deps.append((next(j for j, s in enumerate(surfaces, 1) if s.stop), "clear"))
        elif isinstance(rule, SurfacePower):
            deps = [(i, "n"), (i-1, "n")]
            if rule.scope == "element":
                if i == 1:
                    raise ValueError("双面光焦度需要前一面。")
                deps.extend([(i-1, "gap"), (i-1, "radius"), (i-2, "n")])
        elif isinstance(rule, (ParaxialFocus, RayHeight)):
            if i != n:
                raise ValueError(f"焦面求解只能控制末面 S{n} 到像面的间隔。")
            deps = [other for other in rules if other != key]
        elif isinstance(rule, TrackLength):
            if not rule.start <= i < rule.end <= n+1:
                raise ValueError(f"S{i} 的间隔必须位于指定的起止面之间。")
            deps = [(j, "gap") for j in range(rule.start, rule.end) if j != i]
        else:
            deps = [(j, k) for j, k in rules if j in (i, i+1) and k != "gap"]
        graph.add(key, *deps)
    try:
        order = list(graph.static_order())
    except CycleError as exc:
        path = " → ".join(f"S{i}.{k}" for i, k in exc.args[1])
        raise ValueError(f"参数循环依赖，{path}") from exc
    for key in order:
        if key not in rules:
            continue
        i, param = key
        rule = rules[key]
        surface = result[i-1]
        if isinstance(rule, (ParaxialFocus, RayHeight)):
            continue  # 先检查面型，再用完整镜头确定像面。
        if isinstance(rule, MaterialPickup):
            src = result[rule.source-1]
            result[i-1] = surface.model_copy(update={"n": list(src.n) if isinstance(src.n, list) else src.n})
            result[i-1]._indices = src._indices
            continue
        if isinstance(rule, MarginalSlope):
            curvature = _marginal_curvature(lens, result, rule, wavelengths.index(rule.wavelength_nm))
            curvature -= surface.curvature_offset
            if curvature == 0:
                result[i-1] = surface.model_copy(update={"radius": None})
                continue
            value = 1/curvature
        elif isinstance(rule, SurfacePower):
            base, coeff = power_terms(result, rule, wavelengths.index(rule.wavelength_nm))
            if abs(coeff) < 1e-14:
                raise ValueError(f"S{i} 的曲率不能独立控制指定光焦度。")
            curvature = (rule.target_dpt/1000-base)/coeff - surface.curvature_offset
            if curvature == 0 or (not surface.curvature_offset and rule.target_dpt == 1000*base):
                result[i-1] = surface.model_copy(update={"radius": None})
                continue
            value = 1/curvature
        elif isinstance(rule, Pickup):
            source = result[rule.source-1].parameter_value(rule.source_parameter or param)
            if source is None:
                raise ValueError(f"S{rule.source} 是平面，无法拾取有限半径。")
            value = rule.factor*source + rule.offset
        elif isinstance(rule, TrackLength):
            others = (result[j-1].gap for j in range(rule.start, rule.end) if j != i)
            value = rule.target_mm - math.fsum(others)
        else:
            following = result[i] if i < n else None
            clear = min(surface.clear, following.clear) if following else surface.clear
            h = rule.height_mm if rule.height_mm is not None else clear
            if h > clear:
                raise ValueError(f"S{i} 边厚高度 {h:g} mm 超出公共通光半径 {clear:g} mm。")
            try:
                value = rule.target_mm + surface.sag(h) - (following.sag(h) if following else 0)
            except (ValueError, ArithmeticError) as exc:
                raise ValueError(f"S{i} 边厚求解在高度 {h:g} mm 处无有效矢高。") from exc
        signs = _propagation_signs(result)
        next_is_cb = i < n and result[i].is_coordinate_break
        bad_gap = (
            param == "gap"
            and not surface.is_coordinate_break
            and (
                value * signs[i - 1] <= 0
                if lens.is_coaxial
                else (not next_is_cb and (value == 0 if lens.has_mirrors else value <= 0))
            )
        )
        if (not math.isfinite(value) or bad_gap or (param == "clear" and value <= 0)
                or (param == "radius" and value == 0)):
            raise ValueError(f"S{i}.{param} 求解结果 {value:g} 不满足物理条件。")
        result[i-1] = surface.model_copy(update={param: None if param == "radius_x" and value == 0 else value})
    return result


def _propagation_signs(surfaces) -> list[int]:
    """返回每个面后空间的传播方向奇偶性（+1 为正向，每经一次反射翻转符号）。"""
    direction = 1
    signs: list[int] = []
    for s in surfaces:
        if s.is_mirror:
            direction = -direction
        signs.append(direction)
    return signs


def field_identity(field):
    return {k: field[k] for k in ("field_number", "field_x", "field_deg", "field_type", "field_unit") if k in field}


class Lens(Model):
    name: str = Field(min_length=1, max_length=120)
    epd: Positive | None = None
    aperture_type: Literal["EPD", "imageFNO", "objectNA", "float_by_stop_size",
                           "workingFNO", "objectCone"] = "EPD"
    aperture_value: Positive | None = None
    cone_sampling: Literal["solid_angle", "angle"] = Field(
        default="solid_angle", description="物方半锥角的发射分布，几何与波前共用等立体角或等角度")
    fno_axis: Literal["x", "y"] = Field(default="y", description="柱面、环曲面定义像方或近轴工作 F/# 的主截面 XZ 或 YZ")
    working_fno_line: int = Field(default=0, ge=0, description="像方或近轴工作 F/# 的孔径参考谱线，从 0 开始")
    agf_absorption: bool = False
    environment: Environment | None = None
    polarization: Literal["ignore", "unpolarized", "H", "V", "L+45", "L-45", "RCP", "LCP"] = "ignore"
    field_weights: list[Positive] | None = None
    wavelength_weights: list[Positive] | None = None
    object_distance_mm: Positive | None = Field(default=None, description="物面至首面顶点的轴向距离，null 表示无穷远")
    aiming: Literal["paraxial", "iterative", "robust"] = "paraxial"
    wavelengths: list[Annotated[float, Field(gt=200, lt=100000)]] = Field(
        min_length=1, max_length=MAX_WAVELENGTHS
    )
    field_type: Literal["angle", "object_height", "paraxial_image_height", "real_image_height"] = Field(
        default="angle", description="视场定义类型：视场角(°)、物高(mm)、近轴像高(mm)、实像高(mm)"
    )
    field_reference_line: int = Field(default=0, ge=0, description="定义近轴或实像高的参考谱线，从 0 开始")
    fields: list[Finite] = Field(
        min_length=1, max_length=20
    )
    fields_x: list[Finite] | None = Field(
        default=None, description="可选独立 X 视场坐标，长度与 fields 一致；留空表示全部 X=0"
    )
    surfaces: list[Surface] = Field(min_length=1, max_length=100)
    solves: list[Solve] = Field(default_factory=list)

    @property
    def uses_fno(self):
        return self.aperture_type in ("imageFNO", "workingFNO")

    @property
    def is_coaxial(self):
        return not any(s.is_coordinate_break or s.has_transform for s in self.surfaces)

    @property
    def has_toroid(self):
        return any(s.is_toroidal for s in self.surfaces)

    @property
    def has_freeform(self):
        return any(s.is_freeform for s in self.surfaces)

    @property
    def has_mirrors(self):
        return any(s.is_mirror for s in self.surfaces)

    @property
    def has_2d_fields(self):
        return bool(self.fields_x and any(x != 0 for x in self.fields_x))

    @property
    def has_axial_y_fields(self):
        return self.field_type == "angle" and not self.has_2d_fields and self.fields[0] == 0

    @property
    def field_unit(self):
        return "°" if self.field_type == "angle" else "mm"

    def field_points(self) -> list[tuple[float, float]]:
        xs = self.fields_x if self.fields_x is not None else [0.0] * len(self.fields)
        return [(float(x), float(y)) for x, y in zip(xs, self.fields, strict=True)]

    def field_index(self, y: float | None, number: int | None = None) -> int:
        """工作台和 OpticStudio 场号从 1 开始。旧调用只有 Y 时须能唯一定位。"""
        if number is not None:
            if not 1 <= number <= len(self.fields):
                raise ValueError(f"场号 {number} 超出当前视场表（1 至 {len(self.fields)}）。")
            return number - 1
        if y is None:
            raise ValueError("请指定场号或视场 Y 值。")
        if y not in self.fields:
            raise ValueError(f"镜头数据中没有 Y={y:g}{self.field_unit} 的视场。")
        if self.fields.count(y) > 1:
            raise ValueError(f"Y={y:g}{self.field_unit} 对应多个 X，请按场号选择或使用全视场分析。")
        return self.fields.index(y)

    def field_info(self, index: int) -> dict:
        return dict(field_number=index + 1, field_x=self.fields_x[index] if self.fields_x else 0.,
                    field_deg=self.fields[index], field_type=self.field_type, field_unit=self.field_unit)

    def is_solved(self, surface, parameter):
        return any(r.surface == surface and r.parameter == parameter for r in self.solves)

    @model_validator(mode="after")
    def validate_geometry(self):
        if self.aperture_type != "objectCone":
            self.cone_sampling = "solid_angle"
        if not self.uses_fno or not self.has_toroid:
            self.fno_axis = "y"
        if not self.uses_fno:
            self.working_fno_line = 0
        elif self.working_fno_line >= len(self.wavelengths):
            raise ValueError("F/# 参考谱线超出波长表。")
        if self.aperture_type != "EPD":
            self.epd = None
        if self.aperture_type in ("EPD", "float_by_stop_size"):
            self.aperture_value = None
        if self.aperture_type == "EPD" and self.epd is None:
            raise ValueError("请提供入瞳直径 epd。")
        if self.aperture_type not in ("EPD", "float_by_stop_size") and self.aperture_value is None:
            raise ValueError("请指定系统孔径数值。")
        if self.aperture_type in ("objectNA", "objectCone"):
            if self.object_distance_mm is None:
                raise ValueError("物方 NA 或锥角需要有限物距。")
            if self.aperture_value >= (1 if self.aperture_type == "objectNA" else 90):
                raise ValueError("空气物方 NA 必须小于 1，物方半锥角必须小于 90°。")
        for weights, axis in ((self.field_weights, self.fields),
                              (self.wavelength_weights, self.wavelengths)):
            if weights is not None and len(weights) != len(axis):
                raise ValueError("权重数量必须与视场或波长数量相同。")
        if self.field_type == "object_height" and self.object_distance_mm is None:
            raise ValueError("物高视场需要有限物距。")
        if self.field_type in ("angle", "object_height"):
            self.field_reference_line = 0
        elif self.field_reference_line >= len(self.wavelengths):
            raise ValueError("像高参考谱线超出波长表。")
        if self.fields_x is not None and len(self.fields_x) != len(self.fields):
            raise ValueError("X 视场数量必须与 Y 视场数量相同。")
        points = self.field_points()
        if self.field_type == "angle":
            for x, y in points:
                if abs(x) >= 90 or abs(y) >= 90 or math.hypot(x, y) >= 90:
                    raise ValueError("视场角须小于 90°。")
        if self.fields_x is None and self.field_type == "angle":
            if any(y < 0 for y in self.fields) or self.fields != sorted(set(self.fields)) or self.fields[0] != 0:
                raise ValueError("请从轴上视场 0° 开始，按递增顺序输入视场。")
        elif len(set(points)) != len(points):
            raise ValueError("视场点 (X, Y) 不能重复。")
        if len(set(self.wavelengths)) != len(self.wavelengths):
            raise ValueError("波长不能重复。")
        coaxial = self.is_coaxial
        mirrors = self.has_mirrors
        if len(self.surfaces) < 2 and not mirrors:
            raise ValueError("纯透射系统至少需要 2 个光学面；单面反射镜请将介质设为 mirror。")
        if self.uses_fno and (not coaxial or self.has_freeform or (self.has_toroid and mirrors)):
            raise ValueError("偏轴、自由曲面或含柱面与环曲面的反射系统不支持像方或近轴工作 F/#，请改用 EPD、浮动光阑、物方 NA 或物方锥角。")
        signs = _propagation_signs(self.surfaces)
        for i, s in enumerate(self.surfaces):
            direction = signs[i]
            if not s.is_toroidal and (s.radius_x is not None or s.a2 or s.a12 or s.a14):
                raise ValueError(f"第 {i+1} 面的 X 旋转半径及 A2、A12、A14 仅用于环曲面。")
            if not s.is_freeform and (s.poly_coeffs or s.zernike_coeffs or (not s.is_q and s.norm_radius is not None)):
                raise ValueError(f"第 {i+1} 面的归一化半径或自由曲面系数与面型不匹配。")
            if s.is_q:
                if s.norm_radius is None or any(s.asphere):
                    raise ValueError(f"S{i+1} Q 型面需指定归一化半径，不能混用 A3–A10。")
            elif any(s.q_coefficients):
                raise ValueError(f"S{i+1} 的 Q0–Q7 仅用于 Q 型面。")
            if s.is_polynomial and (any(s.asphere) or s.zernike_coeffs):
                raise ValueError(f"第 {i+1} 面为 XY 多项式自由曲面，不能同时设置径向非球面 A3–A10 或 Zernike 系数。")
            if s.is_zernike and (any(s.asphere) or s.poly_coeffs):
                raise ValueError(f"第 {i+1} 面为 Zernike 自由曲面，不能同时设置径向非球面 A3–A10 或 XY 多项式系数。")
            next_is_cb = i + 1 < len(self.surfaces) and self.surfaces[i + 1].is_coordinate_break
            if s.is_coordinate_break:
                if s.is_mirror:
                    raise ValueError(f"第 {i+1} 面为坐标断点，不能设为反射面 mirror。")
                if s.radius is not None or s.conic != 0 or any(s.asphere):
                    raise ValueError(f"第 {i+1} 面为坐标断点，曲率半径、圆锥和非球面系数须留空或为零。")
                if s.stop:
                    raise ValueError(f"第 {i+1} 面为坐标断点，不能设为光阑面。")
                if s.apertures:
                    raise ValueError(f"第 {i+1} 面为坐标断点，不支持孔径与遮光。")
                if s.clear is not None:
                    raise ValueError(f"第 {i+1} 面为坐标断点，无物理通光半径，请留空。")
                if s.mech is not None:
                    raise ValueError(f"第 {i+1} 面为坐标断点，无物理机械半直径，请留空。")
                if s.coating != "ideal" or s.layers:
                    raise ValueError(f"第 {i+1} 面为坐标断点，不支持膜层设置。")
                if s.coord_return == "none":
                    if s.return_surface is not None:
                        raise ValueError(f"第 {i+1} 面未启用坐标返回，请留空 return_surface。")
                else:
                    if s.return_surface is None:
                        raise ValueError(f"第 {i+1} 面启用了坐标返回，请指定目标面号 return_surface（0 表示全局基准）。")
                    if s.return_surface >= i + 1:
                        raise ValueError(f"第 {i+1} 面的坐标返回目标 S{s.return_surface} 必须位于当前面之前。")
                    if s.has_transform:
                        raise ValueError(f"第 {i+1} 面启用了坐标返回，请将手动偏心与倾斜参数保持为零。")
            else:
                if not self.is_solved(i + 1, "gap"):
                    if coaxial:
                        if s.gap * direction <= 0:
                            if direction < 0:
                                raise ValueError(f"第 {i+1} 面位于奇数次反射后的反向传播空间，轴向间隔须小于 0。")
                            raise ValueError(f"第 {i+1} 面的轴向间隔必须大于 0。")
                    elif not next_is_cb:
                        if mirrors:
                            if s.gap == 0:
                                raise ValueError(f"第 {i+1} 面的轴向间隔不能为 0（仅紧邻坐标断点前允许为 0）。")
                        elif s.gap <= 0:
                            raise ValueError(f"第 {i+1} 面的轴向间隔必须大于 0。")
                if s.n is None:
                    raise ValueError(f"第 {i+1} 面缺少介质折射率、玻璃牌号或 mirror。")
                if s.is_mirror and (s.coating != "ideal" or s.layers):
                    raise ValueError(f"第 {i+1} 面为反射面，当前仅支持理想反射 ideal。")
                if s.clear is None:
                    raise ValueError(f"第 {i+1} 面缺少通光半径 clear。")
                if s.coord_return != "none" or s.return_surface is not None:
                    raise ValueError(f"第 {i+1} 面不是坐标断点，不能设置坐标返回。")
        if sum(s.stop for s in self.surfaces) != 1:
            raise ValueError("请指定一个光阑面。")
        if (not coaxial or mirrors or self.has_toroid or self.has_freeform) and self.solves:
            for rule in self.solves:
                if (self.has_toroid or self.has_freeform) and not isinstance(rule, (Pickup, MaterialPickup)):
                    raise ValueError(f"S{rule.surface} 的 {rule.kind} 求解不适用于柱面、环曲面或自由曲面系统。")
                if not coaxial and not isinstance(rule, (Pickup, MaterialPickup)):
                    raise ValueError(f"S{rule.surface} 的 {rule.kind} 求解仅支持同轴系统，含偏心、倾斜或坐标断点时请先解除。")
                if mirrors and not isinstance(rule, (Pickup, ParaxialFocus)):
                    raise ValueError(f"S{rule.surface} 的 {rule.kind} 求解暂不支持反射系统，反射系统目前支持同量纲拾取与同轴近轴焦点求解。")
                if rule.surface <= len(self.surfaces) and self.surfaces[rule.surface - 1].is_coordinate_break:
                    raise ValueError(f"S{rule.surface} 为坐标断点，不支持参数求解。")
                if (
                    isinstance(rule, (Pickup, MaterialPickup))
                    and rule.source <= len(self.surfaces)
                    and self.surfaces[rule.source - 1].is_coordinate_break
                ):
                    raise ValueError(f"S{rule.source} 为坐标断点，不能作为拾取源。")
        focus = None
        angle = None
        for rule in self.solves:
            if isinstance(rule, (SurfacePower, MarginalSlope, ParaxialFocus, ReferenceRay)):
                if rule.wavelength_nm not in self.wavelengths:
                    raise ValueError(f"S{rule.surface} 求解引用的 {rule.wavelength_nm:g} nm 不在波长表中。")
            if isinstance(rule, ReferenceRay):
                if rule.field_deg not in self.fields or rule.px**2 + rule.py**2 > 1:
                    raise ValueError(f"S{rule.surface} 求解需要已有视场和单位圆内的光瞳坐标。")
            if isinstance(rule, RayAngle):
                if angle is not None:
                    raise ValueError("每个镜头只支持一个实光线出射角求解。")
                angle = rule
            if isinstance(rule, (ParaxialFocus, RayHeight)):
                focus = rule
        if angle:
            from .optical_solves import solve_angle

            if angle.surface > len(self.surfaces) or any(
                r is not angle and r.surface == angle.surface and r.parameter == "radius" for r in self.solves
            ):
                raise ValueError(f"S{angle.surface} 不存在或半径已由其他规则控制。")
            self.surfaces = solve_angle(self, angle).surfaces
            return self
        for i, s in enumerate(self.surfaces):
            if (s.coating == "film") != bool(s.layers):
                raise ValueError(f"第 {i+1} 面的薄膜类型与膜层列表不一致。")
            if self.polarization == "ignore" and s.coating != "ideal":
                raise ValueError(f"第 {i+1} 面启用了膜层，请选择无偏振或指定偏振态。")
            if self.is_solved(i+1, "n") or s.is_mirror:
                continue
            if isinstance(s.n, str):
                try:
                    e = self.environment
                    s._indices = glass_indices(s.n, tuple(self.wavelengths),
                                               e.temperature_c if e else None,
                                               e.pressure_atm if e else 1.0)
                except ValueError as exc:
                    raise ValueError(f"第 {i + 1} 面材料 {s.n}：{exc}") from exc
            if isinstance(s.n, list) and len(s.n) != len(self.wavelengths):
                raise ValueError(f"第 {i + 1} 面的折射率数量与波长数量不一致。")
        if self.solves:
            self.surfaces = resolve_surfaces(self)
        for i, s in enumerate(self.surfaces):
            prev = (1.0,) * len(self.wavelengths) if i == 0 else tuple(
                self.surfaces[i - 1].index(j) for j in range(len(self.wavelengths))
            )
            if s.is_coordinate_break:
                if s.n is None:
                    s._indices = prev
                elif any(not math.isclose(s.index(j), prev[j], rel_tol=0.0, abs_tol=1e-12)
                         for j in range(len(self.wavelengths))):
                    raise ValueError(f"第 {i + 1} 面为坐标断点，介质折射率必须与前面介质一致。")
                continue
            if s.is_mirror:
                s._indices = prev
            if s.radius == 0 or (s.radius is None and s.conic != 0):
                raise ValueError("平面的半径请留空，圆锥系数设为零。")
            if s.radius is not None and (1 + s.conic) * (s.clear / s.radius) ** 2 >= 1:
                raise ValueError(f"第 {i + 1} 面在指定口径内无有效面型。")
            if s.is_toroidal:
                _validate_toroid(s, i+1)
            if (s.is_zernike or s.is_q) and s.norm_radius is not None and s.clear > s.norm_radius + 1e-12:
                raise ValueError(f"第 {i+1} 面净半口径 {s.clear:g} mm 超出归一化半径 {s.norm_radius:g} mm。")
            if s.mech is not None and s.mech < s.clear - 1e-12:
                raise ValueError(f"第 {i + 1} 面机械半直径 {s.mech:g} mm 小于净半口径 {s.clear:g} mm。")
        if any(self.surfaces[-1].index(i) != 1 for i in range(len(self.wavelengths))):
            raise ValueError("像方介质的折射率必须为 1。")
        if not coaxial:
            return self
        for i, s in enumerate(self.surfaces):
            after = self.surfaces[i + 1] if i + 1 < len(self.surfaces) else None
            if after is None and focus:
                from .optical_solves import solve_image

                s = solve_image(self, focus)
                self.surfaces[i] = s
            edge = min(s.clear, after.clear) if after else s.clear
            if i == 0 and self.object_distance_mm is not None:
                h, sag = minimum_sag_difference(None, s, 0, s.clear)
                if self.object_distance_mm + sag <= 0:
                    raise ValueError(f"物面与首面在半径 {h:g} mm 处相交。")
            if signs[i] > 0:
                h, delta = minimum_sag_difference(s, after, 0, edge)
                distance = s.gap + delta
            else:
                h, delta = minimum_sag_difference(after, s, 0, edge)
                distance = -s.gap + delta
            if not math.isfinite(distance) or distance <= 0:
                raise ValueError(f"第 {i + 1} 面与下一面相交或间距无效，半径 {h:g} mm。")
        return self


def propagation_signs(lens: Lens) -> list[int]:
    return _propagation_signs(lens.surfaces)


def require_coaxial(lens: Lens, operation: str, *, allow_toroidal=False, allow_freeform=False):
    if not lens.is_coaxial:
        raise ValueError(f"{operation}仅支持同轴系统，当前镜头包含偏心、倾斜或坐标断点。")
    if lens.has_toroid and not allow_toroidal:
        raise ValueError(f"{operation}尚不支持柱面或环曲面。请使用几何追迹、点列图或表面截面分析。")
    if lens.has_freeform and not allow_freeform:
        raise ValueError(f"{operation}尚不支持 XY 多项式或 Zernike 自由曲面。请使用几何追迹、点列图、单光线追迹或表面截面分析。")


def require_transmissive(lens: Lens, operation: str):
    if lens.has_mirrors:
        raise ValueError(f"{operation}当前仅支持纯透射系统，当前镜头包含反射面。")


def _rotation_x(rad: float):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)


def _rotation_y(rad: float):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=float)


def _rotation_z(rad: float):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=float)


def _apply_local_transform(origin, rotation, surface: Surface):
    tx = math.radians(surface.tilt_x_deg)
    ty = math.radians(surface.tilt_y_deg)
    tz = math.radians(surface.tilt_z_deg)
    offset = np.array([surface.decenter_x_mm, surface.decenter_y_mm, 0.0], dtype=float)
    if surface.tilt_order == "decenter_then_tilt":
        # OpticStudio Order = 0: 先局部 XY 偏心，再按内旋 X -> Y' -> Z'' 倾斜。
        new_origin = origin + rotation @ offset
        new_rotation = rotation @ _rotation_x(tx) @ _rotation_y(ty) @ _rotation_z(tz)
    else:
        # OpticStudio Order = 1: 先按内旋 Z -> Y' -> X'' 倾斜，再沿新坐标系 XY 偏心。
        new_rotation = rotation @ _rotation_z(tz) @ _rotation_y(ty) @ _rotation_x(tx)
        new_origin = origin + new_rotation @ offset
    return new_origin, new_rotation


@dataclass(frozen=True)
class SurfaceFrame:
    surface: int | Literal["image"]
    surface_type: Literal["standard", "qbfs", "qcon", "toroidal", "polynomial", "zernike", "coordinate_break", "image"]
    origin: np.ndarray
    rotation: np.ndarray
    before_rotation: np.ndarray

    @property
    def euler_xyz(self) -> tuple[float, float, float]:
        # Optiland CoordinateSystem 组合顺序为 Rz(rz) @ Ry(ry) @ Rx(rx)，对应 SciPy 外旋 'xyz'。
        angles = Rotation.from_matrix(self.rotation).as_euler("xyz")
        return float(angles[0]), float(angles[1]), float(angles[2])

    def to_dict(self):
        return {
            "surface": self.surface,
            "surface_type": self.surface_type,
            "origin_mm": [float(v) for v in self.origin],
            "rotation": [[float(v) for v in row] for row in self.rotation],
            "axes": {
                "x": [float(v) for v in self.rotation[:, 0]],
                "y": [float(v) for v in self.rotation[:, 1]],
                "z": [float(v) for v in self.rotation[:, 2]],
            },
        }


def surface_frames(lens: Lens) -> list[SurfaceFrame]:
    """按顺序解析每个镜面及像面在全局坐标系中的原点与局部坐标基（R 列为局部 X/Y/Z 轴）。"""
    global_origin = np.zeros(3, dtype=float)
    global_rotation = np.eye(3, dtype=float)
    by_index: dict[int, tuple[np.ndarray, np.ndarray]] = {0: (global_origin, global_rotation)}
    origin = global_origin.copy()
    rotation = global_rotation.copy()
    frames: list[SurfaceFrame] = []
    for i, s in enumerate(lens.surfaces, 1):
        before = rotation.copy()
        if s.is_coordinate_break:
            if s.coord_return == "none":
                surf_origin, surf_rotation = _apply_local_transform(origin, rotation, s)
            else:
                target_origin, target_rotation = by_index[s.return_surface]
                if s.coord_return == "orientation":
                    surf_origin, surf_rotation = origin.copy(), target_rotation.copy()
                elif s.coord_return == "orientation_xy":
                    local_pos = target_rotation.T @ (origin - target_origin)
                    surf_origin = target_origin + target_rotation @ np.array([0.0, 0.0, local_pos[2]])
                    surf_rotation = target_rotation.copy()
                else:
                    surf_origin, surf_rotation = target_origin.copy(), target_rotation.copy()
            frames.append(SurfaceFrame(i, "coordinate_break", surf_origin, surf_rotation, before))
            by_index[i] = (surf_origin, surf_rotation)
            origin = surf_origin + s.gap * surf_rotation[:, 2]
            rotation = surf_rotation.copy()
        else:
            if s.has_transform:
                surf_origin, surf_rotation = _apply_local_transform(origin, rotation, s)
            else:
                surf_origin, surf_rotation = origin.copy(), rotation.copy()
            frames.append(SurfaceFrame(i, s.surface_type, surf_origin, surf_rotation, before))
            by_index[i] = (surf_origin, surf_rotation)
            origin = origin + s.gap * rotation[:, 2]
    frames.append(SurfaceFrame("image", "image", origin.copy(), rotation.copy(), rotation.copy()))
    return frames


def _validate_toroid(s, number):
    if any(s.asphere[::2]):
        raise ValueError(f"第 {number} 面为环曲面，Y 向只允许 A2 至 A14 的偶次项。")
    if s.radius_x is None:
        return
    if abs(s.radius_x) <= s.clear:
        raise ValueError(f"第 {number} 面的 X 旋转半径绝对值必须大于净半口径。")
    # 整个圆盘内应满足 sign(R)·(R-zY) > |x|，否则发生翻支或法线奇异。
    # 在 y≥0 上，基圆锥和各幂项分别单调。逐项取区间上界，只细分无法确认的段。
    sign = math.copysign(1, s.radius_x)
    c = 1/s.radius if s.radius else 0
    def terms(h):
        base = c*h**2 / (1 + math.sqrt(1-(1+s.conic)*(c*h)**2))
        return [sign*base, *(sign*a*h**k for k, a in s.meridian_terms())]

    pending = [(0., s.clear)]
    while pending:
        lo, hi = pending.pop()
        left, right = terms(lo), terms(hi)
        width = math.sqrt(max(0., s.clear**2-lo**2))
        limit = abs(s.radius_x)-width
        if sum(map(max, left, right)) < limit:
            continue
        mid = (lo+hi)/2
        if sum(left) >= limit or sum(right) >= abs(s.radius_x) or not lo < mid < hi:
            raise ValueError(f"第 {number} 面在 Y={lo:g} 至 {hi:g} mm 内超出环曲面有效域。")
        pending.extend(((lo, mid), (mid, hi)))


def _toroidal_gap(first, last, lo, hi):
    """固定顶点间隔外的矢高差。双轴镜面对称，只在第一象限采样并细化极小点。"""
    from scipy.ndimage import label, minimum_filter, minimum_position
    from scipy.optimize import minimize

    def profile(s):
        if s is None:
            return lambda r, a: 0.
        if s.is_toroidal or s.is_freeform:
            geometry = s.local_geometry()
            def sag(r, a):
                h = np.minimum(r, s.clear)
                return geometry.sag(h*np.cos(a), h*np.sin(a))
            return sag
        return lambda r, a: s.sag(np.minimum(r, s.clear))

    front, back = profile(first), profile(last)

    def delta(ra):
        r, a = ra
        return back(r, a)-front(r, a)

    full_azimuth = any(s and s.is_freeform for s in (first, last))
    max_angle = 2.0 * np.pi if full_azimuth else np.pi / 2
    angle_steps = 65 if full_azimuth else 33
    radius, angle = np.meshgrid(np.linspace(lo, hi, 65), np.linspace(0, max_angle, angle_steps))
    grid = delta((radius, angle))
    if not np.isfinite(grid).all():
        raise ValueError("公共通光口径内存在无效非旋转对称矢高。")
    # 分开细化不同的局部低点，平坦的连通区域只取一处。保留边缘原始采样值。
    groups, count = label(grid == minimum_filter(grid, size=3))
    best = (math.inf, 0.)
    for i in minimum_position(grid, groups, np.arange(1, count+1)):
        seed = [radius[i], angle[i]]
        result = minimize(delta, seed, bounds=[(lo, hi), (0., max_angle)], method="L-BFGS-B")
        if not result.success or not math.isfinite(result.fun):
            raise ValueError(f"非旋转对称面间隔极小值搜索未收敛，{result.message}")
        best = min(best, (grid[i], radius[i]), (result.fun, result.x[0]))
    return float(best[1]), float(best[0])


def minimum_sag_difference(first, last, lo, hi, *, samples=0):
    """返回使后面矢高减前面矢高最小的半径和矢高差。None 表示平面，口径外等高。"""
    if any(s and (s.is_toroidal or s.is_freeform) for s in (first, last)):
        return _toroidal_gap(first, last, lo, hi)
    def value(r):
        a = first.sag(min(r, first.clear)) if first else 0
        b = last.sag(min(r, last.clear)) if last else 0
        if not math.isfinite(b-a):
            raise ValueError(f"半径 {r:g} mm 处的矢高差无效。")
        return b-a

    cuts = {lo, hi}
    cuts.update(s.clear for s in (first, last) if s and lo < s.clear < hi)
    cuts = sorted(cuts)
    best = min((value(h), h) for h in cuts)
    if samples:
        for j in range(1, samples-1):
            h = lo + (hi-lo)*j/(samples-1)
            best = min(best, (value(h), h))

    for left, right in zip(cuts, cuts[1:]):
        # 每一段中参与求导的面固定。圆锥基底和各幂项的二阶导数在非负半径上分别单调。
        active = [(sign, s) for sign, s in ((-1, first), (1, last)) if s and left < s.clear]
        powers = [(k-2, k*(k-1)*sum(sign*getattr(s, f"a{k}") for sign, s in active))
                  for k in range(3, 11)]
        powers = [(p, c) for p, c in powers if c]
        # 相同基底的偏离先相减。区间内分别界定分子幂次和两个正分母。
        q = {}
        for sign, s in active:
            if s.is_q:
                _, _, second, alpha, beta = s.q_terms
                q[alpha, beta] = q.get((alpha, beta), 0.) + sign*second
        q_terms = [(alpha, beta, [(p, c) for p, c in enumerate(poly.coef) if c])
                   for (alpha, beta), poly in q.items()]
        cones = [(sign/s.radius, s) for sign, s in active if s.radius]
        if len(cones) == 2 and first.radius == last.radius and first.conic == last.conic:
            cones = []

        def slope(h):
            return sum(sign*s.sag_slope(h) for sign, s in active)

        pending = [(left, right, value(left), value(right))]
        while pending:
            a, b, va, vb = pending.pop()
            lower = upper = 0.0
            for c, s in cones:
                ca = c / (1 - (1+s.conic)*(a/s.radius)**2)**1.5
                cb = c / (1 - (1+s.conic)*(b/s.radius)**2)**1.5
                lower += min(ca, cb)
                upper += max(ca, cb)
            for p, c in powers:
                ca, cb = c*a**p, c*b**p
                lower += min(ca, cb)
                upper += max(ca, cb)
            for alpha, beta, terms in q_terms:
                low = high = 0.
                for p, c in terms:
                    ca, cb = c*a**p, c*b**p
                    low += min(ca, cb)
                    high += max(ca, cb)
                for k, exponent in ((alpha, 1.5), (beta, 2.5)):
                    da, db = (1-k*a*a)**exponent, (1-k*b*b)**exponent
                    low, high = min(low/da, low/db), max(high/da, high/db)
                lower += low
                upper += high
            if upper <= 0:
                continue  # 凹段的最小值必在端点
            if lower >= 0:
                if slope(a) < 0 < slope(b):
                    h = brentq(slope, a, b)
                    v = value(h)
                    if v < best[0]:
                        best = v, h
                continue
            # 线性插值误差给出整段下界。只有仍可能改善最小值的混合曲率段才继续二分。
            if min(va, vb) - upper*(b-a)**2/8 >= best[0] - 1e-11:
                continue
            h = (a+b)/2
            if not a < h < b:
                raise ValueError(f"半径 {h:g} mm 附近无法分辨矢高极小值。")
            v = value(h)
            best = min(best, (v, h))
            pending.extend(((a, h, va, v), (h, b, v, vb)))
    return best[1], best[0]


def minimum_gap(lens: Lens, surface: int):
    """相邻面公共通光口径内搜索轴向间隙极小值。末面与平面像面比较。"""
    require_coaxial(lens, "同轴最小轴向间隙计算", allow_toroidal=True, allow_freeform=True)
    current = lens.surfaces[surface - 1]
    following = lens.surfaces[surface] if surface < len(lens.surfaces) else None
    radius = min(current.clear, following.clear) if following else current.clear
    direction = propagation_signs(lens)[surface - 1]
    if direction > 0:
        h, delta = minimum_sag_difference(current, following, 0, radius, samples=129)
        clearance = current.gap + delta
    else:
        h, delta = minimum_sag_difference(following, current, 0, radius, samples=129)
        clearance = -current.gap + delta
    return {"surface": surface, "height_mm": h, "mm": clearance}


def transfer_matrix(lens: Lens, line: int):
    require_coaxial(lens, "近轴 ABCD 传输矩阵")
    return _matrix(lens.surfaces, line)


def _matrix(surfaces, line, *, to_next=False, initial_index=1.0, axis="y"):
    """光线坐标为 (h, n·u)。子面段从首面前的实际介质开始。"""
    a, b, c, d, n, direction = 1.0, 0.0, 0.0, 1.0, initial_index, 1
    for i, s in enumerate(surfaces):
        if s.is_mirror:
            direction = -direction
        m = direction * s.index(line)
        curvature = (1/s.radius_x if s.radius_x else 0.) if s.is_toroidal and axis == "x" else s.vertex_curvature
        power = (m - n) * curvature
        c, d = c - power * a, d - power * b
        if to_next or i + 1 < len(surfaces):
            a, b = a + s.gap * c / m, b + s.gap * d / m
        n = m
    return a, b, c, d


def first_order(lens: Lens, line: int):
    a, b, c, d = transfer_matrix(lens, line)
    if abs(c) < 1e-14:
        raise ValueError("系统为无焦或接近无焦，无法给出有限焦距。")
    final_sign = propagation_signs(lens)[-1]
    return {"efl_mm": -final_sign / c, "bfl_mm": -final_sign * a / c, "abcd": [[a, b], [c, d]]}


def cardinal_axis(surfaces, line, axis, n_in, n_out, matrix):
    """以首末面顶点为原点，物方、像方的正方向均沿 +Z。"""
    # Optiland ray_transfer_matrix 用 (h, u)，本地矩阵用 (h, n·u)。
    (a, b), (c, d) = np.asarray(matrix, dtype=float).tolist()
    b, c, d = b / n_in, c * n_out, d * n_out / n_in
    local = _matrix(surfaces, line, initial_index=n_in, axis=axis)
    if not all(math.isfinite(v) and math.isclose(v, ref, rel_tol=1e-10, abs_tol=1e-12)
               for v, ref in zip((a, b, c, d), local, strict=True)):
        raise ValueError(f"{axis.upper()}Z 的 Optiland 与本地近轴矩阵不一致。")
    afocal = max(abs(c), abs(local[2])) < 1e-14
    if not afocal and not math.isclose(c, local[2], rel_tol=1e-8):
        raise ValueError(f"{axis.upper()}Z 的光焦度相对误差过大，不能可靠地反求焦距。")
    result = dict(abcd=[[a, b], [c, d]], local_abcd=[list(local[:2]), list(local[2:])],
                  power_dpt=-1000 * c, afocal=afocal)
    if afocal:
        return dict(result, efl_mm=None, object_efl_mm=None, bfl_mm=None, planes=None)

    # T(z'/n') M T(-z/n) 的对角元分别为横向放大率 m、1/m。
    # 节点定义为角放大率 +1，故两侧介质不同时 m = n/n'。
    def conjugates(m):
        return dict(object_mm=n_in * (d - 1/m) / c, image_mm=n_out * (m - a) / c)

    focal = dict(object_mm=n_in * d / c, image_mm=-n_out * a / c)
    planes = dict(focal=focal, principal=conjugates(1), anti_principal=conjugates(-1),
                  nodal=conjugates(n_in/n_out), anti_nodal=conjugates(-n_in/n_out))
    return dict(result, efl_mm=-n_out/c, object_efl_mm=n_in/c, bfl_mm=focal["image_mm"], planes=planes)


def optical_elements(lens: Lens, line: int = 0) -> list[dict]:
    """将连续玻璃介质间隔归组为单片或胶合透镜元件，不跨越反射面与坐标断点。"""
    surfaces = lens.surfaces
    elements: list[dict] = []
    i = 0
    while i < len(surfaces):
        s = surfaces[i]
        if (
            not s.is_coordinate_break
            and not s.is_mirror
            and s.index(line) > 1.0
            and i + 1 < len(surfaces)
            and not surfaces[i + 1].is_coordinate_break
        ):
            indices = [i, i + 1]
            j = i + 1
            while (
                j < len(surfaces)
                and not surfaces[j].is_coordinate_break
                and not surfaces[j].is_mirror
                and surfaces[j].index(line) > 1.0
                and j + 1 < len(surfaces)
                and not surfaces[j + 1].is_coordinate_break
            ):
                indices.append(j + 1)
                j += 1
            group = [surfaces[k] for k in indices]
            clear_max = max(float(g.clear) for g in group if g.clear is not None)
            explicit = [float(g.mech) for g in group if g.mech is not None]
            mech_mm = max([clear_max, *explicit])
            elements.append({
                "index": len(elements) + 1,
                "surfaces": [k + 1 for k in indices],
                "clear_max_mm": clear_max,
                "mech_mm": mech_mm,
                "has_explicit_mech": bool(explicit),
            })
            i = j + 1
        else:
            i += 1
    return elements


def effective_mechanical_radii(lens: Lens, line: int = 0) -> list[float | None]:
    """返回每面的有效机械半直径（mm）：元件内各面取所属元件 mech_mm，独立面取 mech 或 clear，坐标断点为 None。"""
    radii: list[float | None] = [
        None if s.is_coordinate_break else float(s.mech if s.mech is not None else s.clear)
        for s in lens.surfaces
    ]
    for elem in optical_elements(lens, line):
        for surf_no in elem["surfaces"]:
            radii[surf_no - 1] = elem["mech_mm"]
    return radii

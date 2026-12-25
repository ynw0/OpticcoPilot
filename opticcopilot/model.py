"""轴对称顺序系统。长度用 mm，波长用 nm，视场为物方半角。"""

import math
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Positive = Annotated[float, Field(gt=0)]
Index = Annotated[float, Field(ge=1)]


Glass = Annotated[str, Field(pattern=r"^(?:[\w.-]+:[\w+.-]+|agf:[^:/\\,，\r\n]+:[^:/\\,，\s]+)$", max_length=192)]


def glass_indices(code: str, wavelengths: tuple[float, ...], temperature=None, pressure=1.0):
    if code.startswith("agf:"):
        from .catalogs import indices

        return indices(code, wavelengths, temperature, pressure)
    return _catalog_indices(code, wavelengths, temperature, pressure)


@lru_cache(maxsize=1024)
def _catalog_indices(code, wavelengths, temperature, pressure):
    import numpy as np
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
    material: str | None = Field(default=None, min_length=1, max_length=100)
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


class Surface(Model):
    comment: str = Field(default="", max_length=160)
    radius: float | None
    gap: Positive
    n: Index | list[Index] | Glass
    _indices: tuple[float, ...] = PrivateAttr(default=())
    clear: Positive
    stop: bool = False
    conic: float = 0

    coating: Literal["ideal", "fresnel", "film"] = "ideal"
    layers: list[Layer] = Field(default_factory=list, max_length=64)
    a3: float = 0
    a5: float = 0
    a7: float = 0
    a9: float = 0
    a4: float = 0
    a6: float = 0
    a8: float = 0
    a10: float = 0

    @property
    def asphere(self):
        return [self.a3, self.a4, self.a5, self.a6, self.a7, self.a8, self.a9, self.a10]

    def geometry(self):
        if any(self.asphere[::2]):
            return {"surface_type": "odd_asphere", "coefficients": [0.0, 0.0, *self.asphere]}
        if any(self.asphere):
            return {"surface_type": "even_asphere", "coefficients": [0.0, *self.asphere[1::2]]}
        return {"surface_type": "standard"}

    def index(self, line: int):
        if isinstance(self.n, str):
            return self._indices[line]
        return self.n[line] if isinstance(self.n, list) else self.n

    def sag(self, height):
        r2 = height**2
        delta = r2**2 * (self.a4 + r2 * (self.a6 + r2 * (self.a8 + r2 * self.a10)))
        delta += abs(height)**3 * (self.a3 + r2 * (self.a5 + r2 * (self.a7 + r2 * self.a9)))
        if self.radius is None:
            return delta
        return delta + (r2 / self.radius) / (
            1 + math.sqrt(1 - (1 + self.conic) * (height / self.radius) ** 2)
        )


SurfaceParameter = Literal["radius", "gap", "clear", "conic", "a3", "a4", "a5", "a6", "a7", "a8", "a9", "a10"]


class Pickup(Model):
    kind: Literal["pickup"]
    surface: int = Field(ge=1)
    parameter: SurfaceParameter
    source: int = Field(ge=1, description="源面号，使用同名参数")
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


Solve = Annotated[Pickup | EdgeThickness | TrackLength, Field(discriminator="kind")]


def resolve_surfaces(surfaces, solves):
    from graphlib import CycleError, TopologicalSorter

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
        if isinstance(rule, Pickup):
            if rule.source > n:
                raise ValueError(f"S{i} 的拾取源 S{rule.source} 超出范围。")
            deps = [(rule.source, param)]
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
        if isinstance(rule, Pickup):
            source = getattr(result[rule.source-1], param)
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
        if (not math.isfinite(value) or (param in ("gap", "clear") and value <= 0)
                or (param == "radius" and value == 0)):
            raise ValueError(f"S{i}.{param} 求解结果 {value:g} 不满足物理条件。")
        result[i-1] = surface.model_copy(update={param: value})
    return result


class Lens(Model):
    name: str = Field(min_length=1, max_length=120)
    epd: Positive | None = None
    aperture_type: Literal["EPD", "imageFNO", "objectNA", "float_by_stop_size",
                           "workingFNO", "objectCone"] = "EPD"
    aperture_value: Positive | None = None
    agf_absorption: bool = False
    environment: Environment | None = None
    polarization: Literal["ignore", "unpolarized", "H", "V", "L+45", "L-45", "RCP", "LCP"] = "ignore"
    field_weights: list[Positive] | None = None
    wavelength_weights: list[Positive] | None = None
    object_distance_mm: Positive | None = Field(default=None, description="物面至首面顶点的轴向距离，null 表示无穷远")
    aiming: Literal["paraxial", "iterative", "robust"] = "paraxial"
    wavelengths: list[Annotated[float, Field(gt=200, lt=100000)]] = Field(
        min_length=1, max_length=12
    )
    fields: list[Annotated[float, Field(ge=0, lt=90)]] = Field(
        min_length=1, max_length=20
    )
    surfaces: list[Surface] = Field(min_length=2, max_length=100)
    solves: list[Solve] = Field(default_factory=list)

    def is_solved(self, surface, parameter):
        return any(r.surface == surface and r.parameter == parameter for r in self.solves)

    @model_validator(mode="after")
    def validate_geometry(self):
        if self.solves:
            self.surfaces = resolve_surfaces(self.surfaces, self.solves)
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
        if self.fields != sorted(set(self.fields)) or self.fields[0] != 0:
            raise ValueError("请从轴上视场 0° 开始，按递增顺序输入视场。")
        if len(set(self.wavelengths)) != len(self.wavelengths):
            raise ValueError("波长不能重复。")
        if sum(s.stop for s in self.surfaces) != 1:
            raise ValueError("请指定一个光阑面。")
        for i, s in enumerate(self.surfaces):
            if (s.coating == "film") != bool(s.layers):
                raise ValueError(f"第 {i+1} 面的薄膜类型与膜层列表不一致。")
            if self.polarization == "ignore" and s.coating != "ideal":
                raise ValueError(f"第 {i+1} 面启用了膜层，请选择无偏振或指定偏振态。")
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
            if s.radius == 0 or (s.radius is None and s.conic != 0):
                raise ValueError("平面的半径请留空，圆锥系数设为零。")
            if s.radius is not None and (1 + s.conic) * (s.clear / s.radius) ** 2 >= 1:
                raise ValueError(f"第 {i + 1} 面在指定口径内无有效面型。")
        if any(self.surfaces[-1].index(i) != 1 for i in range(len(self.wavelengths))):
            raise ValueError("像方介质的折射率必须为 1。")
        for i, s in enumerate(self.surfaces):
            after = self.surfaces[i + 1] if i + 1 < len(self.surfaces) else None
            edge = min(s.clear, after.clear) if after else s.clear
            for j in range(1, 33):
                h = edge * j / 32
                if i == 0 and self.object_distance_mm is not None:
                    if self.object_distance_mm + s.sag(s.clear * j / 32) <= 0:
                        raise ValueError("物面与首面相交。")
                distance = s.gap + (after.sag(h) if after else 0) - s.sag(h)
                if not math.isfinite(distance) or distance <= 0:
                    raise ValueError(f"第 {i + 1} 面与下一面相交。")
        return self


def first_order(lens: Lens, line: int):
    a, b, c, d, n = 1.0, 0.0, 0.0, 1.0, 1.0
    for i, s in enumerate(lens.surfaces):
        m = s.index(line)
        power = (m - n) / s.radius if s.radius else 0.0
        c, d = c - power * a, d - power * b
        if i + 1 < len(lens.surfaces):
            a, b = a + s.gap * c / m, b + s.gap * d / m
        n = m
    if abs(c) < 1e-14:
        raise ValueError("系统为无焦或接近无焦，无法给出有限焦距。")
    return {"efl_mm": -1 / c, "bfl_mm": -a / c, "abcd": [[a, b], [c, d]]}

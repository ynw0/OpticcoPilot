"""轴对称顺序系统。长度用 mm，波长用 nm，视场为物方半角。"""

import math
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Positive = Annotated[float, Field(gt=0)]
Index = Annotated[float, Field(ge=1)]


class Surface(Model):
    radius: float | None
    gap: Positive
    n: Index | list[Index]
    clear: Positive
    stop: bool = False
    conic: float = 0

    def index(self, line: int):
        return self.n[line] if isinstance(self.n, list) else self.n

    def sag(self, height):
        if self.radius is None:
            return 0.0
        return (height**2 / self.radius) / (
            1 + math.sqrt(1 - (1 + self.conic) * (height / self.radius) ** 2)
        )


class Lens(Model):
    name: str = Field(min_length=1, max_length=120)
    epd: Positive
    wavelengths: list[Annotated[float, Field(gt=200, lt=100000)]] = Field(
        min_length=1, max_length=12
    )
    fields: list[Annotated[float, Field(ge=0, lt=90)]] = Field(
        min_length=1, max_length=20
    )
    surfaces: list[Surface] = Field(min_length=2, max_length=100)

    @model_validator(mode="after")
    def validate_geometry(self):
        if self.fields != sorted(set(self.fields)) or self.fields[0] != 0:
            raise ValueError("请从轴上视场 0° 开始，按递增顺序输入视场。")
        if len(set(self.wavelengths)) != len(self.wavelengths):
            raise ValueError("波长不能重复。")
        if sum(s.stop for s in self.surfaces) != 1:
            raise ValueError("请指定一个光阑面。")
        for i, s in enumerate(self.surfaces):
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
                if s.gap + (after.sag(h) if after else 0) - s.sag(h) <= 0:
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

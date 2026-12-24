"""交互界面、API 与语言模型调用相同的数值函数。"""

from typing import Literal

from pydantic import Field

from .aberrations import (
    Aberrations,
    Diffraction,
    SingleRay,
    Wavefront,
    aberrations,
    diffraction,
    single_ray,
    wavefront,
)
from .design import Optimization, Tolerance, optimize, tolerance
from .engines import (
    compare,
    ghosts,
    inspect_lens,
    load_source,
    native_analysis,
    search_lenses,
)
from .illumination import Illumination, illuminate
from .imaging import trace
from .model import Lens, Model, Positive


class Analysis(Model):
    with_distortion: bool = False
    frequency: Positive | None = None
    rings: int = Field(default=8, ge=2, le=64)
    grid: Literal[64, 128, 256, 512] = 128


class Search(Model):
    efl_mm: Positive
    limit: int = Field(default=5, ge=1, le=20)


class LensRecord(Model):
    record_id: str
    configuration_id: str | None = None
    prescription: Literal["summary", "full"] = "summary"


class Source(Model):
    key: str
    configuration_id: str | None = None
    monitor: str | None = None
    analysis: Literal["power", "ghosts", "imaging"] = "power"


class GhostSpec(Model):
    line: int = Field(default=0, ge=0)
    waist_mm: Positive = 2.0
    power_w: Positive = 1.0
    order: Literal[2, 4] = 2


class Empty(Model):
    pass


# 新建任务可先检索、计算独立场景或提交设计，再对候选处方继续分析。
INDEPENDENT_TOOLS = {"illuminate", "reference", "search", "inspect_lens", "propose"}


TOOLS = {
    "wavefront": (
        Wavefront,
        "实光线光程差分析，返回指定视场的 RMS 和峰谷值，单位为波长。可去除倾斜与活塞。",
    ),
    "aberrations": (
        Aberrations,
        "按谱线计算子午与弧矢光扇、纵向像差、场曲和主光线畸变。line 从 0 开始。光扇单位 μm，场曲和纵向像差单位 mm，畸变单位 %。",
    ),
    "diffraction": (
        Diffraction,
        "在指定谱线和处方视场计算单色 FFT PSF 与 Strehl 比。line 从 0 开始。",
    ),
    "single_ray": (
        SingleRay,
        "从归一化瞳坐标 px、py 发射真实光线，逐面返回坐标、方向余弦和通光状态。",
    ),
    "ghosts": (
        GhostSpec,
        "计算当前镜头的轴上高斯光束鬼像。line 从 0 开始。阶数 2 或 4，裸表面，材料无体吸收。",
    ),
    "analyze": (
        Analysis,
        "追迹当前镜头，按视场和波长返回几何 RMS 半径。指定频率时计算 T/S 两方向的单色 FFT MTF，频率单位 lp/mm。",
    ),
    "compare": (
        Empty,
        "用近轴矩阵、OS Optics 和 Optiland 复核当前镜头的有效焦距与后焦距。",
    ),
    "optimize": (
        Optimization,
        "在给定边界内优化并加密复算。面号从 1 开始，gap 为到下一面的轴向距离。starts 包含原处方，max_evaluations 按每个起点计算。可在 limits.field_rms 指定各视场的 RMS 半径上限。",
    ),
    "tolerance": (
        Tolerance,
        "按照独立正态分布抽样，逐个样本检查全部指定要求。sigma 为标准差。",
    ),
    "illuminate": (
        Illumination,
        "计算朗伯点光源照在同轴圆形探测器上的功率。可在中间位置加入圆形遮挡。",
    ),
    "search": (Search, "按有效焦距查找离线光学处方。相近焦距不代表符合全部要求。"),
    "inspect_lens": (
        LensRecord,
        "用检索结果的记录和配置编号查看结构与来源。summary 查看概要，full 读取整份原生模型及材料。多配置模型须另行核对配置，不能直接当作当前处方。",
    ),
    "reference": (
        Source,
        "计算独立的 OS Optics 案例或处方库记录。先查 power 得到观测面，再指定 monitor 做 ghosts 或 imaging。",
    ),
    "propose": (
        Lens,
        "提交轴对称透射系统的完整处方并追迹。物在无穷远，长度 mm，真空波长 nm，物方半视场角从 0° 递增。n 为面后折射率，clear 为通光半径。须指定唯一光阑，末面间隔为像面距离。",
    ),
}


def execute(name: str, args: dict, lens: Lens | None, detail=False):
    if lens is None and name not in INDEPENDENT_TOOLS:
        raise ValueError(f"{name} 需要镜头处方，请先用 propose 提交候选。")
    params = TOOLS[name][0].model_validate(args)
    if name == "aberrations":
        return aberrations(lens, params)
    if name == "wavefront":
        return wavefront(lens, params, detail)
    if name == "single_ray":
        return single_ray(lens, params)
    if name == "diffraction":
        return diffraction(lens, params, detail)
    if name == "analyze":
        return {"lines": trace(lens, detail=detail, **params.model_dump())}
    if name == "ghosts":
        return ghosts(lens, detail=detail, **params.model_dump())
    if name == "compare":
        return {"checks": compare(lens)}
    if name == "optimize":
        return optimize(lens, params)
    if name == "tolerance":
        return tolerance(lens, params)
    if name == "search":
        return search_lenses(**params.model_dump())
    if name == "inspect_lens":
        return inspect_lens(**params.model_dump())
    if name == "propose":
        return {"candidate": params.model_dump(), "lines": trace(params)}
    if name == "illuminate":
        result = illuminate(params)
        if not detail:
            result.pop("irradiance_w_m2")
        return result
    if name == "reference":
        data = native_analysis(
            load_source(params.key), **params.model_dump(exclude={"key"})
        )
        if not detail and "analysis" in data:
            data["analysis"].pop("arrays", None)
        return data
    raise ValueError("没有该工具。")

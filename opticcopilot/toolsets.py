"""光学工具分层、按需加载与渐进式领域说明书（Progressive Disclosure）。

将全部 47 个光学数值工具划分为：
- Tier 0 常驻核心（Core）：高频底座（propose/analyze/merit/diagnose）+ 编排控制原语，始终对模型可见；
- Tier 1 领域工具包（7 个 Toolset Pack）：初始仅在系统提示中提供一行目录索引，模型通过
  ``load_toolset`` 按需挂载完整 JSON Schema 与对应领域操作指南，避免每轮携带 50 个工具定义
  导致上下文膨胀与工具误选。

权限边界完全正交：按需加载后的工具仍严格受 ``PLAN_TOOLS``、锁定方案与 ``disabled_tools`` 约束。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field

from .model import Model

ToolsetName = Literal[
    "optimization",
    "materials",
    "aberration_spot",
    "wavefront_diffraction",
    "tolerance_zoom",
    "zemax_interop",
    "library_reports",
]

# Tier 0 常驻核心光学工具（高频底座，始终挂载）。
CORE_OPTICAL_TOOLS = frozenset({
    "propose",
    "analyze",
    "merit",
    "diagnose",
})

# Tier 0 Agent 编排控制工具（由 agent.py 根据模式与上下文决定是否注册）。
CORE_AGENT_TOOLS = frozenset({
    "update_plan",
    "ask_user",
    "read_record",
    "load_toolset",
    "spawn_subagents",
    "adopt_subagent_candidate",
    "memory",
    "terminal",
})


@dataclass(frozen=True)
class ToolsetSpec:
    name: ToolsetName
    title: str
    summary: str
    tools: frozenset[str]
    guide: str


TOOLSETS: dict[ToolsetName, ToolsetSpec] = {
    "optimization": ToolsetSpec(
        name="optimization",
        title="优化与求解",
        summary="评价表向导、制造约束生成、DLS/正交/Hammer 优化、参数扫描、镜组翻转、多方案比较与参数求解复核",
        tools=frozenset({
            "merit_wizard",
            "optimization_targets",
            "optimize",
            "scan",
            "candidate_study",
            "asphere_study",
            "reverse_elements",
            "solve_report",
        }),
        guide=(
            "优化与求解指南："
            "1) merit_wizard 仅使用已确认需求映射到当前方案草案，草案不自动更新工作方案，须区分已映射/未映射/冲突/实测超限；"
            "2) optimization_targets 补充 RMS 目标、瞳采样及 MINGAP/MINTH/MINEDGE/AXSPAN/SPACER/BOREGAP 尺寸约束，objective=inspect 仅复核已有尺寸硬约束，不把生成方案当实测结果；"
            "3) optimize 支持 method=dls（有界阻尼最小二乘）、orthogonal（无导数正交下降）与 hammer（多起点扰动+DLS），优化停滞不能证明结构不可能；"
            "4) candidate_study 同条件并行比较 1–8 个额外起点，best_number 只在通过硬约束方案中排名，complete=false 时说明未完成项；"
            "5) solve_report 复核拾取/边厚/总长/焦面/曲率求解目标与残差，受控单元格不得独立优化或偏移。"
            "6) asphere_study 比较各面单独增加偶次项的实算收益。先看原结构复核、约束及最差工况，区分拟合误差与优化后的矢高变化。"
            "7) reverse_elements 按完整镜片或镜组试翻，仅报告复算差异、最差工况及超限。原处方未改变，不得宣称已经采用。"
        ),
    ),
    "materials": ToolsetSpec(
        name="materials",
        title="玻璃目录与换材重优化",
        summary="查询 Optiland 与本机/内置 AGF 玻璃库、按工作谱线找相近玻璃、玻璃图/热光焦度比较、替换材料并同条件重优化",
        tools=frozenset({
            "glasses",
            "match_glasses",
            "glass_catalog",
            "substitute",
        }),
        guide=(
            "材料与换玻璃指南："
            "1) glasses 按牌号或厂家检索 Optiland 与本机/内置 AGF 目录各谱线折射率，返回可填入 n 的完整代号（如 schott:N-BK7、agf:builtin-CDGM:H-K9L）；"
            "2) match_glasses 按当前面后介质、谱线权重和温压在真实目录中查找折射率相近的候选，不改处方，单谱线不能推断色散，整镜性能需用 substitute 复核；"
            "3) glass_catalog 比较色散、热光焦度系数与内透射率，单材料热系数不代表整镜无热化；"
            "4) substitute 对指定面后材料逐一替换，传 optimization 可在相同硬约束下对原材料与候选同条件并行重优化。核对各工况 RMS 增幅与最差视场，区分可审阅的 alternative 和推荐的 candidate。采购/供货约束只采信有来源记录，缺失不得判通过。"
            "5) 仅在需要保单片光焦度时给 substitute 传当前波长表中的 preserve_power_nm。查看 power_adjustment 的残差和重优化后的 optimized_element，不能据此推断整镜焦距不变。"
        ),
    ),
    "aberration_spot": ToolsetSpec(
        name="aberration_spot",
        title="点列、光线像差与几何扫描",
        summary="多色标准点列图（含 OS 同瞳复算）、离焦/多结构点列矩阵、光扇/场曲/畸变、离焦、足迹、逐面光线与近轴对照",
        tools=frozenset({
            "standard_spot",
            "spot_matrix",
            "aberrations",
            "field_survey",
            "footprint",
            "auto_apertures",
            "convert_fields",
            "through_focus",
            "single_ray",
            "compare",
        }),
        guide=(
            "像差与点列指南："
            "1) standard_spot 复用 Optiland 原生多色点列图，支持 compare_os=true 同瞳对照，导出逐点坐标设 include_points=true；"
            "2) spot_matrix 覆盖多结构×离焦×波长×视场，横向色移建议选 common_centroid 查看 ΔY；"
            "3) aberrations 给子午/弧矢光扇(μm)、场曲/纵像差(mm)与畸变(%)；through_focus 实际移像面查离焦 RMS 与 T/S MTF；"
            "4) auto_apertures 按全视场全波长实光线自动计算净半口径与元件机械半直径（保护光阑与求解面，不修改当前镜头）；"
            "5) single_ray 支持偏心/倾斜/坐标断点，输出局部与全局交点、法线、方向余弦与累计光程；compare 用三引擎复核 EFL/BFL。"
        ),
    ),
    "wavefront_diffraction": ToolsetSpec(
        name="wavefront_diffraction",
        title="波前、衍射、Zernike 与工程分析",
        summary="镜组 XZ/YZ 光学基点、OPD 截面、四种 Zernike 制式、二维全视场像差、FFT PSF/Strehl、干涉/傅科/对比度损失、惠更斯 MTF、多色圈入能量与自适应有效入瞳",
        tools=frozenset({
            "wavefront",
            "zernike",
            "full_field",
            "diffraction",
            "wave_optics",
            "engineering",
            "polarization_ray",
            "polarization_pupil_map",
            "polarization_transmission",
            "image_simulation",
            "fiber_coupling",
        }),
        guide=(
            "波前与衍射指南："
            "1) wavefront 算主光线参考球全瞳及双轴 OPD 截面(λ)；zernike 支持 osa(0..27)/fringe/standard/annular(1起算)，比较前统一制式、项数、采样、去项与遮拦比；"
            "2) full_field 逐场追迹实光线 OPD 联合拟合 Standard Zernike，报告离焦、像散与彗差幅值和方向、失效点与残差，不以赛德尔近似替代实光线波前；"
            "3) wave_optics 为单色标量分析：interferogram 默认各臂主光线零相位，include_opl=true 需说明起点与偏置，max_step_waves>0.5 先提 grid；foucault 刀口遮挡侧；contrast_loss 相对同振幅零相位；"
            "4) engineering 按 kind 选择 seidel/yni/axial_color/vignetting/field_map/wave_rms_spectrum/wave_rms_focus/wave_rms_map/poly_focus_mtf/geometric_focus_mtf/mtf3d/huygens_mtf/huygens_focus_mtf/huygens_field_mtf/diffraction_energy/geometric_energy。"
            "cardinal_points 按 first_surface、last_surface 和 line 查同轴透射面段两方向焦距、主面和节点。"
            "working_fno 按 line 查两方向入瞳、像方和近轴工作 F/# 及各场实光线工作 F/#。"
            "vignetting 加密 converged=false 时不可判达标或全遮挡，VIGN 不能代替透过通量；YNI 仅作近轴冷反射指标。"
        ),
    ),
    "tolerance_zoom": ToolsetSpec(
        name="tolerance_zoom",
        title="公差、灵敏度与变焦行程",
        summary="单项灵敏度、蒙特卡洛与协方差相关公差抽样、单件装调复算、凸轮变焦行程与镜筒干涉检查",
        tools=frozenset({
            "tolerance",
            "tolerance_wizard",
            "sensitivity",
            "inverse_sensitivity",
            "tolerance_replay",
            "zoom_sweep",
        }),
        guide=(
            "公差与变焦指南："
            "1) 公差分析先冻结名义光学解，再施加制造误差与显式补偿器，保留机械拾取联动；sensitivity 估 ±σ 斜率；"
            "2) tolerance 支持分组或对称半正定 covariance 协方差矩阵，区分合格/超差/无法判定；tolerance_replay 按序号复算单件样本；"
            "3) zoom_sweep 只判定已采样位置，区分未完成加密、超限、无效与未知；未提供毛坯外径 blanks 或筒段 bores 时不得宣称装配检查通过。"
        ),
    ),
    "zemax_interop": ToolsetSpec(
        name="zemax_interop",
        title="Zemax ZMX 与 ZOS-API 互操作",
        summary="本地 ZMX 检索/载入/导出、ZOS-API 环境探测、离/在线光斑对照、原生 DLS 优化与 LDE 回读审阅",
        tools=frozenset({
            "zemax_library",
            "zemax_sample",
            "zmx_export",
            "zos_connection",
            "zos_compare",
            "zos_optimize",
            "zos_lde",
        }),
        guide=(
            "Zemax 与 ZOS-API 指南："
            "1) zemax_library/zemax_sample 读取本地 ZMX，必须说明未映射行与转换范围；zmx_export 导出顺序 ZMX 与依赖包，核对 merit_count 与 notes 并提示使用下载按钮；"
            "2) zos_compare 默认 prepare 生成离线复核包；standalone/extension 仅在用户明确要求时调用，mismatch/incomplete 不能称全部达标；"
            "3) zos_optimize 运行原生 DLS 后必须用 zos_lde 按原工作方案复核同瞳光斑、native_issues 与 blockers，由用户决定是否保留候选。"
        ),
    ),
    "library_reports": ToolsetSpec(
        name="library_reports",
        title="初始结构库、独立场景与专业报告",
        summary="离线镜头库检索与查阅、OS Optics 原生案例、独立照明与鬼像、需求校验、专业多图报告与版本对比",
        tools=frozenset({
            "search",
            "inspect_lens",
            "reference",
            "illuminate",
            "ghosts",
            "professional_report",
            "version_compare",
            "requirements_validate",
            "element_drawing",
            "sag_table",
            "export_dxf",
        }),
        guide=(
            "设计库、独立场景与报告指南："
            "1) search/inspect_lens 检索离线初始结构，核实材料与工况后用 propose 提交完整镜头；"
            "2) requirements_validate 校验需求单位、来源与硬约束冲突；"
            "3) professional_report 与 version_compare 按同一采样和硬约束输出逐结构复算报告；"
            "4) reference/illuminate/ghosts 独立于当前成像工作设计，不得用其他系统结果替代当前镜头结论。"
        ),
    ),
}

TOOL_TO_TOOLSET: dict[str, ToolsetName] = {
    tool_name: pack_name
    for pack_name, spec in TOOLSETS.items()
    for tool_name in spec.tools
}


class LoadToolset(Model):
    packs: list[ToolsetName] = Field(
        min_length=1,
        max_length=7,
        description="需要按需挂载的光学工具包名称列表，例如 ['optimization', 'materials']",
    )


def default_active_toolsets(
    *,
    lens: Any,
    plan: Any = None,
    working_plan: Any = None,
    zoom: Any = None,
    requirements: Any = None,
) -> set[ToolsetName]:
    """根据当前工程上下文自动预挂载最相关的 0–2 个工具包，减少首轮无谓加载往返。"""
    active: set[ToolsetName] = set()
    if lens is None:
        active.add("library_reports")
    if plan is not None or working_plan is not None or (requirements is not None and getattr(requirements, "confirmed", False)):
        active.add("optimization")
    if zoom is not None:
        active.add("tolerance_zoom")
    return active


def filter_active_tools(
    all_functions: dict[str, dict[str, Any]],
    active_toolsets: Iterable[str],
    *,
    progressive: bool = True,
) -> dict[str, dict[str, Any]]:
    """根据当前已激活的工具包过滤暴露给模型的工具字典。"""
    if not progressive:
        return dict(all_functions)
    allowed: set[str] = set(CORE_OPTICAL_TOOLS) | set(CORE_AGENT_TOOLS)
    for pack_name in active_toolsets:
        spec = TOOLSETS.get(pack_name)  # type: ignore[arg-type]
        if spec is not None:
            allowed.update(spec.tools)
    return {
        name: schema for name, schema in all_functions.items()
        if name in allowed or name.startswith("mcp_")
    }


def toolset_catalog_prompt(
    all_functions: dict[str, dict[str, Any]],
    active_toolsets: Iterable[str],
) -> str:
    """生成紧凑的按需工具包目录及已挂载工具包的领域速查（仅列当前模式有权限的工具）。"""
    active = set(active_toolsets)
    lines = ["\n\n## 按需光学工具包（调用 load_toolset 加载完整参数定义）"]
    loaded_guides: list[str] = []
    unloaded_any = False
    for name, spec in TOOLSETS.items():
        permitted = sorted(t for t in spec.tools if t in all_functions)
        if not permitted:
            continue
        if name in active:
            lines.append(f"- `{name}`（{spec.title}，已加载）：{', '.join(permitted)}")
            loaded_guides.append(f"- {spec.guide}")
        else:
            unloaded_any = True
            lines.append(f"- `{name}`（{spec.title}，未加载）：{spec.summary}；含 {', '.join(permitted)}")
    if unloaded_any:
        lines.append("需要未加载工具时，先调用 `load_toolset(packs=[...])` 一次加载所需工具包，再执行具体计算。")
    if loaded_guides:
        lines.append("\n### 已加载工具包操作要点")
        lines.extend(loaded_guides)
    return "\n".join(lines)


def apply_load_toolset(
    requested: Iterable[str],
    all_functions: dict[str, dict[str, Any]],
    active_toolsets: set[str],
) -> dict[str, Any]:
    """执行 load_toolset 请求并返回新挂载工具清单与领域速查说明。"""
    loaded: list[str] = []
    already_active: list[str] = []
    unavailable: list[str] = []
    newly_available: list[str] = []
    guides: dict[str, str] = {}

    for pack_name in requested:
        spec = TOOLSETS.get(pack_name)  # type: ignore[arg-type]
        if spec is None:
            raise ValueError(f"未知的工具包：{pack_name}")
        permitted = sorted(t for t in spec.tools if t in all_functions)
        if not permitted:
            unavailable.append(pack_name)
            continue
        if pack_name in active_toolsets:
            already_active.append(pack_name)
        else:
            active_toolsets.add(pack_name)
            loaded.append(pack_name)
            newly_available.extend(permitted)
        guides[pack_name] = spec.guide

    return {
        "loaded": loaded,
        "already_active": already_active,
        "unavailable_in_current_mode": unavailable,
        "newly_available_tools": sorted(set(newly_available)),
        "active_toolsets": sorted(active_toolsets),
        "guides": guides,
    }


def tools_catalog_metadata() -> dict[str, Any]:
    """供 /api/toolsets 与前端展示的工具分层元数据。"""
    return {
        "core_optical": sorted(CORE_OPTICAL_TOOLS),
        "core_agent": sorted(CORE_AGENT_TOOLS),
        "toolsets": {
            name: {
                "title": spec.title,
                "summary": spec.summary,
                "tools": sorted(spec.tools),
            }
            for name, spec in TOOLSETS.items()
        },
    }

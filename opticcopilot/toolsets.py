"""光学工具分层、按需加载与渐进式领域说明书（Progressive Disclosure）。

将全部光学数值工具划分为：
- Tier 0 常驻核心（Core）：高频底座（propose/analyze/merit/diagnose）+ 编排控制原语，始终对模型可见；
- Tier 1 领域工具包（8 个 Toolset Pack）：初始仅在系统提示中提供一行目录索引，模型通过
  ``load_toolset`` 按需挂载完整 JSON Schema 与对应领域操作指南，避免每轮携带全部工具定义
  与无关领域细则导致上下文膨胀与注意力稀释。

权限边界完全正交：按需加载后的工具仍严格受 ``PLAN_TOOLS``、锁定方案与 ``disabled_tools`` 约束。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field

from .model import Model

ToolsetName = Literal[
    "modeling",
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

    def guide_for(self, functions):
        # 指南按编号分条。部分工具被禁用时，只保留当前能执行的条目。
        disabled = (TOOL_TO_TOOLSET.keys() | CORE_OPTICAL_TOOLS) - functions.keys()
        clauses = re.split(r"(?=\b\d+\) )", self.guide)
        return "".join(c for c in clauses if disabled.isdisjoint(re.findall(r"[a-z_]+", c)))


TOOLSETS: dict[ToolsetName, ToolsetSpec] = {
    "modeling": ToolsetSpec(
        name="modeling",
        title="建模与结构改造",
        summary="整体焦距/口径缩放、单片拆双片或双胶合、安全插片、翻转/移光阑/开关非球面/删片、快速对焦与几何自愈",
        tools=frozenset({
            "scale_lens",
            "split_element",
            "merge_element",
            "insert_element",
            "edit_surface_ops",
            "quick_focus",
            "heal_geometry",
        }),
        guide=(
            "建模与结构改造指南："
            "1) 优先用确定性结构原语修改镜头，避免手写整份 JSON 导致曲率/厚度错乱。"
            "2) scale_lens 按 factor 或 target_efl_mm 整体缩放曲率、间隔、口径与非球面系数（自动按阶次缩放 a2–a14），靶面传 sensor_mm=[宽,高] 和 diagonal_fov_deg 对角全视场或 target_efl_mm。preserve=bfl/ttl 保后焦距或总长，检查实际边场像高、最小片厚及到达率。候选固定原求解。"
            "3) heal_geometry 修复负/过薄中心厚与气隙、按全视场实光线扩展截光净口径并近轴对焦。4) quick_focus 用 paraxial（当前物距的近轴像距）或 rms（多色加权一维寻优）找最佳像面；"
            "5) split_element 按薄透镜光焦度初值拆为空气双片（air_spaced）或双胶合（doublet）。merge_element 将完整双片合为指定材料的单片并核对参考色光焦度。6) insert_element 在指定气隙插入单片/双胶合/保护窗；"
            "7) edit_surface_ops 支持 flip_element（翻转完整镜组）、move_stop（移动或插入光阑）、toggle_asphere（开关非球面项）与 delete_element（删除面/元件）。"
            "结构操作会迁移原方案。conflicts 非空时交工程师指定新引用，禁止自行删除约束。reoptimize=true 对原结构和改后结构执行同预算优化。"
            "8) 完整镜头字段：radius、gap、n（折射率、目录:牌号如 schott:N-BK7 或 'mirror'）、clear、stop、conic、a3–a10，coating 为 ideal/fresnel/film（film 需 layers 含 n/k/thickness_nm）。保留未授权更改的孔径、物距、环境、偏振与权重。"
        ),
    ),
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
            "1) merit_wizard 仅使用已确认需求映射到当前方案草案，草案不自动更新工作方案，须区分已映射/未映射/冲突/未复算与实测超限，指引用户在优化向导审阅保留；"
            "2) optimization_targets 补充 RMS 目标、瞳采样及批量制造约束，仅生成可编辑方案，省略 plan 沿用当前工作方案，不把生成方案当实测结果。MINGAP 查公共口径最小气隙，MINTH 查整片玻璃，MINEDGE 查边缘环带，AXSPAN 取实体镜片轴向包络（不含像距），SPACER 查相邻平隔圈轴向空间（留意口径重叠与等高边台假设）；镜筒配合用 blanks 与 bores 生成 BOREGAP 单边间隙下限，不得以通光直径推测毛坯外径，applicable=false 表示轴向分离无径向实测值，区分负间隙干涉、零接触与不足预留。dimensions 默认预览，objective=inspect 逐结构复核直接尺寸硬约束；"
            "3) 评价操作数与单位：RMS/R80/GEO/RMSX/RMSY 为 μm，DIST 为绝对百分比，PASS 为比例，FLUX 为相对通量，MTFT/MTFS 及多色 POLYT/POLYS 必填频率 lp/mm（多色不指定单谱线），CRA 为度，WFE 为去倾斜活塞后 RMS 波数，STREHL 为比值，MECS/MECT/MECA 为剪切 MTF（填 frequency_lp_mm），FOUC 取实测阴影 RMS 差（图像留本地，传空对象沿用当前方案勿编造图像）；EPD/EFL/BFL/TTL/GAP/EDGE/CHIEF/REAR/EFLX/EFLY/BFLX/BFLY/CHRD 为 mm，CURV 为 mm⁻¹，CONIC/FNO/WFNO/SFNO/TFNO 无量纲，TCOB/TCIM 为 °，YNIP 为 mm（近轴冷反射），AIMERR 为 μm，VCX/VCY/VDX/VDY 与 PUPX/PUPY（%）不自动写入镜头。权重 0 仅监视，hard=true 必须满足；行号从 1 起算且只引用同结构前行，MIN/MAX 取极值，ADD/SUB/MUL/DIV/IF 须保持单位合法（加减与 IF 同单位，乘至少一项无量纲，除同单位或分母无量纲）；"
            "4) 求解器 solves：pickup 从同量纲 source_parameter 拾取（乘 factor 加 offset），material 联动材料，edge 控边厚，length 控面间总长，paraxial_focus/ray_height 控末像距，power/marginal_slope（mode=f_number 控近轴 F/#）/ray_angle 控半径，均指定 wavelength_nm。用 solve_report 复核残差，保留已有求解，受控单元格不得独立优化或偏移；"
            "5) optimize 支持 dls/orthogonal/hammer；快速聚焦只调末面 gap，无评价行时 limits.rms_axis 可选 radial/x/y；优化停滞不能证明结构不可能或片数不足；"
            "6) candidate_study 同条件并行比较 1–8 个额外起点，best_number 只在通过硬约束方案中排名，complete=false 说明未完成项；"
            "Q 型面选 surface_type=qbfs 或 qcon，norm_radius≥clear，q0–q7 单位 mm。stages.basis=qcon 可对多面偶次项等价换基，qbfs 从标准圆锥面起步。max_order=4+2n 对应 Qn。分阶段时 Q 系数可留空上下限，按单项峰值自动定界。"
            "7) optimize.stages 可设 glass_surfaces、catalog 与 asphere_surfaces、max_order、edge_um。由净半径换算边界，禁止模型估填高阶系数范围。模型玻璃只供搜索，吸附实材后复核二级光谱。MAXSLOPE 控斜率，SLOPEREV 连续抑制反弯，INFLECT 控拐点数，BFSDEV/BFSRMS 单位 μm。8) asphere_study 逐面评估偶次非球面化实算收益，区分拟合误差与矢高变化。9) reverse_elements 只读试翻完整镜组，不改变原镜头。"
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
            "4) substitute 对指定面后材料逐一替换，传 optimization 可在相同硬约束下对原材料与候选同条件并行重优化。核对各工况 RMS 增幅与最差视场，区分可审阅的 alternative 和推荐的 candidate。采购/供货约束只采信有来源记录，缺失不得判通过；"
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
            "3) aberrations 给子午/弧矢光扇(μm)、场曲/纵像差(mm)与畸变(%)；through_focus 实际移像面查离焦 RMS 与 T/S MTF；用 FOCUS_OFFSET 评价近轴焦面偏差，调焦须在同一实际像面复核 TTL、机械距离、全部谱线、视场和 T/S，不可用轴上峰值证明全场达标；"
            "4) 镜面 apertures 按顺序组合后受 clear 外圆约束。footprint 查看逐面首次失效原因，区分遮光区域、无效交点与其他失光；auto_apertures 按全视场全波长实光线计算净半口径与机械半直径（保护光阑与求解面，不修改当前镜头）；"
            "5) single_ray 支持偏心/倾斜/坐标断点，输出局部与全局交点、法线、方向余弦与累计光程（对应实光线操作数 REAX/Y/Z、REAA/B/C、OPL、AOI，surface 留空指像面）；compare 用三引擎复核 EFL/BFL。"
        ),
    ),
    "wavefront_diffraction": ToolsetSpec(
        name="wavefront_diffraction",
        title="波前、衍射、Zernike 与工程分析",
        summary="镜组 XZ/YZ 光学基点、OPD 截面、四种 Zernike 制式、二维全视场像差、FFT PSF/Strehl、干涉/傅科/对比度损失、惠更斯 MTF、偏振、像面模拟与光纤耦合",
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
            "1) wavefront、单场 zernike、object_cone、wave_rms_focus 和 wave_rms_spectrum 按 field_number（从 1 开始）选场。wavefront 给出主光线参考球全瞳及固定瞳轴 OPD 截面(λ)。zernike 用 scan=fields 遍历系统场点，±X/Y 为物方轴扫描。osa 从 0 编号，fringe/standard/annular 从 1 编号。ZERN 取有符号 λ 并保留活塞和倾斜，比较前统一制式、项数、采样、去项与遮拦比，缺失视场不可用于判断达标；"
            "2) full_field 逐场追迹实光线 OPD 联合拟合 Standard Zernike，报告离焦、像散与彗差幅值和方向、有效点与网格外点、失效点与残差，不能用最大场赛德尔近似代替实光线波前；"
            "3) wave_optics 为单色标量分析：interferogram 默认各臂主光线零相位，按方案结构名选臂（省略 configurations 沿用当前方案），include_opl=true 说明起点、A-B 光程差 mm 与相位偏置 λ，顶点参考限小偏移，出瞳投影只影响显示；foucault 刀口方向表示遮挡侧；contrast_loss 相对同振幅零相位；max_step_waves>0.5 时先提 grid 复核；"
            "4) 柱面与环曲面：surface_type=toroidal，radius 为 Y 基圆半径，radius_x 为 X 旋转半径，仅用 Y 向 a2–a14 偶次项；analyze 不启用畸变，同轴读 paraxial_axes.x/y，FFT MTF 欠采样提 grid；用 wavefront/zernike 或 engineering 的 huygens/huygens_mtf/huygens_focus_mtf/huygens_field_mtf（以 YZ 出瞳定参考球，undersampled 先加密）；环曲面支持 radius_x 变量和公差，不能用单一焦距或 OS 同瞳复算；二维场本地 MTF 沿像面 Y(T)/X(S)，未旋转到局部子午方向；"
            "5) engineering(kind=cardinal_points) 查同轴透射镜组 XZ/YZ 焦距与基点（afocal 不报有限焦距，基点非实光线最佳焦面）；working_fno 按 line 查双轴入瞳与工作 F/#，镜头用 working_fno_line 选孔径参考色，柱面与环曲面用 fno_axis=x/y 定义像方或近轴工作 F/#；vignetting 求通光面积比（VIGN 为补数，不能代替通量），pupil_refinements 1–5 加密，converged=false 时不可判达标或全遮挡；objectCone 的单光线与波前按同一物点发射，OPD RMS 按立体角加权，object_cone 区分到达条数比、passed_weight 与 flux；YNI 仅作近轴冷反射指标。"
        ),
    ),
    "tolerance_zoom": ToolsetSpec(
        name="tolerance_zoom",
        title="公差、灵敏度与变焦行程",
        summary="单项灵敏度、反灵敏度、公差向导、蒙特卡洛与协方差相关公差抽样、单件装调复算、凸轮变焦行程与镜筒干涉检查",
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
            "1) 公差分析先冻结名义光学解，再施加制造误差与显式补偿器，保留机械拾取联动；sensitivity 估 ±σ 斜率与主导误差源，inverse_sensitivity 反推允许公差极限，tolerance_wizard 按制造等级生成可编辑公差表；"
            "2) tolerance 支持分组或对称半正定 covariance 协方差矩阵，区分合格/超差/无法判定；tolerance_replay 按序号复算单件样本；"
            "3) 多重结构在 limits.configurations 指定，variables 为共享变量，offsets 的 delta 为相对基准增量（给 lower/upper 即独立变量），group_end 对 gap 刚性平移，pickup 取另一结构同项增量乘 factor 加 delta。环曲面拾取和增量可用 radius_x（平直按 0）与 a2 至 a14 偶次项。采用含 candidate_plan 候选后沿用该方案，空参数 merit/optimize 沿用该方案；"
            "4) zoom_sweep 只判定已采样位置，区分未完成加密、超限、无效与未知；未提供外径 blanks 或筒段 bores 时不得宣称装配检查通过。"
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
            "1) zemax_library/zemax_sample 读取本地 ZMX，必须说明未映射行与转换遗漏项；zmx_export 导出顺序 ZMX 与依赖包，核对 merit_count 与 notes 并提示使用下载按钮；"
            "2) zos_compare 默认 prepare 只给本地参考和离线包，仅用户明确要求原生复算时用 standalone、要求连接已打开工程时才用 extension。连接检测不代表完成计算，mismatch 未对照、incomplete 有光线缺失、compared 仍须核对实际偏差，不得称通过全部指标；"
            "3) zos_optimize 运行原生 DLS 后 optimized 仅代表原生评价值降低，必须用 zos_lde 按原工作方案复核同瞳光斑、超限项、native_issues 与 blockers，由用户决定是否保留候选。"
        ),
    ),
    "library_reports": ToolsetSpec(
        name="library_reports",
        title="初始结构库、独立场景与专业报告",
        summary="离线镜头库检索与查阅、OS Optics 原生案例、独立照明与鬼像、需求校验、专业多图报告、版本对比、元件工程图、矢高表与 DXF 导出",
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
            "1) search/inspect_lens 检索离线初始结构，核实材料与工况后用 propose 提交完整镜头，再配合 modeling 工具包缩放和改造；"
            "2) requirements_validate 校验需求单位、来源与硬约束冲突；"
            "3) professional_report 与 version_compare 按同一采样和硬约束输出逐结构复算报告；element_drawing/sag_table/export_dxf 生成工程图、矢高表与 2D DXF 轮廓；"
            "4) reference/illuminate/ghosts 独立于当前成像工作设计，说明工具无法建模的部分，不得用其他系统结果替代当前镜头结论。"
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
        max_length=8,
        description="需要按需挂载的光学工具包名称列表，例如 ['modeling', 'optimization', 'materials']",
    )


def default_active_toolsets(
    *,
    lens: Any,
    plan: Any = None,
    working_plan: Any = None,
    zoom: Any = None,
    requirements: Any = None,
) -> set[ToolsetName]:
    """根据当前工程上下文自动预挂载相关工具包，减少首轮无谓加载往返。"""
    active: set[ToolsetName] = set()
    if lens is None:
        active.add("library_reports")
        active.add("modeling")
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
    lines = ["\n\n## 按需光学工具包（调用 load_toolset 加载完整参数定义与领域细则）"]
    loaded_guides: list[str] = []
    unloaded_any = False
    for name, spec in TOOLSETS.items():
        permitted = sorted(t for t in spec.tools if t in all_functions)
        if not permitted:
            continue
        if name in active:
            lines.append(f"- `{name}`（{spec.title}，已加载）：{', '.join(permitted)}")
            loaded_guides.append(f"- {spec.guide_for(all_functions)}")
        else:
            unloaded_any = True
            lines.append(f"- `{name}`（{spec.title}，未加载）：{spec.summary}；含 {', '.join(permitted)}")
    if unloaded_any:
        lines.append("需要未加载工具时，先调用 `load_toolset(packs=[...])` 一次加载所需工具包，再执行具体计算。")
    if loaded_guides:
        lines.append("\n### 已加载工具包领域细则")
        lines.extend(loaded_guides)
    return "\n".join(lines)


def all_toolset_guides_prompt(all_functions: dict[str, dict[str, Any]]) -> str:
    """非渐进模式下挂载全部已授权工具包的领域细则，确保不丢失任何规则。"""
    guides = [
        f"- {spec.guide_for(all_functions)}"
        for spec in TOOLSETS.values()
        if any(t in all_functions for t in spec.tools)
    ]
    if not guides:
        return ""
    return "\n\n## 领域工具操作细则\n" + "\n".join(guides)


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
        guides[pack_name] = spec.guide_for(all_functions)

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

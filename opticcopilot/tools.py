"""交互界面、API 与语言模型调用相同的数值函数。"""

from typing import Literal

from pydantic import Field

from .aberrations import (
    Aberrations,
    Diffraction,
    FieldSurvey,
    FocusSeries,
    Footprint,
    field_survey,
    footprint,
    through_focus,
    zernike,
    ZernikeAnalysis,
    SingleRay,
    SpotMatrix, spot_matrix,
    Wavefront,
    aberrations,
    diffraction,
    single_ray,
    wavefront,
)
from .asphere_study import AsphereStudy, asphere_study
from .candidate_study import CandidateStudy, candidate_study
from .fields import FieldConversion, convert_fields
from .full_field import FullField, full_field
from .design import (
    MAX_OPERANDS, Configuration, Operand, Parameter, Variable, Substitution, substitute, TrialReplay, replay_trial,
    InverseSensitivity, Limits, Optimization, Scan, Sensitivity, Tolerance, ToleranceWizard,
    inverse_sensitivity, optimize, scan, sensitivity, summary, tolerance, tolerance_wizard,
)
from .diagnosis import Diagnosis, diagnose
from .modeling import (
    EditSurfaceOps,
    HealGeometry,
    InsertElement,
    QuickFocus,
    ScaleLens,
    SplitElement,
    edit_surface_ops,
    heal_geometry,
    insert_element,
    quick_focus,
    scale_lens,
    split_element,
)
from .engines import (
    compare,
    ghosts,
    inspect_lens,
    load_source,
    native_analysis,
    search_lenses,
)
from .illumination import Illumination, illuminate
from .merit_wizard import MeritWizard, merit_wizard
from .imaging import AutoAperture, analyze_lens, compute_apertures, trace
from .spot_analysis import StandardSpot, standard_spot
from .zoom import ZoomSweep, zoom_sweep
from .zos_lde import ZosLde, review_lde
from .zos_compare import ZosCompare, ZosConnection, ZosOptimize, compare_zos, probe
from .zmx import LibraryQuery, Sample, ZmxUnit, library, sample
from .engineering import Engineering, engineering
from .wave_optics import WaveOptics, wave_optics
from .optical_solves import solve_report
from .polarization import PolarizationPupilMap, PolarizationRay, PolarizationTransmission, polarization_pupil_map, polarization_ray_trace, polarization_transmission
from .image_fiber import FiberCoupling, ImageSimulation, fiber_coupling, image_simulation
from .drawing import ElementDrawing, ExportDxf, SagTable, element_drawing, export_dxf, sag_table
from .reverse_elements import ReverseElements, reverse_elements
from .optimization_targets import OptimizationTargets, optimization_targets
from .model import MAX_WAVELENGTHS, Environment, Lens, Model, Positive, glass_indices
from .requirements import RequirementsRecord, validate_requirements


from .reporting import ReportSpec, VersionCompareSpec, professional_report, version_compare
from .materials_catalog import GlassCatalog, GlassMatch, glass_catalog, match_glasses


class MeritEvaluation(Limits):
    observe_frequency_lp_mm: Positive | None = Field(
        default=None, description="附加监测各结构的单色 FFT MTF，单位 lp/mm，不改变评价目标或约束频率。"
    )


class Analysis(Model):
    include_mtf_curves: bool = Field(default=False, description="有 frequency 时一并保存各方向的原始频率与调制度数组")
    with_distortion: bool = False
    frequency: Positive | None = None
    maximum_frequency: float = Field(default=0, ge=0, description="MTF 曲线上限 lp/mm，0 自动。读数频率单独用 frequency。")
    rings: int = Field(default=8, ge=2, le=64)
    grid: Literal[64, 128, 256, 512] = 128


class GlassQuery(Model):
    environment: Environment | None = None
    query: str = Field(min_length=1, max_length=80)
    wavelengths: list[Positive] = Field(min_length=1, max_length=MAX_WAVELENGTHS)
    limit: int = Field(default=15, ge=1, le=50)


def glasses(spec: GlassQuery):
    from optiland.materials import MaterialRegistry
    from .catalogs import search_agf

    registry = MaterialRegistry.instance()
    query = spec.query.strip().casefold()
    if not query:
        raise ValueError("请输入玻璃牌号或厂家。")
    codes = [
        f"{catalog}:{name}"
        for catalog in registry.list_catalogs("glass")
        for name in registry.list_materials(catalog)
        if query in f"{catalog}:{name}".casefold()
    ]
    codes.extend(search_agf(query))
    codes.sort(key=lambda code: (code.casefold().split(":")[-1] != query, code))
    items = []
    for code in codes[:spec.limit]:
        try:
            e = spec.environment
            values = glass_indices(code, tuple(spec.wavelengths), e.temperature_c if e else None,
                                   e.pressure_atm if e else 1.0)
            items.append({"code": code, "indices": list(values)})
        except ValueError as exc:
            items.append({"code": code, "error": str(exc)})
    return {"wavelengths_nm": spec.wavelengths, "matches": len(codes), "items": items}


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


class ZmxExport(Model):
    operands: list[Operand] = Field(default_factory=list, max_length=MAX_OPERANDS)
    variables: list[Variable | Parameter] = Field(default_factory=list, max_length=30)
    configurations: list[Configuration] = Field(default_factory=list, max_length=30)
    unit: ZmxUnit = Field(default="MM", description="ZMX 镜头长度单位，工作台仍用 mm")
    line: int = Field(default=0, ge=0, description="主波长序号，从 0 开始")


class Empty(Model):
    pass


# 新建任务可先检索、计算独立场景或提交设计，再对候选设计继续分析。
INDEPENDENT_TOOLS = {"requirements_validate", "zemax_library", "zemax_sample", "glasses", "illuminate", "reference", "search", "inspect_lens", "propose"}

INDEPENDENT_TOOLS.update({"glass_catalog", "zos_connection"})


TOOLS = {
    "merit_wizard": (MeritWizard, "将已确认的 record 与 plan 合并成评价表草案。保留现有行及变量，列出原文、工况、重复与冲突。"
                     "evaluate=true 按方案的复核环数复算草案，未映射条件须单独核对。"),
    "requirements_validate": (RequirementsRecord, "审阅结构化需求：换算明确单位、核对来源、报告缺失与同工况硬约束冲突；不代替光学计算或用户确认。"),
    "match_glasses": (GlassMatch, "按当前面后介质、谱线权重和温压，在真实玻璃目录中找折射率相近的候选。"
                      "返回完整牌号和逐色差值，不改处方。单谱线不能推断色散，整镜性能需再用 substitute 复核。"),
    "glass_catalog": (GlassCatalog, "浏览实际 AGF/Optiland 玻璃目录、玻璃图和薄透镜热光焦度图；可选多种材料比较色散、内透射率、热特性及来源版本。"),
    "convert_fields": (
        FieldConversion,
        "在视场角(angle)、物高(object_height)、近轴像高(paraxial_image_height)和实像高(real_image_height)之间精确换算当前镜头的二维 (X, Y) 视场坐标。",
    ),
    "solve_report": (Empty, "复核当前镜头的参数求解，给出解值、参考条件、目标、实算值与残差。环曲面可同列拾取 radius_x 和 Y 向 a2–a14 偶次项，X 平直按 0 拾取。"),
    "reverse_elements": (
        ReverseElements,
        "只读复核同轴透射镜组翻转。first、last 是完整镜组首末面，包含两端。使用原工况复算，"
        "返回逐面映射、翻转处方、变量范围与前后评价，无自动采用或优化。澄光沿用当前工作方案。",
    ),
    "zemax_library": (LibraryQuery, "按名称搜索本机 ZemaxData 中的 ZMX 镜头数据，返回登记键。"),
    "zos_connection": (ZosConnection, "检查服务端 ZOS-API 环境。environment 不连接，standalone 实际启动独立实例，extension 只读连接交互扩展。读取授权和版本后断开。"),
    "zos_lde": (ZosLde, "report 传 ZOS-API 回读报告。交互扩展或指定文件先留空 selected 列出差异，再指定单元格复算。原生 DLS 须传原 plan 和包含 native_trace 的报告，留空 selected，整组复算同瞳点光斑。仅返回待审候选，不写回原生工程。"),
    "zos_optimize": (ZosOptimize, "将单结构评价表和有界变量交给 ZOS-API，支持半径、间隔、圆锥系数、Q0–Q7、普通非球面系数及环曲面 radius_x、Y 向 A2–A14 偶次项。prepare 生成优化包，standalone 在授权 Windows 独立副本运行原生 DLS 并逐场逐色追迹。max_rms_increase_um 限制各工况 RMS 增量。结果须用 zos_lde 复核。"),
    "zos_compare": (ZosCompare, "有限或无穷远 EPD、近轴瞄准的同轴透射系统，支持标准面、普通非球面、Q 型面、柱面和环曲面。按场号对照二维场角、物高或像高。prepare 生成复核包和本地参考，standalone 在授权 Windows 保存重载 ZOS，extension 只读核对已打开工程。报告回读差异和共同光线落点偏差，返回 ZIP。"),
    "zmx_export": (ZmxExport, "将当前镜头导出为顺序 ZMX，Qbfs 和 Qcon 采用原生 QED_TYPE，返回 UTF-16LE 文件的 Base64、依赖清单和可选附件 ZIP。line 指定主波长，像方和近轴工作 F/# 按 working_fno_line 定义，柱面与环曲面的方向 F/# 逐结构导出固定入瞳直径，configurations 传入除基准外的完整结构表，variables 指定共享变量标记，operands 指定评价表。请核对 merit_count 与 notes。"),
    "zemax_sample": (Sample, "从已登记的 key 读取 ZMX 顺序镜头数据快照，追迹并生成候选，需核对 notes 中的转换范围。"),
    "glasses": (GlassQuery, "检索 Optiland 与本机 AGF 目录玻璃。wavelengths 使用 nm，返回可填入 n 的完整代号及各谱线折射率。"),
    "optimization_targets": (
        OptimizationTargets,
        (
            "在当前镜头的 plan 末尾追加评价行，返回可编辑 plan，不执行优化。weighted_rms 按镜头谱线与视场权重分配总权重，"
            "blanks、bores 沿用变焦行程格式，每片毛坯与每个固定筒段配对检查单边间隙，轴向分离时径向间隙为空。"
            "objective=inspect 只复核 plan 中已有的直接尺寸硬约束，按原行号返回各结构余量，无需指定新增参数。"
            "spacers 按 surface、inner_radius_mm、outer_radius_mm、thickness_mm 设置平隔圈轴向空间下限。"
            "worst_rms 控制各结构内的最大 RMS，none 只追加约束。可设轴上 RMS 上限、镜片中心厚度、边厚、"
            "全径和环带最小片厚、内部空气间隙、实体轴向包络或总长。dimensions 只计算新增尺寸行的逐结构值及余量。"
            "plan.search_rings 和 plan.limits.verification_rings 分别设搜索及复核环数。"
        ),
    ),
    "merit": (
        MeritEvaluation,
        (
            "operands 和 field_rms 使用 field_number 选场（从 1 开始），旧 field_deg 仅匹配唯一 Y。操作数省略视场时逐场展开。"
            "二维场的 CHIEF、CRA 是 Y 分量，MTFS、MTFT 沿固定 X、Y 取样。"
            "RMSX、RMSY 为实光线相对质心的方向 RMS（μm），EFLX、EFLY、BFLX、BFLY 为整组方向焦距（mm）。"
            "WFNO、SFNO、TFNO 为指定谱线和视场的四边缘、弧矢、子午实光线工作 F/#，忽略面孔径。"
            "按 verification_rings（默认 12 环）复算基准和 configurations 中每个结构。报告逐结构操作数、光线和约束，以及加权评价函数。"
            "IMGDIST 从指定 surface 顶点量至像面，含保护窗。BFL 从最后一面量至平行光近轴焦点。"
            "FOCUS_OFFSET 为当前物距的近轴像面减实际像面，正值在传感器之后，单位 mm。"
            "MINGAP 指定 surface，取到下一面公共口径的最小轴向距离。MINTH 取指定镜片全径最小厚度，"
            "MINEDGE 取从 inner_radius_mm（默认两面较小的通光半径）起的环带最小厚度，口径外等高。"
            "BOREGAP 按镜片前面号 surface、外径 diameter_mm、筒段 start_mm、end_mm 和内径 inner_diameter_mm 计算最小单边间隙 mm，"
            "仅支持 >=。轴向分离时 applicable=false，value 为空，不计残差。"
            "SPACER 按两片间空气层起始面和隔圈内外半径计算平行端面可用轴向空间，不含遮光和外径校核。"
            "AXSPAN 取所有实体层轴向包络，不指定面号。单位均为 mm。"
            "评价行可用 configuration 限定基准或结构名。ADD/SUB/MUL/DIV 引用同结构前行 row_a、row_b 的单个实算值。"
            "MIN/MAX 取 row_a 全部结果的极值。IF 在 condition_row 满足自身目标时取 row_a，否则取 row_b。行号从 1 开始。"
            "YNIP 为指定光学面近轴 YNI，单位 mm，可指定波长，不填视场和瞳坐标。CHRD 为主光线离轴距离 mm，surface 省略时逐面展开（不含像面）。AIMERR 为光阑中心瞄准残差 μm，不指定面号。两者固定 px=py=0。"
            "OPL、AOI 用指定光线的累计光程 mm 和入射角 °，TCOB、TCIM 为物方和像方远心偏差 °。"
            "剪切 MTF 的 MECS、MECT 和 MECA 分别取弧矢、子午及两者平均，必填 frequency_lp_mm。"
            "wave_settings 可指定 grid、remove_tilt。FOUC 在其中指定刀口、配准和实测 shadow_image，返回阴影 RMS 差。"
            "ZERN 填 zernike_j，单位 λ，zernike_settings 可指定 basis、terms、obscuration，默认 OSA/ANSI 0 至 27。"
            "PUPX/PUPY 为光瞳像差截面峰值绝对值 %，VCX/VCY 和 VDX/VDY 分别为轴截距压缩和偏移，VIGN 为单位瞳遮挡面积比例。"
            "五项渐晕操作数可传 pupil_sampling 设置方位数、加密级数和容差，开启加密后未收敛会报错。"
        ),
    ),
    "professional_report": (ReportSpec, "按同一采样逐结构追迹，输出镜头版本指纹、RMS/MTF 等最差工况、评价函数、约束与复算数据。"),
    "version_compare": (VersionCompareSpec, "比较两份镜头几何及逐面差异，采用参考镜头共同工况和同一约束、采样复算。"),
    "tolerance_replay": (TrialReplay, "按原始设计、完整公差 plan 和从 1 开始的 sample 复算制造样本，返回补偿前后镜头、调节曲线和各结构结果。"),
    "zoom_sweep": (ZoomSweep, "变焦行程。可传凸轮转角 angles_deg、保形插值 pchip、实光线像面补偿 rms 与行程 stroke_mm、adaptive 加密、blanks 镜片外径及 bores 镜筒段。逐点追迹并报告未收敛区间。"),
    "scan": (Scan, "等距扫描一个参数的上下界，对每个值追迹并报告评价函数和约束。"),
    "sensitivity": (Sensitivity, "逐参数做 ±σ 追迹，估算评价函数斜率、变化量与 RSS 误差预算及主导误差源排序。"),
    "inverse_sensitivity": (InverseSensitivity, "按允许评价恶化增量或目标评价上限，用有界寻根反推各公差项的允许 ± 极限并输出建议公差表。"),
    "tolerance_wizard": (ToleranceWizard, "公差向导：按 Commercial / Precision / High Precision 制造等级一键生成可编辑公差表与默认补偿器。"),
    "substitute": (Substitution, "逐项替换指定面后的目录材料，按当前规则重算几何。可选 preserve_power_nm 指定工作谱线，替换时保持该片基准近轴光焦度，单片联调两面，胶合件只调空气侧。"
        "field_comparison 列出逐工况 RMS 变化，alternative 保留通过约束的处方供审阅。可指定 optimization 对原材料和各替换候选按同一方案真实重优化，优化后光焦度可改变。"
        "material_constraints 使用实查目录折射率/阿贝数/温区热色散和用户提供的可供货、报价及来源，缺失采购信息不视为满足硬约束。仅当满足全部条件且相对同条件原材料改善或解除材料限制时返回顶层 candidate。"),
    "diagnose": (Diagnosis, "按 plan 的结构、谱线和视场查径向或 X/Y 最大 RMS，指定 frequency_lp_mm 改查逐色最低 FFT MTF。"
                 "多谱线可设 polychromatic=true 查复色最弱场和逐色复 OTF 贡献。逐色列出实光线及适用的三级贡献和近轴 YNI。"
                 "同轴透射柱面和环曲面给出双轴焦距及方向 RMS。"
                 "仅在已有界限内逐变量正负试调，复算全部工况，不修改镜头。"),
    "engineering": (Engineering, "系统工程分析。surface 按面号输出矢高、斜率、曲率，柱面和环曲面分别输出 XZ、YZ 截面。"
                    "同轴透射柱面和环曲面的惠更斯 PSF 与 MTF 按两轴估计带宽，检查 undersampled 和外圈能量。"
                    "working_fno 按 line（从 0 开始）算同轴透射系统两向入瞳、像方和近轴工作 F/#，并在每个视场忽略面孔径追迹主光线和四边缘，给出实光线工作 F/#。"
                    "cardinal_points 按 line 计算同轴透射系统 first_surface 至 last_surface（从 1 开始，含两端，默认全镜）的 XZ/YZ 近轴基点与光焦度。物方位置相对首面，像方相对末面，沿 +Z 为正。"
                    "object_cone 对有限物距物方半锥角按 line、field_number 和 rings 追迹，"
                    "返回各环发射角、立体角权重、通过比例、相对通量和逐光线方向、失效面与像面坐标。"
                    "seidel 按最大场给出逐面三级系数和正负贡献，yni 为近轴冷反射指标，axial_color 逐色算近轴及实光线交轴色焦移（line 为参考，rings 为瞳带数）。vignetting 按 line 谱线计算所有视场的有效入瞳边缘、瞄准残差 μm 和渐晕因子，pupil_spokes 为初始方位数，rings 为径向分段，pupil_tolerance 为归一化半径容差。pupil_refinements=1 至 5 启用自适应加密，pupil_area_tolerance 为面积比绝对容差。bands、history 分别报告通光区间和收敛记录。field_map 按 map_size 奇数网格追迹二维场点并计算 RMS、通光和 X/Y 几何与 FFT MTF，frequency 单位 lp/mm。wave_rms_spectrum、wave_rms_focus、wave_rms_map 为波前 RMS 的波长、离焦及二维场分布；poly_focus_mtf、geometric_focus_mtf、mtf3d 为多色衍射离焦、几何离焦与三维空间频率 MTF。单场 PSF、MTF 频率曲线和离焦 MTF 可传 field_number（场号从 1 开始），省略时按唯一 Y 值 field_deg 选择。huygens_mtf 在当前像面计算 Y(T)、X(S) 频率曲线，huygens_all_fields=true 使用所有系统场点。huygens_focus_mtf、huygens_field_mtf 分别计算惠更斯离焦、随视场 MTF。三者的 frequency 为频率上限 lp/mm，huygens_all=false 仅用 line，huygens_pupil、huygens_image 为瞳面与像面每轴点数，huygens_pitch_um=0 自动采样，field_points=0 使用原场点。diffraction_energy、geometric_energy 为多色圈入能量与线扩散，line 为参考谱线（或 energy_reference=centroid）；energy_radius_um、energy_bins 控制计算半径和采样，source_width_um 为局部像面等效均匀线源宽度。按 kind 选择表面、膜系、光束、散射、像差、衍射、光谱或偏振。line 从 0 开始，surface 从 1 开始。"),
    "field_survey": (FieldSurvey, "逐谱线追迹全视场的主光线角度、横向色差与相对照度，line 为参考谱线。"),
    "full_field": (FullField, "二维全视场像差。逐点以实光线 OPD 联合拟合 Standard Zernike，报告离焦、初级像散与彗差的幅值和方向、指定项及残差。"
                   "field_deg 为 +Y 中心场，half_x/half_y 为半宽，无穷远用度、有限物距用物高 mm，0 取最大场。"
                   "仅对有效点按系数分量取均值和相对值。旋转对称透射镜头单列最大场的赛德尔三级近似，单位 mm。"),
    "footprint": (Footprint, "光线足迹与全系统首次失效统计。surface 从 1 开始，用局部坐标。losses 按面和区域区分净半口径外、孔径遮光、无效交点及其他失光，margin_mm 只量到外圆。"),
    "through_focus": (FocusSeries, "实际移动像面复算离焦 RMS 和单色 T/S FFT MTF。正值远离末面。"),
    "wave_optics": (WaveOptics, "实光线主光线参考球，标量单色。interferogram 用基准或 configurations 中的两臂，"
                    "可将其中一臂设为 null 表示理想球面波。sx/sy/sr 定义归一化子孔径，include_opl 计入主光线光程差。"
                    "foucault 用 block_side 指定被挡侧，knife_um 相对像面主光线。"
                    "contrast_loss 用 frequency (lp/mm) 和 direction 计算复瞳自相关的局部损失。"
                    "grid 为每轴点数。maps 的行沿瞳面 Y 递增，列沿 X 递增。"),
    "zernike": (ZernikeAnalysis, "实光线主光线参考球 OPD 拟合。basis=osa 从 0 编号，fringe、standard、annular 从 1 编号。"
                "terms 为项数，annular 的 obscuration 为遮拦半径比。scan=single 用 field_number（从 1 开始），fields 逐系统场点拟合，±X 或 ±Y 沿物方轴扫描可指定 field_points。"
                "逐项返回有符号 λ 和 nm，附有效点数、条件数和拟合残差。"),
    "standard_spot": (StandardSpot, "Optiland 原生 SpotDiagram，默认逐色瞄准、公共像面参考叠加。centroid_rms_um 为逐色质心半径，rms_um 相对所选参考。field_number 从 1 开始选单场，line 从 0 开始选单波长，reference_line 指定多色主光线。可选颜色、符号、图格宽度与六角、方格、随机采样。include_points=true 返回各波长实际绝对落点，可选 OS 同瞳复算。"),
    "spot_matrix": (SpotMatrix, "逐结构、离焦、波长及视场追迹点列。centroid 或 chief 独立参考，common_centroid 或 common_chief 共用 line 谱线参考。返回质心、参考偏移、两种 RMS 和通光数。"),
    "wavefront": (
        Wavefront,
        "按 field_number（从 1 开始）选场，返回实光线光程差 RMS、峰谷值及固定 Py / Px 轴采样截面，单位 λ。被挡光线返回空值。可去除倾斜与活塞。objectCone 按物方立体角加权，截面列出有符号发射角 °。",
    ),
    "aberrations": (
        Aberrations,
        "按谱线计算子午与弧矢光扇、纵向像差、场曲和主光线畸变。line 从 0 开始。光扇单位 μm，场曲和纵向像差单位 mm，畸变单位 %。",
    ),
    "diffraction": (
        Diffraction,
        "在指定谱线和镜头数据视场计算单色 FFT PSF 与 Strehl 比。line 从 0 开始。",
    ),
    "single_ray": (
        SingleRay,
        "按场号 field_number（从 1 开始）、谱线 line（从 0 开始）和归一化瞳点 px、py 追迹实光线。支持透射、反射、折反射、偏心倾斜、坐标断点与折叠光路。逐面返回局部和全局交点（mm）、法线、方向余弦、入射角和光轴夹角（度）、折射率、传播方向、分段与累计光程（mm）、通光状态及坐标基。有限物距以物点为零，无穷远以过全局原点的入射波前为零。",
    ),
    "polarization_ray": (
        PolarizationRay,
        "按场号 field_number（从 1 开始）、谱线 line（从 0 开始）、瞳点 px、py 与 input_state 逐面追迹。复用 Optiland 膜层传输矩阵输出各面 s/p 振幅与相位、透射率/反射率、二向衰减、相位延迟、累计 Stokes、DOP、Jones 与 Mueller 矩阵。",
    ),
    "polarization_pupil_map": (
        PolarizationPupilMap,
        "全光瞳偏振光瞳图（对标 Zemax Polarization Pupil Map）：复用 Optiland 批量实光线追迹与膜层传输矩阵，在单位光瞳网格上计算各瞳点透射率、二向衰减、相位延迟、Stokes 矢量及偏振椭圆参数，并支持 ZOS-API 原生对照。",
    ),
    "polarization_transmission": (
        PolarizationTransmission,
        "偏振透过率曲线（对标 Zemax Polarization Transmission）：按视场（光瞳平均）或光瞳主截面计算各波长无偏振、X 偏振与 Y 偏振透过率及最大偏振分裂度，并支持 ZOS-API 原生对照。",
    ),
    "image_simulation": (
        ImageSimulation,
        "像面模拟（对标 Zemax Image Simulation）：复用 Optiland 主光线畸变、相对照度与多区空变 FFT PSF，对内置靶标或自定义图片执行畸变映射、渐晕衰减与方位旋转空变卷积，输出模拟像面图与各视场区 Strehl/FWHM/畸变汇总。3D 直投影使用同尺寸深度图分层追迹，detector 指定矩形探测器的列、行、像元间距和填充率。低照度时分别估计全场和可见目标的 SNR。目标范围仅为几何采样。微光与热像属于显示预览。",
    ),
    "fiber_coupling": (
        FiberCoupling,
        "单模光纤耦合效率（对标 Zemax Single Mode Fiber Coupling）：复用 Optiland FFTPSF 复振幅场与高斯基模做二维复重叠积分，输出接收效率、系统效率、插入损耗（dB）及横向偏心/倾斜/轴向离焦失调曲线与 1 dB 容差。",
    ),
    "element_drawing": (
        ElementDrawing,
        "ISO 10110 镜片元件工程图（对标 Zemax ISO Element Drawing）：按元件编号生成含剖面轮廓、外径/中心厚/边缘厚、曲率半径、镀膜及 ISO 10110 公差栏（0/–5/）的矢量 SVG 与 PDF。",
    ),
    "sag_table": (
        SagTable,
        "光学面矢高表（对标 Zemax Sag Table）：计算指定面或全部光学面在不同径向高度的精确矢高、最佳拟合球面（BFS）半径、非球面偏离量（μm）与局部斜率（°），并输出可下载 CSV。",
    ),
    "export_dxf": (
        ExportDxf,
        "2D DXF 轮廓导出：复用 ezdxf 导出标准 R2010 毫米单位 2D DXF（含光轴、镜片闭合轮廓、净口径刻度与可选 Optiland 实光线），支持全系统截面或单片元件轮廓。",
    ),
    "ghosts": (
        GhostSpec,
        "计算当前镜头的轴上高斯光束鬼像。line 从 0 开始。阶数 2 或 4，裸表面，材料无体吸收。",
    ),
    "auto_apertures": (
        AutoAperture,
        "按全视场全波长实光线最大高度及安全余量自动计算各面净半口径与镜片机械半直径，区分用户固定口径（fixed）与自动口径（auto），并保护光阑与受求解控制的口径。",
    ),
    "analyze": (
        Analysis,
        "同轴透射柱面或环曲面不启用畸变，paraxial_axes 分列 XZ/YZ 近轴量。用 frequency 算双轴 FFT MTF，惠更斯积分用 engineering 的 huygens。"
        "追迹当前镜头，按视场和波长返回几何 RMS 半径。同轴系统（含同轴反射与折反射）指定频率时以完整瞳面网格（num_rays=grid、FFT=2×grid）计算 T/S 单色 FFT MTF，多波长时同步复用 PSF 返回全视场复色光衍射 MTF 和该频点的复 OTF（频率单位 lp/mm）；含偏心、倾斜或坐标断点的折叠/离轴系统仅作实光线追迹，近轴量留空，且不支持畸变与 FFT MTF。",
    ),
    "compare": (
        Empty,
        "用近轴矩阵、OS Optics 和 Optiland 复核当前镜头的有效焦距与后焦距。",
    ),
    "asphere_study": (
        AsphereStudy,
        "逐面比较偶次非球面化。surfaces 为面号列表，max_order 取 4/6/8/10，edge_um 为每项相对拟合初值的边缘变化幅度。"
        "省略 plan 时澄光沿用工作方案。分别求解原结构与每个单面方案，对照相同环数下的评价值与最差视场。"
        "delta_merit、delta_rms_um 为方案减原结构。区分拟合误差、最终矢高变化及硬约束，未完成项不可推断。",
    ),
    "candidate_study": (
        CandidateStudy,
        "多方案同条件比较。当前镜头也参加，generated 与 alternatives 合计 1–8 个额外起点。"
        "同一 plan 有变量则各自独立优化，无变量则只复核。按 plan.limits.verification_rings 复核每项并保留调用记录。"
        "只对通过硬约束的结果按评价函数排序，improved 表示相对原始输入改善。",
    ),
    "optimize": (
        Optimization,
        "stages={} 分阶段开放曲率、像距、厚度与高阶项并按原表终审。glass_surfaces 指定模型玻璃入口面，catalog 选吸附目录。"
        "asphere_surfaces 指定同步升阶面，basis=keep 保留面型，qcon 转换偶次面，qbfs 从标准圆锥面起步。max_order=4+2n 对应 Qn（n=0–7），普通偶次面至 A10。分阶段时 Q 系数上下限可同时留空，由 edge_um 按单项矢高峰值定界。按面限制 MAXSLOPE、INFLECT、SLOPEREV、BFSDEV/BFSRMS（μm）。"
        "同轴透射系统可对末面 gap 设正数范围快速聚焦。无评价行时 limits.rms_axis 选 radial、x 或 y，按视场与波长权重计算方向质心 RMS 的均方值。"
        "在给定边界内优化并加密复算。variables 设置共享变量，结构 offsets 指定 lower 与 upper 后作为独立变量。采用时同时保存 candidate 和 candidate_plan。面号从 1 开始，gap 为到下一面的轴向距离。starts 包含原设计，max_evaluations 按每个起点计算。method=dls 使用有界阻尼最小二乘，initial_damping 控制初始阻尼，difference_step 为变量区间的差分比例。预算含差分和拒步，至少为变量总数加 2。method=orthogonal 为无导数正交下降，direction_step 和 direction_tolerance 按变量区间归一化。method=hammer 使用本地多起点扰动、拉丁超立方与 DLS 重优化，starts 最少 2，默认 6，hammer_radius 按变量区间归一。runs 记录各起点的停止原因和试步，Hammer 的 alternative 是该起点复核合格的设计，仅 improved 表示改善。可在 limits.field_rms 指定各视场的 RMS 半径上限。limits.operands 非空时替代默认 RMS 目标。"
        "trajectory 按起点和阶段记录实际变量、最差 RMS 工况、失败原因和入选复核点。",
    ),
    "tolerance": (
        Tolerance,
        "按正态、均匀或三角分布抽样，逐件追迹所有结构。sigma 为标准差，group 控制共用误差；也可输入物理单位的对称半正定 covariance 矩阵（与 deviations 顺序一致，对角线为 sigma²，仅正态且 group=0）。输出所有实际抽样均值、标准差、协方差与相关系数，可指定 compensator 实物调节。",
    ),
    "illuminate": (
        Illumination,
        "计算朗伯点光源照在同轴圆形探测器上的功率。可在中间位置加入圆形遮挡。",
    ),
    "search": (Search, "按有效焦距查找离线镜头数据。相近焦距不代表符合全部要求。"),
    "inspect_lens": (
        LensRecord,
        "用检索结果的记录和配置编号查看结构与来源。summary 查看概要，full 读取整份原生模型及材料。多配置模型须另行核对配置，不能直接当作当前设计。",
    ),
    "reference": (
        Source,
        "计算独立的 OS Optics 案例或镜头库记录。先查 power 得到观测面，再指定 monitor 做 ghosts 或 imaging。",
    ),
    "propose": (
        Lens,
        "提交顺序光学系统的完整镜头数据并追迹，支持透射、反射面（n='mirror'）、折反射、逐面偏心/倾斜与坐标断点（含坐标返回）。物距 object_distance_mm 留空为无穷远，长度 mm，真空波长 nm，物方半视场角从 0° 递增。n 为面后折射率或 'mirror'，clear 为通光半径。须指定唯一光阑，末面间隔为像面距离（奇数次反射后同轴反向传播取负值）。",
    ),
    "scale_lens": (
        ScaleLens,
        "镜头定标。factor、target_efl_mm 或 sensor_mm=[宽,高] 配 diagonal_fov_deg 对角全视场。保留后焦距或总长用 preserve=bfl/ttl。可设 target_fno、min_edge_mm 和 min_ray_fraction，检查逐场实光线。候选固定原求解。",
    ),
    "split_element": (
        SplitElement,
        "按薄透镜光焦度初值将指定单片拆分为空气间隔双片（air_spaced）或双胶合镜组（doublet），自动分配厚度、气隙与口径并可选重对焦，返回已追迹候选。",
    ),
    "insert_element": (
        InsertElement,
        "在指定气隙插入单片（singlet）、双胶合（doublet）或保护窗（window），自动切分气隙与更新口径，返回已追迹候选。",
    ),
    "edit_surface_ops": (
        EditSurfaceOps,
        "原子级镜头结构编辑：flip_element 翻转完整镜组、move_stop 移动或插入光阑、toggle_asphere 开关非球面项、delete_element 删除面或元件，返回已追迹候选。",
    ),
    "quick_focus": (
        QuickFocus,
        "快速寻找最佳像面位置：paraxial 解当前物距的近轴像距，rms 按多色全视场加权 RMS 一维寻优，并可选同步更新净半口径，返回已追迹候选。",
    ),
    "heal_geometry": (
        HealGeometry,
        "自动修复负/过薄中心厚与气隙、按全视场实光线扩展截光净口径并可选近轴对焦，返回修复前后的实际到达条数和候选。",
    ),
}


def execute(name: str, args: dict, lens: Lens | None, detail=False):
    if lens is None and name not in INDEPENDENT_TOOLS:
        raise ValueError(f"{name} 需要镜头数据，请先用 propose 提交候选。")
    params = TOOLS[name][0].model_validate(args)
    if name == "merit_wizard":
        from .model import require_coaxial, require_transmissive

        require_coaxial(lens, "同轴评价函数向导")
        require_transmissive(lens, "评价函数向导")
        return merit_wizard(lens, params)
    if name == "requirements_validate":
        return validate_requirements(params)
    if name == "optimization_targets":
        from .model import require_coaxial, require_transmissive

        require_coaxial(lens, "同轴优化目标模板")
        require_transmissive(lens, "优化目标模板")
        return optimization_targets(lens, params)
    if name == "convert_fields":
        return convert_fields(lens, params)
    if name == "solve_report":
        return solve_report(lens)
    if name == "reverse_elements":
        return reverse_elements(lens, params)
    if name == "zemax_library":
        return library(params)
    if name == "zos_connection":
        return probe(params)
    if name == "zos_lde":
        from .model import require_coaxial, require_transmissive

        require_coaxial(lens, "ZOS-API 同轴 LDE 回读")
        require_transmissive(lens, "ZOS-API LDE 回读")
        return review_lde(lens, params)
    if name in ("zos_compare", "zos_optimize"):
        from .model import require_coaxial, require_transmissive

        require_coaxial(lens, "ZOS-API 同轴对照与优化")
        require_transmissive(lens, "ZOS-API 对照与优化")
        return compare_zos(lens, params)
    if name == "zmx_export":
        from .zmx_export import export_zmx

        return export_zmx(lens, params.line, params.unit, params.configurations, params.variables, params.operands)
    if name == "zemax_sample":
        return sample(params)
    if name == "glasses":
        return glasses(params)
    if name == "match_glasses":
        return match_glasses(lens, params)
    if name == "glass_catalog":
        return glass_catalog(params)
    if name == "merit":
        return summary(lens, params, observation=params.observe_frequency_lp_mm)
    if name == "professional_report":
        return professional_report(lens, params)
    if name == "version_compare":
        return version_compare(lens, params)
    if name == "zoom_sweep":
        return zoom_sweep(lens, params)
    if name == "scan":
        return scan(lens, params)
    if name == "sensitivity":
        return sensitivity(lens, params)
    if name == "inverse_sensitivity":
        return inverse_sensitivity(lens, params)
    if name == "tolerance_wizard":
        return tolerance_wizard(lens, params)
    if name == "substitute":
        return substitute(lens, params)
    if name == "diagnose":
        return diagnose(lens, params)
    if name == "engineering":
        return engineering(lens, params, detail)
    if name == "field_survey":
        return field_survey(lens, params)
    if name == "full_field":
        return full_field(lens, params)
    if name == "footprint":
        return footprint(lens, params, detail)
    if name == "through_focus":
        return through_focus(lens, params)
    if name == "wave_optics":
        return wave_optics(lens, params)
    if name == "zernike":
        return zernike(lens, params, detail)
    if name == "aberrations":
        return aberrations(lens, params)
    if name == "standard_spot":
        return standard_spot(lens, params, detail)
    if name == "spot_matrix":
        return spot_matrix(lens, params, detail)
    if name == "wavefront":
        return wavefront(lens, params, detail)
    if name == "single_ray":
        return single_ray(lens, params)
    if name == "polarization_ray":
        return polarization_ray_trace(lens, params)
    if name == "polarization_pupil_map":
        return polarization_pupil_map(lens, params)
    if name == "polarization_transmission":
        return polarization_transmission(lens, params)
    if name == "image_simulation":
        return image_simulation(lens, params)
    if name == "fiber_coupling":
        return fiber_coupling(lens, params)
    if name == "element_drawing":
        return element_drawing(lens, params)
    if name == "sag_table":
        return sag_table(lens, params)
    if name == "export_dxf":
        return export_dxf(lens, params)
    if name == "diffraction":
        return diffraction(lens, params, detail)
    if name == "auto_apertures":
        return compute_apertures(lens, params)
    if name == "analyze":
        return analyze_lens(lens, detail=detail, **params.model_dump())
    if name == "ghosts":
        return ghosts(lens, detail=detail, **params.model_dump())
    if name == "compare":
        return {"checks": compare(lens)}
    if name == "asphere_study":
        return asphere_study(lens, params)
    if name == "candidate_study":
        from .model import require_coaxial, require_transmissive

        require_coaxial(lens, "同轴多方案比较")
        require_transmissive(lens, "多方案比较")
        return candidate_study(lens, params)
    if name == "optimize":
        return optimize(lens, params)
    if name == "tolerance_replay":
        return replay_trial(lens, params)
    if name == "tolerance":
        return tolerance(lens, params)
    if name == "search":
        return search_lenses(**params.model_dump())
    if name == "inspect_lens":
        return inspect_lens(**params.model_dump())
    if name == "propose":
        return {"candidate": params.model_dump(), "lines": trace(params)}
    if name == "scale_lens":
        return scale_lens(lens, params)
    if name == "split_element":
        return split_element(lens, params)
    if name == "insert_element":
        return insert_element(lens, params)
    if name == "edit_surface_ops":
        return edit_surface_ops(lens, params)
    if name == "quick_focus":
        return quick_focus(lens, params)
    if name == "heal_geometry":
        return heal_geometry(lens, params)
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

"""对接 OpenAI 兼容工具调用。候选保留在独立工作副本中。"""

import json
import os
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field

from .design import Optimization
from .jobs import progress, take_guidance
from .model import Lens, Model
from .requirements import RequirementsDraft, RequirementsRecord, validate_requirements
from .tools import INDEPENDENT_TOOLS, TOOLS, Empty, execute


# 规划只允许查询和数值分析。新增工具需明确评估后再加入。
PLAN_TOOLS = {
    "requirements_validate", "glass_catalog", "solve_report", "zemax_library", "glasses",
    "merit", "professional_report", "version_compare", "scan", "sensitivity", "engineering",
    "field_survey", "footprint", "through_focus", "zernike", "standard_spot", "spot_matrix",
    "wavefront", "aberrations", "diffraction", "single_ray", "ghosts", "analyze", "compare",
    "illuminate", "search", "inspect_lens", "reference",
}


class AssistantSettings(Model):
    mode: Literal["design", "plan"] = "design"
    endpoint: str = ""
    model: str = ""
    instructions: str = Field(default="", max_length=2000)
    memory: list[str] = Field(default_factory=list, max_length=40)
    disabled_tools: set[str] = Field(default_factory=set)


class Exchange(Model):
    mode: Literal["design", "plan"] = "design"
    task: str
    answer: str


def _brief(data):
    report = {"notice": "结果已节选，完整数据在计算记录中。未列出的数据不能推断为达标。"}
    for key in ("improved", "converged", "feasible", "method", "seed", "selected_start",
                "raw_passed", "raw_unknown", "rescued", "incomplete_searches", "invalid",
                "sample", "state", "shift", "reason", "error", "passed", "failed", "unknown", "trials", "wavelength_nm", "field_deg"):
        if key in data and not isinstance(data[key], list):
            report[key] = data[key]
    if data.get("method") in ("dls", "orthogonal", "hammer") and "runs" in data:
        report.update(evaluations=data["evaluations"], verification_evaluations=data["verification_evaluations"],
                      solver_status=data["solver_status"], solver_violations=data["solver_violations"][:5])
        report["runs"] = [
            dict(start=i, stop=run["solver_status"], evaluations=run["evaluations"],
                 invalid=run["invalid"], accepted=run["dls" if "dls" in run else "orthogonal"]["accepted_steps"],
                 candidate_merit=run["candidate_merit"],
                 **({"damping": run["dls"]["final_damping"]} if "dls" in run else {}))
            for i, run in enumerate(data["runs"], 1)
        ]
        if "hammer" in data:
            report["hammer"] = data["hammer"]
            for row, run in zip(report["runs"], data["runs"], strict=True):
                row.update(origin=run["origin"]["kind"], incumbent=run["incumbent"],
                           verified_merit=run["alternative"]["merit"] if run["alternative"] else None)
    if "all_sampled_pass" in data:
        report.update(counts=data["counts"], positions=data["positions"], all_sampled_pass=data["all_sampled_pass"],
                      nodes=data["nodes"], interpolation=data["interpolation"], compensation=data["compensation"],
                      extrema=data["extrema"], drive_unit=data["drive_unit"], frequency_lp_mm=data["frequency_lp_mm"],
                      refinement_complete=data["refinement_complete"], unresolved=data["unresolved"][:10],
                      assembly_surfaces=data["assembly_surfaces"], bore_count=data["bore_count"],
                      problems=[{k: r[k] for k in ("position", "drive", "state", "error", "violations") if k in r}
                                for r in data["samples"] if r["state"] != "pass"][:12])
    if "merit_count" in data:
        report.update(merit_count=data["merit_count"], notes=data["notes"],
                      skipped=[row for row in data["merit_rows"] if "reason" in row])
    if "lens" in data and "rows" in data:
        report["rows"] = data["rows"][:20]
    for key in ("possible_range", "wilson95"):
        if key in data:
            report[key] = data[key]
    for stage in ("before", "after", "nominal", "report", "result"):
        block = data if stage == "result" else data.get(stage, {})
        if not isinstance(block, dict) or "merit" not in block:
            continue
        rows = block.get("operands", [])
        failures = block.get("violations", [])
        report[stage] = {
            "merit": block["merit"], "rms_um": block.get("rms_um"),
            "violations": failures[:10], "violations_count": len(failures),
            "largest_contributions": sorted(rows, key=lambda r: -r["contribution"])[:8],
        }
        if block.get("configurations"):
            report[stage]["configurations"] = [
                {k: c[k] for k in ("name", "weight", "merit", "weighted_rms_um")} |
                {"violations": c["violations"][:5]} for c in block["configurations"]
            ]
    if data.get("adopted"):
        if data.get("candidate_plan"):
            report["candidate_plan"] = data["candidate_plan"]
        report["working_lens"] = data["candidate"]
        if "omitted_records" in data:
            report.update(notes=data["notes"], omitted_records=data["omitted_records"],
                          primary_line=data["primary_line"],
                          glass_sources=data.get("glass_sources", []), catalog_sources=data.get("catalog_sources", []))
    if "opl_reference" in data:
        path = data["path"]
        report.update(arrived=data["arrived"], px=data["px"], py=data["py"],
                      opl_reference=data["opl_reference"], last_surface=path[-1],
                      max_incidence=max((r for r in path if r["passed"]),
                                        key=lambda r: r["incidence_deg"], default=None))
    if "extent_um" in data and "lines" in data:
        cells = [dict(f, configuration=l["configuration"], dz_mm=l["dz_mm"], wavelength_nm=l["wavelength_nm"])
                 for l in data["lines"] for f in l["fields"]]
        valid = [f for f in cells if "reference_rms_um" in f]
        report.update(reference=data["reference"], reference_nm=data["reference_nm"],
                      cell_count=len(cells), missing=len(cells)-len(valid),
                      worst_reference_rms=max(valid, key=lambda f: f["reference_rms_um"], default=None))
    if "pupil_peaks" in data:
        report.update(section_points=data["section_points"], pupil_peaks=data["pupil_peaks"], note=data["note"])
    if data.get("kind") == "vignetting":
        report.update({k: data[k] for k in ("aiming", "stop", "stop_scale_mm", "epd_mm", "pupil_z_mm",
                                            "spokes", "rings", "tolerance", "note")})
        report["fields"] = [
            dict({k: v for k, v in f.items() if k not in ("edges", "center")},
                 center_error_um=(f.get("center") or {}).get("aim_error_um"),
                 blocking_surfaces=sorted({r["blocking_surface"] for r in f["edges"] if r["blocking_surface"]}))
            for f in data["fields"]
        ]
    if data.get("kind") == "field_map":
        points = data["points"]
        report.update(frequency=data["frequency"], unit=data["unit"], point_count=len(points),
                      points_with_errors=sum("error" in p for p in points))
        for metric in ("rms_um", "pass_fraction", "flux", "geo_x", "geo_y", "fft_x", "fft_y"):
            values = [p for p in points if p.get(metric) is not None]
            if values:
                worst = (max if metric == "rms_um" else min)(values, key=lambda p: p[metric])
                report[metric] = dict(valid=len(values), worst=worst[metric], x=worst["x"], y=worst["y"])
    if data.get("kind") == "standard_spot":
        report.update(engine=data["engine"], reference=data["reference"],
                      reference_nm=data["reference_nm"], wavelengths_nm=data["wavelengths_nm"],
                      distribution=data["distribution"], sampling=data["sampling"],
                      fields=[{k: v for k, v in f.items() if k not in ("spots_mm", "intensity", "wavelengths")}
                              | {"wavelengths": [{k: v for k, v in w.items() if k not in ("spots_mm", "intensity")}
                                                  for w in f["wavelengths"]]} for f in data["fields"]])
        for key in ("comparison", "comparisons"):
            if key in data:
                comparisons = data[key] if key == "comparisons" else [data[key]]
                summaries = [{**c, "rows": [
                    {k: v for k, v in row.items() if k not in ("paired_points_mm", "os_issues")}
                    | {"os_issue_count": len(row["os_issues"])} for row in c["rows"]]} for c in comparisons]
                report[key] = summaries if key == "comparisons" else summaries[0]
        if "comparison_error" in data:
            report["comparison_error"] = data["comparison_error"]
    if data.get("kind") in ("wave_rms_spectrum", "wave_rms_focus", "wave_rms_map"):
        points = data["points"]
        valid = [p for p in points if p.get("rms_waves") is not None]
        report.update(kind=data["kind"], point_count=len(points), valid_count=len(valid),
                      worst_rms=max(valid, key=lambda p: p["rms_waves"], default=None),
                      first_points=points[:12], errors=[p for p in points if p.get("error")][:8])
    if data.get("kind") in ("diffraction_energy", "geometric_energy"):
        report.update(kind=data["kind"], reference=data["reference"], reference_nm=data["reference_nm"],
                      radius_um=data["radius_um"], source_width_um=data["source_width_um"],
                      summary=data["summary"], sources=data["sources"], note=data["note"])
    if data.get("kind") == "huygens":
        report.update(kind=data["kind"], sampling=data["sampling"], note=data["note"])
    if data.get("kind") in ("huygens_focus_mtf", "huygens_field_mtf"):
        samples = data["samples"]
        axis = data["sweep"]
        report.update(kind=data["kind"], sweep=axis, field_deg=data["field_deg"],
                      wavelengths_nm=data["wavelengths_nm"], polarization=data["polarization"],
                      pupil_grid=data["pupil_grid"], image_grid=data["image_grid"], note=data["note"],
                      frequency_lp_mm=data["frequencies_lp_mm"][-1],
                      sampled_extremum=data["sampled_extrema"][-1],
                      criterion="仅比较有效且无混叠预警的采样。" + (
                          "取 min(T, S) 最小的场点。" if axis == "field_deg" else "取 min(T, S) 最大的离焦样点。"
                      ),
                      columns=[axis, "MTF_T", "MTF_S", "nyquist_lp_mm", "undersampled"],
                      values=[[r[axis], r["mtf"]["T"][-1], r["mtf"]["S"][-1],
                               r.get("nyquist_lp_mm"), r.get("undersampled")] for r in samples],
                      errors=[{axis: r[axis], "error": r["error"]} for r in samples if "error" in r][:8])
    if data.get("kind") in ("poly_focus_mtf", "geometric_focus_mtf", "mtf3d"):
        report.update(kind=data["kind"], reference=data["reference"],
                      frequencies_lp_mm=data["frequencies_lp_mm"], note=data["note"])
        if "samples" in data:
            rows = data["samples"]
            # Include explicit plane and both directional curves at representative actual planes.
            indices = sorted({0, len(rows) // 2, len(rows) - 1})
            report["focus_planes"] = [rows[i] for i in indices]
            report["missing_planes"] = sum(bool(r.get("error")) for r in rows)
        else:
            matrix = data["mtf2d"]
            middle = len(matrix) // 2
            report.update(sources=data["sources"], center_s=matrix[middle],
                          center_t=[row[middle] for row in matrix],
                          missing_count=sum(v is None for row in matrix for v in row))
    if data.get("format") == "opticcopilot.engineering-report/1":
        report.update(lens_sha256=data["lens_sha256"], sampling=data["sampling"],
                      complete=data["complete"], constraints_status=data["constraints_status"],
                      worst=data["worst"], condition_count=len(data["conditions"]),
                      states=[{"configuration": state["name"],
                               "constraints_status": state.get("constraints_status"),
                               "error": state.get("error")} for state in data["states"]])
    if data.get("format") == "opticcopilot.version-comparison/1":
        report.update(complete=data["complete"], original_hashes=data["original_hashes"],
                      before_worst=data["before"]["worst"], after_worst=data["after"]["worst"],
                      before_constraints=data["before"]["constraints_status"],
                      after_constraints=data["after"]["constraints_status"],
                      changed_surfaces=len(data["differences"]["surfaces"]),
                      differences=data["differences"]["surfaces"][:8])
    if "settings" in data and data.get("operation") in ("catalogs", "browse", "compare", "diagram"):
        report.update(operation=data["operation"], settings=data["settings"])
        if "rows" in data:
            report.update(matches=data["matches"], returned_count=len(data["rows"]),
                          rows=data["rows"][:12])
        else:
            report["catalogs"] = data.get("catalogs", [])[:30]
    if "error_statistics" in data:
        stats = data["error_statistics"]
        report["error_statistics"] = {k: stats[k] for k in
            ("mode", "count", "parameters", "target_mean", "target_std", "sample_mean", "sample_std")}
        if stats["sample_correlation"] is not None:
            differences = [abs(value - stats["target_correlation"][i][j])
                           for i, row in enumerate(stats["sample_correlation"])
                           for j, value in enumerate(row) if value is not None]
            report["error_statistics"]["max_sample_correlation_difference"] = max(differences, default=None)
    if "reference_optimization" in data:
        reference = data["reference_optimization"]
        if reference and any("dls" in run or "orthogonal" in run for run in reference["runs"]):
            reference = {k: v for k, v in reference.items() if k != "runs"}
        report.update(reoptimized=data["reoptimized"], reference_optimization=reference,
                      reference_material=data["reference_material"], selected_glass=data.get("selected_glass"),
                      improvement_reason=data.get("improvement_reason"),
                      candidates=[{k: row[k] for k in
                                   ("glass", "state", "merit", "rms_um", "violations", "material", "error") if k in row}
                                  for row in data["samples"][:12]])
    if "normalized_requirements" in data:
        report.update(ready=data["ready"], missing=data["missing"], conflicts=data["conflicts"],
                      notices=data["notices"], normalized_requirements=data["normalized_requirements"][:20],
                      normalized_variables=data["normalized_variables"][:20])
    if "samples" in data:
        report["sample_count"] = len(data["samples"])
        report["best"] = {k: v for k, v in (data.get("best") or {}).items()
                          if k in ("merit", "rms_um", "value")}
    return report


def _model_connection(options, api_key):
    if options.endpoint:
        url = options.endpoint.strip().rstrip("/")
        address = urlsplit(url)
        if (address.scheme not in ("https", "http") or not address.hostname or address.username
                or address.password or address.query or address.fragment):
            raise ValueError("请输入模型服务的基础地址，不含密钥、查询参数或片段。")
        model = options.model.strip()
    else:
        # 自定义服务绝不复用环境中的密钥。
        url = os.getenv("OPTIC_LLM_URL", "").rstrip("/")
        model = options.model.strip() or os.getenv("OPTIC_MODEL")
        api_key = os.getenv("OPTIC_API_KEY")
    if not url or not model:
        raise ValueError("请在系统设置中配置澄光的模型和服务地址。")
    if sum(map(len, options.memory)) > 12000:
        raise ValueError("本次启用的记忆超过 12000 字，请减少条目。")
    return url, model, api_key


def extract_requirements(task: str, *, history=(), settings=None, api_key=None, transport=None):
    """Ask the configured model for evidence-linked requirements, then validate locally."""
    options = settings or AssistantSettings()
    url, model, api_key = _model_connection(options, api_key)
    source_text = "\n".join([turn.task for turn in history] + [task])
    if not source_text.strip():
        raise ValueError("请输入光学设计需求。")
    instructions = (
        "只整理用户明确陈述的光学设计需求，不生成镜头，不进行计算，不补猜测值。"
        "优先采用用户最近明确修订的条件，区分未决冲突；已有镜头、样例和默认值都不是用户要求。"
        "使用指定结构提交：purpose 是用户用途，requirements 用明确指标、工况 scope、原始数值与原始单位，"
        "硬约束与优化目标仅按用户措辞区分，不确定则 unspecified。range 给 value 和 upper，± 给中心值 value 和公差幅值 upper；"
        "波长或视场集合用 include 和数值数组；文字要求用 text。无量纲仅在明确时用 1。"
        "不同的光学量不要混同，例如物高与像高、全视场与半视场、焦距与工作距离。"
        "可调变量只有用户授权的才列入，未知上下界留空，材料等离散候选填 choices。"
        "每项 source 必须逐字摘引用户原话。missing 列出必须澄清的缺失条件；"
        "conflicts 列出不一致且未被后续明确修正的条件。不要依据助手历史猜测要求。"
        "仅用 review_requirements 工具返回完整结构，不输出最终设计或假设的数值。"
    )
    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": source_text},
    ]
    headers = {"Authorization": "Bearer " + api_key} if api_key else {}
    tool = {
        "type": "function",
        "function": {
            "name": "review_requirements",
            "description": "提取用户明确设计指标、可调变量与待澄清条件。",
            "parameters": RequirementsDraft.model_json_schema(),
        },
    }
    progress("澄光整理设计需求", 1, 1)
    with httpx.Client(headers=headers, timeout=300, transport=transport, trust_env=False) as client:
        response = client.post(url + "/chat/completions", json={
            "model": model, "messages": messages, "tools": [tool],
            "tool_choice": {"type": "function", "function": {"name": "review_requirements"}},
        })
        response.raise_for_status()
        calls = response.json()["choices"][0]["message"].get("tool_calls") or []
        if len(calls) != 1 or calls[0]["function"]["name"] != "review_requirements":
            raise ValueError("模型未返回完整结构化需求。请使用支持工具调用的模型。")
        raw = calls[0]["function"]["arguments"]
        draft = RequirementsDraft.model_validate(json.loads(raw) if isinstance(raw, str) else raw)
    return validate_requirements(RequirementsRecord(source_text=source_text, draft=draft))


def run_agent(lens: Lens | None, task: str, *, line=0, history=(), plan: Optimization | None = None,
              settings: AssistantSettings | None = None, api_key=None, transport=None, working_plan=None, zoom=None,
              requirements: RequirementsRecord | None = None):
    options = settings or AssistantSettings()
    url, model, api_key = _model_connection(options, api_key)
    functions = {
        key: {
            "type": "function",
            "function": {
                "name": key,
                "description": description,
                "parameters": schema.model_json_schema(),
            },
        }
        for key, (schema, description) in TOOLS.items()
    }
    context = (
        "当前镜头\n" + lens.model_dump_json()
        if lens is not None
        else "从需求新建设计。当前没有镜头数据。"
    )
    if lens is not None:
        if not 0 <= line < len(lens.wavelengths):
            raise ValueError("工作谱线超出当前镜头范围。")
        context += f"\n当前工作谱线 line={line}，{lens.wavelengths[line]:g} nm。"
    if requirements is not None and requirements.confirmed:
        review = validate_requirements(requirements)
        context += (
            "\n工程师已审阅的结构化需求（不等同于优化方案或达标结果）：\n"
            + json.dumps(review, ensure_ascii=False, allow_nan=False)
            + "\n保持明确硬约束和可调变量范围；遇缺失或冲突先澄清，"
              "不得静默放宽、补猜或声称达标。用户本轮明确修订时重新整理需求。"
        )
    if zoom is not None:
        functions["zoom_sweep"]["function"]["parameters"]["required"] = []
        functions["zoom_sweep"]["function"]["description"] += " 传空对象复跑已保存的完整行程，另设行程时须提交完整参数。"
        context += "\n已保存的变焦行程和结构表\n" + zoom.model_dump_json(exclude_none=True)
    if working_plan is not None and plan is None:
        context += "\n当前工作方案，保留结构与原有限值。缺少上下限的变量在用户给出边界前不能启动优化\n" + working_plan.model_dump_json()
    if plan is not None:
        if lens is None:
            raise ValueError("锁定优化方案时需要指定镜头数据。")
        # 锁定后模型只能发起已定义的优化，禁止另提镜头数据绕过变量边界。
        del functions["propose"]
        del functions["substitute"]
        del functions["zemax_sample"]
        del functions["tolerance_replay"]
        functions["optimize"]["function"].update(
            description="执行工程师锁定的优化方案，无需参数。",
            parameters=Empty.model_json_schema(),
        )
        functions["merit"]["function"].update(
            description="按锁定的评价函数复核当前工作设计，无需参数。",
            parameters=Empty.model_json_schema(),
        )
        context += "\n锁定的优化方案\n" + plan.model_dump_json()
    for name in options.disabled_tools:
        functions.pop(name, None)
    if options.mode == "plan":
        functions = {key: value for key, value in functions.items() if key in PLAN_TOOLS}
    if options.instructions:
        context += "\n我的偏好\n" + options.instructions
    if options.memory:
        context += "\n参考记忆，以本轮要求和实际设计数据为准\n" + "\n".join(options.memory)
    messages = [
        {
            "role": "system",
            "content": (
                "你是光学设计助手澄光。调用工具取得数值，使用简体中文说明条件、改动、最差视场和未验证项。"
                "把每个波长、视场和方向分别与要求比较，缺失值不能视为合格。不要修改用户给定的要求。"
                "优化和建模工具只创建候选，返回 adopted=true 后后续计算会使用候选。用户的原设计保持不变。"
                "单条镜头数据的字段为曲率半径 radius、轴向间隔 gap、面后折射率 n、通光半径 clear、光阑 stop、圆锥系数 conic，非球面 a3 到 a10，coating 为 ideal、fresnel 或 film，film 要求 layers 列表，每层含 n、k、thickness_nm。保留系统孔径、物距、环境、偏振、权重及未授权更改的各面参数。n 可用目录:牌号，如 schott:N-BK7。"
                "先识别系统类型、目标和硬约束。关键条件缺失时向用户询问，给出假设时明确标注。"
                "新建成像系统时按需求选择结构。可用 search 和 inspect_lens 检索并查阅初始结构，也可用 zemax_library 搜索本地样例并用 zemax_sample 生成候选。必须说明原生文件转换遗漏项。"
                "核实材料和适用条件后用 propose 提交完整镜头数据。"
                "镜头 solves 中 pickup 从同量纲 source_parameter 拾取，省略则同名，乘 factor 加 offset。material 联动材料，edge 指定边厚，length 指定面间总长。"
                "paraxial_focus 和 ray_height 控制最后像距，power、marginal_slope 和 ray_angle 控制半径，均指定 wavelength_nm。marginal_slope 用 target 指定有符号近轴斜率，mode=f_number 时指定近轴 F 数。实光线指定已有视场和归一化光瞳，角度是 YZ 平面有符号出射角。"
                "用 solve_report 复核目标和残差。保留已有求解，受控单元格不得独立优化或偏移。公差分析先冻结名义光学解，再施加制造误差和显式补偿。"
                "多重结构在 limits.configurations 中指定。variables 是共享变量，可为空。offsets 的 delta 为相对基准的增量，给出 lower 和 upper 即独立变量。"
                "指定 group_end 时参数取 gap，从 surface 到 group_end 刚性平移。pickup 为另一结构名称，取该结构相同行增量乘 factor 加 delta。"
                "变焦只判定已采样位置。区分未完成加密、超限、无效和未知。未提供外径或筒段时不得声称相应装配检查通过。"
                "逐结构复核限值。采用含 candidate_plan 的候选后继续使用该方案及其结构参数。此时空参数的 merit 和 optimize 沿用该方案。"
                "实光线操作数 REAX/Y/Z 取指定瞳坐标 px,py 的交点，REAA/B/C 取方向余弦，OPL 取累计光程 mm，AOI 取局部入射角 °，surface 留空指像面。"
                "评价函数操作数可指定谱线、视场。RMS/R80/GEO 为 μm，DIST 为绝对百分比，PASS 为比例，"
                "FLUX 是相对通量，MTFT/MTFS 及多色 POLYT/POLYS 必填频率 lp/mm，多色不指定单条谱线。CRA 为度，WFE 为去倾斜和活塞后 RMS 波数，STREHL 为比值，"
                "ZERN 取 OSA/ANSI 六阶波前拟合系数，单位 λ，必须指定 zernike_j（0 至 27），保留活塞和倾斜。"
                "engineering 的 vignetting 求单位瞳通光面积比例，VIGN 是其补数，不能代替透过通量。"
                "VCX/VCY、VDX/VDY 由四轴截距估计，不自动写入镜头。PUPX/PUPY 是截面最大绝对光瞳像差 %。"
                "TCOB/TCIM 分别取中心瞳光线在物方和像方的远心偏差绝对值 °，无需指定面号和瞳坐标。"
                "EPD/EFL/BFL/TTL/GAP/EDGE/CHIEF/REAR 为 mm，CURV 为 mm⁻¹，CONIC 和 FNO 无量纲。权重 0 仅监视。hard=true 的不等式必须满足。"
                "有操作数时，目标为每个样本加权归一残差的平方和。"
                "根据追迹结果选择变量和边界，保留各视场的指标要求，优化后逐项复核。"
                "参考项目与照明计算独立于工作设计。说明工具无法建模的部分，勿用其他系统的结果代替。"
            ),
        },
    ]
    if options.mode == "plan":
        messages[0]["content"] += (
            "当前是只读规划模式。使用可用分析工具核对现状，列出证据、可调变量、约束和复核方法。"
            "不得创建候选、执行优化或宣称完成改动。只有用户切换到设计模式后才能执行。"
        )
    else:
        messages[0]["content"] += "当前为设计模式。用户要求导出时调用 zmx_export，说明依赖和实际写出的评价行数，未写出时说明原因。提示使用对话中的下载按钮。"
    # 历史对话保留设计意图，计算始终以本轮明确传入的镜头数据为准。
    for turn in history:
        messages.append({"role": "user", "content": turn.task})
        label = "只读规划，未执行设计变更。\n" if turn.mode == "plan" else ""
        messages.append({"role": "assistant", "content": label + turn.answer})
    messages.append({"role": "user", "content": task + "\n" + context})
    actions = []
    current = lens
    candidate_plan = None
    revision = 0
    guidance = []

    def steer(notes):
        for note in notes:
            guidance.append(note)
            messages.append({"role": "user", "content": "本轮追加要求，保留已完成的计算并据此调整后续步骤。\n"+note})

    headers = {}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    with httpx.Client(
        headers=headers, timeout=300, transport=transport, trust_env=False
    ) as client:
        for turn_number in range(16):
            steer(take_guidance(final=turn_number == 15))
            progress("澄光规划" if options.mode == "plan" else "澄光设计", turn_number + 1, 16)
            available = {name: tool for name, tool in functions.items()
                         if current is not None or name in INDEPENDENT_TOOLS}
            response = client.post(
                url + "/chat/completions",
                json={
                    "model": model,
                    "messages": messages,
                    **({"tools": list(available.values()), "tool_choice": "auto"} if available else {}),
                },
            )
            response.raise_for_status()
            msg = response.json()["choices"][0]["message"]
            calls = msg.get("tool_calls")
            notes = take_guidance(answering=not calls)
            if notes:
                # 当前回复尚未派发工具。先让模型依照新要求重新决定下一步。
                steer(notes)
                continue
            if not calls:
                if not msg.get("content"):
                    raise ValueError("模型未返回可用内容。")
                return {
                    "answer": msg["content"], "mode": options.mode, "guidance": guidance,
                    "actions": actions,
                    "candidate": current.model_dump() if current != lens or candidate_plan else None,
                    "candidate_plan": candidate_plan,
                }
            messages.append(msg)
            deferred = []
            for call in calls:
                deferred.extend(take_guidance())
                name = call["function"]["name"]
                raw = call["function"]["arguments"]
                progress("澄光工具 · " + name, len(actions) + 1)
                source_revision = revision
                try:
                    if deferred:
                        raise ValueError("收到追加要求，本次调用未执行，请按新要求决定是否继续。")
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    if name not in available:
                        raise ValueError(f"本轮无法使用工具 {name}。")
                    active_plan = plan or working_plan
                    if name in ("optimize", "merit") and active_plan and (plan or args == {}):
                        Empty.model_validate(args)
                        args = (active_plan if name == "optimize" else active_plan.limits).model_dump()
                        raw = json.dumps(args, ensure_ascii=False)
                    if name == "zmx_export" and isinstance(args, dict):
                        args.setdefault("line", line)
                        if active_plan and (plan or "configurations" not in args):
                            args["configurations"] = active_plan.limits.model_dump()["configurations"]
                        if active_plan and (plan or "operands" not in args):
                            args["operands"] = active_plan.limits.model_dump()["operands"]
                        if active_plan and (plan or "variables" not in args):
                            args["variables"] = active_plan.model_dump()["variables"]
                        raw = json.dumps(args, ensure_ascii=False)
                    if name == "zoom_sweep" and zoom is not None and args == {}:
                        args = zoom.model_dump()
                        if active_plan:
                            args["limits"] = active_plan.limits.model_dump()
                        raw = json.dumps(args, ensure_ascii=False)
                    if plan is not None and name in ("tolerance", "scan", "sensitivity", "zoom_sweep"):
                        args = {**args, "limits": plan.limits.model_dump()}
                        raw = json.dumps(args, ensure_ascii=False)
                    if plan is not None and name == "professional_report":
                        args = {**args, "limits": plan.limits.model_dump()}
                        raw = json.dumps(args, ensure_ascii=False)
                    if plan is not None and name == "version_compare":
                        args = {**args, "report": {**args.get("report", {}), "limits": plan.limits.model_dump()}}
                        raw = json.dumps(args, ensure_ascii=False)
                    data = execute(name, args, current)
                    if "candidate" in data and options.mode == "design":
                        data["adopted"] = data.get("improved", True)
                        if data["adopted"]:
                            next_lens = Lens.model_validate(data["candidate"])
                            if current is None or next_lens.wavelengths != current.wavelengths or name == "zemax_sample":
                                line = data.get("primary_line", 0)
                            current = next_lens
                            candidate_plan = data.get("candidate_plan")
                            working_plan = Optimization.model_validate(candidate_plan) if candidate_plan else None
                            if working_plan is not None and plan is not None:
                                plan = working_plan
                            revision += 1
                    visible = data
                    if name == "zemax_sample":
                        visible = {k: v for k, v in data.items() if k != "unmapped_lines"}
                    if name == "zmx_export":
                        visible = {k: v for k, v in data.items() if k not in ("zip", "zmx")}
                    content = json.dumps(visible, ensure_ascii=False, allow_nan=False)
                    if len(content) > 25000:
                        content = json.dumps(
                            _brief(data),
                            ensure_ascii=False,
                        )
                except (KeyError, ValueError, RuntimeError, ArithmeticError) as exc:
                    data = {"error": str(exc)[:1200]}
                    content = json.dumps(data, ensure_ascii=False)
                actions.append({"name": name, "arguments": raw, "result": data,
                                "input_revision": source_revision, "output_revision": revision})
                messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": content}
                )
            steer(deferred)
    return {
        "mode": options.mode, "guidance": guidance,
        "answer": "工具调用已达本轮上限，请检查计算记录。",
        "actions": actions,
        "candidate": current.model_dump() if current != lens or candidate_plan else None,
        "candidate_plan": candidate_plan,
    }

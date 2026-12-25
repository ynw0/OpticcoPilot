"""对接 OpenAI 兼容工具调用。候选保留在独立工作副本中。"""

import json
import os
from urllib.parse import urlsplit

import httpx
from pydantic import Field

from .design import Optimization
from .jobs import progress
from .model import Lens, Model
from .tools import INDEPENDENT_TOOLS, TOOLS, Empty, execute


class AssistantSettings(Model):
    endpoint: str = ""
    model: str = ""
    instructions: str = Field(default="", max_length=2000)
    memory: list[str] = Field(default_factory=list, max_length=40)
    disabled_tools: set[str] = Field(default_factory=set)


class Exchange(Model):
    task: str
    answer: str


def _brief(data):
    report = {"notice": "结果已节选，完整数据在计算记录中。未列出的数据不能推断为达标。"}
    for key in ("improved", "converged", "feasible", "method", "seed", "selected_start",
                "raw_passed", "raw_unknown", "rescued", "incomplete_searches", "invalid",
                "sample", "state", "shift", "reason", "error", "passed", "failed", "unknown", "trials", "wavelength_nm", "field_deg"):
        if key in data and not isinstance(data[key], list):
            report[key] = data[key]
    if "all_sampled_pass" in data:
        report.update(counts=data["counts"], positions=data["positions"], all_sampled_pass=data["all_sampled_pass"],
                      nodes=data["nodes"], interpolation=data["interpolation"], compensation=data["compensation"],
                      extrema=data["extrema"], drive_unit=data["drive_unit"], frequency_lp_mm=data["frequency_lp_mm"],
                      refinement_complete=data["refinement_complete"], unresolved=data["unresolved"][:10],
                      assembly_surfaces=data["assembly_surfaces"], bore_count=data["bore_count"],
                      problems=[{k: r[k] for k in ("position", "drive", "state", "error", "violations") if k in r}
                                for r in data["samples"] if r["state"] != "pass"][:12])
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
                          primary_line=data["primary_line"])
    if "extent_um" in data and "lines" in data:
        cells = [dict(f, configuration=l["configuration"], dz_mm=l["dz_mm"], wavelength_nm=l["wavelength_nm"])
                 for l in data["lines"] for f in l["fields"]]
        valid = [f for f in cells if "reference_rms_um" in f]
        report.update(reference=data["reference"], reference_nm=data["reference_nm"],
                      cell_count=len(cells), missing=len(cells)-len(valid),
                      worst_reference_rms=max(valid, key=lambda f: f["reference_rms_um"], default=None))
    if data.get("kind") == "field_map":
        points = data["points"]
        report.update(frequency=data["frequency"], unit=data["unit"], point_count=len(points),
                      points_with_errors=sum("error" in p for p in points))
        for metric in ("rms_um", "pass_fraction", "flux", "geo_x", "geo_y", "fft_x", "fft_y"):
            values = [p for p in points if p.get(metric) is not None]
            if values:
                worst = (max if metric == "rms_um" else min)(values, key=lambda p: p[metric])
                report[metric] = dict(valid=len(values), worst=worst[metric], x=worst["x"], y=worst["y"])
    if "samples" in data:
        report["sample_count"] = len(data["samples"])
        report["best"] = {k: v for k, v in (data.get("best") or {}).items()
                          if k in ("merit", "rms_um", "value")}
    return report


def run_agent(lens: Lens | None, task: str, *, history=(), plan: Optimization | None = None,
              settings: AssistantSettings | None = None, api_key=None, transport=None, working_plan=None, zoom=None):
    options = settings or AssistantSettings()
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
    if zoom is not None:
        functions["zoom_sweep"]["function"]["parameters"]["required"] = []
        functions["zoom_sweep"]["function"]["description"] += " 传空对象复跑已保存的完整行程，另设行程时须提交完整参数。"
        context += "\n已保存的变焦行程和结构表\n" + zoom.model_dump_json(exclude_none=True)
    if working_plan is not None and plan is None:
        context += "\n当前候选的多重结构方案，延续优化时保留结构与原有限值\n" + working_plan.model_dump_json()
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
                "paraxial_focus 和 ray_height 控制最后像距，power 和 ray_angle 控制半径，均指定 wavelength_nm。实光线指定已有视场和归一化光瞳，角度是 YZ 平面有符号出射角。"
                "用 solve_report 复核目标和残差。保留已有求解，受控单元格不得独立优化或偏移。公差分析先冻结四类光学解，再施加制造误差和显式补偿。"
                "多重结构在 limits.configurations 中指定。variables 是共享变量，可为空。offsets 的 delta 为相对基准的增量，给出 lower 和 upper 即独立变量。"
                "指定 group_end 时参数取 gap，从 surface 到 group_end 刚性平移。pickup 为另一结构名称，取该结构相同行增量乘 factor 加 delta。"
                "变焦只判定已采样位置。区分未完成加密、超限、无效和未知。未提供外径或筒段时不得声称相应装配检查通过。"
                "逐结构复核限值。采用含 candidate_plan 的候选后继续使用该方案及其结构参数。此时空参数的 merit 和 optimize 沿用该方案。"
                "实光线操作数 REAX/Y/Z 取指定瞳坐标 px,py 的交点，REAA/B/C 取方向余弦，surface 留空指像面。"
                "评价函数操作数可指定谱线、视场。RMS/R80/GEO 为 μm，DIST 为绝对百分比，PASS 为比例，"
                "FLUX 是相对通量，MTFT/MTFS 及多色 POLYT/POLYS 必填频率 lp/mm，多色不指定单条谱线。CRA 为度，WFE 为去倾斜和活塞后 RMS 波数，STREHL 为比值，"
                "EFL/BFL/TTL/GAP/EDGE/CHIEF 为 mm，FNO 无量纲。hard=true 的不等式必须满足。"
                "有操作数时，目标为每个样本加权归一残差的平方和。"
                "根据追迹结果选择变量和边界，保留各视场的指标要求，优化后逐项复核。"
                "参考项目与照明计算独立于工作设计。说明工具无法建模的部分，勿用其他系统的结果代替。"
            ),
        },
    ]
    # 历史对话保留设计意图，计算始终以本轮明确传入的镜头数据为准。
    for turn in history:
        messages.append({"role": "user", "content": turn.task})
        messages.append({"role": "assistant", "content": turn.answer})
    messages.append({"role": "user", "content": task + "\n" + context})
    actions = []
    current = lens
    candidate_plan = None
    revision = 0
    headers = {}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    with httpx.Client(
        headers=headers, timeout=300, transport=transport, trust_env=False
    ) as client:
        for turn_number in range(16):
            progress("澄光请求", turn_number + 1, 16)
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
            if not calls:
                if not msg.get("content"):
                    raise ValueError("模型未返回可用内容。")
                return {
                    "answer": msg["content"],
                    "actions": actions,
                    "candidate": current.model_dump() if current != lens or candidate_plan else None,
                    "candidate_plan": candidate_plan,
                }
            messages.append(msg)
            for call in calls:
                name = call["function"]["name"]
                raw = call["function"]["arguments"]
                progress("澄光工具 · " + name, len(actions) + 1)
                source_revision = revision
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    if name not in available:
                        raise ValueError(f"本轮无法使用工具 {name}。")
                    active_plan = plan or working_plan
                    if name in ("optimize", "merit") and active_plan and (plan or args == {}):
                        Empty.model_validate(args)
                        args = (active_plan if name == "optimize" else active_plan.limits).model_dump()
                        raw = json.dumps(args, ensure_ascii=False)
                    if name == "zoom_sweep" and zoom is not None and args == {}:
                        args = zoom.model_dump()
                        if active_plan:
                            args["limits"] = active_plan.limits.model_dump()
                        raw = json.dumps(args, ensure_ascii=False)
                    if plan is not None and name in ("tolerance", "scan", "sensitivity", "zoom_sweep"):
                        args = {**args, "limits": plan.limits.model_dump()}
                        raw = json.dumps(args, ensure_ascii=False)
                    data = execute(name, args, current)
                    if "candidate" in data:
                        data["adopted"] = data.get("improved", True)
                        if data["adopted"]:
                            current = Lens.model_validate(data["candidate"])
                            candidate_plan = data.get("candidate_plan")
                            working_plan = Optimization.model_validate(candidate_plan) if candidate_plan else None
                            if working_plan is not None and plan is not None:
                                plan = working_plan
                            revision += 1
                    content = json.dumps(data, ensure_ascii=False, allow_nan=False)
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
    return {
        "answer": "工具调用已达本轮上限，请检查计算记录。",
        "actions": actions,
        "candidate": current.model_dump() if current != lens or candidate_plan else None,
        "candidate_plan": candidate_plan,
    }

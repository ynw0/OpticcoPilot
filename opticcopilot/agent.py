"""对接 OpenAI 兼容工具调用。候选保留在独立工作副本中。"""

import json
import os

import httpx

from .design import Optimization
from .jobs import progress
from .model import Lens, Model
from .tools import INDEPENDENT_TOOLS, TOOLS, Empty, execute


class Exchange(Model):
    task: str
    answer: str


def _brief(data):
    report = {"notice": "结果已节选，完整数据在计算记录中。未列出的数据不能推断为达标。"}
    for key in ("improved", "converged", "feasible", "method", "seed", "selected_start",
                "passed", "failed", "unknown", "trials", "wavelength_nm", "field_deg"):
        if key in data and not isinstance(data[key], list):
            report[key] = data[key]
    for stage in ("before", "after", "nominal", "result"):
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
    if data.get("adopted"):
        report["working_lens"] = data["candidate"]
        if "omitted_records" in data:
            report.update(notes=data["notes"], omitted_records=data["omitted_records"],
                          primary_line=data["primary_line"])
    if "samples" in data:
        report["sample_count"] = len(data["samples"])
        report["best"] = {k: v for k, v in (data.get("best") or {}).items()
                          if k in ("merit", "rms_um", "value")}
    return report


def run_agent(lens: Lens | None, task: str, *, history=(), plan: Optimization | None = None, transport=None):
    url = os.getenv("OPTIC_LLM_URL", "").rstrip("/")
    model = os.getenv("OPTIC_MODEL")
    if not url or not model:
        raise ValueError("请先设置 OPTIC_LLM_URL 和 OPTIC_MODEL。")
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
        else "从需求新建设计。当前没有处方。"
    )
    if plan is not None:
        if lens is None:
            raise ValueError("锁定优化方案时需要指定处方。")
        # 锁定后模型只能发起已定义的优化，禁止另提处方绕过变量边界。
        del functions["propose"]
        del functions["substitute"]
        del functions["zemax_sample"]
        functions["optimize"]["function"].update(
            description="执行工程师锁定的优化方案，无需参数。",
            parameters=Empty.model_json_schema(),
        )
        functions["merit"]["function"].update(
            description="按锁定的评价函数复核当前工作处方，无需参数。",
            parameters=Empty.model_json_schema(),
        )
        context += "\n锁定的优化方案\n" + plan.model_dump_json()
    messages = [
        {
            "role": "system",
            "content": (
                "你是光学工程师。调用工具取得数值，使用简体中文说明条件、改动、最差视场和未验证项。"
                "把每个波长、视场和方向分别与要求比较，缺失值不能视为合格。不要修改用户给定的要求。"
                "优化和建模工具只创建候选，返回 adopted=true 后后续计算会使用候选。用户的原处方保持不变。"
                "单条处方的字段为曲率半径 radius、轴向间隔 gap、面后折射率 n、通光半径 clear、光阑 stop、圆锥系数 conic，非球面 a3 到 a10，coating 为 ideal、fresnel 或 film，film 要求 layers 列表，每层含 n、k、thickness_nm。保留系统孔径、物距、环境、偏振、权重及未授权更改的各面参数。n 可用目录:牌号，如 schott:N-BK7。"
                "先识别系统类型、目标和硬约束。关键条件缺失时向用户询问，给出假设时明确标注。"
                "新建成像系统时按需求选择结构。可用 search 和 inspect_lens 检索并查阅初始结构，也可用 zemax_library 搜索本地样例并用 zemax_sample 生成候选。必须说明原生文件转换遗漏项。"
                "核实材料和适用条件后用 propose 提交完整处方。"
                "评价函数操作数可指定谱线、视场。RMS/R80/GEO 为 μm，DIST 为绝对百分比，PASS 为比例，"
                "FLUX 是相对通量，MTFT/MTFS 及多色 POLYT/POLYS 必填频率 lp/mm，多色不指定单条谱线。CRA 为度，WFE 为去倾斜和活塞后 RMS 波数，STREHL 为比值，"
                "EFL/BFL/TTL/GAP/EDGE/CHIEF 为 mm，FNO 无量纲。hard=true 的不等式必须满足。"
                "有操作数时，目标为每个样本加权归一残差的平方和。"
                "根据追迹结果选择变量和边界，保留各视场的指标要求，优化后逐项复核。"
                "参考项目与照明计算独立于工作处方。说明工具无法建模的部分，勿用其他系统的结果代替。"
            ),
        },
    ]
    # 历史对话保留设计意图，计算始终以本轮明确传入的处方为准。
    for turn in history:
        messages.append({"role": "user", "content": turn.task})
        messages.append({"role": "assistant", "content": turn.answer})
    messages.append({"role": "user", "content": task + "\n" + context})
    actions = []
    current = lens
    revision = 0
    headers = {}
    if key := os.getenv("OPTIC_API_KEY"):
        headers["Authorization"] = "Bearer " + key
    with httpx.Client(
        headers=headers, timeout=300, transport=transport, trust_env=False
    ) as client:
        for turn_number in range(16):
            progress("Agent 请求", turn_number + 1, 16)
            response = client.post(
                url + "/chat/completions",
                json={
                    "model": model,
                    "messages": messages,
                    "tools": [
                        tool
                        for name, tool in functions.items()
                        if current is not None or name in INDEPENDENT_TOOLS
                    ],
                    "tool_choice": "auto",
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
                    "candidate": current.model_dump() if current != lens else None,
                }
            messages.append(msg)
            for call in calls:
                name = call["function"]["name"]
                raw = call["function"]["arguments"]
                progress("Agent 工具 · " + name, len(actions) + 1)
                source_revision = revision
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    if name not in functions:
                        raise ValueError(f"本轮无法使用工具 {name}。")
                    if name in ("optimize", "merit") and plan is not None:
                        Empty.model_validate(args)
                        args = (plan if name == "optimize" else plan.limits).model_dump()
                        raw = json.dumps(args, ensure_ascii=False)
                    if plan is not None and name in ("tolerance", "scan", "sensitivity"):
                        args = {**args, "limits": plan.limits.model_dump()}
                        raw = json.dumps(args, ensure_ascii=False)
                    data = execute(name, args, current)
                    if "candidate" in data:
                        data["adopted"] = data.get("improved", True)
                        if data["adopted"]:
                            current = Lens.model_validate(data["candidate"])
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
        "candidate": current.model_dump() if current != lens else None,
    }

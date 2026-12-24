"""对接 OpenAI 兼容工具调用。候选保留在独立工作副本中。"""

import json
import os

import httpx

from .design import Optimization
from .model import Lens, Model
from .tools import INDEPENDENT_TOOLS, TOOLS, Empty, execute


class Exchange(Model):
    task: str
    answer: str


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
        functions["optimize"]["function"].update(
            description="执行工程师锁定的优化方案，无需参数。",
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
                "单条处方的字段为曲率半径 radius、轴向间隔 gap、面后折射率 n、通光半径 clear、光阑 stop、圆锥系数 conic。"
                "先识别系统类型、目标和硬约束。关键条件缺失时向用户询问，给出假设时明确标注。"
                "新建成像系统时按需求选择结构。可用 search 和 inspect_lens 检索并查阅初始结构，"
                "核实材料和适用条件后用 propose 提交完整处方。"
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
    headers = {}
    if key := os.getenv("OPTIC_API_KEY"):
        headers["Authorization"] = "Bearer " + key
    with httpx.Client(
        headers=headers, timeout=300, transport=transport, trust_env=False
    ) as client:
        for _ in range(16):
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
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    if name not in functions:
                        raise ValueError(f"本轮无法使用工具 {name}。")
                    if name == "optimize" and plan is not None:
                        Empty.model_validate(args)
                        args = plan.model_dump()
                        raw = json.dumps(args, ensure_ascii=False)
                    data = execute(name, args, current)
                    if "candidate" in data:
                        data["adopted"] = data.get("improved", True)
                        if data["adopted"]:
                            current = Lens.model_validate(data["candidate"])
                    content = json.dumps(data, ensure_ascii=False, allow_nan=False)
                    if len(content) > 25000:
                        content = json.dumps(
                            {
                                "notice": "结果过长，仅提供顶层字段。不能据此判断达标。",
                                "fields": list(data),
                            },
                            ensure_ascii=False,
                        )
                except (KeyError, ValueError, RuntimeError, ArithmeticError) as exc:
                    data = {"error": str(exc)[:1200]}
                    content = json.dumps(data, ensure_ascii=False)
                actions.append({"name": name, "arguments": raw, "result": data})
                messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": content}
                )
    return {
        "answer": "工具调用已达本轮上限，请检查计算记录。",
        "actions": actions,
        "candidate": current.model_dump() if current != lens else None,
    }

"""对接 OpenAI 兼容工具调用。候选保留在独立工作副本中。"""

import json
import os

import httpx

from .model import Lens
from .tools import TOOLS, execute


def run_agent(lens: Lens, task: str, *, transport=None):
    url = os.getenv("OPTIC_LLM_URL", "").rstrip("/")
    model = os.getenv("OPTIC_MODEL")
    if not url or not model:
        raise ValueError("请先设置 OPTIC_LLM_URL 和 OPTIC_MODEL。")
    functions = [
        {
            "type": "function",
            "function": {
                "name": key,
                "description": description,
                "parameters": schema.model_json_schema(),
            },
        }
        for key, (schema, description) in TOOLS.items()
    ]
    messages = [
        {
            "role": "system",
            "content": (
                "你是光学工程师。调用工具取得数值，使用简体中文说明条件、改动、最差视场和未验证项。"
                "把每个波长、视场和方向分别与要求比较，缺失值不能视为合格。不要修改用户给定的要求。"
                "优化和建模工具只创建候选，返回 adopted=true 后后续计算会使用候选。用户的原处方保持不变。"
                "单条处方的字段为曲率半径 radius、轴向间隔 gap、面后折射率 n、通光半径 clear、光阑 stop、圆锥系数 conic。"
                "可用参考案例 achromatic-imaging。参考案例和照明工具独立于当前镜头。"
            ),
        },
        {"role": "user", "content": task + "\n当前镜头\n" + lens.model_dump_json()},
    ]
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
                    "tools": functions,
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

"""按可折叠正文的字符数选择模型输入。完整对话与计算记录仍归当前会话。"""

import json
from typing import Literal

from pydantic import Field

from .model import Model


class ReadRecord(Model):
    source: Literal["history", "tool"]
    number: int = Field(ge=1, description="会话中的原轮号，或本次任务内的工具记录号，从 1 开始")
    offset: int = Field(default=0, ge=0, description="首次从 0 读取，续读时填上次返回的 next_offset")


def history_start(history, options):
    return max(0, len(history)-options.history_turns) if options.history_turns else 0


def history_messages(history, options, used=0):
    """从近到远保留完整答复。用户任务及澄清问答始终成对保留。"""
    start = history_start(history, options)
    keep = len(history)
    for i in range(len(history)-1, start-1, -1):
        used += len(history[i].answer)
        if options.context_chars and used > options.context_chars:
            break
        keep = i

    messages = []
    for i in range(start, len(history)):
        turn = history[i]
        messages.append({"role": "user", "content": turn.task})
        for item in turn.clarifications:
            messages.extend(({"role": "assistant", "content": item.question},
                             {"role": "user", "content": item.answer}))
        label = "只读规划，未执行设计变更。\n" if turn.mode == "plan" else ""
        answer = turn.answer if i >= keep else f"[history #{i+1} · 回答已折叠，{len(turn.answer)} 字]"
        messages.append({"role": "assistant", "content": label + answer})
    return messages, keep-start


def recent_batches(messages, budget):
    """只在整批调用之前切分。最后一批连同模型原始调用和全部工具答复始终保留。"""
    start = count = used = size = 0
    for i in range(len(messages)-1, -1, -1):
        msg = messages[i]
        if msg["role"] == "user":
            continue
        size += len(msg.get("content") or "")
        if not msg.get("tool_calls"):
            continue
        size += len(msg.get("reasoning_content") or "") + len(json.dumps(msg["tool_calls"], ensure_ascii=False))
        if count and budget and size > budget:
            return messages[start:], count, used
        start, used = i, size
        count += len(msg["tool_calls"])
    return messages, count, used


def action_index(number, action):
    """保留失败、未达标和候选归属，不从数值缺失推断成功。"""
    data = action["result"]
    row = {"tool": number, "name": action["name"], "in": action["input_revision"], "out": action["output_revision"]}
    for key in ("error", "timed_out", "exit_code", "adopted", "improved", "feasible", "passed",
                "solver_status", "reason", "constraints_status", "converged"):
        if key in data and isinstance(data[key], (str, int, float, bool)):
            row[key] = data[key]
    for stage in ("before", "after", "result"):
        block = data if stage == "result" else data.get(stage)
        if isinstance(block, dict) and isinstance(block.get("merit"), (int, float)):
            row[stage] = {"merit": block["merit"], "soft_residual_count": block.get("soft_residual_count")}
            failures = block.get("violations")
            if isinstance(failures, list):
                row[stage].update(violation_count=len(failures), first_violation=failures[0] if failures else None)
    return row

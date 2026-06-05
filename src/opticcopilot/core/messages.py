"""Stable user-facing message templates.

Core code should reference message keys instead of scattering long UI strings
through orchestration logic. Rendering stays deterministic; no LLM translation
is used for errors, decisions, or reports.
"""

from __future__ import annotations

from typing import Any

_ZH_MESSAGES: dict[str, str] = {
    "web.no_message": "未提供消息。",
    "web.no_requirements": "未提供设计需求。",
    "web.operation_not_completed": "操作没有完成。",
    "web.design_not_completed": "设计没有完成。",
    "web.zemax_not_connected": "Zemax 未连接。",
    "web.processing": "正在处理您的请求...\n",
    "web.connection_failed": "连接失败，请重试。",
    "web.request_no_result": "请求没有返回有效结果。",
    "web.chat_failed": "对话处理失败：{error}",
    "web.fallback_requires_confirmation": (
        "流程已暂停：AI 降级或回退路径需要用户确认。"
    ),
    "architect.explicit_form": (
        "需求已指定镜头结构：{form}；未使用镜头结构回退。"
    ),
    "architect.explicit_form_rationale": "需求明确指定了 {form}。",
    "architect.starting_point_glass_reason": (
        "使用选定 ZOS-API 起点文件中的玻璃处方；"
        "除非后续玻璃库优化对其进行真实修改。"
    ),
    "architect.existing_file_rationale": (
        "用户已提供真实 Zemax 文件；使用文件内现有镜头结构，"
        "不让 AI 重新猜测镜片形状或数量。"
    ),
    "architect.existing_file_glass_reason": (
        "使用用户指定 .zmx/.zos 文件中的真实玻璃处方。"
    ),
    "architect.existing_file_trace": (
        "已识别用户指定的真实 Zemax 文件；跳过镜头结构和玻璃猜测，"
        "直接进入真实文件加载与分析优化。"
    ),
    "architect.llm_recommended_form": "LLM 镜头架构师推荐镜头结构：{form}",
    "architect.llm_glass_reason": "由 LLM 镜头架构师推荐。",
    "architect.llm_fallback_warning": (
        "错误：镜头架构 AI 失败；规则镜头结构和玻璃回退未确认。"
        "详情：{error}"
    ),
    "architect.llm_fallback_trace": (
        "LLM 不可用（{error}）；使用未确认的规则镜头结构和玻璃选择。"
    ),
    "architect.degraded_warning": "错误：LensArchitect 降级为 {mode}。",
    "architect.fallback_question": (
        "镜头架构 AI 已降级为规则推荐。"
        "请确认建议的镜头结构/玻璃后再开始 Zemax 设计。"
    ),
    "architect.fallback_option_label": "确认建议的架构",
    "architect.fallback_option_rationale": (
        "用户确认后将使用回退推荐继续设计。"
    ),
    "architect.fallback_pause_trace": (
        "设计暂停：镜头架构回退需要用户确认。"
    ),
    "asphere.skip_not_allowed": (
        "非球面优化已跳过：当前生产默认保持球面固定结构；"
        "只有用户明确允许非球面时才会启用。"
    ),
    "asphere.skip_finish_requested": (
        "用户已选择保持当前快照并生成报告；跳过后续非球面优化。"
    ),
    "asphere.skip_already_accepted": (
        "非球面优化已跳过：设计已满足验收标准（平均 MTF {avg_mtf:.3f} > 0.5）。"
    ),
}


def message_text(key: str, **values: Any) -> str:
    """Return a deterministic Chinese UI message for ``key``."""
    template = _ZH_MESSAGES.get(key)
    if template is None:
        return key
    return template.format(**values)

"""Stable user-facing message templates.

Core code should reference message keys instead of scattering long UI strings
through orchestration logic. Rendering stays deterministic; no LLM translation
is used for errors, decisions, or reports.
"""

from __future__ import annotations

from typing import Any

_MESSAGES: dict[str, str] = {
    "web.no_message": "No message provided.",
    "web.no_requirements": "No design requirements provided.",
    "web.operation_not_completed": "The operation did not complete.",
    "web.design_not_completed": "The design did not complete.",
    "web.zemax_not_connected": "Zemax is not connected.",
    "web.processing": "Processing your request...\n",
    "web.connection_failed": "Connection failed. Please try again.",
    "web.request_no_result": "The request did not return a valid result.",
    "web.chat_failed": "Chat processing failed: {error}",
    "web.fallback_requires_confirmation": (
        "Workflow paused: an AI fallback or degraded path requires user confirmation."
    ),
    "web.missing_system_id": "Missing required field: system_id.",
    "web.invalid_connect_mode": (
        "Invalid connection mode. Choose standalone or interactive mode."
    ),
    "web.already_connected": "Zemax is already connected.",
    "web.switch_connection_mode": (
        "Zemax is already connected in {mode} mode. Disconnect before switching modes."
    ),
    "web.interactive_connect_failed": (
        "Interactive connection failed. Open OpticStudio, start Programming > "
        "Interactive Extension, then retry interactive connection."
    ),
    "web.conversation_not_found": "Conversation not found.",
    "web.upload_zmx_only": "Only real Zemax .zmx lens files can be uploaded.",
    "architect.explicit_form": (
        "The requirements explicitly selected lens form {form}; no lens-form "
        "fallback was used."
    ),
    "architect.explicit_form_rationale": (
        "The requirements explicitly specified {form}."
    ),
    "architect.starting_point_glass_reason": (
        "Use the selected ZOS-API starting file glass prescription unless later "
        "real glass-catalog optimization changes it."
    ),
    "architect.existing_file_rationale": (
        "A real Zemax file was supplied; use the existing structure in that file "
        "instead of asking AI to guess lens shape or element count."
    ),
    "architect.existing_file_glass_reason": (
        "Use the real glass prescription from the supplied .zmx/.zos file."
    ),
    "architect.existing_file_trace": (
        "Detected a user-supplied real Zemax file; skipping lens-form and glass "
        "guessing and going directly to real file loading, analysis, and optimization."
    ),
    "architect.llm_recommended_form": "LensArchitect recommended lens form: {form}",
    "architect.llm_glass_reason": "Recommended by LensArchitect.",
    "architect.llm_fallback_warning": (
        "LensArchitect failed; rule-based lens-form and glass fallback is unconfirmed. "
        "Details: {error}"
    ),
    "architect.llm_fallback_trace": (
        "LLM unavailable ({error}); using unconfirmed rule-based lens-form and glass "
        "selection."
    ),
    "architect.degraded_warning": "LensArchitect degraded to {mode}.",
    "architect.fallback_question": (
        "LensArchitect degraded to a rule-based recommendation. Confirm the suggested "
        "lens form and glass policy before Zemax design starts."
    ),
    "architect.fallback_option_label": "Confirm suggested architecture",
    "architect.fallback_option_rationale": (
        "After confirmation, the workflow will continue with the fallback recommendation."
    ),
    "architect.fallback_pause_trace": (
        "Design paused because lens-architecture fallback requires confirmation."
    ),
    "asphere.skip_not_allowed": (
        "Asphere optimization skipped: the production default keeps the spherical "
        "locked structure unless the user explicitly enables aspheres."
    ),
    "asphere.skip_finish_requested": (
        "User chose to keep the current snapshot and generate a report; skipping "
        "additional asphere optimization."
    ),
    "asphere.skip_already_accepted": (
        "Asphere optimization skipped: the design already passed acceptance "
        "(average MTF {avg_mtf:.3f} > 0.5)."
    ),
}


def message_text(key: str, **values: Any) -> str:
    """Return a deterministic user-facing message for ``key``."""
    template = _MESSAGES.get(key)
    if template is None:
        return key
    return template.format(**values)

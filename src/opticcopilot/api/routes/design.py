"""API route for lens design."""

from __future__ import annotations

import json
import logging

from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.tools.schemas import StructuredError

logger = logging.getLogger(__name__)


def design(request: dict | None = None) -> dict:
    """Run the real autonomous lens-design pipeline.

    Natural-language requests can use ``requirements``, ``message``, or
    ``prompt``. Structured UI decision payloads are passed as explicit
    controls into ChiefDesigner; the WebUI must not encode decisions by
    concatenating confirmation strings into the user's natural-language prompt.

    Args:
        request: Dict containing ``name``, ``efl`` (or ``focal_length``),
            ``f_number``, ``fov``, ``wavelengths``, ``fields``, ``aperture``.

    Returns:
        Structured response: ``{"ok": True, "data": {...}}`` or
        ``{"ok": False, "error": {...}}``.
    """
    request = request or {}
    payload_error = _decision_payload_error(request)
    if payload_error:
        return {
            "ok": False,
            "error": StructuredError(
                code="validation_error",
                message=payload_error,
            ).model_dump(),
        }

    requirements = _requirements_from_request(request)
    decision_controls = _decision_controls_from_request(request)
    if not requirements:
        return {
            "ok": False,
            "error": StructuredError(
                code="validation_error",
                message=(
                    "Missing design request. Provide requirements/message/prompt "
                    "or structured fields such as name, efl, f_number, fields, wavelengths."
                ),
            ).model_dump(),
        }

    try:
        designer = ChiefDesigner()
        result = designer.design(
            requirements,
            interaction_mode=_interaction_mode_from_request(request),
            decision_timeout_seconds=_decision_timeout_from_request(request),
            confirmed_decisions=decision_controls["confirmed_decisions"],
            starting_point_path=decision_controls["starting_point_path"],
        )
    except Exception as exc:
        logger.error("ChiefDesigner failed: %s", exc, exc_info=True)
        return {
            "ok": False,
            "error": StructuredError(
                code="unknown_error",
                message=f"Autonomous design failed: {exc}",
            ).model_dump(),
        }

    data = result.to_dict()
    return {
        "ok": bool(result.success),
        "data": data,
        "error": None if result.success else _chief_design_error(data),
    }


def _chief_design_error(data: dict[str, object]) -> str:
    """Extract the real visible reason why ChiefDesigner did not complete."""
    question = data.get("clarification_question")
    if question:
        return str(question)
    loop = data.get("loop")
    if isinstance(loop, dict):
        reason = loop.get("reason")
        if reason:
            return str(reason)
        history = loop.get("history")
        if isinstance(history, list) and history:
            last = history[-1]
            if isinstance(last, dict) and last.get("reason"):
                return str(last["reason"])
        if loop.get("completed_with_issues") or loop.get("acceptance_passed") is False:
            performance = data.get("performance")
            if isinstance(performance, dict):
                acceptance = performance.get("acceptance")
                if isinstance(acceptance, dict):
                    checks = acceptance.get("checks", {})
                    return f"Real Zemax design result did not pass acceptance: {checks}"
            return "Real Zemax design result did not pass acceptance."
        state = loop.get("state")
        if state:
            return f"Design did not complete; loop state is {state}."
    return "Design did not complete."


def _requirements_from_request(request: dict) -> str:
    decision_payload = _decision_payload_from_request(request)
    if decision_payload:
        return _requirements_from_decision_payload(decision_payload)

    for key in ("requirements", "message", "prompt"):
        value = request.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    parts: list[str] = []
    name = request.get("name")
    system_type = request.get("system_type")
    if name:
        parts.append(f"Design {name}")
    elif system_type:
        parts.append(f"Design a {system_type} optical system")
    else:
        parts.append("Design an optical system")

    lens_type = request.get("lens_type") or system_type
    if lens_type:
        parts.append(str(lens_type))

    efl = request.get("efl", request.get("focal_length"))
    if efl not in (None, ""):
        parts.append(f"{efl}mm EFL")

    f_number = request.get("f_number")
    if f_number not in (None, ""):
        parts.append(f"F/{f_number}")

    fields = request.get("fields") or request.get("field_points")
    if fields:
        if isinstance(fields, str):
            fields_text = fields
        else:
            fields_text = " ".join(str(v) for v in fields)
        parts.append(f"field points {fields_text} degrees")
    else:
        fov = request.get("fov")
        if fov not in (None, ""):
            parts.append(f"FOV {fov} degrees")

    wavelengths = request.get("wavelengths")
    if wavelengths:
        if isinstance(wavelengths, str):
            wave_text = wavelengths
        else:
            wave_text = " ".join(_format_wavelength(v) for v in wavelengths)
        parts.append(f"wavelengths {wave_text}")
    else:
        wavelength = request.get("wavelength")
        if wavelength not in (None, ""):
            parts.append(f"wavelengths {_format_wavelength(wavelength)}")

    notes = request.get("notes")
    if isinstance(notes, str) and notes.strip():
        parts.append(notes.strip())

    starting_point_path = request.get("starting_point_path")
    if isinstance(starting_point_path, str) and starting_point_path.strip():
        parts.append(f"starting_point_path=\"{starting_point_path.strip()}\"")

    text = ", ".join(str(part) for part in parts if str(part).strip())
    return text.strip()


def _decision_payload_from_request(request: dict) -> dict | None:
    payload = request.get("decision_payload")
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, str) and payload.strip():
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _decision_payload_error(request: dict) -> str | None:
    if "decision_payload" not in request or request.get("decision_payload") in (None, ""):
        return None
    payload = request.get("decision_payload")
    if isinstance(payload, dict):
        return _decision_payload_semantic_error(payload)
    if isinstance(payload, str):
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            return "Decision confirmation data is malformed; please select the current confirmation item again."
        if isinstance(parsed, dict):
            return _decision_payload_semantic_error(parsed)
    return "Decision confirmation data must be a structured object and cannot continue as plain text."


def _decision_payload_semantic_error(payload: dict) -> str | None:
    value = payload.get("value")
    value = value if isinstance(value, dict) else {}
    decision_id = str(payload.get("decision_id") or value.get("decision_id") or "").strip()
    if decision_id in {"optimization_next_step", "starting_point"}:
        path = value.get("path")
        if not isinstance(path, str) or not path.strip():
            return "Decision confirmation is missing a real .zmx/.zos snapshot path; please select the current confirmation item again."
    return None


def _requirements_from_decision_payload(payload: dict) -> str:
    value = payload.get("value")
    value = value if isinstance(value, dict) else {}
    base = str(payload.get("base_requirements") or "").strip()
    if not base:
        base = "Design an optical system"
    if value.get("corrected_requirements"):
        return str(value["corrected_requirements"]).strip()
    return base


def _decision_controls_from_request(request: dict) -> dict[str, object]:
    payload = _decision_payload_from_request(request)
    if not payload:
        starting_point_path = request.get("starting_point_path")
        return {
            "confirmed_decisions": {},
            "starting_point_path": (
                str(starting_point_path).strip()
                if isinstance(starting_point_path, str) and starting_point_path.strip()
                else None
            ),
        }
    value = payload.get("value")
    value = value if isinstance(value, dict) else {}
    decision_id = str(payload.get("decision_id") or value.get("decision_id") or "").strip()
    source = str(payload.get("source") or "user").strip() or "user"
    confirmed: dict[str, str] = {"source": source}
    starting_point_path = (
        str(value["path"]).strip()
        if isinstance(value.get("path"), str) and str(value.get("path")).strip()
        else None
    )

    if decision_id == "lens_form" and value.get("lens_form"):
        confirmed["lens_form"] = str(value["lens_form"]).strip()
    elif decision_id == "glass" and value.get("glass_policy"):
        confirmed["glass_policy"] = str(value["glass_policy"]).strip()
    elif decision_id == "optimization_strategy" and value.get("optimization_strategy"):
        confirmed["optimization_strategy"] = str(value["optimization_strategy"]).strip()
    elif decision_id == "optimization_next_step":
        next_step = str(value.get("next_step") or "continue").strip() or "continue"
        confirmed["optimization_next_step"] = next_step
        if value.get("optimization_strategy"):
            confirmed["optimization_strategy"] = str(value["optimization_strategy"]).strip()
    elif decision_id == "asphere":
        confirmed["allow_aspheres"] = "true" if bool(value.get("allow_aspheres")) else "false"
        confirmed["max_asphere_surfaces"] = str(int(value.get("max_asphere_surfaces") or 0))
    elif decision_id == "requirements":
        confirmed["requirements"] = "true"

    return {"confirmed_decisions": confirmed, "starting_point_path": starting_point_path}


def _interaction_mode_from_request(request: dict) -> str | None:
    value = request.get("interaction_mode") or request.get("mode")
    return str(value).strip() if value not in (None, "") else None


def _decision_timeout_from_request(request: dict) -> int | None:
    value = request.get("decision_timeout_seconds")
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _format_wavelength(value: object) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number < 10:
        return f"{number:g}um"
    return f"{number:g}nm"

"""Pure ChiefDesigner decision helpers.

These helpers build UI decision payloads, parse structured confirmations, and
adjust merit configuration dictionaries. They must not open Zemax, write lens
prescriptions, or fabricate optical metrics.
"""

from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any, Callable

from opticcopilot.core.decisions import DecisionOption, DecisionPoint
from opticcopilot.core.requirements import DesignRequirements


def _missing_required_design_inputs(req: DesignRequirements) -> list[str]:
    if req.starting_point_path:
        if _is_existing_zemax_path(req.starting_point_path):
            return []
        return ["starting_point_path"]

    missing: list[str] = []
    if req.efl is None:
        missing.append("efl")
    if req.f_number is None:
        missing.append("f_number")
    if req.fov is None and not req.field_points:
        missing.append("field")
    if not req.wavelengths and not req.wavelength_range:
        missing.append("wavelengths")
    return missing


def _is_existing_zemax_path(path_text: str | None) -> bool:
    if not path_text:
        return False
    path = Path(str(path_text)).expanduser()
    return path.exists() and path.suffix.lower() in {".zmx", ".zos"}


def _fill_default_missing_inputs(req: DesignRequirements, missing: list[str]) -> None:
    """Fill reasonable defaults for missing inputs in auto mode."""
    if "efl" in missing and req.efl is None:
        req.efl = 50.0
        req.assumptions.append("Auto mode defaulted EFL to 50 mm.")
    if "f_number" in missing and req.f_number is None:
        req.f_number = 4.0
        req.assumptions.append("Auto mode defaulted the F-number to F/4.")
    if "field" in missing and req.fov is None and not req.field_points:
        req.fov = 30.0
        req.assumptions.append("Auto mode defaulted the field of view to 30 degrees.")
    if "wavelengths" in missing and not req.wavelengths and not req.wavelength_range:
        req.wavelengths = [0.4861327, 0.5875618, 0.6562725]
        req.wavelength_range = "visible"
        req.assumptions.append("Auto mode defaulted to visible F/d/C wavelengths.")


def _unsupported_requested_capability(req: DesignRequirements) -> dict[str, Any] | None:
    requested = set(req.requested_capabilities or [])
    if "zoom" in requested and not _capability_enabled("zoom"):
        return _unsupported_capability_payload(
            "zoom",
            "Zoom lens design is not enabled yet. Multi-configuration zoom "
            "optimization must be implemented and verified before OpticCopilot "
            "can design zoom lenses without false success.",
        )
    if "reflective" in requested and not _capability_enabled("reflective"):
        return _unsupported_capability_payload(
            "reflective",
            "Reflective/catadioptric design is not enabled yet. Mirror surfaces, "
            "obscuration-aware analysis, and reflective starting-point validation "
            "must be implemented and verified first.",
        )
    return None


def _capability_enabled(capability: str) -> bool:
    env_name = f"OPTICCOPILOT_CAPABILITY_{capability.upper()}"
    value = os.environ.get(env_name)
    if value is None:
        return capability == "reflective"
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _unsupported_capability_payload(capability: str, message: str) -> dict[str, Any]:
    return {
        "capability": capability,
        "message": message,
        "options": [
            {
                "label": "Revise to a verified refractive fixed-focus design",
                "value": {"action": "revise_requirements", "capability": capability},
                "rationale": (
                    "The verified production path currently uses real ZOS-API "
                    "optimization and analysis for fixed-focus refractive designs."
                ),
            },
            {
                "label": "Provide a verified starting-point file later",
                "value": {"action": "provide_starting_point", "capability": capability},
                "rationale": (
                    "This capability remains halted until its dedicated ZOS-API "
                    "workflow and tests are complete."
                ),
            },
        ],
    }


def _parse_confirmed_decisions(text: str) -> dict[str, str]:
    confirmed: dict[str, str] = {}
    patterns = {
        "lens_form": r"confirmed_lens_form\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "glass_policy": r"confirmed_glass_policy\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "optimization_next_step": (
            r"confirmed_optimization_next_step\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?"
        ),
        "optimization_strategy": r"confirmed_optimization_strategy\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "allow_aspheres": r"confirmed_allow_aspheres\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
        "max_asphere_surfaces": r"confirmed_max_asphere_surfaces\s*=\s*\"?(\d+)\"?",
        "requirements": r"confirmed_requirements\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
        "source": r"confirmed_decision_source\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text or "", flags=re.IGNORECASE)
        if match:
            confirmed[key] = match.group(1).strip().strip('"')
    return confirmed


def _confirmed_bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "confirmed",
        "ok",
    }


def _confirmed_int(value: str | None) -> int | None:
    try:
        parsed = int(str(value or "").strip())
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _confirmed_source(confirmed_decisions: dict[str, str]) -> str:
    source = str(confirmed_decisions.get("source") or "user").strip().lower()
    if source in {"user", "recommended_timeout", "auto"}:
        return source
    return "user"


def _confirmed_rationale(confirmed_decisions: dict[str, str], default: str) -> str:
    if _confirmed_source(confirmed_decisions) == "recommended_timeout":
        return "The UI decision timed out; OpticCopilot used the recommended option."
    if _confirmed_source(confirmed_decisions) == "auto":
        return "Auto mode used the recommended option."
    return default


def _pause_for_decision(
    result: Any,
    decision: DecisionPoint,
    *,
    state: str,
) -> None:
    payload = decision.to_clarification_payload()
    result.clarification_required = True
    result.clarification_question = payload["clarification_question"]
    result.clarification_options = payload["clarification_options"]
    result.decision_points = [payload["decision_point"]]
    result.design["decision_point"] = payload["decision_point"]
    result.reasoning_trace.append(
        f"Design paused: the {decision.stage} decision requires user confirmation."
    )
    result.loop_summary = {
        "state": state,
        "decision_stage": decision.stage,
        "terminal": False,
    }


def _decision_history_entry(
    *,
    decision_id: str,
    stage: str,
    question: str,
    chosen_value: Any,
    source: str,
    rationale: str,
) -> dict[str, Any]:
    return {
        "decision_id": decision_id,
        "stage": stage,
        "question": question,
        "chosen_value": chosen_value,
        "source": source,
        "rationale": rationale,
    }


def _build_lens_form_decision(
    req: DesignRequirements,
    form_result: dict[str, Any],
    *,
    timeout_seconds: int,
    normalize_lens_form: Callable[[str], str],
) -> DecisionPoint:
    recommended = normalize_lens_form(str(form_result.get("form", ""))) or "cooke_triplet"
    options: list[DecisionOption] = [
        DecisionOption(
            label=f"Recommended: {recommended}",
            value={"decision_id": "lens_form", "lens_form": recommended},
            rationale=str(form_result.get("rationale") or "Best current match from lens-form reasoning."),
            recommended=True,
        )
    ]
    for form, rationale in _lens_form_alternatives(
        req,
        recommended,
        normalize_lens_form=normalize_lens_form,
    ):
        options.append(
            DecisionOption(
                label=form,
                value={"decision_id": "lens_form", "lens_form": form},
                rationale=rationale,
            )
        )
    return DecisionPoint(
        id="lens_form",
        stage="lens_form",
        question="Choose the lens form before searching starting points.",
        options=options,
        allow_custom=True,
        custom_hint='Enter confirmed_lens_form="cooke_triplet" or another supported lens form.',
        timeout_seconds=timeout_seconds,
    )


def _lens_form_alternatives(
    req: DesignRequirements,
    recommended: str,
    *,
    normalize_lens_form: Callable[[str], str],
) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    if req.fov and req.fov > 60:
        candidates.extend([
            ("wide_angle", "Large-field designs usually need a wide-angle starting form."),
            ("inverted_telephoto", "An inverted telephoto form can support a large field while preserving back focal distance."),
        ])
    elif req.efl and req.efl > 100:
        candidates.extend([
            ("telephoto", "Long-focal-length designs often suit telephoto forms."),
            ("cemented_doublet", "A cemented doublet can serve as a simpler long-focus telescope objective seed."),
        ])
    else:
        candidates.extend([
            ("cooke_triplet", "General fixed-focus refractive baseline."),
            ("double_gauss", "Useful as a highly corrected photographic starting form."),
        ])
    unique: list[tuple[str, str]] = []
    seen = {recommended}
    for form, rationale in candidates:
        normalized = normalize_lens_form(form)
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append((normalized, rationale))
    return unique[:2]


def _build_glass_decision(
    glass_result: list[dict[str, Any]],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    return DecisionPoint(
        id="glass",
        stage="glass",
        question="Choose the glass strategy for this design.",
        options=[
            DecisionOption(
                label="Use starting-point glasses",
                value={"decision_id": "glass", "glass_policy": "starting_point_prescription"},
                rationale=(
                    "The starting .zmx file already contains Zemax-verified catalog "
                    "glasses. Keep them unless a real glass optimization changes them."
                ),
                recommended=True,
            ),
            DecisionOption(
                label="Search visible glass catalogs",
                value={"decision_id": "glass", "glass_policy": "visible_catalog_search"},
                rationale="Search visible-band glass catalogs after loading the starting point.",
            ),
            DecisionOption(
                label="Keep architect suggestion",
                value={
                    "decision_id": "glass",
                    "glass_policy": "architect_suggestion",
                    "glasses": glass_result,
                },
                rationale="Use the current LensArchitect glass recommendation.",
            ),
        ],
        allow_custom=True,
        custom_hint='Enter confirmed_glass_policy="starting_point_prescription" or a catalog name.',
        timeout_seconds=timeout_seconds,
    )


def _build_optimization_strategy_decision(
    merit_config: dict[str, Any],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    strategy = merit_config.get("strategy", {}) if isinstance(merit_config, dict) else {}
    strategy_name = str(strategy.get("name") or strategy.get("type") or "sequential")
    strategy_options = [
        DecisionOption(
            label=f"Recommended: {strategy_name}",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": strategy_name,
                "strategy": strategy,
            },
            rationale=str(strategy.get("rationale") or "Selected by the current production default strategy."),
            recommended=True,
        ),
        DecisionOption(
            label="Balanced best",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "balanced_locked",
            },
            rationale="Keep the current lens count and structure while balancing MTF, spot, distortion, and manufacturability.",
        ),
        DecisionOption(
            label="Prioritize MTF/resolution",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "mtf_locked",
            },
            rationale="Keep the structure fixed and prioritize visible-band field MTF. AI does not write guessed prescriptions.",
        ),
        DecisionOption(
            label="Prioritize RMS spot",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "spot_locked",
            },
            rationale="Keep the structure fixed and prioritize lower RMS spot and edge-field aberrations.",
        ),
        DecisionOption(
            label="Prioritize distortion/field",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "distortion_locked",
            },
            rationale="Keep the structure fixed and prioritize distortion, image surface, and field consistency.",
        ),
        DecisionOption(
            label="Prioritize chromatic correction",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "chromatic_locked",
            },
            rationale="Keep the structure fixed and prioritize chromatic control across F/d/C or user-specified wavelengths.",
        ),
        DecisionOption(
            label="Experimental global/hammer search",
            value={"decision_id": "optimization_strategy", "optimization_strategy": "global"},
            rationale="Experimental strategy that may load global candidate states. It is enabled only by explicit selection.",
        ),
    ]
    _extend_optimization_strategy_options(strategy_options)
    return DecisionPoint(
        id="optimization_strategy",
        stage="optimization_strategy",
        question=(
            "Choose the focus for this Zemax optimization pass. Production options keep the "
            "starting lens count and surface structure, and only let Zemax optimize protected "
            "variables. AI will not write guessed curvature, thickness, or glass values."
        ),
        options=strategy_options,
        allow_custom=True,
        custom_hint=(
            'Enter confirmed_optimization_strategy="balanced_locked", "mtf_locked", '
            '"spot_locked", "distortion_locked", "chromatic_locked", "edge_locked", '
            '"center_locked", "dominant_aberration_locked", or specify '
            '"spherical_locked", "coma_locked", "astigmatism_locked", '
            '"field_curvature_locked", "wavefront_locked".'
        ),
        timeout_seconds=timeout_seconds,
    )


def _build_post_iteration_optimization_decision(
    metrics: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    snapshot_path: str,
    timeout_seconds: int,
) -> DecisionPoint:
    dominant = _dominant_aberration_name(metrics, history)
    summary = _optimization_metrics_summary(metrics, dominant)
    base_value = {
        "decision_id": "optimization_next_step",
        "next_step": "continue",
        "path": snapshot_path,
        "resume_from_checkpoint": True,
        "metrics_summary": summary,
    }
    options = [
        DecisionOption(
            label="Continue with balanced best",
            value={**base_value, "optimization_strategy": "balanced_locked"},
            rationale=(
                "Keep the current lens count and surface structure, then balance MTF, "
                "spot, distortion, chromatic correction, and manufacturability."
            ),
            recommended=True,
        ),
        DecisionOption(
            label="Focus on MTF",
            value={**base_value, "optimization_strategy": "mtf_locked"},
            rationale="Increase MTF-related weights in the real Zemax merit function for the next pass.",
        ),
        DecisionOption(
            label="Focus on RMS spot",
            value={**base_value, "optimization_strategy": "spot_locked"},
            rationale="Increase RMS spot and edge-field image-quality weights for the next pass.",
        ),
        DecisionOption(
            label="Focus on low distortion",
            value={**base_value, "optimization_strategy": "distortion_locked"},
            rationale="Increase distortion, field curvature, and field-consistency weights for the next pass.",
        ),
        DecisionOption(
            label="Focus on chromatic correction",
            value={**base_value, "optimization_strategy": "chromatic_locked"},
            rationale="Increase axial and lateral color weights across F/d/C or user-specified wavelengths.",
        ),
        DecisionOption(
            label="Focus on edge field",
            value={**base_value, "optimization_strategy": "edge_locked"},
            rationale="Prioritize edge-field MTF and RMS spot when full-field uniformity is weak.",
        ),
        DecisionOption(
            label="Focus on center field",
            value={**base_value, "optimization_strategy": "center_locked"},
            rationale="Prioritize on-axis and near-axis quality when center resolution matters most.",
        ),
        DecisionOption(
            label="Focus on current dominant aberration",
            value={**base_value, "optimization_strategy": "dominant_aberration_locked"},
            rationale=(
                f"Real analysis identifies {dominant} as dominant; the next pass increases the corresponding Zemax operand weights."
                if dominant != "insufficient evidence"
                else (
                    "Current real aberration evidence is insufficient. The next pass will use Zemax analysis "
                    "before selecting dominant-aberration weights, without fabricating a conclusion."
                )
            ),
        ),
        DecisionOption(
            label="Finish and generate report",
            value={**base_value, "next_step": "finish", "optimization_strategy": "balanced_locked"},
            rationale=(
                "Stop optimization, reread analysis from the current real .zmx snapshot, and generate a report "
                "without pretending the target has been met."
            ),
        ),
    ]
    return DecisionPoint(
        id="optimization_next_step",
        stage="optimization_next_step",
        question=(
            "This real Zemax optimization pass is complete.\n"
            f"{summary}\n"
            "Choose the next action. The system will continue from the saved real .zmx snapshot. "
            "AI only adjusts Zemax merit weights and strategy; it does not write guessed prescriptions."
        ),
        options=options,
        allow_custom=True,
        custom_hint=(
            "You may enter balanced_locked, mtf_locked, spot_locked, distortion_locked, "
            "chromatic_locked, edge_locked, center_locked, dominant_aberration_locked, "
            "or spherical_locked, coma_locked, astigmatism_locked, field_curvature_locked, wavefront_locked."
        ),
        timeout_seconds=timeout_seconds,
    )


def _build_pre_optimization_focus_decision(
    metrics: dict[str, Any],
    *,
    snapshot_path: str,
    timeout_seconds: int,
) -> DecisionPoint:
    dominant = _dominant_aberration_name(metrics, [])
    summary = _optimization_metrics_summary(metrics, dominant)
    decision = _build_post_iteration_optimization_decision(
        metrics,
        [],
        snapshot_path=snapshot_path,
        timeout_seconds=timeout_seconds,
    )
    decision.question = (
        "The current real Zemax file has been loaded and pre-optimization analysis is complete.\n"
        f"{summary}\n"
        "Choose the optimization focus for this pass. The system will continue from this real .zmx snapshot. "
        "AI only adjusts Zemax merit weights and strategy; it does not write guessed prescriptions."
    )
    return decision


def _optimization_metrics_summary(metrics: dict[str, Any], dominant: str) -> str:
    parts = []
    efl = _finite_metric(metrics.get("effective_focal_length") or metrics.get("efl"))
    avg_mtf = _finite_metric(metrics.get("average_mtf"))
    worst_mtf = _finite_metric(metrics.get("worst_field_mtf"))
    avg_spot = _finite_metric(metrics.get("average_rms_spot"))
    worst_spot = _finite_metric(metrics.get("worst_field_rms_spot"))
    distortion = _finite_metric(metrics.get("distortion"))
    merit = _finite_metric(metrics.get("zemax_merit_value"))
    if efl is not None:
        parts.append(f"EFL {efl:.4g} mm")
    if avg_mtf is not None:
        parts.append(f"average MTF {avg_mtf:.4g}")
    if worst_mtf is not None:
        parts.append(f"worst-field MTF {worst_mtf:.4g}")
    if avg_spot is not None:
        parts.append(f"average RMS spot {avg_spot:.4g}")
    if worst_spot is not None:
        parts.append(f"worst-field RMS spot {worst_spot:.4g}")
    if distortion is not None:
        parts.append(f"distortion {distortion:.4g}")
    if merit is not None:
        parts.append(f"Zemax merit {merit:.4g}")
    parts.append(f"dominant aberration: {dominant}")
    return "Current real metrics: " + "; ".join(parts)


def _dominant_aberration_name(
    metrics: dict[str, Any],
    history: list[dict[str, Any]],
) -> str:
    diagnosis = metrics.get("aberration_diagnosis")
    if isinstance(diagnosis, dict):
        dominant = diagnosis.get("dominant")
        if isinstance(dominant, list) and dominant:
            first = dominant[0]
            if isinstance(first, dict):
                return str(first.get("label") or first.get("type") or "insufficient evidence")
    if history:
        last = history[-1]
        if isinstance(last, dict):
            balance = last.get("aberration_balance")
            if isinstance(balance, dict) and balance.get("dominant_type"):
                return str(balance["dominant_type"])
            issue = last.get("dominant_issue")
            if isinstance(issue, dict):
                return str(issue.get("aberration") or issue.get("type") or "insufficient evidence")
    return "insufficient evidence"


def _finite_metric(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _extend_optimization_strategy_options(options: list[DecisionOption]) -> None:
    existing = {
        str(option.value.get("optimization_strategy"))
        for option in options
        if isinstance(option.value, dict)
    }
    additions = [
        (
            "Focus on edge field",
            "edge_locked",
            "Keep the structure fixed, reduce edge-field RMS spot, and improve edge-field MTF.",
        ),
        (
            "Focus on center field",
            "center_locked",
            "Keep the structure fixed and prioritize center-field RMS spot, wavefront, and axial aberrations.",
        ),
        (
            "Focus on dominant aberration",
            "dominant_aberration_locked",
            "Keep the structure fixed, diagnose the dominant aberration from each real Zemax pass, and increase the corresponding operand weights.",
        ),
    ]
    for label, strategy, rationale in additions:
        if strategy in existing:
            continue
        options.append(
            DecisionOption(
                label=label,
                value={
                    "decision_id": "optimization_strategy",
                    "optimization_strategy": strategy,
                },
                rationale=rationale,
            )
        )


def _build_asphere_policy_decision(
    req: DesignRequirements,
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    options = [
        DecisionOption(
            label="Keep spherical fixed structure",
            value={
                "decision_id": "asphere",
                "allow_aspheres": False,
                "max_asphere_surfaces": 0,
            },
            rationale=(
                "Production default: keep the current starting lens count and spherical structure, "
                "and let Zemax optimize only protected variables."
            ),
            recommended=True,
        ),
        DecisionOption(
            label="Allow 1 asphere",
            value={
                "decision_id": "asphere",
                "allow_aspheres": True,
                "max_asphere_surfaces": 1,
            },
            rationale=(
                "Only after explicit authorization, run real ZOS-API asphere optimization and keep it "
                "only if real merit and analysis readback justify it."
            ),
        ),
        DecisionOption(
            label="Allow up to 2 aspheres",
            value={
                "decision_id": "asphere",
                "allow_aspheres": True,
                "max_asphere_surfaces": 2,
            },
            rationale="Controlled enhancement for cases where a fixed spherical structure cannot meet targets. AI must not write guessed prescriptions.",
        ),
    ]
    return DecisionPoint(
        id="asphere",
        stage="asphere",
        question="May this design pass try asphere optimization in Zemax?",
        options=options,
        allow_custom=True,
        custom_hint=(
            'Enter confirmed_allow_aspheres="false", or '
            'confirmed_allow_aspheres="true", confirmed_max_asphere_surfaces="1".'
        ),
        timeout_seconds=timeout_seconds,
    )


def _build_clarification_request(
    req: DesignRequirements,
    missing: list[str],
) -> dict[str, Any]:
    """Build a deterministic one-topic clarification request."""
    missing_key = missing[0] if missing else ""
    question = "The request is missing a required optical input. Please provide one parameter to continue."
    options: list[dict[str, Any]] = []

    if missing_key == "starting_point_path":
        question = (
            "Please provide an existing Zemax lens file path (.zmx or .zos). "
            "The system will open that file and continue from real analysis results."
        )
    elif missing_key == "efl":
        question = (
            "Please confirm the effective focal length (EFL). If magnification and total conjugate "
            "distance are already supplied, the system will prefer that deterministic finite-conjugate relation."
        )
        options = [
            {
                "label": "100 mm EFL",
                "value": {"efl": 100.0},
                "rationale": "A moderate focal length for a conventional refractive starting point; used only after confirmation.",
            },
            {
                "label": "150 mm EFL",
                "value": {"efl": 150.0},
                "rationale": "A longer focal length gives optimization more structural room; used only after confirmation.",
            },
        ]
    elif missing_key == "f_number":
        question = "Please confirm the system F-number or working F-number."
        options = [
            {
                "label": "F/4",
                "value": {"f_number": 4.0},
                "rationale": (
                    "A moderate starting point for general imaging lenses. For microscope objectives, "
                    "a supplied working F-number should take priority."
                ),
            }
        ]
    elif missing_key == "field":
        question = "Please confirm the field definition. This pass only confirms the field itself."
        options = [
            {
                "label": "0, 0.7, 1.0 degree fields",
                "value": {"field_points": [0.0, 0.7, 1.0]},
                "rationale": "On-axis, mid-field, and edge samples for angular fields. For object-space fields, enter object-height points as custom input.",
            }
        ]
    elif missing_key == "wavelengths":
        question = "Please confirm the design band or wavelengths."
        options = [
            {
                "label": "F/d/C visible wavelengths",
                "value": {"wavelengths": [0.4861327, 0.5875618, 0.6562725]},
                "rationale": "Standard visible achromat wavelength set.",
            }
        ]

    return {
        "question": question,
        "options": options,
        "custom_allowed": True,
    }


def _strategy_from_confirmation(value: str) -> dict[str, Any]:
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized in {"global", "global_search", "hammer", "sequential", "mtf_first"}:
        return {
            "name": normalized,
            "type": normalized,
            "optimization_type": normalized,
            "focus": "experimental_global",
            "phase_order": ["local", "global", "hammer"],
            "rationale": "The user explicitly selected an experimental global/hammer search strategy.",
        }
    focus_map = {
        "local": "balanced",
        "local_only": "balanced",
        "local_locked_structure": "balanced",
        "balanced": "balanced",
        "balanced_locked": "balanced",
        "mtf": "mtf",
        "mtf_locked": "mtf",
        "resolution": "mtf",
        "spot": "spot",
        "spot_locked": "spot",
        "distortion": "distortion",
        "distortion_locked": "distortion",
        "chromatic": "chromatic",
        "chromatic_locked": "chromatic",
        "color": "chromatic",
        "edge": "edge",
        "edge_locked": "edge",
        "edge_field": "edge",
        "edge_field_locked": "edge",
        "center": "center",
        "center_locked": "center",
        "on_axis": "center",
        "axis": "center",
        "dominant_aberration": "dominant_aberration",
        "dominant_aberration_locked": "dominant_aberration",
        "aberration": "dominant_aberration",
        "aberration_locked": "dominant_aberration",
        "spherical": "spherical",
        "spherical_locked": "spherical",
        "spherical_aberration": "spherical",
        "coma": "coma",
        "coma_locked": "coma",
        "astigmatism": "astigmatism",
        "astigmatism_locked": "astigmatism",
        "field_curvature": "field_curvature",
        "field_curvature_locked": "field_curvature",
        "wavefront": "wavefront",
        "wavefront_locked": "wavefront",
    }
    focus = focus_map.get(normalized, "balanced")
    return {
        "name": normalized if normalized else "local_locked_structure",
        "type": "local_locked_structure",
        "optimization_type": "local_locked_structure",
        "focus": focus,
        "phase_order": ["local"],
        "rationale": (
            "Fixed-structure production strategy: call only Zemax local optimization while preserving "
            "the starting lens count and surface structure."
        ),
    }


def _apply_optimization_focus_to_merit(
    merit_config: dict[str, Any],
    strategy: dict[str, Any],
) -> None:
    """Adjust real Zemax merit weights for a selected fixed-structure focus."""
    focus = str(strategy.get("focus") or "balanced").lower()
    default_image_quality = merit_config.setdefault("default_image_quality", {})
    operands = merit_config.setdefault("operands", {})
    if focus == "mtf":
        default_image_quality["criterion"] = "angular"
        default_image_quality["overall_weight"] = 1.6
        _scale_operand_weights(operands, {"MTFT": 2.0, "MTFS": 2.0, "EFFL": 1.2, "ISFN": 1.1})
    elif focus == "spot":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.7
        _scale_operand_weights(operands, {"RSCE": 2.0, "RWRE": 1.4})
    elif focus == "distortion":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.2
        _scale_operand_weights(operands, {"DIMX": 2.4, "FCUR": 1.6, "FCGS": 1.6, "FCGT": 1.6})
    elif focus == "chromatic":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.4
        _scale_operand_weights(operands, {"AXCL": 2.5, "LACL": 2.5, "MTFT": 1.2, "MTFS": 1.2})
    elif focus == "edge":
        default_image_quality["criterion"] = "angular"
        default_image_quality["overall_weight"] = 1.5
        _scale_operand_weights(operands, {"MTFT": 1.7, "MTFS": 1.7, "RSCE": 1.5, "RWRE": 1.3})
    elif focus == "center":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.35
        _scale_operand_weights(operands, {"RSCE": 1.7, "RWRE": 1.5, "SPHA": 1.3})
    elif focus == "dominant_aberration":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"RWRE": 1.7, "RSCE": 1.3})
    elif focus == "spherical":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"SPHA": 2.2, "RWRE": 1.5, "RSCE": 1.2})
    elif focus == "coma":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"COMA": 2.2, "MTFT": 1.3, "MTFS": 1.3, "RWRE": 1.2})
    elif focus == "astigmatism":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"ASTI": 2.2, "FCGS": 1.4, "FCGT": 1.4, "RWRE": 1.2})
    elif focus == "field_curvature":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.35
        _scale_operand_weights(operands, {"FCUR": 2.2, "FCGS": 1.8, "FCGT": 1.8})
    elif focus == "wavefront":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.6
        _scale_operand_weights(operands, {"RWRE": 2.2, "SPHA": 1.2, "COMA": 1.2, "ASTI": 1.2})
    else:
        default_image_quality["criterion"] = default_image_quality.get("criterion") or "spot"
        default_image_quality["overall_weight"] = default_image_quality.get("overall_weight") or 1.0


def _scale_operand_weights(
    operands: Any,
    multipliers: dict[str, float],
) -> None:
    if isinstance(operands, dict):
        iterable = operands.items()
    elif isinstance(operands, list):
        iterable = [(None, operand) for operand in operands]
    else:
        return
    for operand_key, operand in iterable:
        if not isinstance(operand, dict):
            continue
        operand_type = str(operand.get("type") or operand_key or "").upper()
        multiplier = multipliers.get(operand_type)
        if multiplier is None:
            continue
        operand["weight"] = float(operand.get("weight", 1.0)) * multiplier


def _normalized_field_coordinates(req: DesignRequirements) -> list[float]:
    fields = req.field_points or [0.0, 0.7 * (req.fov or 30.0) / 2.0, (req.fov or 30.0) / 2.0]
    absolute = [abs(float(value)) for value in fields]
    max_field = max(absolute) if absolute else 1.0
    if max_field <= 0:
        return [0.0]
    normalized = sorted({round(value / max_field, 6) for value in absolute})
    return normalized or [0.0]

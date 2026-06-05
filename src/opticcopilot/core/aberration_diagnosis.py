"""Real-analysis driven aberration diagnosis helpers.

The functions in this module only interpret data already returned by real
ZOS-API analyses.  They do not synthesize optical metrics; missing analysis
data is reported as insufficient evidence.
"""

from __future__ import annotations

import math
from typing import Any


ABERRATION_OPERANDS: dict[str, str] = {
    "spherical": "SPHA",
    "coma": "COMA",
    "astigmatism": "ASTI",
    "field_curvature": "FCUR",
    "distortion": "DIMX",
    "axial_color": "AXCL",
    "lateral_color": "LACL",
    "wavefront": "RWRE",
}

_SEIDEL_LABELS: dict[str, tuple[str, str, str]] = {
    "SPHA": ("spherical", "spherical aberration", "Balance lens bending, stop position, and asphere use."),
    "COMA": ("coma", "coma", "Check stop position and off-axis surface bending."),
    "ASTI": ("astigmatism", "astigmatism", "Rebalance field-dependent curvature and off-axis variables."),
    "FCUR": ("field_curvature", "field curvature", "Add field-curvature merit weight and inspect image surface position."),
    "DIST": ("distortion", "distortion", "Add distortion control and review wide-field lens group spacing."),
    "CLA": ("lateral_color", "lateral color", "Revisit glass pair and lateral color constraints."),
    "CTR": ("axial_color", "axial color", "Revisit glass pair and axial color constraints."),
}


def diagnose_aberrations(metrics: dict[str, Any]) -> dict[str, Any]:
    """Diagnose dominant aberrations from real analysis metrics.

    Returns a machine-readable payload with a status.  ``insufficient_real_data``
    means the caller should not pretend to know the dominant aberration.
    """
    seidel = _extract_seidel(metrics)
    zernike = _extract_zernike(metrics)
    full_field = _extract_payload(metrics.get("full_field_aberration"))
    wavefront = _extract_payload(metrics.get("wavefront"))

    dominant = _dominant_from_seidel(seidel)
    evidence: dict[str, Any] = {}
    if seidel:
        evidence["seidel"] = seidel
    if zernike:
        evidence["zernike"] = zernike
    if full_field:
        evidence["full_field_aberration"] = _compact_payload(full_field)
    if wavefront:
        evidence["wavefront"] = _compact_payload(wavefront)

    if zernike:
        zernike_issue = _zernike_wavefront_issue(zernike)
        if zernike_issue:
            dominant.append(zernike_issue)

    dominant.sort(key=lambda item: float(item.get("score", 0.0)), reverse=True)
    recommendations = [str(item["recommendation"]) for item in dominant[:3]]
    status = "ok" if dominant else "insufficient_real_data"
    missing = []
    if not seidel:
        missing.append("seidel")
    if not zernike:
        missing.append("zernike")
    if not full_field:
        missing.append("full_field_aberration")

    return {
        "status": status,
        "dominant": dominant[:5],
        "recommendations": recommendations,
        "evidence": evidence,
        "missing": missing,
    }


def aberration_to_operand(aberration: str) -> str | None:
    """Return the preferred MFE operand for a normalized aberration name."""
    return ABERRATION_OPERANDS.get(str(aberration or "").strip().lower())


def _dominant_from_seidel(seidel: dict[str, float]) -> list[dict[str, Any]]:
    total = sum(abs(value) for value in seidel.values() if math.isfinite(value))
    if total <= 0:
        return []
    rows: list[dict[str, Any]] = []
    for code, value in seidel.items():
        if not math.isfinite(value) or abs(value) <= 0:
            continue
        normalized, display_name, recommendation = _SEIDEL_LABELS.get(
            code.upper(), (code.lower(), code, "Review this aberration in Zemax.")
        )
        operand = ABERRATION_OPERANDS.get(normalized)
        share = abs(value) / total
        rows.append(
            {
                "type": normalized,
                "name": display_name,
                "source": "SeidelCoefficients",
                "value": value,
                "share": share,
                "score": abs(value),
                "operand": operand,
                "recommendation": recommendation,
            }
        )
    return rows


def _zernike_wavefront_issue(zernike: dict[str, Any]) -> dict[str, Any] | None:
    rms = _finite_float(zernike.get("rms_wavefront_waves"))
    if rms is None or rms <= 0:
        return None
    return {
        "type": "wavefront",
        "name": "wavefront aberration",
        "source": "ZernikeStandardCoefficients",
        "value": rms,
        "share": None,
        "score": rms,
        "operand": ABERRATION_OPERANDS["wavefront"],
        "recommendation": "Reduce RMS wavefront error and inspect dominant Zernike terms.",
    }


def _extract_seidel(metrics: dict[str, Any]) -> dict[str, float]:
    payload = _extract_payload(metrics.get("seidel") or metrics.get("seidel_coefficients"))
    candidates = [
        payload.get("parsed", {}).get("seidel") if isinstance(payload.get("parsed"), dict) else None,
        payload.get("seidel"),
        payload,
    ]
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        parsed: dict[str, float] = {}
        for key, value in candidate.items():
            code = str(key).upper()
            if code not in _SEIDEL_LABELS:
                continue
            number = _finite_float(value)
            if number is not None:
                parsed[code] = number
        if parsed:
            return parsed
    return {}


def _extract_zernike(metrics: dict[str, Any]) -> dict[str, Any]:
    payload = _extract_payload(metrics.get("zernike") or metrics.get("zernike_standard_coefficients"))
    if isinstance(payload.get("parsed"), dict) and isinstance(payload["parsed"].get("zernike"), dict):
        return dict(payload["parsed"]["zernike"])
    if isinstance(payload.get("zernike"), dict):
        return dict(payload["zernike"])
    return payload if payload else {}


def _extract_payload(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        try:
            value = value.model_dump(mode="json")
        except Exception:
            value = value.model_dump()
    if isinstance(value, dict):
        data = value.get("data")
        if isinstance(data, dict):
            merged = dict(data)
            for key in ("analysis_type", "system_name", "timestamp"):
                if key in value:
                    merged.setdefault(key, value[key])
            return merged
        return dict(value)
    return {}


def _compact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key in ("parsed", "series", "grids", "text", "analysis_type"):
        value = payload.get(key)
        if value in (None, "", [], {}):
            continue
        if key == "text":
            compact[key] = str(value)[:1000]
        elif isinstance(value, list):
            compact[key] = value[:5]
        else:
            compact[key] = value
    return compact


def _finite_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isfinite(number):
        return number
    return None

"""Real Zemax starting-point discovery and selection."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opticcopilot.core.requirements import DesignRequirements


_REPO_ROOT = Path(__file__).parents[3]
_LENS_CASES_DIR = _REPO_ROOT / "data" / "lens_cases"
_ZEMAX_INSTALL = Path(r"C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio")


@dataclass
class StartingPointCandidate:
    """A real Zemax lens file that can seed a design."""

    path: Path
    source: str
    lens_form: str
    name: str
    score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "source": self.source,
            "lens_form": self.lens_form,
            "name": self.name,
            "score": self.score,
            "metadata": self.metadata,
            "rationale": self.rationale,
        }


def select_starting_point(
    req: DesignRequirements,
    lens_form: str,
) -> tuple[StartingPointCandidate | None, list[StartingPointCandidate]]:
    """Select the best real Zemax starting point for the requested design."""
    requested_form = _normalize_form(lens_form or req.lens_type or "")
    if req.starting_point_path:
        candidate = _user_candidate(req.starting_point_path, requested_form)
        candidate.score = 10000.0
        candidate.rationale = "User-specified starting_point_path overrides library selection."
        return candidate, [candidate]

    candidates = discover_starting_points()
    scored: list[StartingPointCandidate] = []
    for candidate in candidates:
        score, rationale = _score(candidate, req, requested_form)
        if score <= 0:
            continue
        candidate.score = score
        candidate.rationale = rationale
        scored.append(candidate)

    scored.sort(key=lambda item: item.score, reverse=True)
    if not scored:
        return None, []
    return scored[0], scored


def discover_starting_points() -> list[StartingPointCandidate]:
    """Discover real .zmx/.zos starting points from built-ins and Zemax samples."""
    candidates: list[StartingPointCandidate] = []
    candidates.extend(_discover_builtin_cases())
    candidates.extend(_discover_zemax_samples())
    unique: dict[str, StartingPointCandidate] = {}
    for candidate in candidates:
        unique.setdefault(str(candidate.path).lower(), candidate)
    return list(unique.values())


def _discover_builtin_cases() -> list[StartingPointCandidate]:
    candidates: list[StartingPointCandidate] = []
    if not _LENS_CASES_DIR.exists():
        return candidates
    for case_dir in sorted(path for path in _LENS_CASES_DIR.iterdir() if path.is_dir()):
        system_path = case_dir / "system.zmx"
        case_path = case_dir / "case.json"
        if not system_path.exists() or not case_path.exists():
            continue
        try:
            metadata = json.loads(case_path.read_text(encoding="utf-8"))
        except Exception:
            metadata = {}
        form = _normalize_form(str(metadata.get("type") or case_dir.name))
        candidates.append(
            StartingPointCandidate(
                path=system_path.resolve(),
                source="builtin_lens_case",
                lens_form=form,
                name=str(metadata.get("name") or case_dir.name),
                metadata=metadata,
            )
        )
    return candidates


def _discover_zemax_samples() -> list[StartingPointCandidate]:
    candidates: list[StartingPointCandidate] = []
    for root in _sample_roots():
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in {".zmx", ".zos"}:
                continue
            lowered = str(path).lower()
            if "non-sequential" in lowered:
                continue
            form = _infer_form_from_path(path)
            if not form:
                continue
            candidates.append(
                StartingPointCandidate(
                    path=path.resolve(),
                    source="zemax_sample",
                    lens_form=form,
                    name=path.stem,
                    metadata={"sample_path": str(path)},
                )
            )
    return candidates


def _sample_roots() -> list[Path]:
    roots = [
        _ZEMAX_INSTALL / "ZemaxData" / "Samples",
        Path(os.environ.get("USERPROFILE", "")) / "Documents" / "Zemax" / "Samples",
    ]
    return [root for root in roots if str(root)]


def _user_candidate(path_text: str, requested_form: str) -> StartingPointCandidate:
    path = Path(path_text.strip().strip('"')).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"User-specified Zemax starting point does not exist: {path}")
    if path.suffix.lower() not in {".zmx", ".zos"}:
        raise ValueError(f"Starting point must be a Zemax .zmx or .zos file: {path}")
    form = _infer_form_from_path(path) or requested_form or "user_specified"
    return StartingPointCandidate(
        path=path.resolve(),
        source="user_specified",
        lens_form=form,
        name=path.stem,
        metadata={"user_specified": True},
    )


def _score(
    candidate: StartingPointCandidate,
    req: DesignRequirements,
    requested_form: str,
) -> tuple[float, str]:
    score = 0.0
    reasons: list[str] = []
    if requested_form and candidate.lens_form == requested_form:
        score += 120.0
        reasons.append(f"form match: {requested_form}")
    elif _forms_compatible(candidate.lens_form, requested_form):
        score += 80.0
        reasons.append(f"compatible form: {candidate.lens_form} for {requested_form}")
    else:
        return 0.0, "form mismatch"

    if candidate.source == "builtin_lens_case":
        score += 30.0
        reasons.append("built-in validated lens case")
    elif candidate.source == "zemax_sample":
        score += 15.0
        reasons.append("Zemax sample file")

    metadata = candidate.metadata
    if req.efl and metadata.get("focal_length"):
        score += _closeness_score(float(req.efl), float(metadata["focal_length"]), scale=80.0)
    if req.f_number and metadata.get("f_number"):
        score += _closeness_score(float(req.f_number), float(metadata["f_number"]), scale=10.0)
    if req.fov and metadata.get("fov"):
        score += _closeness_score(float(req.fov), float(metadata["fov"]), scale=20.0)

    name = candidate.path.name.lower()
    path_text = str(candidate.path).lower()
    request_text = req.raw_text.lower()
    if ("telescope" in request_text or "望远" in request_text or "望遠" in request_text) and "telescope" in path_text:
        score += 90.0
        reasons.append("telescope request matched telescope sample")
    if "objective" in request_text and "objectives" in path_text:
        score += 10.0
        reasons.append("objective request matched objectives sample folder")
    if requested_form == "cemented_doublet" and name == "doublet.zmx":
        score += 20.0
        reasons.append("canonical Zemax Doublet sample")
    if requested_form == "telephoto" and "tele" in name:
        score += 20.0
        reasons.append("telephoto-named sample")
    if requested_form == "cooke_triplet" and "cooke" in name:
        score += 20.0
        reasons.append("Cooke-named sample")

    return score, "; ".join(reasons)


def _closeness_score(requested: float, candidate: float, scale: float) -> float:
    if requested <= 0 or candidate <= 0:
        return 0.0
    relative_error = abs(requested - candidate) / max(requested, candidate)
    return max(0.0, scale * (1.0 - relative_error))


def _infer_form_from_path(path: Path) -> str:
    text = str(path).lower().replace("-", " ").replace("_", " ")
    if "inverse telephoto" in text or "inverted telephoto" in text:
        return "inverted_telephoto"
    if "double gauss" in text:
        return "double_gauss"
    if "cooke" in text or "triplet" in text:
        return "cooke_triplet"
    if "doublet" in text:
        return "cemented_doublet"
    if "telephoto" in text or "telescope" in text:
        return "telephoto"
    if "wide angle" in text:
        return "wide_angle"
    return ""


def _normalize_form(form: str) -> str:
    normalized = str(form or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "achromatic_doublet": "cemented_doublet",
        "doublet": "cemented_doublet",
        "cooke": "cooke_triplet",
        "triplet": "cooke_triplet",
        "wide-angle": "wide_angle",
        "wide_angle": "wide_angle",
        "double-gauss": "double_gauss",
    }
    return aliases.get(normalized, normalized)


def _forms_compatible(candidate_form: str, requested_form: str) -> bool:
    if not requested_form:
        return False
    compatible = {
        "cemented_doublet": {"doublet", "cemented_doublet"},
        "telephoto": {"telephoto", "cemented_doublet"},
        "wide_angle": {"wide_angle", "inverted_telephoto"},
        "inverted_telephoto": {"wide_angle", "inverted_telephoto"},
        "petzval": {"wide_angle", "inverted_telephoto", "double_gauss"},
    }
    return candidate_form in compatible.get(requested_form, set())

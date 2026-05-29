"""Requirements parser for optical design descriptions.

Converts natural language design descriptions (e.g. "Design a 12mm F1.8
wide-angle lens for 1/2.3 sensor, CRA < 25°") into structured Pydantic
models.  Pure regex + keyword parsing — no LLM dependency.
"""

from __future__ import annotations

import re
from typing import Pattern

from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Known constants
# ---------------------------------------------------------------------------

SENSOR_SIZES: set[str] = {
    "1/4",
    "1/3.6",
    "1/3.2",
    "1/3",
    "1/2.7",
    "1/2.5",
    "1/2.3",
    "1/1.8",
    "1/1.7",
    "1/1.2",
    '1"',
    '2/3"',
    '4/3"',
    "APS-C",
    "APS-H",
    "full frame",
    "35mm",
    "medium format",
}

WAVELENGTH_RANGES: dict[str, str] = {
    "visible":  "400-700nm",
    "nir":      "700-1400nm",
    "swir":     "1400-3000nm",
    "mwir":     "3000-5000nm",
    "lwir":     "8000-14000nm",
}

LENS_TYPE_KEYWORDS: dict[str, list[str]] = {
    "wide-angle":  ["wide angle", "wide-angle", "wideangle"],
    "telephoto":   ["telephoto", "tele-photo"],
    "triplet":     ["triplet"],
    "doublet":     ["doublet"],
    "tessar":      ["tessar"],
    "double-gauss":["double gauss", "double-gauss", "doublegauss"],
    "petzval":     ["petzval"],
    "telecentric": ["telecentric"],
    "zoom":        ["zoom"],
}


# ---------------------------------------------------------------------------
# Compiled regex patterns (compiled once at import time)
# ---------------------------------------------------------------------------

# Explicit "efl=Nmm" or "f=Nmm" or "focal length ... Nmm"
_RE_EFL_EXPLICIT: Pattern[str] = re.compile(
    r"(?:efl|focal[-\s]?length)\s*[=:]\s*(\d+\.?\d*)\s*mm",
    re.IGNORECASE,
)

# "f/N.N"  or "F/N.N"  — capture the number
_RE_F_NUMBER_SLASH: Pattern[str] = re.compile(
    r"[fF]\s*/\s*(\d+\.?\d*)"
)

# "FN.N" or "fN.N" — bare letter + number (e.g. "F4", "f2.8")
_RE_F_NUMBER_BARE: Pattern[str] = re.compile(
    r"[fF](\d+\.?\d*)\b"
)

# Generic "N.Nmm" occurrences — used for EFL when no explicit efl= given
_RE_MM_VALUE: Pattern[str] = re.compile(
    r"(\d+\.?\d*)\s*mm", re.IGNORECASE
)

# Field of view: "fov=N°" or "FOV N deg"
_RE_FOV: Pattern[str] = re.compile(
    r"[fF][oO][vV]\s*[=:<]?\s*(\d+\.?\d*)\s*°?", re.IGNORECASE
)

# Chief ray angle: "CRA < N°"
_RE_CRA: Pattern[str] = re.compile(
    r"[cC][rR][aA]\s*[<≤]\s*(\d+\.?\d*)"
)

# Total track length: "TTL < Nmm"
_RE_TTL: Pattern[str] = re.compile(
    r"[tT][tT][lL]\s*[<≤]\s*(\d+\.?\d*)\s*mm"
)

# Distortion: "distortion < N%"
_RE_DISTORTION: Pattern[str] = re.compile(
    r"[dD]istortion\s*[<≤]\s*(\d+\.?\d*)\s*%?"
)

# MTF target: "MTF > N" or "MTF > N @ ..."
_RE_MTF: Pattern[str] = re.compile(
    r"[mM][tT][fF]\s*[>≥]\s*(\d+\.?\d*)"
)

# Wavelength range: "400-700nm" or "visible" / "SWIR" / etc.
_RE_WAVELENGTH_NM: Pattern[str] = re.compile(
    r"(\d+-\d+\s*nm)", re.IGNORECASE
)

# Sensor size: match known sizes as whole tokens
# Build a sorted pattern (longest first so "full frame" beats "35mm")
_SENSOR_PATTERN: Pattern[str] = re.compile(
    r"(?:^|\b)("
    + "|".join(re.escape(s) for s in sorted(SENSOR_SIZES, key=len, reverse=True))
    + r")(?:$|\b)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Pydantic model
# ---------------------------------------------------------------------------

class DesignRequirements(BaseModel):
    """Structured optical design requirements extracted from natural language."""

    efl: float | None = None
    """Effective focal length in mm."""

    f_number: float | None = None
    """F-number (aperture)."""

    fov: float | None = None
    """Field of view in degrees."""

    sensor_size: str | None = None
    """Sensor size string, e.g. '1/2.3', 'APS-C', '35mm'."""

    cra_max: float | None = None
    """Maximum chief ray angle in degrees."""

    ttl_max: float | None = None
    """Maximum total track length in mm."""

    distortion_limit: float | None = None
    """Maximum acceptable distortion in percent."""

    mtf_target: float | None = None
    """Minimum MTF at the design frequency."""

    wavelength_range: str | None = None
    """Wavelength range, e.g. 'visible', '400-700nm'."""

    lens_type: str | None = None
    """Recognised lens family, e.g. 'wide-angle', 'telephoto', 'triplet'."""

    raw_text: str = ""
    """The original input description string."""


# ---------------------------------------------------------------------------
# Parsing engine
# ---------------------------------------------------------------------------

def parse_requirements(text: str) -> DesignRequirements:
    """Parse a free-text optical design description into structured requirements.

    >>> r = parse_requirements("Design a 12mm F1.8 wide-angle lens for 1/2.3 sensor, CRA < 25°")
    >>> r.efl
    12.0
    >>> r.f_number
    1.8
    >>> r.sensor_size
    '1/2.3'
    >>> r.cra_max
    25.0
    """
    efl: float | None = None
    f_number: float | None = None
    fov: float | None = None
    sensor_size: str | None = None
    cra_max: float | None = None
    ttl_max: float | None = None
    distortion_limit: float | None = None
    mtf_target: float | None = None
    wavelength_range: str | None = None
    lens_type: str | None = None

    # ── 1. F-number ────────────────────────────────────────────────────
    m = _RE_F_NUMBER_SLASH.search(text)
    if m:
        f_number = float(m.group(1))
    else:
        # bare "F4" — ensure it is NOT accidentally "F" before a focal
        # length, so we only match when the pattern isn't also a mm marker.
        m = _RE_F_NUMBER_BARE.search(text)
        if m:
            # Guard: "F50" may mean a 50mm lens, not F/50.
            # Accept only realistic f-numbers (≤ 22 for photo lenses,
            # ≤ 32 for specialty, hard cap at 64).
            val = float(m.group(1))
            if val <= 64:
                f_number = val

    # ── 2. EFL ─────────────────────────────────────────────────────────
    m = _RE_EFL_EXPLICIT.search(text)
    if m:
        efl = float(m.group(1))
    else:
        # Take the first "Nmm" that isn't behind TTL/length keywords
        # and isn't the f-number's mm suffix.
        all_mm = list(_RE_MM_VALUE.finditer(text))
        for match in all_mm:
            val = float(match.group(1))
            # Skip if this "mm" belongs to TTL / length specification
            before = text[max(0, match.start() - 30) : match.start()].lower()
            if any(kw in before for kw in ("ttl", "length", "thickness", "track")):
                continue
            efl = val
            break

    # ── 3. FOV ─────────────────────────────────────────────────────────
    m = _RE_FOV.search(text)
    if m:
        fov = float(m.group(1))

    # ── 4. CRA ─────────────────────────────────────────────────────────
    m = _RE_CRA.search(text)
    if m:
        cra_max = float(m.group(1))

    # ── 5. TTL ─────────────────────────────────────────────────────────
    m = _RE_TTL.search(text)
    if m:
        ttl_max = float(m.group(1))

    # ── 6. Distortion ──────────────────────────────────────────────────
    m = _RE_DISTORTION.search(text)
    if m:
        distortion_limit = float(m.group(1))

    # ── 7. MTF ─────────────────────────────────────────────────────────
    m = _RE_MTF.search(text)
    if m:
        mtf_target = float(m.group(1))

    # ── 8. Wavelength ──────────────────────────────────────────────────
    m = _RE_WAVELENGTH_NM.search(text)
    if m:
        wavelength_range = m.group(1).replace(" ", "").lower()
    else:
        low = text.lower()
        for key, wl_range in WAVELENGTH_RANGES.items():
            if key in low:
                wavelength_range = wl_range
                break

    # ── 9. Sensor size ─────────────────────────────────────────────────
    m = _SENSOR_PATTERN.search(text)
    if m:
        sensor_size = m.group(1)

    # ── 10. Lens type — keyword heuristics ─────────────────────────────
    low = text.lower()
    for family, keywords in LENS_TYPE_KEYWORDS.items():
        if any(kw in low for kw in keywords):
            lens_type = family
            break

    # ── 11. Keyword-based inference for missing fields ─────────────────
    if lens_type == "wide-angle" and fov is None:
        fov = 45.0  # reasonable default lower bound
    if lens_type == "telephoto" and efl is None:
        efl = 85.0

    return DesignRequirements(
        efl=efl,
        f_number=f_number,
        fov=fov,
        sensor_size=sensor_size,
        cra_max=cra_max,
        ttl_max=ttl_max,
        distortion_limit=distortion_limit,
        mtf_target=mtf_target,
        wavelength_range=wavelength_range,
        lens_type=lens_type,
        raw_text=text,
    )

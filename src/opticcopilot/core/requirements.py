"""Requirements parser for optical design descriptions.

Converts natural language design descriptions (e.g. "Design a 12mm F1.8
wide-angle lens for 1/2.3 sensor, CRA < 25°") into structured Pydantic
models.  Pure regex + keyword parsing — no LLM dependency.
"""

from __future__ import annotations

import re
import json
from typing import Pattern

from pydantic import BaseModel, Field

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
    "\u53ef\u89c1": "400-700nm",
    "\u53ef\u898b": "400-700nm",
    "nir":      "700-1400nm",
    "swir":     "1400-3000nm",
    "mwir":     "3000-5000nm",
    "lwir":     "8000-14000nm",
}

LENS_TYPE_KEYWORDS: dict[str, list[str]] = {
    "cemented_doublet": ["cemented doublet", "achromatic doublet", "\u53cc\u80f6\u5408", "\u96d9\u81a0\u5408", "\u80f6\u5408\u53cc", "\u81a0\u5408\u96d9"],
    "wide-angle":  ["wide angle", "wide-angle", "wideangle"],
    "telephoto":   ["telephoto", "tele-photo", "\u671b\u8fdc", "\u671b\u9060"],
    "triplet":     ["triplet"],
    "doublet":     ["doublet", "\u53cc\u7247", "\u96d9\u7247"],
    "tessar":      ["tessar"],
    "double-gauss":["double gauss", "double-gauss", "doublegauss"],
    "petzval":     ["petzval"],
    "telecentric": ["telecentric"],
    "zoom":        ["zoom", "\u53d8\u7126", "\u8b8a\u7126"],
    "microscope":  ["microscope", "microscope objective", "\u663e\u5fae", "\u986f\u5fae"],
    "relay":       ["relay lens", "relay", "endoscope relay"],
    "cassegrain":  ["cassegrain", "\u5361\u585e\u683c\u6797"],
    "newtonian":   ["newtonian", "\u725b\u987f", "\u725b\u9813"],
    "ritchey_chretien": ["ritchey", "chretien", "rc telescope"],
    "catadioptric": ["catadioptric", "schmidt", "maksutov", "\u6298\u53cd\u5c04"],
}

REFLECTIVE_KEYWORDS: tuple[str, ...] = (
    "reflective",
    "reflector",
    "mirror",
    "mirrored",
    "cassegrain",
    "newtonian",
    "ritchey",
    "chretien",
    "rc telescope",
    "schmidt",
    "maksutov",
    "catadioptric",
    "\u53cd\u5c04\u5f0f",
    "\u53cd\u5c04\u955c",
    "\u53cd\u5c04\u93e1",
    "\u6298\u53cd\u5c04",
    "\u5361\u585e\u683c\u6797",
    "\u725b\u987f",
    "\u725b\u9813",
)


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

_RE_F_NUMBER_WORD: Pattern[str] = re.compile(
    r"[fF]\s*(?:number|no\.?|#|\u6570|\u865f|\u53f7)\s*[:=\uff1a]?\s*(\d+\.?\d*)",
    re.IGNORECASE,
)

# "FN.N" or "fN.N" — bare letter + number (e.g. "F4", "f2.8")
_RE_F_NUMBER_BARE: Pattern[str] = re.compile(
    r"[fF](\d+\.?\d*)\b"
)

# Generic "N.Nmm" occurrences — used for EFL when no explicit efl= given
_RE_MM_VALUE: Pattern[str] = re.compile(
    r"(\d+\.?\d*)\s*mm", re.IGNORECASE
)

_RE_MAGNIFICATION: Pattern[str] = re.compile(
    r"(?:\u5782\u8f74\u653e\u5927\u7387|\u653e\u5927\u7387|\u500d\u7387|"
    r"transverse\s*magnification|magnification)"
    r"\s*(?:\u4e3a|=|:|\uff1a)?\s*([-+]?\d+\.?\d*)\s*[xX\u00d7]?",
    re.IGNORECASE,
)

_RE_CONJUGATE_DISTANCE: Pattern[str] = re.compile(
    r"(?:\u5171\u8f6d\u8ddd\u79bb|total\s*conjugate|conjugate\s*distance)"
    r"\s*(?:\u4e3a|=|:|\uff1a)?\s*(\d+\.?\d*)\s*mm",
    re.IGNORECASE,
)

_RE_OBJECT_HEIGHT: Pattern[str] = re.compile(
    r"(?:\u7269\u9ad8|object\s*height|object\s*field\s*height)"
    r"\s*(?:\u4e3a|=|:|\uff1a)?\s*(\d+\.?\d*)\s*mm",
    re.IGNORECASE,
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

_RE_FOV_TEXT: Pattern[str] = re.compile(
    r"(?:[fF][oO][vV]|\u89c6\u573a|\u8996\u5834|field\s*of\s*view)\s*[=:<\uff1a]?\s*(\d+\.?\d*)\s*(?:deg|degree|degrees|\u00b0|\u5ea6)?",
    re.IGNORECASE,
)

_RE_FOV_VALUE_FIRST: Pattern[str] = re.compile(
    r"(\d+\.?\d*)\s*(?:deg|degree|degrees|\u00b0|\u5ea6)\s*"
    r"(?:[fF][oO][vV]|\u89c6\u573a|\u8996\u5834|field\s*of\s*view)",
    re.IGNORECASE,
)

_RE_WAVELENGTH_VALUES: Pattern[str] = re.compile(
    r"(\d+\.?\d*)\s*(?:nm|\u7eb3\u7c73|\u5948\u7c73|um|\u00b5m|\u03bcm)",
    re.IGNORECASE,
)

_RE_FIELD_VALUES: Pattern[str] = re.compile(
    r"(?:\u89c6\u573a|\u8996\u5834|fields?|field\s*points?)\s*[=:<\uff1a]?\s*([0-9.,;，、\s]+)\s*(?:deg|degree|degrees|\u00b0|\u5ea6)",
    re.IGNORECASE,
)

# Override the legacy field parser here because some older generated copies of
# the regex contained mojibake in the separator class.
_RE_FIELD_VALUES = re.compile(
    r"(?:\u89c6\u573a|\u8996\u5834|field\s*points?|fields?)"
    r"\s*[=:<\uff1a]?\s*([0-9.,;\uff0c\u3001\s]+)"
    r"\s*(?:deg|degree|degrees|\u00b0|\u5ea6)?",
    re.IGNORECASE,
)

_RE_STARTING_POINT_PATH: Pattern[str] = re.compile(
    r"(?:starting[_\s-]?point(?:[_\s-]?path)?|start(?:ing)?[_\s-]?file)"
    r"\s*[=:\uff1a]\s*(\"[^\"]+\"|'[^']+'|[^,;\n]+)",
    re.IGNORECASE,
)

_RE_BARE_ZEMAX_PATH: Pattern[str] = re.compile(
    r"([A-Za-z][:\uff1a][\\/][^\r\n\"'\u201c\u201d\u2018\u2019<>|?*]*?\.(?:zmx|zos))",
    re.IGNORECASE,
)

_RE_OBJECT_NA: Pattern[str] = re.compile(
    r"(?:object(?:ive)?[_\s-]?na|object\s*space\s*na|NA|numerical\s*aperture|"
    r"\u6570\u503c\u5b54\u5f84|\u6578\u503c\u5b54\u5f91)"
    r"\s*[=:]?\s*(\d*\.?\d+)",
    re.IGNORECASE,
)

_RE_OBJECT_CONE_ANGLE: Pattern[str] = re.compile(
    r"(?:object\s*cone\s*angle|object[_\s-]?cone[_\s-]?angle)"
    r"\s*[=:]?\s*(\d+\.?\d*)\s*(?:deg|degree|degrees|\u00b0|\u5ea6)?",
    re.IGNORECASE,
)

_RE_WORKING_F_NUMBER: Pattern[str] = re.compile(
    r"(?:working\s*f(?:/?#|number|num)?|paraxial\s*working\s*f(?:/?#|number|num)?|"
    r"\u5de5\u4f5c\s*[fF]\s*(?:/?#|number|num|\u6570)?)"
    r"\s*(?:\u8bbe\u4e3a|\u8a2d\u70ba|\u4e3a|\u70ba|=|:|\uff1a)?\s*(\d+\.?\d*)",
    re.IGNORECASE,
)

_RE_OBJECT_HEIGHT_FIELD_VALUES: Pattern[str] = re.compile(
    r"(?:\u8bbe\u7f6e|\u8a2d\u7f6e|set)\s*([0-9.,;\uff0c\u3001\s]+)\s*mm"
    r"(?:[^\n,;\uff0c\u3002]{0,16})?"
    r"(?:\u7269\u65b9\u89c6\u573a\u70b9|\u7269\u65b9\u8996\u5834\u9ede|object\s*height)",
    re.IGNORECASE,
)

_RE_ZOOM_RANGE: Pattern[str] = re.compile(
    r"\b(\d+\.?\d*)\s*[-\u2013\u2014]\s*(\d+\.?\d*)\s*mm\b",
    re.IGNORECASE,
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

    object_na: float | None = None
    """Finite-conjugate object-space numerical aperture."""

    object_cone_angle: float | None = None
    """Finite-conjugate object cone angle in degrees."""

    working_f_number: float | None = None
    """Finite-conjugate paraxial working F-number."""

    conjugate: str | None = None
    """Conjugate mode, e.g. infinite or finite."""

    magnification: float | None = None
    """Finite-conjugate transverse magnification magnitude."""

    conjugate_distance: float | None = None
    """Finite-conjugate object-to-image distance in mm."""

    object_height: float | None = None
    """Maximum object height field in mm for finite-conjugate systems."""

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

    wavelengths: list[float] = Field(default_factory=list)
    """Explicit design wavelengths in micrometers."""

    field_points: list[float] = Field(default_factory=list)
    """Explicit Y field angles in degrees."""

    assumptions: list[str] = Field(default_factory=list)
    """Assumptions introduced by the system when the user omits a required value."""

    fallback_warnings: list[str] = Field(default_factory=list)
    """Visible warnings when AI extraction degrades to rules or validation fixes."""

    lens_type: str | None = None
    """Recognised lens family, e.g. 'wide-angle', 'telephoto', 'triplet'."""

    starting_point_path: str | None = None
    """Optional user-specified real Zemax .zmx/.zos starting point path."""

    requested_capabilities: list[str] = Field(default_factory=list)
    """Special capabilities requested by the user, e.g. zoom or reflective."""

    capability_subtype: str | None = None
    """Requested subtype for a special capability, e.g. cassegrain."""

    allow_aspheres: bool | None = None
    """Whether aspheric surfaces are permitted. None = not specified (default: do not auto-add)."""

    max_asphere_surfaces: int | None = None
    """Maximum number of aspheric surfaces allowed. None = not specified."""

    manufacturing_constraints: dict[str, float] = Field(default_factory=dict)
    """User-specified manufacturing constraints, e.g. min_edge_thickness_mm, max_center_thickness_mm."""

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
    object_na: float | None = None
    object_cone_angle: float | None = None
    working_f_number: float | None = None
    conjugate: str | None = None
    magnification: float | None = None
    conjugate_distance: float | None = None
    object_height: float | None = None
    fov: float | None = None
    sensor_size: str | None = None
    cra_max: float | None = None
    ttl_max: float | None = None
    distortion_limit: float | None = None
    mtf_target: float | None = None
    wavelength_range: str | None = None
    wavelengths: list[float] = []
    field_points: list[float] = []
    assumptions: list[str] = []
    fallback_warnings: list[str] = []
    lens_type: str | None = None
    starting_point_path: str | None = None
    requested_capabilities: list[str] = []
    capability_subtype: str | None = None

    # ── 1. F-number ────────────────────────────────────────────────────
    m = _RE_F_NUMBER_SLASH.search(text) or _RE_F_NUMBER_WORD.search(text)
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

    m = _RE_OBJECT_NA.search(text)
    if m:
        object_na = float(m.group(1))
        conjugate = "finite"

    m = _RE_OBJECT_CONE_ANGLE.search(text)
    if m:
        object_cone_angle = float(m.group(1))
        conjugate = "finite"

    m = _RE_WORKING_F_NUMBER.search(text)
    if m:
        working_f_number = float(m.group(1))
        if f_number is None:
            f_number = working_f_number
        conjugate = "finite"

    m = _RE_MAGNIFICATION.search(text)
    if m:
        magnification = abs(float(m.group(1)))
        conjugate = "finite"

    m = _RE_CONJUGATE_DISTANCE.search(text)
    if m:
        conjugate_distance = float(m.group(1))
        conjugate = "finite"

    m = _RE_OBJECT_HEIGHT.search(text)
    if m:
        object_height = float(m.group(1))
        conjugate = "finite"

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
            if any(
                kw in before
                for kw in (
                    "ttl",
                    "length",
                    "thickness",
                    "track",
                    "conjugate",
                    "object height",
                    "object field height",
                    "\u5171\u8f6d",
                    "\u7269\u9ad8",
                )
            ):
                continue
            efl = val
            break

    # ── 3. FOV ─────────────────────────────────────────────────────────
    m = _RE_FOV_TEXT.search(text) or _RE_FOV_VALUE_FIRST.search(text) or _RE_FOV.search(text)
    if m:
        fov = float(m.group(1))
    field_match = _RE_FIELD_VALUES.search(text)
    if field_match:
        values = re.findall(r"\d+\.?\d*", field_match.group(1))
        field_points = [float(v) for v in values]
        if field_points:
            fov = max(field_points) * 2.0
    object_field_match = _RE_OBJECT_HEIGHT_FIELD_VALUES.search(text)
    if object_field_match:
        values = re.findall(r"\d+\.?\d*", object_field_match.group(1))
        parsed_object_fields = [float(v) for v in values]
        if parsed_object_fields:
            field_points = parsed_object_fields
            object_height = max(parsed_object_fields)
            conjugate = "finite"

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
    for match in _RE_WAVELENGTH_VALUES.finditer(text):
        value = float(match.group(1))
        unit_text = match.group(0).lower()
        wavelengths.append(value / 1000.0 if "nm" in unit_text or "\u7c73" in unit_text else value)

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
    if lens_type == "zoom" or _RE_ZOOM_RANGE.search(text):
        requested_capabilities.append("zoom")
        capability_subtype = "zoom"
        lens_type = lens_type or "zoom"
    if any(keyword in low for keyword in REFLECTIVE_KEYWORDS):
        requested_capabilities.append("reflective")
        capability_subtype = _infer_reflective_subtype(low)
        if capability_subtype and lens_type is None:
            lens_type = capability_subtype
    if any(keyword in low for keyword in ("microscope", "objective lens", "relay lens", "endoscope")):
        conjugate = "finite"

    if efl is None and magnification and conjugate_distance:
        # First-order finite-conjugate estimate:
        # |m| = image distance / object distance, L = s + s',
        # f = s*s' / L = L*|m|/(1+|m|)^2.
        efl = conjugate_distance * magnification / ((1.0 + magnification) ** 2)
        assumptions.append(
            "Derived finite-conjugate EFL from transverse magnification and total conjugate distance."
        )

    starting_point_path = _extract_starting_point_path(text)

    # ── 10b. Asphere / manufacturing parsing ──────────────────────────
    allow_aspheres: bool | None = None
    max_asphere_surfaces: int | None = None
    manufacturing_constraints: dict[str, float] = {}
    if re.search(r"(?:不[允许用]|禁止|no|without|spherical[- ]only|全球面)\s*(?:非球面|aspher)", low):
        allow_aspheres = False
    elif re.search(r"(?:允许|使用|加|add|allow|with|用)\s*(?:非球面|aspher)", low):
        allow_aspheres = True
    m_asphere_count = re.search(r"(?:最多|max(?:imum)?)\s*(\d+)\s*(?:片|面|个|surfaces?)?\s*(?:非球面|aspher)", low)
    if m_asphere_count:
        max_asphere_surfaces = int(m_asphere_count.group(1))
        allow_aspheres = True
    for pattern, key in (
        (r"(?:最小|min(?:imum)?)\s*(?:边缘|edge)\s*(?:厚度|thickness)[^\d]*(\d+\.?\d*)", "min_edge_thickness_mm"),
        (r"(?:最大|max(?:imum)?)\s*(?:中心|center)\s*(?:厚度|thickness)[^\d]*(\d+\.?\d*)", "max_center_thickness_mm"),
        (r"(?:最小|min(?:imum)?)\s*(?:中心|center)\s*(?:厚度|thickness)[^\d]*(\d+\.?\d*)", "min_center_thickness_mm"),
        (r"(?:最小|min(?:imum)?)\s*(?:空气|air)\s*(?:间隙|gap)[^\d]*(\d+\.?\d*)", "min_air_gap_mm"),
    ):
        mc = re.search(pattern, low)
        if mc:
            manufacturing_constraints[key] = float(mc.group(1))

    # ── 11. Keyword-based inference for missing fields ─────────────────
    if lens_type == "wide-angle" and fov is None:
        fov = 45.0  # reasonable default lower bound
    if lens_type in ("telephoto", "cemented_doublet") and efl is None:
        assumptions.append(
            "EFL is required before Zemax design can continue; no focal length was specified."
        )

    return DesignRequirements(
        efl=efl,
        f_number=f_number,
        object_na=object_na,
        object_cone_angle=object_cone_angle,
        working_f_number=working_f_number,
        conjugate=conjugate,
        magnification=magnification,
        conjugate_distance=conjugate_distance,
        object_height=object_height,
        fov=fov,
        sensor_size=sensor_size,
        cra_max=cra_max,
        ttl_max=ttl_max,
        distortion_limit=distortion_limit,
        mtf_target=mtf_target,
        wavelength_range=wavelength_range,
        wavelengths=wavelengths,
        field_points=field_points,
        assumptions=assumptions,
        fallback_warnings=fallback_warnings,
        lens_type=lens_type,
        starting_point_path=starting_point_path,
        requested_capabilities=sorted(set(requested_capabilities)),
        capability_subtype=capability_subtype,
        allow_aspheres=allow_aspheres,
        max_asphere_surfaces=max_asphere_surfaces,
        manufacturing_constraints=manufacturing_constraints,
        raw_text=text,
    )


def parse_requirements_ai_first(text: str, llm_client: object | None = None) -> DesignRequirements:
    """Extract design requirements with the LLM first, then validate with rules.

    The LLM handles semantic interpretation; the regex parser supplies unit
    normalization, validation, and a truthful fallback when the model is
    unavailable or returns invalid JSON.
    """
    rule_result = parse_requirements(text)
    try:
        if llm_client is None:
            from opticcopilot.core.llm import get_llm_client

            llm_client = get_llm_client()

        schema_keys = list(DesignRequirements.model_fields.keys())
        schema_json = json.dumps(
            DesignRequirements.model_json_schema(),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "Extract optical design requirements from the user text. "
                    "Return exactly one JSON object conforming to the provided "
                    "DesignRequirements JSON Schema. Use null for unspecified "
                    "scalar values, [] for unspecified arrays, wavelengths in "
                    "micrometers, field_points as Y field angles in degrees, "
                    "do not invent source file data, and include any "
                    "assumptions you introduce. mtf_target must be one float "
                    "between 0 and 1; if the user gives per-field MTF targets, "
                    "use the lowest numeric threshold as the scalar mtf_target "
                    "and describe the per-field detail in assumptions."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Allowed keys: {schema_keys}\n"
                    f"DesignRequirements JSON Schema: {schema_json}\n"
                    f"User text: {text}"
                ),
            },
        ]
        parse_errors: list[str] = []
        parsed: dict = {}
        content = ""
        for attempt in range(2):
            active_messages = messages
            if attempt == 1:
                active_messages = [
                    {
                        "role": "system",
                        "content": (
                            "Repair the previous optical requirement extraction. "
                            "Return one strict JSON object only, conforming to "
                            "the DesignRequirements JSON Schema. Do not include "
                            "prose or markdown. Do not include keys outside the "
                            "schema. mtf_target must be a scalar float, not an object."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Allowed keys: {schema_keys}\n"
                            f"DesignRequirements JSON Schema: {schema_json}\n"
                            f"Original user text: {text}\n"
                            f"Previous invalid response: {content}\n"
                            f"Previous parse errors: {parse_errors}"
                        ),
                    },
                ]
            response = llm_client.complete(messages=active_messages)
            content = response.get("content", "") if isinstance(response, dict) else ""
            try:
                parsed = _parse_json_object(content)
            except Exception as exc:
                parse_errors.append(str(exc))
                parsed = {}
            if parsed:
                try:
                    return _merge_llm_requirement_result(rule_result, parsed, text)
                except Exception as exc:
                    parse_errors.append(f"schema validation failed: {exc}")
                    parsed = {}
        raise ValueError(
            "LLM did not return a valid DesignRequirements JSON object after "
            f"repair attempt: {parse_errors}"
        )
    except Exception as exc:
        rule_result.fallback_warnings.append(
            f"ERROR: AI requirement extraction failed; using rule-based parsed values only after confirmation. Detail: {exc}"
        )
        return rule_result


def _merge_llm_requirement_result(
    rule_result: DesignRequirements,
    parsed: dict,
    text: str,
) -> DesignRequirements:
    clean = {
        key: value
        for key, value in parsed.items()
        if key in DesignRequirements.model_fields and value not in (None, "", [])
    }
    clean.pop("raw_text", None)
    clean.pop("fallback_warnings", None)
    clean = _normalize_llm_requirement_values(clean)
    if isinstance(clean.get("assumptions"), str):
        clean["assumptions"] = [clean["assumptions"]]
    if clean.get("starting_point_path") and not _valid_real_starting_point_path(
        str(clean["starting_point_path"])
    ):
        clean.pop("starting_point_path", None)
    clean["raw_text"] = text
    merged = DesignRequirements.model_validate(rule_result.model_dump() | clean)

    # Rule extraction is authoritative for exact numeric quantities that
    # appear explicitly in the text; this prevents LLM unit drift.
    for field_name in (
        "efl",
        "f_number",
        "object_na",
        "object_cone_angle",
        "working_f_number",
        "magnification",
        "conjugate_distance",
        "object_height",
        "conjugate",
        "fov",
        "wavelength_range",
        "lens_type",
        "capability_subtype",
    ):
        value = getattr(rule_result, field_name)
        if value is not None:
            setattr(merged, field_name, value)
    if rule_result.wavelengths:
        merged.wavelengths = rule_result.wavelengths
    if rule_result.field_points:
        merged.field_points = rule_result.field_points
    if rule_result.requested_capabilities:
        merged.requested_capabilities = rule_result.requested_capabilities
    if rule_result.manufacturing_constraints:
        merged.manufacturing_constraints = rule_result.manufacturing_constraints
    if rule_result.assumptions and not merged.assumptions:
        merged.assumptions = rule_result.assumptions
    return merged


def _normalize_llm_requirement_values(data: dict) -> dict:
    """Normalize common LLM unit variants before Pydantic validation."""
    normalized = dict(data)
    if "wavelength_range" in normalized and not isinstance(
        normalized["wavelength_range"], str
    ):
        normalized.pop("wavelength_range", None)

    wavelengths = normalized.get("wavelengths")
    if isinstance(wavelengths, list):
        converted: list[float] = []
        for item in wavelengths:
            value = _parse_wavelength_micrometers(item)
            if value is not None:
                converted.append(value)
        normalized["wavelengths"] = converted

    field_points = normalized.get("field_points")
    if isinstance(field_points, list):
        converted_fields: list[float] = []
        for item in field_points:
            try:
                converted_fields.append(float(item))
            except (TypeError, ValueError):
                if isinstance(item, str):
                    match = re.search(r"\d+\.?\d*", item)
                    if match:
                        converted_fields.append(float(match.group(0)))
        normalized["field_points"] = converted_fields

    fov_value = normalized.get("fov")
    if isinstance(fov_value, list):
        converted_fields = []
        for item in fov_value:
            try:
                converted_fields.append(float(item))
            except (TypeError, ValueError):
                if isinstance(item, str):
                    match = re.search(r"\d+\.?\d*", item)
                    if match:
                        converted_fields.append(float(match.group(0)))
        if converted_fields:
            normalized.setdefault("field_points", converted_fields)
            normalized["fov"] = max(converted_fields) * 2.0
        else:
            normalized.pop("fov", None)

    if "mtf_target" in normalized:
        mtf_target = _coerce_mtf_target(normalized.get("mtf_target"))
        if mtf_target is None:
            normalized.pop("mtf_target", None)
        else:
            normalized["mtf_target"] = mtf_target

    for key in ("efl", "f_number", "fov", "cra_max", "ttl_max", "distortion_limit", "mtf_target"):
        if key in normalized and isinstance(normalized[key], str):
            match = re.search(r"\d+\.?\d*", normalized[key])
            if match:
                normalized[key] = float(match.group(0))

    return normalized


def _coerce_mtf_target(value: object) -> float | None:
    """Convert common LLM MTF target shapes to the scalar target this version supports."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if 0.0 <= numeric <= 1.0 else None
    if isinstance(value, str):
        numbers = _extract_unit_interval_numbers(value)
        return min(numbers) if numbers else None
    if isinstance(value, list):
        numbers: list[float] = []
        for item in value:
            coerced = _coerce_mtf_target(item)
            if coerced is not None:
                numbers.append(coerced)
        return min(numbers) if numbers else None
    if isinstance(value, dict):
        numbers = []
        for item in value.values():
            coerced = _coerce_mtf_target(item)
            if coerced is not None:
                numbers.append(coerced)
        return min(numbers) if numbers else None
    return None


def _extract_unit_interval_numbers(text: str) -> list[float]:
    values: list[float] = []
    for match in re.finditer(r"\d+(?:\.\d+)?", text):
        value = float(match.group(0))
        if 0.0 <= value <= 1.0:
            values.append(value)
    return values


def _infer_reflective_subtype(text_lower: str) -> str:
    if "cassegrain" in text_lower or "\u5361\u585e\u683c\u6797" in text_lower:
        return "cassegrain"
    if "newtonian" in text_lower or "\u725b\u987f" in text_lower or "\u725b\u9813" in text_lower:
        return "newtonian"
    if "ritchey" in text_lower or "chretien" in text_lower or "rc telescope" in text_lower:
        return "ritchey_chretien"
    if (
        "schmidt" in text_lower
        or "maksutov" in text_lower
        or "catadioptric" in text_lower
        or "\u6298\u53cd\u5c04" in text_lower
    ):
        return "catadioptric"
    return "reflective"


def _extract_starting_point_path(text: str) -> str | None:
    explicit = _RE_STARTING_POINT_PATH.search(text)
    if explicit:
        return _normalize_zemax_path_text(explicit.group(1))
    bare = _RE_BARE_ZEMAX_PATH.search(text)
    if bare:
        return _normalize_zemax_path_text(bare.group(1))
    return None


def _normalize_zemax_path_text(path_text: str) -> str:
    return (
        path_text.strip()
        .strip("\"'\u201c\u201d\u2018\u2019")
        .replace("\uff1a", ":")
        .strip()
    )


def _valid_real_starting_point_path(path_text: str) -> bool:
    """Accept only explicit real Zemax files as AI-extracted starting points."""
    from pathlib import Path

    try:
        path = Path(_normalize_zemax_path_text(path_text)).expanduser()
    except Exception:
        return False
    return path.exists() and path.suffix.lower() in {".zmx", ".zos"}


def _parse_wavelength_micrometers(value: object) -> float | None:
    """Convert LLM wavelength values to micrometers."""
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric / 1000.0 if numeric > 10 else numeric
    if not isinstance(value, str):
        return None
    match = re.search(r"(\d+\.?\d*)\s*(nm|um|µm|μm)?", value, re.IGNORECASE)
    if not match:
        return None
    numeric = float(match.group(1))
    unit = (match.group(2) or "").lower()
    if unit == "nm" or numeric > 10:
        return numeric / 1000.0
    return numeric


def _parse_json_object(content: str) -> dict:
    stripped = content.strip()
    if not stripped:
        return {}
    if "```" in stripped:
        parts = stripped.split("```")
        for part in parts:
            candidate = part.strip()
            if candidate.startswith("json"):
                candidate = candidate[4:].strip()
            if candidate.startswith("{"):
                stripped = candidate
                break
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        stripped = stripped[start : end + 1]
    data = json.loads(stripped)
    return data if isinstance(data, dict) else {}

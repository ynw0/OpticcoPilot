"""Zemax AGF glass catalog parser."""

from __future__ import annotations

import os
import glob
from pathlib import Path
from typing import List, Dict, Optional
from dataclasses import dataclass, field


@dataclass
class GlassInfo:
    """Single glass entry from a catalog."""

    name: str
    n_d: float  # refractive index at d-line (587.6 nm)
    v_d: float  # Abbe number (dispersion)
    catalog: str
    comment: str = ""


@dataclass
class CatalogInfo:
    """One AGF catalog file with its glass list."""

    name: str  # e.g. "SCHOTT" (filename without .agf)
    filename: str  # e.g. "SCHOTT.AGF"
    comment: str = ""
    glass_count: int = 0
    glasses: List[GlassInfo] = field(default_factory=list)


# ----------------------------------------------------------------------
# Internal cache (module-level so it persists across calls)
# ----------------------------------------------------------------------
_cache: Dict[str, CatalogInfo] = {}
_catalogs_list_cache: Optional[List[CatalogInfo]] = None


# ----------------------------------------------------------------------
# Directory resolution
# ----------------------------------------------------------------------

def get_glasscat_dir() -> str:
    """Find Zemax Glasscat directory.

    Checks (in order):
    1. OPTICCOPILOT_ZEMAX__INSTALLATION_PATH env → ZemaxData/Glasscat
    2. %USERPROFILE%/Documents/Zemax/Glasscat
    3. C:/Program Files/ANSYS Inc/v242/Zemax OpticStudio/ZemaxData/Glasscat
    """
    candidates = []

    # 1. Environment variable
    env_path = os.environ.get("OPTICCOPILOT_ZEMAX__INSTALLATION_PATH")
    if env_path:
        candidates.append(os.path.join(env_path, "ZemaxData", "Glasscat"))

    # 2. User documents fallback
    documents = os.path.expanduser("~/Documents/Zemax/Glasscat")
    candidates.append(documents)

    # 3. Default OpticStudio install
    candidates.append(
        r"C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\ZemaxData\Glasscat"
    )

    for candidate in candidates:
        if os.path.isdir(candidate):
            return candidate

    # Return the default even if it doesn't exist (caller can handle missing dir)
    return candidates[-1]


# ----------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------

def parse_agf(filepath: str) -> CatalogInfo:
    """Parse a single AGF file.

    AGF format — each line starts with a 2-letter code:
    - ``CC <text>``        — catalog-level comment (header)
    - ``GC <text>``        — glass comment (before a glass block)
    - ``NM <name> <disp> <code> <n_d> <v_d> <exclude> <status>`` — glass definition
    """
    catalog_name = Path(filepath).stem.upper()  # filename without extension
    catalog = CatalogInfo(name=catalog_name, filename=Path(filepath).name)

    with open(filepath, "r", encoding="latin-1", errors="replace") as fh:
        for line in fh:
            line = line.rstrip()
            if not line:
                continue

            parts = line.split()
            if not parts:
                continue

            code = parts[0].upper()

            if code == "CC":
                # Catalog comment — accumulate as the catalog-level comment
                comment_text = " ".join(parts[1:])
                if catalog.comment:
                    catalog.comment += " " + comment_text
                else:
                    catalog.comment = comment_text

            elif code == "GC":
                # Glass comment — attaches to next NM line
                catalog.comment = " ".join(parts[1:])  # reuse comment field for GC too

            elif code == "NM":
                # Glass definition line
                # Format: NM <name> <dispersion> <code> <n_d> <v_d> <exclude> <status>
                if len(parts) < 6:
                    continue
                try:
                    glass_name = parts[1]
                    n_d = float(parts[4])  # index 4 = n_d
                    v_d = float(parts[5])  # index 5 = v_d
                except (ValueError, IndexError):
                    continue

                glass = GlassInfo(
                    name=glass_name,
                    n_d=n_d,
                    v_d=v_d,
                    catalog=catalog_name,
                    comment=catalog.comment,
                )
                catalog.glasses.append(glass)

    catalog.glass_count = len(catalog.glasses)
    return catalog


# ----------------------------------------------------------------------
# Public API
# ----------------------------------------------------------------------

def list_catalogs(glasscat_dir: Optional[str] = None) -> List[CatalogInfo]:
    """List all available glass catalogs (names + counts only, no full glass data)."""
    global _catalogs_list_cache

    if _catalogs_list_cache is not None:
        return _catalogs_list_cache

    cat_dir = glasscat_dir or get_glasscat_dir()

    # Find all .agf files (case-insensitive)
    if not os.path.isdir(cat_dir):
        _catalogs_list_cache = []
        return _catalogs_list_cache

    pattern = os.path.join(cat_dir, "*.agf")
    files: List[str] = []
    for f in glob.glob(pattern):
        files.append(f)
    # glob is case-insensitive on Windows but let's be explicit
    for f in glob.glob(os.path.join(cat_dir, "*.AGF")):
        if f not in files:
            files.append(f)

    catalogs: List[CatalogInfo] = []
    for filepath in sorted(files, key=lambda f: os.path.basename(f).lower()):
        # Lightweight parse — only need name + filename + glass_count
        fname = os.path.basename(filepath)
        catalog_name = Path(fname).stem.upper()
        # Count NM lines without full parsing
        count = 0
        try:
            with open(filepath, "r", encoding="latin-1", errors="replace") as fh:
                for line in fh:
                    if line.startswith("NM ") or line.startswith("nm "):
                        count += 1
        except OSError:
            continue

        catalogs.append(CatalogInfo(name=catalog_name, filename=fname, glass_count=count))

    _catalogs_list_cache = catalogs
    return catalogs


def get_catalog(catalog_name: str, glasscat_dir: Optional[str] = None) -> Optional[CatalogInfo]:
    """Get a specific catalog with full glass list."""
    global _cache

    # Check cache first
    if catalog_name.upper() in _cache:
        return _cache[catalog_name.upper()]

    cat_dir = glasscat_dir or get_glasscat_dir()
    pattern = os.path.join(cat_dir, f"{catalog_name}.agf")

    # Try exact case first, then case-insensitive
    candidates = [pattern]
    if not os.path.exists(pattern):
        # Search all agf files for matching name
        agf_files = glob.glob(os.path.join(cat_dir, "*.agf")) + glob.glob(os.path.join(cat_dir, "*.AGF"))
        for f in agf_files:
            if Path(f).stem.upper() == catalog_name.upper():
                candidates = [f]
                break

    for filepath in candidates:
        if os.path.isfile(filepath):
            catalog = parse_agf(filepath)
            _cache[catalog_name.upper()] = catalog
            return catalog

    return None


def search_glass(
    query: str,
    catalogs: Optional[List[str]] = None,
    glasscat_dir: Optional[str] = None,
) -> List[GlassInfo]:
    """Search for glass by name across specified catalogs (or all if None)."""
    if not query:
        return []

    query_upper = query.upper()
    results: List[GlassInfo] = []
    cat_dir = glasscat_dir or get_glasscat_dir()

    # Determine which catalogs to search
    catalog_names = catalogs if catalogs else [c.name for c in list_catalogs(cat_dir)]

    for cat_name in catalog_names:
        catalog = get_catalog(cat_name, cat_dir)
        if catalog is None:
            continue
        for glass in catalog.glasses:
            if query_upper in glass.name.upper():
                results.append(glass)

    return results
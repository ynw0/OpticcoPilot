#!/usr/bin/env python3
"""Build offline installation package for OpticCopilot.

Downloads all dependencies as wheel files into wheelhouse/ directory for the
target platform and Python version. Then builds the project wheel and packages
everything into a self-contained zip archive for offline deployment.

Usage:
    python build_offline.py
    python build_offline.py --platform win_amd64 --python-version 3.12
    python build_offline.py --extras zemax,knowledge,web,llm,report,dev
    python build_offline.py --skip-archive   # Download only, no zip
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from typing import List, Tuple

# Default archive contents
ARCHIVE_ITEMS = [
    "src",
    "pyproject.toml",
    "install.py",
    "wheelhouse",
    "data",
    "configs",
    ".env.example",
    "scripts",
    "README.md",
    "INSTALL_GUIDE.html",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build an offline install package for OpticCopilot"
    )
    parser.add_argument(
        "--platform",
        default="win_amd64",
        help="Target platform tag, e.g. win_amd64, manylinux2014_x86_64 (default: win_amd64)",
    )
    parser.add_argument(
        "--python-version",
        default="3.12",
        help="Target Python version, e.g. 3.12 (default: 3.12)",
    )
    parser.add_argument(
        "--abi",
        default=None,
        help="Target ABI tag (default: cp<python_version>)",
    )
    parser.add_argument(
        "--extras",
        default="zemax,knowledge,web,llm,report,dev",
        help="Comma-separated extras to include (default: zemax,knowledge,web,llm,report,dev)",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Directory for the final zip archive (default: parent of project root)",
    )
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Skip downloading wheels (use existing wheelhouse)",
    )
    parser.add_argument(
        "--skip-archive",
        action="store_true",
        help="Skip creating the zip archive",
    )
    parser.add_argument(
        "--clean-incompatible",
        action="store_true",
        help="Remove wheels that are incompatible with the target platform/Python",
    )
    return parser.parse_args()


def print_header(text: str) -> None:
    print(f"\n{'=' * 60}")
    print(f"  {text}")
    print(f"{'=' * 60}")


def read_pyproject_dependencies(pyproject_path: Path, extras: List[str]) -> List[str]:
    """Parse pyproject.toml and return the full list of direct dependencies."""
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    core_deps: List[str] = list(data["project"].get("dependencies", []))
    optional = data["project"].get("optional-dependencies", {})

    all_deps = list(core_deps)
    for extra in extras:
        if extra not in optional:
            print(f"  ! Warning: extra '{extra}' not found in pyproject.toml")
            continue
        for dep in optional[extra]:
            all_deps.append(dep)

    # Deduplicate while preserving order
    seen: set[str] = set()
    result: List[str] = []
    for dep in all_deps:
        # Strip environment markers and extras for deduplication key,
        # but keep the full specifier for pip.
        key = dep.split(";")[0].strip().lower()
        key = re.split(r"[<>=!~]", key)[0].strip()
        if key not in seen:
            seen.add(key)
            result.append(dep)

    return result


def build_project_wheel(project_root: Path, wheelhouse: Path) -> Path:
    """Build the opticcopilot wheel and place it in wheelhouse."""
    print("\n[1/5] Building project wheel...")

    # Ensure 'build' is available
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "build"],
        check=True,
    )

    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--outdir",
            str(wheelhouse),
        ],
        check=True,
        cwd=str(project_root),
    )

    wheels = list(wheelhouse.glob("opticcopilot-*.whl"))
    if not wheels:
        raise RuntimeError("Project wheel was not produced by build")

    project_wheel = max(wheels, key=lambda p: p.stat().st_mtime)
    print(f"  OK  -> {project_wheel.name}")
    return project_wheel


def download_batch(
    requirements: List[str],
    wheelhouse: Path,
    platform: str,
    py_version: str,
    abi: str,
    strict_binary: bool = False,
) -> Tuple[int, int, List[str], List[str]]:
    """Run a single pip download batch. Returns (wheel_count, sdist_count, sdists, stderr)."""
    req_file = wheelhouse / "_temp_requirements.txt"
    req_file.write_text("\n".join(requirements) + "\n", encoding="utf-8")

    cmd = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "-r",
        str(req_file),
        "--dest",
        str(wheelhouse),
        "--platform",
        platform,
        "--python-version",
        py_version,
        "--abi",
        abi,
    ]
    if strict_binary:
        cmd.append("--only-binary=:all:")
    else:
        cmd.append("--prefer-binary")

    print(f"  Running: pip download {' '.join(cmd[6:])}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    req_file.unlink(missing_ok=True)

    wheels = [f for f in wheelhouse.iterdir() if f.suffix == ".whl"]
    sdists = [f for f in wheelhouse.iterdir() if f.suffix in (".gz", ".zip", ".bz2")]

    return len(wheels), len(sdists), [s.name for s in sdists], result.stderr


def download_wheels(
    requirements: List[str],
    wheelhouse: Path,
    platform: str,
    py_version: str,
    abi: str,
) -> Tuple[int, int, List[str]]:
    """Download all dependencies, retrying with relaxed constraints on failure."""
    print(f"\n[2/5] Downloading dependencies for {platform} / Python {py_version} ...")

    # Phase 1: try strict binary-only download
    print("\n  Phase 1: strict binary-only download")
    n_wheels, n_sdist, sdists, stderr = download_batch(
        requirements, wheelhouse, platform, py_version, abi, strict_binary=True
    )

    if n_sdist == 0:
        print(f"  OK  -> {n_wheels} wheels (no source distributions)")
        return n_wheels, n_sdist, sdists

    # If we got source distributions, retry with prefer-binary to see if we can get more wheels
    print(f"  ! {n_sdist} source distributions found with --only-binary=:all:")
    for s in sdists:
        print(f"    - {s}")
    print("\n  Phase 2: retry with --prefer-binary")

    n_wheels, n_sdist, sdists, stderr = download_batch(
        requirements, wheelhouse, platform, py_version, abi, strict_binary=False
    )

    if n_sdist == 0:
        print(f"  OK  -> {n_wheels} wheels")
    else:
        print(f"  ! {n_sdist} source distributions remain (may need build tools on target):")
        for s in sdists:
            print(f"    - {s}")

    return n_wheels, n_sdist, sdists


def parse_wheel_tags(filename: str) -> Tuple[str, str, str]:
    """Extract python, abi and platform tags from a wheel filename."""
    # Drop .whl
    stem = filename[:-4] if filename.endswith(".whl") else filename
    parts = stem.rsplit("-", 3)
    if len(parts) != 4:
        return ("unknown", "unknown", "unknown")
    return parts[1], parts[2], parts[3]


def validate_wheels(
    wheelhouse: Path, platform: str, py_version: str
) -> Tuple[int, int, List[str]]:
    """Check every wheel in wheelhouse against the target platform/Python."""
    print("\n[3/5] Validating wheel compatibility...")

    py_short = py_version.replace(".", "")
    compatible: List[str] = []
    incompatible: List[str] = []
    warnings: List[str] = []

    for wheel in sorted(wheelhouse.glob("*.whl"), key=lambda p: p.name.lower()):
        py_tag, abi_tag, plat_tag = parse_wheel_tags(wheel.name)

        # Python compatibility
        py_ok = (
            "py2.py3" in py_tag
            or "py3" in py_tag
            or f"py{py_short}" in py_tag
            or f"cp{py_short}" in py_tag
            or ("abi3" in abi_tag and py_tag.startswith("cp3"))
        )

        # Platform compatibility
        plat_ok = (
            plat_tag == "any"
            or platform in plat_tag
            or ("win" in platform and "win" in plat_tag)
        )

        # ABI compatibility
        abi_ok = (
            abi_tag == "none"
            or f"cp{py_short}" in abi_tag
            or "abi3" in abi_tag
        )

        if py_ok and plat_ok and abi_ok:
            compatible.append(wheel.name)
        else:
            incompatible.append(wheel.name)
            warnings.append(
                f"{wheel.name}  (py={py_tag} abi={abi_tag} plat={plat_tag})"
            )

    print(f"  OK  -> {len(compatible)} compatible wheels")
    if incompatible:
        print(f"  !   -> {len(incompatible)} incompatible wheels detected")
        for w in incompatible[:20]:
            print(f"         - {w}")
        if len(incompatible) > 20:
            print(f"         ... and {len(incompatible) - 20} more")

    return len(compatible), len(incompatible), warnings


def clean_incompatible_wheels(wheelhouse: Path, platform: str, py_version: str) -> int:
    """Remove wheels that do not match the target platform/Python."""
    print("\n[3.5/5] Cleaning incompatible wheels...")
    py_short = py_version.replace(".", "")
    removed = 0

    for wheel in list(wheelhouse.glob("*.whl")):
        py_tag, abi_tag, plat_tag = parse_wheel_tags(wheel.name)

        py_ok = (
            "py2.py3" in py_tag
            or "py3" in py_tag
            or f"py{py_short}" in py_tag
            or f"cp{py_short}" in py_tag
        )
        plat_ok = (
            plat_tag == "any"
            or platform in plat_tag
            or ("win" in platform and "win" in plat_tag)
        )
        abi_ok = (
            abi_tag == "none"
            or f"cp{py_short}" in abi_tag
            or "abi3" in abi_tag
        )

        if not (py_ok and plat_ok and abi_ok):
            print(f"  REMOVED {wheel.name}")
            wheel.unlink()
            removed += 1

    print(f"  OK  -> removed {removed} incompatible wheels")
    return removed


def create_archive(
    project_root: Path, wheelhouse: Path, output_dir: Path, py_version: str
) -> Path:
    """Copy required files/dirs into a temp folder and zip it."""
    print("\n[4/5] Creating offline archive...")

    date = datetime.date.today().strftime("%Y%m%d")
    py_label = py_version.replace(".", "")
    archive_name = f"opticcopilot_offline_py{py_label}_{date}"
    archive_dir = output_dir / archive_name

    if archive_dir.exists():
        shutil.rmtree(archive_dir)
    archive_dir.mkdir(parents=True)

    ignore = shutil.ignore_patterns(
        "__pycache__",
        "*.pyc",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        ".omo",
        ".sisyphus",
    )

    for item in ARCHIVE_ITEMS:
        src = project_root / item
        if not src.exists():
            print(f"  !   -> skipping missing item: {item}")
            continue
        dst = archive_dir / item
        if src.is_dir():
            shutil.copytree(src, dst, ignore=ignore)
        else:
            shutil.copy2(src, dst)
        print(f"  OK  -> included {item}")

    # Build zip from the temp directory
    zip_path = output_dir / f"{archive_name}.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(archive_dir):
            for file in files:
                file_path = Path(root) / file
                arcname = str(file_path.relative_to(archive_dir))
                zf.write(file_path, arcname)

    # Cleanup temp dir
    shutil.rmtree(archive_dir)

    zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"  OK  -> {zip_path} ({zip_size_mb:.1f} MB)")
    return zip_path


def print_wheel_summary(wheelhouse: Path, platform: str, py_version: str) -> None:
    """Print a table of all wheels and their platform tags."""
    print("\n[5/5] Wheel summary")
    wheels = sorted(wheelhouse.glob("*.whl"), key=lambda p: p.name.lower())
    if not wheels:
        print("  (no wheels found)")
        return

    print(f"\n  {'Package':<45} {'Python':<12} {'ABI':<10} {'Platform':<20} {'Size':>8}")
    print(f"  {'-' * 45} {'-' * 12} {'-' * 10} {'-' * 20} {'-' * 8}")

    py_short = py_version.replace(".", "")
    for wheel in wheels:
        py_tag, abi_tag, plat_tag = parse_wheel_tags(wheel.name)
        size_kb = wheel.stat().st_size / 1024
        size_str = f"{size_kb:.0f} KB" if size_kb < 1024 else f"{size_kb / 1024:.1f} MB"

        py_ok = (
            "py2.py3" in py_tag
            or f"py{py_short}" in py_tag
            or f"cp{py_short}" in py_tag
        )
        plat_ok = (
            plat_tag == "any"
            or platform in plat_tag
            or ("win" in platform and "win" in plat_tag)
        )
        abi_ok = (
            abi_tag == "none"
            or f"cp{py_short}" in abi_tag
            or "abi3" in abi_tag
        )
        status = "OK" if (py_ok and plat_ok and abi_ok) else "!!"

        pkg_name = wheel.name.rsplit("-", 3)[0]
        print(
            f"  [{status}] {pkg_name:<40} {py_tag:<12} {abi_tag:<10} {plat_tag:<20} {size_str:>8}"
        )


def main() -> int:
    args = parse_args()

    project_root = Path(__file__).parent.resolve()
    wheelhouse = project_root / "wheelhouse"
    wheelhouse.mkdir(exist_ok=True)

    abi = args.abi or f"cp{args.python_version.replace('.', '')}"
    extras = [e.strip() for e in args.extras.split(",") if e.strip()]
    output_dir = Path(args.output_dir) if args.output_dir else project_root.parent

    print_header("OpticCopilot Offline Package Builder")
    print(f"  Target platform : {args.platform}")
    print(f"  Target Python   : {args.python_version}")
    print(f"  Target ABI      : {abi}")
    print(f"  Extras          : {', '.join(extras)}")
    print(f"  Output dir      : {output_dir}")
    print(f"  Wheelhouse      : {wheelhouse}")

    # ------------------------------------------------------------------
    # 1. Parse dependencies
    # ------------------------------------------------------------------
    pyproject = project_root / "pyproject.toml"
    requirements = read_pyproject_dependencies(pyproject, extras)
    print(f"\n  Direct dependencies: {len(requirements)}")
    for dep in requirements:
        print(f"    - {dep}")

    # ------------------------------------------------------------------
    # 2. Build project wheel
    # ------------------------------------------------------------------
    project_wheel = build_project_wheel(project_root, wheelhouse)

    # ------------------------------------------------------------------
    # 3. Download dependency wheels
    # ------------------------------------------------------------------
    if not args.skip_download:
        n_wheels, n_sdist, sdist_names = download_wheels(
            requirements, wheelhouse, args.platform, args.python_version, abi
        )
    else:
        print("\n[2/5] Skipping download (--skip-download)")
        n_wheels = len([f for f in wheelhouse.iterdir() if f.suffix == ".whl"])
        n_sdist = 0
        sdist_names = []

    # ------------------------------------------------------------------
    # 4. Validate
    # ------------------------------------------------------------------
    n_ok, n_bad, bad_details = validate_wheels(
        wheelhouse, args.platform, args.python_version
    )

    if args.clean_incompatible and n_bad > 0:
        clean_incompatible_wheels(wheelhouse, args.platform, args.python_version)
        # Re-validate
        n_ok, n_bad, bad_details = validate_wheels(
            wheelhouse, args.platform, args.python_version
        )

    # ------------------------------------------------------------------
    # 5. Create archive
    # ------------------------------------------------------------------
    if not args.skip_archive:
        archive_path = create_archive(
            project_root, wheelhouse, output_dir, args.python_version
        )
    else:
        print("\n[4/5] Skipping archive (--skip-archive)")
        archive_path = None

    # ------------------------------------------------------------------
    # 6. Summary
    # ------------------------------------------------------------------
    print_wheel_summary(wheelhouse, args.platform, args.python_version)

    print_header("Build complete")
    print(f"  Project wheel      : {project_wheel.name}")
    print(f"  Total wheels       : {n_wheels}")
    if n_sdist:
        print(f"  Source dists       : {n_sdist}")
    print(f"  Compatible wheels  : {n_ok}")
    print(f"  Incompatible wheels: {n_bad}")
    if archive_path:
        print(f"  Archive            : {archive_path}")
    print(f"{'=' * 60}")

    if n_bad > 0 and not args.clean_incompatible:
        print(
            "\n  NOTE: Incompatible wheels were left in wheelhouse/.\n"
            "        Run with --clean-incompatible to remove them,\n"
            "        or manually delete before deployment."
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

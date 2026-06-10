"""Import ZEBASE real Zemax cases into OpticCopilot.

Creates two real-data products from a ZEBASE directory:
- data/lens_cases/zebase_A001/system.zmx + case.json for starting-point search.
- Chroma knowledge entries and data/learned/sample_designs artifacts for RAG.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Import ZEBASE .zmx cases")
    parser.add_argument("--source", default="ZEBASE", help="ZEBASE directory")
    parser.add_argument("--output", default="data/lens_cases", help="Lens case output root")
    parser.add_argument("--learned-output", default="data/learned", help="Learner output root")
    parser.add_argument("--no-zosapi-metrics", action="store_true", help="Do not open cases in ZOS-API")
    parser.add_argument("--no-chroma", action="store_true", help="Do not ingest Chroma knowledge")
    parser.add_argument("--limit", type=int, default=0, help="Optional case limit for debugging")
    args = parser.parse_args()

    source = (REPO_ROOT / args.source).resolve()
    output_root = (REPO_ROOT / args.output).resolve()
    if not source.exists():
        raise SystemExit(f"ZEBASE source directory not found: {source}")

    index = read_zebase_index(source / "ZEMAX Index.xls")
    zmx_files = sorted(
        p for p in source.iterdir()
        if p.is_file() and p.suffix.lower() in {".zmx", ".zos"}
    )
    if args.limit:
        zmx_files = zmx_files[: args.limit]

    zos_conn = None
    if not args.no_zosapi_metrics:
        from opticcopilot.zemax.connection import ZemaxConnection

        zos_conn = ZemaxConnection()
        zos_conn.connect(mode="standalone")

    cases: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    try:
        for zmx_path in zmx_files:
            case_id = normalize_case_id(zmx_path.stem)
            description = index.get(case_id, "")
            try:
                metadata = build_case_metadata(zmx_path, case_id, description, zos_conn)
                case_dir = output_root / f"zebase_{case_id.replace('_', '')}"
                case_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(zmx_path, case_dir / "system.zmx")
                (case_dir / "case.json").write_text(
                    json.dumps(metadata, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                cases.append(metadata)
            except Exception as exc:  # noqa: BLE001 - import should continue and report
                failures.append({"case_id": case_id, "path": str(zmx_path), "error": str(exc)})
    finally:
        if zos_conn is not None:
            zos_conn.disconnect()

    learned = run_learner(output_root, args.learned_output)
    chroma_count = 0
    if not args.no_chroma:
        chroma_count = ingest_chroma(cases)

    summary = {
        "source": str(source),
        "index_entries": len(index),
        "zmx_files": len(zmx_files),
        "cases_imported": len(cases),
        "failures": failures,
        "learner": learned,
        "chroma_entries_upserted": chroma_count,
    }
    summary_path = output_root / "zebase_import_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if cases else 1


def read_zebase_index(index_path: Path) -> dict[str, str]:
    """Read A_001 -> description from the real ZEBASE Excel index."""
    if not index_path.exists():
        return {}
    try:
        import win32com.client as win32

        excel = win32.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        workbook = excel.Workbooks.Open(str(index_path))
        worksheet = workbook.Worksheets(1)
        used = worksheet.UsedRange
        entries: dict[str, str] = {}
        for row in range(1, int(used.Rows.Count) + 1):
            text = str(worksheet.Cells(row, 1).Text or "").strip()
            match = re.match(r"^(?P<id>[A-Z]_\d{3})\s+(?P<desc>.+)$", text, re.I)
            if match:
                entries[normalize_case_id(match.group("id"))] = match.group("desc").strip()
        workbook.Close(False)
        excel.Quit()
        return entries
    except Exception:
        try:
            excel.Quit()  # type: ignore[name-defined]
        except Exception:
            pass
        return {}


def build_case_metadata(
    zmx_path: Path,
    case_id: str,
    description: str,
    zos_conn: Any | None,
) -> dict[str, Any]:
    header = parse_zmx_text(zmx_path)
    name = header.get("name") or description or case_id
    lens_type = classify_lens_form(" ".join([description, str(name)]))
    metrics: dict[str, Any] = {}
    if zos_conn is not None:
        from opticcopilot.zemax.analysis import get_system_metrics

        zos_conn.open_system(str(zmx_path))
        metrics = get_system_metrics(zos_conn)

    focal_length = optical_metric(metrics.get("efl")) or optical_metric(
        header.get("effl_operand_target")
    )
    f_number = positive_optical_metric(metrics.get("f_number"))
    if f_number is None and focal_length and header.get("entrance_pupil_diameter"):
        epd = positive_optical_metric(header.get("entrance_pupil_diameter"))
        if epd and epd > 0:
            f_number = abs(float(focal_length)) / epd
    fov = header.get("fov")

    return {
        "id": case_id,
        "name": str(name),
        "description": description or str(name),
        "type": lens_type,
        "source": "zebase",
        "source_file": str(zmx_path.resolve()),
        "focal_length": focal_length,
        "f_number": f_number,
        "fov": fov,
        "field_points": header.get("field_points", []),
        "wavelengths": header.get("wavelengths", []),
        "entrance_pupil_diameter": header.get("entrance_pupil_diameter"),
        "elements": header.get("elements"),
        "surfaces": header.get("surface_count"),
        "glasses": header.get("glasses", []),
        "metrics_source": "ZOS-API" if zos_conn is not None else "ZMX header fallback",
    }


def parse_zmx_text(path: Path) -> dict[str, Any]:
    content = path.read_text(encoding="utf-8", errors="ignore")
    lines = content.splitlines()
    data: dict[str, Any] = {}
    glasses: list[str] = []
    surface_count = 0
    glass_surfaces = 0
    for raw in lines:
        line = raw.strip()
        if line.startswith("NAME "):
            data["name"] = line[5:].strip()
        elif line.startswith("ENPD "):
            data["entrance_pupil_diameter"] = first_float(line[5:])
        elif line.startswith("YFLD "):
            fields = floats(line[5:])
            data["field_points"] = fields
            if fields:
                data["fov"] = 2.0 * max(abs(v) for v in fields)
        elif line.startswith("WAVL "):
            data["wavelengths"] = floats(line[5:])
        elif line.startswith("SURF "):
            surface_count += 1
        elif line.startswith("GLAS "):
            parts = line.split()
            if len(parts) > 1 and parts[1] not in {"", "___", "MIRROR"}:
                glasses.append(parts[1])
                glass_surfaces += 1
        elif line.startswith("EFFL "):
            values = floats(line)
            if len(values) >= 1:
                nonzero = [v for v in values if abs(v) > 1e-12]
                if nonzero:
                    data["effl_operand_target"] = nonzero[-2] if len(nonzero) >= 2 else nonzero[-1]
    data["surface_count"] = surface_count
    data["glasses"] = sorted(set(glasses))
    data["elements"] = max(1, math.ceil(glass_surfaces / 2)) if glass_surfaces else None
    return data


def classify_lens_form(text: str) -> str:
    lowered = text.lower()
    rules = [
        ("double_gauss", ("double gauss", "gauss")),
        ("cooke_triplet", ("cooke", "triplet")),
        ("cemented_doublet", ("achromat", "doublet", "apochromat")),
        ("wide_angle", ("wide angle", "fisheye", "landscape", "retrofocus")),
        ("telephoto", ("telephoto", "telescope", "long focus")),
        ("objective", ("objective", "microscope", "micro")),
        ("petzval", ("petzval",)),
        ("zoom", ("zoom",)),
        ("tessar", ("tessar",)),
    ]
    for lens_form, keywords in rules:
        if any(keyword in lowered for keyword in keywords):
            return lens_form
    return "general"


def run_learner(lens_cases_root: Path, output_dir: str) -> dict[str, Any]:
    from opticcopilot.knowledge.zemax_learner import learn_from_samples

    return learn_from_samples(str(lens_cases_root), str(REPO_ROOT / output_dir))


def ingest_chroma(cases: list[dict[str, Any]]) -> int:
    from opticcopilot.core.types import KnowledgeEntry
    from opticcopilot.knowledge.store import ChromaKnowledgeStore

    entries = []
    for case in cases:
        content = (
            f"ZEBASE {case['id']} {case['name']}. "
            f"Type: {case.get('type')}. Description: {case.get('description')}. "
            f"EFL: {case.get('focal_length')} mm. F-number: {case.get('f_number')}. "
            f"FOV: {case.get('fov')} deg. Fields: {case.get('field_points')}. "
            f"Wavelengths: {case.get('wavelengths')} um. Glasses: {case.get('glasses')}."
        )
        entries.append(
            KnowledgeEntry(
                id=f"zebase:{case['id']}",
                content=content,
                source=str(case.get("source_file", "")),
                category="zebase_lens_case",
                metadata={
                    "case_id": case["id"],
                    "name": case.get("name", ""),
                    "lens_form": case.get("type", ""),
                    "focal_length": case.get("focal_length"),
                    "f_number": case.get("f_number"),
                    "fov": case.get("fov"),
                    "source": "zebase",
                },
            )
        )
    store = ChromaKnowledgeStore()
    try:
        collection = getattr(store, "_collection")
        collection.upsert(
            ids=[entry.id for entry in entries],
            documents=[entry.content for entry in entries],
            metadatas=[
                {**entry.metadata, "source": entry.source, "category": entry.category}
                for entry in entries
            ],
        )
        return len(entries)
    finally:
        store.close()


def normalize_case_id(text: str) -> str:
    match = re.search(r"([A-Z])[_-]?(\d{3})", text.upper())
    if not match:
        return text.upper()
    return f"{match.group(1)}_{match.group(2)}"


def floats(text: str) -> list[float]:
    return [float(item) for item in re.findall(r"[-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?", text)]


def first_float(text: str) -> float | None:
    values = floats(text)
    return values[0] if values else None


def optical_metric(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or abs(number) >= 1e5:
        return None
    return number


def positive_optical_metric(value: Any) -> float | None:
    number = optical_metric(value)
    if number is None or number <= 0:
        return None
    return number


if __name__ == "__main__":
    raise SystemExit(main())

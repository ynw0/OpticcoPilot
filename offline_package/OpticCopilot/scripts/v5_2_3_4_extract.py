#!/usr/bin/env python3
"""V5.2-V5.4: Extract prescription, pre/post-optimization analysis for all 8 lens cases."""

from __future__ import annotations

import csv
import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

# Ensure src is on path
repo_root = Path(r"C:\OpticCopilot")
sys.path.insert(0, str(repo_root / "src"))

from opticcopilot.zemax.connection import ZemaxConnection
from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram, get_system_metrics
from opticcopilot.zemax.optimizer import run_local_optimization

CASES = [
    "cooke_triplet",
    "double_gauss",
    "wide_angle",
    "relay",
    "telephoto",
    "fisheye",
    "microscope",
    "mobile_camera",
]

CASE_TO_ZMX_NAME = {
    "cooke_triplet": "Cooke 40 degree field.zmx",
    "double_gauss": "Double Gauss 28 degree field.zmx",
    "wide_angle": "Wide angle lens 100 degree field.zmx",
    "relay": "Relay lens.zmx",
    "telephoto": "Inverse telephoto lens.zmx",
    "fisheye": "Even Asphere.zmx",
    "microscope": "Apochromat.zmx",
    "mobile_camera": "Tessar lens using vignetting factors.zmx",
}

EVIDENCE_DIR = repo_root / ".sisyphus" / "evidence" / "zemax-validation"
NOTEPAD_DIR = repo_root / ".sisyphus" / "notepads" / "zemax-e2e-validation"
BASE_CASE_DIR = repo_root / "data" / "lens_cases"


def ensure_dirs() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    NOTEPAD_DIR.mkdir(parents=True, exist_ok=True)


def connect_zemax() -> ZemaxConnection:
    conn = ZemaxConnection()
    conn.connect(mode="standalone")
    return conn


def disconnect_zemax(conn: ZemaxConnection) -> None:
    try:
        conn.disconnect()
    except Exception:
        pass


def extract_prescription(system) -> list[dict]:
    """Extract LDE surface data: radius, thickness, glass, semi-diameter."""
    rows = []
    try:
        lde = system.LDE
        num_surfaces = int(lde.NumberOfSurfaces)
    except Exception as exc:
        return [{"error": f"Failed to access LDE: {exc}"}]

    for i in range(num_surfaces):
        try:
            surf = lde.GetSurfaceAt(i)
        except Exception as exc:
            rows.append({"surface": i, "error": str(exc)})
            continue

        row = {"surface": i}

        # Surface type / comment
        try:
            row["type"] = str(surf.TypeName) if hasattr(surf, "TypeName") else str(surf.Type)
        except Exception:
            row["type"] = ""

        try:
            row["comment"] = str(surf.Comment) if hasattr(surf, "Comment") else ""
        except Exception:
            row["comment"] = ""

        # Radius
        try:
            if hasattr(surf, "Radius"):
                r = surf.Radius
                if hasattr(r, "Value"):
                    r = r.Value
                val = float(r)
                if abs(val) > 1e15:
                    row["radius"] = "Infinity"
                else:
                    row["radius"] = val
            else:
                row["radius"] = ""
        except Exception:
            row["radius"] = ""

        # Thickness
        try:
            if hasattr(surf, "Thickness"):
                t = surf.Thickness
                if hasattr(t, "Value"):
                    t = t.Value
                row["thickness"] = float(t)
            else:
                row["thickness"] = ""
        except Exception:
            row["thickness"] = ""

        # Glass / Material
        try:
            if hasattr(surf, "Material"):
                mat = surf.Material
                if hasattr(mat, "Value"):
                    mat = mat.Value
                row["glass"] = str(mat)
            else:
                row["glass"] = ""
        except Exception:
            row["glass"] = ""

        # Semi-diameter
        try:
            if hasattr(surf, "SemiDiameter"):
                sd = surf.SemiDiameter
                if hasattr(sd, "Value"):
                    sd = sd.Value
                row["semi_diameter"] = float(sd)
            else:
                row["semi_diameter"] = ""
        except Exception:
            row["semi_diameter"] = ""

        rows.append(row)

    return rows


def save_prescription_csv(rows: list[dict], path: Path) -> None:
    if not rows:
        path.write_text("# No prescription data extracted\n", encoding="utf-8")
        return
    fieldnames = ["surface", "type", "comment", "radius", "thickness", "glass", "semi_diameter"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def run_analyses(system, case_name: str, phase: str) -> dict:
    """Run MTF, spot diagram, and system metrics. Return serializable dict."""
    result = {
        "case": case_name,
        "phase": phase,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mtf": None,
        "spot_diagram": None,
        "system_metrics": None,
        "errors": [],
    }

    # MTF
    try:
        mtf = run_mtf(system, sampling="32x32")
        result["mtf"] = {
            "frequencies": mtf.frequencies,
            "mtf_values": mtf.mtf_values,
            "field_data": mtf.field_data,
        }
    except Exception as exc:
        err = f"MTF failed: {exc}"
        result["errors"].append(err)
        print(f"  [{case_name}] {err}")

    # Spot diagram
    try:
        spot = run_spot_diagram(system, reference="chief")
        result["spot_diagram"] = {
            "coordinates": spot.coordinates,
            "rms_radius": spot.rms_radius,
            "geo_radius": spot.geo_radius,
            "field_positions": spot.field_positions,
        }
    except Exception as exc:
        err = f"Spot diagram failed: {exc}"
        result["errors"].append(err)
        print(f"  [{case_name}] {err}")

    # System metrics
    try:
        metrics = get_system_metrics(system)
        result["system_metrics"] = metrics
    except Exception as exc:
        err = f"System metrics failed: {exc}"
        result["errors"].append(err)
        print(f"  [{case_name}] {err}")

    return result


def main() -> int:
    ensure_dirs()

    prescription_evidence = []
    analysis_before_evidence = []
    analysis_after_evidence = []

    learnings_lines = []
    learnings_lines.append("\n\n## V5.2/V5.3/V5.4 — Prescription & Analysis Extraction ({}Z)\n".format(datetime.now(timezone.utc).strftime("%Y-%m-%d")))

    for case in CASES:
        case_dir = BASE_CASE_DIR / case
        zmx_path = case_dir / "system.zmx"
        if not zmx_path.exists():
            print(f"[SKIP] {case}: system.zmx not found at {zmx_path}")
            continue

        print(f"\n{'='*60}")
        print(f"Processing case: {case}")
        print(f"ZMX: {zmx_path}")
        print(f"{'='*60}")

        conn = None
        try:
            conn = connect_zemax()
            conn.open_system(str(zmx_path))
            system = conn.primary_system

            # ── V5.2: Prescription ──
            print(f"  [{case}] Extracting prescription...")
            prescription_rows = extract_prescription(system)
            prescription_path = case_dir / "prescription.csv"
            save_prescription_csv(prescription_rows, prescription_path)
            print(f"  [{case}] Saved prescription -> {prescription_path}")
            prescription_evidence.append(
                f"{case}: {len(prescription_rows)} surfaces -> {prescription_path}"
            )

            # ── V5.3: Analysis Before ──
            print(f"  [{case}] Running analysis BEFORE optimization...")
            before = run_analyses(system, case, "before")
            before_path = case_dir / "analysis_before.json"
            before_path.write_text(json.dumps(before, indent=2, default=str), encoding="utf-8")
            print(f"  [{case}] Saved analysis_before -> {before_path}")
            analysis_before_evidence.append(
                f"{case}: errors={len(before['errors'])}, metrics={'OK' if before['system_metrics'] else 'FAIL'}"
            )

            # ── V5.4: Quick optimization + Analysis After ──
            print(f"  [{case}] Running quick local optimization...")
            opt_result = None
            try:
                opt_result = run_local_optimization(system, algorithm="damped_least_squares", max_cycles=5)
                print(f"  [{case}] Optimization: initial={opt_result.initial_merit:.6f} final={opt_result.final_merit:.6f} improved={opt_result.improved}")
            except Exception as exc:
                print(f"  [{case}] Optimization failed: {exc}")
                learnings_lines.append(f"- **{case}**: Optimization failed: {exc}")

            print(f"  [{case}] Running analysis AFTER optimization...")
            after = run_analyses(system, case, "after")
            after["optimization"] = {
                "initial_merit": opt_result.initial_merit if opt_result else None,
                "final_merit": opt_result.final_merit if opt_result else None,
                "improved": opt_result.improved if opt_result else None,
                "iterations": opt_result.iterations if opt_result else None,
            } if opt_result else {"error": "Optimization failed"}
            after_path = case_dir / "analysis_after.json"
            after_path.write_text(json.dumps(after, indent=2, default=str), encoding="utf-8")
            print(f"  [{case}] Saved analysis_after -> {after_path}")
            analysis_after_evidence.append(
                f"{case}: errors={len(after['errors'])}, opt={'OK' if opt_result else 'FAIL'}, metrics={'OK' if after['system_metrics'] else 'FAIL'}"
            )

            learnings_lines.append(f"- **{case}**: prescription={len(prescription_rows)} surfaces, before_errors={len(before['errors'])}, after_errors={len(after['errors'])}, opt={'improved' if (opt_result and opt_result.improved) else 'no_change/fail'}")

        except Exception as exc:
            tb = traceback.format_exc()
            print(f"  [{case}] CRITICAL FAILURE: {exc}\n{tb}")
            learnings_lines.append(f"- **{case}**: CRITICAL FAILURE: {exc}")
            prescription_evidence.append(f"{case}: CRITICAL FAILURE")
            analysis_before_evidence.append(f"{case}: CRITICAL FAILURE")
            analysis_after_evidence.append(f"{case}: CRITICAL FAILURE")
        finally:
            if conn:
                disconnect_zemax(conn)
                print(f"  [{case}] Disconnected from Zemax")
            # Small delay to let Zemax process cleanup
            import time
            time.sleep(2)

    # ── Save evidence files ──
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    ev_52 = EVIDENCE_DIR / "v5.2-prescription.txt"
    ev_52.write_text(
        f"V5.2 Prescription Extraction Evidence\nTimestamp: {ts}\n\n"
        + "\n".join(prescription_evidence)
        + "\n",
        encoding="utf-8",
    )
    print(f"\nSaved evidence: {ev_52}")

    ev_53 = EVIDENCE_DIR / "v5.3-analysis-before.txt"
    ev_53.write_text(
        f"V5.3 Analysis Before Optimization Evidence\nTimestamp: {ts}\n\n"
        + "\n".join(analysis_before_evidence)
        + "\n",
        encoding="utf-8",
    )
    print(f"Saved evidence: {ev_53}")

    ev_54 = EVIDENCE_DIR / "v5.4-analysis-after.txt"
    ev_54.write_text(
        f"V5.4 Analysis After Optimization Evidence\nTimestamp: {ts}\n\n"
        + "\n".join(analysis_after_evidence)
        + "\n",
        encoding="utf-8",
    )
    print(f"Saved evidence: {ev_54}")

    # ── Append learnings ──
    learnings_path = NOTEPAD_DIR / "learnings.md"
    with learnings_path.open("a", encoding="utf-8") as f:
        f.write("\n".join(learnings_lines))
        f.write("\n")
    print(f"Appended learnings: {learnings_path}")

    print("\n" + "="*60)
    print("V5.2-V5.4 COMPLETE")
    print("="*60)
    return 0


if __name__ == "__main__":
    sys.exit(main())

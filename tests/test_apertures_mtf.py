import base64
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.aberrations import Diffraction, diffraction
from opticcopilot.agent import tool_content
from opticcopilot.api import app
from opticcopilot.imaging import (
    AutoAperture,
    analyze_lens,
    compute_apertures,
    polychromatic,
    trace,
)
from opticcopilot.model import (
    Lens,
    effective_mechanical_radii,
    optical_elements,
)
from opticcopilot.tools import execute
from opticcopilot.zmx import convert as convert_zmx
from opticcopilot.zmx_export import export_zmx
from opticcopilot.zos_engine import _fft_mtf_comparison

ROOT = Path(__file__).resolve().parents[1]
DOUBLE_GAUSS_PATH = ROOT / "opticcopilot" / "double_gauss.json"
COOKE_PATH = ROOT / "examples" / "cooke_triplet_optiland.json"
SINGLET_PATH = ROOT / "examples" / "singlet.json"

# Optiland Issue #710 / OpticStudio 2026 R1 reference values (550 nm, Cooke triplet)
OPTICSTUDIO_COOKE_550 = {
    0.0: {20: (0.8674, 0.8674), 40: (0.6455, 0.6455), 60: (0.3998, 0.3998)},
    14.0: {20: (0.4159, 0.5620), 40: (0.1144, 0.1921), 60: (0.0330, 0.1103)},
    20.0: {20: (0.5902, 0.5325), 40: (0.0736, 0.1361), 60: (0.1859, 0.1295)},
}


def _load_lens(path: Path) -> Lens:
    return Lens.model_validate_json(path.read_text(encoding="utf-8"))


def test_surface_mech_and_clear_mode_validation():
    # Backward compatibility with existing JSON lacking mech / clear_mode
    dg = _load_lens(DOUBLE_GAUSS_PATH)
    assert all(s.mech is None and s.clear_mode == "fixed" for s in dg.surfaces)

    # mech < clear rejected
    bad = dg.model_dump()
    bad["surfaces"][0]["mech"] = bad["surfaces"][0]["clear"] - 1.0
    with pytest.raises(ValueError, match="机械半直径"):
        Lens.model_validate(bad)

    # Coordinate break forbids mech
    cb_lens = {
        "name": "cb-mech",
        "epd": 10.0,
        "wavelengths": [550.0],
        "fields": [0.0],
        "surfaces": [
            {
                "surface_type": "coordinate_break",
                "gap": 0.0,
                "mech": 12.0,
                "tilt_x_deg": 5.0,
            },
            {"radius": 50.0, "gap": 5.0, "n": 1.5, "clear": 10.0},
            {"radius": -50.0, "gap": 45.0, "n": 1.0, "clear": 10.0},
        ],
    }
    with pytest.raises(ValueError, match="机械半直径"):
        Lens.model_validate(cb_lens)

    # Valid explicit mech >= clear accepted
    good = dg.model_dump()
    good["surfaces"][0]["mech"] = 19.5
    good["surfaces"][0]["clear_mode"] = "auto"
    parsed = Lens.model_validate(good)
    assert parsed.surfaces[0].mech == pytest.approx(19.5)
    assert parsed.surfaces[0].clear_mode == "auto"


def test_optical_elements_and_effective_mechanical_radii():
    dg = _load_lens(DOUBLE_GAUSS_PATH)
    elems = optical_elements(dg)
    assert [e["surfaces"] for e in elems] == [
        [1, 2],
        [3, 4, 5],
        [7, 8, 9],
        [10, 11],
    ]
    # Doublet 1 (S3-S4-S5) inherits max clear (14.9) across all 3 faces
    mech = effective_mechanical_radii(dg)
    assert mech[2] == pytest.approx(14.9)
    assert mech[3] == pytest.approx(14.9)
    assert mech[4] == pytest.approx(14.9)
    # Explicit mech on S4 propagates to the entire cemented doublet
    dg_data = dg.model_dump()
    dg_data["surfaces"][3]["mech"] = 16.2
    dg2 = Lens.model_validate(dg_data)
    mech2 = effective_mechanical_radii(dg2)
    assert mech2[2] == pytest.approx(16.2)
    assert mech2[3] == pytest.approx(16.2)
    assert mech2[4] == pytest.approx(16.2)

    # Singlet grouping
    singlet = _load_lens(SINGLET_PATH)
    assert [e["surfaces"] for e in optical_elements(singlet)] == [[1, 2]]

    # Mirror & CB break grouping boundaries
    mangin_data = {
        "name": "mangin-and-cb",
        "epd": 10.0,
        "wavelengths": [550.0],
        "fields": [0.0],
        "surfaces": [
            {"radius": 60.0, "gap": 4.0, "n": 1.5, "clear": 8.0},
            {"radius": 100.0, "gap": -4.0, "n": "mirror", "clear": 9.0, "stop": True},
            {"radius": 60.0, "gap": -20.0, "n": 1.0, "clear": 8.0},
            {"surface_type": "coordinate_break", "gap": 0.0, "tilt_x_deg": 0.0},
            {"radius": 50.0, "gap": -3.0, "n": 1.5, "clear": 7.0},
            {"radius": -50.0, "gap": -15.0, "n": 1.0, "clear": 7.0},
        ],
    }
    mangin = Lens.model_validate(mangin_data)
    # Mirror ends an element without bridging past the mirror or CB
    assert [e["surfaces"] for e in optical_elements(mangin)] == [[1, 2], [5, 6]]
    assert effective_mechanical_radii(mangin)[3] is None


def test_compute_apertures_records_both_hexapolar_and_cardinal_hits():
    cooke = _load_lens(COOKE_PATH)
    # all_non_stop with margins
    res = compute_apertures(
        cooke,
        AutoAperture(
            rings=12,
            clear_margin_pct=5.0,
            clear_margin_mm=0.2,
            mech_margin_mm=0.5,
            scope="all_non_stop",
            update_mech=True,
        ),
    )
    cand = Lens.model_validate(res["lens"])
    rows = {r["surface"]: r for r in res["rows"]}
    # Stop (S4) must remain unchanged and protected
    assert cand.surfaces[3].stop is True
    assert cand.surfaces[3].clear == pytest.approx(cooke.surfaces[3].clear)
    assert rows[4]["updated"] is False
    # Non-stop surfaces updated to auto with exact margin formula
    for sn in (1, 2, 3, 5, 6):
        row = rows[sn]
        assert row["updated"] is True
        expected_clear = round(row["ray_max_mm"] * 1.05 + 0.2, 6)
        assert row["new_clear_mm"] == pytest.approx(expected_clear)
        assert cand.surfaces[sn - 1].clear_mode == "auto"

    # Compare rings=3 (sparse hexapolar) vs cardinal-only marginal rays on S1:
    # Cardinal Px/Py = ±1 must ensure ray_max is at least the marginal ray height
    sparse = compute_apertures(
        cooke, AutoAperture(rings=3, scope="all_non_stop", update_mech=False)
    )
    dense = compute_apertures(
        cooke, AutoAperture(rings=16, scope="all_non_stop", update_mech=False)
    )
    s1_sparse = sparse["rows"][0]["ray_max_mm"]
    s1_dense = dense["rows"][0]["ray_max_mm"]
    assert s1_sparse > 0
    assert abs(s1_dense - s1_sparse) / s1_dense < 0.05

    # auto_only preserves fixed surfaces
    mixed_data = cooke.model_dump()
    mixed_data["surfaces"][0]["clear_mode"] = "auto"
    mixed_data["surfaces"][0]["clear"] = 12.0
    mixed = Lens.model_validate(mixed_data)
    res_auto = compute_apertures(mixed, AutoAperture(rings=12, scope="auto_only"))
    cand_auto = Lens.model_validate(res_auto["lens"])
    assert cand_auto.surfaces[0].clear != pytest.approx(12.0)
    assert cand_auto.surfaces[1].clear == pytest.approx(cooke.surfaces[1].clear)
    assert cand_auto.surfaces[5].clear == pytest.approx(cooke.surfaces[5].clear)

    # clear solve protects surface from overwrite
    solve_data = cooke.model_dump()
    solve_data["solves"] = [
        {
            "surface": 5,
            "parameter": "clear",
            "kind": "pickup",
            "source": 1,
            "factor": 0.9,
            "offset": 0.0,
        }
    ]
    solved = Lens.model_validate(solve_data)
    res_solve = compute_apertures(solved, AutoAperture(rings=12, scope="all_non_stop"))
    assert res_solve["rows"][4]["updated"] is False
    assert "求解" in res_solve["rows"][4]["note"]

    # Check element mech updated with mech_margin_mm
    elems = {tuple(e["surfaces"]): e for e in res["elements"]}
    for pair in ((1, 2), (3, 4), (5, 6)):
        assert elems[pair]["mech_mm"] == pytest.approx(
            round(elems[pair]["clear_max_mm"] + 0.5, 6)
        )

    # Sag-domain overflow raises ValueError explicitly
    tight_data = {
        "name": "sag-overflow",
        "epd": 10.0,
        "wavelengths": [550.0],
        "fields": [0.0],
        "surfaces": [
            {"radius": 5.2, "gap": 8.0, "n": 1.5, "clear": 4.8},
            {"radius": None, "gap": 10.0, "n": 1.0, "clear": 4.8, "stop": True},
        ],
    }
    tight = Lens.model_validate(tight_data)
    with pytest.raises(ValueError, match="有效半径上限"):
        compute_apertures(
            tight,
            AutoAperture(rings=8, clear_margin_mm=1.0, scope="all_non_stop"),
        )


def test_zmx_mcsd_and_diam_flag_round_trip():
    base = _load_lens(COOKE_PATH)
    data = base.model_dump()
    data["surfaces"][0]["clear_mode"] = "auto"
    data["surfaces"][0]["mech"] = 9.75
    data["surfaces"][1]["clear_mode"] = "fixed"
    data["surfaces"][1]["mech"] = 9.75
    data["surfaces"][4]["clear_mode"] = "auto"
    data["surfaces"][4]["mech"] = 7.8
    lens = Lens.model_validate(data)

    exported = export_zmx(lens, 0)
    raw = base64.b64decode(exported["zmx"])
    reimported = convert_zmx(raw, "cooke_roundtrip")
    got = Lens.model_validate(reimported["candidate"])

    assert got.surfaces[0].clear_mode == "auto"
    assert got.surfaces[0].mech == pytest.approx(9.75, rel=1e-9)
    assert got.surfaces[1].clear_mode == "fixed"
    assert got.surfaces[1].mech == pytest.approx(9.75, rel=1e-9)
    assert got.surfaces[4].clear_mode == "auto"
    assert got.surfaces[4].mech == pytest.approx(7.8, rel=1e-9)


def test_diffraction_preserves_requested_pupil_and_fft_grid():
    dg = _load_lens(DOUBLE_GAUSS_PATH)
    out = diffraction(dg, Diffraction(line=0, field_deg=0.0, grid=128), detail=False)
    assert out["pupil_grid"] == 128
    assert out["fft_grid"] == 256


def test_cooke_triplet_fft_mtf_matches_opticstudio_reference():
    cooke = _load_lens(COOKE_PATH)
    # Use single-wavelength 550 nm prescription for direct comparison with Issue #710
    data = cooke.model_dump()
    data["wavelengths"] = [550.0]
    cooke_550 = Lens.model_validate(data)

    lines = trace(
        cooke_550,
        rings=12,
        frequency=40.0,
        grid=128,
        extra_frequencies=(20.0, 60.0),
    )
    line = lines[0]
    assert line["pupil_grid"] == 128
    assert line["fft_grid"] == 256

    max_err = 0.0
    for f_row in line["fields"]:
        angle = f_row["field_deg"]
        ref = OPTICSTUDIO_COOKE_550[angle]
        t_vals = {
            40: f_row["mtf"]["T"]["value"],
            **{s["frequency"]: s["value"] for s in f_row["mtf"]["T"]["samples"]},
        }
        s_vals = {
            40: f_row["mtf"]["S"]["value"],
            **{s["frequency"]: s["value"] for s in f_row["mtf"]["S"]["samples"]},
        }
        for freq, (ref_t, ref_s) in ref.items():
            err_t = abs(t_vals[freq] - ref_t)
            err_s = abs(s_vals[freq] - ref_s)
            max_err = max(max_err, err_t, err_s)
            if angle == 20.0 and freq == 40:
                assert err_t < 0.006, f"20° @ 40 T={t_vals[freq]:.4f} vs {ref_t}"
    assert max_err < 0.008, f"max MTF diff {max_err:.4f} >= 0.008"

    # 用同一组 OpticStudio 参考值检查列映射，故意反转视场和方向顺序。
    order = [(angle, k) for angle in reversed(cooke_550.fields) for k in (1, 0)]
    frame = dict(index=[20, 40, 60],
                 columns=[[f"视场：{angle:.2f} (度)", ("子午", "弧矢")[k]] for angle, k in order],
                 data=[[OPTICSTUDIO_COOKE_550[angle][freq][k] for angle, k in order] for freq in (20, 40, 60)])
    native = dict(lines=lines, polarization=cooke_550.polarization)
    comparison = dict(args={"frequency": 40}, options={"wavelength": None}, prescription_checked=True,
                      field_points=[cooke_550.field_info(i) for i in range(len(cooke_550.fields))],
                      fft_mtf={"data": frame})
    paired = _fft_mtf_comparison(native, comparison)
    assert max(abs(r["delta"]) for r in paired["rows"]) == pytest.approx(max(
        abs(f["mtf"][axis]["value"] - OPTICSTUDIO_COOKE_550[f["field_deg"]][40][k])
        for f in line["fields"] for k, axis in enumerate(("T", "S"))))
    assert paired["weakest"]["zemax"]["zemax"] == OPTICSTUDIO_COOKE_550[20.0][40][0]
    frame["data"][1][1] = None
    assert "weakest" not in _fft_mtf_comparison(native, comparison)
    comparison["args"]["frequency"] = 61
    assert "未外推" in _fft_mtf_comparison(native, comparison)["reason"]


def test_double_gauss_grid128_converges_to_grid256():
    dg = _load_lens(DOUBLE_GAUSS_PATH)
    res_128 = trace(dg, rings=8, frequency=50.0, grid=128)[0]
    res_256 = trace(dg, rings=8, frequency=50.0, grid=256)[0]
    assert res_128["pupil_grid"] == 128
    assert res_256["pupil_grid"] == 256
    t_128 = res_128["fields"][0]["mtf"]["T"]["value"]
    t_256 = res_256["fields"][0]["mtf"]["T"]["value"]
    assert abs(t_128 - t_256) < 0.004, f"grid=128 ({t_128:.5f}) vs 256 ({t_256:.5f})"


def test_analyze_lens_polychromatic_mtf_and_ts_inversion():
    cooke = _load_lens(COOKE_PATH)
    rings = 8
    payload = analyze_lens(
        cooke,
        rings=rings,
        frequency=20.0,
        maximum_frequency=70.0,
        grid=128,
        detail=True,
        include_mtf_curves=True,
    )
    assert "polychromatic_mtf" in payload
    poly = payload["polychromatic_mtf"]
    assert poly["pupil_grid"] == 128
    assert poly["fft_grid"] == 256

    # Match standalone polychromatic() to < 1e-10 across all fields
    for f_row in poly["fields"]:
        angle = f_row["field_deg"]
        standalone = polychromatic(cooke, angle, [20.0, 60.0], rings=rings, grid=128)
        assert f_row["mtf"]["T"]["value"] == pytest.approx(
            standalone["mtf"]["T"][0], abs=1e-10
        )
        assert f_row["mtf"]["S"]["value"] == pytest.approx(
            standalone["mtf"]["S"][0], abs=1e-10
        )
        # Smooth 1 lp/mm curve spacing
        freqs = np.asarray(f_row["mtf"]["T"]["frequency"])
        assert freqs[-1] == 70
        assert f_row["mtf"]["T"]["at_lp_mm"] == 20
        assert [r["at_lp_mm"] for r in f_row["mtf"]["T"]["adjacent_otf"]] == [19, 21]
        assert len(freqs) > 50
        assert np.all(np.diff(freqs) <= 1.0 + 1e-9)

    # Reproduce CookeTriplet 20° T/S inversion: mono 550 nm (T > S) -> poly (S > T)
    mono_550_20 = payload["lines"][1]["fields"][2]["mtf"]
    poly_20 = poly["fields"][2]["mtf"]
    assert mono_550_20["T"]["value"] > mono_550_20["S"]["value"]
    assert poly_20["S"]["value"] > poly_20["T"]["value"]
    for reading in [*mono_550_20.values(), *poly_20.values()]:
        otf = complex(reading["otf_real"], reading["otf_imag"])
        assert abs(otf) == pytest.approx(reading["value"])
        assert np.angle(otf, deg=True) == pytest.approx(reading["phase_deg"])

    weakest = min((c["value"], f["field_number"], axis)
                  for f in poly["fields"] for axis, c in f["mtf"].items())
    for lines in (payload["lines"], payload["lines"] * 10):
        brief = json.loads(tool_content("analyze", dict(payload, lines=lines)))
        visible = brief["polychromatic_mtf"]
        assert visible["wavelength_weights"] == poly["wavelength_weights"]
        assert visible["missing_mtf"] == 0
        assert tuple(visible["min_mtf"][k] for k in ("value", "field_number", "axis")) == weakest
        for f, original in zip(visible["fields"], poly["fields"], strict=True):
            for axis, curve in f["mtf"].items():
                assert "modulation" not in curve
                assert curve["otf_real"] == original["mtf"][axis]["otf_real"]
    assert "modulation" in poly_20["S"]

    # Single-wavelength lens omits polychromatic_mtf
    dg = _load_lens(DOUBLE_GAUSS_PATH)
    dg_payload = analyze_lens(dg, rings=8, frequency=50.0, grid=128)
    assert "polychromatic_mtf" not in dg_payload

    # Non-coaxial lens rejects coaxial FFT MTF
    tilted_data = {
        "name": "tilted-test",
        "epd": 10.0,
        "wavelengths": [550.0],
        "fields": [0.0],
        "surfaces": [
            {"surface_type": "coordinate_break", "gap": 0.0, "tilt_x_deg": 5.0},
            {"radius": 50.0, "gap": 5.0, "n": 1.5, "clear": 10.0, "stop": True},
            {"radius": -50.0, "gap": 45.0, "n": 1.0, "clear": 10.0},
        ],
    }
    tilted = Lens.model_validate(tilted_data)
    with pytest.raises(ValueError, match="同轴"):
        analyze_lens(tilted, rings=8, frequency=20.0, grid=128)


def test_polychromatic_diagnosis_uses_observation_frequency_in_every_configuration():
    lens = _load_lens(COOKE_PATH).model_copy(update={"wavelength_weights": [1., 3., 2.]})
    before = lens.model_dump()
    gap = lens.surfaces[-1].gap
    # 评价方案在 40 lp/mm 设单色硬限。复色诊断独立观察 20 lp/mm。
    plan = dict(limits=dict(frequency_lp_mm=40, min_mtf=1, verification_rings=8,
                            configurations=[dict(name="缩小入瞳", aperture=9, min_ray_fraction=0.98)]),
                variables=[dict(surface=len(lens.surfaces), parameter="gap", lower=gap, upper=gap+0.2)])
    result = execute("diagnose", dict(plan=plan, polychromatic=True, frequency_lp_mm=20, grid=128), lens)
    assert result["metric"] == "polychromatic_mtf"
    assert "wavelength_nm" not in result["worst"]
    assert result["violations"] and result["recommended"] is None
    assert len(result["trials"]) == 1

    def reference(current):
        values = {}
        for name, diameter in (("基准", current.epd), ("缩小入瞳", 9.)):
            optic = current.model_copy(update={"epd": diameter})
            for number, angle in enumerate(current.fields, 1):
                # 独立单场路径直接追迹每色 PSF，再在公共像面叠加。
                pair = polychromatic(optic, angle, [20.], rings=8, grid=128)["mtf"]
                for axis in ("T", "S"):
                    values[name, number, axis] = pair[axis][0]
        return values

    original = reference(lens)
    assert {(r["configuration"], r["field_number"], r["axis"]): r["value"]
            for r in result["readings"]} == pytest.approx(original, abs=1e-10)
    worst = result["worst"]
    assert worst["value"] == pytest.approx(min(original.values()), abs=1e-10)
    assert result["min_ray_fraction"] == (1 if worst["configuration"] == "基准" else 0.98)
    evidence = result["evidence"]
    sources = evidence["sources"]
    assert [row["condition"]["wavelength_nm"] for row in evidence["by_wavelength"]] == lens.wavelengths
    assert sum(s["fraction"] for s in sources) == pytest.approx(1)
    for axis in ("T", "S"):
        reading = evidence["mtf"][axis]
        combined = sum(complex(s[axis]["weighted_real"], s[axis]["weighted_imag"]) for s in sources)
        assert combined == pytest.approx(complex(reading["otf_real"], reading["otf_imag"]), abs=1e-12)
        assert abs(combined) == pytest.approx(worst[axis], abs=1e-12)
        assert worst[axis] <= reading["aligned_limit"] + 1e-12
    brief = json.loads(tool_content("diagnose", result))
    assert [s["wavelength_nm"] for s in brief["sources"]] == lens.wavelengths
    assert "seidel" not in brief and len(brief["field_mtf"]) == len(lens.fields)

    trial, = result["trials"]
    changed = lens.model_dump()
    changed["surfaces"][-1]["gap"] = trial["value"]
    after = reference(Lens.model_validate(changed))
    for axis in ("T", "S"):
        value = after[worst["configuration"], worst["field_number"], axis]
        assert trial["original_field"][axis] == pytest.approx(value, abs=1e-10)
    assert trial["gain"] == pytest.approx(min(after.values()) - min(original.values()), abs=1e-10)
    assert lens.model_dump() == before


def test_polychromatic_diagnosis_rejects_missing_spectral_conditions():
    lens = _load_lens(COOKE_PATH)
    with pytest.raises(ValueError, match="frequency_lp_mm"):
        execute("diagnose", {"polychromatic": True}, lens)
    with pytest.raises(ValueError, match="至少两条谱线"):
        execute("diagnose", {"polychromatic": True, "frequency_lp_mm": 20}, _load_lens(SINGLET_PATH))
    with pytest.raises(ValueError, match="复色 MTF.*缺测"):
        execute("diagnose", {"polychromatic": True, "frequency_lp_mm": 1e6}, lens)


def test_http_endpoints_analyze_auto_apertures_and_text_report():
    client = TestClient(app)
    assert client.get("/").status_code == 200
    js = client.get("/text-report.js")
    assert js.status_code == 200
    assert "formatAnalysisText" in js.text

    cooke = json.loads(COOKE_PATH.read_text(encoding="utf-8"))
    r_analyze = client.post(
        "/api/tool/analyze",
        json={"lens": cooke, "args": {"rings": 8, "frequency": 20.0, "grid": 128}},
    )
    assert r_analyze.status_code == 200, r_analyze.text
    body = r_analyze.json()
    assert "polychromatic_mtf" in body
    assert body["polychromatic_mtf"]["pupil_grid"] == 128
    assert body["polychromatic_mtf"]["fft_grid"] == 256

    r_ap = client.post(
        "/api/tool/auto_apertures",
        json={
            "lens": cooke,
            "args": {
                "rings": 8,
                "clear_margin_pct": 0.0,
                "clear_margin_mm": 0.0,
                "mech_margin_mm": 0.5,
                "scope": "all_non_stop",
                "update_mech": True,
            },
        },
    )
    assert r_ap.status_code == 200, r_ap.text
    ap_body = r_ap.json()
    assert len(ap_body["elements"]) == 3
    assert len(ap_body["rows"]) == 6

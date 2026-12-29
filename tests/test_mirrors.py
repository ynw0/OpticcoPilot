import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.aberrations import (
    Aberrations,
    Diffraction,
    SingleRay,
    Wavefront,
    aberrations,
    diffraction,
    single_ray,
    wavefront,
    yni_contributions,
    zernike,
)
from opticcopilot.api import app
from opticcopilot.design import (
    Deviation,
    Limits,
    Optimization,
    Tolerance,
    Variable,
    optimize,
    summary,
    tolerance,
)
from opticcopilot.diagnosis import Diagnosis, diagnose
from opticcopilot.engineering import Engineering, engineering
from opticcopilot.engines import compare, ghosts
from opticcopilot.imaging import polychromatic, trace
from opticcopilot.model import (
    Lens,
    first_order,
    glass_indices,
    minimum_gap,
    propagation_signs,
    surface_frames,
)
from opticcopilot.pupil import pupil_boundary
from opticcopilot.reporting import ReportSpec, professional_report
from opticcopilot.spot_analysis import StandardSpot, standard_spot
from opticcopilot.tools import execute
from opticcopilot.wave_optics import WaveOptics, wave_optics
from opticcopilot.zmx_export import export_zmx
from opticcopilot.zoom import ZoomSweep, zoom_sweep


def _parabolic_mirror(gap=-50.0, epd=20.0, fields=(0.0, 5.0)):
    return Lens.model_validate(
        {
            "name": "parabolic-mirror",
            "epd": epd,
            "wavelengths": [550.0],
            "fields": list(fields),
            "surfaces": [
                {
                    "radius": -100.0,
                    "conic": -1.0,
                    "gap": gap,
                    "n": "MIRROR",
                    "clear": 25.0,
                    "stop": True,
                }
            ],
        }
    )


def _cassegrain(aperture_type="EPD", epd=40.0, aperture_value=None, stop_clear=50.0):
    # Classical stigmatic Cassegrain: f1 = 100 mm (R1=-200, k1=-1), d = 70 mm,
    # M2 R2 = -80 mm -> m = 4, EFL = +400 mm, BFL = +120 mm, k2 = -((m+1)/(m-1))^2 = -25/9.
    return Lens.model_validate(
        {
            "name": "classical-cassegrain",
            "aperture_type": aperture_type,
            "epd": epd if aperture_type == "EPD" else None,
            "aperture_value": aperture_value,
            "wavelengths": [550.0],
            "fields": [0.0, 0.25],
            "surfaces": [
                {
                    "radius": -200.0,
                    "conic": -1.0,
                    "gap": -70.0,
                    "n": "mirror",
                    "clear": stop_clear,
                    "stop": True,
                },
                {
                    "radius": -80.0,
                    "conic": -((5.0 / 3.0) ** 2),
                    "gap": 120.0,
                    "n": "mirror",
                    "clear": 20.0,
                },
            ],
        }
    )


def _mangin_mirror():
    return Lens.model_validate(
        {
            "name": "mangin-nbk7",
            "epd": 20.0,
            "wavelengths": [486.13, 587.56, 656.27],
            "fields": [0.0, 2.0],
            "surfaces": [
                {
                    "radius": -200.0,
                    "gap": 10.0,
                    "n": "schott:N-BK7",
                    "clear": 25.0,
                    "stop": True,
                },
                {
                    "radius": -150.0,
                    "gap": 1.0,  # placeholder overwritten by pickup S2.gap = -S1.gap
                    "n": "mirror",
                    "clear": 25.0,
                },
                {
                    "radius": -100.0,  # placeholder overwritten by pickup S3.radius = S1.radius
                    "gap": 1.0,  # placeholder overwritten by paraxial focus
                    "n": 1.0,
                    "clear": 25.0,
                },
            ],
            "solves": [
                {
                    "kind": "pickup",
                    "surface": 2,
                    "parameter": "gap",
                    "source": 1,
                    "factor": -1.0,
                },
                {
                    "kind": "pickup",
                    "surface": 3,
                    "parameter": "radius",
                    "source": 1,
                    "factor": 1.0,
                },
                {
                    "kind": "paraxial_focus",
                    "surface": 3,
                    "parameter": "gap",
                    "wavelength_nm": 587.56,
                },
            ],
        }
    )


def _analytic_abcd(surfaces_spec):
    """Independent signed-index paraxial transfer matrix for validation."""
    m = np.eye(2, dtype=float)
    n_prev = 1.0
    direction = 1
    for radius, gap, n_val, is_mirror in surfaces_spec:
        if is_mirror:
            direction = -direction
        n_eff = direction * n_val
        power = (n_eff - n_prev) / radius if radius is not None else 0.0
        refract = np.array([[1.0, 0.0], [-power, 1.0]], dtype=float)
        m = refract @ m
        if gap is not None:
            transfer = np.array([[1.0, gap / n_eff], [0.0, 1.0]], dtype=float)
            m = transfer @ m
        n_prev = n_eff
    return m, direction


def test_parabolic_mirror_analytic_imaging_opl_and_solves():
    lens = _parabolic_mirror()
    assert lens.surfaces[0].n == "mirror"
    assert lens.surfaces[0].is_mirror
    assert lens.is_coaxial
    assert lens.has_mirrors
    assert propagation_signs(lens) == [-1]

    fo = first_order(lens, 0)
    assert fo["efl_mm"] == pytest.approx(-50.0, abs=1e-12)
    assert fo["bfl_mm"] == pytest.approx(-50.0, abs=1e-12)

    # Analytic clearance at rim r=25: z_sag = r^2 / (2R) = -3.125 mm; distance to z=-50 is 46.875 mm.
    clearance = minimum_gap(lens, 1)
    assert clearance["height_mm"] == pytest.approx(25.0, abs=1e-9)
    assert clearance["mm"] == pytest.approx(46.875, abs=1e-12)

    # Analytic vector reflection law & Fermat constant OPL = 50.0 mm across pupil.
    for px, py in [(0.0, 0.0), (0.0, 0.5), (0.0, 1.0), (0.6, -0.8)]:
        ray = single_ray(lens, SingleRay(line=0, field_deg=0.0, px=px, py=py))
        assert ray["arrived"] is True
        assert ray["has_mirrors"] is True
        s1, img = ray["path"]
        assert s1["surface_type"] == "mirror"
        assert s1["index_before"] == pytest.approx(1.0, abs=1e-14)
        assert s1["index_after"] == pytest.approx(1.0, abs=1e-14)
        assert s1["propagation_sign"] == -1

        x_hit, y_hit, z_hit = s1["xyz_mm"]
        assert x_hit == pytest.approx(10.0 * px, abs=1e-11)
        assert y_hit == pytest.approx(10.0 * py, abs=1e-11)
        assert z_hit == pytest.approx(-(x_hit**2 + y_hit**2) / 200.0, abs=1e-11)

        d_in = np.array(s1["incoming_lmn"])
        n_vec = np.array(s1["normal"])
        d_out = np.array(s1["lmn"])
        np.testing.assert_allclose(
            d_out, d_in - 2.0 * np.dot(d_in, n_vec) * n_vec, atol=1e-12
        )

        np.testing.assert_allclose(img["xyz_mm"], [0.0, 0.0, -50.0], atol=1e-11)
        assert img["opl_mm"] == pytest.approx(50.0, abs=1e-11)

    # Full trace: diffraction-limited on axis, accurate chief ray angle off axis.
    traced = trace(lens, rings=6, frequency=50.0, with_distortion=True, detail=True)[0]
    assert traced["has_mirrors"] is True
    assert traced["efl_mm"] == pytest.approx(-50.0, abs=1e-12)
    assert traced["bfl_mm"] == pytest.approx(-50.0, abs=1e-12)
    f0, f5 = traced["fields"]
    assert f0["rms_um"] < 1e-8
    assert f0["arrived"] == f0["launched"]
    # Diffraction-limited MTF at 50 lp/mm for F/2.5 at 550 nm:
    cutoff = 1.0 / (550e-6 * 2.5)
    nu = 50.0 / cutoff
    ideal_mtf = (2.0 / math.pi) * (math.acos(nu) - nu * math.sqrt(1.0 - nu**2))
    assert f0["mtf"]["T"]["value"] == pytest.approx(ideal_mtf, abs=0.025)
    assert f0["mtf"]["S"]["value"] == pytest.approx(ideal_mtf, abs=0.025)
    # Chief ray at 5° reflects from vertex with exact angle 5° (not 175°),
    # exact height 50 * tan(5°), and zero distortion (stop at vertex).
    assert f5["chief"]["angle_deg"] == pytest.approx(5.0, abs=1e-10)
    assert abs(f5["chief"]["height_mm"]) == pytest.approx(
        50.0 * math.tan(math.radians(5.0)), abs=1e-10
    )
    assert f5["distortion_pct"] == pytest.approx(0.0, abs=1e-9)

    # Coaxial wavefront, diffraction PSF, aberrations, Zernike, and standard spot.
    wf = wavefront(lens, Wavefront(line=0, field_deg=0.0, rings=6), False)
    assert wf["rms_waves"] < 1e-8
    assert wf["pv_waves"] < 1e-8

    diff = diffraction(lens, Diffraction(line=0, field_deg=0.0, grid=64), False)
    assert diff["strehl"] > 0.999

    ab = aberrations(lens, Aberrations(line=0))
    assert len(ab["fans"]) == 2
    assert max(abs(v) for v in ab["fans"][0]["tangential_um"] if v is not None) < 1e-8

    zk = zernike(lens, Wavefront(line=0, field_deg=0.0, rings=6), False)
    assert max(abs(c["waves"]) for c in zk["coefficients"]) < 1e-8

    spot = standard_spot(
        lens,
        StandardSpot(line=0, distribution="hexapolar", sampling=4, compare_os=True),
        False,
    )
    assert spot["fields"][0]["rms_um"] < 1e-8
    assert "纯透射系统" in spot["comparison_error"]

    # ParaxialFocus solve overwrites even a positive placeholder gap to -50.0 mm.
    solved = Lens.model_validate(
        {
            "name": "parabolic-solved",
            "epd": 20.0,
            "wavelengths": [550.0],
            "fields": [0.0],
            "surfaces": [
                {
                    "radius": -100.0,
                    "conic": -1.0,
                    "gap": 10.0,
                    "n": "mirror",
                    "clear": 25.0,
                    "stop": True,
                }
            ],
            "solves": [
                {
                    "kind": "paraxial_focus",
                    "surface": 1,
                    "parameter": "gap",
                    "wavelength_nm": 550.0,
                }
            ],
        }
    )
    assert solved.surfaces[0].gap == pytest.approx(-50.0, abs=1e-12)


def test_cassegrain_two_mirror_paraxial_aperture_modes_and_opl():
    lens = _cassegrain()
    assert propagation_signs(lens) == [-1, 1]

    fo = first_order(lens, 0)
    assert fo["efl_mm"] == pytest.approx(400.0, abs=1e-11)
    assert fo["bfl_mm"] == pytest.approx(120.0, abs=1e-11)

    # Stigmatic classical Cassegrain: all on-axis rays hit (0, 0, +50) with constant OPL = 190.0 mm.
    for px, py in [(0.0, 0.0), (0.0, 0.7), (0.6, 0.8)]:
        ray = single_ray(lens, SingleRay(line=0, field_deg=0.0, px=px, py=py))
        assert ray["arrived"] is True
        s1, s2, img = ray["path"]
        assert s1["propagation_sign"] == -1
        assert s2["propagation_sign"] == 1
        assert img["propagation_sign"] == 1
        np.testing.assert_allclose(img["xyz_mm"], [0.0, 0.0, 50.0], atol=1e-10)
        assert img["opl_mm"] == pytest.approx(190.0, abs=1e-10)

    # Verify all four coaxial aperture types yield the same 40 mm EPD on the f/10 Cassegrain.
    for cfg in [
        _cassegrain(aperture_type="EPD", epd=40.0),
        _cassegrain(aperture_type="imageFNO", aperture_value=10.0),
        _cassegrain(aperture_type="workingFNO", aperture_value=10.0),
        _cassegrain(aperture_type="float_by_stop_size", stop_clear=20.0),
    ]:
        out = trace(cfg, rings=4)[0]
        assert out["epd_mm"] == pytest.approx(40.0, rel=1e-6)
        assert out["fields"][0]["rms_um"] < 1e-7


def test_mangin_catadioptric_medium_order_pickup_and_polychromatic():
    lens = _mangin_mirror()
    assert lens.is_coaxial
    assert lens.has_mirrors
    assert propagation_signs(lens) == [1, -1, -1]
    assert lens.surfaces[1].gap == pytest.approx(-10.0, abs=1e-12)
    assert lens.surfaces[2].radius == pytest.approx(-200.0, abs=1e-12)

    ns = glass_indices("schott:N-BK7", (486.13, 587.56, 656.27))
    for w_idx, n_glass in enumerate(ns):
        mat, final_sign = _analytic_abcd(
            [
                (-200.0, 10.0, n_glass, False),
                (-150.0, -10.0, n_glass, True),
                (-200.0, None, 1.0, False),
            ]
        )
        assert final_sign == -1
        expected_efl = -final_sign / mat[1, 0]
        expected_bfl = -final_sign * mat[0, 0] / mat[1, 0]
        fo = first_order(lens, w_idx)
        assert fo["efl_mm"] == pytest.approx(expected_efl, abs=1e-10)
        assert fo["bfl_mm"] == pytest.approx(expected_bfl, abs=1e-10)
        if w_idx == 1:
            assert lens.surfaces[2].gap == pytest.approx(expected_bfl, abs=1e-10)

    # Single-ray medium order & OPL check at d-line (587.56 nm).
    n_d = ns[1]
    ray = single_ray(lens, SingleRay(line=1, field_deg=0.0, px=0.0, py=0.8))
    assert ray["arrived"] is True
    s1, s2, s3, img = ray["path"]
    assert s1["index_before"] == pytest.approx(1.0, abs=1e-14)
    assert s1["index_after"] == pytest.approx(n_d, abs=1e-12)
    assert s1["propagation_sign"] == 1
    assert s2["surface_type"] == "mirror"
    assert s2["index_before"] == pytest.approx(n_d, abs=1e-12)
    assert s2["index_after"] == pytest.approx(n_d, abs=1e-12)
    assert s2["propagation_sign"] == -1
    assert s3["index_before"] == pytest.approx(n_d, abs=1e-12)
    assert s3["index_after"] == pytest.approx(1.0, abs=1e-14)
    assert s3["propagation_sign"] == -1

    # Verify cumulative OPL equals exact geometric segment lengths * local refractive index.
    p1 = np.array(s1["xyz_mm"])
    p2 = np.array(s2["xyz_mm"])
    p3 = np.array(s3["xyz_mm"])
    p4 = np.array(img["xyz_mm"])
    expected_opl = (
        p1[2]
        + n_d * np.linalg.norm(p2 - p1)
        + n_d * np.linalg.norm(p3 - p2)
        + 1.0 * np.linalg.norm(p4 - p3)
    )
    assert img["opl_mm"] == pytest.approx(expected_opl, abs=1e-11)

    # Polychromatic MTF runs cleanly across dispersive glass + mirror.
    poly = polychromatic(lens, field_deg=0.0, frequencies=[30.0], rings=4, grid=64)
    assert len(poly["sources"]) == 3
    assert poly["mtf"]["T"][0] > 0.0
    assert poly["mtf"]["S"][0] > 0.0


def test_folded_45_deg_mirror_two_conventions_equivalent():
    # Convention A (classic Zemax): CB(+45°,0) -> Mirror(0) -> CB(+45°,-20) -> Lens(-50,-5,1.5) -> Exit(+50,-50,1.0)
    zemax_fold = Lens.model_validate(
        {
            "name": "fold-45-zemax",
            "epd": 8.0,
            "wavelengths": [550.0],
            "fields": [0.0, 3.0],
            "surfaces": [
                {"radius": None, "gap": 0.0, "n": 1.0, "clear": 15.0, "stop": True},
                {"surface_type": "coordinate_break", "gap": 0.0, "tilt_x_deg": 45.0},
                {"radius": None, "gap": 0.0, "n": "mirror", "clear": 20.0},
                {"surface_type": "coordinate_break", "gap": -20.0, "tilt_x_deg": 45.0},
                {"radius": -50.0, "gap": -5.0, "n": 1.5, "clear": 15.0},
                {"radius": 50.0, "gap": -50.0, "n": 1.0, "clear": 15.0},
            ],
        }
    )
    # Convention B (flipped local +Z along reflected beam): CB(-135°,+20) -> Lens(+50,+5,1.5) -> Exit(-50,+50,1.0)
    flipped_fold = Lens.model_validate(
        {
            "name": "fold-45-flipped-z",
            "epd": 8.0,
            "wavelengths": [550.0],
            "fields": [0.0, 3.0],
            "surfaces": [
                {"radius": None, "gap": 0.0, "n": 1.0, "clear": 15.0, "stop": True},
                {"surface_type": "coordinate_break", "gap": 0.0, "tilt_x_deg": 45.0},
                {"radius": None, "gap": 0.0, "n": "mirror", "clear": 20.0},
                {"surface_type": "coordinate_break", "gap": 20.0, "tilt_x_deg": -135.0},
                {"radius": 50.0, "gap": 5.0, "n": 1.5, "clear": 15.0},
                {"radius": -50.0, "gap": 50.0, "n": 1.0, "clear": 15.0},
            ],
        }
    )
    assert not zemax_fold.is_coaxial and zemax_fold.has_mirrors
    assert not flipped_fold.is_coaxial and flipped_fold.has_mirrors

    # Axial ray hits 45° mirror at origin and reflects straight along +Y: (0, 1, 0).
    axial_a = single_ray(zemax_fold, SingleRay(line=0, field_deg=0.0, px=0.0, py=0.0))
    assert axial_a["arrived"] is True
    mirror_row = axial_a["path"][2]
    assert mirror_row["surface_type"] == "mirror"
    assert mirror_row["incidence_deg"] == pytest.approx(45.0, abs=1e-11)
    np.testing.assert_allclose(mirror_row["lmn"], [0.0, 1.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(
        axial_a["path"][-1]["xyz_mm"], [0.0, 75.0, 0.0], atol=1e-11
    )
    # Exact OPL of axial ray: 20 (air) + 1.5 * 5 (glass) + 50 (air) = 77.5 mm.
    assert axial_a["path"][-1]["opl_mm"] == pytest.approx(77.5, abs=1e-11)

    # 3D skew off-axis ray must produce identical global intersections, directions, and OPL in both conventions.
    skew_a = single_ray(zemax_fold, SingleRay(line=0, field_deg=3.0, px=0.5, py=-0.4))
    skew_b = single_ray(flipped_fold, SingleRay(line=0, field_deg=3.0, px=0.5, py=-0.4))
    assert skew_a["arrived"] and skew_b["arrived"]
    for idx in (2, 4, 5, 6):
        np.testing.assert_allclose(
            skew_a["path"][idx]["xyz_mm"], skew_b["path"][idx]["xyz_mm"], atol=1e-11
        )
        np.testing.assert_allclose(
            skew_a["path"][idx]["lmn"], skew_b["path"][idx]["lmn"], atol=1e-12
        )
        assert skew_a["path"][idx]["opl_mm"] == pytest.approx(
            skew_b["path"][idx]["opl_mm"], abs=1e-11
        )

    tr_a = trace(zemax_fold, rings=4, detail=True)[0]
    tr_b = trace(flipped_fold, rings=4, detail=True)[0]
    assert (
        tr_a["coaxial"] is False
        and tr_a["has_mirrors"] is True
        and tr_a["efl_mm"] is None
    )
    assert tr_a["fields"][1]["rms_um"] == pytest.approx(
        tr_b["fields"][1]["rms_um"], rel=1e-9
    )


def test_off_axis_parabolic_mirror_90_deg_analytic_focus_and_opl():
    # 90° OAP: stop at z=0, parent parabola R=-100 (f=50) with vertex at (0, -100, +60).
    # Collimated beam centered on global (0, 0) strikes mirror at (0, 0, +10) with 45° slope
    # and reflects 90° along -Y to exact global focus (0, -100, +10).
    # Sensor plane sits at (0, -100, +10) tilted +90° around X so local Z points along -Y.
    oap = Lens.model_validate(
        {
            "name": "oap-90-deg",
            "epd": 20.0,
            "wavelengths": [550.0],
            "fields": [0.0],
            "surfaces": [
                {"radius": None, "gap": 60.0, "n": 1.0, "clear": 20.0, "stop": True},
                {
                    "radius": -100.0,
                    "conic": -1.0,
                    "gap": -50.0,
                    "n": "mirror",
                    "clear": 130.0,
                    "decenter_y_mm": -100.0,
                },
                {
                    "surface_type": "coordinate_break",
                    "gap": 0.0,
                    "decenter_y_mm": -100.0,
                    "tilt_x_deg": 90.0,
                },
            ],
        }
    )
    frames = surface_frames(oap)
    np.testing.assert_allclose(frames[-1].origin, [0.0, -100.0, 10.0], atol=1e-13)

    # Verify analytic focus (0, -100, +10) and exact constant OPL = 60 + 50 = 110.0 mm across 3D skew rays.
    for px, py in [(0.0, 0.0), (0.0, 1.0), (0.0, -1.0), (0.6, -0.8), (-0.7, 0.5)]:
        ray = single_ray(oap, SingleRay(line=0, field_deg=0.0, px=px, py=py))
        assert ray["arrived"] is True
        img = ray["path"][-1]
        np.testing.assert_allclose(img["xyz_mm"], [0.0, -100.0, 10.0], atol=1e-10)
        np.testing.assert_allclose(img["local_xyz_mm"], [0.0, 0.0, 0.0], atol=1e-10)
        assert img["opl_mm"] == pytest.approx(110.0, abs=1e-10)

    traced = trace(oap, rings=5, detail=True)[0]
    assert traced["coaxial"] is False
    assert traced["has_mirrors"] is True
    assert traced["fields"][0]["arrived"] == traced["fields"][0]["launched"]
    assert traced["fields"][0]["rms_um"] < 1e-8


def test_mirror_validation_transmissive_guards_and_http_api():
    # Single non-mirror surface rejected.
    with pytest.raises(ValueError, match="纯透射系统至少需要 2 个光学面"):
        Lens.model_validate(
            {
                "name": "one-refractive",
                "epd": 10.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {"radius": 50.0, "gap": 20.0, "n": 1.0, "clear": 10.0, "stop": True}
                ],
            }
        )

    # Coaxial positive gap after 1 mirror rejected.
    with pytest.raises(ValueError, match="反向传播空间"):
        _parabolic_mirror(gap=50.0)

    # Coaxial negative gap after 2 mirrors rejected.
    with pytest.raises(ValueError, match="轴向间隔必须大于 0"):
        Lens.model_validate(
            {
                "name": "bad-two-mirror",
                "epd": 20.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": -200.0,
                        "gap": -70.0,
                        "n": "mirror",
                        "clear": 30.0,
                        "stop": True,
                    },
                    {"radius": -80.0, "gap": -50.0, "n": "mirror", "clear": 15.0},
                ],
            }
        )

    # Mirror intersecting image plane at clear rim (sag = -3.125 mm, gap = -2.0 mm -> overlap!).
    with pytest.raises(ValueError, match="相交或间距无效"):
        _parabolic_mirror(gap=-2.0)

    # Mirror with non-ideal coating rejected.
    with pytest.raises(ValueError, match="理想反射"):
        Lens.model_validate(
            {
                "name": "fresnel-mirror",
                "epd": 20.0,
                "polarization": "unpolarized",
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": -100.0,
                        "gap": -50.0,
                        "n": "mirror",
                        "coating": "fresnel",
                        "clear": 25.0,
                        "stop": True,
                    }
                ],
            }
        )

    # Coordinate break with n="mirror" rejected.
    with pytest.raises(ValueError, match="不能设为反射面"):
        Lens.model_validate(
            {
                "name": "cb-mirror",
                "epd": 10.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": None,
                        "gap": 10.0,
                        "n": 1.0,
                        "clear": 15.0,
                        "stop": True,
                    },
                    {"surface_type": "coordinate_break", "gap": 0.0, "n": "mirror"},
                ],
            }
        )

    # Convex mirror with ParaxialFocus rejected (virtual focus has wrong sign).
    with pytest.raises(ValueError, match="传播方向不符"):
        Lens.model_validate(
            {
                "name": "convex-mirror",
                "epd": 10.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": 100.0,
                        "gap": -50.0,
                        "n": "mirror",
                        "clear": 15.0,
                        "stop": True,
                    }
                ],
                "solves": [
                    {
                        "kind": "paraxial_focus",
                        "surface": 1,
                        "parameter": "gap",
                        "wavelength_nm": 550.0,
                    }
                ],
            }
        )

    # Image space cannot end inside glass after reflecting inside glass without an exit surface.
    with pytest.raises(ValueError, match="像方介质的折射率必须为 1"):
        Lens.model_validate(
            {
                "name": "mirror-in-glass-no-exit",
                "epd": 10.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": None,
                        "gap": 10.0,
                        "n": 1.5,
                        "clear": 15.0,
                        "stop": True,
                    },
                    {"radius": -100.0, "gap": -50.0, "n": "mirror", "clear": 15.0},
                ],
            }
        )

    # Unsupported solve kind on reflective system rejected.
    with pytest.raises(ValueError, match="暂不支持反射系统"):
        Lens.model_validate(
            {
                "name": "mirror-edge-solve",
                "epd": 10.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": -100.0,
                        "gap": -50.0,
                        "n": "mirror",
                        "clear": 20.0,
                        "stop": True,
                    }
                ],
                "solves": [
                    {
                        "kind": "edge",
                        "surface": 1,
                        "parameter": "gap",
                        "target_mm": 10.0,
                    }
                ],
            }
        )

    # Transmissive-only modules explicitly reject reflective lenses.
    mirror = _parabolic_mirror()
    plan = Optimization(
        variables=[Variable(surface=1, parameter="gap", lower=-60.0, upper=-40.0)]
    )
    for fn in [
        lambda: compare(mirror),
        lambda: ghosts(mirror, 0, 1.0, 1.0, 2, False),
        lambda: export_zmx(mirror, 0),
        lambda: zoom_sweep(mirror, ZoomSweep(limits=Limits())),
        lambda: diagnose(mirror, Diagnosis(plan=plan)),
        lambda: engineering(mirror, Engineering(kind="vignetting")),
        lambda: pupil_boundary(mirror, 0, [0.0]),
        lambda: wave_optics(mirror, WaveOptics(kind="interferogram")),
        lambda: professional_report(mirror, ReportSpec()),
        lambda: summary(mirror, Limits()),
        lambda: optimize(mirror, plan),
        lambda: tolerance(
            mirror,
            Tolerance(
                deviations=[Deviation(surface=1, parameter="gap", sigma=0.01)],
                limits=Limits(),
                seed=1,
                trials=5,
            ),
        ),
        lambda: yni_contributions(mirror, 0, None),
        lambda: execute("compare", {}, mirror),
        lambda: execute("engineering", {"kind": "vignetting"}, mirror),
    ]:
        with pytest.raises(ValueError, match="纯透射系统"):
            fn()

    ray_tool = execute(
        "single_ray", {"line": 0, "field_deg": 0.0, "px": 0.0, "py": 0.5}, mirror
    )
    assert ray_tool["arrived"] is True
    assert ray_tool["has_mirrors"] is True

    # HTTP API smoke check.
    client = TestClient(app)
    payload = mirror.model_dump(mode="json")
    r_val = client.post("/api/validate", json=payload)
    assert r_val.status_code == 200
    assert r_val.json()["surfaces"][0]["n"] == "mirror"

    r_ray = client.post(
        "/api/tool/single_ray",
        json={
            "lens": payload,
            "args": {"line": 0, "field_deg": 0.0, "px": 0.0, "py": 0.5},
        },
    )
    assert r_ray.status_code == 200
    assert r_ray.json()["has_mirrors"] is True
    assert r_ray.json()["path"][0]["surface_type"] == "mirror"

    r_ana = client.post(
        "/api/tool/analyze",
        json={"lens": payload, "args": {"rings": 4, "frequency": 50.0}},
    )
    assert r_ana.status_code == 200
    assert r_ana.json()["lines"][0]["has_mirrors"] is True

    r_eng = client.post(
        "/api/tool/engineering",
        json={"lens": payload, "args": {"kind": "vignetting"}},
    )
    assert r_eng.status_code == 422
    assert "纯透射系统" in r_eng.json()["detail"]

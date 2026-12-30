import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.aberrations import (
    Aberrations,
    Diffraction,
    FieldSurvey,
    FocusSeries,
    Footprint,
    SingleRay,
    SpotMatrix,
    Wavefront,
    aberrations,
    diffraction,
    field_survey,
    footprint,
    single_ray,
    spot_matrix,
    through_focus,
    wavefront,
    zernike,
)
from opticcopilot.api import app
from opticcopilot.design import (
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
    minimum_gap,
    surface_frames,
    transfer_matrix,
)
from opticcopilot.pupil import pupil_boundary
from opticcopilot.reporting import ReportSpec, professional_report
from opticcopilot.spot_analysis import StandardSpot, standard_spot
from opticcopilot.tools import execute
from opticcopilot.wave_optics import WaveOptics, wave_optics
from opticcopilot.zmx_export import export_zmx


def _tilted_plate(
    tilt_x_deg=15.0, thickness=10.0, index=1.5, return_mode="orientation_xyz"
):
    return Lens.model_validate(
        {
            "name": "tilted-plate",
            "epd": 10.0,
            "wavelengths": [550.0],
            "fields": [0.0],
            "surfaces": [
                {
                    "surface_type": "coordinate_break",
                    "gap": 0.0,
                    "tilt_x_deg": tilt_x_deg,
                },
                {
                    "radius": None,
                    "gap": thickness,
                    "n": index,
                    "clear": 20.0,
                    "stop": True,
                },
                {
                    "radius": None,
                    "gap": 5.0,
                    "n": 1.0,
                    "clear": 20.0,
                },
                {
                    "surface_type": "coordinate_break",
                    "gap": 30.0,
                    "coord_return": return_mode,
                    "return_surface": 0,
                },
            ],
        }
    )


def test_tilted_plate_analytic_snell_and_frames():
    tilt_deg = 15.0
    d = 10.0
    n = 1.5
    lens = _tilted_plate(
        tilt_x_deg=tilt_deg, thickness=d, index=n, return_mode="orientation_xyz"
    )
    assert not lens.is_coaxial

    frames = surface_frames(lens)
    assert len(frames) == 5
    theta = math.radians(tilt_deg)
    # S2 sits at global origin rotated by Rx(15°); S3 sits at (0, -d sin15°, d cos15°).
    np.testing.assert_allclose(frames[1].origin, [0.0, 0.0, 0.0], atol=1e-14)
    np.testing.assert_allclose(
        frames[2].origin, [0.0, -d * math.sin(theta), d * math.cos(theta)], atol=1e-14
    )
    # S4 returns to global origin (0,0,0), I; image sits at (0, 0, 30), I.
    np.testing.assert_allclose(frames[3].origin, [0.0, 0.0, 0.0], atol=1e-14)
    np.testing.assert_allclose(frames[3].rotation, np.eye(3), atol=1e-14)
    np.testing.assert_allclose(frames[4].origin, [0.0, 0.0, 30.0], atol=1e-14)
    np.testing.assert_allclose(frames[4].rotation, np.eye(3), atol=1e-14)

    result = single_ray(lens, SingleRay(line=0, field_deg=0.0, px=0.0, py=0.0))
    assert result["arrived"] is True
    assert result["coaxial"] is False
    path = result["path"]
    assert len(path) == 5
    assert path[0]["surface_type"] == "coordinate_break"
    assert path[0]["xyz_mm"] is None
    assert path[3]["surface_type"] == "coordinate_break"

    # Analytic Snell's law in tilted plate:
    theta_p = math.asin(math.sin(theta) / n)
    y_loc_s3 = d * math.tan(theta_p)
    y_glob_s3 = y_loc_s3 * math.cos(theta) - d * math.sin(theta)
    z_glob_s3 = y_loc_s3 * math.sin(theta) + d * math.cos(theta)

    s2, s3, img = path[1], path[2], path[4]
    np.testing.assert_allclose(s2["xyz_mm"], [0.0, 0.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(s2["local_xyz_mm"], [0.0, 0.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(s2["local_normal"], [0.0, 0.0, 1.0], atol=1e-12)
    np.testing.assert_allclose(
        s2["normal"], [0.0, -math.sin(theta), math.cos(theta)], atol=1e-12
    )
    np.testing.assert_allclose(
        s2["local_incoming_lmn"], [0.0, math.sin(theta), math.cos(theta)], atol=1e-12
    )
    np.testing.assert_allclose(
        s2["local_lmn"], [0.0, math.sin(theta_p), math.cos(theta_p)], atol=1e-12
    )
    assert s2["incidence_deg"] == pytest.approx(tilt_deg, abs=1e-11)

    np.testing.assert_allclose(s3["xyz_mm"], [0.0, y_glob_s3, z_glob_s3], atol=1e-12)
    np.testing.assert_allclose(s3["local_xyz_mm"], [0.0, y_loc_s3, 0.0], atol=1e-12)
    np.testing.assert_allclose(s3["lmn"], [0.0, 0.0, 1.0], atol=1e-12)
    assert s3["incidence_deg"] == pytest.approx(math.degrees(theta_p), abs=1e-11)

    np.testing.assert_allclose(img["xyz_mm"], [0.0, y_glob_s3, 30.0], atol=1e-12)
    np.testing.assert_allclose(img["local_xyz_mm"], [0.0, y_glob_s3, 0.0], atol=1e-12)
    expected_opl = n * (d / math.cos(theta_p)) + (30.0 - z_glob_s3)
    assert img["opl_mm"] == pytest.approx(expected_opl, abs=1e-11)


def test_coordinate_break_order_inverse_and_return_modes():
    # Order=0 followed by exact Order=1 inverse returns to identity.
    lens = Lens.model_validate(
        {
            "name": "cb-inverse",
            "epd": 8.0,
            "wavelengths": [550.0],
            "fields": [0.0],
            "surfaces": [
                {
                    "surface_type": "coordinate_break",
                    "gap": 0.0,
                    "decenter_x_mm": 1.5,
                    "decenter_y_mm": -2.25,
                    "tilt_x_deg": 12.0,
                    "tilt_y_deg": -7.5,
                    "tilt_z_deg": 23.0,
                    "tilt_order": "decenter_then_tilt",
                },
                {"radius": None, "gap": 10.0, "n": 1.5, "clear": 20.0, "stop": True},
                {"radius": None, "gap": 5.0, "n": 1.0, "clear": 20.0},
                {"surface_type": "coordinate_break", "gap": -15.0},
                {
                    "surface_type": "coordinate_break",
                    "gap": 25.0,
                    "decenter_x_mm": -1.5,
                    "decenter_y_mm": 2.25,
                    "tilt_x_deg": -12.0,
                    "tilt_y_deg": 7.5,
                    "tilt_z_deg": -23.0,
                    "tilt_order": "tilt_then_decenter",
                },
            ],
        }
    )
    frames = surface_frames(lens)
    np.testing.assert_allclose(frames[4].origin, [0.0, 0.0, 0.0], atol=1e-13)
    np.testing.assert_allclose(frames[4].rotation, np.eye(3), atol=1e-13)
    np.testing.assert_allclose(frames[-1].origin, [0.0, 0.0, 25.0], atol=1e-13)
    np.testing.assert_allclose(frames[-1].rotation, np.eye(3), atol=1e-13)

    # Check orientation and orientation_xy return modes.
    tilt = math.radians(15.0)
    plate_orient = _tilted_plate(15.0, 10.0, 1.5, return_mode="orientation")
    f_orient = surface_frames(plate_orient)
    # After S2(gap=10) + S3(gap=5) along tilted Z, running vertex is (0, -15 sin15, 15 cos15).
    np.testing.assert_allclose(
        f_orient[3].origin,
        [0.0, -15.0 * math.sin(tilt), 15.0 * math.cos(tilt)],
        atol=1e-13,
    )
    np.testing.assert_allclose(f_orient[3].rotation, np.eye(3), atol=1e-13)
    np.testing.assert_allclose(
        f_orient[4].origin,
        [0.0, -15.0 * math.sin(tilt), 15.0 * math.cos(tilt) + 30.0],
        atol=1e-13,
    )

    plate_xy = _tilted_plate(15.0, 10.0, 1.5, return_mode="orientation_xy")
    f_xy = surface_frames(plate_xy)
    np.testing.assert_allclose(
        f_xy[3].origin, [0.0, 0.0, 15.0 * math.cos(tilt)], atol=1e-13
    )
    np.testing.assert_allclose(
        f_xy[4].origin, [0.0, 0.0, 15.0 * math.cos(tilt) + 30.0], atol=1e-13
    )


def test_decentered_sphere_analytic_intersection_and_snell():
    # S1 coaxial flat stop at z=0, S2 decentered sphere (dy=+2 mm, R=50 mm, n=1.5) at z=5 mm,
    # S3 coaxial flat exit at z=15 mm, image at z=45 mm.
    dy = 2.0
    R = 50.0
    n = 1.5
    lens = Lens.model_validate(
        {
            "name": "decentered-sphere",
            "epd": 8.0,
            "wavelengths": [550.0],
            "fields": [0.0],
            "surfaces": [
                {"radius": None, "gap": 5.0, "n": 1.0, "clear": 15.0, "stop": True},
                {"radius": R, "gap": 10.0, "n": n, "clear": 15.0, "decenter_y_mm": dy},
                {"radius": None, "gap": 30.0, "n": 1.0, "clear": 15.0},
            ],
        }
    )
    # Per-surface decenter does not shift S3 or image.
    frames = surface_frames(lens)
    np.testing.assert_allclose(frames[1].origin, [0.0, dy, 5.0], atol=1e-14)
    np.testing.assert_allclose(frames[2].origin, [0.0, 0.0, 15.0], atol=1e-14)
    np.testing.assert_allclose(frames[3].origin, [0.0, 0.0, 45.0], atol=1e-14)

    res = single_ray(lens, SingleRay(line=0, field_deg=0.0, px=0.0, py=0.0))
    assert res["arrived"] is True
    s2 = res["path"][1]
    sag = R - math.sqrt(R**2 - dy**2)
    ny = dy / R
    nz = math.sqrt(1.0 - ny**2)
    np.testing.assert_allclose(s2["xyz_mm"], [0.0, 0.0, 5.0 + sag], atol=1e-12)
    np.testing.assert_allclose(s2["local_xyz_mm"], [0.0, -dy, sag], atol=1e-12)
    np.testing.assert_allclose(s2["local_normal"], [0.0, ny, nz], atol=1e-12)
    np.testing.assert_allclose(s2["normal"], [0.0, ny, nz], atol=1e-12)
    sin_i = dy / R
    sin_t = sin_i / n
    assert s2["incidence_deg"] == pytest.approx(
        math.degrees(math.asin(sin_i)), abs=1e-11
    )
    # Vector Snell check: n1 * (d_in x n) == n2 * (d_out x n)
    lhs = np.cross(s2["incoming_lmn"], s2["normal"])
    rhs = n * np.cross(s2["lmn"], s2["normal"])
    np.testing.assert_allclose(lhs, rhs, atol=1e-12)
    assert math.degrees(
        math.asin(np.linalg.norm(np.cross(s2["lmn"], s2["normal"])))
    ) == pytest.approx(math.degrees(math.asin(sin_t)), abs=1e-11)


def test_3d_compound_tilted_asphere_vector_snell_and_frame_consistency():
    lens = Lens.model_validate(
        {
            "name": "compound-3d-asphere",
            "epd": 8.0,
            "wavelengths": [587.56],
            "fields": [0.0, 5.0],
            "surfaces": [
                {"radius": None, "gap": 4.0, "n": 1.0, "clear": 15.0, "stop": True},
                {
                    "radius": 60.0,
                    "conic": -0.5,
                    "a4": 1e-6,
                    "gap": 8.0,
                    "n": 1.52,
                    "clear": 15.0,
                    "decenter_x_mm": 0.6,
                    "decenter_y_mm": -0.4,
                    "tilt_x_deg": 7.0,
                    "tilt_y_deg": -5.0,
                    "tilt_z_deg": 18.0,
                },
                {
                    "radius": -80.0,
                    "gap": 50.0,
                    "n": 1.0,
                    "clear": 15.0,
                    "decenter_x_mm": -0.3,
                    "tilt_y_deg": 4.0,
                },
            ],
        }
    )
    frames = surface_frames(lens)
    res = single_ray(lens, SingleRay(line=0, field_deg=5.0, px=0.4, py=-0.3))
    assert res["arrived"] is True
    for idx, row in enumerate(res["path"]):
        frame = frames[idx]
        O, R = frame.origin, frame.rotation
        p_g = np.array(row["xyz_mm"])
        p_l = np.array(row["local_xyz_mm"])
        n_g = np.array(row["normal"])
        n_l = np.array(row["local_normal"])
        di_g = np.array(row["incoming_lmn"])
        di_l = np.array(row["local_incoming_lmn"])
        do_g = np.array(row["lmn"])
        do_l = np.array(row["local_lmn"])
        np.testing.assert_allclose(O + R @ p_l, p_g, atol=1e-12)
        np.testing.assert_allclose(R @ n_l, n_g, atol=1e-12)
        np.testing.assert_allclose(R @ di_l, di_g, atol=1e-12)
        np.testing.assert_allclose(R @ do_l, do_g, atol=1e-12)
        assert np.linalg.norm(n_l) == pytest.approx(1.0, abs=1e-13)
        if row["surface"] != "image":
            surf = lens.surfaces[idx]
            assert p_l[2] == pytest.approx(
                surf.sag(math.hypot(p_l[0], p_l[1])), abs=1e-11
            )
            n1 = row["index_before"]
            n2 = surf.index(0)
            np.testing.assert_allclose(
                n1 * np.cross(di_l, n_l), n2 * np.cross(do_l, n_l), atol=1e-12
            )
            np.testing.assert_allclose(
                n1 * np.cross(di_g, n_g), n2 * np.cross(do_g, n_g), atol=1e-12
            )


def test_tilted_image_plane_trace_local_spot_and_no_paraxial():
    # Parallel beam along +Z onto a 30° X-tilted image plane.
    # Ray bundle of EPD=10 mm has global y in [-5, +5] and x in [-5, +5].
    # On 30°-tilted sensor plane, local y stretches by 1/cos(30°), local x stays unchanged!
    tilt = 30.0
    lens = Lens.model_validate(
        {
            "name": "tilted-sensor",
            "epd": 10.0,
            "wavelengths": [550.0],
            "fields": [0.0],
            "surfaces": [
                {"radius": None, "gap": 10.0, "n": 1.0, "clear": 15.0, "stop": True},
                {"surface_type": "coordinate_break", "gap": 0.0, "tilt_x_deg": tilt},
            ],
        }
    )
    out = trace(lens, rings=4, detail=True)
    line = out[0]
    assert line["coaxial"] is False
    assert line["efl_mm"] is None
    assert line["bfl_mm"] is None
    assert line["abcd"] is None
    spots = np.array(line["fields"][0]["spots_um"])
    max_x = float(np.max(np.abs(spots[:, 0])))
    max_y = float(np.max(np.abs(spots[:, 1])))
    # On hexapolar pupil with EPD=10 mm (radius 5000 μm), max local y is 5000 / cos(30°).
    assert max_y / max_x == pytest.approx(1.0 / math.cos(math.radians(tilt)), rel=1e-2)
    assert max_y == pytest.approx(5000.0 / math.cos(math.radians(tilt)), abs=1e-6)


def test_validation_and_coaxial_guards_reject_non_coaxial():
    # Invalid coordinate break configurations.
    base = {
        "name": "bad-cb",
        "epd": 10.0,
        "wavelengths": [550.0],
        "fields": [0.0],
        "surfaces": [
            {"radius": None, "gap": 10.0, "n": 1.0, "clear": 15.0, "stop": True},
            {"surface_type": "coordinate_break", "gap": 0.0},
        ],
    }
    # CB with stop=True
    d = {
        **base,
        "surfaces": [
            {**base["surfaces"][0], "stop": False},
            {"surface_type": "coordinate_break", "gap": 0.0, "stop": True},
        ],
    }
    with pytest.raises(ValueError, match="光阑"):
        Lens.model_validate(d)

    # CB with mismatched refractive index
    d = {
        **base,
        "surfaces": [
            base["surfaces"][0],
            {"surface_type": "coordinate_break", "gap": 0.0, "n": 1.5},
        ],
    }
    with pytest.raises(ValueError, match="一致"):
        Lens.model_validate(d)

    # CB return_surface >= current surface
    d = {
        **base,
        "surfaces": [
            base["surfaces"][0],
            {
                "surface_type": "coordinate_break",
                "gap": 0.0,
                "coord_return": "orientation",
                "return_surface": 2,
            },
        ],
    }
    with pytest.raises(ValueError, match="之前"):
        Lens.model_validate(d)

    # CB with both coord_return and manual tilt
    d = {
        **base,
        "surfaces": [
            base["surfaces"][0],
            {
                "surface_type": "coordinate_break",
                "gap": 0.0,
                "coord_return": "orientation",
                "return_surface": 0,
                "tilt_x_deg": 5.0,
            },
        ],
    }
    with pytest.raises(ValueError, match="保持为零"):
        Lens.model_validate(d)

    # Non-coaxial with workingFNO
    with pytest.raises(ValueError, match="工作 F/#"):
        Lens.model_validate(
            {
                "name": "bad-fno",
                "aperture_type": "workingFNO",
                "aperture_value": 4.0,
                "wavelengths": [550.0],
                "fields": [0.0],
                "surfaces": [
                    {
                        "radius": 50.0,
                        "gap": 5.0,
                        "n": 1.5,
                        "clear": 15.0,
                        "stop": True,
                        "tilt_x_deg": 2.0,
                    },
                    {"radius": -50.0, "gap": 45.0, "n": 1.0, "clear": 15.0},
                ],
            }
        )

    # Coaxial-only numerical functions must reject non-coaxial lenses explicitly.
    tilted = _tilted_plate()
    with pytest.raises(ValueError, match="同轴"):
        first_order(tilted, 0)
    with pytest.raises(ValueError, match="同轴"):
        transfer_matrix(tilted, 0)
    with pytest.raises(ValueError, match="同轴"):
        minimum_gap(tilted, 1)
    with pytest.raises(ValueError, match="同轴"):
        trace(tilted, with_distortion=True)
    with pytest.raises(ValueError, match="同轴"):
        trace(tilted, frequency=50)
    with pytest.raises(ValueError, match="同轴"):
        polychromatic(tilted, 0.0, [20.0])
    with pytest.raises(ValueError, match="同轴"):
        aberrations(tilted, Aberrations())
    with pytest.raises(ValueError, match="同轴"):
        wavefront(tilted, Wavefront(), False)
    with pytest.raises(ValueError, match="同轴"):
        diffraction(tilted, Diffraction(), False)
    with pytest.raises(ValueError, match="同轴"):
        zernike(tilted, Wavefront(), False)
    with pytest.raises(ValueError, match="同轴"):
        spot_matrix(tilted, SpotMatrix(), False)
    with pytest.raises(ValueError, match="同轴"):
        field_survey(tilted, FieldSurvey())
    # footprint 已支持偏轴与坐标断点，验证可正常返回结果。
    fp = footprint(tilted, Footprint(surface=2), False)
    assert fp["fields"]
    with pytest.raises(ValueError, match="同轴"):
        through_focus(tilted, FocusSeries())
    with pytest.raises(ValueError, match="同轴"):
        engineering(tilted, Engineering(kind="seidel"))
    with pytest.raises(ValueError, match="同轴"):
        standard_spot(tilted, StandardSpot(), False)
    with pytest.raises(ValueError, match="同轴"):
        wave_optics(tilted, WaveOptics(kind="interferogram"))
    with pytest.raises(ValueError, match="同轴"):
        summary(tilted, Limits())
    with pytest.raises(ValueError, match="同轴"):
        optimize(
            tilted,
            Optimization(
                variables=[Variable(surface=2, parameter="gap", lower=5, upper=15)]
            ),
        )
    from opticcopilot.design import Deviation

    with pytest.raises(ValueError, match="同轴"):
        tolerance(
            tilted,
            Tolerance(
                deviations=[Deviation(surface=2, parameter="gap", sigma=0.01)],
                limits=Limits(),
                seed=1,
                trials=5,
            ),
        )
    with pytest.raises(ValueError, match="同轴"):
        diagnose(
            tilted,
            Diagnosis(
                plan=Optimization(
                    variables=[Variable(surface=2, parameter="gap", lower=5, upper=15)]
                )
            ),
        )
    with pytest.raises(ValueError, match="同轴"):
        compare(tilted)
    with pytest.raises(ValueError, match="同轴"):
        ghosts(tilted, 0, 1.0, 1.0, 2, False)
    with pytest.raises(ValueError, match="同轴"):
        export_zmx(tilted, 0)
    with pytest.raises(ValueError, match="同轴"):
        professional_report(tilted, ReportSpec())
    with pytest.raises(ValueError, match="同轴"):
        pupil_boundary(tilted, 0, [0.0])


def test_http_and_tools_endpoints_for_tilted_and_cb():
    plate = _tilted_plate()
    # Direct tools.execute (shared by MCP and agent)
    ray_res = execute(
        "single_ray", {"line": 0, "field_deg": 0.0, "px": 0.0, "py": 0.0}, plate
    )
    assert ray_res["arrived"] is True
    assert "local_xyz_mm" in ray_res["path"][1]
    assert "local_normal" in ray_res["path"][1]
    assert "normal" in ray_res["path"][1]
    assert "local_lmn" in ray_res["path"][1]

    trace_res = execute(
        "analyze", {"rings": 4, "frequency": None, "with_distortion": False}, plate
    )
    assert trace_res["lines"][0]["efl_mm"] is None
    assert trace_res["lines"][0]["coaxial"] is False

    prop_res = execute("propose", plate.model_dump(), None)
    assert prop_res["lines"][0]["coaxial"] is False

    # HTTP endpoints
    client = TestClient(app)
    r_val = client.post("/api/validate", json=plate.model_dump())
    assert r_val.status_code == 200
    r_ray = client.post(
        "/api/tool/single_ray", json={"lens": plate.model_dump(), "args": {}}
    )
    assert r_ray.status_code == 200
    assert r_ray.json()["arrived"] is True
    assert r_ray.json()["path"][1]["incidence_deg"] == pytest.approx(15.0, abs=1e-10)
    # Coaxial-only tool via HTTP returns 422 with clear message
    r_ab = client.post(
        "/api/tool/aberrations", json={"lens": plate.model_dump(), "args": {}}
    )
    assert r_ab.status_code == 422
    assert "同轴" in r_ab.json()["detail"]

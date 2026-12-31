"""近轴孔径、有限物点光程与限光的解析对照。"""

import math

import pytest

from opticcopilot.model import Lens
from opticcopilot.tools import execute


@pytest.mark.parametrize(("kind", "axis", "distance", "diameter"), [
    ("imageFNO", "x", None, 10), ("imageFNO", "y", 200, 20), ("workingFNO", "x", 200, 20),
])
def test_directional_aperture_uses_one_reference_line(kind, axis, distance, diameter):
    from opticcopilot.imaging import optic

    # 仅首面有光焦度。参考色在该面出射的约化斜率为 h · (1/s - 0.5/R)。
    lens = Lens(name="环曲面平背透镜", aperture_type=kind, aperture_value=10, fno_axis=axis,
                object_distance_mm=distance, wavelengths=[486, 588], working_fno_line=1, fields=[0],
                surfaces=[dict(surface_type="toroidal", radius=100, radius_x=50, gap=6,
                               n=[1.52, 1.5], clear=12, stop=True),
                          dict(radius=None, gap=100, n=1, clear=12)])
    for line in (0, 1):
        assert optic(lens, line).paraxial.EPD() == pytest.approx(diameter, abs=1e-8)


@pytest.mark.parametrize("sampling", ["angle", "solid_angle"])
def test_object_cone_opd_from_finite_air_path(sampling):
    # 两侧为空气的柱面不改变传播方向。光阑、物点和像面顶点分别在 z = 0、−100、100 mm。
    lens = Lens(name="物方光锥 · 均匀空气", fields=[0], wavelengths=[500], object_distance_mm=100,
                aperture_type="objectCone", aperture_value=5, cone_sampling=sampling,
                surfaces=[dict(radius=None, gap=10, n=1, clear=20, stop=True),
                          dict(surface_type="toroidal", radius=200, gap=90, n=1, clear=20)])
    result = execute("wavefront", dict(rings=8, section_points=5), lens, detail=True)
    alpha = math.radians(5)
    theta = alpha/2 if sampling == "angle" else math.acos(1 - (1-math.cos(alpha))/4)
    # 从物点到主光线参考球的近交点，独立用直线与球的二次方程求根。
    distance = 200*math.cos(theta) - math.sqrt(100**2 - (200*math.sin(theta))**2)
    for cut in result["sections"].values():
        assert cut["angle_deg"][3] == pytest.approx(math.degrees(theta), abs=1e-10)
        assert cut["opd_waves"][3] == pytest.approx((100-distance)/0.0005, abs=1e-7)
        assert cut["opd_waves"][2] == pytest.approx(0., abs=1e-8)
    assert sum(result["sample_weights"]) == pytest.approx(1, abs=1e-12)
    assert result["flux"] == pytest.approx(1, abs=1e-12)
    ray = execute("single_ray", dict(px=0.5), lens)
    assert ray["path"][-1]["opl_mm"] == pytest.approx(200/math.cos(theta), abs=1e-8)
    # 空气光锥在参考球上截得球冠，检查面元而非像面强度。此处严重离焦，必须报相位欠采样。
    report = execute("engineering", dict(kind="huygens", huygens_pupil=65, huygens_image=16), lens)["sampling"]
    edge = 200*math.cos(alpha) - math.sqrt(100**2 - (200*math.sin(alpha))**2)
    cap = 2*math.pi*100*(edge*math.cos(alpha)-100)
    assert report["reference_area_mm2"] == pytest.approx(cap, rel=0.02)
    assert report["pupil_undersampled"]


def stopped_lens(aperture=3, stop=6):
    # 光阑到平面玻璃前表面为 10 mm 空气。第二视场在玻璃前平移 1 mm。
    return Lens(name="平面限光", epd=10, wavelengths=[546], fields=[0, math.degrees(math.atan(0.1))],
                surfaces=[
                    dict(radius=None, gap=10, n=1, clear=stop, stop=True),
                    dict(radius=None, gap=5, n=1.5, clear=aperture),
                    dict(radius=-50, gap=100, n=1, clear=10),
                ])


def test_displaced_disk_and_real_stop_intersections():
    lens = stopped_lens()
    result = execute("engineering", dict(kind="vignetting", pupil_tolerance=1e-7), lens)
    axial, tilted = result["fields"]
    # 两个视场的半径 3 mm 圆盘都完全落在半径 5 mm 单位瞳内。
    for f in (axial, tilted):
        assert f["area_fraction"] == pytest.approx(9/25, abs=3e-7)
        assert f["max_edge_error_um"] < 1e-6
        assert len(f["edges"]) == 48
        for r in f["edges"]:
            assert r["blocking_surface"] == 2
            assert r["bracket_width"] <= 1e-7
            assert r["pupil_mm"] == pytest.approx(r["stop_mm"], abs=1e-9)
    assert axial["factors"] == pytest.approx(dict(vcx=0.4, vcy=0.4, vdx=0, vdy=0), abs=2e-7)
    assert tilted["factors"] == pytest.approx(
        dict(vcx=1-math.sqrt(8)/5, vcy=0.4, vdx=0, vdy=-0.2), abs=2e-7)
    assert tilted["edges"][12]["stop_mm"] == pytest.approx([0, 2], abs=1e-6)


def test_horizontal_pupil_shift_by_field_number():
    base = stopped_lens()
    angle = base.fields[1]
    lens = Lens.model_validate(dict(base.model_dump(), fields=[0, 0, 0], fields_x=[0, angle, -angle]))
    # 玻璃前表面光束沿 X 平移 ±1 mm，折算到半径 5 mm 的入瞳，VDX 为 ∓0.2。
    settings = dict(pupil_tolerance=1e-7)
    report = execute("merit", dict(operands=[dict(metric="VDX", target=0, pupil_sampling=settings)]), lens)
    assert [r["value"] for r in report["operands"]] == pytest.approx([0, -0.2, 0.2], abs=2e-7)


def test_pupil_operand_values():
    lens = stopped_lens()
    metrics = ["VIGN", "VCX", "VCY", "VDX", "VDY", "PUPX", "PUPY"]
    ops = [dict(metric=k, field_deg=lens.fields[1], target=0) for k in metrics]
    result = execute("merit", dict(operands=ops), lens)
    assert [r["value"] for r in result["operands"]] == pytest.approx(
        [16/25, 1-math.sqrt(8)/5, 0.4, 0, -0.2, 0, 0], abs=3e-5)


def test_blocked_center_preserves_pass_band_without_factors():
    lens = stopped_lens(aperture=0.5)
    f = execute("engineering", dict(kind="vignetting", rings=20), lens)["fields"][1]
    assert f["center"] is None and f["factors"] is None
    band = [r for r in f["edges"] if r["azimuth_deg"] == 270]
    assert [r["kind"] for r in band] == ["inner", "outer"]
    assert [r["radius"] for r in band] == pytest.approx([0.1, 0.3], abs=1.1e-5)


def test_blocked_pupil_section_has_no_peak():
    lens = stopped_lens(stop=4)
    row = execute("engineering", dict(kind="pupil"), lens)["pupil_peaks"][0]
    assert row["PUPX"] is None and row["PUPY"] is None
    assert 0 < row["x_valid"] < 257
    with pytest.raises(ValueError, match="PUPX"):
        execute("merit", dict(operands=[dict(metric="PUPX", field_deg=0, target=0)]), lens)

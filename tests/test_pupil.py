"""平面前置光阑与平行平面限光的解析对照。"""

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

"""第 3 批像面模拟与单模光纤耦合效率的真实 Optiland 物理基准与回归测试。"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from opticcopilot.api import app
from opticcopilot.image_fiber import (
    FiberCoupling,
    ImageSimulation,
    fiber_coupling,
    image_simulation,
)
from opticcopilot.model import Lens


def _cooke_lens() -> Lens:
    data = json.loads(Path("examples/cooke_triplet_optiland.json").read_text(encoding="utf-8"))
    return Lens.model_validate(data)


def _diffraction_limited_singlet() -> Lens:
    """高 F/#（F/10）笛卡尔卵形平凸单透镜（前平后双曲 k = -n^2），轴上无球差（Strehl > 0.999），用于验证 81.45% 理论单模光纤耦合极限。"""
    n = 1.5
    return Lens.model_validate({
        "name": "dl-singlet-f10",
        "epd": 10.0,
        "wavelengths": [1550.0],
        "fields": [0.0],
        "surfaces": [
            {"radius": None, "gap": 4.0, "n": n, "clear": 8.0, "stop": True, "coating": "ideal"},
            {"radius": -50.0, "conic": -(n * n), "gap": 100.0, "n": 1.0, "clear": 8.0, "coating": "ideal"},
        ],
    })


def test_fiber_coupling_matches_wagner_tomlinson_81_45_percent_limit():
    lens = _diffraction_limited_singlet()
    res = fiber_coupling(
        lens,
        FiberCoupling(
            line=0,
            field_deg=0.0,
            grid=128,
            scan_decenter_um=30.0,
            scan_tilt_deg=4.0,
            scan_defocus_um=200.0,
            scan_points=15,
        ),
    )
    assert res["strehl"] > 0.99
    # 均匀照明圆孔衍射极限下，与高斯基模耦合的精确理论极值为 81.45%（Wagner & Tomlinson 1982）
    eta_peak = res["summary"]["receiver_efficiency"]
    assert eta_peak == pytest.approx(0.8145, abs=0.015)
    assert res["summary"]["system_efficiency"] == pytest.approx(eta_peak, abs=1e-4)
    assert res["summary"]["insertion_loss_db"] == pytest.approx(-10.0 * np.log10(eta_peak), abs=1e-3)

    # 失调必然降低耦合效率，且轴上对称
    scan_dx = res["scans"]["decenter_x_um"]
    assert scan_dx[0]["receiver_efficiency"] < eta_peak
    assert scan_dx[0]["receiver_efficiency"] == pytest.approx(scan_dx[-1]["receiver_efficiency"], abs=1e-4)
    assert res["summary"]["tolerance_1db_decenter_x_um"] > 0
    assert res["summary"]["tolerance_1db_tilt_x_deg"] > 0
    assert res["summary"]["tolerance_1db_defocus_um"] > 0

    # 显式施加偏心/倾斜/离焦后效率严格下降
    shifted = fiber_coupling(
        lens,
        FiberCoupling(line=0, field_deg=0.0, grid=128, decenter_x_um=8.0, tilt_x_deg=2.0, defocus_um=120.0),
    )
    assert shifted["summary"]["receiver_efficiency"] < eta_peak * 0.8


def test_image_simulation_polychromatic_and_identity_bypass():
    lens = _cooke_lens()
    # 1) 完整多波长彩色模拟（畸变 + 相对照度 + 3 区空变 FFT PSF）
    sim = image_simulation(
        lens,
        ImageSimulation(
            target="usaf_bars",
            image_size_px=128,
            psf_grid=32,
            psf_zones=3,
            include_distortion=True,
            include_illumination=True,
            include_psf=True,
        ),
    )
    assert sim["color"] is True
    assert len(sim["psf_zones"]) == 3
    assert sim["summary"]["contrast_retention"] < 1.0
    assert 0.0 < sim["summary"]["corner_illumination_pct"] <= 100.0

    # 验证 PNG 可正常解码且尺寸正确
    for key in ("source_png_b64", "simulated_png_b64"):
        raw = base64.b64decode(sim[key].split(",", 1)[1])
        pil = Image.open(io.BytesIO(raw))
        assert pil.size == (128, 128)
        assert pil.mode == "RGB"

    # 2) 关闭全部退化项时，输出应与源靶标一致
    bypass = image_simulation(
        lens,
        ImageSimulation(
            target="grid",
            line=0,
            image_size_px=96,
            psf_grid=32,
            psf_zones=2,
            include_distortion=False,
            include_illumination=False,
            include_psf=False,
        ),
    )
    assert bypass["color"] is False
    src_arr = np.asarray(Image.open(io.BytesIO(base64.b64decode(bypass["source_png_b64"].split(",", 1)[1]))), dtype=float)
    sim_arr = np.asarray(Image.open(io.BytesIO(base64.b64decode(bypass["simulated_png_b64"].split(",", 1)[1]))), dtype=float)
    assert np.max(np.abs(src_arr - sim_arr)) == 0.0


def test_batch3_http_endpoints():
    lens = _cooke_lens()
    with TestClient(app) as client:
        r_sim = client.post(
            "/api/tool/image_simulation",
            json={"lens": lens.model_dump(), "args": {"target": "slanted_edge", "image_size_px": 96, "psf_grid": 32, "psf_zones": 2}},
        )
        assert r_sim.status_code == 200, r_sim.text
        d_sim = r_sim.json()
        assert d_sim["simulated_png_b64"].startswith("data:image/png;base64,")

        r_fib = client.post(
            "/api/tool/fiber_coupling",
            json={"lens": lens.model_dump(), "args": {"line": 0, "field_deg": 0.0, "grid": 64, "scan_points": 9}},
        )
        assert r_fib.status_code == 200, r_fib.text
        d_fib = r_fib.json()
        assert 0.0 < d_fib["summary"]["receiver_efficiency"] <= 1.0
        assert len(d_fib["scans"]["decenter_x_um"]) == 9


def test_stage_depth_focus_and_detector_sampling():
    """Cooke 原处方，中央矩形物面 12 m，四周物面 30 m。两个网格共享同一传感器。"""
    lens = _cooke_lens()
    original = lens.model_dump()
    results = []
    for n in (128, 256):
        rgb = np.zeros((n, n, 3), dtype=np.uint8)
        rgb[n * 3 // 8:n * 5 // 8, n * 3 // 8:n * 5 // 8] = 255
        # 独立编码。0x7530 = 30000 mm，0x802ee0 = 选中位 + 12000 mm。
        depth = np.empty_like(rgb)
        depth[:] = [0, 0x75, 0x30]
        depth[rgb[:, :, 0] != 0] = [0x80, 0x2e, 0xe0]
        images = []
        for array in (rgb, depth):
            stream = io.BytesIO()
            Image.fromarray(array).save(stream, format="PNG")
            images.append(base64.b64encode(stream.getvalue()).decode())
        args = ImageSimulation(target="custom", source_image_b64=images[0], scene_depth_b64=images[1],
                               preprojected_fov=True, sensor_pixel_pitch_um=4, image_size_px=n,
                               refocus_for_distance=True, line=1, include_psf=False, include_illumination=False)
        result = image_simulation(lens, args)
        assert result["layer_depths_mm"] == [12000, 30000]
        assert result["distance_simulation"]["object_distance_m"] == 12
        assert result["pixel_pitch_um"] == 4
        assert result["target_sampling"]["width_px"] > 0
        assert "johnson_level" not in result["distance_simulation"]
        results.append(result)
    a, b = results
    assert a["sensor_width_mm"] == pytest.approx(b["sensor_width_mm"], abs=1e-9)
    assert a["grid_pitch_um"] == pytest.approx(2 * b["grid_pitch_um"], abs=1e-9)
    assert a["target_sampling"]["width_px"] == pytest.approx(
        b["target_sampling"]["width_px"], abs=2 * a["grid_pitch_um"] / 4)
    assert lens.model_dump() == original

    # 取消目标标记后，两个物面仍在，自动对焦没有依据。
    depth[:, :, 0] = 0
    stream = io.BytesIO()
    Image.fromarray(depth).save(stream, format="PNG")
    unselected = args.model_copy(update={"scene_depth_b64": base64.b64encode(stream.getvalue()).decode()})
    with pytest.raises(ValueError, match="可见"):
        image_simulation(lens, unselected)
    result = image_simulation(lens, unselected.model_copy(update={"refocus_for_distance": False}))
    assert result["target_sampling"] is None
    assert result["distance_simulation"] is None
    fixed = image_simulation(lens, args.model_copy(update={"refocus_for_distance": False}))
    assert fixed["target_sampling"]["visible_samples"] > 0
    assert fixed["layer_depths_mm"] == result["layer_depths_mm"]
    assert fixed["simulated_png_b64"] == result["simulated_png_b64"]


def test_stage_rectangular_detector_focus_and_signal():
    """可见目标在 12 m，上方 3 m 的选中区域更大，但在矩形有效面之外。"""
    lens = _cooke_lens()
    detector = dict(columns=160, rows=48, pitch_um=4, fill_factor=1)
    with TestClient(app) as client:
        response = client.post("/api/stage-projection", json={"lens": lens.model_dump(), "detector": detector})
    assert response.status_code == 200, response.text
    projection = response.json()
    n = projection["source_size_px"]
    assert n >= 160
    assert 0 < projection["vertical_half_angle_deg"] < projection["half_angle_deg"] < lens.fields[-1]
    rgb = np.zeros((n, n, 3), dtype=np.uint8)
    depth = np.empty_like(rgb)
    depth[:] = [0, 0x75, 0x30]  # 30 m
    depth[:n//4, :] = [0x80, 0x0b, 0xb8]  # 3 m
    center = np.s_[n//2-10:n//2+10, n//2-10:n//2+10]
    depth[center] = [0x80, 0x2e, 0xe0]  # 12 m
    rgb[center] = 255

    def encode(frame):
        stream = io.BytesIO()
        Image.fromarray(frame).save(stream, format="PNG")
        return base64.b64encode(stream.getvalue()).decode()

    spec = ImageSimulation(target="custom", image_size_px=n, detector=detector,
                           source_half_angle_deg=projection["half_angle_deg"], preprojected_fov=True,
                           source_image_b64=encode(rgb), scene_depth_b64=encode(depth), line=1,
                           refocus_for_distance=True, include_illumination=False, include_psf=False,
                           illumination_preset="urban_night")
    result = image_simulation(lens, spec)
    assert result["distance_simulation"]["object_distance_m"] == 12
    assert result["grid_pitch_um"] == 4
    assert result["sensor_width_mm"] == pytest.approx(.640)
    assert result["sensor_height_mm"] == pytest.approx(.192)
    for key in ("source_png_b64", "simulated_png_b64"):
        with Image.open(io.BytesIO(base64.b64decode(result[key].split(",")[1]))) as image:
            assert image.size == (160, 48)

    signal = result["illumination_simulation"]
    assert signal["target_snr_db"] > signal["mean_snr_db"]
    half = spec.detector.model_copy(update={"fill_factor": .5})
    reduced = image_simulation(lens, spec.model_copy(update={"detector": half}))["illumination_simulation"]
    assert reduced["full_white_e"] == pytest.approx(.5 * signal["full_white_e"])
    assert reduced["target_mean_signal_e"] == pytest.approx(.5 * signal["target_mean_signal_e"])

    depth[center] = [0, 0x2e, 0xe0]
    with pytest.raises(ValueError, match="探测器内不可见"):
        image_simulation(lens, spec.model_copy(update={"scene_depth_b64": encode(depth)}))


def test_stage_motion_exposure_support():
    from opticcopilot.image_fiber import _motion_kernel

    # 水平 160 格匀速曝光，不能在 ±48 截断。均匀线段方差为 L²/12。
    line = _motion_kernel(160, 0, 256)
    coord = np.arange(line.shape[1]) - line.shape[1] // 2
    assert line.sum() == pytest.approx(1., abs=1e-12)
    assert np.sum(line * coord ** 2) == pytest.approx(160 ** 2 / 12, abs=.25)
    # 更长的曝光允许能量移出 64 格画面。
    assert _motion_kernel(256, 0, 64).sum() == pytest.approx(127 / 256, abs=1e-12)

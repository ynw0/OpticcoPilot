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

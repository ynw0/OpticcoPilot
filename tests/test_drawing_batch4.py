"""第 4 批 ISO 10110 镜片工程图（SVG/PDF）、矢高表（CSV）与 2D DXF 导出的真实几何与回归测试。"""

from __future__ import annotations

import base64
import io
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import ezdxf
import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.drawing import (
    ElementDrawing,
    ExportDxf,
    SagTable,
    element_drawing,
    export_dxf,
    sag_table,
)
from opticcopilot.model import Lens


def _cooke_lens() -> Lens:
    data = json.loads(Path("examples/cooke_triplet_optiland.json").read_text(encoding="utf-8"))
    return Lens.model_validate(data)


def _cemented_doublet() -> Lens:
    return Lens.model_validate({
        "name": "achromatic-doublet",
        "epd": 20.0,
        "wavelengths": [486.1, 587.6, 656.3],
        "fields": [0.0, 5.0],
        "surfaces": [
            {"radius": 62.0, "gap": 6.0, "n": 1.5168, "clear": 12.0, "mech": 13.0, "stop": True},
            {"radius": -45.0, "gap": 3.0, "n": 1.6727, "clear": 12.0, "mech": 13.0},
            {"radius": -135.0, "gap": 95.0, "n": 1.0, "clear": 12.0, "mech": 13.0},
        ],
    })


def test_sag_table_exact_sphere_and_asphere_departure():
    lens = _cooke_lens()
    res = sag_table(lens, SagTable(surface=1, points=11))
    assert res["surface_count"] == 1
    t = res["tables"][0]
    r_curv = t["radius_mm"]
    r_edge = t["r_max_mm"]
    expected_sag = r_curv - math.sqrt(r_curv * r_curv - r_edge * r_edge)
    assert t["sag_at_edge_mm"] == pytest.approx(expected_sag, abs=1e-11)
    # 球面的最佳拟合球面半径严格等于曲率半径，非球面偏离为 0
    assert t["best_fit_sphere_mm"] == pytest.approx(r_curv, abs=1e-9)
    assert abs(t["max_asphere_departure_um"]) < 1e-8
    assert res["csv"].startswith("Surface,r_mm,sag_mm,bfs_sag_mm,asphere_departure_um,slope_deg")
    assert len(res["csv"].strip().splitlines()) == 12

    # 带圆锥常数的非球面应有非零非球面偏离
    asph = Lens.model_validate({
        "name": "paraboloid-test",
        "epd": 10.0,
        "wavelengths": [587.6],
        "fields": [0.0],
        "surfaces": [
            {"radius": 50.0, "conic": -1.0, "gap": 4.0, "n": 1.5, "clear": 10.0, "stop": True},
            {"radius": None, "gap": 96.0, "n": 1.0, "clear": 10.0},
        ],
    })
    res_asph = sag_table(asph, SagTable(surface=1, points=15))
    assert abs(res_asph["tables"][0]["max_asphere_departure_um"]) == pytest.approx(2.50, abs=0.05)


def test_element_drawing_svg_pdf_and_cemented_doublet():
    lens = _cooke_lens()
    draw = element_drawing(lens, ElementDrawing(element=1, grade="precision", include_pdf=True))
    assert draw["total_elements"] == 3
    assert draw["is_cemented"] is False
    assert draw["surfaces"] == [1, 2]
    assert draw["geometry"]["center_thickness_mm"] == pytest.approx(lens.surfaces[0].gap, abs=1e-9)

    # SVG 可被标准 XML 解析器完整解析
    root = ET.fromstring(draw["svg"])
    assert root.tag.endswith("svg")
    assert "ISO 10110" in draw["svg"]
    assert "3/3(0.5)" in draw["svg"]

    # PDF 可被 pypdfium2 真实打开并渲染为非空页面
    pdf_bytes = base64.b64decode(draw["pdf_b64"])
    assert pdf_bytes.startswith(b"%PDF-1.4")
    doc = pdfium.PdfDocument(pdf_bytes)
    assert len(doc) == 1
    bitmap = doc[0].render(scale=0.5).to_pil()
    assert bitmap.size[0] > 200 and bitmap.size[1] > 150
    doc.close()

    # 胶合双透镜（3 个面组成 1 个胶合元件）
    dbl = _cemented_doublet()
    draw_dbl = element_drawing(dbl, ElementDrawing(element=1, grade="high_precision", include_pdf=False))
    assert draw_dbl["total_elements"] == 1
    assert draw_dbl["is_cemented"] is True
    assert draw_dbl["surfaces"] == [1, 2, 3]
    assert draw_dbl["geometry"]["diameter_mm"] == pytest.approx(26.0, abs=1e-9)
    assert draw_dbl["geometry"]["center_thickness_mm"] == pytest.approx(9.0, abs=1e-9)
    assert draw_dbl["pdf_b64"] is None


def test_export_dxf_system_and_element_readable_by_ezdxf():
    lens = _cooke_lens()
    sys_dxf = export_dxf(lens, ExportDxf(scope="system", samples_per_surface=33, include_rays=True))
    assert sys_dxf["element_count"] == 3
    doc = ezdxf.read(io.StringIO(sys_dxf["dxf_text"]))
    assert doc.header["$INSUNITS"] == 4
    msp = doc.modelspace()
    profiles = [e for e in msp if e.dxf.layer == "LENS_PROFILE"]
    rays = [e for e in msp if e.dxf.layer == "RAYS"]
    assert len(profiles) == 3
    assert all(p.closed for p in profiles)
    assert len(rays) >= 3

    elem_dxf = export_dxf(lens, ExportDxf(scope="element", element=2, samples_per_surface=33, include_rays=False))
    assert elem_dxf["element_count"] == 1
    doc2 = ezdxf.read(io.StringIO(elem_dxf["dxf_text"]))
    profiles2 = [e for e in doc2.modelspace() if e.dxf.layer == "LENS_PROFILE"]
    assert len(profiles2) == 1
    assert profiles2[0].closed


def test_batch4_http_endpoints():
    lens = _cooke_lens()
    with TestClient(app) as client:
        r1 = client.post("/api/tool/element_drawing", json={"lens": lens.model_dump(), "args": {"element": 1, "grade": "precision"}})
        assert r1.status_code == 200, r1.text
        assert "<svg" in r1.json()["svg"]

        r2 = client.post("/api/tool/sag_table", json={"lens": lens.model_dump(), "args": {"points": 11}})
        assert r2.status_code == 200, r2.text
        assert r2.json()["surface_count"] == 6

        r3 = client.post("/api/tool/export_dxf", json={"lens": lens.model_dump(), "args": {"scope": "system", "samples_per_surface": 33}})
        assert r3.status_code == 200, r3.text
        assert r3.json()["entity_count"] > 10

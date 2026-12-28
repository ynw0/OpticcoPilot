"""本地参考用实际 Optiland，原生部分只模拟 ZOSPy 2.2.0 通信，不能替代 Windows 授权实测。"""

import csv
import json
import math
import sys
from base64 import b64decode
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace as NS
from zipfile import ZipFile

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from opticcopilot import zos_runner as runner
from opticcopilot.agent import AssistantSettings, prepare_agent, run_agent
from opticcopilot.api import app, double_gauss
from opticcopilot.exchange import NativeSettings, _native_spot, evaluate_upload
from opticcopilot.imaging import trace
from opticcopilot.model import Lens
from opticcopilot.tools import execute


def lens(name="retrofocus"):
    if name == "double_gauss":
        return double_gauss()
    return Lens.model_validate_json(
        (Path(__file__).parents[1] / "examples" / (name + ".json")).read_text()
    )


def unpack(result):
    with ZipFile(BytesIO(b64decode(result["zip"]))) as archive:
        assert archive.testzip() is None
        return {k: archive.read(k) for k in archive.namelist()}


@pytest.mark.parametrize(
    "name",
    [
        "cooke_triplet_optiland",
        "double_gauss",
        "retrofocus",
        "telephoto",
        "hyperbolic_singlet",
    ],
)
def test_prepared_reference_against_local_workbench(name):
    current = lens(name)
    initial = current.model_dump()
    result = execute(
        "zos_compare", {"rings": 4, "line": len(current.wavelengths) - 1}, current
    )
    assert (
        result["state"] == "prepared"
        and result["comparisons"] == []
        and not result["connection"]["connected"]
    )
    package = unpack(result)
    assert package["run_zos.py"] == Path(runner.__file__).read_bytes()
    assert sha256(package["reference.json"]).hexdigest() == result["reference_sha256"]
    assert sha256(package["design.zmx"]).hexdigest() == result["zmx_sha256"]
    assert "design.zos" not in package and "paired.csv" not in package
    assert all(item in package for item in result["attachments"])
    if name == "double_gauss":
        assert "OPCINDEX.AGF" in package
    ref = json.loads(package["reference.json"])
    assert len(ref["pupil"]) == 61 and ref["pupil"][0] == [0, 0]
    assert ref["line"] == len(current.wavelengths) - 1
    assert ref["surfaces"][0]["indices"] == [
        current.surfaces[0].index(i) for i in range(len(current.wavelengths))
    ]
    rows = [r for line in trace(current, 4) for r in line["fields"]]
    for r, case, row in zip(result["local"], ref["cases"], rows, strict=True):
        assert (
            r["arrived"] == row["arrived"] == sum(x is not None for x in case["xy_mm"])
        )
        assert r["rms_um"] == pytest.approx(row["rms_um"], abs=1e-8)
    assert initial == current.model_dump()


def test_http_status_and_validation(monkeypatch):
    monkeypatch.setattr(runner, "sys", NS(platform="linux"))
    with TestClient(app) as client:
        status = client.post("/api/tool/zos_connection", json={"args": {}}).json()
        assert status["platform"] == "linux" and not status["connected"]
        for name in ("zos_compare", "zos_connection"):
            resp = client.post(
                "/api/tool/" + name,
                json={"lens": lens().model_dump(), "args": {"mode": "extension"}},
            )
            assert resp.status_code == 422 and "Windows" in resp.json()["detail"]
        resp = client.post(
            "/api/tool/zos_compare",
            json={"lens": lens().model_dump(), "args": {"rings": 1}},
        )
        assert resp.status_code == 200 and resp.json()["local"][0]["launched"] == 7
    for invalid in ({"instance": 2}, {"rings": 0}, {"line": 1}):
        with pytest.raises(ValueError):
            execute("zos_compare", invalid, lens())
    with pytest.raises(ValueError, match="无穷远"):
        execute("zos_compare", {}, lens("finite_relay"))
    raw = lens().model_dump()
    raw["surfaces"][0]["a4"] = 1e-8
    with pytest.raises(ValueError, match="S1"):
        execute("zos_compare", {}, Lens.model_validate(raw))


@pytest.fixture
def native(monkeypatch):
    """独立写出反远距例的系统数据、LDE 和可控像面交点。"""
    tilt = NS(
        **{
            side + key: 0.0
            for side in ("BeforeSurface", "AfterSurface")
            for key in ("DecenterX", "DecenterY", "TiltX", "TiltY", "TiltZ")
        }
    )

    def face(radius=0.0, gap=0.0, glass="", stop=False, clear=9.0):
        circle = NS(
            MaximumRadius=clear,
            MinimumRadius=0.0,
            ApertureXDecenter=0.0,
            ApertureYDecenter=0.0,
        )
        return NS(
            Type="Standard",
            Radius=radius,
            Conic=0.0,
            Thickness=gap,
            IsStop=stop,
            Material=glass,
            SemiDiameter=clear,
            TiltDecenterData=tilt,
            ApertureData=NS(CurrentType="CircularAperture", CurrentTypeSettings=circle),
        )

    glass = "C" + sha256((1.5).hex().encode()).hexdigest()[:10].upper()
    surfaces = [
        face(gap=math.inf),
        face(gap=3.0, glass=glass),
        face(15.0, 20.0),
        face(10.0, 4.0, glass, True, clear=7.0),
        face(0.0, 30.666666666666668, clear=7.0),
        face(),
    ]
    data = NS(
        Environment=NS(AdjustIndexToEnvironment=False),
        Units=NS(LensUnits="Millimeters"),
        Aperture=NS(ApertureType="EntrancePupilDiameter", ApertureValue=4.0),
        RayAiming=NS(RayAiming="Paraxial"),
        Fields=NS(
            NumberOfFields=3,
            GetFieldType=lambda: "Angle",
            GetField=lambda i: NS(
                X=0.0,
                Y=(i - 1) * 10.0,
                Weight=1.0,
                VCX=0.0,
                VCY=0.0,
                VDX=0.0,
                VDY=0.0,
                VAN=0.0,
            ),
        ),
        Wavelengths=NS(
            NumberOfWavelengths=1,
            GetWavelength=lambda i: NS(Wavelength=0.546, Weight=1.0, IsPrimary=True),
        ),
    )
    system = NS(
        Mode="Sequential",
        MCE=NS(NumberOfConfigurations=1),
        SystemData=data,
        LDE=NS(
            NumberOfSurfaces=6,
            GetSurfaceAt=surfaces.__getitem__,
            GetIndex=lambda i, n: (1, [1.5]),
        ),
        events=[],
        status="ok",
    )

    class Api:
        Application = None
        version = "test"

        @classmethod
        def get_instance(cls):
            return None

        def connect(self, mode, instance_number, message_logging):
            system.events.append((mode, instance_number))
            assert not message_logging
            self.Application = NS(
                IsValidLicenseForAPI=system.status != "no_license", LicenseStatus="test"
            )
            return system

        def disconnect(self):
            system.events.append("disconnect")

    def load(path, saveifneeded):
        assert not saveifneeded and path.is_file()
        system.events.append("load" + path.suffix)
        system.SystemFile = str(path)
        if path.suffix == ".zos" and system.status == "substitution":
            surfaces[3].Material = "N-BK7"

    def save_as(path):
        system.events.append("save")
        path.write_bytes(b"mock-native-archive")
        system.SystemFile = str(path)

    system.save_as = save_as
    system.load = load
    system.new = lambda saveifneeded: system.events.append("new")

    class Batch:
        def __init__(self, **options):
            self.params = options

        def run(self, oss, close_current):
            assert oss is system and not close_current
            args = self.params
            assert args["wavelength"] == 1 and args["surface"] == 5
            system.events.append("trace")
            rows = []
            for i in range(len(args["px"])):
                rows.append(
                    {
                        "rayNumber": i + 1,
                        "ErrorCode": 0,
                        "vignetteCode": 0,
                        "X": 0.001 * i,
                        "Y": 0.0,
                    }
                )
            if system.status == "missing":
                rows.pop()
            if system.status == "vignette":
                rows[0]["vignetteCode"] = 2
                rows[1]["ErrorCode"] = 1
            if system.status == "all_lost":
                for row in rows:
                    row["ErrorCode"] = 3
            if system.status == "edited":
                surfaces[1].Thickness = 4.0
            return NS(error_message=None, data=pd.DataFrame(rows[::-1]))

    monkeypatch.setattr(runner, "sys", NS(platform="win32"))
    monkeypatch.setattr(runner, "version", lambda name: "2.2.0")
    monkeypatch.setitem(
        sys.modules, "System", NS(Exception=type("NetException", (Exception,), {}))
    )
    monkeypatch.setitem(sys.modules, "zospy", NS(ZOS=Api))
    monkeypatch.setitem(sys.modules, "zospy.tools", NS(BatchRayTraceNormUnpol=Batch))
    return system


def test_standalone_reopens_and_pairs_by_number(native):
    result = execute("zos_compare", {"mode": "standalone", "rings": 1}, lens())
    assert native.events == [
        ("standalone", None),
        "load.zmx",
        "save",
        "new",
        "load.zos",
        "trace",
        "trace",
        "trace",
        "disconnect",
    ]
    assert result["state"] == "compared"
    row = result["comparisons"][0]
    assert row["common"] == 7 and row["native_common_rms_um"] == pytest.approx(2.0)
    pkg = unpack(result)
    assert pkg["design.zos"] == b"mock-native-archive"
    pairs = list(csv.DictReader(StringIO(pkg["paired.csv"].decode("utf-8-sig"))))
    assert len(pairs) == 21 and pairs[0]["ray"] == "1"
    assert float(pairs[3]["native_x_mm"]) == 0.003
    assert row["max_distance_um"] == max(float(p["distance_um"]) for p in pairs[:7])
    native.events.clear()
    spot = _native_spot(native, NativeSettings(operation="spot", rings=1))["spot"]
    assert spot["rms"] == pytest.approx(0.002) and spot["rays"][0]["pupil"] == (
        0.0,
        0.0,
    )


def test_extension_is_read_only_and_validates_both_sides(native):
    status = execute("zos_connection", {"mode": "extension", "instance": 3}, None)
    assert status["connected"] and native.events == [("extension", 3), "disconnect"]
    native.events.clear()
    native.status = "vignette"
    result = execute(
        "zos_compare", {"mode": "extension", "instance": 4, "rings": 1}, lens()
    )
    assert native.events == [("extension", 4), "trace", "trace", "trace", "disconnect"]
    assert result["state"] == "incomplete" and "design.zos" not in unpack(result)
    row = result["comparisons"][0]
    assert (
        row["common"] == 5
        and row["native_errors"] == 1
        and row["native_vignetted"] == 1
    )
    assert row["native_common_rms_um"] == pytest.approx(math.sqrt(2))
    native.status = "all_lost"
    result = execute("zos_compare", {"mode": "extension", "rings": 1}, lens())
    assert (
        result["state"] == "incomplete"
        and result["comparisons"][0]["local_common_rms_um"] is None
    )
    native.status = "edited"
    result = execute("zos_compare", {"mode": "extension", "rings": 1}, lens())
    assert result["state"] == "mismatch" and not result["comparisons"]
    assert "paired.csv" not in unpack(result)


@pytest.mark.parametrize(
    "failure", ["units", "dispersion", "substitution", "pupil", "field"]
)
def test_readback_stops_on_mismatch(native, failure):
    if failure == "units":
        native.SystemData.Units.LensUnits = "Inches"
    if failure == "dispersion":
        native.LDE.GetIndex = lambda i, n: (1, [1.501])
    if failure == "pupil":
        native.LDE.GetSurfaceAt(1).ApertureData.CurrentTypeSettings.MaximumRadius = 2.0
    if failure == "field":
        native.SystemData.Fields.GetFieldType = lambda: "ObjectHeight"
    native.status = failure
    r = execute("zos_compare", {"mode": "standalone", "rings": 1}, lens())
    assert r["state"] == "mismatch" and "trace" not in native.events
    assert r["checks"][-1]["stage"] == ("zos" if failure == "substitution" else "zmx")
    assert "design.zos" not in unpack(r) and native.events[-1] == "disconnect"


def test_missing_number_disconnects(native):
    native.status = "missing"
    with pytest.raises(RuntimeError, match="编号"):
        execute("zos_compare", {"mode": "extension", "rings": 1}, lens())
    assert native.events[-1] == "disconnect"


def test_offline_script_checks_input_and_keeps_files(native, tmp_path, monkeypatch):
    pkg = unpack(execute("zos_compare", {"rings": 1}, lens()))
    monkeypatch.chdir(tmp_path)
    for name, raw in pkg.items():
        Path(name).write_bytes(raw)
    monkeypatch.setattr(runner, "sys", NS(platform="win32", argv=["run_zos.py"]))
    monkeypatch.setattr(sys, "argv", ["run_zos.py"])
    assert runner.main() == 0
    assert (
        json.loads(Path("result/report.json").read_bytes())["reference_sha256"]
        == sha256(pkg["reference.json"]).hexdigest()
    )
    with pytest.raises(SystemExit):
        runner.main()
    with pytest.raises(ValueError, match="不一致"):
        runner.run(json.loads(pkg["reference.json"]), b"edited", "standalone")


def test_agent_prepare_only_shows_summary():
    def respond(request):
        last = json.loads(request.content)["messages"][-1]
        if last["role"] == "tool":
            data = json.loads(last["content"])
            assert (
                data["state"] == "prepared"
                and "zip" not in data
                and len(data["local"]) == 9
            )
            msg = {"role": "assistant", "content": "已生成本地参考"}
        else:
            msg = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "a",
                        "type": "function",
                        "function": {"name": "zos_compare", "arguments": '{"rings":2}'},
                    }
                ],
            }
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    current = lens("cooke_triplet_optiland")
    opts = AssistantSettings(endpoint="http://test/v1", model="protocol-test")
    result = run_agent(
        current,
        "生成复核包",
        line=1,
        settings=opts,
        transport=httpx.MockTransport(respond),
    )
    assert result["candidate"] is None
    assert (
        result["actions"][0]["result"]["line"] == 1
        and result["actions"][0]["result"]["zip"]
    )
    opts.disabled_tools = ["zmx_export"]
    assert "zos_compare" not in prepare_agent(current, opts)[2]


def test_original_upload_uses_standalone_and_disconnects(native, monkeypatch):
    monkeypatch.setitem(
        sys.modules, "zospy", NS(ZOS=sys.modules["zospy"].ZOS, analyses=NS())
    )
    result = evaluate_upload(
        b"mock", ".zos", "zemax", NativeSettings(operation="spot", rings=1)
    )
    assert result["spot"]["arrived"] == 7
    assert native.events == [("standalone", None), "load.zos", "trace", "disconnect"]


def test_hyperbolic_singlet_analytic_axis():
    # 平面入射，玻璃 n=1.5，R=-20，K=-2.25 的等光程出射面到轴上像点为 40 mm。
    package = unpack(execute("zos_compare", {"rings": 12}, lens("hyperbolic_singlet")))
    ref = json.loads(package["reference.json"])
    axis = ref["cases"][0]
    assert axis["field_deg"] == 0 and len(axis["xy_mm"]) == 469
    assert max(math.hypot(*point) for point in axis["xy_mm"]) < 1e-10


def test_rejected_license_and_existing_application(native, monkeypatch):
    native.status = "no_license"
    with pytest.raises(RuntimeError, match="许可"):
        execute("zos_connection", {"mode": "standalone"}, None)
    assert native.events == [("standalone", None), "disconnect"]
    native.events.clear()
    api = sys.modules["zospy"].ZOS
    existing = api()
    existing.Application = object()
    monkeypatch.setattr(api, "get_instance", classmethod(lambda cls: existing))
    with pytest.raises(RuntimeError, match="未接管"):
        execute("zos_connection", {"mode": "extension"}, None)
    assert native.events == []

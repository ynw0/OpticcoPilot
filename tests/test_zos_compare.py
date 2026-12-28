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


def test_lde_extension_selects_only_requested_changes(native):
    current = lens()
    raw = current.model_dump()
    native.LDE.GetSurfaceAt(2).Thickness = 19.7
    s = native.LDE.GetSurfaceAt(4)
    s.Radius = -200.0
    s.Conic = -0.2
    s.SemiDiameter = s.ApertureData.CurrentTypeSettings.MaximumRadius = 7.1
    report = execute("zos_compare", {"mode": "extension", "rings": 4}, current)
    assert report["state"] == "mismatch" and native.events == [
        ("extension", None),
        "disconnect",
    ]
    inspection = execute("zos_lde", {"report": report}, current)
    assert inspection["state"] == "inspected"
    assert {item["cell"] for item in inspection["changes"]} == {
        "S4.radius",
        "S4.conic",
        "S4.clear",
        "S2.gap",
    }
    assert "candidate" not in inspection
    plan = {
        "limits": {
            "verification_rings": 8,
            "configurations": [
                {
                    "name": "微调",
                    "offsets": [{"surface": 4, "parameter": "gap", "delta": 0.1}],
                }
            ],
        }
    }
    args = {"report": report, "selected": ["S2.gap", "S4.clear"], "plan": plan}
    with TestClient(app) as client:
        resp = client.post("/api/tool/zos_lde", json={"lens": raw, "args": args})
        assert resp.status_code == 200, resp.text[:300]
        result = resp.json()
        assert result["state"] == "ready", result["blockers"]
        assert result["rings"] == 8 and len(result["after"]["conditions"]) == 6
        adopted = Lens.model_validate(result["candidate"])
        assert adopted.surfaces[1].gap == 19.7
        assert adopted.surfaces[3].radius is None and adopted.surfaces[3].clear == 7.1
        assert adopted.surfaces[3].conic == 0.0
        project = client.post(
            "/api/project",
            json={
                "format": "opticcopilot.project/1",
                "lens": raw,
                "candidate": result["candidate"],
                "candidate_plan": result["candidate_plan"],
                "history": [],
                "optimize": plan,
                "tolerance": None,
                "analysis": {},
            },
        )
        assert project.status_code == 200
        assert project.json()["candidate"]["surfaces"][1]["gap"] == 19.7
    assert current.model_dump() == raw
    for prefix, design in (("before", current), ("after", adopted)):
        direct = execute("merit", plan["limits"], design)
        assert result[prefix]["merit"] == pytest.approx(direct["merit"])
        assert result[prefix]["worst_rms_um"] == pytest.approx(
            max(
                field["rms_um"]
                for state in direct["configurations"]
                for row in state["lines"]
                for field in row["fields"]
            )
        )
    # LDE 审查不再次调用或修改原生工程。
    assert native.events == [("extension", None), "disconnect"]


def test_lde_blocks_stale_unsupported_and_conflicting_inputs(native):
    current = lens()
    native.LDE.GetSurfaceAt(2).Thickness = 19.7
    report = execute("zos_compare", {"mode": "extension", "rings": 4}, current)
    args = {"report": report, "selected": ["S2.gap"]}
    for selected in [["S2.gap", "S2.gap"], ["S3.clear"], ["S2.n"]]:
        with pytest.raises(ValueError):
            execute("zos_lde", dict(args, selected=selected), current)
    clone = current.model_copy(deep=True)
    clone.surfaces[0].gap += 0.1
    with pytest.raises(ValueError, match="已变化"):
        execute("zos_lde", args, clone)
    rows = report["checks"][0]["items"]

    def cell(key):
        return next(item for item in rows if item["key"] == key)

    for key, value in [
        ("S2.Thickness mm", -2.0),
        ("S3.Stop", False),
        ("S3.Material", "N-BK7"),
        ("S1.n(W1)", 1.52),
        ("S1.Outer mm", 8.5),
        ("F2.Y °", 2.0),
        ("Image.Conic", 0.1),
        ("S1.Radius mm", True),
    ]:
        item = cell(key)
        copy = item.copy()
        item.update(actual=value, match=True, expected=value)
        outcome = execute("zos_lde", args, current)
        assert outcome["state"] == "blocked" and "candidate" not in outcome
        item.update(copy)
    rows.append(rows[0])
    with pytest.raises(ValueError, match="重复"):
        execute("zos_lde", args, current)
    rows.pop()
    rows.pop()
    assert execute("zos_lde", args, current)["state"] == "blocked"


def test_lde_hard_limit_bounds_and_planar_mapping(native):
    current = lens()
    native.LDE.GetSurfaceAt(2).Thickness = 19.7
    native.LDE.GetSurfaceAt(2).Radius = math.inf
    report = execute("zos_compare", {"mode": "extension", "rings": 2}, current)
    args = {"report": report, "selected": ["S2.gap"]}
    result = execute(
        "zos_lde",
        {
            **args,
            "plan": {
                "limits": {
                    "operands": [
                        {
                            "metric": "GAP",
                            "surface": 2,
                            "target": 19.8,
                            "relation": ">=",
                            "hard": True,
                        }
                    ]
                }
            },
        },
        current,
    )
    assert any(
        c["cell"] == "S2.radius" and c["after"] is None for c in result["changes"]
    )
    assert result["before"]["violations"] == [] and result["after"]["violations"]
    assert "candidate" not in result and result["state"] == "blocked"
    outside = execute(
        "zos_lde",
        {
            **args,
            "plan": {
                "variables": [
                    {"parameter": "gap", "surface": 2, "lower": 19.8, "upper": 21}
                ]
            },
        },
        current,
    )
    assert "candidate" not in outside and "初值" in outside["blockers"][0]


def test_offline_lde_read_original_is_untouched(native, tmp_path, monkeypatch):
    current = lens()
    for name, data in unpack(execute("zos_compare", {"rings": 3}, current)).items():
        (tmp_path / name).write_bytes(data)
    monkeypatch.chdir(tmp_path)
    original = tmp_path / "edited.zos"
    original.write_bytes(b"mock geometry")
    native.LDE.GetSurfaceAt(4).Thickness = 30.5
    monkeypatch.setattr(sys, "argv", ["run_zos.py", "--file", str(original)])
    assert runner.main() == 2
    assert native.events == [("standalone", None), "load.zos", "disconnect"]
    assert (
        original.read_bytes() == b"mock geometry"
        and not (tmp_path / "result/design.zos").exists()
    )
    report = json.loads(Path("result/report.json").read_bytes())
    assert report["source_file"]["sha256"] == sha256(original.read_bytes()).hexdigest()
    review = execute("zos_lde", {"report": report, "selected": ["S4.gap"]}, current)
    assert review["candidate"]["surfaces"][3]["gap"] == 30.5
    assert review["source"]["source_file"]["name"] == "edited.zos"


def test_lde_agent_uses_last_extension_only_and_never_auto_adopts(native):
    native.LDE.GetSurfaceAt(4).Thickness = 30.5
    calls = [
        ("zos_lde", {"report": {"checks": []}}),
        ("zos_lde", {}),
        ("zos_compare", {"mode": "extension", "rings": 4}),
        ("zos_lde", {}),
        ("zos_lde", {"selected": ["S4.gap"]}),
    ]

    def respond(request):
        body = json.loads(request.content)
        previous = [
            json.loads(m["content"]) for m in body["messages"] if m["role"] == "tool"
        ]
        idx = len(previous)
        if idx < len(calls):
            name, params = calls[idx]
            msg = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": str(idx),
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(params)},
                    }
                ],
            }
        else:
            assert "error" in previous[0] and "error" in previous[1]
            assert previous[2]["state"] == "mismatch"
            assert previous[3]["changes"][0]["cell"] == "S4.gap"
            assert previous[4]["state"] == "ready" and not previous[4]["adopted"]
            assert "candidate" not in previous[4]
            msg = {"role": "assistant", "content": "待用户审阅"}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    opts = AssistantSettings(endpoint="http://test/v1", model="protocol-test")
    result = run_agent(
        lens(),
        "对照已打开的交互扩展并复核 S4 像距修改",
        settings=opts,
        transport=httpx.MockTransport(respond),
    )
    assert len(result["actions"]) == 5 and result["candidate"] is None
    assert result["actions"][-1]["result"]["candidate"]["surfaces"][-1]["gap"] == 30.5
    assert native.events == [("extension", None), "disconnect"]
    for disabled in ("propose", "merit", "zos_compare", "zmx_export", "zos_lde"):
        opts.disabled_tools = [disabled]
        assert "zos_lde" not in prepare_agent(lens(), opts)[2]


def dls_plan():
    return {
        "variables": [{"surface": 4, "parameter": "gap", "lower": 30, "upper": 31}],
        "limits": {
            "operands": [
                {"metric": "GAP", "surface": 4, "target": 30.5, "scale": 0.1},
                {"metric": "REAY", "py": 0.5, "target": 0, "weight": 0},
            ]
        },
    }


@pytest.fixture
def dls(native):
    """模拟反远距 S4 像距目标，三个零权重监视行不参与优化。"""
    sys.modules["zospy"].constants = NS(
        Editors=NS(
            MFE=NS(
                MeritOperandType=NS(CTVA="CTVA", REAY="REAY"),
                MeritColumn=NS(**{f"Param{i}": i for i in range(1, 9)}),
            )
        ),
        Tools=NS(
            Optimization=NS(
                OptimizationAlgorithm=NS(DampedLeastSquares="DLS"),
                OptimizationCycles=NS(Automatic="auto"),
            )
        ),
    )
    face = native.LDE.GetSurfaceAt(4)

    def vary():
        face.ThicknessCell.Solve = "Variable"
        return True

    face.ThicknessCell = NS(Solve="Fixed", MakeSolveVariable=vary)

    class Row:
        Type = "BLNK"
        IsActive = True

        def ChangeType(self, code):
            self.Type = code
            self.cells = {
                i: NS(
                    IsActive=i <= (1 if code == "CTVA" else 6),
                    DataType="Integer" if i <= 2 else "Double",
                )
                for i in range(1, 9)
            }
            return True

        def GetOperandCell(self, col):
            return self.cells[col]

    class Editor:
        def __init__(self):
            self.rows = [Row()]

        @property
        def NumberOfOperands(self):
            return len(self.rows)

        def GetOperandAt(self, i):
            return self.rows[i - 1]

        def AddOperand(self):
            self.rows.append(Row())
            return self.rows[-1]

        def CalculateMeritFunction(self):
            row, *monitors = self.rows
            assert row.Type == "CTVA" and row.cells[1].IntegerValue == 4
            assert row.Weight == 100 and row.Target == 30.5
            row.Value = face.Thickness
            for index, r in enumerate(monitors):
                assert r.Type == "REAY" and not r.Weight
                assert [r.cells[j].IntegerValue for j in (1, 2)] == [5, 1]
                assert [r.cells[j].DoubleValue for j in (3, 4, 5, 6)] == [
                    0,
                    index / 2,
                    0,
                    0.5,
                ]
                r.Value = float(index)
            if native.status == "bad_target":
                row.Target += 1
            if native.status == "bad_value":
                row.Value = math.nan
            if native.status == "reload" and native.SystemFile.endswith(".zos"):
                row.Value += 1
            return abs(row.Value - row.Target)

    def solve():
        assert tool.Algorithm == "DLS" and tool.Cycles == "auto"
        native.events.append("DLS")
        if native.status != "unchanged":
            face.Thickness = 30.5

    tool = NS(
        Variables=1,
        RunAndWaitForCompletion=solve,
        Succeeded=True,
        Close=lambda: native.events.append("close"),
        ErrorMessage="test",
    )
    native.MFE = Editor()
    native.Tools = NS(OpenLocalOptimization=lambda: tool)
    return native


def test_dls_http_and_full_recheck(dls):
    raw = lens().model_dump()
    client = TestClient(app)
    args = {"mode": "standalone", "rings": 2, "plan": dls_plan()}
    response = client.post("/api/tool/zos_optimize", json={"lens": raw, "args": args})
    assert response.status_code == 200, response.text[:256]
    report = response.json()
    assert report["state"] == "optimized" and report["comparisons"] == []
    assert dls.events == [
        ("standalone", None),
        "load.zmx",
        "DLS",
        "close",
        "save",
        "new",
        "load.zos",
        "disconnect",
    ]
    assert report["dls"]["before"]["merit"] == pytest.approx(1 / 6)
    assert report["dls"]["after"]["values"] == [30.5, 0, 1, 2]
    assert unpack(report)["optimized.zos"] == b"mock-native-archive"
    reviewed = client.post(
        "/api/tool/zos_lde",
        json={"lens": raw, "args": {"report": report, "plan": dls_plan()}},
    ).json()
    assert reviewed["state"] == "ready" and reviewed["selected"] == ["S4.gap"]
    assert reviewed["after"]["merit"] == 0
    assert reviewed["before"]["merit"] == pytest.approx(100 / 36)
    assert reviewed["before"]["values"][0] == pytest.approx(92 / 3)
    assert reviewed["candidate"]["surfaces"][-1]["gap"] == 30.5
    assert raw == lens().model_dump()
    for changes in ({"selected": ["S4.gap"]}, {"plan": None}):
        with pytest.raises(ValueError, match="整组"):
            execute(
                "zos_lde", {"report": report, "plan": dls_plan(), **changes}, lens()
            )
    plan = dls_plan()
    plan["variables"][0]["lower"] = 29
    with pytest.raises(ValueError, match="方案"):
        execute("zos_lde", {"report": report, "plan": plan}, lens())
    items = {r["key"]: r for r in report["checks"][0]["items"]}

    def review():
        return execute("zos_lde", {"report": report, "plan": dls_plan()}, lens())

    for key, value, reason in [
        ("S1.Thickness mm", 3.1, "未授权"),
        ("S4.Thickness mm", 31.2, "上下界"),
        ("S4.Thickness mm", 30.8, "未降低"),
    ]:
        old = items[key]["actual"]
        items[key]["actual"] = value
        blocked = review()
        assert "candidate" not in blocked and reason in str(blocked["blockers"])
        items[key]["actual"] = old
    report["dls"]["after"]["values"].pop()
    with pytest.raises(ValueError, match="缺行"):
        review()


@pytest.mark.parametrize(
    "failure,reason",
    [
        ("bad_target", "Target"),
        ("bad_value", "评价函数无效"),
        ("count", "变量数"),
        ("reload", "重载"),
        ("failed", "未完成"),
    ],
)
def test_dls_fail_closed(dls, failure, reason):
    dls.status = failure
    tool = dls.Tools.OpenLocalOptimization()
    if failure == "count":
        tool.Variables = 2
    if failure == "failed":
        tool.Succeeded = False
    with pytest.raises((ValueError, RuntimeError), match=reason):
        execute("zos_optimize", {"mode": "standalone", "plan": dls_plan()}, lens())
    assert dls.events[-1] == "disconnect"
    assert ("close" in dls.events) == (failure in ("count", "reload", "failed"))
    assert ("DLS" in dls.events) == (failure in ("reload", "failed"))


def test_offline_dls_requires_explicit_mode(dls, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = execute("zos_optimize", {"plan": dls_plan()}, lens())
    for key, content in unpack(report).items():
        Path(key).write_bytes(content)
    ref = json.loads(Path("reference.json").read_bytes())
    for mode, opts in [
        ("standalone", {}),
        ("extension", {"optimize": True}),
        ("standalone", {"optimize": True, "native_file": Path("input.zos")}),
    ]:
        with pytest.raises(ValueError):
            runner.run(ref, Path("design.zmx").read_bytes(), mode, **opts)
    assert not dls.events
    monkeypatch.setattr(sys, "argv", ["run_zos.py", "--optimize"])
    original = Path("reference.json").read_bytes()
    Path("reference.json").write_bytes(original + b" ")
    with pytest.raises(ValueError, match="reference.json"):
        runner.main()
    assert not dls.events
    Path("reference.json").write_bytes(original)
    dls.status = "unchanged"
    assert runner.main() == 0
    returned = json.loads(Path("result/report.json").read_bytes())
    assert returned["reference_sha256"] == report["reference_sha256"]
    assert (
        returned["state"] == "unimproved" and not Path("result/optimized.zos").exists()
    )
    blocked = execute("zos_lde", {"report": returned, "plan": dls_plan()}, lens())
    assert blocked["state"] == "blocked" and "candidate" not in blocked


def test_mfe_preserves_whole_plan_or_refuses():
    def prepare(plan):
        return execute(
            "zos_optimize", {"plan": plan, "line": 1}, lens("achromatic_doublet")
        )

    plan = dls_plan()
    plan["variables"] = [{"surface": 1, "parameter": "gap", "lower": 0, "upper": 100}]
    plan["limits"]["operands"] = [
        {"metric": "EFL", "target": 100, "scale": 2, "weight": 3},
        {"metric": "REAY", "target": 0, "field_deg": 0, "py": 0.25, "weight": 0},
    ]
    rows = prepare(plan)["optimization"]["rows"]
    assert len(rows) == 6 and [r["parameters"][1] for r in rows] == [1, 2, 3] * 2
    assert [r["weight"] for r in rows] == [0.75] * 3 + [0.0] * 3
    for operand in (
        {"metric": "RMS", "target": 0},
        {"metric": "ZERN", "zernike_j": 1, "target": 0},
        {"metric": "EFL", "target": 50, "relation": ">=", "hard": True},
    ):
        plan["limits"]["operands"].append(operand)
        with pytest.raises(ValueError, match="第 3 行"):
            prepare(plan)
        plan["limits"]["operands"].pop()
    plan["limits"]["operands"][0]["weight"] = 0
    with pytest.raises(ValueError, match="正权重"):
        prepare(plan)
    plan["variables"][0]["parameter"] = "clear"
    with pytest.raises(ValueError, match="clear"):
        prepare(plan)
    plan["variables"] = [{"surface": 1, "parameter": "gap"}]
    with pytest.raises(ValueError, match="上下限"):
        prepare(plan)
    with pytest.raises(ValueError, match="mode"):
        execute("zos_optimize", {"plan": plan, "mode": "extension"}, lens())


def test_agent_dls_only_current_working_plan(dls):
    from opticcopilot.design import Optimization

    plan = Optimization.model_validate(dls_plan())
    opts = AssistantSettings(endpoint="http://test/v1", model="protocol-test")
    for disabled in (
        "optimize",
        "zos_lde",
        "zos_compare",
        "merit",
        "propose",
        "zmx_export",
    ):
        assert (
            "zos_optimize"
            not in prepare_agent(
                lens(),
                opts.model_copy(update={"disabled_tools": {disabled}}),
                working_plan=plan,
            )[2]
        )
    assert (
        "zos_optimize"
        not in prepare_agent(lens(), opts, plan=plan, working_plan=plan)[2]
    )
    assert "zos_optimize" not in prepare_agent(lens(), opts)[2]

    def respond(request):
        body = json.loads(request.content)
        params = next(
            t["function"]["parameters"]
            for t in body["tools"]
            if t["function"]["name"] == "zos_optimize"
        )
        assert "plan" not in params["properties"]
        results = [
            json.loads(m["content"]) for m in body["messages"] if m["role"] == "tool"
        ]
        calls = [
            ("zos_optimize", {"plan": {}}),
            ("zos_optimize", {"mode": "standalone"}),
            ("zos_lde", {}),
        ]
        i = len(results)
        if i < len(calls):
            name, args = calls[i]
            msg = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": str(i),
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ],
            }
        else:
            assert "error" in results[0] and results[1]["state"] == "optimized"
            assert (
                "zip" not in results[1]
                and results[2]["state"] == "ready"
                and not results[2]["adopted"]
            )
            msg = {"role": "assistant", "content": "待审阅"}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    result = run_agent(
        lens(),
        "原生 DLS 优化并整组复核",
        working_plan=plan,
        settings=opts,
        transport=httpx.MockTransport(respond),
    )
    assert result["candidate"] is None and dls.events.count("DLS") == 1


def test_better_native_merit_outside_bounds_does_not_release_file(dls):
    plan = dls_plan()
    plan["variables"][0]["lower"] = 30.6
    result = execute("zos_optimize", {"mode": "standalone", "plan": plan}, lens())
    assert result["state"] == "optimized"
    assert "超出" in result["native_issues"][0]
    assert "optimized.zos" not in unpack(result)
    blocked = execute("zos_lde", {"report": result, "plan": plan}, lens())
    assert "candidate" not in blocked and "上下界" in str(blocked["blockers"])


@pytest.mark.parametrize(
    "name",
    [
        "achromatic_doublet",
        "cooke_triplet_optiland",
        "hyperbolic_singlet",
        "double_gauss",
        "retrofocus",
        "telephoto",
    ],
)
def test_mfe_axis_focus_against_bounded_analytic_shift(name):
    """沿末面出射直线移动像面，y(d)=y(0)+d·M/N。解析最小化平方和。"""
    from opticcopilot.aberrations import SingleRay, single_ray

    current = lens(name)
    original = current.model_dump()
    last = len(current.surfaces)
    gap = current.surfaces[-1].gap
    heights, slopes = [], []
    pupil = (0.35, 0.7, 1.0)
    for py in pupil:
        for line in range(len(current.wavelengths)):
            image = single_ray(current, SingleRay(py=py, line=line))["path"][-1]
            assert image["surface"] == "image" and image["passed"]
            _, m, n = image["incoming_lmn"]
            heights.append(image["xyz_mm"][1])
            slopes.append(m / n)
    shift = -math.sumprod(heights, slopes) / math.sumprod(slopes, slopes)
    target = gap + max(-8, min(8, shift))
    plan = {
        "method": "dls",
        "variables": [
            {"surface": last, "parameter": "gap", "lower": gap - 8, "upper": gap + 8}
        ],
        "limits": {
            "operands": [
                *[
                    {
                        "metric": "REAY",
                        "target": 0,
                        "field_deg": 0,
                        "py": y,
                        "scale": 0.01,
                    }
                    for y in pupil
                ],
                {"metric": "GAP", "surface": last, "target": gap, "weight": 0},
                {"metric": "EFL", "target": 0, "weight": 0},
            ]
        },
    }
    prepared = execute(
        "zos_optimize",
        {"plan": plan, "line": len(current.wavelengths) // 2, "rings": 12},
        current,
    )
    rows = prepared["optimization"]["rows"]
    assert [r["local"] for r in rows if r["weight"]] == pytest.approx(
        heights, abs=1e-12
    )
    assert len(rows) == len(heights) + 1 + len(current.wavelengths)
    local = execute("optimize", plan, current)
    assert current.model_dump() == original
    assert local["feasible"] and local["converged"]
    assert local["candidate"]["surfaces"][-1]["gap"] == pytest.approx(target, abs=1e-8)
    if name == "hyperbolic_singlet":
        assert abs(shift) < 1e-10 and not local["improved"]
    if name == "telephoto":
        assert shift < -8 and target == gap - 8

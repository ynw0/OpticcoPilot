import asyncio
import json
import sys
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_stdio():
    async def check():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "opticcopilot.mcp_server"]
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            assert {
                "optimize",
                "analyze",
                "search",
                "compare",
                "ghosts",
                "illuminate",
            } <= names
            file = Path(__file__).resolve().parents[1] / "examples" / "singlet.json"
            r = await client.call_tool(
                "compare", {"lens": json.loads(file.read_text()), "args": {}}
            )
            assert not r.isError
            assert r.structuredContent["checks"][0]["spread_mm"] < 1e-8
            status = await client.call_tool("zos_connection", {"args": {}})
            assert not status.isError and not status.structuredContent["connected"]
            lens = json.loads(file.with_name("retrofocus.json").read_text())
            package = await client.call_tool(
                "zos_compare", {"lens": lens, "args": {"rings": 2}}
            )
            assert not package.isError
            assert package.structuredContent["state"] == "prepared"
            assert package.structuredContent["local"][0]["launched"] == 19
            task = await client.call_tool(
                "zos_optimize",
                {
                    "lens": lens,
                    "args": {
                        "rings": 2,
                        "max_rms_increase_um": 0,
                        "plan": {
                            "variables": [
                                {
                                    "surface": 4,
                                    "parameter": "gap",
                                    "lower": 29,
                                    "upper": 32,
                                }
                            ],
                            "limits": {
                                "operands": [
                                    {"metric": "GAP", "surface": 4, "target": 30.5}
                                ]
                            },
                        },
                    },
                },
            )
            assert not task.isError
            assert task.structuredContent["state"] == "prepared"
            assert task.structuredContent["optimization"]["max_rms_increase_um"] == 0
            assert task.structuredContent["optimization"]["rows"][0]["code"] == "CTVA"
            from opticcopilot.zos_runner import expected_readback

            with ZipFile(BytesIO(b64decode(package.structuredContent["zip"]))) as archive:
                report = json.loads(archive.read("report.json"))
                ref = json.loads(archive.read("reference.json"))
            report["connection"].update(connected=True, mode="extension", opticstudio="mock")
            report["checks"] = [{"stage":"extension","items":[
                {"key":key, "actual":30.5 if key=="S4.Thickness mm" else value}
                for key,value in expected_readback(ref).items()
            ]}]
            proposal = await client.call_tool(
                "zos_lde", {"lens":lens,"args":{"report": report, "selected":["S4.gap"]}}
            )
            assert not proposal.isError
            assert proposal.structuredContent["candidate"]["surfaces"][-1]["gap"] == 30.5

    asyncio.run(check())


def test_integrated_analysis_tools_stdio():
    """Run the new numerical/requirement tools through the actual MCP process."""

    async def check():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "opticcopilot.mcp_server"]
        )
        lens = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_text()
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()

            async def call(name, args, prescription=None):
                payload = {"args": args}
                if prescription is not None:
                    payload["lens"] = prescription
                response = await client.call_tool(name, payload)
                assert not response.isError, response.content
                return response.structuredContent

            spot = await call(
                "standard_spot", {"sampling": 2, "include_points": True}, lens
            )
            assert spot["fields"][0]["arrived"] == len(spot["fields"][0]["spots_mm"])
            assert spot["engine"].endswith("SpotDiagram")
            merit = await call(
                "merit",
                {
                    "operands": [
                        {"metric": "CHRD", "field_deg": 5, "target": 0},
                        {"metric": "AIMERR", "field_deg": 5, "target": 0},
                        {"metric": "MAX", "row_a": 1, "configuration": "基准", "target": 0},
                    ]
                },
                lens,
            )
            first, second, aim, worst = merit["operands"]
            assert first["value"] == pytest.approx(0, abs=1e-9)
            assert aim["value"] == pytest.approx(0, abs=1e-6)
            assert second["value"] > 0
            assert worst["value"] == second["value"]
            assert worst["source_scope"] == second["scope"]
            wizard = await call(
                "optimization_targets",
                {"objective": "worst_rms", "min_edge_mm": 1.5},
                lens,
            )
            reviewed = await call("merit", wizard["plan"]["limits"], lens)
            rows = reviewed["operands"]
            assert rows[-2]["value"] == max(r["value"] for r in rows[:2])
            assert rows[-1]["metric"] == "EDGE" and rows[-1]["hard"]
            retrofocus = json.loads(
                (
                    Path(__file__).resolve().parents[1] / "examples/retrofocus.json"
                ).read_text()
            )
            spacer = await call(
                "optimization_targets",
                {
                    "spacers": [
                        {
                            "surface": 2,
                            "inner_radius_mm": 9,
                            "outer_radius_mm": 10,
                            "thickness_mm": 20,
                        }
                    ]
                },
                retrofocus,
            )
            (row,) = spacer["dimensions"]
            assert row["metric"] == "SPACER" and row["violated"] and row["uses_land"]
            # S2 与 S3 球面外沿分别取 r=9 和 r=7 的矢高，外侧等高。
            assert row["value"] == pytest.approx(20 + (10 - 51**0.5) - (15 - 144**0.5))
            wave = await call(
                "engineering", {"kind": "wave_rms_spectrum", "rings": 4}, lens
            )
            assert wave["points"][0]["rms_waves"] >= 0
            mtf = await call(
                "engineering",
                {
                    "kind": "geometric_focus_mtf",
                    "rings": 4,
                    "steps": 1,
                    "frequency_samples": 7,
                },
                lens,
            )
            assert mtf["samples"][1]["mtf"]["T"][0] == pytest.approx(1)
            energy = await call("engineering", {
                "kind": "diffraction_energy", "grid": 64, "rings": 4,
                "energy_bins": 31, "source_width_um": 10,
            }, lens)
            assert 0 < energy["summary"]["circle_fraction"] <= 1
            assert len(energy["energy_curves"]["total"]["extended_s"]) == 31
            glass = await call(
                "glass_catalog", {"operation": "compare", "materials": ["schott:N-BK7"]}
            )
            assert glass["rows"][0]["nd"] > 1
            bundled = await call("glass_catalog", {
                "operation": "compare", "materials": ["agf:builtin-CDGM:H-K9L"],
                "wavelengths": [480, 550, 650],
            })
            assert bundled["rows"][0]["provenance"]["origin"] == "builtin"
            assert bundled["rows"][0]["indices"][1] == pytest.approx(1.518521291033449)

            tol = await call(
                "tolerance",
                {
                    "deviations": [{"surface": 2, "parameter": "gap", "sigma": 0.01}],
                    "covariance": [[0.0001]],
                    "limits": {},
                    "trials": 2,
                    "seed": 7,
                },
                lens,
            )
            assert tol["error_statistics"]["count"] == 2
            report = await call(
                "professional_report",
                {"rings": 4, "grid": 64, "frequency_lp_mm": 30},
                lens,
            )
            assert report["complete"] and report["conditions"]
            other = json.loads(json.dumps(lens))
            other["surfaces"][-1]["gap"] += 0.1
            compared = await call(
                "version_compare",
                {
                    "other": other,
                    "report": {"rings": 4, "grid": 64, "frequency_lp_mm": 30},
                },
                lens,
            )
            assert compared["differences"]["surfaces"]
            draft = await call(
                "requirements_validate",
                {
                    "source_text": "焦距 50 mm",
                    "draft": {
                        "purpose": "成像",
                        "requirements": [
                            {
                                "metric": "EFL",
                                "name": "焦距",
                                "relation": "=",
                                "value": 50,
                                "unit": "mm",
                                "priority": "hard",
                                "source": "焦距 50 mm",
                            }
                        ],
                    },
                },
            )
            assert draft["normalized_requirements"]

    asyncio.run(check())

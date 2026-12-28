"""Run against a local workbench. Only the model is simulated, via a loopback SSE server."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

from playwright.sync_api import expect, sync_playwright


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.efforts.append(request.get("reasoning_effort"))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(delta, reason=None):
            data = {"choices": [{"delta": delta, "finish_reason": reason}]}
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
            self.wfile.flush()

        if request["messages"][-1]["role"] == "user":
            send({"reasoning_content": "PRIVATE", "content": "<thin"})
            send({"content": "k>PRIVATE</think>先用 **DLS** 复核末面间隔。"})
            send(
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "opt",
                            "function": {"name": "optimize", "arguments": "{}"},
                        }
                    ]
                },
                "tool_calls",
            )
        else:
            self.server.answer.wait(30)
            send(
                {
                    "content": f"## 优化结果\n\n**已复核**\n\n|面|间隔|\n|---|---|\n|S{self.server.surface}|{self.server.target} mm|"
                }
            )
            self.server.finish.wait(30)
            send({"content": "\n\n请核对后采用候选。"}, "stop")


def check_resize(page, selector):
    panel = page.locator(selector)
    for edge in ("n", "s", "w", "e", "nw", "ne", "sw", "se"):
        before = panel.bounding_box()
        handle = panel.locator(f':scope > [data-edge="{edge}"]').bounding_box()
        x, y = (handle[p] + handle[d] / 2 for p, d in [("x", "width"), ("y", "height")])
        dx = 9 if "w" in edge else -9 if "e" in edge else 0
        dy = 9 if "n" in edge else -9 if "s" in edge else 0
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy, steps=3)
        page.mouse.up()
        after = panel.bounding_box()
        for key, diff in {
            "x": max(dx, 0),
            "y": max(dy, 0),
            "width": -abs(dx),
            "height": -abs(dy),
        }.items():
            assert abs(after[key] - before[key] - diff) < 1, (
                selector,
                edge,
                key,
                before,
                after,
            )


def exercise(page, url, server, snapshots, double_gauss):
    def screenshot(name):
        if snapshots:
            page.screenshot(path=snapshots / f"{name}.png")

    page.add_init_script(f"""localStorage.setItem('optic.preferences', JSON.stringify({{
        endpoint:'http://127.0.0.1:{server.server_port}',model:'local-test', stream:true
    }}))""")
    page.goto(url)
    expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
    if double_gauss:
        lens = page.request.get(url.rstrip("/") + "/api/examples/double-gauss").json()
    else:
        lens = json.loads(
            (Path(__file__).parents[1] / "examples/retrofocus.json").read_text()
        )
    server.target = target = 29.5 if double_gauss else 30.5
    server.surface = surface = len(lens["surfaces"])
    plan = {
        "method": "dls",
        "starts": 3,
        "max_evaluations": 12,
        "variables": [
            {"surface": surface, "parameter": "gap", "lower": 29, "upper": 32}
        ],
        "limits": {
            "operands": [{"metric": "GAP", "surface": surface, "target": target}]
        },
    }
    project = {
        "format": "opticcopilot.project/1",
        "lens": lens,
        "candidate": None,
        "history": [],
        "analysis": {"rings": 6, "grid": 128, "frequency": 50},
        "tolerance": None,
        "optimize": plan,
    }
    page.locator("#projectFile").set_input_files(
        {
            "name": "trial.optic.json",
            "mimeType": "application/json",
            "buffer": json.dumps(project).encode(),
        }
    )
    expect(page.locator("#name")).to_have_value(lens["name"])
    page.locator("#toggleAgent").click()
    expect(page.locator("#mode")).to_be_hidden()
    assert page.locator("#args").bounding_box()["height"] < 50
    page.locator("#agentMore").click()
    page.locator("#manualTools").click()
    expect(page.locator("#mode")).to_be_visible()
    page.locator("#mode").select_option("agent")
    page.locator("#agentConfig").click()
    check_resize(page, "#workspaceInfo")
    page.locator("#closeInfo").click()
    page.locator("#reasoningEffort").select_option("high")
    page.locator("#args").fill("沿用工作方案，优化末面间隔并检查结果。")
    page.locator("#launch").click()
    expect(page.locator("#previewStage")).to_contain_text("工作副本", timeout=60000)
    expect(page.locator("#agentLive .toolGroup[open]")).to_be_visible()
    expect(page.locator("#agentLive")).not_to_contain_text("PRIVATE")
    expect(page.locator("#previewRows .previewChange")).to_have_count(1)
    original = page.locator('#rows tr:last-child [data-param="gap"]')
    expect(original).to_have_value(str(lens["surfaces"][-1]["gap"]))
    expect(page.locator("#previewMetrics")).to_contain_text("加权 RMS")
    cell = page.locator("#previewRows .previewChange").bounding_box()
    grid = page.locator("#surfaceGrid").bounding_box()
    assert cell["y"] + cell["height"] <= grid["y"] + grid["height"]
    screenshot("working")
    page.locator("#togglePreview").click()
    expect(original).to_be_visible()
    page.locator("#togglePreview").click()
    expect(original).to_be_hidden()
    page.locator("#newProjectTab").click()
    expect(page.locator("#previewBar")).to_be_hidden()
    page.locator("#projectTabStrip [role=tab]").filter(
        has_text=lens["name"][:3]
    ).click()
    expect(page.locator("#previewRows")).to_be_visible()
    server.answer.set()
    expect(page.locator("#agentLive .agentMarkdown table")).to_be_visible(timeout=10000)
    expect(page.locator("#agentLive .toolGroup[open]")).to_have_count(0)
    screenshot("stream")
    server.finish.set()
    expect(page.locator("#chat .agentAnswer table")).to_be_visible()
    expect(page.locator("#chat .toolGroup[open]")).to_have_count(0)
    expect(page.locator("#chat")).not_to_contain_text("PRIVATE")
    expect(page.locator("#previewStage")).to_contain_text("待采用候选")
    assert server.efforts == ["high", "high"]
    screenshot("answer")
    page.locator("#chat .toolGroup > summary").click()
    expect(page.locator("#chat .toolGroup")).to_contain_text("先用 DLS")
    page.locator("#chat .trialTable > summary").click()
    expect(page.locator("#chat .trialTable")).to_contain_text("加密复核")
    expect(page.locator("#chat .trialTable")).to_contain_text(f"S{surface}.gap")
    page.locator("#apply").click()
    expect(page.locator("#previewBar")).to_be_hidden()
    expect(original).to_be_visible()
    assert abs(float(original.input_value()) - target) < 1e-4
    page.locator("#undo").click()
    expect(original).to_have_value(str(lens["surfaces"][-1]["gap"]))
    check_resize(page, "#assistant")
    # A second request uses the restored prescription and conversation, then stops
    # while the provider is waiting to send the final answer.
    server.answer.clear()
    page.locator("#args").fill("再复核一次。")
    page.locator("#launch").click()
    expect(page.locator("#previewStage")).to_contain_text("工作副本", timeout=60000)
    with page.expect_response(
        lambda r: r.request.method == "DELETE" and "/api/jobs/" in r.url
    ):
        page.locator("#agentLive").get_by_role("button", name="停止").click()
    server.answer.set()
    expect(page.locator("#previewBar")).to_be_hidden()
    expect(page.locator("#agentLive")).to_be_hidden(timeout=15000)
    expect(page.locator("#candidate")).to_be_hidden()
    expect(original).to_have_value(str(lens["surfaces"][-1]["gap"]))


def smoke(url, chromium, snapshots, double_gauss):
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server, sync_playwright() as p:
        server.answer, server.finish, server.efforts = Event(), Event(), []
        Thread(target=server.serve_forever, daemon=True).start()
        browser = p.chromium.launch(headless=True, executable_path=chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            exercise(page, url, server, snapshots, double_gauss)
            assert not errors, errors
        except Exception:
            print(
                "Page errors:",
                errors,
                "status:",
                page.locator("#status").text_content(),
            )
            if snapshots:
                page.screenshot(path=snapshots / "error.png")
            raise
        finally:
            server.answer.set()
            server.finish.set()
            server.shutdown()
            browser.close()
    print(
        "PASS: live DLS editor, project isolation, SSE Markdown, folded tools, effort, adoption/undo and eight-edge resizing"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--url", default="http://127.0.0.1:8768/")
    cli.add_argument("--double-gauss", action="store_true")
    cli.add_argument("--chromium")
    cli.add_argument("--snapshots", type=Path)
    smoke(**vars(cli.parse_args()))

"""Browser regression for local conversation memory and the analysis reader."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

FACT = "本工程入瞳固定为 25 mm"


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msg = request["messages"][-1]
        reply = {"role": "assistant", "content": "已核对工程约束。"}
        if isinstance(msg["content"], list):
            assert request["tool_choice"]["function"]["name"] == "review_requirements"
            assert any(p["type"] == "image_url" for p in msg["content"])
            draft = {
                "purpose": "成像",
                "requirements": [
                    {
                        "metric": "BFL",
                        "name": "错行测试",
                        "source_image": 1,
                        "source": "口径 加结构 Φ11",
                        "priority": "hard",
                        "relation": "<=",
                        "value": 11,
                        "unit": "mm",
                    }
                ],
            }
            reply["tool_calls"] = [
                {
                    "id": "table",
                    "type": "function",
                    "function": {
                        "name": "review_requirements",
                        "arguments": json.dumps(draft),
                    },
                }
            ]
        elif msg["role"] == "user" and msg["content"].startswith("模拟失败"):
            self.send_error(401)
            return
        elif msg["role"] == "user" and msg["content"].startswith("核对并导出日志"):
            reply["tool_calls"] = [
                {
                    "id": "trace",
                    "type": "function",
                    "function": {
                        "name": "analyze",
                        "arguments": '{"frequency":50,"rings":4,"grid":64}',
                    },
                },
                {
                    "id": "bad",
                    "type": "function",
                    "function": {
                        "name": "through_focus",
                        "arguments": '{"defocus_mm":0.1}',
                    },
                },
            ]
        elif msg["role"] == "user" and FACT in msg["content"]:
            args = {
                "action": "add",
                "target": "project",
                "scope": "全系统",
                "text": FACT,
                "category": "constraint",
                "quote": FACT,
            }
            reply["tool_calls"] = [
                {
                    "id": "x",
                    "type": "function",
                    "function": {"name": "memory", "arguments": json.dumps(args)},
                }
            ]
        self.server.seen.append(request)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": reply}]}).encode())


def exercise(page, url, server, snap):
    page.add_init_script(f"""localStorage.setItem("optic.preferences", JSON.stringify({{
      endpoint:"http://127.0.0.1:{server.server_port}",model:"local-test",stream:false
    }}))""")
    page.goto(url)
    expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
    page.get_by_role("button", name="设计库", exact=True).click()
    page.locator("#example").click()
    expect(page.locator("#name")).to_have_value("双高斯 · 50 mm F/2")
    page.locator("#toggleAgent").click()
    page.locator("#args").fill(FACT + "，请说一下下一步。")
    page.locator("#launch").click()
    card = page.locator("#chat .agentMemory")
    expect(card).to_contain_text("已自动保存", timeout=10000)
    expect(card).to_contain_text("来源第 1 轮")
    page.locator("#chatFeed").evaluate("el=>el.scrollTop=0")
    snap("memory")
    page.locator("#newChat").click()

    def context():
        page.locator("#agentMore").click()
        with page.expect_response("**/api/agent/context") as response:
            page.locator("#agentContext").click()
        page.locator("#closeInfo").click()
        return response.value.json()["context"]

    assert FACT in context()
    page.locator("#chatSessions").click()
    page.locator("#infoContent").get_by_role("button", name="打开", exact=True).click()
    card.get_by_role("button", name="撤销").click()
    expect(card).to_contain_text("已撤销")
    assert FACT not in context()
    page.locator("#newChat").click()
    page.locator("#chatSessions").click()
    page.locator("#infoContent").get_by_role(
        "button", name="整理记忆", exact=True
    ).click()
    page.get_by_role("button", name="开始整理").click()
    expect(page.locator("#infoContent .agentMemory")).to_contain_text("已自动保存")
    extraction = server.seen[-1]
    assert [tool["function"]["name"] for tool in extraction["tools"]] == ["memory"]
    assert "已核对工程约束" not in extraction["messages"][-1]["content"]
    assert "surfaces" not in extraction["messages"][-1]["content"]
    page.locator("#closeInfo").click()
    assert FACT in context()
    page.locator("#toggleAgent").click()
    page.get_by_role("button", name="分析", exact=True).click()
    page.locator("#mtfView").click()
    expect(page.locator("#qualityHighlights")).to_contain_text(
        "最低 FFT MTF", timeout=60000
    )
    panel = page.locator("#analysis")
    base = panel.bounding_box()
    page.locator("#analysis .analysisFull").click()
    assert panel.bounding_box()["height"] == page.viewport_size["height"]
    page.locator("#analysis .analysisCompact").click()
    graph = page.locator("#mtf")
    snap("mtf")
    first = page.evaluate("activeAnalysis.result.lines[0].fields[0].mtf.T")
    sample = next(i for i, x in enumerate(first["frequency"]) if x > 30)
    frequency = first["frequency"][sample]
    modulation = first["modulation"][sample]

    def read_sample(plot):
        box = plot.bounding_box()
        x = box["x"] + box["width"] * (52 + 474 * frequency / 100) / 560
        page.mouse.move(x, box["y"] + 0.4 * box["height"])
        expect(page.locator("#graphHint")).to_contain_text(
            f"{frequency:.6g} → {modulation:.6g}"
        )

    read_sample(graph)
    graph.click()
    expect(page.locator("#graphViewer")).to_be_visible()
    page.locator("#graphMore").click()
    expect(page.locator("#graphScale")).to_have_text("140%")
    read_sample(page.locator("#graphImage"))
    page.locator("#graphFit").click()
    page.locator("#graphImage").hover()
    expect(page.locator("#graphHint")).to_contain_text("° T")
    snap("reader")
    page.keyboard.press("Escape")
    expect(page.locator("#graphViewer")).to_be_hidden()
    page.keyboard.press("Escape")
    assert panel.bounding_box() == base
    head = page.locator("#analysis .windowTitle strong").bounding_box()
    x, y = head["x"] + 40, head["y"] + 10
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, 35, steps=5)
    page.mouse.up()
    assert panel.bounding_box()["y"] < 50
    page.locator("#view").select_option("through_focus")
    expect(page.locator("#diagnostic .resultHighlights")).to_contain_text(
        "采样最小 RMS", timeout=60000
    )
    panel.locator(".graphOpen").click()
    expect(page.locator("#graphTitle")).to_contain_text("1 / 2")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#graphTitle")).to_contain_text("2 / 2")
    page.locator("#graphImage").hover()
    expect(page.locator("#graphHint")).to_contain_text("→")
    page.locator("#graphClose").click()
    page.locator("#analysis .analysisFull").click()
    plots = page.locator("#diagnostic .analysisCharts figure")
    assert plots.nth(0).bounding_box()["y"] == plots.nth(1).bounding_box()["y"]
    samples = page.evaluate("activeAnalysis.result.samples")
    best = min(samples, key=lambda s: s["rms_um"])
    summary = page.locator("#diagnostic .resultHighlights > div").first
    expect(summary).to_contain_text(f"{best['rms_um']:.5g} μm")
    expect(summary).to_contain_text(f"{best['dz_mm']:.5g} mm")
    snap("focus")
    page.set_viewport_size({"width": 780, "height": 660})
    assert plots.nth(0).bounding_box()["y"] < plots.nth(1).bounding_box()["y"]
    page.set_viewport_size({"width": 1440, "height": 900})
    for kind, label in [
        ("fans", "子午 ΔY"),
        ("longitudinal", "轴向偏移"),
        ("field", "最大畸变绝对值"),
        ("field_survey", "最低相对照度"),
        ("spot_matrix", "最大质心 RMS"),
        ("psf", "Strehl 比"),
        ("footprint", "最小径向余量"),
        ("ray", "光线状态"),
        ("energy", "80% 能量半径"),
        ("zernike", "拟合残差 RMS"),
        ("opd", "峰谷值"),
    ]:
        page.locator("#view").select_option(kind)
        expect(page.locator("#diagnostic .resultHighlights")).to_contain_text(
            label, timeout=30000
        )
        if kind == "spot_matrix":
            cell = page.locator("#diagnostic .spot-matrix canvas").first
            assert cell.bounding_box()["width"] > 300
            cell.click()
            expect(page.locator("#graphTitle")).to_contain_text("546.074 nm")
            page.keyboard.press("Escape")
        snap(kind)
    page.keyboard.press("Escape")
    page.locator("#analysis button[title=关闭]").click()
    page.locator("#toggleAgent").click()
    page.locator("#args").fill("核对并导出日志")
    page.locator("#launch").click()
    expect(page.get_by_text("查看并导出运行日志", exact=True)).to_be_visible(
        timeout=20000
    )
    page.locator("#args").fill("模拟失败 password=redact-me")
    page.locator("#launch").click()
    expect(page.locator("#chat .agentInterruption")).to_contain_text(
        "401", timeout=15000
    )

    def export_log():
        calls = len(server.seen)
        page.locator("#agentMore").click()
        page.locator("#exportRunLog").click()
        with page.expect_download() as downloaded:
            page.get_by_role("button", name="下载运行日志 JSON").click()
        raw = Path(downloaded.value.path()).read_text()
        assert "redact-me" not in raw and "task_id" not in raw
        assert "http://127.0.0.1" not in raw and len(server.seen) == calls
        page.locator("#closeInfo").click()
        return json.loads(raw)

    log = export_log()
    assert log["format"] == "opticcopilot.run-log/1"
    assert len(log["sessions"]) == 2
    success, failed = log["sessions"][0]["runs"]
    assert failed["status"] == "failed" and "401" in failed["error"]
    assert len(success["input"]["lens"]["surfaces"]) == 11
    trace, bad = success["result"]["actions"]
    assert trace["arguments"]["frequency"] == 50
    assert trace["result"]["lines"][0]["fields"][0]["mtf"]["S"]["modulation"]
    assert "defocus_mm" in bad["result"]["error"]
    assert log["sessions"][1]["runs"][0]["result"]["actions"][0]["name"] == "memory"
    page.locator("#toggleAgent").click()
    page.locator("#newProjectTab").click()
    page.locator("#toggleAgent").click()
    assert FACT not in context()
    assert export_log()["sessions"][0]["runs"] == []
    # A project can allow suggestions without automatically making them durable.
    page.locator("#agentConfig").click()
    info = page.locator("#infoContent")
    info.get_by_role("button", name="项目记忆", exact=True).click()
    info.get_by_label("澄光主动保存").uncheck()
    info.get_by_role("button", name="保存", exact=True).click()
    page.locator("#args").fill(FACT)
    page.locator("#launch").click()
    expect(card).to_contain_text("待审阅", timeout=15000)
    assert FACT not in context()
    card.get_by_role("button", name="保存", exact=True).click()
    assert FACT in context()

    # Upload a test image through the real parser. The mock above supplies a
    # deliberately shifted row so review can catch a false back-focus target.
    snapshot = page.locator("#name").screenshot()
    with page.expect_response("**/api/agent/attachment?*"):
        page.locator("#agentFiles").set_input_files(
            {"name": "table.png", "mimeType": "image/png", "buffer": snapshot}
        )
    expect(page.locator(".attachmentName").last).to_contain_text("table.png")
    page.locator("#agentMore").click()
    page.locator("#agentRequirements").click()
    page.get_by_role("button", name="整理设计需求", exact=True).click()
    expect(info).to_contain_text("引用的是带结构口径", timeout=15000)
    info.locator("summary").filter(has_text="图 1 · table.png").click()
    expect(info.locator("img").first).to_be_visible()
    expect(info.get_by_label("来源图号")).to_have_value("1")
    info.get_by_label("量", exact=True).select_option("assembly_diameter")
    info.get_by_role("button", name="确认采用需求表", exact=True).click()
    expect(info).to_contain_text("需求表已审阅")
    expect(info).not_to_contain_text("引用的是带结构口径")
    with page.expect_download() as download:
        info.get_by_role("button", name="导出当前需求 JSON").click()
    saved = json.loads(Path(download.value.path()).read_text(encoding="utf-8-sig"))
    assert saved["record"]["draft"]["requirements"][0]["metric"] == "assembly_diameter"
    assert saved["record"]["source_images"][0].startswith("table.png")
    assert "base64" not in json.dumps(saved)
    page.locator("#closeInfo").click()
    log = export_log()
    audit = log["sessions"][0]["runs"][-1]
    assert audit["name"] == "requirements"
    assert audit["result"]["record"]["draft"]["requirements"][0]["metric"] == "BFL"
    assert (
        log["requirements"]["draft"]["requirements"][0]["metric"] == "assembly_diameter"
    )
    assert "base64" not in json.dumps(audit)


def smoke(url, chromium, snapshots):
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server, sync_playwright() as p:
        server.seen = []
        Thread(target=server.serve_forever, daemon=True).start()
        browser = p.chromium.launch(executable_path=chromium, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(9000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def snap(name):
            if snapshots:
                page.screenshot(path=snapshots / f"{name}.png")

        try:
            exercise(page, url, server, snap)
            assert not errors, errors
        except Exception:
            print("Page errors:", errors, page.locator("#status").text_content())
            snap("failure")
            raise
        finally:
            browser.close()
            server.shutdown()
    print(
        "PASS: automatic memory, recall, undo, history, tab isolation, full screen, sampling, graph zoom and navigation"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--url", default="http://127.0.0.1:8768/")
    cli.add_argument("--chromium")
    cli.add_argument("--snapshots", type=Path)
    smoke(**vars(cli.parse_args()))

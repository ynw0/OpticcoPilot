"""Browser regression against a running real OpticcoPilot server."""

import argparse
import csv
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def smoke(url, chromium):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True)
        page = browser.new_page(
            viewport={"width": 1600, "height": 1000}, accept_downloads=True
        )
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto(url)
            expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
            expect(page.locator("#rows tr")).to_have_count(2)
            page.locator("#add").click()
            expect(page.locator("#rows tr")).to_have_count(3)
            page.locator("#undo").click()
            expect(page.locator("#rows tr")).to_have_count(2)
            page.locator("#redo").click()
            expect(page.locator("#rows tr")).to_have_count(3)
            page.get_by_role("button", name="设计库", exact=True).click()
            page.locator("#example").click()
            page.wait_for_function(
                "!document.querySelector('main').inert && document.querySelectorAll('#rows tr').length>3",
                timeout=30000,
            )
            expect(page.locator("#name")).to_have_value("双高斯 · 50 mm F/2")
            page.get_by_role("button", name="分析", exact=True).click()
            page.locator("#layout2").click()
            page.wait_for_function(
                "document.querySelector('#layout').childElementCount>0 && !document.querySelector('main').inert",
                timeout=60000,
            )
            page.locator("#spotsView").click()
            expect(page.locator("#analysisValidity")).to_contain_text(
                "已计算", timeout=90000
            )
            page.get_by_role("button", name="波前图", exact=True).click()
            expect(page.locator("#analysisValidity")).to_contain_text(
                "已计算", timeout=90000
            )
            with page.expect_download() as download:
                page.get_by_role(
                    "button", name="导出 OPD 双轴截面 CSV", exact=True
                ).click()
            with Path(download.value.path()).open(
                encoding="utf-8-sig", newline=""
            ) as file:
                rows = list(csv.DictReader(file))
            assert {row["方向"] for row in rows} == {
                "子午 Py（Px=0）",
                "弧矢 Px（Py=0）",
            }
            assert any(row["OPD λ"] and row["状态"] == "通过" for row in rows)
            system_rings = page.locator("#rings").input_value()
            page.locator("#windowSampling").click()
            page.locator("#workspaceInfo input[type=number]").fill("6")
            page.get_by_role("button", name="保存独立采样").click()
            with page.expect_response(
                lambda response: "/api/tool/wavefront" in response.url
            ) as response:
                page.locator("#recalculate").click()
            assert response.value.ok
            assert response.value.request.post_data_json["args"]["rings"] == 6
            expect(page.locator("#analysisValidity")).to_contain_text(
                "已计算", timeout=90000
            )
            expect(page.locator("#rings")).to_have_value(system_rings)
            page.locator("#freeze").click()
            page.locator("#newIndependentAnalysis").click()
            independent = page.locator(".independentAnalysis")
            expect(independent).to_have_count(1)
            independent.get_by_role("button", name="更新计算").click()
            expect(
                independent.locator(".independentResult canvas").first
            ).to_be_visible(timeout=90000)
            assert not errors, "\n".join(errors)
            print(
                "PASS: startup, editing, trace, standard spot, OPD CSV, independent sampling and window"
            )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765/")
    parser.add_argument("--chromium", default=None, help="Optional Chromium executable")
    args = parser.parse_args()
    smoke(args.url, args.chromium)

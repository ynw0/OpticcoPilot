"""Browser regression against a running real OpticcoPilot server."""

import argparse
import csv
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check_chief_operands(page):
    page.get_by_role("button", name="优化", exact=True).click()
    page.locator("#ribbon").get_by_role("button", name="评价函数", exact=True).click()
    for metric in ("CHRD", "AIMERR"):
        page.locator("#addOperand").click()
        row = page.locator("#operands tr").last
        row.get_by_label("评价指标").select_option(metric)
        row.get_by_label("视场").select_option("15")
        for column in (5, 6):
            expect(row.locator(f"td:nth-child({column}) input")).to_be_disabled()
        if metric == "CHRD":
            expect(row.get_by_label("面号")).to_have_value("all")
        else:
            expect(row.get_by_label("面号")).to_be_disabled()
            expect(row.get_by_label("面号")).to_have_value("6")
            row.get_by_label("关系").select_option("<=")
            row.locator("td:nth-child(9) input").fill("100")
            row.get_by_label("硬约束").check()
    page.locator("#addOperand").click()
    row = page.locator("#operands tr").last
    row.get_by_label("评价指标").select_option("MAX")
    row.get_by_label("来源行 A").select_option("1")
    row.get_by_label("适用结构").select_option("基准")
    page.locator("#operands tr").first.get_by_text("删除").click()
    expect(page.locator("#planError")).to_contain_text("第 3 行正在引用")
    page.locator('#planForm button[value="merit"]').click()
    expect(page.locator("#diagnostic")).to_contain_text(
        "光阑中心瞄准残差", timeout=90000
    )
    with page.expect_download() as download:
        page.get_by_role("button", name="导出评价函数逐行 CSV", exact=True).click()
    with Path(download.value.path()).open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [r["指标"] for r in rows] == ["CHRD"] * 11 + ["AIMERR", "MAX"]
    assert abs(float(rows[5]["复核值"]) * 1000 - float(rows[-2]["复核值"])) < 1e-8
    assert rows[-2]["硬约束状态"] == "超限"
    worst = max(rows[:11], key=lambda r: float(r["复核值"]))
    assert rows[-1]["复核值"] == worst["复核值"]
    assert rows[-1]["复核值来源"] == worst["条件"]
    assert rows[-1]["单位"] == "mm"
    page.locator("#aiming").select_option("iterative")
    expect(page.locator("#analysisValidity")).to_contain_text("过期")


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
            page.get_by_role("button", name="分析", exact=True).click()
            page.get_by_role("button", name="点列图矩阵", exact=True).click()
            expect(page.locator("#analysisValidity")).to_contain_text(
                "已计算", timeout=90000
            )
            page.locator("#matrixDz").fill("0,0")
            page.locator("#recalculate").click()
            expect(page.locator("#status")).to_contain_text(
                "离焦位置不能重复", timeout=90000
            )
            page.get_by_role("button", name="工具", exact=True).click()
            page.locator("#jobDetailsMenu").click()
            expect(page.locator("#workspaceInfo")).to_contain_text("离焦位置不能重复")
            page.locator("#closeInfo").click()
            page.locator("#matrixDz").fill("0")
            page.locator("#recalculate").click()
            expect(page.locator("#analysisValidity")).to_contain_text(
                "已计算", timeout=90000
            )
            page.get_by_role("button", name="设计库", exact=True).click()
            page.get_by_role("button", name="玻璃目录", exact=True).click()
            browse = page.get_by_role("button", name="查询目录", exact=True)
            expect(browse).to_be_enabled(timeout=90000)
            page.get_by_placeholder("筛选牌号、厂商或目录").fill("N-BK7")
            with page.expect_response(
                lambda response: "/api/tool/glass_catalog" in response.url,
                timeout=90000,
            ) as response:
                browse.click()
            assert response.value.ok
            assert response.value.request.post_data_json["args"]["query"] == "N-BK7"
            expect(browse).to_be_enabled(timeout=90000)
            expect(
                page.locator("#workspaceInfo table").filter(has_text="N-BK7").first
            ).to_be_visible(timeout=90000)
            page.locator("#closeInfo").click()
            check_chief_operands(page)
            assert not errors, "\n".join(errors)
            print(
                "PASS: startup, editing, trace, standard spot, OPD CSV, independent sampling/window, actual task failure/retry, glass search, chief ray operands"
            )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765/")
    parser.add_argument("--chromium", default=None, help="Optional Chromium executable")
    args = parser.parse_args()
    smoke(args.url, args.chromium)

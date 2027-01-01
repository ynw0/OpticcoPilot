"""Browser regression against a running real OpticcoPilot server."""

import argparse
import csv
import json
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright


def check_glass_picker(page):
    media = page.locator('#rows input[data-param="n"]')
    original = media.evaluate_all("inputs => inputs.map(el => el.value)")
    media.nth(2).click()
    page.locator("#chooseGlass").click()
    expect(page.locator("#infoTitle")).to_have_text("为第 3 面选择玻璃")
    expect(page.locator("#glassCurrent")).to_contain_text(original[2])
    query = page.get_by_role("searchbox", name="搜索玻璃")
    expect(query).to_be_focused()
    apply = page.get_by_role("button", name="应用到第 3 面")
    expect(apply).to_be_disabled()
    rows = page.locator("#glassOptions label")
    expect(rows.first).to_be_visible(timeout=90000)
    query.fill("N-BK7")
    code = "agf:builtin-SCHOTT:N-BK7"
    row = rows.filter(has=page.locator(f'input[value="{code}"]'))
    expect(row).to_contain_text("SCHOTT · 内置 AGF", timeout=30000)
    row.click()
    expect(page.locator("#glassPreview")).to_contain_text(code)
    expect(apply).to_be_enabled()
    expect(media.nth(2)).to_have_value(original[2])
    query.fill("NO-GLASS-XYZ")
    expect(apply).to_be_disabled()
    expect(page.locator("#glassOptions")).to_contain_text("没有匹配", timeout=30000)
    query.fill("N-BK7")
    row.click()
    page.get_by_role("button", name="取消", exact=True).click()
    expect(media.nth(2)).to_have_value(original[2])

    page.get_by_role("button", name="为第 4 面选择玻璃").click()
    expect(page.locator("#infoTitle")).to_have_text("为第 4 面选择玻璃")
    page.locator("#glassSource").select_option("agf:builtin-SCHOTT")
    query.fill("n-bk7")
    row.click()
    page.get_by_role("button", name="应用到第 4 面").click()
    expect(page.locator("#workspaceInfo")).not_to_be_visible(timeout=30000)
    expected = original.copy()
    expected[3] = code
    assert media.evaluate_all("inputs => inputs.map(el => el.value)") == expected
    cell = media.nth(3).locator("..")
    expect(cell).to_have_attribute("data-glass", "N-BK7")
    expect(cell).to_have_attribute("title", code)
    page.locator("#undo").click()
    expect(media.nth(3)).to_have_value(original[3])


def check_zos(page):
    from opticcopilot.zos_runner import expected_readback

    page.locator("#tabs").get_by_role("button", name="工具", exact=True).click()
    page.locator("#zosCompare").click()
    panel = page.locator("#infoContent")
    panel.get_by_role("button", name="检查环境").click()
    expect(panel).to_contain_text("未连接 OpticStudio")
    panel.get_by_label("ZOS-API 运行方式").select_option("extension")
    expect(panel.get_by_label("交互扩展实例编号")).to_be_enabled()
    panel.get_by_label("ZOS-API 运行方式").select_option("prepare")
    expect(panel.get_by_label("交互扩展实例编号")).to_be_disabled()
    panel.get_by_role("button", name="生成复核包").click()
    expect(panel).to_contain_text("仅本地参考", timeout=30000)
    expect(panel).to_contain_text("OPCINDEX.AGF")
    save = panel.get_by_role("button", name="下载复核包")
    with page.expect_download() as download:
        save.click()
    with ZipFile(download.value.path()) as archive:
        assert archive.testzip() is None
        report = json.loads(archive.read("report.json"))
        ref = json.loads(archive.read("reference.json"))
        assert len(ref["cases"]) == 3 and len(ref["pupil"]) == 217
        assert report["state"] == "prepared"

    def load_returned_report():
        panel.locator('input[type="file"]').set_input_files(
            {
                "name": "report.json",
                "mimeType": "application/json",
                "buffer": json.dumps(report).encode(),
            }
        )

    # 模拟 Windows 返回一条不匹配的 LDE 记录，禁止把外部报告当作本地复算。
    report.update(
        state="mismatch",
        checks=[
            {
                "stage": "zmx",
                "items": [
                    {
                        "key": "S1.Material",
                        "expected": "test",
                        "actual": "AIR",
                        "match": False,
                    }
                ],
            }
        ],
    )
    report["connection"].update(
        connected=True, opticstudio="mock", license="mock", system_mode="Sequential"
    )
    load_returned_report()
    expect(panel).to_contain_text("未验证文件来源")
    expect(panel).to_contain_text("S1.Material")
    report["rings"] += 1
    load_returned_report()
    expect(panel).to_contain_text("处方或参考光线与本复核包不一致")
    panel.get_by_label("对照瞳面环数").fill("6")
    expect(save).to_have_count(0)
    # 模拟交互扩展报告。仅保留改变像距的一个单元格。
    panel.get_by_label("对照瞳面环数").fill("8")
    panel.get_by_role("button", name="生成复核包").click()
    expect(save).to_be_visible()
    report["rings"] = 8
    report["connection"].update(mode="extension", instance=0)
    changed = {"S2.Thickness mm": 0.2, "S11.Thickness mm": 29.5}
    report["checks"] = [
        {
            "stage": "extension",
            "items": [
                {
                    "key": key,
                    "expected": value,
                    "actual": changed.get(key, value),
                    "match": key not in changed,
                }
                for key, value in expected_readback(ref).items()
            ],
        }
    ]
    load_returned_report()
    panel.get_by_role("button", name="审阅 LDE 差异").click()
    panel.get_by_label("S11.gap").check()
    preview = panel.get_by_role("button", name="复算选中项")
    preview.click()
    keep = panel.get_by_role("button", name="保留为候选")
    expect(keep).to_be_enabled()
    panel.get_by_label("S2.gap").check()
    expect(keep).to_have_count(0)
    panel.get_by_label("S2.gap").uncheck()
    preview.click()
    with page.expect_download() as download:
        panel.get_by_role("button", name="逐工况 CSV").click()
    with Path(download.value.path()).open(encoding="utf-8-sig", newline="") as csv_file:
        rows = list(csv.DictReader(csv_file))
    assert len(rows) == 3 and any(float(r["变化 μm"]) != 0 for r in rows)
    keep.click()
    gap = page.locator('#rows input[data-param="gap"]')
    expect(gap.last).to_have_value("29.456836")
    page.locator("#apply").click()
    page.wait_for_function("!document.querySelector('main').inert")
    expect(gap.last).to_have_value("29.5")
    expect(gap.nth(1)).to_have_value("0.19")
    page.locator("#undo").click()
    page.wait_for_function("!document.querySelector('main').inert")
    expect(gap.last).to_have_value("29.456836")


def check_mfe(page):
    from opticcopilot.zos_runner import expected_readback

    lens = json.loads(
        (Path(__file__).parents[1] / "opticcopilot/double_gauss.json").read_bytes()
    )
    lens["name"] = "双高斯 MFE 复核"
    project = {
        "format": "opticcopilot.project/1",
        "lens": lens,
        "candidate": None,
        "history": [],
        "analysis": {},
        "tolerance": None,
        "optimize": {
            "variables": [
                {"surface": 11, "parameter": "gap", "lower": 29, "upper": 30}
            ],
            "limits": {"operands": [{"metric": "GAP", "surface": 11, "target": 29.5}]},
        },
    }
    page.locator("#projectFile").set_input_files(
        {
            "name": "dls.optic.json",
            "mimeType": "application/json",
            "buffer": json.dumps(project).encode(),
        }
    )
    expect(page.locator("#name")).to_have_value(lens["name"])
    page.locator("#tabs").get_by_role("button", name="工具", exact=True).click()
    page.locator("#zosCompare").click()
    panel = page.locator("#infoContent")
    growth = panel.get_by_label("各场各色 RMS 允许增量 μm")
    expect(growth).to_be_hidden()
    panel.get_by_label("ZOS-API 运行方式").select_option("prepare_dls")
    expect(growth).to_have_value("")
    growth.fill("20")
    panel.get_by_role("button", name="生成优化包").click()
    expect(panel).to_contain_text("CTVA", timeout=30000)
    with page.expect_download() as download:
        panel.get_by_role("button", name="下载复核包").click()
    with ZipFile(download.value.path()) as archive:
        report = json.loads(archive.read("report.json"))
        ref = json.loads(archive.read("reference.json"))
        assert b"--optimize" in archive.read("README.txt")
    assert ref["optimization"]["max_rms_increase_um"] == 20

    # 模拟原生落点，故意改变边缘视场的一条光线，工作台从原始交点复核。
    def samples(case):
        return [
            {"number": i, "xy": xy.copy(), "error": 0, "vignette": 0}
            for i, xy in enumerate(case["xy_mm"], 1)
        ]

    cases = [
        {
            "line": c["line"],
            "field_number": c["field_number"],
            "field_x": c["field_x"],
            "field_deg": c["field_deg"],
            "before": samples(c),
            "after": samples(c),
        }
        for c in ref["cases"]
    ]
    report["native_trace"] = {"max_rms_increase_um": 20, "cases": cases}
    # 模拟原生 DLS，工作台实际复算镜头和原评价表。
    report["connection"].update(connected=True, mode="standalone", opticstudio="mock")
    report.update(
        state="optimized",
        dls={
            "before": {"merit": 0.043164, "values": [29.456836]},
            "after": {"merit": 0.0, "values": [29.5]},
        },
        checks=[
            {
                "stage": "optimization",
                "items": [
                    {
                        "key": key,
                        "actual": 29.5 if key == "S11.Thickness mm" else val,
                        "expected": val,
                        "match": key != "S11.Thickness mm",
                    }
                    for key, val in expected_readback(ref).items()
                ],
            }
        ],
    )

    def load_result():
        panel.locator('input[type="file"]').set_input_files(
            {
                "name": "report.json",
                "mimeType": "application/json",
                "buffer": json.dumps(report).encode(),
            }
        )
        panel.get_by_role("button", name="复核原生优化结果").click()

    cases[-1]["after"][0]["xy"][0] += 10
    load_result()
    expect(panel).to_contain_text("超过允许增量", timeout=30000)
    expect(panel.get_by_role("button", name="保留为候选")).to_have_count(0)
    cases[-1]["after"][0]["xy"][0] -= 10
    load_result()
    expect(panel).to_contain_text("终值差", timeout=30000)
    spots = panel.locator(".zosSpots")
    expect(spots).to_contain_text("双引擎光斑")
    expect(spots.locator("tbody tr")).to_have_count(3)
    spots.get_by_label("仅看 RMS 增大").check()
    assert 0 < spots.locator("tbody tr:visible").count() < 3
    with page.expect_download() as download:
        spots.get_by_role("button", name="双引擎光斑 CSV").click()
    with Path(download.value.path()).open(encoding="utf-8-sig", newline="") as stream:
        cases_csv = list(csv.DictReader(stream))
        assert len(cases_csv) == 3
        assert [int(row["场号"]) for row in cases_csv] == [1, 2, 3]
        assert all(row["单位"] == "°" and float(row["视场 X"]) == 0 for row in cases_csv)
        assert all(
            int(row["共同到达"]) == 217 and float(row["原生增量 μm"]) == 0
            for row in cases_csv
        )
        assert any(float(row["本地增量 μm"]) > 0 for row in cases_csv)
    with page.expect_download() as download:
        panel.get_by_role("button", name="MFE 复核 CSV").click()
    with Path(download.value.path()).open(encoding="utf-8-sig", newline="") as stream:
        (row,) = list(csv.DictReader(stream))
        assert (
            row["操作数"] == "CTVA"
            and float(row["本地终值"]) == 29.5
            and float(row["终值差（原生−本地）"]) == 0
        )
    panel.get_by_role("button", name="保留为候选").click()
    gap = page.locator('#rows input[data-param="gap"]').last
    expect(gap).to_have_value("29.456836")
    page.locator("#apply").click()
    page.wait_for_function("!document.querySelector('main').inert")
    expect(gap).to_have_value("29.5")
    page.locator("#undo").click()
    page.wait_for_function("!document.querySelector('main').inert")
    expect(gap).to_have_value("29.456836")


def check_spacer(page):
    page.get_by_role("button", name="优化", exact=True).click()
    page.locator("#ribbon").get_by_role("button", name="像质与制造").click()
    wizard = page.locator("#wizardForm")
    for values in [(2, 18, 19, 4.8), (9, 15, 16, 5)]:
        page.locator("#addSpacer").click()
        row = page.locator("#spacerRows .controls").last
        for field, value in zip(row.locator("input").all(), values, strict=True):
            field.fill(str(value))
    wizard.get_by_label("环带最小边厚 mm").fill("0.2")
    page.locator("#wizardGenerate").click()
    preview = page.locator("#wizardPreview")
    expect(preview.locator("canvas")).to_be_visible()
    expect(preview.locator(".spacerPlot")).to_contain_text("满足轴向要求")
    preview.get_by_label("隔圈剖面").select_option("1")
    expect(preview.locator(".spacerPlot")).to_contain_text("超限")
    expect(page.locator("#wizardAppend")).to_be_enabled()
    with page.expect_download() as download:
        preview.get_by_role("button", name="剖面 CSV").click()
    with Path(download.value.path()).open(encoding="utf-8-sig", newline="") as src:
        records = list(csv.reader(src))
    assert (
        len(records) == 66 and float(records[1][0]) == 15 and float(records[-1][-1]) < 0
    )
    page.locator("#spacerRows .controls").last.get_by_role(
        "button", name="移除隔圈"
    ).click()
    expect(page.locator("#wizardAppend")).to_be_disabled()
    page.locator("#wizardGenerate").click()
    page.locator("#wizardAppend").click()
    rows = page.locator("#operands tr")
    expect(rows.last.get_by_label("评价指标")).to_have_value("SPACER")
    transfer = page.locator(".planTableTransfer").last
    transfer.locator("summary").click()
    transfer.get_by_role("button", name="复制当前表").click()
    tsv = transfer.locator("textarea").input_value()
    copied = list(csv.DictReader(tsv.splitlines(), delimiter="\t"))[-1]
    assert (copied["inner_radius_mm"], copied["outer_radius_mm"]) == ("18", "19")
    rows.last.get_by_label("隔圈外半径 mm").fill("20")
    transfer.get_by_role("button", name="替换整表").click()
    expect(transfer).to_contain_text("方案校验通过")
    expect(rows.last.get_by_label("隔圈外半径 mm")).to_have_value("19")
    expect(rows.last.get_by_label("环带内半径 mm")).to_have_value("18")
    page.locator("#openWizard").click()
    page.locator("#addSpacer").click()
    page.locator("#wizardInspect").click()
    expect(preview.locator(".spacerPlot")).to_contain_text("4.815406 mm")
    expect(page.locator("#wizardAppend")).to_be_disabled()
    page.locator("#wizardCancel").click()
    page.locator("#cancelPlan").click()


def check_optimization_wizard(page):
    page.get_by_role("button", name="优化", exact=True).click()
    page.locator("#ribbon").get_by_role("button", name="像质与制造").click()
    expect(page.locator("#wizardDialog")).to_be_visible()
    page.locator("#wizardCancel").click()
    page.locator("#addOperand").click()
    rows = page.locator("#operands tr")
    rows.first.get_by_label("评价指标").select_option("BFL")
    page.locator("#openWizard").click()
    wizard = page.locator("#wizardForm")
    wizard.get_by_label("追加目标").select_option("worst_rms")
    wizard.get_by_label("最小空气间隙").fill("0.1")
    wizard.get_by_label("搜索环数").fill("8")
    page.locator("#wizardGenerate").click()
    expect(page.locator("#wizardPreview")).to_contain_text("最小轴向间隙")
    expect(rows).to_have_count(1)
    wizard.get_by_label("复核环数").fill("16")
    expect(page.locator("#wizardAppend")).to_be_disabled()
    page.locator("#wizardGenerate").click()
    page.locator("#wizardAppend").click()
    expect(rows.first.get_by_label("评价指标")).to_have_value("BFL")
    expect(rows.nth(2).get_by_label("来源行 A")).to_have_value("2")
    expect(rows.last.get_by_label("评价指标")).to_have_value("MINGAP")
    expect(page.locator("#solver").get_by_label("复核环数")).to_have_value("16")
    page.locator("#cancelPlan").click()


def check_requirements_to_targets(page):
    lens = json.loads(
        (Path(__file__).parents[1] / "examples" / "retrofocus.json").read_text()
    )
    record = {
        "source_text": "组间最小间隙 0.5 mm",
        "confirmed": True,
        "draft": {
            "purpose": "反远距",
            "requirements": [
                {
                    "name": "组间间隙",
                    "metric": "min_gap",
                    "surface": 2,
                    "relation": ">=",
                    "priority": "hard",
                    "unit": "mm",
                    "value": 0.5,
                    "source": "组间最小间隙 0.5 mm",
                }
            ],
        },
    }
    project = {
        "format": "opticcopilot.project/1",
        "lens": lens,
        "candidate": None,
        "history": [],
        "analysis": {},
        "requirements": record,
        "tolerance": None,
        "optimize": {"search_rings": 8, "limits": {"verification_rings": 16}},
    }
    page.locator("#projectFile").set_input_files(
        {
            "name": "wide.optic.json",
            "mimeType": "application/json",
            "buffer": json.dumps(project).encode(),
        }
    )
    expect(page.locator("#name")).to_have_value(lens["name"])
    page.get_by_role("button", name="优化", exact=True).click()
    page.locator("#ribbon").get_by_role("button", name="优化向导", exact=True).click()
    info = page.locator("#workspaceInfo")
    expect(info).to_contain_text("复算 16 环")
    info.get_by_role("button", name="复算草案").click()
    expect(info).to_contain_text("草案评价值", timeout=30000)
    expect(info).to_contain_text("129 点")
    edit = info.get_by_role("button", name="送入评价函数编辑器")
    # 模拟复算后原处方被其他操作改动，旧的草案不得写入。
    name = page.locator("#name")
    name.evaluate("(input) => input.value += ' v2'")
    edit.click()
    expect(info).to_contain_text("已有变化")
    expect(page.locator("#planDialog")).not_to_be_visible()
    name.evaluate("(input, original) => input.value = original", lens["name"])
    edit.click()
    rows = page.locator("#operands tr")
    expect(rows).to_have_count(1)
    expect(rows.first.get_by_label("评价指标")).to_have_value("MINGAP")
    page.locator("#openWizard").click()
    expect(page.locator("#wizardForm").get_by_label("复核环数")).to_have_value("16")
    page.locator("#wizardGenerate").click()
    page.locator("#wizardAppend").click()
    expect(rows).to_have_count(4)
    page.locator("#cancelPlan").click()
    page.locator("#ribbon").get_by_role("button", name="评价函数", exact=True).click()
    expect(rows).to_have_count(0)
    page.locator("#cancelPlan").click()


def check_chief_operands(page):
    page.get_by_role("button", name="优化", exact=True).click()
    page.locator("#ribbon").get_by_role("button", name="评价函数", exact=True).click()
    for metric in ("CHRD", "AIMERR"):
        page.locator("#addOperand").click()
        row = page.locator("#operands tr").last
        row.get_by_label("评价指标").select_option(metric)
        row.get_by_label("视场").select_option("15")
        for column in (5, 6):
            # 瞳坐标与镜筒起止位置共用单元格，主光线行均不可编辑。
            inputs = row.locator(f"td:nth-child({column}) input")
            expect(inputs).to_have_count(2)
            for field in inputs.all():
                expect(field).to_be_disabled()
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
    for metric in ("IMGDIST", "FOCUS_OFFSET"):
        page.locator("#addOperand").click()
        row = page.locator("#operands tr").last
        row.get_by_label("评价指标").select_option(metric)
        expect(row.get_by_label("视场")).to_be_disabled()
        if metric == "IMGDIST":
            row.get_by_label("面号").select_option("10")
            expect(row.get_by_label("波长")).to_be_disabled()
        else:
            expect(row.get_by_label("面号")).to_be_disabled()
            expect(row.get_by_label("波长")).to_be_enabled()
    page.locator('#planForm button[value="merit"]').click()
    expect(page.locator("#diagnostic")).to_contain_text("软目标非零残差")
    expect(page.locator("#diagnostic")).to_contain_text(
        "光阑中心瞄准残差", timeout=90000
    )
    with page.expect_download() as download:
        page.get_by_role("button", name="导出评价函数逐行 CSV", exact=True).click()
    with Path(download.value.path()).open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [r["指标"] for r in rows[-2:]] == ["IMGDIST", "FOCUS_OFFSET"]
    assert "S10" in rows[-2]["条件"] and float(rows[-2]["复核值"]) > 0
    rows = rows[:-2]
    assert [r["指标"] for r in rows] == ["CHRD"] * 11 + ["AIMERR", "MAX"]
    assert abs(float(rows[5]["复核值"]) * 1000 - float(rows[-2]["复核值"])) < 1e-8
    assert rows[-2]["硬约束状态"] == "超限"
    worst = max(rows[:11], key=lambda r: float(r["复核值"]))
    assert rows[-1]["复核值"] == worst["复核值"]
    assert rows[-1]["复核值来源"] == worst["条件"]
    assert rows[-1]["单位"] == "mm"
    page.locator("#aiming").select_option("iterative")
    expect(page.locator("#analysisValidity")).to_contain_text("过期")


def check_candidate_wavelength_history(page):
    examples = Path(__file__).parents[1] / "examples"
    lens = json.loads((examples / "achromatic_doublet.json").read_bytes())
    candidate = json.loads((examples / "singlet.json").read_bytes())
    project = {
        "format": "opticcopilot.project/1", "lens": lens, "line": 1,
        "candidate": candidate, "candidate_line": 0, "history": [],
        "analysis": {}, "tolerance": None, "optimize": None,
    }
    page.locator("#projectFile").set_input_files({
        "name": "lines.optic.json", "mimeType": "application/json", "buffer": json.dumps(project).encode(),
    })
    expect(page.locator("#name")).to_have_value(lens["name"])
    expect(page.locator("#line")).to_have_value("1")
    page.locator("#spotRefWave").evaluate("select => select.value = '2'")
    for action, name, line, reference in (
        ("apply", candidate["name"], "0", "0"),
        ("undo", lens["name"], "1", "2"),
        ("redo", candidate["name"], "0", "0"),
    ):
        page.locator("#" + action).click()
        page.wait_for_function("!document.querySelector('main').inert")
        expect(page.locator("#name")).to_have_value(name)
        expect(page.locator("#line")).to_have_value(line)
        expect(page.locator("#spotRefWave")).to_have_value(reference)


def check_structure_review(page):
    lens = json.loads((Path(__file__).parents[1] / "examples/singlet.json").read_bytes())
    project = {
        "format": "opticcopilot.project/1", "lens": lens, "candidate": None, "history": [],
        "analysis": {}, "tolerance": None,
        "optimize": {"limits": {"operands": [{"metric": "GAP", "surface": 1, "target": 5}]}},
    }
    page.locator("#projectFile").set_input_files({
        "name": "split.optic.json", "mimeType": "application/json", "buffer": json.dumps(project).encode(),
    })
    expect(page.locator("#name")).to_have_value(lens["name"])
    page.get_by_role("button", name="设置", exact=True).click()
    page.locator("#structureEdit").click()
    form = page.locator("#workspaceInfo")
    form.get_by_label("首面", exact=True).select_option("1")
    form.get_by_label("MTF 观察频率 lp/mm").fill("10")
    form.get_by_text("生成并复核", exact=True).click()
    form.get_by_text("指定新面并复算", exact=True).click(timeout=90000)
    dialog = page.locator(".structureReferences")
    dialog.get_by_label("optimize.operands[1]").select_option("3")
    dialog.get_by_text("按指定面复核", exact=True).click()
    form.get_by_text("送入候选审阅", exact=True).click(timeout=90000)
    expect(page.locator("#rows tr")).to_have_count(2)
    assert page.evaluate("projectInput().candidate_plan.limits.operands[0].surface") == 3
    for action, count, face in [("apply", 4, 3), ("undo", 2, 1), ("redo", 4, 3)]:
        page.locator("#" + action).click()
        page.wait_for_function("!document.querySelector('main').inert")
        expect(page.locator("#rows tr")).to_have_count(count)
        assert page.evaluate("projectInput().optimize.limits.operands[0].surface") == face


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
            check_glass_picker(page)
            check_zos(page)
            page.get_by_role("button", name="分析", exact=True).click()
            page.locator("#layout2").click()
            page.wait_for_function(
                "document.querySelector('#layout').childElementCount>0 && !document.querySelector('main').inert",
                timeout=60000,
            )
            page.locator("#spotScale").evaluate("el => el.value = '1'")
            page.locator("#spotsView").click()
            expect(page.locator("#analysisValidity")).to_contain_text(
                "已计算", timeout=90000
            )
            expect(page.get_by_text("当前图格外有").first).to_be_visible(timeout=15000)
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
            page.locator("#tabs").get_by_role("button", name="工具", exact=True).click()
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
            check_spacer(page)
            check_optimization_wizard(page)
            check_chief_operands(page)
            page.reload()
            expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
            check_mfe(page)
            page.reload()
            expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
            check_requirements_to_targets(page)
            page.reload()
            expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
            check_candidate_wavelength_history(page)
            page.reload()
            expect(page.locator("#status")).to_have_text("就绪", timeout=30000)
            check_structure_review(page)
            assert not errors, "\n".join(errors)
            print(
                "PASS: startup, editing, ZOS-API package, MFE DLS review, full-field spot limits and CSV, LDE review and undo, trace, standard spot, OPD CSV, independent sampling/window, actual task failure/retry, glass selection and catalog search, spacer profile and TSV, optimization wizard, chief ray operands, confirmed requirements, stale draft"
            )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765/")
    parser.add_argument("--chromium", default=None, help="Optional Chromium executable")
    args = parser.parse_args()
    smoke(args.url, args.chromium)

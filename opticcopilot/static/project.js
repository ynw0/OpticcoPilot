"use strict";

// 手工设置的任务随工程保存，只有镜面结构改变时才移除失去对应关系的面号。
const savedPlans = new Map();

function savePlanDraft() {
  const mode = $("mode").value;
  if (["optimize", "tolerance"].includes(mode))
    savedPlans.set(mode, $("args").value);
}

function clearPlans() {
  savedPlans.clear();
  $("lockPlan").checked = false;
}

function currentAnalysis() {
  const frequency = $("frequency").valueAsNumber;
  if (!Number.isFinite(frequency) || frequency <= 0)
    throw Error("请输入正的空间频率。");
  return {
    frequency,
    rings: $("rings").valueAsNumber,
    grid: Number($("grid").value),
    with_distortion: true,
  };
}

function projectFiles() {
  $("saveProject").onclick = () =>
    guard(async () => {
      const data = await request("project", {
        format: "opticcopilot.project/1",
        lens: read(),
        candidate: candidate ?? null,
        history: conversation,
        analysis: currentAnalysis(),
        optimize: savedPlans.has("optimize")
          ? JSON.parse(savedPlans.get("optimize"))
          : null,
        tolerance: savedPlans.has("tolerance")
          ? JSON.parse(savedPlans.get("tolerance"))
          : null,
      });
      download(data, data.lens.name + ".optic");
    });
  $("loadProject").onclick = () => $("projectFile").click();
  $("projectFile").onchange = () =>
    guard(async () => {
      const file = $("projectFile").files[0];
      if (!file) return;
      $("projectFile").value = "";
      const data = await request("project", JSON.parse(await file.text()));
      clearChat();
      clearPlans();
      previous = [];
      future = [];
      selected = 0;
      lens = data.lens;
      resetResults();
      editor();
      $("frequency").value = data.analysis.frequency;
      $("grid").value = data.analysis.grid;
      $("rings").value = data.analysis.rings;
      for (const key of ["optimize", "tolerance"]) {
        if (data[key]) savedPlans.set(key, JSON.stringify(data[key], null, 2));
      }
      for (const { task, answer } of data.history)
        logTurn(task, { answer, actions: [] });
      setCandidate(data.candidate);
      selectMode(data.candidate ? "continue" : "agent");
      await run();
    });
  $("exportCsv").onclick = () =>
    guard(() => {
      if (!lines.length) throw Error("请先运行追迹与分析。");
      const data = [
        [
          "波长 nm",
          "视场 °",
          "通过",
          "发射",
          "RMS μm",
          "R80 μm",
          "畸变 %",
          "频率 lp/mm",
          "MTF T",
          "MTF S",
        ],
      ];
      for (const line of lines) {
        for (const f of line.fields) {
          data.push([
            line.wavelength_nm,
            f.field_deg,
            f.arrived,
            f.launched,
            f.rms_um,
            f.ee80_um,
            f.distortion_pct,
            f.mtf.T.at_lp_mm,
            f.mtf.T.value,
            f.mtf.S.value,
          ]);
        }
      }
      const csv = data.map((row) => row.join(",")).join("\r\n");
      saveBlob(
        new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }),
        lens.name + ".csv",
      );
    });
  const fileInput = $("externalFile");
  for (const [id, engine, types] of [
    ["importOs", "os", ".zmx,.seq,.len"],
    ["verifyZemax", "zemax", ".zmx,.zos"],
  ]) {
    $(id).onclick = () => {
      fileInput.accept = types;
      fileInput.dataset.engine = engine;
      fileInput.click();
    };
  }
  fileInput.onchange = () =>
    guard(async () => {
      const file = fileInput.files[0];
      if (!file) return;
      fileInput.value = "";
      const engine = fileInput.dataset.engine;
      const suffix = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
      status("正在读取 " + file.name);
      $("download").disabled = true;
      $("log").replaceChildren();
      const result = await request(
        "exchange/" + engine + "?extension=" + encodeURIComponent(suffix),
        file,
      );
      record = { name: file.name + "." + engine, result };
      $("download").disabled = false;
      status(
        file.name +
          (engine === "zemax"
            ? " · OpticStudio 系统报告与 FFT MTF"
            : " · OS Optics 导入报告"),
      );
      if (engine === "os") {
        const save = document.createElement("button");
        save.textContent = "保存 OS Optics 项目";
        save.onclick = () => download(result.project, file.name + ".project");
        $("log").append(save);
      }
      const pre = document.createElement("pre");
      pre.textContent = JSON.stringify(
        engine === "os" ? result.report : result,
        null,
        2,
      );
      $("log").append(pre);
    });
}

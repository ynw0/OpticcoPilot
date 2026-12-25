"use strict";

// 手工设置的任务随工程保存，只有镜面结构改变时才移除失去对应关系的面号。
const savedPlans = new Map();

function savePlanDraft() {
  const mode = $("mode").value;
  if (["optimize", "tolerance"].includes(mode))
    savedPlans.set(mode, $("args").value);
  variableLabels();
  if (mode==="optimize" && $("lockLabel").hidden) $("lockPlan").checked=false;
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

function projectInput() {
  return {
    format:"opticcopilot.project/1", lens:read(), candidate:candidate ?? null, candidate_plan:candidatePlan,
    history:conversation, requirements:requirementsRecord, lock_plan:$("lockPlan").checked && savedPlans.has("optimize"),
    analysis:currentAnalysis(),
    optimize:JSON.parse(savedPlans.get("optimize") ?? "null"),
    zoom:JSON.parse(savedPlans.get("zoom") ?? "null"),
    tolerance:JSON.parse(savedPlans.get("tolerance") ?? "null"),
    line:+$("line").value
  };
}

function captureProject(input=projectInput()) {
  return request("project",input);
}

let savedProjectSignature=null, projectStateTimer=null;
function projectSignature() {
  // 无法组成有效工程数据时，仍当作未保存修改，而不是遗漏无效输入。
  if ([...$("editor").querySelectorAll('input[type="number"]')].some(input=>input.validity.badInput))
    throw Error("镜头或采样数值尚未填写完整。");
  return JSON.stringify(projectInput());
}

function hasUnsavedProject() {
  if (savedProjectSignature===null) return false;
  try { return projectSignature()!==savedProjectSignature; }
  catch { return true; }
}

function refreshProjectState() {
  if (savedProjectSignature===null) return;
  const dirty=hasUnsavedProject(), indicator=$("projectState");
  const label=dirty?"未保存":"未修改";
  if (indicator.textContent!==label) indicator.textContent=label;
  indicator.title=dirty?"工程存在未保存的参数、方案或对话":"工程自载入或保存后没有修改";
  indicator.classList.toggle("error",dirty);
}

function markProjectSaved(signature) {
  if (signature===undefined) {
    try { signature=projectSignature(); }
    catch { signature=""; } // 新设计保留的旧采样可能仍需填写。
  }
  savedProjectSignature=signature;
  refreshProjectState();
}

function confirmProjectReplacement(action) {
  return !hasUnsavedProject() || confirm("当前工程有未保存的修改。"+action+"会替换当前工程，继续？");
}

function rememberBeforeProjectReplacement() {
  let prior;
  try { prior=read(); }
  catch { previous=[]; future=[]; return; } // 已确认离开，未完成的输入无法成为撤销记录。
  remember(prior);
}

function observeProjectChanges() {
  // 多个同步事件合并为一次，等待控件自身更新完毕。
  const schedule=()=>{
    clearTimeout(projectStateTimer);
    projectStateTimer=setTimeout(refreshProjectState,0);
  };
  for (const type of ["input","change","click","submit"]) document.addEventListener(type,schedule,true);
  window.addEventListener("beforeunload",event=>{
    if (!hasUnsavedProject()) return;
    event.preventDefault();
    event.returnValue="";
  });
}

function restoreProject(data) {
  clearChat(true); clearPlans();
  requirementsRecord=data.requirements ?? null;
  refreshRequirementsState();
  previous = []; future = []; selected = 0;
  lens = data.lens;
  resetResults();
  switchSheet("surfaces");
  $("frequency").value = data.analysis.frequency;
  $("grid").value = data.analysis.grid;
  $("rings").value = data.analysis.rings;
  for (const key of ["optimize","tolerance","zoom"]) {
    if (data[key]) savedPlans.set(key, JSON.stringify(data[key],null,2));
  }
  editor();
  $("line").value = data.line;
  $("lockPlan").checked = data.lock_plan && hasDesignVariables(data.optimize);
  for (const {task,answer} of data.history) logTurn(task,{answer,actions:[]});
  setCandidate(data.candidate,data.candidate_plan);
  $("mode").value = data.candidate ? "continue" : "agent";
  updateMode();
  status("已载入工程 · "+lens.name);
  markProjectSaved();
}

function projectFiles() {
  observeProjectChanges();
  $("saveProject").onclick = () => guard(async () => {
    const input=projectInput(), signature=JSON.stringify(input);
    const data = await captureProject(input);
    download(data,data.lens.name+".optic");
    markProjectSaved(signature);
  });
  $("loadProject").onclick = () => $("projectFile").click();
  $("projectFile").onchange = () => guard(async () => {
    const file = $("projectFile").files[0];
    if (!file) return;
    $("projectFile").value = "";
    const restored=await request("project", JSON.parse(await file.text()));
    if (!confirmProjectReplacement("打开工程")) return;
    restoreProject(restored);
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
          "入瞳 mm", "透过通量", "最大半径 μm", "主光线角 °",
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
            line.epd_mm, f.mean_intensity, f.geo_um, f.chief?.angle_deg,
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
  const form = $("nativeForm");
  $("nativeSettings").onclick = () => $("nativeDialog").showModal();
  $("nativeCancel").onclick = () => $("nativeDialog").close();
  $("nativeOp").onchange = () => {
    const op = $("nativeOp").value;
    const detector = op === "detector";
    const timed = op === "hammer" || op === "global";
    const analysis = !detector && !timed && op !== "optimize";
    for (const el of form.querySelectorAll("[name]")) {
      const enabled = {
        surface: op === "surface",
        hx: op === "spot", hy: op === "spot", rings: op === "spot", seconds: timed,
        detector, scatter:detector, polarization:detector, split:detector,
        field: analysis && !["spot","report","surface","transmission"].includes(op),
        wavelength: analysis && !["report","surface","transmission"].includes(op),
        frequency: op === "focus_mtf",
        grid: analysis && !["spot","ray_fan","pupil_map","surface"].includes(op),
      };
      el.disabled = el.parentElement.hidden = op === "catalog" || !enabled[el.name];
    }
  };
  $("nativeOp").onchange();
  form.elements.split.onchange = () => {
    if (form.elements.split.value === "1") form.elements.polarization.value = "1";
  };
  form.elements.polarization.onchange = () => {
    if (form.elements.polarization.value === "0") form.elements.split.value = "0";
  };
  form.onsubmit = event => {
    event.preventDefault();
    fileInput.accept = ".zmx,.zos";
    fileInput.dataset.engine = "zemax";
    $("nativeDialog").close();
    fileInput.click();
  };
  $("importOs").onclick = () => {
    fileInput.accept = ".zmx,.seq,.len";
    fileInput.dataset.engine = "os";
    fileInput.click();
  };
  fileInput.onchange = () =>
    guard(async () => {
      const file = fileInput.files[0];
      if (!file) return;
      fileInput.value = "";
      const engine = fileInput.dataset.engine;
      const suffix = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
      showSide(true);
      status("正在读取 " + file.name);
      $("download").disabled = true;
      $("log").replaceChildren();
      const query = new URLSearchParams({extension:suffix});
      if (engine === "zemax") {
        const options = {operation:$("nativeOp").value};
        for (const [key, value] of new FormData(form)) options[key] = Number(value);
        query.set("options", JSON.stringify(options));
      }
      const result = await request(
        "exchange/" + engine + "?" + query,
        file,
      );
      if (result.candidate_zos) {
        const bytes = Uint8Array.from(atob(result.candidate_zos), c => c.charCodeAt(0));
        delete result.candidate_zos;
        const button = document.createElement("button");
        button.textContent = "下载优化副本 .zos";
        button.onclick = () => saveBlob(new Blob([bytes]), file.name + ".optimized.zos");
        $("log").append(button);
      }
      record = { name: file.name + "." + engine, options: JSON.parse(query.get("options")), result };
      $("download").disabled = false;
      status(
        file.name +
          (engine === "zemax"
            ? " · OpticStudio · " + $("nativeOp").selectedOptions[0].text
            : " · OS Optics 导入报告"),
      );
      if (engine === "os") {
        const save = document.createElement("button");
        save.textContent = "保存 OS Optics 项目";
        save.onclick = () => download(result.project, file.name + ".project");
        $("log").append(save);
      }
      if (result.spot || result.detector) {
        drawNativeTrace(file.name, record.options, result);
        return;
      }
      if (result.analysis_ids) {
        installedAnalyses(file, suffix, result.analysis_ids);
        return;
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

function installedAnalyses(file, suffix, ids) {
  const log = $("log");
  const search = document.createElement("input");
  search.placeholder = "查找分析，如 Spot、MTF、Zernike";
  const select = document.createElement("select");
  select.size = 10;
  const run = document.createElement("button");
  run.textContent = "按原生默认设置执行";
  const filter = () => {
    const matches = ids.filter(id => id.toLowerCase().includes(search.value.trim().toLowerCase()));
    select.replaceChildren(...matches.map(id => new Option(id,id)));
    select.selectedIndex = matches.length ? 0 : -1;
    run.disabled = !matches.length;
  };
  search.oninput = filter;
  filter();
  log.append("本机枚举共 " + ids.length + " 项。各项可用性取决于许可证、系统模式和 ZOS-API 数据接口。每次执行会重新加载所选文件的副本。",search,select,run);
  run.onclick = () => guard(async () => {
    const options = {operation:"installed",analysis_id:select.value};
    const query = new URLSearchParams({extension:suffix,options:JSON.stringify(options)});
    status("OpticStudio · " + select.value);
    const result = await request("exchange/zemax?" + query, file);
    record = {name:file.name + "." + select.value, options, result};
    activeAnalysis = null;
    $("download").disabled = false;
    $("view").value = "study";
    analysisOptions();
    const panel = $("diagnostic"), data = result.installed;
    panel.replaceChildren("OpticStudio · " + file.name + " · " + data.id);
    for (const msg of data.messages) panel.append(" · "+msg.join(" "));
    for (const series of data.series) {
      const labels = series.columns.map(c => Array.isArray(c) ? c.join(" · ") : String(c));
      if (series.index.every(Number.isFinite) && series.index.length <= 16000 &&
          series.index.length*labels.length <= 60000)
        chart(series.description + " / " + (series.axis ?? ""),series.index,
          labels.map((name,i) => ({name,y:series.data.map(row => row[i])})));
      else panel.append("曲线请导出完整 JSON 查看。");
    }
    for (const grid of data.grids) {
      const frame = document.createElement("details");
      const title = document.createElement("summary");
      title.textContent = grid.description + " · " + grid.index.length + " × " + grid.columns.length +
        " · 展开前 50 × 50 个样点";
      const pre = document.createElement("pre");
      pre.textContent = [["Y / X",...grid.columns.slice(0,50)],...grid.data.slice(0,50).map((r,i) =>
        [grid.index[i],...r.slice(0,50)])].map(r => r.join("\t")).join("\n");
      frame.append(title,pre);
      panel.append(frame);
    }
    if (data.text) {
      const text = document.createElement("pre");
      text.textContent = data.text;
      panel.append(text);
    }
    openWindow("analysis","OpticStudio · 原生结果");
    $("analysis").scrollIntoView({block:"nearest"});
    status("已提取原生结果，完整坐标与采样可导出。");
  });
}

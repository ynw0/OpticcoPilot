"use strict";

let activeAnalysis;
const reportPages = [];
const handLimits = () => JSON.parse(savedPlans.get("optimize") || "{}").limits ?? {};

function tuneSurface() {
  const original = read();
  const surface = original.surfaces[selected];
  const limits = handLimits();
  const panel = info("手动调整 · 第 " + (selected+1) + " 面");
  panel.innerHTML = `<p>松开滑块或输入数值后按当前评价函数复算。应用前保持原设计。</p>
    <div class="bar"><select id="tuneKey"></select>
    <label>最小 <input type="number" id="tuneMin" step="any"></label>
    <label>最大 <input type="number" id="tuneMax" step="any"></label></div>
    <div class="bar"><input type="range" id="tuneRange" step="any">
    <input id="tuneValue" type="number" step="any"></div><pre id="tuneScores"></pre>
    <button id="applyTune" class="primary" disabled>应用此值并追迹</button>`;
  const key = $("tuneKey"), slider = $("tuneRange"), val = $("tuneValue");
  const message = $("tuneScores"), apply = $("applyTune");
  const options = {radius:"曲率半径",gap:"厚度",clear:"通光半径",conic:"圆锥系数"};
  for (const k of [...Object.keys(options), ...asphericKeys])
    if (surface[k] != null && !ruleFor(original,selected+1,k)) key.add(new Option(options[k] ?? k.toUpperCase(),k));
  if(!key.length) { panel.replaceChildren("此面没有可独立调整的参数。"); return; }
  let serial = 0;
  const merit = lens => request("tool/merit",{lens,args:limits});
  const base = merit(original);
  const recalc = async () => {
    const my = ++serial;
    apply.disabled = true;
    message.textContent = "正在复算…";
    try {
      const current = structuredClone(original);
      const v = val.valueAsNumber;
      if (!Number.isFinite(v) || v < +slider.min || v > +slider.max)
        throw Error("请将数值设在滑块区间内。");
      current.surfaces[selected][key.value] = v;
      const [before,after] = await Promise.all([base,merit(current)]);
      if (my !== serial) return;
      const text = ["原值 " + surface[key.value] + " → " + v,
        "评价函数 " + fmt(before.merit,6) + " → " + fmt(after.merit,6)];
      (after.configurations ?? [after]).forEach((state,k)=>{
        const old=(before.configurations ?? [before])[k];
        if (state.name) text.push(state.name+" · "+fmt(old.merit,6)+" → "+fmt(state.merit,6));
        state.lines.forEach((line,i)=>line.fields.forEach((f,j)=>{
          text.push(line.wavelength_nm+" nm · "+f.field_deg+"°  RMS "+
            fmt(old.lines[i].fields[j].rms_um)+" → "+fmt(f.rms_um)+" μm");
        }));
      });
      message.textContent = [...text,...after.violations].join("\n");
      apply.disabled = false;
      apply.onclick = () => {
        $("workspaceInfo").close();
        guard(async () => {
          const result=await request("validate",current);
          remember(original);
          lens = result;
          resetResults();
          editor();
          await run();
          openWindow("optics",$("layoutType").selectedOptions[0].text);
        });
      };
    } catch (err) {
      if (my === serial) message.textContent = err.message;
    }
  };
  const invalidate = () => { serial++; apply.disabled = true; message.textContent = "待复算"; };
  function setRange() {
    invalidate();
    slider.min = $("tuneMin").value;
    slider.max = $("tuneMax").value;
    if (!slider.min || !slider.max || +slider.min >= +slider.max) {
      message.textContent = "调整区间无效。";
      slider.disabled = val.disabled = true;
      return;
    }
    slider.disabled = val.disabled = false;
    slider.value = val.value;
    val.value = slider.value;
    recalc();
  }
  key.onchange = () => {
    const v = surface[key.value];
    const delta = Math.abs(v)*0.1 || (key.value === "conic" ? 1 : 0.01/surface.clear**Number(key.value.slice(1)));
    $("tuneMin").value = v-delta;
    $("tuneMax").value = v+delta;
    val.value = v;
    setRange();
  };
  slider.oninput = () => { val.value = slider.value; invalidate(); };
  val.oninput = () => { slider.value = val.value; invalidate(); };
  slider.onchange = val.onchange = recalc;
  $("tuneMin").oninput = $("tuneMax").oninput = invalidate;
  $("tuneMin").onchange = $("tuneMax").onchange = setRange;
  key.onchange();
}

function replaceGlass() {
  const current = read();
  if (ruleFor(current,selected+1,"n")) throw Error("材料由拾取控制，请替换源面的玻璃。");
  if (selected >= current.surfaces.length-1) throw Error("请选择镜片的入射面。");
  const limits = handLimits();
  const panel = info("第 " + (selected+1) + " 面 · 玻璃替换优化");
  const input = document.createElement("textarea");
  input.placeholder = "schott:N-BK7\nschott:N-BAK4";
  input.rows = 6;
  const execute = document.createElement("button");
  execute.textContent = "逐项复算";
  execute.className = "primary";
  panel.append("输入候选厂商与牌号，以换行或逗号分隔。替换后重算已有求解，沿用手工评价函数及硬约束。", input,execute);
  execute.onclick = () => {
    const materials = input.value.trim().split(/[\s,，]+/).filter(Boolean);
    if (!materials.length) { input.focus(); return; }
    $("workspaceInfo").close();
    guard(() => run("substitute", {materials, surface:selected+1, limits}));
  };
}

function pinReport() {
  if (!activeAnalysis || !$("diagnostic").hidden && !$("diagnostic").querySelector("table,figure,canvas,img"))
    throw Error("请先完成一次图表分析。");
  if (reportPages.length === 9) throw Error("已加入九项，请打开多图报告移除旧项。");
  const view = $("view").value;
  const source = $(view === "quality" ? "standard" : "diagnostic");
  const copy = source.cloneNode(true);
  const originals = source.querySelectorAll("canvas");
  copy.querySelectorAll("canvas").forEach((el,i) => {
    const img = document.createElement("img");
    img.src = originals[i].toDataURL();
    el.replaceWith(img);
  });
  copy.querySelectorAll("[id]").forEach(el => el.removeAttribute("id"));
  copy.querySelectorAll("button").forEach(el=>el.remove());
  copy.removeAttribute("id");
  const block = document.createElement("article");
  const title = document.createElement("h3");
  title.textContent = lens.name + " · " + $("view").selectedOptions[0].text + " · " +
    (view === "spot_matrix" ? "全波长" : view === "study" ? "" : $("line").selectedOptions[0]?.text ?? "");
  const detail = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "采样、参数和镜头数据";
  const pre = document.createElement("pre");
  pre.textContent = JSON.stringify({args:activeAnalysis.args,lens:activeAnalysis.lens},null,2);
  detail.append(summary,pre);
  block.append(title,copy,detail);
  reportPages.push(block);
  status("已固定第 " + reportPages.length + " 项 · 文件菜单可导出多图报告");
}

function reportLayout() {
  const panel = info("多图报告 · 本次会话");
  const size = document.createElement("select");
  for (const [value,name] of [[4,"2 × 2"],[6,"2 × 3"],[9,"3 × 3"]])
    size.add(new Option(name,value));
  const downloadReport = document.createElement("button");
  downloadReport.textContent = "导出独立 HTML 报告";
  const list = document.createElement("div");
  function refresh() {
    list.replaceChildren();
    reportPages.forEach((item,i) => {
      const row = document.createElement("div");
      row.className = "bar";
      const remove = document.createElement("button");
      remove.textContent = "移除";
      remove.onclick = () => { reportPages.splice(i,1); refresh(); };
      row.append(i+1 + " · " + item.querySelector("h3").textContent, remove);
      list.append(row);
    });
    downloadReport.disabled = !reportPages.length;
  }
  refresh();
  downloadReport.onclick = () => {
    const count = +size.value;
    const pages = [];
    for (let i = 0; i < reportPages.length; i+=count)
      pages.push("<section>" + reportPages.slice(i,i+count).map(block => block.outerHTML).join("") + "</section>");
    const html = `<!doctype html><meta charset="utf-8"><title>OpticcoPilot · 光学分析报告</title>
    <style>body{background:white;color:#20384c;font:14px system-ui;margin:2%}
    section{display:grid;gap:15px;grid-template-columns:repeat(${count===9?3:2},minmax(0,1fr));margin-bottom:15px}
    article{border:1px solid #456;padding:12px;overflow:auto}img,table{max-width:100%}figure{margin:8px 0}
    table{font-size:12px;border-collapse:collapse}td,th{padding:5px;border:1px solid #456}
    pre{white-space:pre-wrap;word-break:break-word}summary{cursor:pointer}span{margin-right:10px}
    @media print{section{break-after:page}article{break-inside:avoid}details{display:none}body{print-color-adjust:exact}}
    </style><h1>OpticcoPilot · 光学分析报告</h1>` + pages.join("");
    saveBlob(new Blob([html],{type:"text/html;charset=utf-8"}),"OpticcoPilot-report.html");
  };
  panel.append("在分析区选择「加入报告」固定结果。导出文件包含镜头数据与参数，打开后可从浏览器打印。",list,size,downloadReport);
}
function setupManual() {
  $("tune").onclick = () => guard(tuneSurface);
  $("replaceGlass").onclick = () => guard(replaceGlass);
  $("pinReport").onclick = () => guard(pinReport);
  $("reportLayout").onclick = reportLayout;
}

"use strict";

const conversation = [];
const chatModes = ["agent", "design", "continue"];

function clearChat() {
  conversation.length = 0;
  delete $("chat").dataset.draft;
  $("chat").replaceChildren();
  if (chatModes.includes($("mode").value)) $("args").value = "";
}

function logTurn(task, response) {
  conversation.push({ task, answer: response.answer });
  for (const [who, message] of [
    ["我", task],
    ["澄光", response.answer],
  ]) {
    const entry = document.createElement("article");
    const author = document.createElement("strong");
    author.textContent = who;
    entry.append(author, document.createTextNode(message));
    const pin = document.createElement("button");
    pin.textContent = "存入记忆";
    pin.onclick = () => settingsDialog("memory",message);
    entry.append(pin);
    $("chat").append(entry);
  }
  if (response.actions.length) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = response.actions.map((a) => a.name).join(" → ");
    const data = document.createElement("pre");
    data.textContent = JSON.stringify(response.actions, null, 2);
    details.append(summary, data);
    $("chat").append(details);
    for (const action of response.actions) {
      if (action.name !== "optimize" || action.result.error) continue;
      const edit = document.createElement("button");
      edit.textContent = "查看并编辑第 " + (action.input_revision ?? 0) + " 版优化方案";
      edit.onclick = () => guard(() => {
        const args = typeof action.arguments === "string"
          ? JSON.parse(action.arguments) : action.arguments;
        const current = read();
        if (current.surfaces.length !== action.result.candidate.surfaces.length)
          throw Error("面数不同，请先核对并采用对应镜头数据。");
        if ($("lockPlan").checked)
          throw Error("手工方案已锁定。需要替换时请先解除锁定。");
        openPlan("optimize", "optimize", args);
      });
      $("chat").append(edit);
    }
  }
  $("chat").scrollTop = $("chat").scrollHeight;
  delete $("chat").dataset.draft;
  $("args").value = "";
}

let candidatePlan=null;
function setCandidate(next,plan=null) {
  candidatePlan=next?plan:null;
  candidate = next;
  $("comparison").replaceChildren();
  $("candidate").hidden = !next;
  $("mode").querySelector('[value="continue"]').hidden = !next;
  $("changes").replaceChildren();
  if (!next) {
    if ($("mode").value === "continue") {
      $("mode").value = "agent";
      updateMode();
    }
    return;
  }
  const summary = document.createElement("strong");
  summary.textContent = next.name + " · " + next.surfaces.length + " 个面";
  const details = document.createElement("details");
  const title = document.createElement("summary");
  title.textContent = "对比当前设计";
  details.append(title);
  function change(label, a, b) {
    if (JSON.stringify(a) === JSON.stringify(b)) return;
    const p = document.createElement("div");
    p.textContent = label + "　" + JSON.stringify(a ?? null) + " → " + JSON.stringify(b ?? null);
    details.append(p);
  }
  for (const [key, label] of [
    ["epd", "入瞳 mm"], ["aperture_type","孔径定义"], ["aperture_value","孔径值"],
    ["agf_absorption","AGF 体吸收"], ["environment","温压"], ["polarization","偏振"], ["field_weights","视场权重"],
    ["wavelength_weights","谱线权重"],
    ["aiming", "瞄准方式"],
    ["object_distance_mm", "物距 mm"],
    ["wavelengths", "波长 nm"],
    ["fields", "视场 °"], ["solves","参数求解"],
  ])
    change(label, lens[key], next[key]);
  const names = {
    comment: "备注", radius: "半径",
    gap: "轴向间距",
    n: "折射率",
    clear: "通光半径",
    conic: "圆锥系数",
    stop: "光阑",
    coating:"界面", layers:"膜层", ...Object.fromEntries(asphericKeys.map(k => [k,k.toUpperCase()])) ,
  };
  for (
    let i = 0;
    i < Math.max(lens.surfaces.length, next.surfaces.length);
    i++
  ) {
    const a = lens.surfaces[i],
      b = next.surfaces[i];
    for (const [key, label] of Object.entries(names))
      change("面 " + (i + 1) + " · " + label, a?.[key], b?.[key]);
  }
  if(candidatePlan) {
    summary.append(" · 采用时同步更新优化方案及结构增量");
    for(const c of candidatePlan.limits.configurations) {
      for(const o of c.offsets.filter(o=>o.lower!=null)) {
        const line=document.createElement("div");
        line.textContent=c.name+" · S"+o.surface+(o.group_end?"–S"+o.group_end:"."+o.parameter)+
          " · 增量 "+o.delta+" ["+o.lower+", "+o.upper+"]";
        details.append(line);
      }
    }
    details.append(control("导出候选方案",()=>download(candidatePlan,"候选结构方案")));
    details.open=true;
  }
  $("changes").append(summary, details);
}

async function reviewCandidate() {
  const args = currentAnalysis();
  const baseline = read();
  if (
    JSON.stringify(baseline.fields) !== JSON.stringify(candidate.fields) ||
    JSON.stringify(baseline.wavelengths) !==
      JSON.stringify(candidate.wavelengths) ||
    baseline.object_distance_mm !== candidate.object_distance_mm ||
    ["agf_absorption","polarization","environment","aperture_type","aperture_value","field_weights","wavelength_weights"].some(
      k => JSON.stringify(baseline[k]) !== JSON.stringify(candidate[k])) ||
    baseline.aiming !== candidate.aiming || baseline.epd !== candidate.epd
  )
    throw Error("两份镜头数据的物距、瞄准方式、孔径、视场、偏振、环境、权重或波长不同，无法按相同条件比较。");
  const panel = $("comparison");
  panel.replaceChildren();
  status("正在按相同采样复算两份镜头数据…");
  // 保持同一引擎、像质采样和频率，逐个视场列出原值与候选值。
  const before = await request("tool/analyze", { lens: baseline, args });
  const after = await request("tool/analyze", { lens: candidate, args });
  const rows = [];
  before.lines.forEach((line, i) => {
    const other = after.lines[i];
    rows.push(
      line.wavelength_nm +
        " nm · EFL " +
        fmt(line.efl_mm) +
        " → " +
        fmt(other.efl_mm) + " mm · 实际入瞳 " + fmt(line.epd_mm) + " → " + fmt(other.epd_mm) +
        " mm",
    );
    line.fields.forEach((field, j) => {
      const next = other.fields[j];
      rows.push(
        field.field_deg +
          "°　RMS " +
          fmt(field.rms_um, 2) +
          " → " +
          fmt(next.rms_um, 2) +
          " μm",
      );
      rows.push(
        "通过 " +
          field.arrived +
          "/" +
          field.launched +
          " → " +
          next.arrived +
          "/" +
          next.launched,
      );
      for (const dir of ["T", "S"])
        rows.push(
          "MTF " +
            dir +
            "　" +
            fmt(field.mtf[dir].value) +
            " → " +
            fmt(next.mtf[dir].value),
        );
      if (field.field_deg !== 0)
        rows.push(
          "畸变 " +
            fmt(field.distortion_pct) +
            " → " +
            fmt(next.distortion_pct) +
            " %",
        );
    });
  });
  let structureReport=null;
  if(candidatePlan){
    structureReport=await request("tool/merit",{lens:candidate,args:candidatePlan.limits});
    rows.push("候选多重结构 · 12 环复核");
    for(const c of structureReport.configurations)
      rows.push(c.name+" · 加权 RMS "+fmt(c.weighted_rms_um,5)+" μm · "+(c.violations.join("，")||"通过"));
  }
  panel.textContent = rows.join("\n");
  record = {
    name: "comparison",
    candidate_plan:candidatePlan, structureReport,
    lens: baseline,
    candidate,
    args,
    before,
    after,
  };
  $("download").disabled = false;
  status("当前 → 候选 · " + args.rings + " 环 · " + args.frequency + " lp/mm");
}

async function chat(mode, input) {
  const task = input.trim();
  if (!task) throw Error("请先输入设计或分析要求。");
  const body = { task, history: conversation.slice() };
  if (mode === "agent") body.lens = read();
  if (mode!=="design" && savedPlans.has("zoom")) {
    const limits=mode==="continue" && candidatePlan ? candidatePlan.limits : handLimits();
    body.zoom={...JSON.parse(savedPlans.get("zoom")),limits};
  }
  if (mode === "continue") body.lens = candidate;
  if (body.lens && $("lockPlan").checked)
    body.plan = mode==="continue" && candidatePlan ? candidatePlan : JSON.parse(savedPlans.get("optimize"));
  else if(mode==="continue" && candidatePlan) body.working_plan=candidatePlan;
  status("澄光正在处理…");
  return queueCalculation("agent", body, response => finishChat(mode, body, response));
}
function finishChat(mode, body, response) {
  const task = body.task;
  record = { name: mode, ...body, result: response };
  $("download").disabled = false;
  logTurn(task, response);
  if (response.candidate) {
    if (mode === "agent") lens = body.lens;
    setCandidate(response.candidate,response.candidate_plan);
    $("mode").value = "continue";
    updateMode();
  }
  $("log").replaceChildren();
  status("本轮完成 · " + response.actions.length + " 次工具调用");
}

function selectMode(mode) {
  const wasChat = chatModes.includes($("mode").value);
  const nextChat = chatModes.includes(mode);
  if (wasChat && !nextChat) $("chat").dataset.draft = $("args").value;
  $("mode").value = mode;
  updateMode();
  showSide(true);
  $("assistant").scrollIntoView({ block: "nearest" });
}

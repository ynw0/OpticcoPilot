"use strict";

const metrics = {
  RMS: "RMS 半径 μm", R80: "R80 μm", GEO: "最大半径 μm", PASS: "通光比例",
  FLUX: "透过通量比例", POLYT:"多色 T MTF", POLYS:"多色 S MTF",
  MTFT: "子午 MTF", MTFS: "弧矢 MTF", DIST: "绝对畸变 %", CHIEF: "主光线像高 mm",
  CRA: "主光线角 °", WFE: "波前 RMS λ", STREHL: "Strehl 比",
  EFL: "有效焦距 mm", BFL: "后焦距 mm", FNO: "光圈数",
  TTL: "首面至像面 mm", GAP: "轴向间距 mm", EDGE: "边厚 mm",
};

function operandEditor(current, operands, number, select) {
  const options = values => [["", "全部"], ...values.map(v => [v, v])];
  const body = $("operands");
  body.replaceChildren();
  function add(op) {
    const tr = body.insertRow();
    const choice = (pairs, value, title) =>
      select(tr.insertCell(), pairs, value ?? "", title);
    const metric = choice(Object.entries(metrics), op.metric, "评价指标");
    const angle = choice(options(current.fields), op.field_deg, "视场");
    const wave = choice(options(current.wavelengths), op.wavelength_nm, "波长");
    for (const el of [angle, wave]) {
      if (el.selectedIndex === -1) throw Error("操作数指定的视场或波长已变更，请核对参数框。");
      el.required = false;
    }
    const surface = choice(current.surfaces.map((_, i) => [i+1, i+1]), op.surface ?? 1, "面号");
    const cell = tr.insertCell();
    const frequency = number(cell, "", op.frequency_lp_mm ?? $("frequency").value, true);
    const freqInput = cell.querySelector("input");
    const relation = choice([["=", "="], ["<=", "≤"], [">=", "≥"]], op.relation ?? "=", "关系");
    const target = number(tr.insertCell(), "", op.target ?? 0, true);
    const scale = number(tr.insertCell(), "", op.scale ?? 1, true);
    const weight = number(tr.insertCell(), "", op.weight ?? 1, true);
    const hard = document.createElement("input");
    hard.type = "checkbox";
    hard.checked = op.hard ?? false;
    hard.setAttribute("aria-label", "硬约束");
    tr.insertCell().append(hard);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "删除";
    remove.onclick = () => tr.remove();
    tr.insertCell().append(remove);
    const refresh = () => {
      const key = metric.value;
      surface.disabled = !["EDGE", "GAP"].includes(key);
      wave.disabled = !surface.disabled || key === "TTL";
      angle.disabled = wave.disabled || ["EFL", "BFL", "FNO"].includes(key);
      wave.disabled ||= ["POLYT","POLYS"].includes(key);
      freqInput.disabled = !["MTFT", "MTFS", "POLYT", "POLYS"].includes(key);
      hard.disabled = relation.value === "=";
    };
    metric.onchange = relation.onchange = refresh;
    refresh();
    tr.operand = () => ({
      metric: metric.value, relation: relation.value, target: target(),
      scale: scale(), weight: weight(), hard: !hard.disabled && hard.checked,
      field_deg: !angle.disabled && angle.value !== "" ? +angle.value : null,
      wavelength_nm: !wave.disabled && wave.value ? +wave.value : null,
      surface: surface.disabled ? null : +surface.value,
      frequency_lp_mm: freqInput.disabled ? null : frequency(),
    });
  }
  for (const op of operands) add(op);
  $("addOperand").onclick = () => add({metric: "RMS", scale: 10});
  return () => Array.from(body.rows, tr => tr.operand());
}

function studyResult(name, data) {
  activeAnalysis = record;
  if (["editor", "optics"].includes(document.body.dataset.max)) maximize("");
  const panel = $("diagnostic");
  $("analysis").scrollIntoView({block: "nearest"});
  $("view").value = "study";
  analysisOptions();
  panel.replaceChildren();
  const title = document.createElement("h3");
  title.textContent = {merit:"评价函数", optimize:"优化复核", scan:"参数扫描", sensitivity:"灵敏度分析"}[name];
  if (name === "tolerance") title.textContent = "蒙特卡洛良率与评价函数分布";
  panel.append(title);
  if (name === "tolerance") {
    panel.append("合格 " + data.passed + " · 不合格 " + data.failed + "（含几何无效 " +
      data.invalid + "）· 未确定 " + data.unknown + " · 良率可能范围 " +
      data.possible_range.map(n => fmt(n*100,2) + "%").join(" – "));
    if (data.histogram) {
      const {counts,edges,percentiles} = data.histogram;
      const plot = document.createElement("div");
      plot.className = "histogram";
      counts.forEach((count,i) => {
        const bar = document.createElement("div");
        bar.style.height = (count/Math.max(...counts)*100) + "%";
        bar.title = edges[i].toPrecision(5)+" 至 "+edges[i+1].toPrecision(5)+" · "+count+" 次";
        plot.append(bar);
      });
      panel.append(plot,"仅统计有数值结果的试次 · P5 / 中位 / P95 " +
        percentiles.map(n => n.toPrecision(5)).join(" / "));
      analysisTable(["评价函数下界","上界","频数"],counts.map((n,i)=>
        [edges[i].toPrecision(6),edges[i+1].toPrecision(6),n]));
    }
    if (data.errors.length) analysisTable(["未确定样本","原因"], data.errors.map(r=>[r.sample,r.error]));
    return;
  }
  if (name === "substitute") {
    title.textContent = "第 " + data.surface + " 面 · 固定几何玻璃替换";
    panel.append("原评价函数 " + fmt(data.before.merit,6) + " · 12 环复算");
    analysisTable(["材料","逐色焦距 mm","加权 RMS μm","评价函数","状态"],
      data.samples.map(r => [r.glass, r.efl_mm?.map(n => fmt(n,4)).join(" / ") ?? "—",
        fmt(r.rms_um,4),fmt(r.merit,6),r.error || r.violations?.join("，") || "合格"]));
    return;
  }
  if (name === "scan") {
    const rows = data.samples;
    const v = data.variable;
    chart("评价函数 / 面 " + v.surface + " · " + v.parameter, rows.map(r => r.value),
      [{name:"12 环复算", y:rows.map(r => r.merit ?? null)}]);
    analysisTable(["参数", "评价函数", "RMS μm", "状态"],
      rows.map(r => [r.value.toPrecision(6), fmt(r.merit, 6), fmt(r.rms_um), sampleState(r)]));
    return;
  }
  if (name === "sensitivity") {
    analysisTable(["面", "参数", "σ", "−σ", "+σ", "斜率", "最大变化"],
      data.rows.map(r => [r.surface, r.parameter, r.sigma,
        fmt(r.minus.merit, 5) + " " + sampleState(r.minus),
        fmt(r.plus.merit, 5) + " " + sampleState(r.plus),
        fmt(r.slope, 5), fmt(r.max_abs_change, 5)]));
    return;
  }
  const a = data.before ?? data, b = data.after ?? data;
  panel.append("12 环 · 评价函数 " + (data.before ? fmt(a.merit, 6) + " → " : "") +
    fmt(b.merit, 6) + " · " + (b.violations.join("；") || "满足已设硬约束"));
  if (b.operands.length)
    analysisTable(["行", "指标", "条件", "要求", "原值", "复核值", "平方贡献"],
      b.operands.map((v, i) => [v.number, metrics[v.metric], v.scope,
        v.relation + " " + v.target + (v.hard ? " *" : ""), fmt(a.operands[i].value, 6),
        fmt(v.value, 6) + (v.violated ? " 超限" : ""), fmt(v.contribution, 6)]));
  else panel.append(" · 默认目标为 RMS 半径均方值（μm²）");
}

function sampleState(row) {
  return row.error || row.violations?.join("；") || {pass:"合格",fail:"超限",invalid:"无效",unknown:"未确定"}[row.state];
}

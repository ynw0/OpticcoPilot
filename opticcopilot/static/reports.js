"use strict";
function result(name, r) {
  const log = $("log");
  log.replaceChildren();
  if (name === "zoom_sweep") return studyResult(name,r);
  if (name === "substitute") {
    setCandidate(r.improved ? r.candidate : null,r.candidate_plan,record);
    studyResult(name,r);
    log.textContent = r.improved ? (r.improvement_reason === "material_constraints" ? "已找到解除材料限制且符合光学约束的玻璃替换方案，尚未采用。" : "已找到相对同条件原材料改善的玻璃替换方案，尚未采用。") : "没有找到满足约束且改善的替换方案。";
    return;
  }
  if (name === "optimize") setCandidate(r.improved ? r.candidate : null,r.candidate_plan,record);
  let s = "";
  if (["merit", "sensitivity", "inverse_sensitivity", "scan", "tolerance", "optimize"].includes(name))
    studyResult(name, r);
  if (name === "merit")
    s = "评价函数 " + fmt(r.merit, 6) + " · " + (r.violations.join("；") || "满足已设硬约束");
  if (name === "sensitivity") s = "名义评价函数 " + fmt(r.nominal.merit, 6) + (r.rss ? " · RSS +" + fmt(r.rss.rss_degradation, 5) : "");
  if (name === "inverse_sensitivity") s = "目标上限 " + fmt(r.target_merit, 6) + " · 收紧 " + r.tightened_count + " 项";
  if (name === "scan") s = r.best ? "合格采样点中最优参数值 " + r.best.value : "无合格采样点";
  if (name === "compare")
    s = r.checks
      .map(
        (c) =>
          c.wavelength_nm +
          " nm · " +
          (c.metric === "efl_mm" ? "有效焦距" : "后焦距") +
          "\n矩阵计算　" +
          fmt(c.values.matrix, 7) +
          "\nOS Optics　" +
          fmt(c.values.os_optics, 7) +
          "\nOptiland　 " +
          fmt(c.values.optiland, 7) +
          "\n最大差异　" +
          c.spread_mm.toExponential(2) +
          " mm",
      )
      .join("\n\n");
  if (name === "optimize") {
    const report = [
      "评价函数 " + fmt(r.before.merit, 6) + " → " + fmt(r.after.merit, 6),
      "径向 RMS 半径（"+r.after.rings+" 环复核）",
      fmt(r.before.rms_um) + " → " + fmt(r.after.rms_um) + " μm",
      r.improved ? "候选设计符合已设要求" : "未找到更好的合格方案，保留原设计",
      ...r.after.violations,
    ];
    const axis=r.after.requirements?.rms_axis;
    if(axis && axis!=="radial")report.unshift(axis.toUpperCase()+" 方向加权 RMS "+
      fmt(Math.sqrt(r.before.merit),5)+" → "+fmt(Math.sqrt(r.after.merit),5)+" μm");
    const variable=r.variable_order?.[0];
    if(r.variable_order?.length===1 && variable.configuration==="基准" && variable.parameter==="gap" && variable.surface===record.lens.surfaces.length){
      const old=record.lens.surfaces.at(-1).gap, gap=r.candidate?.surfaces.at(-1).gap??old;
      report.unshift("像距 "+fmt(old,6)+" → "+fmt(gap,6)+" mm · Δ "+fmt(gap-old,6)+" mm"+
        (r.improved && (gap===variable.lower||gap===variable.upper)?" · 已达搜索边界":""));
    }
    if (r.hammer && r.selected_start) report.unshift("搜索入选方案 · 起点 "+r.selected_start);
    if (["orthogonal","dls","hammer"].includes(r.method)) {
      report.push(`${r.method === "hammer" ? "本地 Hammer" : r.method === "dls" ? "DLS" : "正交下降"} · 搜索 ${r.evaluations} 次 · 无效 ${r.invalid} 次 · 复核 ${r.verification_evaluations} 次`,
        `起点 ${r.selected_start ?? 1} · ${r.solver_status}`);
    }
    if (r.runs.length > 1) {
      const count = r.runs.filter((run) => run.converged).length;
      report.push(
        `共 ${r.runs.length} 个起点，${count} 个收敛` +
          (r.selected_start ? `，候选来自第 ${r.selected_start} 个起点` : ""),
      );
    } else {
      report.push(r.converged ? "求解器收敛" : "求解器未收敛");
    }
    if (r.improved) {
      if (r.solver_violations.length)
        report.push(
          "求解器的最终值未通过复核，候选取自搜索过程中通过复核的参数。",
        );
      r.after.lines.forEach((line, i) => {
        const before = r.before.lines[i];
        report.push(
          "",
          line.wavelength_nm+" nm · 候选 "+focusLabel(line),
        );
        line.fields.forEach((field, j) =>
          report.push(
            opticalFieldLabel(field) +
              "　RMS " +
              fmt(before.fields[j].rms_um, 2) +
              " → " +
              fmt(field.rms_um, 2) +
              " μm",
          ),
        );
      });
    }
    s = report.join("\n");
  }
  if (name === "tolerance")
    s =
      "合格 " +
      r.passed +
      " / " +
      r.trials +
      "　未确定 " +
      r.unknown +
      "\n合格率 " +
      (r.yield_fraction == null
        ? "无法确定"
        : fmt(r.yield_fraction * 100, 2) + "%") +
      "\n95% 置信区间 " +
      (r.wilson95?.map((x) => fmt(x * 100, 1) + "%").join(" – ") || "—");
  if (name === "illuminate")
    s =
      "接收功率 " +
      fmt(r.received_w, 6) +
      " W\n解析值 " +
      fmt(r.analytic_w, 6) +
      " W\n抽样标准误差 " +
      fmt(r.standard_error_w, 6) +
      " W";
  if (name === "ghosts")
    s =
      r.wavelength_nm +
      " nm · " +
      (r.complete ? "已完成指定阶数的追迹" : "仅完成部分追迹") +
      "\n最多显示 12 条到达像面的路径，相对功率以主光束为基准。\n" +
      (r.paths
        .slice(0, 12)
        .map(
          (p) =>
            p.surfaces
              .map((id) => id.replace("prescription/", ""))
              .join(" → ") +
            "   " +
            (p.relative_to_primary == null
              ? "未确定"
              : fmt(p.relative_to_primary * 100, 5) + "%"),
        )
        .join("\n") || "没有可列出的路径");
  if (name === "reference")
    s =
      "OS Optics · " +
      r.status +
      "\n观测面 " +
      r.monitors.join("，") +
      "\n" +
      (r.analysis?.execution.outcome || "") +
      "\n" +
      (r.requirements?.declared ? "已评估项目要求" : "未声明验收要求");
  if (name === "analyze")
    s =
      "已按 " +
      lines.length +
      " 条谱线；R80 为 80% 几何包围半径，畸变以 f-tan 为参考。";
  log.textContent = s;
  if (name === "illuminate") {
    const c = document.createElement("canvas");
    c.width = c.height = r.irradiance_w_m2.length;
    const ctx = c.getContext("2d");
    let max = Math.max(1, ...r.irradiance_w_m2.flat());
    r.irradiance_w_m2.forEach((row, i) =>
      row.forEach((v, j) => {
        ctx.fillStyle =
          "hsl(" +
          (210 - (180 * v) / max) +
          " 80% " +
          (12 + (50 * v) / max) +
          "%)";
        ctx.fillRect(j, i, 1, 1);
      }),
    );
    log.append(c, "辐照度范围 0 – " + fmt(max, 1) + " W/m²");
  }
  for (const hit of r.candidates || []) {
    const button = document.createElement("button");
    button.textContent = hit.title + " · " + hit.record_id;
    button.onclick = () =>
      guard(async () =>
        download(await request("source/" + hit.record_id), hit.record_id),
      );
    log.append(button);
  }
  const details = document.createElement("details"),
    summary = document.createElement("summary"),
    pre = document.createElement("pre");
  summary.textContent = "查看计算数据";
  pre.textContent = JSON.stringify(r, null, 2);
  details.append(summary, pre);
  log.append(details);
}

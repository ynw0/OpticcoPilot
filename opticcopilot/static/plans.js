"use strict";

// 表格与高级参数框编辑同一个任务，光学判定仍由数值工具完成。
function openPlan(mode, action = mode, proposal = null, manual = false) {
  const globalSearch = action === "global";
  const current = read();
  if ($("mode").value !== mode) {
    lens = current;
    $("mode").value = mode;
    updateMode();
  }
  const plan = proposal ?? JSON.parse($("args").value);
  const optimizing = mode === "optimize";
  const key = optimizing ? "variables" : "deviations";
  const limits = plan.limits ?? {};
  const fields = current.fields;
  for (const item of limits.field_rms ?? []) {
    if (!fields.includes(item.field_deg))
      throw Error("镜头数据视场已变更，请先核对参数框中的视场约束。");
  }
  const controls = $("solver");
  controls.replaceChildren();
  $("planError").textContent = "";
  $("planTitle").textContent = optimizing
    ? (proposal && !manual ? "澄光方案 · 请核对面号和边界，保留后替换手工方案" : "变量与评价函数")
    : "蒙特卡洛公差分析";
  $("variableTitle").textContent = optimizing ? "可调变量" : "独立正态误差";
  const number = (
    container,
    title,
    value,
    required = false,
    integer = false,
  ) => {
    const label = document.createElement("label");
    label.textContent = title;
    const input = document.createElement("input");
    input.type = "number";
    input.step = integer ? "1" : "any";
    input.required = required;
    input.value = value ?? "";
    input.placeholder = "不限";
    label.append(input);
    container.append(label);
    return () => (input.value === "" ? undefined : input.valueAsNumber);
  };
  const select = (container, options, value, title) => {
    const el = document.createElement("select");
    el.setAttribute("aria-label", title);
    for (const [k, label] of options) el.add(new Option(label, k));
    el.value = String(value);
    el.required = true;
    container.append(el);
    return el;
  };
  let method, starts, budget, scale, trials;
  if (optimizing) {
    const label = document.createElement("label");
    label.textContent = "优化方法";
    controls.append(label);
    method = select(
      label,
      [
        ["least_squares", "有界最小二乘"],
        ["differential_evolution", "差分进化"],
      ],
      globalSearch
        ? "differential_evolution"
        : (plan.method ?? "least_squares"),
      "优化方法",
    );
    starts = number(controls, "起点数", plan.starts ?? 1, true, true);
    budget = number(
      controls,
      "每起点计算预算",
      plan.max_evaluations ?? (globalSearch ? 150 : 40),
      true,
      true,
    );
    scale = number(controls, "RMS 归一尺度 μm", plan.rms_scale_um ?? 10, true);
  } else {
    trials = number(controls, "抽样次数", plan.trials, true, true);
  }
  const seed = number(controls, "随机种子", plan.seed ?? 42, true, true);
  $("variableHeader").innerHTML = optimizing
    ? "<tr><th>面号</th><th>参数</th><th>当前值</th><th>下限</th><th>上限</th><th></th></tr>"
    : "<tr><th>面号</th><th>参数</th><th>当前值</th><th>标准差 σ</th><th></th></tr>";
  $("variables").replaceChildren();
  function addRow(item) {
    const row = $("variables").insertRow();
    const surface = select(
      row.insertCell(),
      current.surfaces.map((_, i) => [i + 1, i + 1]),
      item.surface,
      "面号",
    );
    const parameter = select(
      row.insertCell(),
      [
        ["radius", "半径 mm"],
        ["gap", "厚度 mm"],
        ["conic", "圆锥系数"],
        ["clear", "通光半径 mm"],
        ...asphericKeys.map(k => [k, k.toUpperCase()]),
      ],
      item.parameter,
      "参数",
    );
    const value = row.insertCell();
    const keys = optimizing ? ["lower", "upper"] : ["sigma"];
    const inputs = keys.map((key) =>
      number(row.insertCell(), "", item[key], true),
    );
    const refresh = () => {
      const n = current.surfaces[Number(surface.value) - 1]?.[parameter.value];
      value.textContent = n == null ? "平面" : String(n);
    };
    refresh();
    surface.onchange = parameter.onchange = () => {
      refresh();
      row.querySelectorAll("input").forEach((el) => (el.value = ""));
    };
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "移除";
    remove.onclick = () => row.remove();
    row.insertCell().append(remove);
    row.parameters = () => ({
      surface: Number(surface.value),
      parameter: parameter.value,
      ...Object.fromEntries(keys.map((k, i) => [k, inputs[i]()])),
    });
  }
  plan[key].forEach(addRow);
  $("clearVariables").onclick = () => $("variables").replaceChildren();
  for (const [id, parameter] of [["allRadii","radius"], ["allGaps","gap"]]) {
    $(id).onclick = () => {
      const existing = Array.from($("variables").rows, row => row.parameters());
      current.surfaces.forEach((s,i) => {
        const v = s[parameter];
        if (v == null || existing.some(x => x.surface === i+1 && x.parameter === parameter)) return;
        const delta = Math.abs(v)*0.1;
        addRow({surface:i+1, parameter, lower:v-delta, upper:v+delta});
      });
    };
    $(id).title = optimizing ? "按当前数值 ±10% 添加缺少的变量，执行前可改边界" : "批量添加误差项，需填写标准差";
  }
  $("addVariable").onclick = () =>
    addRow({ surface: selected + 1, parameter: "gap" });
  $("limits").replaceChildren();
  const rules = [
    ["efl_mm", "目标焦距 mm"],
    ["efl_tolerance_mm", "焦距公差 ±mm"],
    ["max_rms_um", "全视场 RMS 上限 μm"],
    ["min_ray_fraction", "通光比例下限 0–1"],
    ["min_mtf", "T/S MTF 下限"],
    ["frequency_lp_mm", "MTF 频率 lp/mm"],
    ["max_distortion_pct", "绝对畸变上限 %"],
  ];
  const getLimits = rules.map(([key, title]) => [
    key,
    number(
      $("limits"),
      title,
      limits[key] ?? (key === "min_ray_fraction" ? 1 : undefined),
      key === "min_ray_fraction",
    ),
  ]);
  $("fieldLimits").replaceChildren();
  const fieldInputs = fields.map((angle) =>
    number(
      $("fieldLimits"),
      angle + "°",
      limits.field_rms?.find((item) => item.field_deg === angle)?.max_rms_um,
    ),
  );
  const getOperands = operandEditor(current, limits.operands ?? [], number, select);
  const box = $("scanSettings");
  box.replaceChildren();
  box.hidden = !optimizing;
  const variable = number(box, "扫描变量行号", 1, false, true);
  const points = number(box, "扫描点数", 21, false, true);
  $("study").textContent = optimizing ? "扫描变量" : "计算 ±σ 灵敏度";
  $("planForm").querySelectorAll("button[value]").forEach(b => {
    const study = action === "scan" || action === "sensitivity";
    b.classList.toggle("primary", b.value === (study ? "study" : action === "merit" ? "merit" : "run"));
  });
  $("cancelPlan").onclick = () => $("planDialog").close();
  $("planForm").onsubmit = (event) => {
    event.preventDefault();
    const parameters = Array.from($("variables").rows, (row) =>
      row.parameters(),
    );
    if (!parameters.length) {
      $("planError").textContent = "请至少选择一个参数。";
      return;
    }
    const next = {
      ...plan,
      [key]: parameters,
      seed: seed(),
      limits: {
        ...limits,
        operands: getOperands(),
        ...Object.fromEntries(getLimits.map(([k, get]) => [k, get()])),
        field_rms: fields.flatMap((field_deg, i) => {
          const max_rms_um = fieldInputs[i]();
          return max_rms_um === undefined ? [] : [{ field_deg, max_rms_um }];
        }),
      },
    };
    if (optimizing)
      Object.assign(next, {
        method: method.value,
        starts: starts(),
        max_evaluations: budget(),
        rms_scale_um: scale(),
      });
    else next.trials = trials();
    const submit = event.submitter?.value;
    if (submit === "study" && optimizing && !parameters[variable()-1]) {
      $("planError").textContent = "请选择变量表中的行号。";
      return;
    }
    $("args").value = JSON.stringify(next, null, 2);
    savePlanDraft();
    $("planDialog").close();
    if (submit === "run") guard(() => run(mode, next));
    if (submit === "merit") guard(() => run("merit", next.limits));
    if (submit === "study") {
      if (optimizing)
        guard(() => run("scan", {variable: parameters[variable()-1], points: points(), limits: next.limits}));
      else guard(() => run("sensitivity", {deviations: parameters, limits: next.limits}));
    }
  };
  $("planDialog").showModal();
}

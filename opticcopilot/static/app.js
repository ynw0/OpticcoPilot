"use strict";
const $ = (id) => document.getElementById(id),
  colors = ["#056eae", "#00846e", "#dc671d", "#875dbb", "#ae335a"];
const palette = (i) => colors[i % colors.length],
  fmt = (n, d = 3) => (n == null ? "—" : n.toFixed(d));
let lens,
  lines = [],
  selected = 0,
  candidate,
  record,
  previous = [],
  busy = false;
const list = (s) => s.split(/[,，]/).map((x) => (x.trim() ? Number(x) : NaN));
function status(s, error = false) {
  $("status").textContent = s;
  $("status").className = error ? "error" : "";
}
function download(obj, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" }),
  );
  a.download = name + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
async function request(path, body) {
  const res = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const text = await res.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw Error("计算失败，请检查服务端日志。");
  }
  if (!res.ok)
    throw Error(
      Array.isArray(data.detail)
        ? data.detail.map((d) => d.loc.join(".") + " " + d.msg).join("\n")
        : data.detail || text,
    );
  return data;
}
function resetResults() {
  lines = [];
  candidate = null;
  record = null;
  $("candidate").hidden = true;
  $("download").disabled = true;
  for (const id of [
    "stats",
    "layout",
    "legend",
    "quality",
    "mtftitle",
    "line",
    "log",
  ])
    $(id).replaceChildren();
  for (const id of ["spots", "mtf"])
    $(id).getContext("2d").clearRect(0, 0, 560, 300);
  status("处方或频率已更改，请重新计算。");
}
const keys = ["radius", "gap", "n", "clear", "conic"];
function editor() {
  $("name").value = lens.name;
  $("epd").value = lens.epd;
  $("waves").value = lens.wavelengths;
  $("fields").value = lens.fields;
  $("count").textContent = lens.surfaces.length + " 个面";
  $("rows").replaceChildren();
  lens.surfaces.forEach((s, i) => {
    const tr = $("rows").insertRow();
    tr.insertCell().textContent = i + 1;
    for (const key of [...keys, "stop"]) {
      const el = document.createElement("input");
      el.setAttribute(
        "aria-label",
        "第" +
          (i + 1) +
          "面 " +
          {
            radius: "半径",
            gap: "厚度",
            n: "折射率",
            clear: "通光半径",
            conic: "圆锥系数",
            stop: "光阑",
          }[key],
      );
      if (key === "stop") {
        el.type = "radio";
        el.name = "stop";
        el.checked = s.stop;
      } else el.value = s[key] ?? "";
      tr.insertCell().append(el);
    }
    tr.onfocusin = tr.onclick = () => {
      selected = i;
      highlight();
    };
  });
  highlight();
  $("undo").disabled = !previous.length;
}
function highlight() {
  Array.from($("rows").rows).forEach((tr, i) =>
    tr.classList.toggle("selected", i === selected),
  );
}
function read() {
  const surfaces = Array.from($("rows").rows, (tr) => {
    let vals = Array.from(tr.querySelectorAll("input"));
    const n = list(vals[2].value);
    return {
      radius: vals[0].value.trim() === "" ? null : Number(vals[0].value),
      gap: Number(vals[1].value),
      n: n.length === 1 ? n[0] : n,
      clear: Number(vals[3].value),
      conic: Number(vals[4].value),
      stop: vals[5].checked,
    };
  });
  const result = {
    name: $("name").value,
    epd: Number($("epd").value),
    wavelengths: list($("waves").value),
    fields: list($("fields").value),
    surfaces,
  };
  JSON.stringify(result, (k, v) => {
    if (typeof v === "number" && !Number.isFinite(v))
      throw Error("请检查处方中的数值。");
    return v;
  });
  return result;
}
function remember() {
  previous.push(structuredClone(lens));
  if (previous.length > 50) previous.shift();
  $("undo").disabled = false;
}
function render() {
  const i = +$("line").value || 0,
    L = lines[i];
  if (!L) return;
  const fs = L.fields,
    total = lens.surfaces.reduce((n, s) => n + s.gap, 0);
  $("stats").innerHTML = [
    ["有效焦距", fmt(L.efl_mm)],
    ["后焦距", fmt(L.bfl_mm)],
    ["光圈数", fmt(L.efl_mm / lens.epd, 2)],
    ["总长", fmt(total, 2)],
  ]
    .map(([a, b]) => "<div>" + a + "<b>" + b + "</b></div>")
    .join("");
  let z = 0;
  const contours = lens.surfaces.map((s) => {
    const curve = Array.from({ length: 81 }, (_, i) => {
      const y = (i / 40 - 1) * s.clear,
        c = s.radius ? 1 / s.radius : 0;
      return [
        z + (c * y * y) / (1 + Math.sqrt(1 - (1 + s.conic) * (c * y) ** 2)),
        y,
      ];
    });
    z += s.gap;
    return curve;
  });
  const all = [
    ...contours.flat(),
    ...fs.flatMap((f) => f.paths.flat()),
    [total, 0],
  ];
  const min = Math.min(...all.map((p) => p[0])) - total * 0.12,
    h = Math.max(
      ...all.map((p) => Math.abs(p[1])),
      ...fs.flatMap((f) =>
        f.paths.map((path) =>
          Math.abs(
            path[0][1] -
              (path[0][0] - min) * Math.tan((f.field_deg * Math.PI) / 180),
          ),
        ),
      ),
    ),
    max = Math.max(...all.map((p) => p[0]));
  const sc = Math.min(650 / (max - min), 294 / h / 2),
    X = (v) => 360 + (v - (max + min) / 2) * sc,
    Y = (v) => 170 - v * sc;
  const poly = (ps) => ps.map(([x, y]) => X(x) + "," + Y(y)).join(" ");
  let svg = '<path d="M10 170H710" stroke="#a1b4bf" stroke-dasharray="5 4"/>';
  lens.surfaces.forEach((s, j) => {
    if ((Array.isArray(s.n) ? s.n[i] : s.n) > 1 && contours[j + 1])
      svg +=
        '<polygon fill="#b5daf3" fill-opacity=".55" stroke="#477891" points="' +
        poly([...contours[j], ...contours[j + 1].slice().reverse()]) +
        '"/>';
    if (s.stop) {
      const x = X(contours[j][40][0]);
      for (const sign of [-1, 1])
        svg +=
          '<path stroke="#163449" stroke-width="4" d="M' +
          x +
          " " +
          Y(sign * s.clear) +
          " v" +
          -sign * 15 +
          '"/>';
    }
  });
  fs.forEach((f, j) => {
    for (const p of f.paths) {
      const [a, b] = p[0];
      svg +=
        '<polyline points="' +
        poly([
          [min, b - (a - min) * Math.tan((f.field_deg * Math.PI) / 180)],
          ...p,
        ]) +
        '" fill="none" stroke="' +
        palette(j) +
        '" stroke-width="1.2" opacity=".8"/>';
    }
  });
  $("layout").innerHTML =
    svg +
    '<path stroke="#17374f" stroke-width="3" d="M' +
    X(total) +
    ' 30 V310"/>';
  $("legend").innerHTML = fs
    .map(
      (f, j) =>
        '<span style="color:' + palette(j) + '">● ' + f.field_deg + "°</span>",
    )
    .join("");
  $("quality").replaceChildren();
  $("mtftitle").textContent = fs[0].mtf.T.at_lp_mm + " lp/mm";
  fs.forEach((f, j) => {
    const tr = $("quality").insertRow();
    for (const v of [
      f.field_deg + "°",
      f.arrived + " / " + f.launched,
      fmt(f.rms_um, 2),
      fmt(f.mtf.T.value),
      fmt(f.mtf.S.value),
    ])
      tr.insertCell().textContent = v;
    tr.cells[0].style.color = palette(j);
  });
  plots(fs);
}
function plots(fs) {
  const a = $("spots").getContext("2d"),
    b = $("mtf").getContext("2d");
  for (const c of [a, b]) {
    c.clearRect(0, 0, 560, 300);
    c.font = "21px sans-serif";
    c.fillStyle = "#51687b";
    c.strokeStyle = "#dae5ed";
  }
  let r = 1;
  for (const f of fs)
    for (const [x, y] of f.spots_um) r = Math.max(r, Math.abs(x), Math.abs(y));
  const width = 550 / fs.length,
    scale = Math.min(105, width * 0.47) / r;
  fs.forEach((f, i) => {
    let center = 5 + width * (i + 0.5);
    a.fillStyle = palette(i);
    a.textAlign = "center";
    a.fillText(f.field_deg + "°", center, 28);
    for (const [x, y] of f.spots_um)
      a.fillRect(center + x * scale - 1.4, 149 - y * scale - 1.4, 3, 3);
  });
  a.fillStyle = "#536b81";
  a.fillText("±" + fmt(r, 1) + " μm", 280, 288);
  const max = Math.max(100, fs[0].mtf.T.at_lp_mm * 1.25);
  for (let i = 0; i <= 4; i++) {
    b.fillText(fmt(i / 4, 2), 0, 260 - i * 58);
    b.beginPath();
    b.moveTo(52, 252 - i * 58);
    b.lineTo(526, 252 - i * 58);
    b.stroke();
    b.fillText(fmt((max * i) / 4, 0), 50 + 114 * i, 285);
  }
  b.save();
  b.beginPath();
  b.rect(52, 10, 474, 245);
  b.clip();
  fs.forEach((f, j) => {
    for (const key of ["T", "S"]) {
      const curve = f.mtf[key];
      b.strokeStyle = palette(j);
      b.lineWidth = 3;
      b.setLineDash(key === "T" ? [] : [9, 7]);
      b.beginPath();
      curve.frequency.forEach((x, i) =>
        b.lineTo(52 + (474 * x) / max, 252 - 232 * curve.modulation[i]),
      );
      b.stroke();
    }
  });
  b.restore();
}
function updateMode() {
  const last = lens.surfaces.length,
    gap = lens.surfaces.at(-1).gap;
  const cfg = {
    design: [
      "仅发送设计需求。请说明系统用途、工作波段、目标指标和尺寸限制。",
      "",
    ],
    agent: [
      "随任务发送当前处方。可指定允许调整的参数、范围和各视场的像质要求。",
      "",
    ],
    optimize: [
      "面号从 1 开始。radius 为曲率半径，gap 为轴向间隔，conic 为圆锥系数。starts 是起点总数，seed 为随机种子。",
      {
        starts: 1,
        seed: 42,
        variables: [
          {
            surface: last,
            parameter: "gap",
            lower: Math.max(0.001, gap - 1),
            upper: gap + 1,
          },
        ],
      },
    ],
    tolerance: [
      "按独立正态分布扰动。请根据设计要求修改标准差和 RMS 上限。",
      {
        deviations: [{ surface: last, parameter: "gap", sigma: 0.02 }],
        limits: { max_rms_um: 90 },
        trials: 50,
        seed: 42,
      },
    ],
    illuminate: [
      "独立照明场景。光源与探测器同轴，圆形遮挡位于二者中间。",
      {
        power_w: 1,
        radius_mm: 10,
        distance_mm: 10,
        blocker_radius_mm: 1,
        rays: 65536,
      },
    ],
    ghosts: [
      "裸表面、无体吸收。轴上高斯光束的束腰位于首面前 25 mm，谱线从 0 开始编号。",
      { line: +$("line").value || 0, waist_mm: 2, power_w: 1, order: 2 },
    ],
    search: [
      "从本地处方库检索初始结构。选择结果可下载 OS Optics 原生项目。",
      { efl_mm: 50, limit: 5 },
    ],
    reference: [
      "对独立案例或处方库记录计算功率、鬼像或成像。首先计算 power 获取观测面名称。",
      { key: $("source").value, analysis: "power" },
    ],
  };
  const mode = $("mode").value,
    [desc, data] = cfg[mode];
  $("desc").textContent = desc;
  if (mode === "optimize" || mode === "tolerance")
    $("desc").textContent +=
      ' 可在 limits 中添加 "field_rms": [{"field_deg": 0, "max_rms_um": 20}]，限制指定视场的 RMS 半径。';
  $("sourceBlock").hidden = mode !== "reference";
  $("args").placeholder =
    mode === "design" ? "描述要设计的光学系统…" : "输入分析或优化要求…";
  $("args").value =
    typeof data === "string" ? data : JSON.stringify(data, null, 2);
}
function result(name, r) {
  const log = $("log");
  log.replaceChildren();
  candidate = r.improved === false ? null : r.candidate;
  $("candidate").hidden = !candidate;
  let s = "";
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
      "综合 RMS 半径（12 环复核）",
      fmt(r.before.rms_um) + " → " + fmt(r.after.rms_um) + " μm",
      r.improved ? "候选处方符合已设要求" : "未找到更好的合格方案，保留原处方",
      ...r.after.violations,
    ];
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
          line.wavelength_nm +
            " nm · 候选有效焦距 " +
            fmt(line.efl_mm, 4) +
            " mm",
        );
        line.fields.forEach((field, j) =>
          report.push(
            field.field_deg +
              "°　RMS " +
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
  if (name === "agent" || name === "design")
    s =
      r.answer +
      (candidate
        ? `\n\n候选处方 · ${candidate.name}（${candidate.surfaces.length} 个面）`
        : "") +
      "\n\n" +
      (r.actions.length
        ? "调用工具 " + r.actions.map((x) => x.name).join(" → ")
        : "本轮未调用计算工具。");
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
      " 条谱线分别计算。表中的「—」表示当前频率超出计算范围。";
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
async function guard(fn) {
  if (busy) return;
  busy = true;
  document.querySelector("main").inert = true;
  document.querySelector("header").inert = true;
  try {
    await fn();
  } catch (e) {
    status(e.message, true);
  } finally {
    busy = false;
    document.querySelector("main").inert = false;
    document.querySelector("header").inert = false;
  }
}
async function run(name = "analyze", args = {}) {
  const isAgent = name === "agent" || name === "design";
  if (isAgent && !args.trim()) throw Error("请先输入设计或分析要求。");
  // 新建任务只提交需求，编辑中的处方留到用户采用候选时再保存。
  if (name !== "design") lens = read();
  $("candidate").hidden = true;
  status("正在计算…");
  $("log").replaceChildren();
  $("download").disabled = true;
  if (name === "analyze") args = { frequency: +$("frequency").value };
  const body = isAgent ? { task: args } : { args };
  if (name !== "design") body.lens = lens;
  const r = await request(isAgent ? "agent" : "tool/" + name, body);
  if (name === "analyze") {
    lines = r.lines;
    $("line").replaceChildren(
      ...lines.map((v, i) => new Option(v.wavelength_nm + " nm", i)),
    );
    render();
  }
  record = { name, ...body, result: r };
  $("download").disabled = false;
  status("计算完成");
  result(name, r);
}
$("mode").onchange = $("source").onchange = updateMode;
$("line").onchange = render;
$("run").onclick = () => guard(() => run());
$("compare").onclick = () => guard(() => run("compare"));
$("focus").onclick = () =>
  guard(() => {
    const l = read(),
      n = l.surfaces.length,
      g = l.surfaces.at(-1).gap;
    return run("optimize", {
      variables: [
        {
          surface: n,
          parameter: "gap",
          lower: Math.max(g * 0.5, g - 1),
          upper: g + 1,
        },
      ],
    });
  });
$("launch").onclick = () =>
  guard(() => {
    const mode = $("mode").value,
      input = $("args").value;
    return run(
      mode,
      mode === "agent" || mode === "design" ? input : JSON.parse(input),
    );
  });
$("save").onclick = () =>
  guard(async () => {
    const l = await request("validate", read());
    download(l, l.name);
  });
$("download").onclick = () => download(record, record.name);
$("apply").onclick = () =>
  guard(async () => {
    lens = read();
    remember();
    lens = candidate;
    selected = 0;
    resetResults();
    editor();
    updateMode();
    await run();
  });
$("undo").onclick = () =>
  guard(async () => {
    lens = previous.pop();
    selected = 0;
    resetResults();
    editor();
    updateMode();
    await run();
  });
$("open").onclick = () => $("file").click();
$("file").onchange = () =>
  guard(async () => {
    const f = $("file").files[0];
    if (!f) return;
    $("file").value = "";
    const l = await request("validate", JSON.parse(await f.text()));
    lens = read();
    remember();
    lens = l;
    selected = 0;
    resetResults();
    editor();
    updateMode();
    await run();
  });
for (const id of ["add", "remove"])
  $(id).onclick = () =>
    guard(() => {
      lens = read();
      remember();
      if (id === "add")
        lens.surfaces.splice(++selected, 0, {
          radius: null,
          gap: 1,
          n: 1,
          clear: 5,
          conic: 0,
          stop: false,
        });
      else if (lens.surfaces.length > 2) {
        lens.surfaces.splice(selected, 1);
        selected = Math.max(0, selected - 1);
      }
      resetResults();
      editor();
      updateMode();
    });
for (const el of [$("rows"), $("epd"), $("waves"), $("fields"), $("frequency")])
  el.addEventListener("input", resetResults);
guard(async () => {
  const data = await request("start");
  lens = data.lens;
  $("model").textContent = data.model || "未配置模型";
  $("source").replaceChildren(...data.cases.map((key) => new Option(key, key)));
  editor();
  updateMode();
  await run();
});

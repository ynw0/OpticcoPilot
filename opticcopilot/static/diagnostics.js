"use strict";

// 横坐标取自引擎的采样点。缺光线的位置断开曲线。
function chart(title, x, series) {
  const box = document.createElement("figure");
  const heading = document.createElement("figcaption");
  heading.textContent = title;
  const canvas = document.createElement("canvas");
  canvas.width = 900;
  canvas.height = 365;
  box.append(heading, canvas);
  $("diagnostic").append(box);
  const ctx = canvas.getContext("2d");
  const values = series.flatMap((s) => s.y).filter(Number.isFinite);
  if (!values.length) {
    box.replaceChildren(heading, "没有有效采样点");
    return;
  }
  const lo = Math.min(0, ...values),
    hi = Math.max(0, ...values);
  const left = Math.min(...x),
    right = Math.max(...x);
  const X = (n) => 132 + (725 * (n - left)) / (right - left || 1);
  const Y = (n) => 305 - (275 * (n - lo)) / (hi - lo || 1);
  ctx.font = "21px Segoe UI, sans-serif";
  for (let i = 0; i <= 4; i++) {
    const value = lo + ((hi - lo) * i) / 4;
    const sample = left + ((right - left) * i) / 4;
    ctx.strokeStyle = "#dbe5ec";
    ctx.beginPath();
    ctx.moveTo(132, Y(value));
    ctx.lineTo(857, Y(value));
    ctx.moveTo(X(sample), 30);
    ctx.lineTo(X(sample), 305);
    ctx.stroke();
    ctx.fillStyle = "#526579";
    ctx.textAlign = "right";
    ctx.fillText(Number(value.toPrecision(4)), 120, Y(value) + 7);
    ctx.textAlign = "center";
    ctx.fillText(Number(sample.toPrecision(4)), X(sample), 341);
  }
  const legend = document.createElement("div");
  legend.className = "legend";
  series.forEach(({ y, name }, i) => {
    const label = document.createElement("span");
    label.style.color = palette(i);
    const missing = y.filter((v) => v == null).length;
    label.textContent =
      "● " + name + (missing ? " · 缺 " + missing + " 点" : "");
    legend.append(label);
    ctx.strokeStyle = palette(i);
    ctx.lineWidth = 3;
    ctx.beginPath();
    y.forEach((v, j) => {
      if (v == null) return;
      if (j && y[j - 1] != null) ctx.lineTo(X(x[j]), Y(v));
      else {
        ctx.moveTo(X(x[j]), Y(v));
        ctx.fillStyle = palette(i);
        ctx.fillRect(X(x[j]) - 2, Y(v) - 2, 4, 4);
      }
    });
    ctx.stroke();
  });
  box.append(legend);
}

function analysisTable(columns, rows) {
  const table = document.createElement("table");
  const header = table.createTHead().insertRow();
  for (const column of columns) {
    const th = document.createElement("th");
    th.textContent = column;
    header.append(th);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row) tr.insertCell().textContent = value;
  }
  $("diagnostic").append(table);
}

function drawDiagnostic(view, data) {
  const panel = $("diagnostic");
  panel.replaceChildren();
  if (view === "fans") {
    for (const [axis, title] of [
      ["tangential_um", "子午 ΔY / Py"],
      ["sagittal_um", "弧矢 ΔX / Px"],
    ]) {
      chart(
        title + " · 相对主光线 / μm",
        data.pupil,
        data.fans.map((f) => ({ name: f.field_deg + "°", y: f[axis] })),
      );
    }
  } else if (view === "longitudinal") {
    chart("纵向像差 · 相对像面的轴向偏移 mm / 归一化瞳高", data.zones, [
      { name: data.wavelength_nm + " nm", y: data.longitudinal_mm },
    ]);
  } else if (view === "field") {
    const c = data.curvature;
    chart("场曲 · 焦面偏移 mm / 半视场 °", c.field_deg, [
      { name: "子午", y: c.tangential_mm },
      { name: "弧矢", y: c.sagittal_mm },
    ]);
    const d = data.distortion;
    if (d.length) {
      chart(
        "畸变 · % / 半视场 °",
        d.map((v) => v.field_deg),
        [{ name: data.projection, y: d.map((v) => v.percent) }],
      );
      analysisTable(
        ["半视场 °", "主光线像高 mm", "参考像高 mm", "畸变 %"],
        d
          .filter((v) => lens.fields.includes(v.field_deg))
          .map((v) => [
            v.field_deg,
            fmt(v.chief_mm, 5),
            fmt(v.ideal_mm, 5),
            fmt(v.percent, 5),
          ]),
      );
    } else panel.append("畸变百分比需要离轴视场。");
  } else if (view === "ray") {
    analysisTable(
      ["面", "X mm", "Y mm", "Z mm", "L", "M", "N", "状态"],
      data.path.map((v) => [
        v.surface === "image" ? "像面" : v.surface,
        ...v.xyz_mm.map((n) => fmt(n, 5)),
        ...v.lmn.map((n) => fmt(n, 6)),
        v.passed ? "通过" : "中止",
      ]),
    );
  } else if (view === "opd") {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 520;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const amplitude = Math.max(...data.samples.map((pt) => Math.abs(pt[2])));
    const radius = 115 / $("rings").valueAsNumber;
    for (const [px, py, waves] of data.samples) {
      const ratio = amplitude === 0 ? 0 : waves / amplitude;
      ctx.fillStyle = `hsl(${125 - 115 * ratio} 78% 41%)`;
      ctx.beginPath();
      ctx.arc(260 + 200 * px, 260 - 200 * py, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    panel.append(
      canvas,
      "光程差 · 蓝至红 ±" +
        fmt(amplitude, 5) +
        " λ · RMS " +
        fmt(data.rms_waves, 5) +
        " λ · 峰谷值 " +
        fmt(data.pv_waves, 5) +
        " λ · 通光 " +
        data.arrived +
        "/" +
        data.launched,
    );
  } else if (view === "psf") {
    const canvas = document.createElement("canvas");
    [canvas.height, canvas.width] = data.shape;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(canvas.width, canvas.height);
    // 以峰值归一，用对数色阶显示低强度旁瓣。
    data.intensity.forEach((row, y) =>
      row.forEach((value, x) => {
        const t = Math.log10(1 + 9999 * value) / 4;
        image.data.set(
          [255 * t, 230 * t ** 2, 28 + 195 * Math.sqrt(t), 255],
          4 * ((canvas.height - y - 1) * canvas.width + x),
        );
      }),
    );
    ctx.putImageData(image, 0, 0);
    canvas.className = "psf";
    canvas.style.aspectRatio =
      (canvas.width * data.pixel_um[0]) / (canvas.height * data.pixel_um[1]);
    panel.append(
      canvas,
      "Strehl 比 " +
        fmt(data.strehl, 5) +
        " · 像素间距 " +
        data.pixel_um.map((n) => fmt(n, 4)).join(" × ") +
        " μm · 对数显示 0–1",
    );
  }
}

function analysisOptions() {
  const view = $("view").value;
  $("standard").hidden = view !== "quality";
  $("diagnostic").hidden = view === "quality";
  $("angle").hidden = !["ray", "psf", "opd"].includes(view);
  $("tiltLabel").hidden = view !== "opd";
  $("projection").hidden = view !== "field";
  $("rayX").hidden = $("rayY").hidden = view !== "ray";
}

async function showAnalysis() {
  analysisOptions();
  const view = $("view").value;
  if (view === "quality") return run();
  $("diagnostic").replaceChildren();
  const current = read();
  if (!lines.length) updateSelectors(current);
  const line = Number($("line").value);
  const angle = Number($("angle").value);
  const args = { line };
  let name = "aberrations";
  if (view === "ray") {
    name = "single_ray";
    Object.assign(args, {
      field_deg: angle,
      px: $("px").valueAsNumber,
      py: $("py").valueAsNumber,
    });
  } else if (view === "psf") {
    name = "diffraction";
    Object.assign(args, { field_deg: angle, grid: Number($("grid").value) });
  } else if (view === "opd") {
    name = "wavefront";
    Object.assign(args, {
      field_deg: angle,
      rings: $("rings").valueAsNumber,
      remove_tilt: $("removeTilt").checked,
    });
  } else args.projection = $("projection").value;
  status("正在追迹…");
  $("download").disabled = true;
  $("log").replaceChildren();
  const data = await request("tool/" + name, { lens: current, args });
  lens = current;
  drawDiagnostic(view, data);
  record = { name, lens, args, result: data };
  $("download").disabled = false;
  status(
    "Optiland · " +
      data.wavelength_nm +
      " nm · " +
      $("view").selectedOptions[0].text,
  );
}

function updateSelectors(current) {
  for (const [id, values, unit] of [
    ["line", current.wavelengths, " nm"],
    ["angle", current.fields, "°"],
  ]) {
    const previous = $(id).value;
    $(id).replaceChildren(
      ...values.map((v, i) => new Option(v + unit, id === "line" ? i : v)),
    );
    if ([...$(id).options].some((o) => o.value === previous))
      $(id).value = previous;
  }
}

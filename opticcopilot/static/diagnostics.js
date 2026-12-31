"use strict";

// 横坐标取自引擎的采样点。缺光线的位置断开曲线。
function chart(title, x, series, target = $("diagnostic"), cursor = null, style = {}) {
  const box = document.createElement("figure");
  const heading = document.createElement("figcaption");
  heading.textContent = title;
  const canvas = document.createElement("canvas");
  canvas.width = 900;
  canvas.height = 365;
  box.append(heading, canvas);
  target.append(box);
  const ctx = canvas.getContext("2d");
  const values = series.flatMap((s) => s.y).filter(Number.isFinite);
  if (!values.length) {
    box.replaceChildren(heading, "没有有效采样点");
    return;
  }
  // Step-by-step inspection needs the actual range even for tiny parameter changes.
  const anchor = cursor == null ? 0 : values[0];
  let lo = values.reduce((a,b)=>Math.min(a,b),anchor),
    hi = values.reduce((a,b)=>Math.max(a,b),anchor);
  if(style.scaleMax>0){
    if(hi>style.scaleMax)heading.textContent+=" · 部分数值超过纵轴上限";
    hi=style.scaleMax;
  }
  if (cursor != null && lo === hi) {
    const margin = Math.abs(lo) * .05 || 1;
    lo -= margin;
    hi += margin;
  }
  const left = x.reduce((a,b)=>Math.min(a,b)),
    right = x.reduce((a,b)=>Math.max(a,b));
  const X = (n) => 132 + (725 * (n - left)) / (right - left || 1);
  const Y = (n) => 305 - (275 * (n - lo)) / (hi - lo || 1);
  ctx.font = "21px Segoe UI, sans-serif";
  for (let i = 0; i <= 4; i++) {
    const value = lo + ((hi - lo) * i) / 4;
    const sample = left + ((right - left) * i) / 4;
    ctx.strokeStyle = "#d3e1eb";
    ctx.beginPath();
    ctx.moveTo(132, Y(value));
    ctx.lineTo(857, Y(value));
    ctx.moveTo(X(sample), 30);
    ctx.lineTo(X(sample), 305);
    ctx.stroke();
    ctx.fillStyle = "#466275";
    ctx.textAlign = "right";
    ctx.fillText(Number(value.toPrecision(cursor == null ? 4 : 8)), 120, Y(value) + 7, 117);
    ctx.textAlign = "center";
    ctx.fillText(Number(sample.toPrecision(4)), X(sample), 341);
  }
  const legend = document.createElement("div");
  legend.className = "legend";
  ctx.save();
  if(style.scaleMax>0){ctx.beginPath();ctx.rect(130,30,729,278);ctx.clip();}
  series.forEach(({ y, name, x: samples = x, dashed=false, color }, i) => {
    const ink=color??palette(i);
    const label = document.createElement("span");
    label.style.color = ink;
    const missing = y.filter((v) => v == null).length;
    label.textContent =
      (dashed?"┄ ":"● ") + name + (missing ? " · 缺 " + missing + " 点" : "");
    legend.append(label);
    ctx.strokeStyle = ink;
    ctx.setLineDash(dashed||style.dashed?[8,5]:[]);
    ctx.lineWidth = 3;
    ctx.beginPath();
    y.forEach((v, j) => {
      if (v == null) return;
      if (j && y[j - 1] != null) ctx.lineTo(X(samples[j]), Y(v));
      else {
        ctx.moveTo(X(samples[j]), Y(v));
        ctx.fillStyle = ink;
        ctx.fillRect(X(samples[j]) - 2, Y(v) - 2, 4, 4);
      }
    });
    ctx.stroke();
  });
  ctx.restore();
  if (cursor != null) {
    const px = X(x[cursor]), v = series[0].y[cursor];
    ctx.strokeStyle = "#b45309";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(px, 24);
    ctx.lineTo(px, 311);
    ctx.stroke();
    if (Number.isFinite(v)) {
      ctx.fillStyle = ctx.strokeStyle;
      ctx.beginPath();
      ctx.arc(px, Y(v), 6, 0, 2*Math.PI);
      ctx.fill();
    }
  }
  box.append(legend);
  registerCurve(canvas,x,series,132/900,857/900,left,right,style.axes);
}

function analysisTable(columns, rows, target=$("diagnostic")) {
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
  target.append(table);
}

function opdAxes(data) {
  return [
    [data.field_x?"Py（Px=0）":"子午 Py（Px=0）", data.sections?.tangential],
    [data.field_x?"Px（Py=0）":"弧矢 Px（Py=0）", data.sections?.sagittal],
  ];
}

const waveFieldColumns=["场号","视场 X","视场 Y","视场单位","Hx","Hy"];
function waveFieldValues(r){return [r.field_number,r.field_x,r.field_deg,r.field_unit??"°",r.hx,r.hy];}

function drawDiagnostic(view, data, args={}, display=null) {
  const panel = display?.target ?? $("diagnostic");
  renderDiagnostic(view,data,args,display,panel);
  if(["through_focus","fans","field","field_survey","opd"].includes(view)){
    const figures=panel.querySelectorAll(":scope > figure");
    if(figures.length>1){
      const grid=document.createElement("div");
      grid.className="analysisCharts";
      figures[0].before(grid);
      grid.append(...figures);
    }
  }
  const highlights=resultHighlights(view,data,display?.field??+$("angle").value);
  if(highlights.childElementCount)panel.prepend(highlights);
}
function renderDiagnostic(view,data,args,display,panel){
  const currentLens=display?.lens ?? lens;
  const fieldAngle=display?.field ?? +$("angle").value;
  const drawChart=(title,x,series,target=panel)=>chart(title,x,series,target);
  const drawTable=(columns,rows,target=panel)=>analysisTable(columns,rows,target);
  panel.replaceChildren();
  if (view === "standard_spot") return drawStandardSpot(data, panel);
  if (view === "spot_matrix") return drawSpotMatrix(data, panel);
  if (engineeringViews.has(view)) return drawEngineering(data,panel,display?.title,display??{});
  if(waveViews.has(view))return drawWaveOptics(panel,data,args);
  if(view==="zernike")return drawZernike(panel,data);
  if(view==="full_field")return drawFullField(panel,data);
  surveyPlots(view, data, args, panel);
  if (view === "energy") {
    const field = data.fields.find(f => f.field_deg === fieldAngle);
    drawChart("几何包围能量比例 / 质心半径 μm", field.energy.radius_um,
      [{name:opticalFieldLabel(field), y:field.energy.fraction}]);
    panel.append("R80 " + fmt(field.ee80_um) + " μm · 最大半径 " + fmt(field.geo_um) +
      " μm · 通光 " + field.arrived + " / " + field.launched);
    drawTable(["面", "面后介质", "折射率"],
      data.indices.map((n,i) => [i+1, currentLens.surfaces[i].n, fmt(n, 7)]));
  } else if (view === "fans") {
    for (const [axis, title] of [
      ["tangential_um", "子午 ΔY / Py"],
      ["sagittal_um", "弧矢 ΔX / Px"],
    ]) {
      drawChart(
        title + " · 相对主光线 / μm",
        data.pupil,
        data.fans.map((f) => ({ name: f.field_deg + "°", y: f[axis] })),
      );
    }
  } else if (view === "longitudinal") {
    drawChart("纵向像差 · 相对像面的轴向偏移 mm / 归一化瞳高", data.zones, [
      { name: data.wavelength_nm + " nm", y: data.longitudinal_mm },
    ]);
  } else if (view === "field") {
    const c = data.curvature;
    drawChart("场曲 · 焦面偏移 mm / 半视场 °", c.field_deg, [
      { name: "子午", y: c.tangential_mm },
      { name: "弧矢", y: c.sagittal_mm },
    ]);
    const d = data.distortion;
    if (d.length) {
      drawChart(
        "畸变 · % / 半视场 °",
        d.map((v) => v.field_deg),
        [{ name: data.projection, y: d.map((v) => v.percent) }],
      );
      drawTable(
        ["半视场 °", "主光线像高 mm", "参考像高 mm", "畸变 %"],
        d
          .filter((v) => currentLens.fields.includes(v.field_deg))
          .map((v) => [
            v.field_deg,
            fmt(v.chief_mm, 5),
            fmt(v.ideal_mm, 5),
            fmt(v.percent, 5),
          ]),
      );
    } else panel.append("畸变百分比需要离轴视场。");
  } else if (view === "ray") {
    const origin = data.opl_reference === "object_point" ? "物点" : "过全局原点且垂直入射光的波前";
    const triple = (arr, digits) => (Array.isArray(arr) ? arr.map((n) => fmt(n, digits)) : ["—", "—", "—"]);
    const surfLabel = (v) =>
      v.surface === "image"
        ? "像面"
        : v.surface_type === "coordinate_break"
          ? v.surface + " (坐标断点)"
          : v.surface_type === "mirror"
            ? v.surface + " (反射面)"
            : v.surface;
    const signLabel = (v) => (v.propagation_sign == null ? "—" : v.propagation_sign > 0 ? "+1" : "-1");
    panel.append(bar(rayConditions(data)+" · 光程起点为"+origin));
    panel.append("含全局/局部交点、法线与方向余弦；入射角相对法线，轴夹角相对 +Z 轴，光程带符号。");
    panel.append(bar(control("导出逐面光线 CSV",()=>{
      const stopped=data.path.find(v=>v.passed===false)?.surface;
      const {labels,values}=rayCsvConditions(data);
      saveTableCsv("逐面光线",[
        ...labels,"光程参考","中止面","面","面型",
        "全局 X mm","全局 Y mm","全局 Z mm","局部 X mm","局部 Y mm","局部 Z mm",
        "全局法线 Nx","全局法线 Ny","全局法线 Nz","局部法线 Nx","局部法线 Ny","局部法线 Nz",
        "全局入射 L","全局入射 M","全局入射 N","局部入射 L","局部入射 M","局部入射 N",
        "全局出射 L","全局出射 M","全局出射 N","局部出射 L","局部出射 M","局部出射 N",
        "入射角 °","入射轴夹角 °","面前 n","面后 n","传播方向",
        "分段光程 mm","累计光程 mm","相对强度","状态","错误原因","环曲面矢高残差 mm",
      ],data.path.map(v=>[
        ...values,data.opl_reference,stopped,v.surface,v.surface_type??"standard",
        ...[0,1,2].map(k=>v.xyz_mm?.[k]),...[0,1,2].map(k=>v.local_xyz_mm?.[k]),
        ...[0,1,2].map(k=>v.normal?.[k]),...[0,1,2].map(k=>v.local_normal?.[k]),
        ...[0,1,2].map(k=>v.incoming_lmn?.[k]),...[0,1,2].map(k=>v.local_incoming_lmn?.[k]),
        ...[0,1,2].map(k=>v.lmn?.[k]),...[0,1,2].map(k=>v.local_lmn?.[k]),
        v.incidence_deg,v.axis_angle_deg,v.index_before,v.index_after,v.propagation_sign,
        v.segment_opl_mm,v.opl_mm,v.intensity,v.passed===true?"通过":v.passed===false?"中止":"",
        v.error??(v.passed===false?"未提供中止原因":""),v.sag_residual_mm,
      ]));
    })));
    drawTable(
      ["面", "全局 X/Y/Z mm", "局部 X/Y/Z mm", "全局法线", "局部法线", "全局 L/M/N", "局部 L/M/N",
       "入射角 °", "面前 n", "面后 n", "传播", "分段光程 mm", "累计光程 mm", "状态"],
      data.path.map((v) => [
        surfLabel(v),
        triple(v.xyz_mm, 5).join(", "),
        triple(v.local_xyz_mm, 5).join(", "),
        triple(v.normal, 6).join(", "),
        triple(v.local_normal, 6).join(", "),
        triple(v.lmn, 6).join(", "),
        triple(v.local_lmn, 6).join(", "),
        fmt(v.incidence_deg, 6),
        fmt(v.index_before, 7),
        fmt(v.index_after, 7),
        signLabel(v),
        fmt(v.segment_opl_mm, 7),
        fmt(v.opl_mm, 7),
        v.passed ? "通过" : v.error??"中止",
      ]),
    );
    const residuals=data.path.filter(v=>Number.isFinite(v.sag_residual_mm));
    if(residuals.length)panel.append(bar("环曲面矢高残差（矢高 − 局部 Z）",
      ...residuals.map(v=>"S"+v.surface+"  "+v.sag_residual_mm.toExponential(3)+" mm")));
    if (Array.isArray(data.frames) && (data.coaxial === false || data.has_mirrors)) {
      drawTable(
        ["面", "类型", "全局原点 X/Y/Z mm", "局部 X 轴", "局部 Y 轴", "局部 Z 轴"],
        data.frames.map((fr) => {
          const isMir = typeof fr.surface === "number" && isMirrorSurface(currentLens.surfaces[fr.surface - 1]);
          return [
            fr.surface === "image" ? "像面" : fr.surface,
            fr.surface_type === "coordinate_break" ? "坐标断点" : fr.surface_type === "image" ? "像面" : fr.surface_type === "polynomial" ? (isMir ? "XY多项式镜" : "XY多项式") : fr.surface_type === "zernike" ? (isMir ? "Zernike镜" : "Zernike") : isMir ? "反射面" : "标准",
            triple(fr.origin_mm, 5).join(", "),
            triple(fr.axes?.x, 6).join(", "),
            triple(fr.axes?.y, 6).join(", "),
            triple(fr.axes?.z, 6).join(", "),
          ];
        }),
      );
    }
  } else if (view === "polarization_ray") {
    const s = data.summary;
    panel.append(bar(rayConditions(data)+(data.arrived?" · 到达像面":" · 光线中止")));
    if (s) {
      panel.append(bar(
        `总透射率 ${fmt(s.transmittance * 100, 3)}%`,
        `无偏振透射率 ${fmt(s.unpolarized_transmittance * 100, 3)}%`,
        `总二向衰减 ${fmt(s.total_diattenuation, 5)}`,
        `总相位延迟 ${fmt(s.total_retardance_deg, 3)}°`,
        `出射 DOP ${fmt(s.final_dop, 5)}`,
      ));
    }
    panel.append(bar(control("导出逐面偏振 CSV", () => {
      const {labels,values}=rayCsvConditions(data);
      saveTableCsv("逐面偏振追迹", [
        ...labels,"面","面型","膜系","入射角 °","|ts|","|tp|","φs °","φp °","Ts","Tp","二向衰减 D","相位延迟 δ °","S0","S1","S2","S3","DOP","累计透射率","状态",
      ], data.path.map(v => [
        ...values,v.surface, v.surface_type, v.coating, v.incidence_deg, v.ts_amp, v.tp_amp, v.ts_phase_deg, v.tp_phase_deg,
        v.Ts, v.Tp, v.diattenuation, v.retardance_deg,
        ...(v.stokes ?? [null, null, null, null]), v.dop, v.transmittance, v.passed ? "通过" : (v.error ?? "中止"),
      ]));
    })));
    drawTable(
      ["面", "膜系", "入射角 °", "|ts| / |tp|", "φs / φp °", "Ts / Tp", "二向衰减 D", "延迟 δ °", "Stokes (S0..S3)", "DOP", "累计 T"],
      data.path.map(v => [
        v.surface === "image" ? "像面" : v.surface,
        v.coating ?? "—",
        fmt(v.incidence_deg, 4),
        v.passed ? `${fmt(v.ts_amp, 4)} / ${fmt(v.tp_amp, 4)}` : "—",
        v.passed ? `${fmt(v.ts_phase_deg, 2)} / ${fmt(v.tp_phase_deg, 2)}` : "—",
        v.passed ? `${fmt(v.Ts, 5)} / ${fmt(v.Tp, 5)}` : "—",
        fmt(v.diattenuation, 5),
        fmt(v.retardance_deg, 3),
        v.stokes ? v.stokes.map(x => fmt(x, 4)).join(", ") : "—",
        fmt(v.dop, 4),
        v.passed ? fmt((v.transmittance ?? 0) * 100, 3) + "%" : (v.error ?? "中止"),
      ]),
    );
    if (s?.mueller_4x4) {
      panel.append(bar("系统累计 4×4 Mueller 矩阵"));
      drawTable(["", "M·0", "M·1", "M·2", "M·3"], s.mueller_4x4.map((row, idx) => ["M" + idx + "·", ...row.map(v => fmt(v, 6))]));
    }
  } else if (view === "polarization_pupil_map") {
    const s = data.summary || {};
    panel.append(bar(
      `${data.wavelength_nm} nm · ${data.field_deg}° · ${data.grid}×${data.grid} · 入射态 ${data.input_state}`,
      `有效瞳点 ${data.arrived}/${data.launched}`,
    ));
    panel.append(bar(
      `平均透射率 ${fmt((s.mean_transmittance ?? 0) * 100, 3)}%（${fmt((s.min_transmittance ?? 0) * 100, 2)}–${fmt((s.max_transmittance ?? 0) * 100, 2)}%）`,
      `无偏振均值 ${fmt((s.mean_unpolarized_transmittance ?? 0) * 100, 3)}%`,
      `最大二向衰减 ${fmt(s.max_diattenuation, 5)}`,
      `最大相位延迟 ${fmt(s.max_retardance_deg, 3)}°`,
    ));
    panel.append(bar(control("导出偏振光瞳图 CSV", () => {
      saveTableCsv("偏振光瞳图", [
        "Px","Py","T","T_unpol","Tx","Ty","二向衰减 D","相位延迟 δ °","DOP","方位角 ψ °","椭圆率角 χ °","旋向","S0","S1","S2","S3",
      ], (data.samples || []).map(v => [
        v.px, v.py, v.transmittance, v.unpolarized_transmittance, v.tx, v.ty,
        v.diattenuation, v.retardance_deg, v.dop, v.azimuth_deg, v.ellipticity_deg, v.handedness,
        ...(v.stokes ?? [null, null, null, null]),
      ]));
    })));
    const canvas = document.createElement("canvas");
    canvas.width = 520; canvas.height = 570;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const cx = 260, cy = 260, R = 200;
    ctx.strokeStyle = "#cbd5e1"; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy); ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R); ctx.stroke();
    const samples = data.samples || [];
    const tMin = s.min_transmittance ?? 0, tMax = s.max_transmittance ?? 1;
    const tSpan = Math.max(1e-6, tMax - tMin);
    const cellR = Math.min(18, (R / Math.max(3, data.grid - 1)) * 0.85);
    const tColor = t => {
      const r = Math.max(0, Math.min(1, (t - tMin) / tSpan));
      return `hsl(${210 - 155 * r} 78% 40%)`;
    };
    for (const pt of samples) {
      const x = cx + R * pt.px, y = cy - R * pt.py;
      ctx.strokeStyle = tColor(pt.transmittance);
      ctx.fillStyle = tColor(pt.transmittance);
      ctx.lineWidth = 1.8;
      if (pt.semi_major <= 1e-6) {
        ctx.beginPath(); ctx.arc(x, y, 2.5, 0, Math.PI * 2); ctx.fill();
      } else {
        const a = Math.max(2.5, cellR * pt.semi_major);
        const b = cellR * pt.semi_minor;
        const ang = -(pt.azimuth_deg || 0) * Math.PI / 180;
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(ang);
        ctx.beginPath();
        if (b < 0.8) {
          ctx.moveTo(-a, 0); ctx.lineTo(a, 0);
        } else {
          ctx.ellipse(0, 0, a, b, 0, 0, Math.PI * 2);
        }
        ctx.stroke();
        ctx.restore();
      }
    }
    const barGrad = ctx.createLinearGradient(60, 0, 460, 0);
    for (let i = 0; i <= 40; i++) barGrad.addColorStop(i / 40, tColor(tMin + tSpan * i / 40));
    ctx.fillStyle = barGrad; ctx.fillRect(60, 520, 400, 10);
    ctx.font = "14px sans-serif"; ctx.fillStyle = "#254762"; ctx.textAlign = "center";
    ctx.fillText(fmt(tMin * 100, 2) + "%", 60, 550);
    ctx.fillText("透射率 T", 260, 550);
    ctx.fillText(fmt(tMax * 100, 2) + "%", 460, 550);
    const fig = document.createElement("figure");
    fig.append(reportElement("figcaption", `偏振光瞳图 · ${data.wavelength_nm} nm · ${data.field_deg}° · 入射态 ${data.input_state}`), canvas);
    panel.append(fig);
  } else if (view === "polarization_transmission") {
    const curves = data.curves || [];
    panel.append(bar(
      `偏振透过率 · 扫描轴 ${data.axis_label}${data.field_deg != null ? " · " + data.field_deg + "°" : ""} · ${data.points} 点`,
      data.rings ? `光瞳平均 ${data.rings} 环` : "",
      `入射态 ${data.input_state}`,
    ));
    panel.append(bar(control("导出偏振透过率 CSV", () => {
      const out = [];
      for (const c of curves) {
        for (const r of c.rows || []) {
          out.push([c.wavelength_nm, r.coord, r.unpolarized, r.tx, r.ty, r.input, r.diattenuation, r.retardance_deg, r.arrived, r.launched]);
        }
      }
      saveTableCsv("偏振透过率曲线", [
        "波长 nm", data.axis_label + (data.axis_unit ? " " + data.axis_unit : ""), "T_unpol", "Tx", "Ty", "T_input", "二向衰减 D", "相位延迟 δ °", "到达光线", "发射光线",
      ], out);
    })));
    const canvas = document.createElement("canvas");
    canvas.width = 640; canvas.height = 360;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const pad = { l: 64, r: 24, t: 28, b: 48 };
    const W = canvas.width - pad.l - pad.r, H = canvas.height - pad.t - pad.b;
    const allX = curves.flatMap(c => (c.rows || []).map(r => r.coord)).filter(Number.isFinite);
    const allY = curves.flatMap(c => (c.rows || []).flatMap(r => [r.unpolarized, r.tx, r.ty])).filter(v => v != null && Number.isFinite(v));
    const xMin = Math.min(...allX, 0), xMax = Math.max(...allX, 1);
    const yMinRaw = allY.length ? Math.min(...allY) : 0, yMaxRaw = allY.length ? Math.max(...allY) : 1;
    const yPad = Math.max(0.01, (yMaxRaw - yMinRaw) * 0.12);
    const yMin = Math.max(0, yMinRaw - yPad), yMax = Math.min(1.02, yMaxRaw + yPad);
    const sx = x => pad.l + ((xMax > xMin ? (x - xMin) / (xMax - xMin) : 0.5) * W);
    const sy = y => pad.t + H - ((yMax > yMin ? (y - yMin) / (yMax - yMin) : 0.5) * H);
    ctx.strokeStyle = "#e2e8f0"; ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const yv = yMin + (yMax - yMin) * i / 4, yp = sy(yv);
      ctx.beginPath(); ctx.moveTo(pad.l, yp); ctx.lineTo(pad.l + W, yp); ctx.stroke();
      ctx.fillStyle = "#475569"; ctx.font = "12px sans-serif"; ctx.textAlign = "right";
      ctx.fillText(fmt(yv * 100, 1) + "%", pad.l - 8, yp + 4);
    }
    ctx.strokeStyle = "#64748b"; ctx.strokeRect(pad.l, pad.t, W, H);
    const palette = ["#2563eb", "#16a34a", "#dc2626", "#9333ea", "#ea580c", "#0891b2"];
    curves.forEach((c, idx) => {
      const col = palette[idx % palette.length];
      for (const [key, dash, lw] of [["unpolarized", [], 2.2], ["tx", [6, 3], 1.4], ["ty", [2, 3], 1.4]]) {
        ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash);
        ctx.beginPath();
        let started = false;
        for (const r of c.rows || []) {
          if (r[key] == null) { started = false; continue; }
          const px = sx(r.coord), py = sy(r[key]);
          if (!started) { ctx.moveTo(px, py); started = true; } else { ctx.lineTo(px, py); }
        }
        ctx.stroke();
      }
      ctx.setLineDash([]);
    });
    ctx.fillStyle = "#334155"; ctx.font = "12px sans-serif"; ctx.textAlign = "center";
    ctx.fillText(`${data.axis_label}${data.axis_unit ? " (" + data.axis_unit + ")" : ""}  [${fmt(xMin, 2)} .. ${fmt(xMax, 2)}]`, pad.l + W / 2, canvas.height - 14);
    ctx.fillText("实线 = 无偏振 T · 虚线 = X 偏振 Tx · 点线 = Y 偏振 Ty", pad.l + W / 2, 16);
    const fig = document.createElement("figure");
    fig.append(reportElement("figcaption", "偏振透过率曲线（实线无偏振 / 虚线 Tx / 点线 Ty）"), canvas);
    panel.append(fig);
    drawTable(
      ["波长 nm", "最低无偏振 T", "最高无偏振 T", "最低 Tx", "最低 Ty", "最大偏振分裂 |Tx−Ty|"],
      curves.map(c => {
        const sm = c.summary || {};
        return [
          fmt(c.wavelength_nm, 2),
          sm.min_unpolarized == null ? "—" : fmt(sm.min_unpolarized * 100, 3) + "%",
          sm.max_unpolarized == null ? "—" : fmt(sm.max_unpolarized * 100, 3) + "%",
          sm.min_tx == null ? "—" : fmt(sm.min_tx * 100, 3) + "%",
          sm.min_ty == null ? "—" : fmt(sm.min_ty * 100, 3) + "%",
          sm.max_polarization_split == null ? "—" : fmt(sm.max_polarization_split * 100, 4) + "%",
        ];
      }),
    );
  } else if (view === "image_simulation") {
    const s = data.summary || {}, d = data.distance_simulation;
    const targetNames = {
      usaf_bars:"USAF 分辨率条纹",grid:"棋盘格畸变靶",slanted_edge:"斜边 SFR 靶",
      siemens_star:"西门子星标",color_checker:"24 色标准色卡",dot_array:"点阵标定板",
      resolution_chart:"ISO 12233 综合分辨率卡",scene_person:"真实场景 · 人物",
      scene_car:"真实场景 · 车辆",scene_drone:"真实场景 · 无人机",scene_aircraft:"真实场景 · 飞机",
      scene_landscape:"真实场景 · 景色",scene_forest:"真实场景 · 森林",scene_crowd:"真实场景 · 人群",
      scene_armored_vehicle:"真实场景 · 装甲车",scene_night_street:"真实场景 · 夜景街灯",scene_ship:"真实场景 · 海面船只",scene_ground_person:"真实场景 · 地面行人",scene_forest_person:"真实场景 · 树林里的人",scene_camo_person:"真实场景 · 林间迷彩服",scene_road_traffic:"真实场景 · 道路车与人",scene_harbor_boats:"真实场景 · 港口车船人",custom:"自定义图片",
    };
    panel.append(bar(
      `${targetNames[data.target] || data.target} · ${data.color ? "彩色 RGB" : "单色"}（${(data.wavelengths_nm || []).map(w => fmt(w, 1)).join(" / ")} nm）`,
      `像面 ${fmt(data.sensor_width_mm, 3)}×${fmt(data.sensor_height_mm, 3)} mm · 像元 ${fmt(data.pixel_pitch_um, 2)} μm`,
    ));
    if (d) {
      const distItems = [
        `物距 ${fmt(d.object_distance_m, 2)} m（${d.refocus_for_distance ? "已自动对焦，补偿 " + fmt(d.refocus_shift_mm, 4) + " mm" : "保持原对焦"}）`,
        `视场宽 ${fmt(d.fov_width_m, 2)} m · GSD ${fmt(d.gsd_mm, 2)} mm/px`,
      ];
      if (d.target_size_m != null) {
        const szTag = d.target_size_is_default ? "默认" : "手动";
        const fillTxt = d.fill_ratio != null ? `占视场 ${fmt(d.fill_ratio * 100, 1)}%` : "";
        distItems.push(`目标宽 ${fmt(d.target_size_m, 2)} m（${szTag}）· ${fillTxt} · ${fmt(d.pixels_on_target, 1)} px · ${d.johnson_level || ""}`);
      }
      panel.append(bar(...distItems));
    }
    const il = data.illumination_simulation;
    if (il) {
      const luxTxt = il.scene_lux < 0.01 ? il.scene_lux.toExponential(1) : fmt(il.scene_lux, 4);
      panel.append(bar(
        `照度 ${luxTxt} lux · F/${fmt(il.working_fno, 2)} · 曝光 ${fmt(il.exposure_ms, 1)} ms · QE ${fmt(il.quantum_efficiency * 100, 0)}%`,
        `平均信号 ${fmt(il.mean_signal_e, 1)} e⁻ · 读噪 ${fmt(il.read_noise_e, 1)} e⁻ · SNR ${fmt(il.mean_snr_db, 1)} dB`,
        il.auto_gain ? `AGC 增益 ${fmt(il.gain_applied, 1)}×` : "固定增益 1×",
      ));
    }
    panel.append(bar(
      `最大畸变 ${fmt(s.max_distortion_pct, 3)}%`,
      `最大场相对照度 ${fmt(s.corner_illumination_pct, 2)}%`,
      `中心/边缘 Strehl ${fmt(s.center_strehl, 3)} / ${fmt(s.edge_strehl, 3)}`,
      `对比度保持 ${fmt(s.contrast_retention==null?null:s.contrast_retention*100, 1)}%`,
    ));
    const win = panel.closest(".window");
    const stageHost = document.createElement("div");
    let stageBtn = null;
    if (typeof createStage3DState === "function" && typeof mountDirectorStage3D === "function") {
      if (win && !win._stage3dState) {
        win._stage3dState = createStage3DState({
          fovDeg: data.max_field_deg || 14,
          illumination: il?.preset || "daylight",
          open: false,
        });
      }
      const st = win?._stage3dState || createStage3DState({ fovDeg: data.max_field_deg || 14, illumination: il?.preset || "daylight" });
      st.fovDeg = data.max_field_deg || st.fovDeg;
      const mountOrHide = () => {
        stageHost.replaceChildren();
        if (stageBtn) stageBtn.textContent = st.open ? "收起 3D 白模导演台" : "打开 3D 白模导演台";
        if (!st.open) return;
        mountDirectorStage3D(stageHost, st, {
          onRenderToOptics: ({ pngB64, objectDistanceM, illumination }) => {
            const state = win?.independentAnalysis;
            if (!state) return;
            if (state.fields.target) state.fields.target.value = "custom";
            if (state.fields.source_image_b64) state.fields.source_image_b64.dataset.b64 = pngB64;
            if (state.fields.preprojected_fov) state.fields.preprojected_fov.checked = true;
            if (state.fields.object_distance_m) state.fields.object_distance_m.value = String(objectDistanceM);
            if (state.fields.illumination_preset && illumination) state.fields.illumination_preset.value = illumination;
            state.sync?.();
            updateIndependentAnalysis(win);
          },
        });
      };
      stageBtn = control(st.open ? "收起 3D 白模导演台" : "打开 3D 白模导演台", () => {
        st.open = !st.open;
        mountOrHide();
      });
      panel.append(bar(stageBtn, control("下载模拟像面 PNG", () => {
        const a = document.createElement("a");
        a.href = data.simulated_png_b64;
        a.download = "image_simulation.png";
        a.click();
      })));
      panel.append(stageHost);
      mountOrHide();
    } else {
      panel.append(bar(control("下载模拟像面 PNG", () => {
        const a = document.createElement("a");
        a.href = data.simulated_png_b64;
        a.download = "image_simulation.png";
        a.click();
      })));
    }
    // 物空间几何与环境示意图（直观呈现物距、目标物理尺寸、视场锥与当前照明氛围）
    {
      const lux = il ? il.scene_lux : 10000;
      const isNight = lux <= 2.0, isTwilight = lux > 2.0 && lux < 500;
      const skyTop = isNight ? "#0b1426" : isTwilight ? "#28365c" : "#cfe6fb";
      const skyBot = isNight ? "#1c2b45" : isTwilight ? "#8f6a60" : "#eef6fd";
      const gndCol = isNight ? "#131b24" : isTwilight ? "#373332" : "#dce5d8";
      const textCol = isNight ? "#dbeafe" : isTwilight ? "#f8fafc" : "#15324e";
      const subCol = isNight ? "#93c5fd" : isTwilight ? "#e2e8f0" : "#4a6785";
      const coneFill = isNight ? "rgba(125,211,252,0.14)" : "rgba(59,130,246,0.12)";
      const coneStroke = isNight ? "#60a5fa" : "#2563eb";
      const W = 680, H = 136, lensX = 68, cy = 70;
      const maxX = W - 46;
      const distM = d ? d.object_distance_m : null;
      // 对数映射物距 0.5m ~ 2000m 到空间轴位置
      const tPos = distM == null ? 0.92 : Math.max(0.14, Math.min(0.92, (Math.log10(Math.max(0.5, distM)) - Math.log10(0.5)) / (Math.log10(2000) - Math.log10(0.5))));
      const targetX = Math.round(lensX + 36 + tPos * (maxX - lensX - 52));
      const halfConeEnd = 46;
      const frac = (targetX - lensX) / (maxX - lensX);
      const coneHalfAtTarget = Math.max(10, halfConeEnd * frac);
      const fillRatio = d && d.fill_ratio != null ? d.fill_ratio : 1.0;
      const targetHalfH = Math.max(4, Math.min(coneHalfAtTarget * 1.35, coneHalfAtTarget * fillRatio));
      const gid = "spSky_" + Math.random().toString(36).slice(2, 7);
      const stars = isNight ? [
        [150,18],[215,28],[290,14],[370,24],[455,16],[530,30],[605,19],[410,36],[260,40]
      ].map(([sx,sy]) => `<circle cx="${sx}" cy="${sy}" r="1.2" fill="#e0f2fe" opacity="0.8"/>`).join("") : "";
      const distLabel = distM == null ? "物距 ∞（铺满视场）" : `物距 ${fmt(distM, 2)} m`;
      const sizeLabel = d && d.target_size_m != null
        ? `目标 ${fmt(d.target_size_m, 2)} m / 视场 ${fmt(d.fov_width_m, 2)} m`
        : `全视场 ±${fmt(data.max_field_deg, 1)}°（填目标物距即按真实尺寸缩放）`;
      const luxLabel = il ? `环境 ${(il.scene_lux < 0.01 ? il.scene_lux.toExponential(1) : fmt(il.scene_lux, 3))} lux` : "日光环境";

      const spaceBox = document.createElement("div");
      spaceBox.style.cssText = "margin:6px 0 10px;border:1px solid #cbd5e1;border-radius:8px;overflow:hidden;background:#f8fafc;";
      spaceBox.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="display:block;width:100%;max-width:720px;height:auto;">
        <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${skyTop}"/><stop offset="100%" stop-color="${skyBot}"/></linearGradient></defs>
        <rect x="0" y="0" width="${W}" height="${cy + 18}" fill="url(#${gid})"/>
        <rect x="0" y="${cy + 18}" width="${W}" height="${H - cy - 18}" fill="${gndCol}"/>
        ${stars}
        <polygon points="${lensX},${cy} ${maxX},${cy - halfConeEnd} ${maxX},${cy + halfConeEnd}" fill="${coneFill}" stroke="${coneStroke}" stroke-width="1" stroke-dasharray="4 3"/>
        <line x1="${lensX}" y1="${cy}" x2="${maxX}" y2="${cy}" stroke="${subCol}" stroke-width="1" stroke-dasharray="3 3" opacity="0.7"/>
        <rect x="${lensX - 26}" y="${cy - 16}" width="26" height="32" rx="4" fill="#1e3a5f" stroke="#93c5fd" stroke-width="1.2"/>
        <ellipse cx="${lensX}" cy="${cy}" rx="5" ry="15" fill="#60a5fa" opacity="0.85"/>
        <text x="${lensX - 13}" y="${cy + 30}" text-anchor="middle" fill="${textCol}" font-size="11" font-weight="600">光学系统</text>
        <line x1="${lensX + 6}" y1="${H - 14}" x2="${targetX - 4}" y2="${H - 14}" stroke="${subCol}" stroke-width="1.2"/>
        <text x="${Math.round((lensX + targetX) / 2)}" y="${H - 18}" text-anchor="middle" fill="${textCol}" font-size="11" font-weight="600">${distLabel}</text>
        <rect x="${targetX - 4}" y="${(cy - targetHalfH).toFixed(1)}" width="8" height="${(targetHalfH * 2).toFixed(1)}" rx="2" fill="#f59e0b" stroke="#92400e" stroke-width="1.2"/>
        <text x="${Math.min(W - 8, targetX + 10)}" y="${Math.max(16, cy - targetHalfH - 4)}" text-anchor="${targetX > W - 180 ? "end" : "start"}" fill="${textCol}" font-size="11" font-weight="600">${targetNames[data.target] || data.target}</text>
        <text x="${W - 12}" y="18" text-anchor="end" fill="${textCol}" font-size="11" font-weight="600">${luxLabel}</text>
        <text x="${W - 12}" y="34" text-anchor="end" fill="${subCol}" font-size="10.5">${sizeLabel}</text>
      </svg>`;
      panel.append(spaceBox);
    }
    const gridWrap = document.createElement("div");
    gridWrap.style.cssText = "display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin:8px 0;";
    for (const [title, srcUrl] of [["理想物面靶标", data.source_png_b64], ["光学模拟像面（畸变 + 照度 + 空变 PSF）", data.simulated_png_b64]]) {
      const fig = document.createElement("figure");
      const img = document.createElement("img");
      img.src = srcUrl;
      img.alt = title;
      img.style.cssText = "width:100%;max-width:340px;border:1px solid #cbd5e1;border-radius:4px;image-rendering:auto;";
      fig.append(reportElement("figcaption", title), img);
      gridWrap.append(fig);
    }
    panel.append(gridWrap);
    if (Array.isArray(data.psf_zones) && data.psf_zones.length) {
      drawTable(
        ["视场 °", "相对视场", "Strehl", "PSF X 半高宽 μm", "畸变 %", "相对照度 %"],
        data.psf_zones.map(z => [
          fmt(z.field_deg, 2), fmt(z.relative_field, 2), fmt(z.strehl, 4),
          fmt(z.fwhm_um, 2), fmt(z.distortion_pct, 3), fmt(z.relative_illumination_pct, 2),
        ]),
      );
    }
  } else if (view === "fiber_coupling") {
    const s = data.summary || {};
    panel.append(bar(
      `${data.wavelength_nm} nm · ${opticalFieldLabel(data)} · F/${fmt(data.working_fno, 2)} · MFD ${fmt(data.mfd_um, 3)} μm（NA ${fmt(data.fiber_na, 4)}）`,
      `Strehl ${fmt(data.strehl, 4)}`,
    ));
    panel.append(bar(
      `接收耦合效率 ${fmt((s.receiver_efficiency ?? 0) * 100, 2)}%`,
      `系统总效率 ${fmt((s.system_efficiency ?? 0) * 100, 2)}%`,
      `插入损耗 ${s.insertion_loss_db == null ? "—" : fmt(s.insertion_loss_db, 3) + " dB"}`,
      `1 dB 半宽 · Δx / Δy ${fmt(s.tolerance_1db_decenter_x_um, 2)} / ${fmt(s.tolerance_1db_decenter_y_um, 2)} μm · θx / θy ${fmt(s.tolerance_1db_tilt_x_deg, 2)} / ${fmt(s.tolerance_1db_tilt_y_deg, 2)}° · Δz ${fmt(s.tolerance_1db_defocus_um, 2)} μm`,
    ));
    panel.append(bar(control("导出失调扫描 CSV", () => {
      const out = [];
      for (const [axis, unit] of [["decenter_x_um", "μm"], ["decenter_y_um", "μm"], ["tilt_x_deg", "°"], ["tilt_y_deg", "°"], ["defocus_um", "μm"]]) {
        for (const pt of (data.scans?.[axis] || [])) {
          out.push([axis, unit, pt.offset, pt.receiver_efficiency, pt.system_efficiency]);
        }
      }
      saveTableCsv("单模光纤耦合失调扫描", ["扫描轴", "单位", "偏移量", "接收效率", "系统效率"], out);
    })));
    const canvas = document.createElement("canvas");
    canvas.width = 720; canvas.height = 250;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const panels = [
      { title: "横向偏心 Δx / Δy (μm)", curves: [
        { pts: data.scans?.decenter_x_um || [], color: "#2563eb", dash: [] },
        { pts: data.scans?.decenter_y_um || [], color: "#16a34a", dash: [5, 3] },
      ]},
      { title: "角度倾斜 θx / θy (°)", curves: [{ pts: data.scans?.tilt_x_deg || [], color: "#dc2626", dash: [] }, {pts:data.scans?.tilt_y_deg||[],color:"#16a34a",dash:[5,3]}] },
      { title: "轴向离焦 Δz (μm)", curves: [{ pts: data.scans?.defocus_um || [], color: "#9333ea", dash: [] }] },
    ];
    panels.forEach((cfg, idx) => {
      const ox = idx * 240, padL = 42, padR = 14, padT = 28, padB = 34;
      const W = 240 - padL - padR, H = 250 - padT - padB;
      const xs = cfg.curves.flatMap(c => c.pts.map(p => p.offset));
      const xMin = xs.length ? Math.min(...xs) : -1, xMax = xs.length ? Math.max(...xs) : 1;
      const sx = x => ox + padL + ((xMax > xMin ? (x - xMin) / (xMax - xMin) : 0.5) * W);
      const sy = y => padT + H - Math.max(0, Math.min(1, y)) * H;
      ctx.strokeStyle = "#e2e8f0"; ctx.lineWidth = 1;
      for (const yv of [0, 0.25, 0.5, 0.75, 1]) {
        const yp = sy(yv);
        ctx.beginPath(); ctx.moveTo(ox + padL, yp); ctx.lineTo(ox + padL + W, yp); ctx.stroke();
        if (idx === 0) {
          ctx.fillStyle = "#475569"; ctx.font = "11px sans-serif"; ctx.textAlign = "right";
          ctx.fillText(Math.round(yv * 100) + "%", ox + padL - 5, yp + 4);
        }
      }
      ctx.strokeStyle = "#64748b"; ctx.strokeRect(ox + padL, padT, W, H);
      for (const c of cfg.curves) {
        ctx.strokeStyle = c.color; ctx.lineWidth = 2; ctx.setLineDash(c.dash);
        ctx.beginPath();
        c.pts.forEach((p, i) => {
          const px = sx(p.offset), py = sy(p.system_efficiency);
          if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        });
        ctx.stroke();
      }
      ctx.setLineDash([]);
      ctx.fillStyle = "#1e293b"; ctx.font = "12px sans-serif"; ctx.textAlign = "center";
      ctx.fillText(cfg.title, ox + padL + W / 2, 16);
      ctx.fillStyle = "#475569"; ctx.font = "11px sans-serif";
      ctx.fillText(`${fmt(xMin, 1)} .. ${fmt(xMax, 1)}`, ox + padL + W / 2, 240);
    });
    const fig = document.createElement("figure");
    fig.append(reportElement("figcaption", "单模光纤失调灵敏度曲线（系统耦合效率）"), canvas);
    panel.append(fig);
  } else if (view === "element_drawing") {
    const g = data.geometry || {};
    panel.append(bar(
      `元件 #${data.element}/${data.total_elements}（面 ${data.surfaces?.join("–")}）· ${data.is_cemented ? "胶合件" : "单片"} · ${data.iso10110?.label ?? data.grade}`,
      `Ø ${fmt(g.diameter_mm, 3)} mm · CT ${fmt(g.center_thickness_mm, 3)} mm · ET ${fmt(g.edge_thickness_mm, 3)} mm`,
    ));
    const dlBar = bar(
      control("下载工程图 SVG", () => {
        const blob = new Blob([data.svg || ""], { type: "image/svg+xml;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a"); a.href = url; a.download = `element_${data.element}_iso10110.svg`; a.click();
        URL.revokeObjectURL(url);
      }),
    );
    if (data.pdf_b64) {
      dlBar.append(control("下载工程图 PDF", () => {
        const a = document.createElement("a");
        a.href = "data:application/pdf;base64," + data.pdf_b64;
        a.download = `element_${data.element}_iso10110.pdf`;
        a.click();
      }));
    }
    panel.append(dlBar);
    const wrap = document.createElement("div");
    wrap.style.cssText = "border:1px solid #cbd5e1;border-radius:4px;overflow:auto;background:#fff;padding:6px;margin:8px 0;";
    wrap.innerHTML = data.svg || "";
    const svgEl = wrap.querySelector("svg");
    if (svgEl) { svgEl.style.width = "100%"; svgEl.style.height = "auto"; svgEl.style.maxWidth = "842px"; }
    panel.append(wrap);
  } else if (view === "sag_table") {
    const tables = data.tables || [];
    panel.append(bar(
      `矢高表 · ${data.lens_name} · 共 ${data.surface_count} 个光学面 · ${data.use_mechanical ? "至机械半直径" : "至净半口径"}`,
      control("下载全部矢高表 CSV", () => {
        const blob = new Blob(["﻿" + (data.csv || "")], { type: "text/csv;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a"); a.href = url; a.download = "sag_table.csv"; a.click();
        URL.revokeObjectURL(url);
      }),
    ));
    drawTable(
      ["面", "面型", "曲率半径 mm", "圆锥常数 k", "最大半径 mm", "边缘矢高 mm", "最佳拟合球面 R_BFS mm", "最大非球面偏离 μm"],
      tables.map(t => [
        "S" + t.surface, t.surface_type, t.radius_mm == null ? "∞" : fmt(t.radius_mm, 4),
        fmt(t.conic, 4), fmt(t.r_max_mm, 4), fmt(t.sag_at_edge_mm, 6),
        t.best_fit_sphere_mm == null ? "∞" : fmt(t.best_fit_sphere_mm, 4), fmt(t.max_asphere_departure_um, 4),
      ]),
    );
    if (tables.length) {
      const first = tables[0];
      panel.append(bar(`S${first.surface} 详细矢高点列（前 ${first.rows.length} 点）`));
      drawTable(
        ["径向高度 r (mm)", "矢高 sag (mm)", "BFS 矢高 (mm)", "非球面偏离 (μm)", "局部斜率 (°)"],
        first.rows.map(r => [fmt(r.r_mm, 4), fmt(r.sag_mm, 6), fmt(r.bfs_sag_mm, 6), fmt(r.asphere_departure_um, 4), fmt(r.slope_deg, 4)]),
      );
    }
  } else if (view === "export_dxf") {
    const b = data.bounds_mm || {};
    panel.append(bar(
      `2D DXF 轮廓 · ${data.scope === "system" ? "全系统" : "单片元件"} · ${data.element_count} 个元件 · ${data.entity_count} 个 CAD 图元`,
      `Z [${fmt(b.z_min, 2)}, ${fmt(b.z_max, 2)}] mm · Y [${fmt(b.y_min, 2)}, ${fmt(b.y_max, 2)}] mm`,
    ));
    panel.append(bar(control("下载 " + (data.filename || "profile.dxf"), () => {
      const blob = new Blob([data.dxf_text || ""], { type: "application/dxf;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = data.filename || "profile.dxf"; a.click();
      URL.revokeObjectURL(url);
    })));
    panel.append(bar("包含图层：" + (data.layers || []).join(" · ")));
  } else if (view === "opd") {
    if(data.samples?.length){
      const canvas = document.createElement("canvas");
      canvas.width = 520;canvas.height = 570;
      canvas.className = "psf";
      const ctx = canvas.getContext("2d");
      const amplitude = Math.max(...data.samples.map((pt) => Math.abs(pt[2])));
      const color=ratio=>`hsl(${125 - 115 * ratio} 78% 41%)`;
      const hslToRgb=(h,s,l)=>{
        const c=(1-Math.abs(2*l-1))*s,x=c*(1-Math.abs(((h/60)%2+2)%2-1)),m=l-c/2;
        let r=0,g=0,b=0;
        const hh=((h%360)+360)%360;
        if(hh<60){r=c;g=x;}else if(hh<120){r=x;g=c;}else if(hh<180){g=c;b=x;}
        else if(hh<240){g=x;b=c;}else if(hh<300){r=x;b=c;}else{r=c;b=x;}
        return [Math.round((r+m)*255),Math.round((g+m)*255),Math.round((b+m)*255)];
      };
      const N=160,rings=Math.max(data.rings||8,4),maxR=2.35/rings,maxR2=maxR*maxR;
      const cell=Math.max(maxR,0.12),bins=Math.max(4,Math.ceil(2/cell));
      const grid=Array.from({length:bins*bins},()=>[]);
      for(const pt of data.samples){
        const bx=Math.max(0,Math.min(bins-1,Math.floor((pt[0]+1)/cell)));
        const by=Math.max(0,Math.min(bins-1,Math.floor((pt[1]+1)/cell)));
        grid[by*bins+bx].push(pt);
      }
      const off=document.createElement("canvas");
      off.width=N;off.height=N;
      const octx=off.getContext("2d");
      const img=octx.createImageData(N,N);
      for(let row=0;row<N;row++){
        const py=1-2*(row+0.5)/N;
        const by=Math.max(0,Math.min(bins-1,Math.floor((py+1)/cell)));
        for(let col=0;col<N;col++){
          const px=2*(col+0.5)/N-1;
          if(px*px+py*py>1.005)continue;
          const bx=Math.max(0,Math.min(bins-1,Math.floor((px+1)/cell)));
          let wSum=0,vSum=0,nearest=Infinity,exact=null;
          for(let dy=-1;dy<=1;dy++){
            const ny=by+dy;if(ny<0||ny>=bins)continue;
            for(let dx=-1;dx<=1;dx++){
              const nx=bx+dx;if(nx<0||nx>=bins)continue;
              for(const pt of grid[ny*bins+nx]){
                const ddx=px-pt[0],ddy=py-pt[1],d2=ddx*ddx+ddy*ddy;
                if(d2<nearest)nearest=d2;
                if(d2<1e-10){exact=pt[2];break;}
                if(d2<=maxR2){const w=1/(d2*d2+1e-9);wSum+=w;vSum+=w*pt[2];}
              }
              if(exact!==null)break;
            }
            if(exact!==null)break;
          }
          if(exact===null&&(wSum===0||nearest>maxR2*0.64))continue;
          const waves=exact!==null?exact:vSum/wSum;
          const ratio=amplitude===0?0:Math.max(-1,Math.min(1,waves/amplitude));
          const [R,G,B]=hslToRgb(125-115*ratio,0.78,0.41);
          const idx=(row*N+col)*4;
          img.data[idx]=R;img.data[idx+1]=G;img.data[idx+2]=B;img.data[idx+3]=255;
        }
      }
      octx.putImageData(img,0,0);
      ctx.imageSmoothingEnabled=true;
      ctx.drawImage(off,60,60,400,400);
      const scale=ctx.createLinearGradient(60,0,460,0);
      for(let i=0;i<=40;i++)scale.addColorStop(i/40,color(amplitude?i/20-1:0));
      ctx.fillStyle=scale;ctx.fillRect(60,526,400,10);
      ctx.font="17px sans-serif";ctx.fillStyle="#254762";ctx.textAlign="center";
      for(const sign of [-1,0,1])ctx.fillText(Number((sign*amplitude).toPrecision(4))+" λ",260+sign*200,559,114);
      const pupil=document.createElement("figure");
      pupil.append(reportElement("figcaption","全瞳 OPD · "+data.wavelength_nm+" nm · "+opticalFieldLabel(data)),canvas);
      panel.append(pupil);
    }
    panel.append(bar(opticalFieldLabel(data),data.wavelength_nm+" nm",
      "主光线参考球"+(data.pupil_reference==="YZ"?" · YZ 出瞳":"")+
      (data.reference_radius_mm!=null?" · 采样半径 "+fmt(data.reference_radius_mm,5)+" mm":""),
      data.remove_tilt?"已去除倾斜和活塞":"保留倾斜和活塞",
      "RMS "+fmt(data.rms_waves,5)+" λ · 峰谷值 "+fmt(data.pv_waves,5)+" λ",
      "通光 "+data.arrived+"/"+data.launched));
    if(data.cone_sampling)panel.append(bar("半锥角 "+data.half_angle_deg+"°",coneSamplingLabel(data.cone_sampling),
      "通光立体角 "+fmt(100*data.passed_weight,3)+"%","通量 "+fmt(100*data.flux,3)+"%"));
    const sections=opdAxes(data);
    drawChart("光瞳 OPD 截面 · λ / 归一化瞳坐标", [-1, 1],
      sections.map(([label, part]) => ({
        name: label + " · 到达/发射 " + part.arrived + "/" + part.launched,
        x: part.pupil, y: part.opd_waves,
      })));
    const note = document.createElement("p");
    note.textContent = "全瞳 "+data.rings+" 环 · "+(data.section_points?"两轴各独立追迹 "+data.section_points+
      " 点":"截面取自全瞳轴点")+(data.cone_sampling?" · RMS 按立体角加权":"")+" · 遮挡处断线";
    panel.append(note);
    const detail = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "截面采样数据";
    detail.append(summary);
    drawTable(["方向", "归一化瞳坐标", ...(data.cone_sampling?["有符号发射角 °"]:[]), "OPD λ", "状态"],
      sections.flatMap(([label, part]) => part.pupil.map((p, i) => [
        label, fmt(p, 6), ...(part.angle_deg?[fmt(part.angle_deg[i],6)]:[]), fmt(part.opd_waves[i], 6),
        part.opd_waves[i] == null ? "未通光" : "通过",
      ])), detail);
    panel.append(bar(control("导出 OPD 双轴截面 CSV",()=>saveTableCsv("OPD-双轴截面",
      ["波长 nm",...waveFieldColumns,"环数","截面点数设置","参考基准","去除倾斜与活塞",
       ...(data.cone_sampling?["光锥采样","半锥角 °","有符号发射角 °"]:[]),
       "方向","归一化瞳坐标","OPD λ","状态","本轴到达","本轴发射","出瞳基准","参考球采样半径 mm"],
      sections.flatMap(([label,part])=>part.pupil.map((p,i)=>[
        data.wavelength_nm,...waveFieldValues(data),data.rings,data.section_points,data.reference,data.remove_tilt,
        ...(data.cone_sampling?[data.cone_sampling,data.half_angle_deg,part.angle_deg[i]]:[]),
        label,p,part.opd_waves[i],part.opd_waves[i]==null?"未通光":"通过",part.arrived,part.launched,
        data.pupil_reference,data.reference_radius_mm,
      ]))))));
    if(data.samples?.length)panel.append(bar(control(data.sample_weights?"导出全瞳 OPD 与权重 CSV":"导出全瞳 OPD CSV",
      ()=>saveTableCsv("OPD-通光瞳点",
        ["波长 nm",...waveFieldColumns,"环数","参考基准","去除倾斜与活塞","Px","Py","OPD λ",
          ...(data.sample_weights?["光锥采样","半锥角 °","发射立体角占比"]:[])],
        data.samples.map((pt,i)=>[data.wavelength_nm,...waveFieldValues(data),data.rings,data.reference,data.remove_tilt,...pt,
          ...(data.sample_weights?[data.cone_sampling,data.half_angle_deg,data.sample_weights[i]]:[])])))));
    panel.append(detail);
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
    canvas.setAttribute("aria-label","PSF · 对数显示 0–1 · 像素间距 "+data.pixel_um.map(n=>fmt(n,4)).join(" × ")+" μm");
    panel.append(
      canvas,
      "Strehl 比 " +
        fmt(data.strehl, 5) +
        " · 像素间距 " +
        data.pixel_um.map((n) => fmt(n, 4)).join(" × ") +
        " μm · 对数显示 0–1"+(data.cone_sampling?" · "+coneSamplingLabel(data.cone_sampling)+" · 半锥角 "+data.half_angle_deg+"°":""),
    );
  }
}

// Each live analysis type can override only the common sampling settings it
// actually passes to the existing engine. Normal tracing and optimization
// continue to read the system controls.
let staleLiveAnalysis=null, liveAnalysisSequence=0;
const analysisPoliciesKey="optic.analysisPolicies";
function setupAnalysisPolicies() {
  try {
    const saved=JSON.parse(localStorage.getItem(analysisPoliciesKey)??"{}");
    if(["retain","clear"].includes(saved.retention))$("analysisRetention").value=saved.retention;
    if(["manual","existing"].includes(saved.update))$("analysisUpdatePolicy").value=saved.update;
  }catch{status("分析更新偏好无法读取。",true);}
  const save=()=>{
    try{localStorage.setItem(analysisPoliciesKey,JSON.stringify({
      retention:$("analysisRetention").value,update:$("analysisUpdatePolicy").value
    }));}catch(e){status("保存分析更新偏好失败："+e.message,true);}
    if($("analysisRetention").value==="clear"&&staleLiveAnalysis){
      discardLiveAnalysisState();
      $("diagnostic").hidden=false;$("standard").hidden=true;
      $("diagnostic").textContent="旧结果已清除，请更新计算。";
    }
  };
  $("analysisRetention").onchange=$("analysisUpdatePolicy").onchange=save;
}
function discardLiveAnalysisState() {
  liveAnalysisSequence++;
  staleLiveAnalysis=null;activeAnalysis=null;
  $("staleAnalysis").replaceChildren();$("staleAnalysis").hidden=true;
  $("analysisValidity").textContent="尚未计算";
  refreshPrimaryAnalysisText?.();
}
function showStaleAnalysis(reason) {
  if(!staleLiveAnalysis)return false;
  $("analysisValidity").textContent="过期 · "+reason;
  $("staleAnalysisReason").textContent="过期结果（只读） · "+reason;
  $("staleAnalysis").hidden=false;$("standard").hidden=true;$("diagnostic").hidden=true;
  $("analysis")?.setAnalysisMode?.("plot");
  refreshPrimaryAnalysisText?.();
  return true;
}
function invalidateLiveAnalysis(reason,retain=true) {
  refreshIndependentAnalyses();
  liveAnalysisSequence++;
  const connected=$("analysis").tab?.isConnected;
  if(!retain||$("analysisRetention").value!=="retain"||!connected){
    discardLiveAnalysisState();
    return false;
  }
  if(activeAnalysis) {
    const source=$("standard").hidden?$("diagnostic"):$("standard");
    const copy=source.cloneNode(true);
    const originals=source.querySelectorAll("canvas");
    copy.querySelectorAll("canvas").forEach((canvas,i)=>{
      const img=document.createElement("img");img.src=originals[i].toDataURL();
      img.alt=originals[i].getAttribute("aria-label")??"原分析图";
      canvas.replaceWith(img);
    });
    const plot=$("analysis").dataset.plot;
    if(source.id==="standard"){
      const oldPlots=[...copy.querySelectorAll(".plots > div")];
      if(plot==="spots")oldPlots[1]?.remove();
      if(plot==="mtf")oldPlots[0]?.remove();
      // Freeze the actually visible chart selection, independent of later view changes.
      copy.querySelector(".plots")?.classList.remove("plots");
    }
    copy.removeAttribute("id");copy.hidden=false;
    copy.querySelectorAll("[id]").forEach(el=>el.removeAttribute("id"));
    copy.querySelectorAll("button,input,select,textarea").forEach(el=>el.remove());
    copy.querySelectorAll("a").forEach(a=>a.replaceWith(...a.childNodes));
    const src=structuredClone(activeAnalysis),title=$("analysis").tab.textContent;
    const area=$("staleAnalysis"), heading=document.createElement("h3");
    heading.id="staleAnalysisReason";
    staleLiveAnalysis={record:src,title};
    area.replaceChildren(heading,snapshotConditions(src,title),
      control("导出当时计算记录 JSON",()=>download(src,src.name+"-旧结果")),copy);
  }
  activeAnalysis=null;
  $("download").disabled=true;
  return showStaleAnalysis(reason);
}
function markLiveAnalysisCurrent(entry,historical=false) {
  staleLiveAnalysis=null;activeAnalysis=entry;
  $("analysis").querySelector(".windowBody").scrollTop=0;
  $("staleAnalysis").replaceChildren();$("staleAnalysis").hidden=true;
  $("standard").hidden=$("view").value!=="quality";
  $("diagnostic").hidden=$("view").value==="quality";
  $("analysisValidity").textContent=historical?"历史结果 · 原镜头与参数":"已计算 · "+(entry.lens?.name??entry.name);
  refreshPrimaryAnalysisText?.();
}
function analysisConditionChanged(reason) {
  const preserved=invalidateLiveAnalysis(reason);
  if(!preserved){
    $("standard").hidden=true;$("diagnostic").hidden=false;
    $("diagnostic").textContent="设置已改变，请点击更新计算。";
    $("analysisValidity").textContent="待更新";
  }

}

const windowSampling=new Map();
const commonSamplingIds=["rings","grid","frequency"];
function windowSamplingKeys(view) {
  if(view==="cardinal_points"||view==="working_fno")return [];
  if(waveViews.has(view))return view==="contrast_loss"?["grid","frequency"]:["grid"];
  if(engineeringViews.has(view)){
    const args=engineeringParams(view);
    return commonSamplingIds.filter(id=>Object.hasOwn(args,id));
  }
  return ({
    quality:commonSamplingIds,spot_matrix:["rings"],energy:["rings"],through_focus:commonSamplingIds,
    footprint:["rings"],psf:["grid"],opd:["rings"],zernike:["rings"],full_field:["rings"],
  })[view]??[];
}
function windowSamplingValue(view,id) {return windowSampling.get(view)?.[id]??$(id).value;}
function applyWindowSampling(view,args) {
  const local=windowSampling.get(view)??{};
  return {...args,...Object.fromEntries(Object.entries(local)
    .filter(([key])=>Object.hasOwn(args,key)).map(([key,value])=>[key,Number(value)]))};
}
function setWindowSampling(view,values) {
  const local=Object.fromEntries(windowSamplingKeys(view).filter(id=>Object.hasOwn(values,id)).map(id=>[id,String(values[id])]));
  if(Object.keys(local).length)windowSampling.set(view,local);else windowSampling.delete(view);
}
function updateWindowSamplingStatus(actual=null,pending=false) {
  const view=$("view").value, keys=windowSamplingKeys(view);
  $("windowSampling").hidden=!keys.length;
  const state=$("windowSamplingState");
  const local=windowSampling.get(view), describe=(args)=>keys.filter(id=>args[id]!=null)
    .map(id=>analysisPresetLabel(id)+" "+args[id]).join(" · ");
  state.textContent=!keys.length?"":(local?"本分析独立："+describe(local):"跟随系统采样")+
    (pending?" · 设置已改变，尚未更新":actual?" · 已显示："+describe(actual):"");
}
function windowSamplingDialog() {
  const view=$("view").value,keys=windowSamplingKeys(view);
  if(!keys.length)throw Error("本分析无可独立覆盖的公共采样参数。");
  const panel=info("本分析采样设置"),fields={};
  for(const id of keys) {
    const field=$(id).cloneNode(true), label=document.createElement("label");
    field.removeAttribute("id");field.value=windowSamplingValue(view,id);
    if(view==="contrast_loss"&&id==="frequency")field.step="any";
    label.append(analysisPresetLabel(id)+" ",field);fields[id]=field;panel.append(bar(label));
  }
  const apply=values=>{
    setWindowSampling(view,values);
    analysisConditionChanged("独立采样已改变");
    updateWindowSamplingStatus(null,true);$("workspaceInfo").close();
  };
  panel.prepend("仅影响当前分析类型的下一次更新，不改变系统采样、其他分析、优化或固定快照。");
  panel.append(bar(control("跟随系统",()=>guard(()=>apply({}))),
    control("保存独立采样",()=>guard(()=>{
      const values={};
      for(const [id,field] of Object.entries(fields)){
        const value=Number(field.value);
        if(!field.value||!field.checkValidity()||!Number.isFinite(value)||(id==="frequency"&&view!=="contrast_loss"&&value<=0))
          throw Error("请检查 "+analysisPresetLabel(id));
        values[id]=field.value;
      }
      apply(values);
    }))));
}
function analysisOptions() {
  const view = $("view").value;
  if(!$("analysis").tab?.isConnected){
    $("standard").hidden = view !== "quality";
    $("diagnostic").hidden = view === "quality";
  }
  $("angle").hidden = !["ray", "polarization_ray", "polarization_pupil_map", "fiber_coupling", "psf", "opd", "through_focus", "energy", "zernike", "full_field"].includes(view);
  $("cutLabel").hidden = view!=="opd";
  showZernikeOptions(view);
  for(const id of fullFieldControls)$(id).parentElement.hidden=view!=="full_field";
  $("fullFieldHint").hidden=view!=="full_field";
  for(const label of ["spotWaveLabel","spotFieldLabel","spotColorLabel","spotSymbolsLabel","spotReferenceLabel","spotDistributionLabel","spotSamplingLabel","spotRefWaveLabel","spotScaleLabel","spotAiryLabel","spotCompareLabel"])
    $(label).hidden=view!=="standard_spot";
  if(view==="standard_spot") $("spotRefWave").disabled=$("spotWave").value!=="";
  $("matrixLabel").hidden=$("defocusLabel").hidden=$("configLabel").hidden=view!=="spot_matrix";
  if (view==="spot_matrix") {
    const picker=$("matrixConfig"), old=picker.value;
    const configs=handLimits().configurations ?? [];
    picker.replaceChildren(new Option("基准",""));
    if (configs.length) picker.add(new Option("基准和全部结构","*"));
    for(const c of configs) picker.add(new Option("基准 + "+c.name,"cfg/"+c.name));
    if([...picker.options].some(o=>o.value===old)) picker.value=old;
  }
  $("tiltLabel").hidden = !["opd","zernike","full_field"].includes(view);
  showWaveOptions(view);
  $("footLabel").hidden = view !== "footprint";
  $("stepLabel").hidden = $("spanLabel").hidden = view !== "through_focus";
  $("recalculate").hidden = view === "study";
  $("projection").hidden = view !== "field";
  $("rayX").hidden = $("rayY").hidden = view !== "ray" && view !== "polarization_ray";
  engineeringOptions(view);
  updateWindowSamplingStatus();
  if(staleLiveAnalysis){$("standard").hidden=true;$("diagnostic").hidden=true;}
}

// 分析窗口与归档恢复使用相同的工具映射。
function analysisToolName(view) {
  if(![...$("view").options].some(option=>option.value===view&&!option.hidden)||view==="study")
    throw Error("该入口不是当前版本可恢复的实时分析类型。");
  if(waveViews.has(view))return "wave_optics";
  if(engineeringViews.has(view))return "engineering";
  if(view==="quality"||view==="energy")return "analyze";
  if(["standard_spot","spot_matrix","through_focus","field_survey","footprint","zernike","full_field"].includes(view))return view;
  if(view==="ray")return "single_ray";
  if(view==="polarization_ray")return "polarization_ray";
  if(view==="polarization_pupil_map")return "polarization_pupil_map";
  if(view==="polarization_transmission")return "polarization_transmission";
  if(view==="image_simulation")return "image_simulation";
  if(view==="fiber_coupling")return "fiber_coupling";
  if(view==="element_drawing")return "element_drawing";
  if(view==="sag_table")return "sag_table";
  if(view==="export_dxf")return "export_dxf";
  if(view==="psf")return "diffraction";
  if(view==="opd")return "wavefront";
  if(["fans","field","longitudinal"].includes(view))return "aberrations";
  throw Error("该分析类型缺少真实工具入口："+view);
}
function qualityArgs(design, useWindowSampling=true, plot="both") {
  const args=currentAnalysis(), sampled=useWindowSampling?applyWindowSampling("quality",args):args;
  if(plot==="mtf"&&design.surfaces.some(s=>s.surface_type==="toroidal"))
    return {...sampled,with_distortion:false};
  return supportsAxialAnalysis(design)?sampled:{rings:sampled.rings};
}
const numberedFieldViews=new Set(["interferogram","contrast_loss","foucault","ray","polarization_ray","psf","fft_sections","through_focus","huygens","huygens_mtf",
  "opd","zernike","object_cone","wave_rms_spectrum","wave_rms_focus",
  "huygens_focus_mtf","poly_mtf","geometric_mtf","poly_focus_mtf","geometric_focus_mtf","mtf3d"]);
function initialPolarization(fallback){
  const state=$("polarization").value;
  return state==="ignore"?fallback:state==="L+45"?"L45":state;
}
function analysisRequest(view,plot) {
  const name=analysisToolName(view);
  if(view==="quality")return {name,args:qualityArgs(read(),true,plot),line:+$("line").value};
  const line = Number($("line").value);
  const angle = Number($("angle").value);
  let args = { line };
  if(waveViews.has(view)){
    Object.assign(args,waveParameters(view,angle));
  }else if (engineeringViews.has(view)) {
    Object.assign(args, engineeringParams(view));
  } else if (view==="standard_spot") {
    Object.assign(args,{line:$("spotWave").value===""?null:+$("spotWave").value,
      field_number:$("spotField").value===""?null:+$("spotField").value,
      reference_line:+$("spotRefWave").value,reference:$("spotReference").value,
      distribution:$("spotDistribution").value,sampling:$("spotSampling").valueAsNumber,
      color_by:$("spotColor").value,symbols:$("spotSymbols").checked,plot_scale_um:$("spotScale").valueAsNumber,
      airy_disk:$("spotAiry").checked,compare_os:$("spotCompare").checked});
  } else if (view==="spot_matrix") {
    const cfg=$("matrixConfig").value;
    const dz=list($("matrixDz").value);
    if(!dz.every(Number.isFinite)) throw Error("请输入用逗号分隔的离焦位置，单位 mm。");
    Object.assign(args,{rings:$("rings").valueAsNumber,reference:$("matrixReference").value,
      defocus_mm:dz,configurations:cfg?(handLimits().configurations??[]):[],
      selected_configuration:cfg.startsWith("cfg/")?cfg.slice(4):null});
  } else if (view === "energy") {
    delete args.line;
    args.rings = $("rings").valueAsNumber;
  } else if (view === "through_focus") {
    Object.assign(args, {field_deg: angle, frequency: $("frequency").valueAsNumber,
      grid: +$("grid").value, rings: $("rings").valueAsNumber,
      steps: $("steps").valueAsNumber, half_span_mm: $("span").valueAsNumber});
  } else if (view === "footprint") {
    Object.assign(args, {surface: +$("footSurface").value, rings: $("rings").valueAsNumber});
  } else if (view === "ray" || view === "polarization_ray") {
    Object.assign(args, {px:$("px").valueAsNumber,py:$("py").valueAsNumber});
    if(view==="polarization_ray")args.input_state=initialPolarization("H");
  } else if (view === "polarization_pupil_map") {
    Object.assign(args, {
      field_deg: angle,
      grid: 11,
      input_state: initialPolarization("H"),
    });
  } else if (view === "polarization_transmission") {
    delete args.line;
    Object.assign(args, {
      axis: "field",
      points: 21,
      rings: Math.min(8, Math.max(2, Math.round(($("rings").valueAsNumber || 4) / 2))),
      input_state: initialPolarization("unpolarized"),
    });
  } else if (view === "image_simulation") {
    Object.assign(args, {
      line:null, sensor_half_height_mm:null, target: "usaf_bars",
      source_image_b64: null,
      object_distance_m: null,
      target_size_m: null,
      refocus_for_distance: false,
      preprojected_fov: false,
      illumination_preset: "daylight",
      scene_lux: null,
      exposure_ms: 33.3,
      quantum_efficiency: 0.65,
      read_noise_e: 2.0,
      auto_gain: true,
      image_size_px: 256,
      psf_grid: 64,
      psf_zones: 3,
      include_distortion: true,
      include_illumination: true,
      include_psf: true,
    });
  } else if (view === "fiber_coupling") {
    Object.assign(args, {
      field_deg: angle,
      grid: Math.min(256, Math.max(64, Number($("grid").value) || 128)),
      mfd_um:null,fiber_na:null,decenter_x_um:0,decenter_y_um:0,tilt_x_deg:0,tilt_y_deg:0,defocus_um:0,
      scan_decenter_um:10,scan_tilt_deg:5,scan_defocus_um:50,scan_points:21,
    });
  } else if (view === "element_drawing") {
    Object.assign(args, { element: 1, grade: "precision", include_pdf: true });
  } else if (view === "sag_table") {
    delete args.line;
    Object.assign(args, { points: 25, use_mechanical: false });
  } else if (view === "export_dxf") {
    Object.assign(args, { scope: "system", samples_per_surface: 65, include_rays: true });
  } else if (view === "psf") {
    Object.assign(args, { field_deg: angle, grid: Number($("grid").value) });
  } else if (view === "opd" || view === "zernike" || view === "full_field") {
    if (view==="opd") {
      if (!$("cutPoints").value || !$("cutPoints").checkValidity()) throw Error("截面点数须为 3 至 513 的奇数。");
      args.section_points=$("cutPoints").valueAsNumber;
    }
    Object.assign(args, {
      field_deg: angle,
      rings: $("rings").valueAsNumber,
      remove_tilt: $("removeTilt").checked,
    });
    if(view==="zernike")Object.assign(args,zernikeParameters());
    if(view==="full_field")Object.assign(args,fullFieldParameters());
  } else if(["fans","field","longitudinal","field_survey"].includes(view)){
    args.points=view==="field_survey"?25:65;
    if(view==="field_survey")args.pupil=32;
    if(view==="field")args.projection=$("projection").value;
  }
  if(numberedFieldViews.has(view)){
    delete args.field_deg;
    if(view!=="zernike"||args.scan==="single")args.field_number=$("angle").selectedIndex+1;
  }
  args=applyWindowSampling(view,args);
  return {name,args,line,angle};
}
function updateSelectors(current) {
  for (const [id, values, unit] of [
    ["line", current.wavelengths, " nm"],
    ["angle", current.fields, "°"],
    ["footSurface", current.surfaces.flatMap((s, i) => s.surface_type==="coordinate_break"?[]:[i+1]), ""],
    ["spotWave", current.wavelengths, " nm"],
    ["spotRefWave", current.wavelengths, " nm"],
    ["spotField", current.fields, "°"],
  ]) {
    const previous = $(id).value, previousIndex=$(id).selectedIndex;
    $(id).replaceChildren(
      ...(["spotWave","spotField"].includes(id)?[new Option("所有","")]:[]),
      ...values.map((v, i) => new Option(["angle","spotField"].includes(id)?systemFieldLabel(current,i):v + unit,
        id==="spotField"?i+1:["line","spotWave","spotRefWave"].includes(id) ? i : v)),
    );
    if(id==="angle"&&previousIndex>=0&&previousIndex<values.length)$(id).selectedIndex=previousIndex;
    else if ([...$(id).options].some((o) => o.value === previous))
      $(id).value = previous;
  }
}

function surveyPlots(view, data, args={}, panel=$("diagnostic")) {
  const drawChart=(title,x,series,target=panel)=>chart(title,x,series,target);
  const drawTable=(columns,rows,target=panel)=>analysisTable(columns,rows,target);
  if (view === "field_survey") {
    for (const [key, label] of [
      ["illumination_pct", "相对照度 % · 各谱线以全场峰值归一"],
      ["cra_deg", "像面主光线角 °"],
      ["lateral_um", "横向色差 μm · 参考 " + data.wavelength_nm + " nm"],
    ])
      drawChart(label + " / 半视场 °", data.field_deg,
        data.lines.map(line => ({name:line.wavelength_nm + " nm", y:line[key]})));
    if (data.lines.some(line => line.illumination_pct.includes(null)))
      panel.append("存在方向映射折叠或无有效照度的谱线，其归一化照度不可用。");
  }
  if (view === "through_focus") {
    const axis = data.samples.map(v => v.dz_mm);
    panel.append(bar(control("导出离焦扫描 CSV",()=>saveTableCsv("离焦扫描",
      ["波长 nm","场号","视场 X","视场 Y","视场单位","频率 lp/mm","环数","FFT 网格","单侧步数","单侧范围 mm",
       "离焦 mm","首面至像面 mm","RMS μm","MTF T","MTF S","到达数","发射数","错误原因"],
      data.samples.map(v=>[data.wavelength_nm,data.field_number,data.field_x,data.field_deg,data.field_unit,data.frequency,args.rings,args.grid,args.steps,args.half_span_mm,
        v.dz_mm,v.ttl_mm,v.rms_um,v.T,v.S,v.arrived,v.launched,v.error??""])))));
    drawChart("FFT MTF · " + data.frequency + " lp/mm / 离焦 mm", axis,
      ["T","S"].map(key => ({name:key, y:data.samples.map(v => v[key] ?? null)})));
    drawChart("RMS μm / 离焦 mm", axis,
      [{name:opticalFieldLabel(data), y:data.samples.map(v => v.rms_um ?? null)}]);
    drawTable(["离焦 mm", "首面至像面 mm", "通过 / 发射", "RMS μm", "MTF T", "MTF S"],
      data.samples.map(v => [fmt(v.dz_mm, 5), fmt(v.ttl_mm??null, 6), v.error || v.arrived + " / " + v.launched,
        fmt(v.rms_um), fmt(v.T, 5), fmt(v.S, 5)]));
  }
  if (view === "footprint") {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 720;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const rejected=data.fields.flatMap(f=>(f.lost_points??[]).map(p=>({...p,field_deg:f.field_deg})));
    const extent=rejected.reduce((max,p)=>p.xy_mm?Math.max(max,...p.xy_mm.map(Math.abs)):max,data.clear_mm);
    const scale=320/extent, rim=scale*data.clear_mm;
    ctx.translate(360, 360);
    if(data.mask)ctx.drawImage(apertureCanvas(data.mask),-rim,-rim,2*rim,2*rim);
    ctx.strokeStyle = "#acbfce";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(0, 0, rim, 0, 2 * Math.PI);
    ctx.moveTo(-330, 0); ctx.lineTo(330, 0);
    ctx.moveTo(0, -330); ctx.lineTo(0, 330);
    ctx.stroke();
    ctx.strokeStyle="#bd5a29";
    ctx.beginPath();
    for(const point of rejected)if(point.xy_mm){
      const x=point.xy_mm[0]*scale,y=-point.xy_mm[1]*scale;
      ctx.moveTo(x-3,y-3);ctx.lineTo(x+3,y+3);ctx.moveTo(x-3,y+3);ctx.lineTo(x+3,y-3);
    }
    ctx.stroke();
    data.fields.forEach((f, i) => {
      ctx.fillStyle = palette(i) + "ab";
      for (const [x,y] of f.xy_mm??[])
        ctx.fillRect(scale*x - 2, -scale*y - 2, 4, 4);
    });
    panel.append(canvas,"第 "+data.surface+" 面 · 局部 X/Y · 净半口径 "+data.clear_mm+" mm · 彩点为通过光线"+
      (data.mask?"，灰色为遮挡区":"")+(rejected.some(p=>p.xy_mm)?"，橙叉为本面首次失效的有效交点":""));
    const header=["面号","波长 nm","半视场 °","环数","净半口径 mm","通过数","发射数","最大半径 mm","外圆余量 mm","本面入射","到达像面","备注"];
    const row=f=>[data.surface,data.wavelength_nm,f.field_deg,data.rings??args.rings,data.clear_mm,
      f.passed,f.launched,f.radius_mm,f.margin_mm,f.incident,f.arrived,f.error??(f.passed===0?"无通光":"")];
    const points=control("导出逐点足迹 CSV",()=>saveTableCsv("光线足迹-逐点",
      [...header,"落点序号（返回顺序）","X mm","Y mm"],
      data.fields.flatMap(f=>(f.xy_mm??[]).map((xy,i)=>[...row(f),i+1,xy[0],xy[1]]))));
    points.disabled=!data.fields.some(f=>Array.isArray(f.xy_mm));
    panel.append(bar(control("导出逐视场足迹 CSV",()=>saveTableCsv("光线足迹-逐视场",header,data.fields.map(row))),points));
    if(data.fields.some(f=>!Array.isArray(f.xy_mm)))panel.append("部分视场未返回逐点明细，未补造落点。");
    drawTable(["半视场 °","通过 / 发射","本面入射","到达像面","最大半径 mm","外圆余量 mm"],
      data.fields.map(f=>[f.field_deg,f.passed+" / "+f.launched,f.incident??"—",f.arrived??"—",fmt(f.radius_mm,5),fmt(f.margin_mm,5)]));
    panel.querySelectorAll("tbody tr").forEach((row, i) => row.style.color = palette(i));
    if(rejected.length)panel.append(bar(control("导出本面失效光线 CSV",()=>saveTableCsv("本面失效光线",
      ["面号","波长 nm","半视场 °","发射序号","局部 X mm","局部 Y mm","原因"],
      rejected.map(p=>[data.surface,data.wavelength_nm,p.field_deg,p.ray,p.xy_mm?.[0],p.xy_mm?.[1],p.reason])))));
    const losses=data.fields.flatMap(f=>(f.losses??[]).map(p=>[data.wavelength_nm,f.field_deg,
      p.surface==="image"?"像面":p.surface,p.reason,p.count]));
    if(losses.length)opticalTable(panel,"逐面首次失效统计",["波长 nm","半视场 °","面","原因","光线数"],losses);
  }
}

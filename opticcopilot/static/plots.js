"use strict";
function render() {
  const i = +$("line").value || 0,
    L = lines[i];
  if (!L) return;
  const fs = L.fields,
    imageZ = L.frames?.at(-1)?.origin_mm?.[2],
    total = Number.isFinite(imageZ) ? imageZ : lens.surfaces.reduce((n, s) => n + s.gap, 0);
  $("stats").innerHTML = [
    ["有效焦距", fmt(L.efl_mm)],
    ["后焦距", fmt(L.bfl_mm)],
    ["名义 F/#", L.efl_mm == null ? "—" : fmt(Math.abs(L.efl_mm) / L.epd_mm, 2)],
    ["入瞳 mm", fmt(L.epd_mm)],
    [L.coaxial === false || L.has_mirrors ? "像面 Z" : "总长", fmt(total, 2)],
  ]
    .map(([a, b]) => "<div>" + a + "<b>" + b + "</b></div>")
    .join("");
  const contours = L.profiles_mm;
  if (!$("space").hidden) drawSpace();
  const all = [
    ...contours.flat(),
    ...(L.image_profile_mm ?? []),
    ...fs.flatMap((f) => f.paths.flat()),
    [total, 0],
  ];
  const min = Math.min(...all.map((p) => p[0])),
    h = Math.max(1e-6, ...all.map((p) => Math.abs(p[1]))),
    max = Math.max(...all.map((p) => p[0]));
  const span = Math.max(1e-6, max - min);
  const sc = Math.min(650 / span, 294 / h / 2),
    X = (v) => 360 + (v - (max + min) / 2) * sc,
    Y = (v) => 170 - v * sc;
  Object.assign(viewport, {sc, originZ:X(0), originY:Y(0)});
  const poly = (ps) => ps.map(([x, y]) => X(x) + "," + Y(y)).join(" ");
  let svg = '<path d="M10 170H710" stroke="#a1b4bf" stroke-dasharray="5 4"/>';
  lens.surfaces.forEach((s, j) => {
    if (!contours[j]?.length) return;
    const mirror = isMirrorSurface(s);
    if (!mirror && L.indices[j] > 1 && contours[j + 1]?.length)
      svg +=
        '<polygon fill="#267f9c" fill-opacity=".27" stroke="#649cb4" points="' +
        poly([...contours[j], ...contours[j + 1].slice().reverse()]) +
        '"/>';
    svg += '<polyline data-surface="' + j + '"' + (mirror ? ' class="mirror"' : '') + ' fill="none" points="' + poly(contours[j]) + '"><title>面 ' + (j+1) + (mirror ? ' (反射面)' : '') + '</title></polyline>';
    if (s.stop) {
      const p0 = contours[j][0], p1 = contours[j].at(-1);
      svg +=
        '<circle cx="' + X(p0[0]) + '" cy="' + Y(p0[1]) + '" r="3.5" fill="#925d17"/>' +
        '<circle cx="' + X(p1[0]) + '" cy="' + Y(p1[1]) + '" r="3.5" fill="#925d17"/>';
    }
  });
  fs.forEach((f, j) => {
    if (hiddenFields.has(j)) return;
    for (const p of f.paths) {
      svg +=
        '<polyline points="' +
        poly(p) +
        '" pointer-events="none" fill="none" stroke="' +
        palette(j) +
        '" stroke-width="1.2" opacity=".8"/>';
    }
  });
  const imageLine = L.image_profile_mm?.length
    ? '<polyline stroke="#486175" stroke-width="3" fill="none" points="' + poly(L.image_profile_mm) + '"/>'
    : '<path stroke="#486175" stroke-width="3" d="M' + X(total) + ' 30 V310"/>';
  $("layout").innerHTML = svg + imageLine;
  highlight();
  drawLayoutMeasurements();
  $("legend").replaceChildren(...fs.map((f, j) => {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = !hiddenFields.has(j);
    input.onchange = () => {
      if (input.checked) hiddenFields.delete(j);
      else hiddenFields.add(j);
      render();
    };
    label.style.color = palette(j);
    label.append(input, " F" + (j+1) + " · " + f.field_deg + "°");
    return label;
  }));
  drawQualityAnalysis(L);
}
function drawQualityAnalysis(L,table=$("quality"),title=$("mtftitle"),spots=$("spots"),mtf=$("mtf")) {
  const fs=L.fields, hasMtf=Boolean(fs[0]?.mtf);
  table.replaceChildren();
  title.textContent = hasMtf ? fs[0].mtf.T.at_lp_mm + " lp/mm" : "非同轴 · 未计算同轴 MTF";
  fs.forEach((f, j) => {
    const tr = table.insertRow();
    for (const v of [
      f.field_deg + "°",
      f.arrived + " / " + f.launched,
      fmt(f.mean_intensity * 100, 2) + "%",
      fmt(f.rms_um, 2),
      fmt(f.ee80_um, 2),
      fmt(f.distortion_pct, 4),
      fmt(f.mtf?.T?.value),
      fmt(f.mtf?.S?.value),
    ])
      tr.insertCell().textContent = v;
    tr.cells[0].style.color = palette(j);
  });
  // Compare like quantities only. Missing samples have no bar.
  for(const [column,get] of [[3,f=>f.rms_um],[4,f=>f.ee80_um],[6,f=>f.mtf?.T?.value],[7,f=>f.mtf?.S?.value]]){
    const values=fs.map(get);
    const max=column>=6?1:Math.max(0,...values.filter(Number.isFinite));
    values.forEach((value,i)=>{
      if(!Number.isFinite(value)||!max)return;
      const cell=table.rows[i].cells[column];
      cell.className="analysisBar";
      cell.style.setProperty("--fraction",Math.min(100,100*value/max)+"%");
      cell.title=column>=6?"MTF · 0 至 1":"本列最大值 "+fmt(max,2)+" μm";
    });
  }
  const root=table.closest(".qualityBody");
  root.querySelector(".resultHighlights").replaceChildren(...resultHighlights("quality",L).childNodes);
  root.querySelector(".plots .legend").replaceChildren(...fs.map((f,i)=>{
    const tag=reportElement("span","● "+f.field_deg+"°");tag.style.color=palette(i);return tag;
  }));
  if (hasMtf) {
    const frequency=fs[0].mtf.T.at_lp_mm;
    root.querySelector(".plots .legend").append(reportElement("span","┊ 读数频率 "+frequency+" lp/mm"));
  }
  plots(fs,spots,mtf);
  registerMtf(mtf,fs);
}
function plots(fs,spots=$("spots"),mtf=$("mtf")) {
  const a = spots.getContext("2d"),
    b = mtf.getContext("2d");
  for (const c of [a, b]) {
    c.setTransform(2,0,0,2,0,0);
    c.clearRect(0, 0, 560, 300);
    c.font = "21px sans-serif";
    c.fillStyle = "#4c687d";
    c.strokeStyle = "#d6e0e9";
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
  if (!fs[0]?.mtf) {
    b.textAlign = "center";
    b.fillText("含偏心、倾斜或坐标断点，暂不计算同轴 FFT MTF", 280, 150);
    return;
  }
  const {max,frequency}=mtfAxis(fs);
  const X=x=>52+474*x/max, Y=y=>252-232*y;
  b.font="17px sans-serif";
  for (let i = 0; i <= 4; i++) {
    b.textAlign="right";
    b.fillText(fmt(i / 4, 2), 45, Y(i/4)+6);
    b.beginPath();
    b.moveTo(52, 252 - i * 58);
    b.lineTo(526, 252 - i * 58);
    b.stroke();
    b.textAlign="center";
    const tick=max*i/4;
    b.fillText(Number(tick.toPrecision(5)),X(tick),281,66);
  }
  b.save();
  b.beginPath();
  b.rect(52, 10, 474, 245);
  b.clip();
  b.strokeStyle="#5e758b";
  b.setLineDash([3,3]);
  b.beginPath();b.moveTo(X(frequency),20);b.lineTo(X(frequency),252);b.stroke();
  fs.forEach((f, j) => {
    for (const key of ["T", "S"]) {
      const curve = f.mtf[key];
      b.strokeStyle = palette(j);
      b.lineWidth = 3;
      b.setLineDash(key === "T" ? [] : [9, 7]);
      b.beginPath();
      curve.frequency.forEach((x, i) =>
        b.lineTo(X(x),Y(curve.modulation[i])),
      );
      b.stroke();
      if(Number.isFinite(curve.value)){
        b.beginPath();
        b.arc(X(frequency),Y(curve.value),3.7,0,Math.PI*2);
        b.fillStyle=palette(j);b.fill();
        b.setLineDash([]);b.strokeStyle="white";b.lineWidth=1;b.stroke();
      }
    }
  });
  b.restore();
}

function drawSpotMatrix(data, panel) {
  const spectralLines=data.lines;
  const limit=data.extent_um || 1;
  const plotSize=160, center=plotSize/2, half=70, scale=half/limit;
  const reference={centroid:"各色质心",chief:"各色主光线",common_centroid:"公共质心",common_chief:"公共主光线"}[data.reference];
  const description=document.createElement("p");
  description.textContent=reference+(data.reference_nm==null?"":" · "+data.reference_nm+" nm")+
    (data.aperture_reference_nm==null?"":" · 工作 F/# 参考 "+data.aperture_reference_nm+" nm")+
    " · "+data.rings+" 环 · 统一 X/Y 范围 ±"+Number(limit.toPrecision(5))+" μm · ΔY 为质心相对参考点的偏移";
  const csv=control("导出点列指标 CSV",()=>saveTableCsv("点列矩阵",
    ["结构","离焦 mm","波长 nm","视场 °","参考","参考谱线 nm","工作 F/# 参考 nm","入瞳 mm","质心 RMS μm","参考 RMS μm","偏移 X μm","偏移 Y μm","到达","发射","异常"],
    spectralLines.flatMap(l=>l.fields.map(f=>[l.configuration,l.dz_mm,l.wavelength_nm,f.field_deg,
      reference,data.reference_nm,data.aperture_reference_nm,l.epd_mm,f.rms_um,f.reference_rms_um,f.centroid_offset_um?.[0],f.centroid_offset_um?.[1],
      f.arrived,f.launched,f.error]))));
  const table = document.createElement("table");
  table.className = "spot-matrix";
  table.style.setProperty("--fields",spectralLines[0].fields.length);
  const header = table.createTHead().insertRow();
  for (const title of ["波长 / 视场", ...spectralLines[0].fields.map(f => f.field_deg + "°")]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = title;
    header.append(th);
  }
  const body = table.createTBody();
  const waves=[...new Set(spectralLines.map(l=>l.wavelength_nm))];
  spectralLines.forEach(line => {
    const i=waves.indexOf(line.wavelength_nm);
    const row = body.insertRow();
    const wave = document.createElement("th");
    wave.scope = "row";
    wave.append(line.configuration,document.createElement("br"),"Δz "+line.dz_mm+" mm",
      document.createElement("br"),line.wavelength_nm+" nm");
    if(line.epd_mm!=null)wave.append(document.createElement("br"),"入瞳 "+fmt(line.epd_mm,5)+" mm");
    row.append(wave);
    line.fields.forEach(field => {
      const cell = row.insertCell();
      const counts = document.createElement("div");
      counts.textContent = "到达 / 发射 " + (field.arrived??"—") + " / " + (field.launched??"—");
      if (field.error) {
        cell.className="matrixMissing";
        cell.append(field.error,counts);
        if(field.rms_um!=null) cell.append("质心 RMS "+fmt(field.rms_um,3)+" μm");
        return;
      }
      const canvas = document.createElement("canvas");
      const resolution=spectralLines.length*line.fields.length<=36?3:1;
      canvas.width = canvas.height = plotSize*resolution;
      canvas.setAttribute("aria-label", line.wavelength_nm + " nm，" + field.field_deg + "° 点列图 · "+reference);
      const ctx = canvas.getContext("2d");
      ctx.scale(resolution,resolution);
      ctx.strokeStyle = "#a1b4bf";
      ctx.strokeRect(center - half, center - half, 2 * half, 2 * half);
      ctx.beginPath();
      ctx.moveTo(center - half, center);
      ctx.lineTo(center + half, center);
      ctx.moveTo(center, center - half);
      ctx.lineTo(center, center + half);
      ctx.stroke();
      ctx.fillStyle = palette(i);
      for (const [x, y] of field.spots_um)
        ctx.fillRect(center + x * scale - 1, center - y * scale - 1, 2, 2);
      const metrics = document.createElement("div");
      metrics.textContent="质心 RMS "+fmt(field.rms_um,3)+" μm";
      cell.append(canvas,metrics);
      if (data.reference!=="centroid") cell.append("参考 RMS "+fmt(field.reference_rms_um,3)+" μm",
        document.createElement("br"),"ΔY "+fmt(field.centroid_offset_um[1],3)+" μm");
      cell.append(counts);
    });
  });
  panel.append(description,csv,table);
}

// The backend combines Optiland's per-line native samples using one image-plane reference.
function drawStandardSpot(data, panel) {
  const description=document.createElement("div"), waves=data.wavelengths_nm??[data.wavelength_nm];
  description.className="analysisMetaBar";
  description.textContent=[
    data.engine,
    waves.join("/")+" nm",
    data.reference==="chief_ray"?"主光线 "+(data.reference_nm??data.wavelength_nm)+" nm":"加权质心",
    ({hexapolar:data.sampling+" 环六角",uniform:data.sampling+"² 均匀",random:data.sampling+" 随机"}[data.distribution]),
    data.epd_mm==null?null:"EPD "+fmt(data.epd_mm,4)+" mm",
    data.launched_per_field+" 光线/场",
    "图格 "+fmt(data.plot_scale_um,3)+" μm"
  ].filter(Boolean).join(" · ");
  panel.append(description);
  const outside=data.fields.reduce((n,f)=>n+(f.outside_plot??0),0);
  if(outside){
    const warning=reportElement("p","当前图格外有 "+outside+" 个已到达的落点，仍计入 RMS 和 GEO。将图格宽设为 0 可自动显示全部落点，本次自动宽度为 "+fmt(data.auto_plot_scale_um,3)+" μm。");
    warning.setAttribute("role","status");
    warning.className="error";
    panel.append(warning);
  }
  if (data.png) {
    const img=document.createElement("img");
    img.src="data:image/png;base64,"+data.png;
    img.alt="Optiland 多波长标准点列图";
    img.className="spotPlotImg";
    panel.append(img);
  }
  const series=f=>f.wavelengths??[{wavelength_nm:data.wavelength_nm,spots_mm:f.spots_mm,
    intensity:f.intensity,rms_um:f.rms_um,geo_um:f.geo_um,arrived:f.arrived,launched:f.launched}];
  analysisTable(["视场 °","综合 RMS μm","GEO μm","到达/发射","图格外点数","参考 X mm","参考 Y mm","说明"],
    data.fields.map(f=>[f.field_deg,fmt(f.rms_um,6),fmt(f.geo_um,6),
      f.arrived+"/"+f.launched,f.outside_plot??"—",fmt(f.center_mm?.[0],6),fmt(f.center_mm?.[1],6),f.error??""]),panel);
  analysisTable(["视场 °","波长 nm","权重","同参考 RMS μm","GEO μm","到达/发射"],
    data.fields.flatMap(f=>series(f).map(w=>[f.field_deg,w.wavelength_nm,w.weight??1,
      fmt(w.rms_um,6),fmt(w.geo_um,6),w.arrived+"/"+w.launched])),panel);
  panel.append(bar(control("导出点列数据 CSV",()=>saveTableCsv("标准点列图",
    ["波长 nm","视场 °","像面 X mm","像面 Y mm","相对参考 ΔX μm","相对参考 ΔY μm","相对强度"],
    data.fields.flatMap(f=>series(f).flatMap(w=>(w.spots_mm??[]).map(([x,y],i)=>
      [w.wavelength_nm,f.field_deg,x,y,f.center_mm?(x-f.center_mm[0])*1000:null,
        f.center_mm?(y-f.center_mm[1])*1000:null,w.intensity[i]])))))));
  if(data.comparison_error) panel.append("OS Optics 未复算："+data.comparison_error);
  const comparisons=data.comparisons??(data.comparison?[data.comparison]:[]);
  if(!comparisons.length)return;
  for(const c of comparisons){
    const info=document.createElement("p");
    info.textContent=c.engine+" · "+(c.wavelength_nm??data.wavelength_nm)+" nm · 入瞳直径 "+fmt(c.epd_mm,6)+" mm · 入瞳距首面 "+fmt(c.pupil_z_mm,6)+" mm。"+c.note+" 此表为各色独立参考的引擎对照。";
    panel.append(info);
    const sci=n=>n==null?"—":n.toExponential(3);
    analysisTable(["视场 °","Optiland RMS μm","OS RMS μm","Optiland GEO μm","OS GEO μm","配对/发射","截光差异","最大落点差 μm"],
      c.rows.map(f=>[f.field_deg,fmt(f.optiland_rms_um,6),fmt(f.os_rms_um,6),
        fmt(f.optiland_geo_um,6),fmt(f.os_geo_um,6),f.paired+"/"+f.launched,
        f.clipping_mismatches,sci(f.max_intersection_difference_um)]),panel);
    for(const f of c.rows) if(f.os_issues?.length){
      const p=document.createElement("p");p.textContent=f.field_deg+"°：OS Optics 报告 "+f.os_issues.length+" 项问题，详见 JSON。";panel.append(p);
    }
  }
  panel.append(bar(control("导出逐光线对照 CSV",()=>saveTableCsv("同瞳落点对照",
    ["波长 nm","视场 °","Px","Py","Optiland X mm","Optiland Y mm","OS X mm","OS Y mm"],
    comparisons.flatMap(c=>c.rows.flatMap(f=>(f.paired_points_mm??[]).map(p=>[c.wavelength_nm??data.wavelength_nm,f.field_deg,...p.pupil,
      ...(p.optiland_xy??[null,null]),...(p.os_xy??[null,null])])))))));
}

"use strict";
const engineeringGroups = {
  "光线与场": {
    focus_spots:"离焦点列图", grid_distortion:"网格畸变", angle_height:"入射角与瞳高",
    pupil:"光瞳像差", yybar:"Y–Ybar 近轴图", seidel:"赛德尔三级像差",
    spectrum:"RMS、MTF 与透过通量随波长", rms_field:"RMS 光斑随视场", wave_field:"RMS 波前随视场",
  },
  "衍射与传递": {
    fft_sections:"FFT 截面、线扩散、边缘扩散与能量", huygens:"惠更斯 PSF、MTF 与能量",
    poly_mtf:"多色衍射 MTF", geometric_mtf:"几何 MTF", mtf_field:"MTF 随视场", gaussian:"近轴高斯束与单模耦合",
  },
  "表面与偏振": {
    glass_dispersion:"AGF 玻璃色散", internal_transmission:"AGF 内部透射率",
    surface:"矢高、斜率、曲率与矢高表", coating_angle:"膜系随入射角", coating_spectrum:"膜系随波长",
    jones:"Jones 偏振光瞳", scatter:"前向散射与光斑",
  },
};
const engineeringViews = new Set(Object.values(engineeringGroups).flatMap(group => Object.keys(group)));
const engineeringInputs = {
  incidence_deg:["coating_spectrum","入射角 °",0],
  waist_mm:["gaussian","束腰半径 mm",1],
  waist_position_mm:["gaussian","束腰相对首面 mm",0],
  mode_radius_um:["gaussian","像面模式半径 μm",5],
  scatter_fraction:["scatter","散射比例",0.05],
  sigma_deg:["scatter","斜率 σ 对应角 °",1],
  seed:["scatter","随机种子",42],
};
function setupEngineering() {
  const anchor = document.querySelector('[data-plan="optimize"]').closest("details");
  for (const [title, views] of Object.entries(engineeringGroups)) {
    const menu = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = title;
    const box = document.createElement("div");
    const options = document.createElement("optgroup");
    options.label = title;
    for (const [key, name] of Object.entries(views)) {
      const button = document.createElement("button");
      button.dataset.view = key;
      button.textContent = name;
      box.append(button);
      options.append(new Option(name, key));
    }
    menu.append(summary, box);
    anchor.before(menu);
    $("view").append(options);
  }
  for (const [id, [,name,value]] of Object.entries(engineeringInputs)) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    Object.assign(input, {id,type:"number",step:"any",value});
    label.hidden = true;
    label.append(name + " ", input);
    $("footLabel").after(label);
    input.oninput = () => {
      activeAnalysis = null;
      $("diagnostic").replaceChildren("参数已更改，请重新计算。");
      $("download").disabled = true;
    };
  }
}
function engineeringOptions(view) {
  for (const [id,[kind]] of Object.entries(engineeringInputs))
    $(id).parentElement.hidden = kind !== view;
  if (!engineeringViews.has(view)) return;
  $("angle").hidden = !["poly_mtf","fft_sections","huygens","geometric_mtf","jones","angle_height","scatter"].includes(view);
  $("footLabel").hidden = !["glass_dispersion","internal_transmission","coating_angle","coating_spectrum","surface","angle_height","scatter"].includes(view);
  $("spanLabel").hidden = view !== "focus_spots";
}
function engineeringParams(view) {
  const args = {kind:view, line:+$("line").value, rings:$("rings").valueAsNumber, grid:+$("grid").value};
  if (!$("angle").hidden) args.field_deg = +$("angle").value;
  if (!$("footLabel").hidden) args.surface = +$("footSurface").value;
  if (view === "focus_spots") args.half_span_mm = $("span").valueAsNumber;
  if (["poly_mtf","geometric_mtf","spectrum","mtf_field"].includes(view)) args.frequency = $("frequency").valueAsNumber;
  for (const [id,[kind]] of Object.entries(engineeringInputs))
    if (view === kind) args[id] = $(id).valueAsNumber;
  return args;
}

function densityMap(title, values, logarithmic, peak = 1) {
  const figure = document.createElement("figure");
  const caption = document.createElement("figcaption");
  caption.textContent = title;
  const canvas = document.createElement("canvas");
  canvas.width = values[0].length;
  canvas.height = values.length;
  canvas.className = "psf";
  const ctx = canvas.getContext("2d");
  const image = ctx.createImageData(canvas.width,canvas.height);
  values.forEach((row,y) => row.forEach((v,x) => {
    const k = logarithmic ? Math.log1p(9999*v/peak)/Math.log(10000) : v/peak;
    const j = 4*((canvas.height-1-y)*canvas.width+x);
    image.data.set([255*k, 230*Math.sqrt(k), 55+185*Math.sin(Math.PI*k), 255], j);
  }));
  ctx.putImageData(image,0,0);
  const readout = document.createElement("output");
  canvas.onpointermove = e => {
    const r = canvas.getBoundingClientRect();
    const x = Math.floor((e.clientX-r.left)*canvas.width/r.width);
    const y = canvas.height-1-Math.floor((e.clientY-r.top)*canvas.height/r.height);
    readout.textContent = " X " + x + "　Y " + y + "　" + (values[y]?.[x]?.toPrecision(7) ?? "");
  };
  figure.append(caption,canvas,readout);
  $("diagnostic").append(figure);
}
function drawEngineering(data) {
  const panel = $("diagnostic");
  panel.append(data.note || "");
  if (data.png) {
    const img = document.createElement("img");
    img.src = "data:image/png;base64," + data.png;
    img.alt = $("view").selectedOptions[0].text;
    const link = document.createElement("a");
    link.href = img.src;
    link.download = data.kind + ".png";
    link.title = "下载分析图";
    link.append(img);
    panel.append(link);
  }
  if (data.arrived != null)
    panel.append("　到达 " + data.arrived + " / " + data.launched +
      "　通量 " + fmt(data.flux*100,3) + "%　加权 RMS " + fmt(data.rms_um,4) + " μm");
  if (data.image) {
    densityMap("PSF · 对数显示 · 像素 " + data.pixel_um.map(v => fmt(v,5)).join(" × ") + " μm", data.image,true);
    densityMap("二维 MTF · 线性 0–1 · 中心为零频 · 采样间隔 " +
      data.frequency_pitch.map(v => fmt(v,3)).join(" × ") + " lp/mm", data.mtf2d,false);
  }
  if (data.spots_um) {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 680;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const radius = Math.max(...data.spots_um.map(([x,y]) => Math.hypot(x,y)));
    const scale = 320/(radius || 1);
    ctx.fillStyle = colors[0];
    for (const [x,y] of data.spots_um) ctx.fillRect(339+x*scale,339-y*scale,2,2);
    panel.append(canvas,"相对质心 · 半径 " + fmt(radius,4) + " μm");
  }
  for (const c of data.curves ?? []) chart(c.title,c.x,c.series);
  if (data.rows) analysisTable(data.columns,data.rows.map(row => row.map(n => Number(n.toPrecision(8)))));
}

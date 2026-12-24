"use strict";
const engineeringGroups = {
  "光线与场": {
    field_map:"二维视场 · RMS、通光与几何 / FFT MTF", focus_spots:"离焦点列图", grid_distortion:"网格畸变", angle_height:"入射角与瞳高",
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
  map_size:["field_map","每轴点数（奇数）",9],
  incidence_deg:["coating_spectrum","入射角 °",0],
  waist_mm:["gaussian","束腰半径 mm",1],
  waist_position_mm:["gaussian","束腰相对首面 mm",0],
  mode_radius_um:["gaussian","像面模式半径 μm",5],
  scatter_fraction:["scatter","散射比例",0.05],
  sigma_deg:["scatter","斜率 σ 对应角 °",1],
  seed:["scatter","随机种子",42],
};
function setupEngineering() {
  for (const [title, views] of Object.entries(engineeringGroups)) {
    const options = document.createElement("optgroup");
    options.label = title;
    for (const [key, name] of Object.entries(views)) options.append(new Option(name,key));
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
  if (["poly_mtf","geometric_mtf","spectrum","mtf_field","field_map"].includes(view)) args.frequency = $("frequency").valueAsNumber;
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
  if (data.kind==="field_map") return drawFieldMap(panel,data);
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

function drawFieldMap(panel,data) {
  const fields={rms_um:"RMS μm",pass_fraction:"通光比例",flux:"透过通量",
    fft_x:"FFT MTF X",fft_y:"FFT MTF Y",geo_x:"几何 MTF X",geo_y:"几何 MTF Y"};
  const pick=document.createElement("select"), canvas=document.createElement("canvas");
  const output=document.createElement("output"), caption=document.createElement("figcaption");
  const figure=document.createElement("figure");
  for (const [key,label] of Object.entries(fields)) pick.add(new Option(label,key));
  pick.setAttribute("aria-label","视场图指标");
  canvas.width=840;
  canvas.height=690;
  canvas.className="fieldMap";
  const ctx=canvas.getContext("2d"), size=560/data.size, num=v=>v==null?"—":String(+v.toPrecision(6));
  const label=data.unit==="°"?"场角 °":"物高 mm";
  const points=data.points;
  const header=["X "+label,"Y "+label,"像面 X mm","像面 Y mm","到达","发射",
    ...Object.values(fields),"FFT X 上限 lp/mm","FFT Y 上限 lp/mm","备注"];
  const row=p=>[p.x,p.y,p.image_x_mm,p.image_y_mm,p.arrived,p.launched,
    ...Object.keys(fields).map(k=>p[k]),p.limit_x,p.limit_y,p.error??""];
  const exportCSV=control("导出场点 CSV",()=>saveTableCsv(
    "二维视场-"+data.wavelength_nm+"nm-"+data.frequency+"lpmm",header,points.map(row)));
  panel.append(bar(pick,data.wavelength_nm+" nm · "+data.frequency+" lp/mm · "+data.rings+" 环 · FFT "+data.grid,exportCSV));
  figure.append(caption,canvas,output);
  panel.append(figure);
  const color=t=>`hsl(${218-193*t} 73% ${31+24*t}%)`;
  function readPoint(p) {
    output.textContent=p ? "X "+num(p.x)+"　Y "+num(p.y)+"　"+fields[pick.value]+"  "+num(p[pick.value])+
      "　到达 "+(p.arrived??"—")+" / "+(p.launched??"—")+"　"+(p.error??"") : "移入图中查看单个场点";
  }
  function draw() {
    const key=pick.value;
    const values=points.map(p=>p[key]).filter(Number.isFinite);
    const peak=key==="rms_um"?Math.max(0,...values):1;
    caption.textContent=fields[key]+"　"+values.length+" / "+points.length+" 个有效场点　灰格为缺失值";
    ctx.fillStyle="#fff";ctx.fillRect(0,0,840,690);
    for (const p of points) {
      const x=106+p.ix*size,y=42+(data.size-1-p.iy)*size;
      ctx.fillStyle=p[key]==null?"#bcc5cd":color(Math.min(1,p[key]/(peak||1)));
      ctx.fillRect(x,y,size-1,size-1);
    }
    ctx.font="18px sans-serif";
    ctx.fillStyle="#34465a";
    ctx.textAlign="center";
    ctx.fillText("X "+label,386,671);
    ctx.fillText("Y "+label,106,25);
    for (const i of [0,(data.size-1)/2,data.size-1]) {
      const v=num(data.extent*(2*i/(data.size-1)-1));
      ctx.textAlign="center";
      ctx.fillText(v,106+(i+.5)*size,631);
      ctx.textAlign="right";
      ctx.fillText(v,94,608-(i+.5)*size);
    }
    for(let i=0;i<=400;i++){
      ctx.fillStyle=color(i/400);
      ctx.fillRect(700,525-i,22,1);
    }
    ctx.fillStyle="#34465a";
    ctx.textAlign="left";
    for(let i=0;i<=4;i++) ctx.fillText(num(peak*i/4),730,530-100*i);
    readPoint(points.find(p=>p.ix===p.iy && p.ix===(data.size-1)/2));
  }
  canvas.onpointermove=e=>{
    const box=canvas.getBoundingClientRect();
    const i=Math.floor(((e.clientX-box.left)*840/box.width-106)/size);
    const j=data.size-1-Math.floor(((e.clientY-box.top)*690/box.height-42)/size);
    readPoint(points.find(p=>p.ix===i && p.iy===j));
  };
  pick.onchange=draw;
  draw();
  const list=document.createElement("details"), title=document.createElement("summary");
  title.textContent="逐场数据与缺失原因";
  list.append(title);
  analysisTable(header,points.map(p=>row(p).map(v=>typeof v==="string"?v:num(v))),list);
  panel.append(list);
}

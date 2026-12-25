"use strict";
const engineeringGroups = {
  "光线与场": {
    field_map:"二维视场 · RMS、通光与几何 / FFT MTF", focus_spots:"离焦点列图", grid_distortion:"网格畸变", angle_height:"入射角与瞳高",
    vignetting:"有效入瞳与渐晕", pupil:"光瞳像差", yybar:"Y–Ybar 近轴图", seidel:"赛德尔三级像差",
    spectrum:"RMS、MTF 与透过通量随波长", rms_field:"RMS 光斑随视场", wave_field:"RMS 波前随视场",
    wave_rms_spectrum:"波前 RMS 随波长", wave_rms_focus:"波前 RMS 离焦", wave_rms_map:"波前 RMS 二维场分布",
  },
  "衍射与传递": {
    fft_sections:"FFT 截面、线扩散、边缘扩散与能量", huygens:"惠更斯 PSF、MTF 与能量",
    poly_mtf:"多色衍射 MTF", geometric_mtf:"几何 MTF",
    diffraction_energy:"多色衍射圈入能量", geometric_energy:"多色几何圈入能量与线扩散",
    poly_focus_mtf:"多色衍射离焦 MTF", geometric_focus_mtf:"多色几何离焦 MTF", mtf3d:"三维空间频率 MTF", mtf_field:"MTF 随视场", gaussian:"近轴高斯束与单模耦合",
  },
  "表面与偏振": {
    glass_dispersion:"AGF 玻璃色散", internal_transmission:"AGF 内部透射率",
    surface:"矢高、斜率、曲率与矢高表", coating_angle:"膜系随入射角", coating_spectrum:"膜系随波长",
    jones:"Jones 偏振光瞳", scatter:"前向散射与光斑",
  },
};
const engineeringViews = new Set(Object.values(engineeringGroups).flatMap(group => Object.keys(group)));
const energyViews = new Set(["diffraction_energy","geometric_energy"]);
const engineeringInputs = {
  pupil_spokes:["vignetting","方位数（4 的倍数）",48],
  pupil_tolerance:["vignetting","归一化半径容差",0.00001],
  energy_radius_um:[[...energyViews],"圈半径 / 显示半宽 μm（0 自动）",0],
  energy_bins:[[...energyViews],"线扩散分箱数",401],
  source_width_um:[[...energyViews],"等效线源宽 μm（0 点源）",0],
  map_size:[["field_map","wave_rms_map"],"每轴点数（奇数）",9],
  frequency_samples:[["poly_focus_mtf","geometric_focus_mtf","mtf3d"],"频率采样点数",51],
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
  const energyLabel = document.createElement("label"), energyReference = document.createElement("select");
  energyReference.id = "energy_reference";
  energyReference.add(new Option("所选谱线主光线","chief_ray"));
  energyReference.add(new Option("多色能量质心","centroid"));
  energyLabel.append("共同像面参考 ", energyReference);
  energyLabel.hidden = true;
  $("footLabel").after(energyLabel);
  energyReference.onchange = () => { $("spotRefWave").disabled=energyReference.value==="centroid"; activeAnalysis=null; $("diagnostic").replaceChildren("参数已更改，请重新计算。"); $("download").disabled=true; };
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
  $("energy_reference").parentElement.hidden = !energyViews.has(view);
  if(energyViews.has(view)){ $("spotRefWaveLabel").hidden=false; $("spotRefWave").disabled=$("energy_reference").value==="centroid"; }
  for (const [id,[kind]] of Object.entries(engineeringInputs))
    $(id).parentElement.hidden = Array.isArray(kind) ? !kind.includes(view) : kind !== view;
  if (!engineeringViews.has(view)) return;
  $("angle").hidden = !energyViews.has(view) && !["poly_mtf","fft_sections","huygens","geometric_mtf","jones","angle_height","scatter","wave_rms_spectrum","wave_rms_focus","poly_focus_mtf","geometric_focus_mtf","mtf3d"].includes(view);
  $("footLabel").hidden = !["glass_dispersion","internal_transmission","coating_angle","coating_spectrum","surface","angle_height","scatter"].includes(view);
  const focus = ["wave_rms_focus","poly_focus_mtf","geometric_focus_mtf"].includes(view);
  $("spanLabel").hidden = !focus && view !== "focus_spots";
  $("stepLabel").hidden = !focus;
  $("tiltLabel").hidden = !view.startsWith("wave_rms_");
}
function engineeringParams(view) {
  const args = {kind:view, line:+$("line").value, rings:$("rings").valueAsNumber, grid:+$("grid").value};
  if (view==="vignetting" || view==="pupil") delete args.grid;
  if (view==="pupil") delete args.rings;
  if (!$("angle").hidden) args.field_deg = +$("angle").value;
  if (!$("footLabel").hidden) args.surface = +$("footSurface").value;
  if (!$("spanLabel").hidden) args.half_span_mm = $("span").valueAsNumber;
  if (!$("stepLabel").hidden) args.steps = $("steps").valueAsNumber;
  if (energyViews.has(view)) {args.energy_reference = $("energy_reference").value; args.line=+$("spotRefWave").value;}
  if (view.startsWith("wave_rms_")) args.remove_tilt = $("removeTilt").checked;
  if (["poly_mtf","geometric_mtf","spectrum","mtf_field","field_map","poly_focus_mtf","geometric_focus_mtf","mtf3d"].includes(view)) args.frequency = $("frequency").valueAsNumber;
  for (const [id,[kind]] of Object.entries(engineeringInputs))
    if (Array.isArray(kind) ? kind.includes(view) : view === kind) args[id] = $(id).valueAsNumber;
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
  if (energyViews.has(data.kind)) return drawEnergy(panel,data);
  if (data.kind==="vignetting") return drawPupilBoundary(panel,data);
  if (data.kind==="field_map") return drawFieldMap(panel,data);
  if (data.kind.startsWith("wave_rms_")) return drawWaveDistribution(panel,data);
  if (["poly_focus_mtf","geometric_focus_mtf","mtf3d"].includes(data.kind)) return drawTransferAnalysis(panel,data);
  if (data.pupil_peaks) {
    const valid=n=>n+" / "+data.section_points;
    analysisTable(["视场 °","PUPX %","X 有效点","PUPY %","Y 有效点"],
      data.pupil_peaks.map(p=>[p.field_deg,p.PUPX?.toPrecision(7)??"—",valid(p.x_valid),
        p.PUPY?.toPrecision(7)??"—",valid(p.y_valid)]),panel);
  }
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


function drawWaveDistribution(panel, data) {
  const num=v=>v==null?"—":Number(v.toPrecision(7));
  const map=data.kind==="wave_rms_map";
  const header=["波长 nm",...(map?["X "+data.unit,"Y "+data.unit]:["视场 °","离焦 mm"]),
    "RMS λ","RMS nm","PV λ","到达","发射","通量","异常原因"];
  const rows=data.points.map(p=>[p.wavelength_nm,...(map?[p.x,p.y]:[p.field_deg,p.dz_mm]),
    p.rms_waves,p.rms_nm,p.pv_waves,p.arrived,p.launched,p.flux,p.error??""]);
  panel.append(bar(data.rings+" 环 · "+(data.remove_tilt?"已去活塞/倾斜":"保留活塞/倾斜"),
    control("导出波前 CSV",()=>saveTableCsv(data.kind,header,rows))));
  if (map) {
    const wave=document.createElement("select"), metric=document.createElement("select");
    for(const w of data.wavelengths_nm) wave.add(new Option(w+" nm",w));
    metric.add(new Option("RMS λ","rms_waves"));metric.add(new Option("RMS nm","rms_nm"));
    const figure=document.createElement("figure"),canvas=document.createElement("canvas");
    const title=document.createElement("figcaption"), readout=document.createElement("output");
    canvas.width=840;canvas.height=690;canvas.className="fieldMap";
    figure.append(title,canvas,readout);panel.append(bar(wave,metric),figure);
    const ctx=canvas.getContext("2d"),size=560/data.size;
    const color=t=>`hsl(${218-193*t} 73% ${31+24*t}%)`;
    const values=()=>data.points.filter(p=>p.wavelength_nm===+wave.value);
    function read(p) {
      readout.textContent=p?"X "+num(p.x)+" "+data.unit+" · Y "+num(p.y)+" "+data.unit+
        " · RMS "+num(p[metric.value])+" · 到达/发射 "+num(p.arrived)+"/"+num(p.launched)+
        " · "+(p.error??""):"移入图中查看场点";
    }
    function draw() {
      const key=metric.value,points=values(), valid=points.map(p=>p[key]).filter(Number.isFinite);
      // All wavelengths share the same metric-dependent scale.
      const peak=Math.max(0,...data.points.map(p=>p[key]).filter(Number.isFinite));
      ctx.fillStyle="#fff";ctx.fillRect(0,0,840,690);
      for(const p of points){
        ctx.fillStyle=p[key]==null?"#bcc5cd":color(Math.min(1,p[key]/(peak||1)));
        ctx.fillRect(106+p.ix*size,42+(data.size-1-p.iy)*size,size-1,size-1);
      }
      ctx.font="18px sans-serif";ctx.fillStyle="#34465a";ctx.textAlign="center";
      ctx.fillText("X "+data.unit,386,671);ctx.fillText("Y "+data.unit,106,25);
      for(const i of [0,(data.size-1)/2,data.size-1]){
        const v=num(data.extent*(2*i/(data.size-1)-1));
        ctx.textAlign="center";ctx.fillText(v,106+(i+.5)*size,631);
        ctx.textAlign="right";ctx.fillText(v,94,608-(i+.5)*size);
      }
      for(let i=0;i<=400;i++){ctx.fillStyle=color(i/400);ctx.fillRect(700,525-i,22,1);}
      ctx.fillStyle="#34465a";ctx.textAlign="left";
      for(let i=0;i<=4;i++)ctx.fillText(num(peak*i/4),730,530-100*i);
      title.textContent=wave.value+" nm · "+metric.selectedOptions[0].text+" · "+valid.length+"/"+points.length+" 有效场点";
      read(points.find(p=>p.ix===p.iy && p.ix===(data.size-1)/2));
    }
    canvas.onpointermove=e=>{const b=canvas.getBoundingClientRect();
      const i=Math.floor(((e.clientX-b.left)*840/b.width-106)/size);
      const j=data.size-1-Math.floor(((e.clientY-b.top)*690/b.height-42)/size);
      read(values().find(p=>p.ix===i&&p.iy===j));};
    wave.onchange=metric.onchange=draw;draw();
  } else {
    const spectrum=data.kind==="wave_rms_spectrum";
    const x=spectrum?[...data.wavelengths_nm].sort((a,b)=>a-b):data.focus_mm;
    for(const [key,label] of [["rms_waves","RMS λ"],["rms_nm","RMS nm"]]){
      const series=spectrum?[{name:data.field_deg+"°",y:x.map(w=>data.points.find(p=>p.wavelength_nm===w)?.[key]??null)}]:
        data.wavelengths_nm.map(w=>({name:w+" nm",y:data.points.filter(p=>p.wavelength_nm===w).map(p=>p[key]??null)}));
      chart(label+" / "+(spectrum?"波长 nm":"离焦 mm"),x,series,panel);
    }
  }
  const details=document.createElement("details"),summary=document.createElement("summary");
  summary.textContent="逐点有效瞳及波前数值";details.append(summary);
  analysisTable(header,rows.map(row=>row.map(v=>typeof v==="number"?num(v):v??"—")),details);
  panel.append(details);
}

function drawTransferAnalysis(panel,data) {
  const num=v=>v==null?"—":typeof v==="number"?Number(v.toPrecision(7)):v;
  const freq=data.frequencies_lp_mm;
  const sourceHeader=["离焦 mm","波长 nm","谱线权重","透过通量","有效权重","归一权重",
    "像面 X mm","像面 Y mm","偏移 X μm","偏移 Y μm","六角到达","六角发射","FFT 瞳到达","FFT 瞳发射","FFT 瞳网格","FFT 网格","Nyquist X lp/mm","Nyquist Y lp/mm","异常原因"];
  const sourceRow=(s,dz)=>[dz,s.wavelength_nm,s.spectral_weight,s.flux,s.weight,s.normalized_weight,
    s.image_x_mm,s.image_y_mm,s.dx_um,s.dy_um,s.arrived,s.launched,s.pupil_arrived,s.pupil_launched,s.pupil_grid,s.fft_grid,s.nyquist_x,s.nyquist_y,s.error??""];
  function sourceTable(rows,target) {
    analysisTable(sourceHeader,rows.map(row=>row.map(num)),target);
  }
  if(data.kind==="mtf3d"){
    if(data.error)panel.append(data.error);
    if(data.png){
      const img=document.createElement("img");img.src="data:image/png;base64,"+data.png;img.alt="三维 MTF 曲面";
      panel.append(img);
    }
    const rows=data.mtf2d.flatMap((line,j)=>line.map((v,i)=>[freq[i],freq[j],v]));
    panel.append(bar(data.rings+" 环 · FFT "+data.grid,
      control("导出三维 MTF CSV",()=>saveTableCsv("三维MTF",["fx lp/mm","fy lp/mm","MTF"],rows)),
      control("导出谱线权重与像移 CSV",()=>saveTableCsv("三维MTF-光谱",sourceHeader,data.sources.map(s=>sourceRow(s,0))))));
    const n=(freq.length-1)/2;
    chart("中心截面 MTF / lp/mm",freq,[
      {name:"X（弧矢）", y:data.mtf2d[n]},
      {name:"Y（子午）",y:data.mtf2d.map(line=>line[n])}],panel);
    sourceTable(data.sources.map(s=>sourceRow(s,0)),panel);
    return;
  }
  const samples=data.samples,dz=samples.map(r=>r.dz_mm);
  const rows=samples.flatMap(r=>freq.map((f,i)=>[r.dz_mm,f,r.mtf.T[i],r.mtf.S[i],r.error??""]));
  const sources=samples.flatMap(r=>(r.sources??[]).map(s=>sourceRow(s,r.dz_mm)));
  panel.append(bar(data.rings+" 环 · "+(data.kind==="geometric_focus_mtf"?"几何":"FFT "+data.grid),
    control("导出离焦 MTF CSV",()=>saveTableCsv(data.kind,["离焦 mm","频率 lp/mm","MTF T","MTF S","异常原因"],rows)),
    control("导出谱线权重与像移 CSV",()=>saveTableCsv(data.kind+"-光谱",sourceHeader,sources))));
  const pick=document.createElement("select"),frequency=document.createElement("select");
  samples.forEach((r,i)=>pick.add(new Option(num(r.dz_mm)+" mm",i)));
  freq.forEach((f,i)=>frequency.add(new Option(num(f)+" lp/mm",i)));
  pick.value=String(samples.findIndex(r=>r.dz_mm===0));frequency.value=String(freq.length-1);
  panel.append(bar("离焦位置",pick,"监测频率",frequency));
  const focusPlot=document.createElement("div"),freqPlot=document.createElement("div"),sourcesPanel=document.createElement("div");
  panel.append(focusPlot,freqPlot,sourcesPanel);
  function draw() {
    focusPlot.replaceChildren();freqPlot.replaceChildren();sourcesPanel.replaceChildren();
    const i=+frequency.value,r=samples[+pick.value];
    chart("MTF / 离焦 mm · "+num(freq[i])+" lp/mm",dz,["T","S"].map(k=>({name:k,y:samples.map(p=>p.mtf[k][i])})),focusPlot);
    chart("MTF / lp/mm · 像面移动 "+num(r.dz_mm)+" mm",freq,["T","S"].map(k=>({name:k,y:r.mtf[k]})),freqPlot);
    if(r.error)sourcesPanel.append(r.error);
    sourceTable((r.sources??[]).map(s=>sourceRow(s,r.dz_mm)),sourcesPanel);
  }
  pick.onchange=frequency.onchange=draw;draw();
  const table=document.createElement("details"),summary=document.createElement("summary");
  summary.textContent="全离焦位置的光谱权重、通光、像移";table.append(summary);
  sourceTable(sources,table);panel.append(table);
}


function drawEnergy(panel, data) {
  const c=data.energy_curves, q=data.summary;
  const sourceSeries=[{...c.total,wavelength_nm:null},...c.series];
  const label=s=>s.wavelength_nm==null?"多色合成":s.wavelength_nm+" nm";
  const series=key=>sourceSeries.map(s=>({name:label(s),y:s[key]}));
  const num=v=>Number.isFinite(v)?Number(v.toPrecision(7)):"—";
  panel.append(bar("视场 "+data.field_deg+"° · "+(data.reference_nm==null?"综合质心":data.reference_nm+" nm 主光线")+
    " · 圈半径 "+num(data.radius_um)+" μm · 分箱 "+num(data.bin_width_um)+" μm",
    control("导出圈入能量 CSV",()=>saveTableCsv(data.kind+"-EE",
      ["半径 μm",...sourceSeries.map(label)],c.radius_um.map((r,i)=>[r,...sourceSeries.map(s=>s.encircled[i])]))),
    control("导出线扩散 CSV",()=>saveTableCsv(data.kind+"-LSF",
      ["位置 μm","箱左 μm","箱右 μm",...sourceSeries.flatMap(s=>[label(s)+" S /μm",label(s)+" T /μm",...(data.source_width_um?[label(s)+" 扩展 S /μm",label(s)+" 扩展 T /μm"]:[])])],
      c.position_um.map((x,i)=>[x,c.bin_edges_um[i],c.bin_edges_um[i+1],...sourceSeries.flatMap(s=>[s.lsf_s[i],s.lsf_t[i],...(data.source_width_um?[s.extended_s[i],s.extended_t[i]]:[])])])))));
  chart("圈入能量 · 到达能量比例 / 半径 μm",c.radius_um,series("encircled"),panel);
  chart("弧矢 S 线扩散 · 能量密度 / μm",c.position_um,series("lsf_s"),panel);
  chart("子午 T 线扩散 · 能量密度 / μm",c.position_um,series("lsf_t"),panel);
  if(data.source_width_um){
    chart("均匀线源 S · "+data.source_width_um+" μm · 能量密度 / μm",c.position_um,series("extended_s"),panel);
    chart("均匀线源 T · "+data.source_width_um+" μm · 能量密度 / μm",c.position_um,series("extended_t"),panel);
  }
  const fields=["r50_um","r80_um","r90_um","r95_um","r99_um","circle_fraction","strip_s_fraction","strip_t_fraction",...(data.source_width_um?["extended_strip_s_fraction","extended_strip_t_fraction"]:[])];
  const headings=["谱线","到达/发射","谱线权重","透过通量","合成权重","质心 S 偏移 μm","质心 T 偏移 μm","R50 μm","R80 μm","R90 μm","R95 μm","R99 μm","圈内比例","S 条带内比例","T 条带内比例",...(data.source_width_um?["扩展源 S 条带比例","扩展源 T 条带比例"]:[]),"FFT 完整窗内半径 μm","备注"];
  const rows=[["多色合成","—","—",num(q.transmitted_fraction),1,"—","—",...fields.map(k=>num(q[k])),num(q.common_window_circle_radius_um),""],
    ...data.sources.map(s=>[s.wavelength_nm+" nm",s.arrived+" / "+s.launched,num(s.spectral_weight),num(s.flux),num(s.normalized_weight),num(s.center_dx_um),num(s.center_dy_um),...fields.map(k=>num(s[k])),num(s.window_circle_radius_um),s.error??""])];
  analysisTable(headings,rows,panel);
  panel.append("圈内能量 / 入射归一："+num(q.incident_circle_fraction)+"；绝对光功率需给定入射功率。");
  if(data.source_width_um) panel.append("等效线源条带内比例 S / T："+num(q.extended_strip_s_fraction)+" / "+num(q.extended_strip_t_fraction));
  if(q.common_window_circle_radius_um!=null) panel.append("共同 FFT 窗内完整圆半径："+num(q.common_window_circle_radius_um)+" μm。"+(data.radius_um>q.common_window_circle_radius_um?"计算圈超出至少一色窗口，圈入结果仅计入实际窗口内像素。":"仍不计采样窗口外衍射尾部。"));
  panel.append(bar(control("导出能量指标与通量 CSV",()=>saveTableCsv(data.kind+"-summary",headings,rows))));
}

function drawPupilBoundary(panel,data) {
  const pick=document.createElement("select"), plot=document.createElement("figure");
  const rays=document.createElement("details"), title=document.createElement("summary");
  const num=v=>typeof v==="number"?Number(v.toPrecision(7)):v??"—";
  const labels={inner:"内缘",outer:"外缘",nominal:"单位瞳边缘",center:"中心"};
  const summary=["视场 °","通光面积比","VCX","VCY","VDX","VDY","中心残差 μm","边缘最大残差 μm","初采样数","初采样首截光面 / 条数","总追迹数","状态"];
  const stats=f=>[f.field_deg,f.area_fraction,f.factors?.vcx,f.factors?.vcy,f.factors?.vdx,f.factors?.vdy,
    f.center?.aim_error_um,f.max_edge_error_um,f.sampled,
    Object.entries(f.first_clips??{}).map(([s,n])=>"S"+s+" × "+n).join("、")||"—",f.launched,
    f.error??(f.simple?"单一外缘":f.edges.length?"中心遮挡或多段通光":"采样未发现通光")];
  const header=["位置","方位 °","归一化半径","截光面","入瞳 X mm","入瞳 Y mm","残差 μm","Px","Py","半径区间宽",
    "光阑 X mm","光阑 Y mm","目标 X mm","目标 Y mm","ΔX mm","ΔY mm","入射 L","入射 M","入射 N","像面 X mm","像面 Y mm"];
  const row=r=>[labels[r.kind],r.azimuth_deg,r.radius,r.blocking_surface,...r.pupil_mm,r.aim_error_um,
    r.px,r.py,r.bracket_width,...r.stop_mm,...r.target_mm,...r.residual_mm,...r.incoming_lmn,...r.image_mm];
  const records=f=>f.center?[{...f.center,kind:"center",radius:0},...f.edges]:f.edges;
  function exportAll() {
    const meta=[data.wavelength_nm,data.aiming,data.stop,data.stop_scale_mm,data.epd_mm,data.pupil_z_mm,
      data.spokes,data.rings,data.tolerance];
    const rows=data.fields.flatMap(f=>{
      const prefix=[...meta,...stats(f)], list=records(f);
      return list.length?list.map(r=>[...prefix,...row(r)]):[[...prefix,...Array(header.length).fill(null)]];
    });
    saveTableCsv("有效入瞳-"+data.wavelength_nm+"nm",
      ["波长 nm","瞄准","光阑面","目标半径 mm","EPD mm","入瞳 Z mm","方位数","径向分段","容差",...summary,...header],rows);
  }
  pick.setAttribute("aria-label","入瞳视场");
  data.fields.forEach((f,i)=>pick.add(new Option(f.field_deg+"°",i)));
  panel.append(bar(pick,data.wavelength_nm+" nm · "+data.aiming+" · 光阑 S"+data.stop+" · 目标半径 "+
    num(data.stop_scale_mm)+" mm · 入瞳 Z "+num(data.pupil_z_mm)+" mm · "+data.spokes+" 方位 × "+data.rings+
    " 环 · 容差 "+data.tolerance,control("全部光线 CSV",exportAll)));
  analysisTable(summary,data.fields.map(f=>stats(f).map(num)),panel);
  panel.append(plot,rays);

  function draw() {
    const f=data.fields[+pick.value], list=records(f);
    plot.replaceChildren();
    rays.hidden=!list.length;
    if (!list.length) {plot.append(f.error??"此视场的采样光线全部被挡。");return;}
    title.textContent="视场 "+f.field_deg+"° · 查看 "+list.length+" 条光线";
    rays.replaceChildren(title);
    analysisTable(header,list.map(r=>row(r).map(num)),rays);
    const canvas=document.createElement("canvas"), caption=document.createElement("figcaption");
    canvas.width=800; canvas.height=600; canvas.className="fieldMap";
    caption.textContent="虚线为近轴入瞳（直径 "+num(data.epd_mm)+" mm）　蓝色为外缘　橙色为内缘　绿色为中心光线";
    plot.append(caption,canvas);
    const ctx=canvas.getContext("2d"), half=data.epd_mm/2;
    const limit=list.reduce((max,r)=>Math.max(max,...r.pupil_mm.map(Math.abs)),half);
    const scale=246/limit, x=r=>400+scale*r.pupil_mm[0], y=r=>284-scale*r.pupil_mm[1];
    ctx.fillStyle="#fff";ctx.fillRect(0,0,800,600);
    ctx.font="17px sans-serif";ctx.fillStyle="#354d64";
    ctx.strokeStyle="#dce5ed";ctx.beginPath();
    for (const t of [-1,-0.5,0,0.5,1]) {
      const offset=t*246, tick=String(num(t*limit));
      ctx.moveTo(400+offset,38);ctx.lineTo(400+offset,530);
      ctx.moveTo(154,284-offset);ctx.lineTo(646,284-offset);
      ctx.textAlign="center";ctx.fillText(tick,400+offset,554);
      ctx.textAlign="right";ctx.fillText(tick,143,290-offset);
    }
    ctx.stroke();ctx.textAlign="center";ctx.fillText("X / mm",400,586);ctx.fillText("Y / mm",154,22);
    if (f.simple) {
      ctx.beginPath();
      f.edges.forEach((r,i)=>i?ctx.lineTo(x(r),y(r)):ctx.moveTo(x(r),y(r)));
      ctx.closePath();ctx.fillStyle="#d9effa";ctx.fill();ctx.strokeStyle="#1674ae";ctx.lineWidth=2;ctx.stroke();
    }
    ctx.strokeStyle="#687582";ctx.setLineDash([6,5]);ctx.beginPath();
    ctx.arc(400,284,half*scale,0,2*Math.PI);ctx.stroke();ctx.setLineDash([]);
    for (const r of list) {
      ctx.fillStyle=r.kind==="center"?"#15835b":r.kind==="inner"?"#ce5c12":"#005d9c";
      ctx.beginPath();ctx.arc(x(r),y(r),r.kind==="center"?5:3,0,2*Math.PI);ctx.fill();
    }
  }
  pick.onchange=draw;
  draw();
}

"use strict";
const engineeringGroups = {
  "光线与场": {
    cardinal_points:"光学基点 · XZ / YZ",
    working_fno:"入瞳与工作 F/#",
    object_cone:"物方光锥 · 发射角、权重与落点",
    field_map:"二维视场 · RMS、通光与几何 / FFT MTF", focus_spots:"离焦点列图", grid_distortion:"网格畸变", angle_height:"入射角与瞳高",
    vignetting:"有效入瞳与渐晕", pupil:"光瞳像差", yybar:"Y–Ybar 近轴图", seidel:"赛德尔逐面贡献",
    yni:"YNI 冷反射贡献", axial_color:"多波长轴向色焦移",
    spectrum:"RMS、MTF 与透过通量随波长", rms_field:"RMS 随视场 · 光斑与波前", wave_field:"RMS 波前随视场",
    wave_rms_spectrum:"波前 RMS 随波长", wave_rms_focus:"波前 RMS 离焦", wave_rms_map:"波前 RMS 二维场分布",
  },
  "衍射与传递": {
    fft_sections:"FFT 截面、线扩散、边缘扩散与能量", huygens:"惠更斯 PSF、截面与能量",
    huygens_mtf:"惠更斯 MTF",
    huygens_focus_mtf:"惠更斯离焦 MTF", huygens_field_mtf:"惠更斯 MTF 随视场",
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
const huygensScans=["huygens_mtf","huygens_focus_mtf","huygens_field_mtf"];
const huygensViews=["huygens",...huygensScans];
const engineeringInputs = {
  last_surface:["cardinal_points","末面（0 表示最后一面）",0],
  first_surface:["cardinal_points","首面",1],
  huygens_pupil:[huygensViews,"惠更斯瞳面点数 / 轴",48],
  huygens_image:[huygensViews,"像面点数 / 轴",96],
  huygens_pitch_um:[huygensViews,"像面间距 μm（0 自动）",0],
  huygens_all:[huygensScans,"全部谱线（取消后用工作谱线）",true],
  huygens_all_fields:["huygens_mtf","全部系统视场",true],
  field_points:["huygens_field_mtf","视场点数（0 原场点）",0],
  ...Object.fromEntries(Object.entries(pupilControls).map(([key,[title,value]])=>[key,["vignetting",title,value]])),
  energy_radius_um:[[...energyViews],"圈半径 / 显示半宽 μm（0 自动）",0],
  energy_bins:[[...energyViews],"线扩散分箱数",401],
  source_width_um:[[...energyViews],"等效线源宽 μm（0 点源）",0],
  map_size:[["field_map","wave_rms_map"],"每轴点数（奇数）",9],
  frequency_samples:[["poly_focus_mtf","geometric_focus_mtf","mtf3d",...huygensScans],"频率采样点数",51],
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
  energyReference.onchange = () => { $("spotRefWave").disabled=energyReference.value==="centroid"; analysisConditionChanged("工程分析参考已改变"); };
  for (const [id, [,name,value]] of Object.entries(engineeringInputs)) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    if(typeof value==="boolean")Object.assign(input,{id,type:"checkbox",checked:value});
    else Object.assign(input, {id,type:"number",step:"any",value});
    if (id==="first_surface" || id==="last_surface") Object.assign(input,{min:value,step:1,required:true});
    if(pupilControls[id]){
      const [,,min,max,step]=pupilControls[id];
      Object.assign(input,{min,max,step,required:true});
    }
    label.hidden = true;
    label.append(name + " ", input);
    $("footLabel").after(label);
    input.oninput = () => {
      analysisConditionChanged("工程分析参数已改变");
    };
  }
}
function engineeringOptions(view) {
  $("energy_reference").parentElement.hidden = !energyViews.has(view);
  if(energyViews.has(view)){ $("spotRefWaveLabel").hidden=false; $("spotRefWave").disabled=$("energy_reference").value==="centroid"; }
  for (const [id,[kind]] of Object.entries(engineeringInputs))
    $(id).parentElement.hidden = Array.isArray(kind) ? !kind.includes(view) : kind !== view;
  if (!engineeringViews.has(view)) return;
  $("angle").hidden = !energyViews.has(view) && !["object_cone","poly_mtf","fft_sections","huygens","huygens_mtf","huygens_focus_mtf","geometric_mtf","jones","angle_height","scatter","wave_rms_spectrum","wave_rms_focus","poly_focus_mtf","geometric_focus_mtf","mtf3d"].includes(view);
  $("footLabel").hidden = !["glass_dispersion","internal_transmission","coating_angle","coating_spectrum","surface","angle_height","scatter"].includes(view);
  const focus = ["wave_rms_focus","poly_focus_mtf","geometric_focus_mtf","huygens_focus_mtf"].includes(view);
  $("spanLabel").hidden = !focus && view !== "focus_spots";
  $("stepLabel").hidden = !focus;
  $("tiltLabel").hidden = !view.startsWith("wave_rms_");
}
function engineeringParams(view) {
  if(view==="working_fno")return {kind:view,line:+$("line").value};
  if(view==="cardinal_points"){
    if(!$("first_surface").checkValidity()||!$("last_surface").checkValidity())
      throw Error("请填写整数面号，首面从 1 开始，末面填 0 可取镜头末面。");
    const first=$("first_surface").valueAsNumber,last=$("last_surface").valueAsNumber;
    return {kind:view,line:+$("line").value,first_surface:first,last_surface:last===0?$("rows").rows.length:last};
  }
  const args = {kind:view, line:+$("line").value, rings:$("rings").valueAsNumber, grid:+$("grid").value};
  if(view==="rms_field"||view==="mtf_field")args.field_points=17;
  if(!["fft_sections","poly_mtf","mtf_field","spectrum","field_map","diffraction_energy","poly_focus_mtf","mtf3d"].includes(view))delete args.grid;
  if(["glass_dispersion","internal_transmission","surface","coating_angle","coating_spectrum","gaussian",
      "grid_distortion","angle_height","jones","yybar","fft_sections","pupil","huygens","seidel","yni"].includes(view))delete args.rings;
  if (!$("angle").hidden) args.field_deg = +$("angle").value;
  if (!$("footLabel").hidden) args.surface = +$("footSurface").value;
  if (!$("spanLabel").hidden) args.half_span_mm = $("span").valueAsNumber;
  if (!$("stepLabel").hidden) args.steps = $("steps").valueAsNumber;
  if (energyViews.has(view)) {args.energy_reference = $("energy_reference").value; args.line=+$("spotRefWave").value;}
  if (view.startsWith("wave_rms_")) args.remove_tilt = $("removeTilt").checked;
  if (["poly_mtf","geometric_mtf","spectrum","mtf_field","field_map","poly_focus_mtf","geometric_focus_mtf","mtf3d",...huygensScans].includes(view)) args.frequency = $("frequency").valueAsNumber;
  for (const [id,[kind]] of Object.entries(engineeringInputs))
    if (Array.isArray(kind) ? kind.includes(view) : view === kind)
      args[id] = $(id).type==="checkbox"?$(id).checked:$(id).valueAsNumber;
  return args;
}

function densityMap(title, values, logarithmic, peak = 1, panel=$("diagnostic"), offset=0, pitch=null) {
  const figure = document.createElement("figure");
  const caption = document.createElement("figcaption");
  caption.textContent = title;
  const cols = values[0]?.length || 1, rows = values.length || 1;
  const aspect = pitch ? (cols*pitch[0])/(rows*pitch[1]) : cols/rows;
  const plotW = aspect >= 1 ? 420 : Math.max(160, Math.round(420*aspect));
  const plotH = aspect >= 1 ? Math.max(160, Math.round(420/aspect)) : 420;
  const padL = Math.round((520 - plotW) / 2), padT = 24;
  const canvas = document.createElement("canvas");
  canvas.width = 520;
  canvas.height = padT + plotH + 74;
  canvas.className = "psf";
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const off = document.createElement("canvas");
  off.width = cols; off.height = rows;
  const octx = off.getContext("2d");
  const image = octx.createImageData(cols, rows);
  const colorRgb = k => {
    const t = Math.max(0, Math.min(1, k));
    return [Math.round(255*t), Math.round(230*Math.sqrt(t)), Math.round(55+185*Math.sin(Math.PI*t))];
  };
  values.forEach((row, y) => row.forEach((v, x) => {
    if(!Number.isFinite(v)) return;
    const k = logarithmic ? Math.log1p(9999*Math.max(0,v)/(peak||1))/Math.log(10000) : (v-offset)/(peak||1);
    const [R, G, B] = colorRgb(k);
    const j = 4*((rows-1-y)*cols+x);
    image.data.set([R, G, B, 255], j);
  }));
  octx.putImageData(image, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(off, padL, padT, plotW, plotH);
  ctx.strokeStyle = "#cbd5e1"; ctx.lineWidth = 1;
  ctx.strokeRect(padL, padT, plotW, plotH);
  // Bottom colorbar
  const barY = padT + plotH + 22, barW = 400, barX = 60;
  for(let i = 0; i <= 200; i++){
    const [R, G, B] = colorRgb(i/200);
    ctx.fillStyle = `rgb(${R},${G},${B})`;
    ctx.fillRect(barX + i*2, barY, 2.5, 10);
  }
  ctx.strokeStyle = "#cbd5e1"; ctx.strokeRect(barX, barY, barW, 10);
  ctx.font = "15px sans-serif"; ctx.fillStyle = "#254762"; ctx.textAlign = "center";
  const loVal = logarithmic ? 0 : offset, hiVal = logarithmic ? peak : offset + peak;
  const midVal = logarithmic ? (Math.pow(10000, 0.5)-1)/9999 * peak : (loVal + hiVal)/2;
  ctx.fillText(Number(loVal.toPrecision(4)), barX, barY + 28, 120);
  ctx.fillText(Number(midVal.toPrecision(4)), barX + barW/2, barY + 28, 120);
  ctx.fillText(Number(hiVal.toPrecision(4)), barX + barW, barY + 28, 120);
  const readout = document.createElement("output");
  canvas.onpointermove = e => {
    const r = canvas.getBoundingClientRect();
    const cx = (e.clientX-r.left)*canvas.width/r.width;
    const cy = (e.clientY-r.top)*canvas.height/r.height;
    if(cx < padL || cx > padL+plotW || cy < padT || cy > padT+plotH){ readout.textContent = ""; return; }
    const x = Math.max(0, Math.min(cols-1, Math.floor((cx-padL)*cols/plotW)));
    const y = Math.max(0, Math.min(rows-1, rows-1-Math.floor((cy-padT)*rows/plotH)));
    readout.textContent = " X " + x + "　Y " + y + "　" + (values[y]?.[x]?.toPrecision(7) ?? "");
  };
  figure.append(caption,canvas,readout);
  panel.append(figure);
}
function drawSmoothFieldGrid(ctx, n, gridVals, left, top, width, height, colorHsl) {
  const hslToRgb = (h, s, l) => {
    const c = (1-Math.abs(2*l-1))*s, x = c*(1-Math.abs(((h/60)%2+2)%2-1)), m = l-c/2;
    let r=0, g=0, b=0; const hh = ((h%360)+360)%360;
    if(hh<60){r=c;g=x;}else if(hh<120){r=x;g=c;}else if(hh<180){g=c;b=x;}
    else if(hh<240){g=x;b=c;}else if(hh<300){r=x;b=c;}else{r=c;b=x;}
    return [Math.round((r+m)*255), Math.round((g+m)*255), Math.round((b+m)*255)];
  };
  const R = 160;
  const off = document.createElement("canvas");
  off.width = R; off.height = R;
  const octx = off.getContext("2d");
  const img = octx.createImageData(R, R);
  for(let py = 0; py < R; py++){
    const gy = (1 - (py + 0.5) / R) * (n - 1);
    const y0 = Math.max(0, Math.min(n - 1, Math.floor(gy)));
    const y1 = Math.min(n - 1, y0 + 1), fy = gy - y0;
    for(let px = 0; px < R; px++){
      const gx = ((px + 0.5) / R) * (n - 1);
      const x0 = Math.max(0, Math.min(n - 1, Math.floor(gx)));
      const x1 = Math.min(n - 1, x0 + 1), fx = gx - x0;
      const samples = [
        [gridVals[y0]?.[x0], (1-fx)*(1-fy)],
        [gridVals[y0]?.[x1], fx*(1-fy)],
        [gridVals[y1]?.[x0], (1-fx)*fy],
        [gridVals[y1]?.[x1], fx*fy],
      ];
      let wSum = 0, vSum = 0;
      for(const [v, w] of samples) if(Number.isFinite(v)){ wSum += w; vSum += v * w; }
      const idx = (py * R + px) * 4;
      if(wSum < 0.25){
        img.data.set([188, 197, 205, 255], idx);
      } else {
        const [h, s, l] = colorHsl(vSum / wSum);
        const [r, g, b] = hslToRgb(h, s, l);
        img.data.set([r, g, b, 255], idx);
      }
    }
  }
  octx.putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(off, left, top, width, height);
}
function drawEngineering(data,panel=$("diagnostic"),title=$("view").selectedOptions[0].text,style={}) {
  if(data.field_number!=null&&data.kind!=="object_cone")
    panel.append(bar(opticalFieldLabel(data),data.field_x&&!data.kind.startsWith("wave_rms_")?"像面 Y (T) / X (S)":""));
  panel.append(data.note || "");
  if (data.kind==="cardinal_points") return drawCardinalPoints(data,panel);
  if (data.kind==="working_fno") return drawWorkingFno(data,panel);
  if (energyViews.has(data.kind)) return drawEnergy(panel,data);
  if (data.kind==="object_cone") return drawCone(panel,data);
  if (data.kind==="vignetting") return drawPupilBoundary(panel,data);
  if (data.kind==="field_map") return drawFieldMap(panel,data);
  if (data.kind.startsWith("wave_rms_")) return drawWaveDistribution(panel,data);
  if (["poly_focus_mtf","geometric_focus_mtf","mtf3d",...huygensScans].includes(data.kind)) return drawTransferAnalysis(panel,data);
  if (data.kind==="axial_color") return drawAxialColor(panel,data);
  if (data.kind==="yni") {
    chart("近轴 YNI mm / 面号",data.yni.map(r=>r.surface),[{name:"YNI",y:data.yni.map(r=>r.yni_mm)}],panel);
    return showYniTable(panel,data.yni,data.wavelength_nm);
  }
  if (data.seidel) showSeidelTable(panel,data.seidel,data.wavelength_nm);
  if (data.pupil_peaks) {
    const valid=n=>n+" / "+data.section_points;
    analysisTable(["视场 °","PUPX %","X 有效点","PUPY %","Y 有效点"],
      data.pupil_peaks.map(p=>[p.field_deg,p.PUPX?.toPrecision(7)??"—",valid(p.x_valid),
        p.PUPY?.toPrecision(7)??"—",valid(p.y_valid)]),panel);
  }
  if (data.png) {
    const img = document.createElement("img");
    img.src = "data:image/png;base64," + data.png;
    img.alt = title??$("view").selectedOptions[0].text;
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
  if(data.kind==="huygens" && data.sampling){
    const s=data.sampling;
    analysisTable(["积分","瞳面有效 / 采样","像面间距 μm","窗口宽 μm","边缘能量占比","参考截止 lp/mm","奈奎斯特 lp/mm"],
      [[s.integrator,s.pupil_arrived+" / "+s.pupil_launched,fmt(s.pixel_um[0],6),fmt(s.window_um,4),
        fmt(100*s.edge_fraction,4)+"%",fmt(s.reference_cutoff_lp_mm,3),fmt(s.nyquist_lp_mm,3)]],panel);
    if(s.cutoff_x_lp_mm!=null){
      opticalTable(panel,"双轴采样 · "+data.wavelength_nm+" nm · "+opticalFieldLabel(data),
        ["参考球采样半径 mm","X 估计带宽 lp/mm","Y 估计带宽 lp/mm","相邻 OPD 最大差 λ","混叠风险"],
        [[s.reference_radius_mm,s.cutoff_x_lp_mm,s.cutoff_y_lp_mm,s.max_step_waves,s.undersampled?"有":"无"]]);
    }
    if(s.cone_sampling)opticalTable(panel,"物方光锥 · "+coneSamplingLabel(s.cone_sampling),
      ["半锥角 °","通光立体角占比","参考球通光面积估计 mm²"],
      [[s.half_angle_deg,s.passed_weight,s.reference_area_mm2]]);
  }
  if (data.image) {
    densityMap("PSF · 对数显示 · 像素 " + data.pixel_um.map(v => fmt(v,5)).join(" × ") + " μm", data.image,true,1,panel,0,data.pixel_um);
    densityMap("二维 MTF · 线性 0–1 · 中心为零频 · 采样间隔 " +
      data.frequency_pitch.map(v => fmt(v,3)).join(" × ") + " lp/mm", data.mtf2d,false,1,panel,0,data.frequency_pitch);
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
  for (const c of data.curves ?? []) chart(c.title,c.x,c.series,panel,null,style);
  if(data.rows){
    const rows=data.rows.map(row=>row.map(v=>Number.isFinite(v)?Number(v.toPrecision(8)):v??"—"));
    if(data.kind==="mtf_field")
      opticalTable(panel,"FFT MTF 随视场 · "+data.wavelength_nm+" nm · "+data.frequency+" lp/mm",data.columns,data.rows);
    else if(data.kind==="rms_field"||data.kind==="surface")
      opticalTable(panel,data.kind==="rms_field"?"RMS 随视场":"S"+data.surface+" 表面截面",data.columns,rows);
    else analysisTable(data.columns,rows,panel);
  }
}

function workingFnoTables(data){
  const span=data.wavelength_nm+" nm · S"+data.stop_surface+" 光阑";
  const names={float_by_stop_size:"光阑浮动",EPD:"入瞳直径",objectNA:"物方 NA",objectCone:"物方锥角",
    imageFNO:"像方 F/#",workingFNO:"近轴工作 F/#"};
  const distance=data.object_distance_mm==null?"物距 ∞":"物距 "+data.object_distance_mm+" mm";
  const target=data.fno_target==null?"":" "+data.fno_target+(data.fno_axis?" · "+data.fno_axis.toUpperCase()+"Z":"")+" @ "+data.aperture_reference_nm+" nm";
  return [
    ["近轴 · "+span+" · "+names[data.aperture_type]+target+" · "+distance,
      ["方向","入瞳直径 mm","入瞳位置 mm","光阑投影直径 mm","有效焦距 mm","像方 F/#","边缘斜率","近轴工作 F/#"],
      ["x","y"].map(key=>{
        const a=data.axes[key];
        return [key.toUpperCase()+"Z",a.epd_mm,a.epl_mm,a.projected_stop_mm,a.efl_mm,a.image_fno,a.marginal_slope,a.paraxial_working_fno];
      })],
    ["实光线 · "+span+" · "+textAimLabel(data.aiming),
      ["视场","工作 F/# · X","工作 F/# · Y","工作 F/# · 四边缘","说明"],
      data.fields.map(f=>[opticalFieldLabel(f),f.x,f.y,f.working_fno,f.error])],
    ["光线明细 · "+span,
      ["视场","光线","光阑 X mm","光阑 Y mm","像方 L","像方 M","像方 N","与主光线夹角 °","NA"],
      data.fields.flatMap(f=>f.rays.map(r=>[opticalFieldLabel(f),r.ray,...(r.stop_mm??[null,null]),
        ...(r.lmn??[null,null,null]),r.angle_deg,r.na]))]
  ];
}

function drawWorkingFno(data,panel){
  const [axes,fields,rays]=workingFnoTables(data);
  opticalTable(panel,...axes);
  opticalTable(panel,...fields);
  if(data.fields.length>1){
    const rows=data.fields;
    const xy=rows.some(r=>r.field_x);
    chart(xy?"工作 F/# · 视场序号":"工作 F/# 随视场变化 · "+(rows[0].field_unit??"°"),rows.map((f,i)=>xy?i+1:f.field_deg),
      [["X","x"],["Y","y"],["四边缘","working_fno"]].map(([name,key])=>({name,y:rows.map(f=>f[key])})),panel);
  }
  if(rays[2].length){
    const details=document.createElement("details");
    details.append(reportElement("summary","主光线与边缘光线 · 光阑交点和像方方向"));
    opticalTable(details,...rays);
    panel.append(details);
  }
}

function drawCardinalPoints(data,panel) {
  const {first_surface:first,last_surface:last,axes:{x,y}}=data;
  const span="S"+first+"–S"+last+" · "+data.wavelength_nm+" nm";
  const planes={focal:"焦面 F",principal:"主面 H",nodal:"节点 N",anti_principal:"反主面",anti_nodal:"反节点"};
  const pair=(axis,key)=>[axis.planes?.[key].object_mm,axis.planes?.[key].image_mm];
  const rows=[
    ["折射率",data.n_in,data.n_out,data.n_in,data.n_out],
    ["有效焦距 mm",x.object_efl_mm,x.efl_mm,y.object_efl_mm,y.efl_mm],
    ...Object.entries(planes).map(([key,label])=>[label+" mm",...pair(x,key),...pair(y,key)])
  ];
  panel.append(reportElement("p","面段长度 "+fmt(data.length_mm,5)+" mm · "+data.engine));
  opticalTable(panel,"光学基点 · "+span,
    ["参数","XZ 物方","XZ 像方","YZ 物方","YZ 像方"],rows);
  panel.append(reportElement("small","有效焦距从对应主面量起。焦面行的像方距离为后焦距。"));
  const details=document.createElement("details");
  details.append(reportElement("summary","矩阵核对 · 光线高度 h 与约化斜率 n·u"));
  opticalTable(details,"近轴传递矩阵 · "+span,["方向","来源","A","B mm","C /mm","D","无焦或近无焦"],
    [["XZ",x],["YZ",y]].flatMap(([axis,row])=>[
      [axis,"Optiland",...row.abcd.flat(),row.afocal?"是":"否"],
      [axis,"本地逐面",...row.local_abcd.flat(),row.afocal?"是":"否"]
    ]));
  panel.append(details);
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
    const gridVals=Array.from({length:data.size},()=>Array(data.size).fill(NaN));
    for(const p of points)if(p[key]!=null)gridVals[p.iy][p.ix]=Math.min(1,p[key]/(peak||1));
    drawSmoothFieldGrid(ctx,data.size,gridVals,106,42,560,560,t=>[218-193*t,0.73,0.31+0.24*t]);
    ctx.strokeStyle="#cbd5e1";ctx.lineWidth=1;ctx.strokeRect(106,42,560,560);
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
  const header=["波长 nm",...(map?["X "+data.unit,"Y "+data.unit]:["场号","视场 X","视场 Y","单位","离焦 mm"]),
    "RMS λ","RMS nm","PV λ","到达","发射","通量","异常原因"];
  const rows=data.points.map(p=>[p.wavelength_nm,...(map?[p.x,p.y]:[data.field_number,data.field_x,p.field_deg,data.field_unit,p.dz_mm]),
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
      const gridVals=Array.from({length:data.size},()=>Array(data.size).fill(NaN));
      for(const p of points)if(p[key]!=null)gridVals[p.iy][p.ix]=Math.min(1,p[key]/(peak||1));
      drawSmoothFieldGrid(ctx,data.size,gridVals,106,42,560,560,t=>[218-193*t,0.73,0.31+0.24*t]);
      ctx.strokeStyle="#cbd5e1";ctx.lineWidth=1;ctx.strokeRect(106,42,560,560);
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
      const series=spectrum?[{name:opticalFieldLabel(data),y:x.map(w=>data.points.find(p=>p.wavelength_nm===w)?.[key]??null)}]:
        data.wavelengths_nm.map(w=>({name:w+" nm",y:data.points.filter(p=>p.wavelength_nm===w).map(p=>p[key]??null)}));
      chart(label+" / "+(spectrum?"波长 nm":"离焦 mm"),x,series,panel);
    }
  }
  const details=document.createElement("details"),summary=document.createElement("summary");
  summary.textContent="逐点有效瞳及波前数值";details.append(summary);
  analysisTable(header,rows.map(row=>row.map(v=>typeof v==="number"?num(v):v??"—")),details);
  panel.append(details);
}

function mtfFrequencyReadout(panel,frequencies,render) {
  const select=document.createElement("select"),readings=document.createElement("div");
  frequencies.forEach((f,i)=>select.add(new Option(Number(f.toPrecision(8))+" lp/mm",i)));
  select.selectedIndex=frequencies.length-1;
  select.onchange=()=>{readings.replaceChildren();render(select.selectedIndex,readings);};
  panel.append(bar("读数频率",select),readings);
  select.onchange();
}

function drawTransferAnalysis(panel,data) {
  const num=v=>v==null?"—":typeof v==="number"?Number(v.toPrecision(7)):v;
  const freq=data.frequencies_lp_mm;
  const huygens=huygensScans.includes(data.kind),field=data.sweep==="field_deg";
  const points=data.kind==="huygens_mtf", fieldUnit=data.samples?.[0]?.field_unit??"°";
  const axis=points?"视场":field?"视场 "+fieldUnit:"离焦 mm",unit=field?fieldUnit:" mm";
  const numbered=points||data.field_number!=null||huygens&&!field;
  const scan=!points&&data.kind!=="mtf3d";
  const positionHeader=[...(scan?[axis]:[]),...(numbered?["场号","视场 X","视场 Y","视场单位"]:[])];
  const positionRow=(pos,r=data)=>[...(scan?[pos]:[]),
    ...(numbered?[r.field_number,r.field_x,r.field_deg,r.field_unit]:[])];
  const dual=huygens&&data.samples.some(r=>r.sources?.some(s=>s.cutoff_x_lp_mm!=null));
  const cone=huygens&&data.samples.some(r=>r.sources?.some(s=>s.cone_sampling));
  const sourceHeader=[...positionHeader,"波长 nm","谱线权重","透过通量","有效权重","归一权重",
    "像面 X mm","像面 Y mm","偏移 X μm","偏移 Y μm","六角到达","六角发射","积分瞳到达","积分瞳采样","瞳面网格",
    ...(huygens?["积分器","像面网格","像面间距 μm","窗口宽 μm","外圈能量占比","频率间隔 lp/mm","参考截止 lp/mm","混叠风险",dual?"Y 入瞳 mm":"入瞳 mm"]:["FFT 网格"]),
    ...(dual?["参考球采样半径 mm","X 估计带宽 lp/mm","Y 估计带宽 lp/mm","相邻 OPD 最大差 λ"]:[]),
    ...(cone?["光锥采样","半锥角 °","通光立体角占比","参考球通光面积估计 mm²"]:[]),
    "Nyquist X lp/mm","Nyquist Y lp/mm","异常原因"];
  const sourceRow=(s,pos,r)=>[...positionRow(pos,r),s.wavelength_nm,s.spectral_weight,s.flux,s.weight,s.normalized_weight,
    s.image_x_mm,s.image_y_mm,s.dx_um,s.dy_um,s.arrived,s.launched,s.pupil_arrived,s.pupil_launched,s.pupil_grid,
    ...(huygens?[s.integrator,s.image_grid,s.pixel_x_um,s.window_um,s.edge_fraction,s.frequency_step_lp_mm,
      s.reference_cutoff_lp_mm,s.undersampled==null?null:s.undersampled?"有":"无",s.epd_mm]:[s.fft_grid]),
    ...(dual?[s.reference_radius_mm,s.cutoff_x_lp_mm,s.cutoff_y_lp_mm,s.max_step_waves]:[]),
    ...(cone?[s.cone_sampling,s.half_angle_deg,s.passed_weight,s.reference_area_mm2]:[]),
    s.nyquist_x,s.nyquist_y,s.error??""];
  function sourceTable(rows,target) {
    analysisTable(sourceHeader,rows.map(row=>row.map(num)),target);
  }
  if(data.kind==="mtf3d"){
    if(data.error)panel.append(data.error);
    if(data.png){
      const img=document.createElement("img");img.src="data:image/png;base64,"+data.png;img.alt="三维 MTF 曲面";
      panel.append(img);
    }
    const rows=data.mtf2d.flatMap((line,j)=>line.map((v,i)=>[...positionRow(),freq[i],freq[j],v]));
    panel.append(bar(data.rings+" 环 · FFT "+data.grid,
      control("导出三维 MTF CSV",()=>saveTableCsv("三维MTF",[...positionHeader,"fx lp/mm","fy lp/mm","MTF"],rows)),
      control("导出谱线权重与像移 CSV",()=>saveTableCsv("三维MTF-光谱",sourceHeader,data.sources.map(s=>sourceRow(s,0))))));
    const n=(freq.length-1)/2;
    chart("中心截面 MTF / lp/mm",freq,[
      {name:"像面 X", y:data.mtf2d[n]},
      {name:"像面 Y",y:data.mtf2d.map(line=>line[n])}],panel);
    sourceTable(data.sources.map(s=>sourceRow(s,0)),panel);
    return;
  }
  const samples=data.samples,positions=samples.map(r=>points?opticalFieldLabel(r):field?r.field_deg:r.dz_mm);
  const spectrum=huygens?data.wavelengths_nm.join(" / "):"";
  const rows=samples.flatMap((r,j)=>freq.map((f,i)=>[...positionRow(positions[j],r),f,r.mtf.T[i],r.mtf.S[i],
    ...(huygens?[spectrum,data.polarization,r.nyquist_lp_mm,r.undersampled==null?null:r.undersampled?"有":"无"]:[]),
    r.error??(f>r.nyquist_lp_mm?"超出共同奈奎斯特频率":"")]));
  const sources=samples.flatMap((r,j)=>(r.sources??[]).map(s=>sourceRow(s,positions[j],r)));
  const method=huygens?"惠更斯 · 瞳面 "+data.pupil_grid+" · 像面 "+data.image_grid+" · "+spectrum+" nm":
    data.kind==="geometric_focus_mtf"?"几何":"FFT "+data.grid;
  panel.append(bar(data.rings+" 环 · "+method,
    control(data.kind==="huygens_mtf"?"导出 MTF CSV":field?"导出视场 MTF CSV":"导出离焦 MTF CSV",()=>saveTableCsv(data.kind,
      [...positionHeader,"频率 lp/mm","MTF T","MTF S",...(huygens?["谱线 nm","偏振","采样上限 lp/mm","混叠风险"]:[]),"异常原因"],rows)),
    control("导出光谱与采样 CSV",()=>saveTableCsv(data.kind+"-光谱",sourceHeader,sources))));
  if(huygens){
    const warnings=samples.filter(r=>r.undersampled).length;
    if(warnings)panel.append(reportElement("p",warnings+" 个位置有混叠风险，已排除出极值统计。"+
      (dual?"相邻 OPD 差超过半波时请加密瞳面网格。":"")+"带宽超过采样上限时请减小像面间距。"));
    if(data.kind!=="huygens_mtf")panel.append(reportElement("p","外圈能量为最外一圈像素占窗口内能量的比例。增大像面点数可检查窗口截断影响。"));
  }
  function showReadings(i,target) {
    analysisTable([axis,"像面 Y (T)","像面 X (S)","上限 lp/mm","采样状态"],samples.map((p,k)=>[
      num(positions[k]),num(p.mtf.T[i]),num(p.mtf.S[i]),num(p.nyquist_lp_mm),
      p.error??(freq[i]>p.nyquist_lp_mm?"超出频段":p.undersampled?"混叠风险":"频段内")]),target);
  }
  const table=document.createElement("details");
  table.append(reportElement("summary",(field?"全部视场":"全部离焦位置")+"的光谱权重、通光与像移"));
  sourceTable(sources,table);
  if(data.kind==="huygens_mtf"){
    chart("惠更斯 MTF · 空间频率 lp/mm",freq,samples.flatMap((r,j)=>["T","S"].map(k=>({
      name:opticalFieldLabel(r)+" "+k,y:r.mtf[k],color:palette(j),dashed:k==="S"
    }))),panel,null,{axes:"频率 lp/mm → MTF"});
    mtfFrequencyReadout(panel,freq,showReadings);
    panel.append(table);
    return;
  }
  const pick=document.createElement("select"),frequency=document.createElement("select");
  positions.forEach((pos,i)=>pick.add(new Option(num(pos)+unit,i)));
  freq.forEach((f,i)=>frequency.add(new Option(num(f)+" lp/mm",i)));
  pick.value=String(field?0:Math.floor(samples.length/2));frequency.value=String(freq.length-1);
  panel.append(bar(field?"场点":"离焦位置",pick,"监测频率",frequency));
  const sweepPlot=document.createElement("div"),freqPlot=document.createElement("div"),sourcesPanel=document.createElement("div");
  panel.append(sweepPlot,freqPlot,sourcesPanel);
  function draw() {
    sweepPlot.replaceChildren();freqPlot.replaceChildren();sourcesPanel.replaceChildren();
    const i=+frequency.value,j=+pick.value,r=samples[j];
    chart("MTF / "+axis+" · "+num(freq[i])+" lp/mm",positions,["T","S"].map(k=>({name:k,y:samples.map(p=>p.mtf[k][i])})),sweepPlot);
    chart("MTF / lp/mm · "+(field?"视场 ":"像面移动 ")+num(positions[j])+unit,freq,["T","S"].map(k=>({name:k,y:r.mtf[k]})),freqPlot);
    if(huygens){
      const point=data.sampled_extrema[i];
      if(point.index!=null){
        const label=field?"最弱采样视场":"最佳采样焦面";
        sweepPlot.append(bar(label+" "+num(positions[point.index])+unit+" · min(T, S) "+num(point.mtf)+
          " · 可比较 "+point.valid+" / "+samples.length+(point.at_scan_limit?" · 峰值在扫描边界，可扩大离焦范围":""),
          control("查看该点",()=>{pick.value=String(point.index);draw();})));
      }else sweepPlot.append(i===0?"零频为归一化参考。":"当前频率没有可比较的有效样点。");
      const readings=document.createElement("details");
      readings.append(reportElement("summary",num(freq[i])+" lp/mm · 逐点 MTF 与采样状态"));
      showReadings(i,readings);
      sweepPlot.append(readings);
    }
    if(r.error)sourcesPanel.append(r.error);
    sourceTable((r.sources??[]).map(s=>sourceRow(s,positions[j],r)),sourcesPanel);
  }
  pick.onchange=frequency.onchange=draw;draw();
  panel.append(table);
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

function drawPupilBands(plot,bands,num,condition) {
  const canvas=document.createElement("canvas"), caption=document.createElement("figcaption");
  canvas.width=800;canvas.height=380;canvas.className="fieldMap";
  caption.textContent=condition+" · 归一化瞳半径随方位变化。每条竖线为一个通光区间，橙线宽度小于初始径向步长。";
  const ctx=canvas.getContext("2d"), x=a=>66+a*2, y=r=>326-r*296;
  ctx.fillStyle="#fff";ctx.fillRect(0,0,800,380);
  ctx.font="16px sans-serif";ctx.fillStyle="#354d64";ctx.strokeStyle="#dce5ed";ctx.beginPath();
  ctx.textAlign="center";
  for(let a=0;a<=360;a+=45){
    ctx.moveTo(x(a),y(1));ctx.lineTo(x(a),y(0));ctx.fillText(a+"°",x(a),350);
  }
  ctx.textAlign="right";
  for(let i=0;i<=5;i++){
    const r=i/5;
    ctx.moveTo(x(0),y(r));ctx.lineTo(x(360),y(r));ctx.fillText(String(r),54,y(r)+5);
  }
  ctx.stroke();ctx.lineCap="round";
  for(const b of bands){
    ctx.lineWidth=b.narrow?3:1.5;ctx.strokeStyle=b.narrow?"#ce5c12":"#1674ae";
    ctx.beginPath();ctx.moveTo(x(b.azimuth_deg),y(b.inner));ctx.lineTo(x(b.azimuth_deg),y(b.outer));ctx.stroke();
  }
  const readout=document.createElement("output");
  const closest=(a,r)=>bands.reduce((best,b)=>{
    const d=Math.hypot(x(a)-x(b.azimuth_deg),296*Math.max(0,b.inner-r,r-b.outer));
    return d<best.d?{b,d}:best;
  },{d:10}).b;
  function show(b){
    readout.textContent=b?num(b.azimuth_deg)+"° · r "+num(b.inner)+" – "+num(b.outer)+" · 宽 "+num(b.width)+
      " · "+(b.inner_surface?"S"+b.inner_surface:"中心")+" → "+(b.outer_surface?"S"+b.outer_surface:"单位瞳边缘")
      :"移到通光区间上查看半径及截光面";
  }
  canvas.onpointermove=e=>{
    const box=canvas.getBoundingClientRect();
    show(closest(((e.clientX-box.left)*800/box.width-66)/2,(326-(e.clientY-box.top)*380/box.height)/296));
  };
  show(null);
  plot.append(caption,canvas,readout);
}
function drawPupilBoundary(panel,data) {
  const pick=document.createElement("select"), plot=document.createElement("figure");
  const mode=document.createElement("select"), detail=document.createElement("div");
  mode.setAttribute("aria-label","入瞳图形");
  mode.add(new Option("入瞳投影","projection"));
  if(data.fields.some(f=>f.bands))mode.add(new Option("通光区间","bands"));
  const num=v=>typeof v==="number"?Number(v.toPrecision(7)):v??"—";
  const labels={inner:"内缘",outer:"外缘",nominal:"单位瞳边缘",center:"中心"};
  const summary=["视场","通光面积比","面积误差估计","收敛","实际方位","窄带数","状态","VCX","VCY","VDX","VDY","中心残差 μm","边缘最大残差 μm","初采样数","初采样首截光面 / 条数","总追迹数"];
  const stats=f=>[opticalFieldLabel(f),f.area_fraction,f.estimated_error,
    f.error?"无效":f.converged==null?"固定采样":f.converged?"已收敛":"未收敛",
    f.actual_spokes??(f.error?null:data.spokes),f.narrow_count,
    f.error??(f.simple?"单一外缘":f.edges.length?"中心遮挡或多段通光":"采样未发现通光"),
    f.factors?.vcx,f.factors?.vcy,f.factors?.vdx,f.factors?.vdy,f.center?.aim_error_um,f.max_edge_error_um,f.sampled,
    Object.entries(f.first_clips??{}).map(([s,n])=>"S"+s+" × "+n).join("、")||"—",f.launched];
  const header=["位置","方位 °","归一化半径","截光面","入瞳 X mm","入瞳 Y mm","残差 μm","Px","Py","半径区间宽",
    "光阑 X mm","光阑 Y mm","目标 X mm","目标 Y mm","ΔX mm","ΔY mm","入射 L","入射 M","入射 N","像面 X mm","像面 Y mm"];
  const row=r=>[labels[r.kind],r.azimuth_deg,r.radius,r.blocking_surface,...r.pupil_mm,r.aim_error_um,
    r.px,r.py,r.bracket_width,...r.stop_mm,...r.target_mm,...r.residual_mm,...r.incoming_lmn,...r.image_mm];
  const records=f=>f.center?[{...f.center,kind:"center",radius:0},...f.edges]:f.edges;
  const bandHeader=["方位 °","内半径","外半径","宽度","内侧截光面","外侧截光面","窄带","方位权重","面积比贡献"];
  const band=b=>[b.azimuth_deg,b.inner,b.outer,b.width,b.inner_surface,b.outer_surface,b.narrow?"是":"否",b.weight,b.area_fraction];
  const levelHeader=["方位加密级","方位数","通光面积比","面积比变化","方位差估计","径向括区面积比","总误差估计","累计径向补追数","累计新增边界对","累计追迹数"];
  const level=h=>[h.level,h.spokes,h.area_fraction,h.area_change,h.angular_error,h.bracket_error,h.estimated_error,
    h.radial_probes,h.added_edge_pairs,h.launched];
  function exportAll(name,columns,items,values) {
    const meta=[data.wavelength_nm,data.aiming,data.stop,data.stop_scale_mm,data.epd_mm,data.pupil_z_mm,
      data.spokes,data.rings,data.tolerance,data.pupil_refinements,data.pupil_area_tolerance];
    const rows=data.fields.flatMap(f=>{
      const prefix=[...meta,...stats(f)], list=items(f);
      return list.length?list.map(r=>[...prefix,...values(r)]):[[...prefix,...Array(columns.length).fill(null)]];
    });
    saveTableCsv(name+"-"+data.wavelength_nm+"nm",
      ["波长 nm","瞄准","光阑面","目标半径 mm","EPD mm","入瞳 Z mm","初始方位数","径向分段","半径容差","加密上限","面积比容差",...summary,...columns],rows);
  }
  pick.setAttribute("aria-label","入瞳视场");
  data.fields.forEach((f,i)=>pick.add(new Option(opticalFieldLabel(f),i)));
  const toolbar=bar(pick,mode,data.wavelength_nm+" nm · "+data.aiming+" · 光阑 S"+data.stop+" · 目标半径 "+
    num(data.stop_scale_mm)+" mm · 入瞳 Z "+num(data.pupil_z_mm)+" mm · "+data.spokes+" 方位 × "+data.rings+
    " 环 · 半径容差 "+data.tolerance+(data.pupil_refinements?" · 最多 "+data.pupil_refinements+" 级 · 面积比容差 "+data.pupil_area_tolerance:""),
    control("全部光线 CSV",()=>exportAll("有效入瞳",header,records,row)));
  if(mode.options.length>1)toolbar.append(control("通光区间 CSV",()=>exportAll("通光区间",bandHeader,f=>f.bands??[],band)));
  if(data.pupil_refinements)toolbar.append(control("收敛 CSV",()=>exportAll("入瞳收敛",levelHeader,f=>f.history??[],level)));
  panel.append(toolbar);
  analysisTable(summary,data.fields.map(f=>stats(f).map(num)),panel);
  panel.append(plot,detail);

  function fold(title,columns,items,values) {
    const box=document.createElement("details"), heading=document.createElement("summary");
    box.className="pupilTable";
    heading.textContent=title;box.append(heading);
    box.ontoggle=()=>{
      if(box.open && !box.querySelector("table"))analysisTable(columns,items.map(item=>values(item).map(num)),box);
    };
    detail.append(box);
  }

  function draw() {
    const f=data.fields[+pick.value], list=records(f);
    plot.replaceChildren();detail.replaceChildren();
    if(f.converged===false)detail.append(bar(f.area_fraction===0?"未发现正面积通光区间，无法确认完全遮挡。":
      "未达到面积比容差。请对照方位差和径向括区面积，增加采样或收紧半径容差。"));
    if(f.history?.length>1)analysisTable(levelHeader,f.history.map(h=>level(h).map(num)),detail);
    if (!list.length) {plot.append(f.error??"此视场的采样光线全部被挡。");return;}
    if(f.bands?.length){
      const sorted=[...f.bands].sort((a,b)=>a.width-b.width);
      fold("通光区间 "+sorted.length+" 段 · 最窄 "+num(sorted[0].width)+"（"+num(sorted[0].azimuth_deg)+"°） · 窄带阈值 1/"+data.rings,
        bandHeader,sorted,band);
    }
    fold(opticalFieldLabel(f)+" · 查看 "+list.length+" 条光线",header,list,row);
    const condition=data.wavelength_nm+" nm · "+opticalFieldLabel(f);
    if(mode.value==="bands")return drawPupilBands(plot,f.bands,num,condition);
    const canvas=document.createElement("canvas"), caption=document.createElement("figcaption");
    canvas.width=800; canvas.height=600; canvas.className="fieldMap";
    caption.textContent=condition+" · 虚线为近轴入瞳（直径 "+num(data.epd_mm)+" mm）　蓝色为外缘　橙色为内缘　绿色为中心光线";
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
  pick.onchange=mode.onchange=draw;
  draw();
}

function coneSamplingLabel(mode) {
  return mode==="angle"?"等角度":"等立体角";
}

function drawCone(panel,data) {
  const num=x=>x==null?"—":String(+x.toPrecision(6)), pct=x=>num(100*x)+"%";
  const {rays,bands,centroid_mm:center}=data;
  const mode=coneSamplingLabel(data.cone_sampling);
  const field=opticalFieldLabel(data);
  const title="物方光锥-"+data.wavelength_nm+"nm-"+field+"-"+mode;
  const statusOf=r=>r.image_mm?"到达":r.lost_surface==="image"?"像面失效":"第 "+r.lost_surface+" 面失效";
  const header=["序号","环","相对主光线 °","方位 °","相对 +Z °","L","M","N","立体角 sr","发射权重","到达功率","像面 X mm","像面 Y mm","状态"];
  const row=(r,i)=>[i+1,r.ring,r.angle_deg,r.azimuth_deg,r.polar_deg,...r.direction,r.solid_angle_sr,
    r.weight,r.power,r.image_mm?.[0],r.image_mm?.[1],statusOf(r)];
  panel.append(bar(data.wavelength_nm+" nm · "+field+" · 半锥角 "+data.half_angle_deg+"° · "+mode+" · "+data.rings+" 环",
    control("导出逐光线 CSV",()=>saveTableCsv(title,
      ["波长 nm","场号","视场 X","视场 Y","单位","采样","半锥角 °","物点 X mm","物点 Y mm","物点 Z mm",...header],
      rays.map((r,i)=>[data.wavelength_nm,data.field_number,data.field_x,data.field_deg,data.field_unit,
        mode,data.half_angle_deg,...data.origin_mm,...row(r,i)])))));
  panel.append(reportElement("p","物点 ("+data.origin_mm.map(num).join(", ")+") mm · 主光线 ("+
    data.axis.map(num).join(", ")+") · "+data.aiming+" · Ω "+num(data.solid_angle_sr)+" sr"));
  panel.append(reportElement("p","到达 "+data.arrived+" / "+data.launched+" · 通过立体角 "+pct(data.passed_weight)+
    " · 相对通量 "+pct(data.flux)+(center?" · 像面质心 ("+center.map(num).join(", ")+") mm · RMS "+num(data.rms_um)+" μm":" · "+data.missing_reason)));

  const figure=document.createElement("figure"), canvas=document.createElement("canvas"), output=document.createElement("output");
  canvas.width=960;canvas.height=494;canvas.className="fieldMap";
  figure.append(reportElement("figcaption","发射方向与像面落点 · 蓝色到达，灰色失效。移入查看，点击定位到该环。"),canvas,output);
  panel.append(figure);
  const ctx=canvas.getContext("2d"), radius=191, cy=243;
  const span=rays.reduce((s,r)=>r.image_mm?Math.max(s,Math.abs(r.image_mm[0]-center[0]),Math.abs(r.image_mm[1]-center[1])):s,0);
  const launch=[], hits=[];
  rays.forEach((r,i)=>{
    const angle=(r.azimuth_deg??0)*Math.PI/180, rho=radius*r.angle_deg/data.half_angle_deg;
    launch.push([242+rho*Math.cos(angle),cy-rho*Math.sin(angle),i]);
    if(r.image_mm) hits.push([718+radius*(r.image_mm[0]-center[0])/(span||1),
      cy-radius*(r.image_mm[1]-center[1])/(span||1),i]);
  });
  ctx.fillStyle="#fff";ctx.fillRect(0,0,960,494);
  ctx.font="18px sans-serif";ctx.textAlign="center";ctx.strokeStyle="#d3e0eb";ctx.fillStyle="#344b61";
  for(const x of [242,718]){
    ctx.fillText(x===242?"主光线法平面 · 角度投影":"像面 ΔX / ΔY · 质心参考",x,28);
    ctx.strokeRect(x-radius,cy-radius,2*radius,2*radius);
    ctx.beginPath();ctx.moveTo(x-radius,cy);ctx.lineTo(x+radius,cy);ctx.moveTo(x,cy-radius);ctx.lineTo(x,cy+radius);ctx.stroke();
    ctx.fillText(x===242?"半径 "+num(data.half_angle_deg)+"°":center?"两轴 ±"+num(span*1000)+" μm":"无落点",x,467);
  }
  for(const fraction of [.25,.5,.75,1]){
    ctx.beginPath();ctx.arc(242,cy,radius*fraction,0,2*Math.PI);ctx.stroke();
  }
  const size=Math.max(1.25,Math.min(4,58/data.rings));
  for(const points of [launch,hits])for(const [x,y,i] of points){
    ctx.fillStyle=rays[i].image_mm?"#176fae":"#a9b6c2";
    ctx.beginPath();ctx.arc(x,y,size,0,2*Math.PI);ctx.fill();
  }
  const base=ctx.getImageData(0,0,canvas.width,canvas.height);
  function highlight(i){
    ctx.putImageData(base,0,0);
    const r=rays[i];
    for(const p of [launch[i],hits.find(p=>p[2]===i)])if(p){
      ctx.strokeStyle="#db6815";ctx.lineWidth=3;
      ctx.beginPath();ctx.arc(p[0],p[1],8,0,2*Math.PI);ctx.stroke();
    }
    output.textContent="#"+(i+1)+" · 环 "+r.ring+" · θ "+num(r.angle_deg)+"° · +Z 夹角 "+num(r.polar_deg)+
      "° · 权重 "+pct(r.weight)+" · "+(r.image_mm?"像面 ("+r.image_mm.map(num).join(", ")+") mm":statusOf(r));
  }
  function nearest(event){
    const box=canvas.getBoundingClientRect();
    const x=(event.clientX-box.left)*canvas.width/box.width,y=(event.clientY-box.top)*canvas.height/box.height;
    let limit=Infinity, index;
    for(const [px,py,i] of x<480?launch:hits){
      const d=(x-px)**2+(y-py)**2;
      if(d<limit){limit=d;index=i;}
    }
    return index;
  }
  highlight(0);
  canvas.onpointermove=event=>{const i=nearest(event);if(i!=null)highlight(i);};
  const ring=document.createElement("select"), table=document.createElement("div");
  ring.setAttribute("aria-label","查看光锥采样环");
  table.className="opticalResults";
  for(const b of bands)ring.add(new Option("环 "+b.ring+" · "+num(b.angle_deg)+"°",b.ring));
  function showRing(){
    const indices=rays.flatMap((r,i)=>r.ring===+ring.value?[i]:[]);
    const grid=reportTable(header,indices.map(i=>row(rays[i],i)));
    indices.forEach((index,j)=>grid.tBodies[0].rows[j].onpointerenter=()=>highlight(index));
    table.replaceChildren(grid);
  }
  ring.onchange=showRing;
  canvas.onclick=event=>{
    event.stopPropagation();
    const i=nearest(event);
    if(i!=null){ring.value=rays[i].ring;showRing();highlight(i);}
  };
  panel.append(bar("逐光线",ring),table);
  showRing();
  chart("逐环通过比例与透射率 / 发射半角 °",bands.map(b=>b.angle_deg),[
    {name:"通过条数比",y:bands.map(b=>b.arrived/b.launched)},
    {name:"透射率",y:bands.map(b=>b.transmission)}],panel);
  opticalTable(panel,title+"-逐环",["环","发射半角 °","到达","发射","立体角 sr","发射权重","透射率"],
    bands.map(b=>[b.ring,b.angle_deg,b.arrived,b.launched,b.solid_angle_sr,b.weight,b.transmission]));
}

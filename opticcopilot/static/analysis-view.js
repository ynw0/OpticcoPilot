"use strict";

// Read the displayed calculation, never the editable prescription or a new trace.
function resultHighlights(view,data,field,mtfFields=null,mtfMode="mono"){
  const panel=document.createElement("div");
  panel.className="resultHighlights";
  const show=n=>String(Number(n.toPrecision(5)));
  function item(title,value,condition){
    const block=document.createElement("div");
    block.append(reportElement("span",title),reportElement("strong",value),reportElement("small",condition));
    panel.append(block);
  }
  function statistic(label,unit,rows,value,condition,min=false){
    const valid=rows.filter(r=>!r.error&&Number.isFinite(value(r)));
    if(!valid.length){item(label,"—","无有效采样");return;}
    const best=valid.reduce((a,b)=>(min?value(b)<value(a):value(b)>value(a))?b:a);
    const missing=rows.length-valid.length;
    item(label,show(value(best))+" "+unit,condition(best)+(missing?" · 缺 "+missing+" 项":""));
  }
  const fieldName=opticalFieldLabel;
  const current=[data.wavelength_nm!=null?data.wavelength_nm+" nm":"",data.field_deg!=null?fieldName(data):""].filter(Boolean).join(" · ");
  if(view==="working_fno"){
    const {x,y}=data.axes;
    item("入瞳直径 · X / Y",show(x.epd_mm)+" / "+show(y.epd_mm)+" mm",current+" · 光阑 S"+data.stop_surface);
    const rows=data.fields;
    if(rows.length===1)item("工作 F/#",rows[0].working_fno==null?"—":show(rows[0].working_fno),fieldName(rows[0])+" · 四边缘");
    else{
      statistic("最小工作 F/#","",rows,f=>f.working_fno,fieldName,true);
      statistic("最大工作 F/#","",rows,f=>f.working_fno,fieldName);
    }
  }else if(view==="cardinal_points"){
    const {x,y}=data.axes;
    for(const [name,axis] of [["XZ",x],["YZ",y]]){
      item(name+" · 像方有效焦距",axis.afocal?"无焦或近无焦":show(axis.efl_mm)+" mm",
        "光焦度 "+show(axis.power_dpt)+" D"+(axis.afocal?"":" · 后焦距 "+show(axis.bfl_mm)+" mm"));
    }
    if(data.bfl_y_minus_x_mm!=null)
      item("像方焦面间隔 · YZ − XZ",show(data.bfl_y_minus_x_mm)+" mm",current+" · 平行光近轴焦面");
  }else if(["quality","standard_spot","spot_matrix"].includes(view)){
    const rows=view==="spot_matrix"?data.lines.flatMap(l=>l.fields.map(f=>({...f,source:l}))):data.fields;
    const condition=f=>[fieldName(f),f.source?f.source.wavelength_nm+" nm":data.wavelength_nm!=null?data.wavelength_nm+" nm":"",
      f.source?.configuration,f.source?.dz_mm!=null?"Δz "+f.source.dz_mm+" mm":""].filter(Boolean).join(" · ");
    statistic(view==="spot_matrix"?"最大质心 RMS":"最大 RMS 半径","μm",rows,f=>f.rms_um,condition);
    if(view==="quality"){
      const mRows=mtfFields??rows;
      if(mRows.every(f=>f?.mtf)){
        const mtfs=mRows.flatMap(f=>["T","S"].map(key=>({f,key,...f.mtf[key]})));
        statistic(mtfMode==="poly"?"最低复色 FFT MTF":"最低 FFT MTF","",mtfs,m=>m.value,m=>fieldName(m.f)+" · "+m.key+" · "+m.at_lp_mm+" lp/mm",true);
      }else if(data.paraxial_axes){
        const {x,y}=data.paraxial_axes;
        const f=a=>a.afocal?"无焦或近无焦":show(a.efl_mm)+" mm";
        item("有效焦距 · XZ / YZ",f(x)+" / "+f(y),current+" · 同轴近轴");
      }else if(rows[0]?.rms_x_um!=null && data.paraxial_note){
        item("方向焦距","—",data.paraxial_note);
      }else if(data.efl_mm!=null){
        item("有效焦距",show(data.efl_mm)+" mm",current+" · 同轴近轴");
      }else{
        item("同轴 FFT MTF","—",data.paraxial_note??"未指定频率");
      }
    }else if(view==="standard_spot")statistic("最大 GEO 半径","μm",rows,f=>f.geo_um,condition);
    else statistic("最大参考 RMS","μm",rows,f=>f.reference_rms_um,condition);
    statistic("最低通光比例","%",rows,f=>f.launched&&Number.isFinite(f.arrived)?100*f.arrived/f.launched:null,
      f=>condition(f)+" · "+f.arrived+"/"+f.launched,true);
  }else if(view==="object_cone"){
    item("立体角",show(data.solid_angle_sr)+" sr",coneSamplingLabel(data.cone_sampling)+" · "+data.half_angle_deg+"°");
    item("通过立体角比例",show(100*data.passed_weight)+"%",data.arrived+" / "+data.launched+" 条到达");
    item("相对通量",show(100*data.flux)+"%",current);
  }else if(view==="through_focus"){
    const focus=f=>"Δz "+show(f.dz_mm)+" mm · "+fieldName(data);
    statistic("最小 RMS","μm",data.samples,f=>f.rms_um,focus,true);
    for(const key of ["T","S"])statistic("最高 MTF · "+key,"",data.samples,f=>f[key],focus);
  }else if(view==="full_field"){
    item("有效场点",data.valid+" / "+data.requested,data.complete?"全部完成":"仅成功格点");
    if(data.valid){
      for(const [key,label] of [["astigmatism","最大初级像散"],["coma","最大初级彗差"]]){
        const p=data.peaks.absolute[key];
        item(label,show(p.waves)+" λ","X "+show(p.x)+" Y "+show(p.y)+" "+data.unit);
      }
      const r=data.max_residual;
      item("最大拟合残差",show(r.residual_waves)+" λ","X "+show(r.x)+" Y "+show(r.y)+" "+data.unit);
    }
  }else if(view==="opd"||view==="zernike"){
    const rows=data.fields??[data];
    const location=zernikeAxis(data.scan)?r=>data.scan+" · "+fieldName(r):fieldName;
    statistic("波前 RMS"+(rows.length>1?" 最大":""),"λ",rows,r=>r.rms_waves,location);
    if(view==="opd")statistic("峰谷值 PV","λ",rows,r=>r.pv_waves,()=>current);
    else statistic("拟合残差 RMS"+(rows.length>1?" 最大":""),"λ",rows,r=>r.residual_waves,location);
  }else if(view==="psf"){
    item("Strehl 比",Number.isFinite(data.strehl)?show(data.strehl):"—",current);
    item("像素尺寸",data.pixel_um.map(show).join(" × ")+" μm",data.shape.join(" × ")+" px");
    if(data.max_step_waves!=null){
      item("截止频率 · X / Y",data.cutoff_lp_mm.slice().reverse().map(show).join(" / ")+" lp/mm","边缘方向余弦标定");
      item("最大相邻 OPD 差",show(data.max_step_waves)+" λ",(data.pupil_reference==="YZ"?"YZ 出瞳 · ":"")+"参考球半径 "+show(data.reference_radius_mm)+" mm");
    }
  }else if(view==="energy"){
    const rows=data.fields.filter(f=>f.field_deg===field);
    statistic("80% 能量半径","μm",rows,f=>f.ee80_um,fieldName);
    statistic("最大几何半径","μm",rows,f=>f.geo_um,fieldName);
  }else if(view==="footprint"){
    const surface="S"+data.surface+" · ";
    statistic("最小外圆余量","mm",data.fields,f=>f.margin_mm,f=>surface+fieldName(f),true);
    statistic("最大足迹半径","mm",data.fields,f=>f.radius_mm,f=>surface+fieldName(f));
    statistic("最低通过比例","%",data.fields,f=>f.launched?100*f.passed/f.launched:null,
      f=>fieldName(f)+" · "+f.passed+"/"+f.launched,true);
  }else if(view==="ray"){
    const last=data.path.at(-1),surface=r=>r.surface==="image"?"像面":"S"+r.surface;
    item("光线状态",data.arrived?"到达像面":surface(last)+"中止",last.error??current);
    item("累计光程",Number.isFinite(last.opl_mm)?show(last.opl_mm)+" mm":"—",surface(last));
    statistic("最大入射角","°",data.path,r=>r.incidence_deg,surface);
  }else if(view==="field"){
    const c=data.curvature;
    const rows=c.field_deg.map((field_deg,i)=>({field_deg,i}));
    const magnitude=n=>Number.isFinite(n)?Math.abs(n):null;
    for(const [key,label] of [["tangential_mm","子午"],["sagittal_mm","弧矢"]])
      statistic(label+"最大焦移","mm",rows,r=>magnitude(c[key][r.i]),fieldName);
    statistic("最大畸变","%",data.distortion,r=>magnitude(r.percent),r=>fieldName(r)+" · "+data.projection);
  }else if(view==="fans"||view==="longitudinal"){
    const series=view==="fans"?[["tangential_um","子午 ΔY","μm"],["sagittal_um","弧矢 ΔX","μm"]]:[["longitudinal_mm","轴向偏移","mm"]];
    const axis=view==="fans"?data.pupil:data.zones;
    for(const [key,label,unit] of series){
      const rows=(view==="fans"?data.fans:[data]).flatMap(f=>f[key].map((v,i)=>({f,v,i})));
      statistic(label+" 最大",unit,rows,r=>Number.isFinite(r.v)?Math.abs(r.v):null,
        r=>(view==="fans"?fieldName(r.f):current)+" · 瞳高 "+show(axis[r.i]));
    }
  }else if(view==="field_survey"){
    const rows=data.lines.flatMap(l=>data.field_deg.map((deg,i)=>({l,deg,i})));
    for(const [key,label,unit] of [["illumination_pct","最低相对照度","%"],["cra_deg","最大主光线角","°"],["lateral_um","最大横向色差","μm"]])
      statistic(label,unit,rows,r=>{const v=r.l[key][r.i];return key==="illumination_pct"?v:Number.isFinite(v)?Math.abs(v):null;},
        r=>r.deg+"° · "+r.l.wavelength_nm+" nm",key==="illumination_pct");
  }
  return panel;
}

// Keep curve samples off the exported pixels. The reader snaps to actual samples
// and explicitly marks gaps instead of interpolating missing rays.
const curveData=new WeakMap();
function registerCurve(canvas,x,series,left,right,x0,x1,axes="横坐标 → 纵坐标"){
  curveData.set(canvas,{x,series,left,right,x0,x1,axes});
}
function curveReading(node,fraction){
  const data=curveData.get(node);
  if(!data||fraction<data.left||fraction>data.right)return "";
  const at=data.x0+(fraction-data.left)/(data.right-data.left)*(data.x1-data.x0);
  const fmtPoint=n=>Number.isFinite(n)?Number(n.toPrecision(6)):"缺测";
  return data.series.map(line=>{
    const x=line.x??data.x;
    if(!x.length||at<Math.min(x[0],x.at(-1))||at>Math.max(x[0],x.at(-1)))return line.name+" · 缺测";
    let index=0;
    for(let j=1;j<x.length;j++)if(Math.abs(x[j]-at)<Math.abs(x[index]-at))index=j;
    return line.name+"　"+fmtPoint(x[index])+" → "+fmtPoint(line.y[index]);
  }).join("\n");
}
function mtfAxis(fs,canvas){
  const frequency=fs[0].mtf.T.at_lp_mm;
  return {frequency,max:Number(canvas?.dataset.maxFrequency)||Math.max(100,frequency*1.25)};
}
function registerMtf(canvas,fs){
  if(!fs[0]?.mtf){curveData.delete(canvas);return;}
  const {max}=mtfAxis(fs,canvas);
  registerCurve(canvas,[],fs.flatMap(f=>["T","S"].map(k=>({
    name:opticalFieldLabel(f)+" "+k,x:f.mtf[k].frequency,y:f.mtf[k].modulation
  }))),52/560,526/560,0,max,"频率 lp/mm → MTF");
}

// Zemax-style analysis window toolbar + per-window independent zoom/fit/pan controller.
const ZEMAX_ZOOM_STEPS = [0.25, 0.35, 0.5, 0.65, 0.75, 0.85, 1, 1.25, 1.5, 2, 2.5, 3, 4];

function zBtn(label, title, cls, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "zToolBtn" + (cls ? " " + cls : "");
  b.innerHTML = label;
  if (title) { b.title = title; b.setAttribute("aria-label", title); }
  if (onClick) b.onclick = onClick;
  return b;
}

const zemaxViews=new Set([
  "quality","standard_spot","spot_matrix","energy","ray","polarization_ray",
  "polarization_pupil_map","polarization_transmission",
  "fans","field","longitudinal","field_survey","footprint",
  "psf","opd","zernike","full_field","through_focus",
  "interferogram","foucault","fiber_coupling",
  "fft_sections","huygens","huygens_mtf","huygens_focus_mtf","huygens_field_mtf",
  "poly_mtf","poly_focus_mtf","geometric_mtf","geometric_focus_mtf","mtf_field",
  "diffraction_energy","geometric_energy",
  "rms_field","wave_field","wave_rms_map","field_map","wave_rms_focus","wave_rms_spectrum",
  "grid_distortion","seidel","axial_color","cardinal_points"
]);
function setupAnalysisViewport(win) {
  const body = win.querySelector(".windowBody");
  if (!body || win.querySelector(".zemaxToolbar")) return;
  const isMain = win.id === "analysis";
  const isIndep = win.classList.contains("independentAnalysis");
  const isSnap = win.classList.contains("snapshot");
  if (!isMain && !isIndep && !isSnap) return;

  const toolbar = document.createElement("div");
  toolbar.className = "zemaxToolbar";

  // 1) Settings popover toggle & refresh (Zemax style: ▾ 设置 | ↻)
  let settingsToggle = null;
  const setSettingsOpen = (open) => {
    win.classList.toggle("zemaxSettingsOpen", open);
    if (settingsToggle) {
      settingsToggle.setAttribute("aria-expanded", String(open));
      settingsToggle.innerHTML = (open ? "▴ " : "▾ ") + "设置";
    }
  };
  win.setZemaxSettingsOpen = setSettingsOpen;

  if (isIndep) {
    settingsToggle = zBtn("▾ 设置", "打开或收起当前分析参数设置", "zSettingsBtn", (e) => {
      e.stopPropagation();
      setSettingsOpen(!win.classList.contains("zemaxSettingsOpen"));
    });
    settingsToggle.setAttribute("aria-expanded", "false");
    toolbar.append(settingsToggle);

    const state = win.independentAnalysis;
    toolbar.append(zBtn("↻", "更新计算", "zRefreshBtn", () => state.update.click()));
    const engSel = $("computeEngine").cloneNode(true);
    engSel.removeAttribute("id");
    engSel.className = "zEngineSelect";
    engSel.setAttribute("aria-label","分析引擎");
    const supported = zemaxViews.has(state.view);
    engSel.title = supported ? "仅改变此分析窗口" : "该分析尚无对应的 ZOS-API 实现";
    engSel.disabled = !supported;
    engSel.value = supported ? state.engine : "native";
    engSel.dataset.engine = engSel.value;
    engSel.onchange = () => {
      engSel.dataset.engine = engSel.value;
      state.changed();
    };
    const label = document.createElement("label");
    label.className = "analysisEngine";
    label.append("分析引擎 ",engSel);
    toolbar.append(label);
    if (!supported) toolbar.append(reportElement("small","仅支持 Optiland"));

    const sep1 = document.createElement("span");
    sep1.className = "zSep";
    toolbar.append(sep1);
  }

  // 2) Independent Per-Window Zoom controls (− | 适应/100% | ＋ | 适应 | 1:1)
  const zoomState = { mode: "fit", scale: 1 };
  win.analysisZoom = zoomState;

  const readout = document.createElement("button");
  readout.type = "button";
  readout.className = "zToolBtn zZoomReadout";
  readout.title = "点击在「适应窗口」与「100%」间切换";

  const applyZoom = () => {
    const availW = Math.max(200, body.clientWidth - 28);
    const availH = Math.max(220, body.clientHeight - 130);
    const plots = body.querySelectorAll(
      "#diagnostic img, #diagnostic canvas, #standard .plots canvas, .independentResult img, .independentResult canvas, .snapshot img, .snapshot canvas"
    );
    for (const el of plots) {
      if (el.closest(".spot-matrix")) continue;
      if (zoomState.mode === "fit") {
        el.dataset.zoomMode = "fit";
        el.style.width = "auto";
        el.style.height = "auto";
        el.style.maxWidth = "100%";
        el.style.maxHeight = availH + "px";
        el.style.marginInline = "auto";
      } else {
        el.dataset.zoomMode = "manual";
        const natW = el instanceof HTMLImageElement ? (el.naturalWidth || 720) : (el.width || 720);
        const baseW = Math.min(Math.max(natW, 420), Math.max(availW, 560));
        el.style.width = Math.max(120, Math.round(baseW * zoomState.scale)) + "px";
        el.style.height = "auto";
        el.style.maxWidth = "none";
        el.style.maxHeight = "none";
        el.style.marginInline = "auto";
      }
    }
    const matrices = body.querySelectorAll(".spot-matrix");
    for (const m of matrices) {
      m.style.setProperty("--matrix-zoom", zoomState.mode === "fit" ? "1" : String(zoomState.scale));
    }
    body.classList.toggle("zoomManual", zoomState.mode === "manual");
    readout.textContent = zoomState.mode === "fit" ? "适应" : Math.round(zoomState.scale * 100) + "%";
    fitBtn.classList.toggle("active", zoomState.mode === "fit");
    oneBtn.classList.toggle("active", zoomState.mode === "manual" && Math.abs(zoomState.scale - 1) < 0.01);
    lessBtn.disabled = zoomState.mode === "manual" && zoomState.scale <= ZEMAX_ZOOM_STEPS[0];
    moreBtn.disabled = zoomState.mode === "manual" && zoomState.scale >= ZEMAX_ZOOM_STEPS.at(-1);
  };
  win.applyAnalysisZoom = applyZoom;

  const stepZoom = (dir) => {
    const cur = zoomState.mode === "fit" ? 1 : zoomState.scale;
    if (dir < 0) {
      const prev = [...ZEMAX_ZOOM_STEPS].reverse().find(s => s < cur - 0.01) ?? ZEMAX_ZOOM_STEPS[0];
      zoomState.mode = "manual";
      zoomState.scale = prev;
    } else {
      const next = ZEMAX_ZOOM_STEPS.find(s => s > cur + 0.01) ?? ZEMAX_ZOOM_STEPS.at(-1);
      zoomState.mode = "manual";
      zoomState.scale = next;
    }
    applyZoom();
  };

  const lessBtn = zBtn("−", "缩小视图（Ctrl+滚轮）", "zZoomBtn", () => stepZoom(-1));
  const moreBtn = zBtn("＋", "放大视图（Ctrl+滚轮）", "zZoomBtn", () => stepZoom(1));
  const fitBtn = zBtn("⊡ 适应", "自适应窗口大小，完整显示全图", "zFitBtn", () => {
    zoomState.mode = "fit"; zoomState.scale = 1; applyZoom();
  });
  const oneBtn = zBtn("1:1", "原始 100% 比例", "zFitBtn", () => {
    zoomState.mode = "manual"; zoomState.scale = 1; applyZoom();
  });
  readout.onclick = () => {
    if (zoomState.mode === "fit") { zoomState.mode = "manual"; zoomState.scale = 1; }
    else { zoomState.mode = "fit"; zoomState.scale = 1; }
    applyZoom();
  };
  toolbar.append(lessBtn, readout, moreBtn, fitBtn, oneBtn);

  // 3) Quick action buttons (PNG, Data, Freeze, Independent, Report, Lightbox)
  const sep2 = document.createElement("span");
  sep2.className = "zSep";
  toolbar.append(sep2);

  if (isMain) {
    toolbar.append(
      zBtn("PNG", "保存分析图 PNG", "", () => $("saveAnalysisPng").click()),
      zBtn("副窗", "保留当前结果快照副窗", "", () => $("freeze").click()),
      zBtn("报告", "加入多图报告", "", () => $("pinReport").click())
    );
  } else if (isIndep) {
    toolbar.append(
      zBtn("PNG", "保存分析图 PNG", "", () => win.independentAnalysis?.png?.click()),
      zBtn("快照", "保留本次只读结果", "", () => guard(()=>keepAnalysis(win.independentAnalysis))),
      zBtn("JSON", "导出显示结果 JSON", "", () => win.independentAnalysis?.export?.click()),
      zBtn("报告", "加入多图报告", "", () => win.independentAnalysis?.report?.click())
    );
  }
  const openLightbox = zBtn("⤢ 看图", "全屏逐图查看与读数", "graphOpen");
  toolbar.append(openLightbox);

  // 4) Compact status pill on right
  const spacer = document.createElement("span");
  spacer.className = "grow";
  toolbar.append(spacer);
  if (isMain) {
    const badge = document.createElement("span");
    badge.className = "zValidityBadge";
    badge.textContent = $("analysisValidity")?.textContent || "尚未计算";
    toolbar.append(badge);
    const validityNode = $("analysisValidity");
    if (validityNode) {
      new MutationObserver(() => {
        badge.textContent = validityNode.textContent;
        badge.dataset.state = validityNode.textContent.includes("过期") || validityNode.textContent.includes("待") ? "stale" : "ok";
      }).observe(validityNode, { childList: true, characterData: true, subtree: true });
    }
    const closeBtn = $("closeAnalysisSettings");
    if (closeBtn) closeBtn.onclick = () => setSettingsOpen(false);
    const recalcBtn = $("recalculate");
    if (recalcBtn) recalcBtn.addEventListener("click", () => setSettingsOpen(false));
  }

  // Insert toolbar right before .windowBody
  win.insertBefore(toolbar, body);

  // Close settings popover on Escape or outside click
  win.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && win.classList.contains("zemaxSettingsOpen")) {
      e.stopPropagation();
      setSettingsOpen(false);
    }
  });
  body.addEventListener("pointerdown", (e) => {
    if (win.classList.contains("zemaxSettingsOpen") && !e.target.closest(".zemaxSettingsPopover")) {
      setSettingsOpen(false);
    }
  });

  // Ctrl/Meta + Wheel zoom directly inside the window
  body.addEventListener("wheel", (e) => {
    if (!e.ctrlKey && !e.metaKey) return;
    if (!e.target.closest("#diagnostic, #standard, .independentResult, .snapshot")) return;
    e.preventDefault();
    stepZoom(e.deltaY < 0 ? 1 : -1);
  }, { passive: false });

  // Re-apply zoom when window resizes or new charts/images render
  let raf = 0;
  const schedule = () => {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; applyZoom(); });
  };
  new ResizeObserver(schedule).observe(body);
  new MutationObserver((mutations) => {
    for (const m of mutations) {
      for (const n of m.addedNodes) {
        if (n.nodeType !== 1) continue;
        if (n.tagName === "IMG") n.addEventListener("load", schedule, { once: true });
        n.querySelectorAll?.("img").forEach(img => img.addEventListener("load", schedule, { once: true }));
      }
    }
    schedule();
  }).observe(body, { childList: true, subtree: true });

  applyZoom();
}

function setupGraphViewer(){
  const dialog=$("graphViewer"),stage=$("graphStage"),image=$("graphImage"),hint=$("graphHint");
  let plots=[],index=0,scale=1,ratio=1;
  function zoom(next){
    scale=Math.max(0.25,Math.min(next,8));
    const width=Math.min(stage.clientWidth-16,(stage.clientHeight-16)*ratio);
    image.style.width=Math.max(80,width*scale)+"px";image.style.height=Math.max(60,width*scale/ratio)+"px";
    $("graphScale").textContent=Math.round(scale*100)+"%";
    $("graphLess").disabled=scale<=0.25;$("graphMore").disabled=scale>=8;
  }
  function select(i){
    index=(i+plots.length)%plots.length;
    const node=plots[index],group=node.closest("figure,.plots > div");
    const cell=node.closest(".spot-matrix td");
    const title=cell?[cell.parentNode.cells[0].innerText,cell.closest("table").tHead.rows[0].cells[cell.cellIndex].innerText].join(" · "):
      group?.querySelector("figcaption,h3")?.textContent||node.alt||node.getAttribute("aria-label")||node.closest(".floating").tab.textContent;
    $("graphTitle").textContent=(index+1)+" / "+plots.length+"　"+title;
    $("graphLegend").replaceChildren();
    for(const label of group?.querySelectorAll(".legend span,.legend label")??[]){
      const span=reportElement("span",label.innerText);span.style.color=getComputedStyle(label).color;$("graphLegend").append(span);
    }
    for(const id of ["graphNext","graphPrev"])$(id).disabled=plots.length===1;
    image.src=node instanceof HTMLCanvasElement?node.toDataURL("image/png"):node.src;
    image.alt=title;
    const rect=node.getBoundingClientRect();
    ratio=rect.height?rect.width/rect.height:node.width/node.height||1;
    if(curveData.has(node))curveData.set(image,curveData.get(node));
    else curveData.delete(image);
    hint.hidden=true;
    zoom(1);stage.scrollTo(0,0);
  }
  function open(win,node){
    plots=[...win.querySelectorAll(".windowBody canvas,.windowBody img")].filter(el=>el.getClientRects().length&&el.clientWidth);
    if(!plots.length)return status("当前窗口暂无可显示的分析图。");
    dialog.showModal();select(Math.max(0,plots.indexOf(node)));
  }
  $("graphClose").onclick=()=>dialog.close();
  $("graphPrev").onclick=()=>select(index-1);$("graphNext").onclick=()=>select(index+1);
  $("graphFit").onclick=()=>zoom(1);$("graphLess").onclick=()=>zoom(scale/1.35);$("graphMore").onclick=()=>zoom(scale*1.35);
  stage.addEventListener("wheel",e=>{
    if(!dialog.open)return;
    e.preventDefault();
    zoom(e.deltaY<0?scale*1.2:scale/1.2);
  },{passive:false});
  dialog.onkeydown=e=>{
    if(e.key==="ArrowRight"||e.key==="ArrowLeft"){e.preventDefault();select(index+(e.key==="ArrowRight"?1:-1));}
  };
  dialog.addEventListener("close",()=>{plots=[];curveData.delete(image);image.removeAttribute("src");hint.hidden=true;});
  new ResizeObserver(()=>{if(dialog.open&&plots.length)zoom(scale);}).observe(stage);
  stage.onpointerdown=e=>{
    if(scale<=1||e.button!==0)return;
    e.preventDefault();stage.setPointerCapture(e.pointerId);
    const x=e.clientX+stage.scrollLeft,y=e.clientY+stage.scrollTop;
    stage.onpointermove=move=>{if(stage.hasPointerCapture(move.pointerId))stage.scrollTo(x-move.clientX,y-move.clientY);};
  };
  function read(e){
    const plot=e.target;
    const rect=e.target.getBoundingClientRect();
    const text=curveReading(plot,(e.clientX-rect.left)/rect.width);
    hint.hidden=!text;
    if(!text)return;
    const root=dialog.open?dialog:document.body;
    if(hint.parentNode!==root)root.append(hint);
    hint.textContent="最近采样点　"+curveData.get(plot).axes+"\n"+text;
    hint.style.left=Math.max(4,Math.min(innerWidth-hint.offsetWidth-8,e.clientX+16))+"px";
    const top=e.clientY>hint.offsetHeight+16?e.clientY-hint.offsetHeight-12:e.clientY+12;
    hint.style.top=Math.max(4,Math.min(innerHeight-hint.offsetHeight-8,top))+"px";
  }
  const selector=":is(#analysis,.snapshot,.independentAnalysis) .windowBody :is(canvas,img)";
  document.addEventListener("pointermove",e=>{
    if(e.target===image||curveData.has(e.target))read(e);else hint.hidden=true;
  });
  document.addEventListener("click",e=>{
    if(e.target.closest(".graphOpen")){
      open(e.target.closest(".floating"));
      hint.hidden=true;
      return;
    }
    if(e.target.matches(selector)&&!e.target.closest("button,a")){
      const win=e.target.closest(".floating");
      if(win?.classList.contains("zemaxSettingsOpen"))return;
      open(win,e.target);
      hint.hidden=true;
    }
  });
}


// ZOSPy 的表格以行索引、列名、数值矩阵返回，绘图和文本共用同一组坐标。
function zemaxFieldLabel(comp){
  if(comp.field_points)return comp.field_points.map(opticalFieldLabel).join(" / ");
  if(comp.fields_deg)return comp.fields_deg.join(" / ")+"°";
  return comp.field_deg==null?"":opticalFieldLabel(comp);
}
function rayConditions(ray){
  const parts=[opticalFieldLabel(ray),ray.wavelength_nm+" nm","P("+ray.px+", "+ray.py+")"];
  if(ray.input_state)parts.push("入射 "+textPolLabel(ray.input_state));
  const j=ray.input_jones;
  if(ray.input_state==="custom"&&j)parts.push("Jx "+fmt(j.jx,5)+" ∠ "+j.x_phase_deg+"°","Jy "+fmt(j.jy,5)+" ∠ "+j.y_phase_deg+"°");
  return parts.join(" · ");
}
function rayCsvConditions(ray){
  const labels=["波长 nm","场号","视场 X","视场 Y","视场单位","Hx","Hy","Px","Py"];
  const values=[ray.wavelength_nm,ray.field_number,ray.field_x,ray.field_deg,ray.field_unit??"°",ray.hx,ray.hy,ray.px,ray.py];
  if(ray.input_state){
    const j=ray.input_state==="unpolarized"?null:ray.input_jones;
    labels.push("入射偏振","Jx","Jy","X 相位 °","Y 相位 °");
    values.push(ray.input_state,j?.jx,j?.jy,j?.x_phase_deg,j?.y_phase_deg);
  }
  return {labels,values};
}
function zemaxRayLines(ray){
  const lines=[rayConditions(ray)];
  if(ray.hx!=null)lines.push("Hx "+textNum(ray.hx,8)+"   Hy "+textNum(ray.hy,8));
  if(!ray.arrived){
    lines.push((ray.failed_state?ray.failed_state+" 分量":"光线")+"未到达像面 · 错误码 "+ray.error+" · 渐晕码 "+ray.vignette);
    return lines;
  }
  if(ray.xy_mm)lines.push("像面 X / Y   "+ray.xy_mm.map(v=>textNum(v,8)).join(" / ")+" mm");
  if(ray.stokes){
    lines.push("透射强度 "+textNum(ray.intensity,8)+(ray.components?" · H / V 等功率合成":""),
      "Stokes (S0, S1, S2, S3)   "+ray.stokes.map(v=>textNum(v,7)).join("   "));
  }
  return lines;
}
function zemaxHuygensConditions(comp){
  const s=comp.native_analysis.huygens_mtf.settings;
  return [zemaxFieldLabel(comp),
    (comp.wavelengths_nm??[comp.wavelength_nm]).join(" / ")+" nm",
    "瞳面 "+s.pupil_sampling,"像面 "+s.image_sampling,
    "间距 "+(s.image_delta?s.image_delta+" μm":"自动"),s.use_polarization?"使用偏振":"忽略偏振"].join(" · ");
}
function zemaxTables(comp){
  const out=[];
  const add=(title,frame,grid=false,axis=null)=>{
    if(!frame?.data?.length||!frame.columns?.length||!frame.index?.length)return;
    const labels=frame.columns.map(c=>Array.isArray(c)?c.join(" · "):String(c));
    out.push({title,labels,x:frame.index,values:frame.data,grid,axis});
  };
  const names={fft_mtf:"FFT MTF · lp/mm",huygens_mtf:"惠更斯 MTF · lp/mm",focus_mtf:"离焦 MTF · mm",wavefront:"波前 · λ",
    fft_psf:"FFT PSF",huygens_psf:"惠更斯 PSF",ray_fan:"光线像差扇形图",zernike:"Zernike 标准系数",
    field_curvature:"场曲与畸变",longitudinal:"纵向像差",relative_illumination:"相对照度",lateral_color:"横向色差",
    geo_energy:"几何包围能量",diff_energy:"衍射圈入能量",geo_mtf:"几何 MTF",geo_focus_mtf:"几何离焦 MTF",
    mtf_field:"FFT MTF 随视场",huygens_focus_mtf:"惠更斯离焦 MTF",huygens_field_mtf:"惠更斯 MTF 随视场",
    rms_field:"RMS 随视场",rms_field_map:"RMS 二维场分布",rms_focus:"RMS 离焦",rms_spectrum:"RMS 随波长",
    grid_distortion:"网格畸变",seidel:"赛德尔像差系数",chromatic_focal_shift:"轴向色焦移",
    cardinal_points:"光学基点",interferogram:"干涉图",foucault:"傅科刀口阴影图",
    full_field:"全视场像差",fiber_coupling:"单模光纤耦合",pupil_map:"偏振光瞳图",transmission:"偏振透过率"};
  for(const [type,result] of Object.entries(comp.fft_mtf?{fft_mtf:comp.fft_mtf}:comp.native_analysis??{})){
    if(!result)continue;
    const data=result.data,title=names[type]??type;
    if(Array.isArray(result.series)||Array.isArray(result.grids)){
      for(const s of result.series??[]){
        const sub=s.description?title+" · "+s.description:title;
        add(sub,s,false,s.axis||null);
      }
      for(const g of result.grids??[]){
        const sub=g.description?title+" · "+g.description:title;
        add(sub,g,true,g.axis||null);
      }
      continue;
    }
    if(type==="zernike"&&data?.coefficients){
      const pairs=Object.entries(data.coefficients);
      add(title,{columns:["系数 λ"],index:pairs.map(([i])=>+i),data:pairs.map(([,c])=>[c.value])},false,"j");
    }else if(type==="zernike_fields"){
      const numbers=[...new Set(data.flatMap(r=>Object.keys(r.data?.coefficients??{}).map(Number)))].sort((a,b)=>a-b);
      add("Zernike Standard · 系统场号 · λ",{index:data.map(r=>r.field_number),columns:numbers,
        data:data.map(r=>numbers.map(j=>r.data?.coefficients?.[j]?.value??null))},false,"系统场号");
    }else if(type==="zernike_vs_field"){
      const axis=comp.args.scan+" 视场 "+comp.field_unit;
      add("Zernike "+result.settings.coefficients_type+" · "+axis+" · λ",data,false,axis);
    }else if(type==="wavefront"){
      // ZOSPy 保留 Wavefront Map 最前面的空行和空列，坐标在单位瞳外。
      const start=data.index[0]<-1?1:0;
      const x=data.columns.slice(start).map(Number),y=data.index.slice(start).map(Number);
      const rows=data.data.slice(start).map(row=>row.slice(start));
      add(title,{index:y,columns:x,data:rows},true,"Py / Px");
      const center=x.indexOf(0);
      if(center>=0&&x.length===y.length&&x.every((p,i)=>p===y[i]))
        add("OPD 截面 · λ",{index:x,columns:["Px（Py=0）","Py（Px=0）"],
          data:rows.map((row,i)=>[rows[center][i],row[center]])},false,"归一化瞳坐标");
    }else if(type==="ray_fan"&&data?.tangential){
      for(const [axis,label] of [["tangential","子午"],["sagittal","弧矢"]])
        for(const row of data[axis])add(title+" · "+label+" · 视场 "+row.field_number,row.data);
    }else if(Array.isArray(data)){
      for(const row of data)add(title+" · "+[row.field_coordinate?.value,row.field_coordinate?.unit].join(" "),row.data);
    }else add(title,data,["fft_psf","huygens_psf"].includes(type));
  }
  return out;
}
function drawZemaxZernike(comp,table,card){
  const {title,axis,labels,x,values}=table,rows=comp.native_analysis.zernike_fields?.data;
  const numbers=labels.map(Number),controls=bar(),graph=document.createElement("div");
  const selection=zernikeTermPicker(controls,numbers,comp.args.basis,draw);
  function draw(){
    const ids=selection();
    if(!ids)return;
    graph.replaceChildren();
    chart("Zemax · "+title,x,numbers.flatMap((j,i)=>ids.has(j)?[{name:"j="+j,y:values.map(row=>row[i])}]:[]),
      graph,null,{axes:axis+" → 系数 λ"});
  }
  card.append(controls,graph);
  draw();
  for(const r of rows??[])if(r.error)card.append(reportElement("p",opticalFieldLabel(r)+" · "+r.error));
  const scan=comp.native_analysis.zernike_vs_field?.settings;
  card.append(control("导出 Zemax 系数 CSV",()=>saveTableCsv("Zemax-"+title,
    ["波长 nm","制式","瞳面采样",...(rows?["场号","视场 X","视场 Y","单位","失效原因"]:["场密度","遮拦比 ε",axis]),...labels.map(j=>"j="+j+" λ")],
    values.map((row,i)=>[comp.wavelength_nm,rows?"standard":comp.args.basis,comp.options.grid,
      ...(rows?[x[i],rows[i].field_x,rows[i].field_deg,rows[i].field_unit,rows[i].error??""]:
        [scan.field_density,comp.args.basis==="annular"?scan.obscuration:null,x[i]]),...row]))));
}
const SPOT_COLORS=["#1854db","#129437","#e02929","#8340b0","#d87b00","#008b9d","#ba397d","#67732b","#636363","#85282d","#0d7771","#7960aa"];
const SPOT_MARKERS=["+","s","^","o","x","D","v","P","<",">","*","h"];
function fmtWaveNm(w){
  const n=Number(w);
  return Number.isFinite(n)?String(Number(n.toPrecision(6))):String(w??"");
}
function niceTickStep(span){
  if(!(span>0))return 1;
  const raw=span/5,pow=Math.pow(10,Math.floor(Math.log10(raw))),norm=raw/pow;
  const step=norm<=1.2?1:norm<=2.4?2:norm<=5.5?5:10;
  return step*pow;
}
function drawSpotMarker(ctx,marker,x,y,r,color){
  ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=1.15;
  if(marker==="+"){
    ctx.beginPath();ctx.moveTo(x-r,y);ctx.lineTo(x+r,y);ctx.moveTo(x,y-r);ctx.lineTo(x,y+r);ctx.stroke();
  }else if(marker==="x"){
    const d=r*0.78;ctx.beginPath();ctx.moveTo(x-d,y-d);ctx.lineTo(x+d,y+d);ctx.moveTo(x+d,y-d);ctx.lineTo(x-d,y+d);ctx.stroke();
  }else if(marker==="s"){
    const s=r*1.45;ctx.fillRect(x-s/2,y-s/2,s,s);
  }else if(marker==="^"){
    ctx.beginPath();ctx.moveTo(x,y-r*1.05);ctx.lineTo(x+r*0.95,y+r*0.85);ctx.lineTo(x-r*0.95,y+r*0.85);ctx.closePath();ctx.fill();
  }else if(marker==="v"){
    ctx.beginPath();ctx.moveTo(x,y+r*1.05);ctx.lineTo(x+r*0.95,y-r*0.85);ctx.lineTo(x-r*0.95,y-r*0.85);ctx.closePath();ctx.fill();
  }else if(marker==="D"){
    ctx.beginPath();ctx.moveTo(x,y-r);ctx.lineTo(x+r,y);ctx.lineTo(x,y+r);ctx.lineTo(x-r,y);ctx.closePath();ctx.fill();
  }else{
    ctx.beginPath();ctx.arc(x,y,r*0.8,0,Math.PI*2);ctx.fill();
  }
}
function summarizeZemaxField(fieldRows){
  let sumR2=0,count=0,geo=0,arrived=0,launched=0,center=null;
  for(const r of fieldRows){
    arrived+=r.arrived??0;launched+=r.launched??0;
    if(!center&&r.center_mm)center=r.center_mm;
    if(r.center_mm&&r.spots_mm?.length){
      for(const [x,y] of r.spots_mm){
        const dx=(x-r.center_mm[0])*1000,dy=(y-r.center_mm[1])*1000,r2=dx*dx+dy*dy;
        sumR2+=r2;count++;
        const dist=Math.sqrt(r2);if(dist>geo)geo=dist;
      }
    }else if(r.rms_um!=null&&r.arrived>0){
      sumR2+=r.rms_um*r.rms_um*r.arrived;count+=r.arrived;
      if((r.geo_um??0)>geo)geo=r.geo_um;
    }
  }
  return {
    row:fieldRows[0],
    rms_um:count>0?Math.sqrt(sumR2/count):null,
    geo_um:count>0?geo:null,
    arrived,launched,center_mm:center,
  };
}
function drawZemaxSpots(comp,card,nativeData=null){
  const rows=comp.rows,groups=new Map();
  for(const row of rows){
    const key=row.field_number??row.field_deg;
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(row);
  }
  const fields=[...groups.values()];
  const fieldSummaries=fields.map(summarizeZemaxField);

  // KPI highlight cards matching Optiland standard_spot
  const highlights=document.createElement("div");
  highlights.className="resultHighlights";
  const validRms=fieldSummaries.filter(f=>Number.isFinite(f.rms_um));
  if(validRms.length){
    const worst=validRms.reduce((a,b)=>b.rms_um>a.rms_um?b:a);
    const box=document.createElement("div");
    box.append(reportElement("span","Zemax 最大 RMS 半径"),reportElement("strong",fmt(worst.rms_um,3)+" μm"),reportElement("small",opticalFieldLabel(worst.row)));
    highlights.append(box);
  }
  const validGeo=fieldSummaries.filter(f=>Number.isFinite(f.geo_um));
  if(validGeo.length){
    const worst=validGeo.reduce((a,b)=>b.geo_um>a.geo_um?b:a);
    const box=document.createElement("div");
    box.append(reportElement("span","Zemax 最大 GEO 半径"),reportElement("strong",fmt(worst.geo_um,3)+" μm"),reportElement("small",opticalFieldLabel(worst.row)));
    highlights.append(box);
  }
  const validThru=fieldSummaries.filter(f=>f.launched>0);
  if(validThru.length){
    const worst=validThru.reduce((a,b)=>(b.arrived/b.launched)<(a.arrived/a.launched)?b:a);
    const box=document.createElement("div");
    box.append(reportElement("span","Zemax 最低通光比例"),reportElement("strong",fmt(100*worst.arrived/worst.launched,3)+" %"),reportElement("small",opticalFieldLabel(worst.row)+" · "+worst.arrived+"/"+worst.launched));
    highlights.append(box);
  }
  if(highlights.childElementCount)card.append(highlights);

  const autoMaxGeo=Math.max(...fieldSummaries.map(f=>f.geo_um??0),...rows.map(r=>r.geo_um??0),0);
  let scale=comp.args?.plot_scale_um||0;
  if(!(scale>0)){
    const zemaxAuto=2.2*autoMaxGeo;
    if(nativeData?.plot_scale_um>0&&zemaxAuto<=nativeData.plot_scale_um*1.15)scale=nativeData.plot_scale_um;
    else scale=zemaxAuto;
  }

  // Metadata bar matching Optiland .analysisMetaBar
  const waves=[...new Set(rows.map(r=>fmtWaveNm(r.wavelength_nm)))];
  const refLabel=comp.reference==="chief_ray"?"主光线 "+fmtWaveNm(comp.reference_nm)+" nm":
    comp.reference==="centroid"?"加权质心":"逐谱线质心";
  const launchedPerField=fieldSummaries[0]?.launched??0;
  const metaBar=document.createElement("div");
  metaBar.className="analysisMetaBar";
  metaBar.textContent=[
    "Zemax"+(comp.opticstudio?" "+comp.opticstudio:""),
    waves.join("/")+" nm",
    refLabel,
    launchedPerField?launchedPerField+" 光线/场":null,
    scale>0?"图格 "+fmt(scale,3)+" μm":null,
  ].filter(Boolean).join(" · ");
  card.append(metaBar);

  if(scale>0){
    const cols=Math.min(3,fields.length),gridRows=Math.ceil(fields.length/cols);
    const dpr=2;
    const cellW=310,cellH=315,plotSize=224,marginL=52,marginT=64,padTop=34,padBottom=46,padX=14;
    const W=cols*cellW+padX*2,H=padTop+gridRows*cellH+padBottom;
    const canvas=document.createElement("canvas");
    canvas.width=W*dpr;canvas.height=H*dpr;
    canvas.className="spotPlotImg";
    const ctx=canvas.getContext("2d");
    ctx.scale(dpr,dpr);
    ctx.fillStyle="#ffffff";ctx.fillRect(0,0,W,H);

    // Suptitle matching Optiland
    const refEn=comp.reference==="chief_ray"?fmtWaveNm(comp.reference_nm)+" nm chief ray":"weighted centroid";
    ctx.fillStyle="#111827";
    ctx.font="500 13.5px 'Segoe UI', system-ui, sans-serif";
    ctx.textAlign="center";ctx.textBaseline="middle";
    ctx.fillText("Zemax spot diagram · "+refEn+" · scale "+Number(scale.toPrecision(3))+" μm",W/2,18);

    const half=scale/2,step=niceTickStep(scale);
    const ticks=[];
    for(let v=-Math.floor(half/step)*step;v<=half+1e-9;v+=step){
      const clean=Math.abs(v)<1e-9?0:Number(v.toPrecision(6));
      if(Math.abs(clean)<=half+1e-9)ticks.push(clean);
    }
    const useSymbols=comp.args?.symbols!==false;

    fields.forEach((fieldRows,i)=>{
      const col=i%cols,rowIdx=Math.floor(i/cols);
      const ox=padX+col*cellW+marginL,oy=padTop+rowIdx*cellH+marginT;
      const cx=ox+plotSize/2,cy=oy+plotSize/2;
      const k=plotSize/scale; // px per μm
      const summary=fieldSummaries[i];

      // 3-line subplot title matching Optiland
      ctx.fillStyle="#111827";
      ctx.font="500 11.5px 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign="center";ctx.textBaseline="alphabetic";
      ctx.fillText(opticalFieldLabel(fieldRows[0]),cx,oy-34,cellW-12);
      const metrics=summary.rms_um!=null
        ?"RMS "+fmt(summary.rms_um,3)+" μm  |  GEO "+fmt(summary.geo_um,3)+" μm"
        :"No valid reference / rays";
      ctx.fillText(metrics,cx,oy-19,cellW-12);
      const imgTxt=summary.center_mm
        ?"Image ("+fmt(summary.center_mm[0],5)+", "+fmt(summary.center_mm[1],5)+") mm"
        :"Image —";
      ctx.fillText(imgTxt,cx,oy-5,cellW-12);

      // Gridlines & ticks
      ctx.strokeStyle="#d9dee5";ctx.lineWidth=0.75;
      ctx.beginPath();
      for(const t of ticks){
        const px=cx+t*k,py=cy-t*k;
        ctx.moveTo(px,oy);ctx.lineTo(px,oy+plotSize);
        ctx.moveTo(ox,py);ctx.lineTo(ox+plotSize,py);
      }
      ctx.stroke();

      // Plot points (clipped to box)
      ctx.save();
      ctx.beginPath();ctx.rect(ox,oy,plotSize,plotSize);ctx.clip();
      ctx.globalAlpha=0.85;
      for(const r of fieldRows){
        if(!r.center_mm||!r.spots_mm?.length)continue;
        const idx=(r.line??0)%SPOT_COLORS.length;
        const color=SPOT_COLORS[idx];
        const marker=useSymbols?SPOT_MARKERS[idx%SPOT_MARKERS.length]:"o";
        const mr=useSymbols?2.4:1.6;
        for(const [x,y] of r.spots_mm){
          const px=cx+(x-r.center_mm[0])*1000*k;
          const py=cy-(y-r.center_mm[1])*1000*k;
          drawSpotMarker(ctx,marker,px,py,mr,color);
        }
      }
      ctx.restore();

      // Axis border & tick marks/labels
      ctx.strokeStyle="#334155";ctx.lineWidth=0.95;
      ctx.strokeRect(ox,oy,plotSize,plotSize);
      ctx.fillStyle="#334155";ctx.font="10.5px 'Segoe UI', system-ui, sans-serif";
      for(const t of ticks){
        const px=cx+t*k,py=cy-t*k;
        ctx.beginPath();
        ctx.moveTo(px,oy+plotSize);ctx.lineTo(px,oy+plotSize+3.5);
        ctx.moveTo(ox,py);ctx.lineTo(ox-3.5,py);
        ctx.stroke();
        ctx.textAlign="center";ctx.textBaseline="top";
        ctx.fillText(String(t),px,oy+plotSize+5);
        ctx.textAlign="right";ctx.textBaseline="middle";
        ctx.fillText(String(t),ox-6,py);
      }
      // Axis titles
      ctx.fillStyle="#1e293b";ctx.font="11px 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign="center";ctx.textBaseline="top";
      ctx.fillText("X (μm)",cx,oy+plotSize+20);
      ctx.save();
      ctx.translate(ox-36,cy);ctx.rotate(-Math.PI/2);
      ctx.textAlign="center";ctx.textBaseline="bottom";
      ctx.fillText("Y (μm)",0,0);
      ctx.restore();
    });

    // Centered bottom legend box matching Optiland matplotlib legend
    const legItems=fields[0].map(r=>({
      line:r.line??0,
      text:fmtWaveNm(r.wavelength_nm)+" nm",
      color:SPOT_COLORS[(r.line??0)%SPOT_COLORS.length],
      marker:useSymbols?SPOT_MARKERS[(r.line??0)%SPOT_MARKERS.length]:"o",
    }));
    ctx.font="11.5px 'Segoe UI', system-ui, sans-serif";
    const itemW=legItems.map(it=>ctx.measureText(it.text).width+26);
    const totalLegW=itemW.reduce((a,b)=>a+b,0)+12,legH=24;
    const legX=(W-totalLegW)/2,legY=H-legH-10;
    ctx.fillStyle="#ffffff";ctx.strokeStyle="#cbd5e1";ctx.lineWidth=0.9;
    ctx.beginPath();if(ctx.roundRect)ctx.roundRect(legX,legY,totalLegW,legH,4);else ctx.rect(legX,legY,totalLegW,legH);ctx.fill();ctx.stroke();
    let lx=legX+12;
    for(let i=0;i<legItems.length;i++){
      const it=legItems[i],my=legY+legH/2;
      drawSpotMarker(ctx,it.marker,lx+4,my,3.2,it.color);
      ctx.fillStyle="#1e293b";ctx.textAlign="left";ctx.textBaseline="middle";
      ctx.fillText(it.text,lx+13,my+0.5);
      lx+=itemW[i];
    }

    card.append(canvas);
  }
  if(!comp.comparison_rows?.length)opticalTable(card,"Zemax 点列",["视场","波长 nm","到达 / 发射","RMS μm","GEO μm"],
    rows.map(r=>[opticalFieldLabel(r),fmtWaveNm(r.wavelength_nm),r.arrived+" / "+r.launched,textNum(r.rms_um),textNum(r.geo_um)]));
  if(rows.some(r=>r.spots_mm?.length))card.append(bar(control("导出 Zemax 点列 CSV",()=>saveTableCsv("Zemax 点列",
    ["波长 nm","场号","视场 X","视场 Y","视场单位","Hx","Hy","像面 X mm","像面 Y mm","参考 X mm","参考 Y mm"],
    rows.flatMap(r=>r.spots_mm.map(([x,y])=>[r.wavelength_nm,r.field_number,r.field_x,r.field_deg,r.field_unit??"°",
      r.hx,r.hy,x,y,r.center_mm?.[0],r.center_mm?.[1]]))))));
}
function zemaxMtfSeries(labels,values){
  const fieldOrder=[];
  const isDiffLimit=name=>/衍射极限|diffraction\s*limit/i.test(name);
  const isSagittal=name=>/弧矢|sagittal|\bS$/i.test(name);
  const fieldKey=name=>name.replace(/\s*[·・\-]\s*(子午|弧矢|tangential|sagittal)\s*$/i,"").trim();
  return labels.map((name,i)=>{
    const y=values.map(row=>row[i]);
    if(isDiffLimit(name))return {name,y,color:"#64748b",dashed:true};
    const fk=fieldKey(name);
    let fi=fieldOrder.indexOf(fk);
    if(fi<0){fi=fieldOrder.length;fieldOrder.push(fk);}
    return {name,y,color:palette(fi),dashed:isSagittal(name)};
  });
}
function drawZemaxWavefrontMap(comp,values,host,kpiParent){
  let lo=Infinity,hi=-Infinity,sum=0,count=0;
  for(const row of values)for(const v of row)if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);sum+=v;count++;}
  if(!count){host.append(reportElement("p","波前 · λ 无有效采样点"));return;}
  const mean=sum/count;
  let sq=0;
  for(const row of values)for(const v of row)if(Number.isFinite(v)){const d=v-mean;sq+=d*d;}
  const rms=Math.sqrt(sq/count),pv=hi-lo;
  if(kpiParent){
    const hl=document.createElement("div");
    hl.className="resultHighlights";
    const b1=document.createElement("div");
    b1.append(reportElement("span","Zemax 波前 RMS"),reportElement("strong",fmt(rms,5)+" λ"),reportElement("small",opticalFieldLabel(comp)));
    const b2=document.createElement("div");
    b2.append(reportElement("span","Zemax 峰谷值 PV"),reportElement("strong",fmt(pv,5)+" λ"),reportElement("small",fmtWaveNm(comp.wavelength_nm)+" nm · "+opticalFieldLabel(comp)));
    hl.append(b1,b2);
    kpiParent.insertBefore(hl,host);
  }
  const amplitude=Math.max(Math.abs(lo),Math.abs(hi));
  const canvas=document.createElement("canvas");
  canvas.width=520;canvas.height=570;
  canvas.className="psf";
  const ctx=canvas.getContext("2d");
  const rows=values.length,cols=values[0]?.length||0;
  const off=document.createElement("canvas");
  off.width=cols;off.height=rows;
  const octx=off.getContext("2d");
  const img=octx.createImageData(cols,rows);
  const hslToRgb=(h,s,l)=>{
    const c=(1-Math.abs(2*l-1))*s,x=c*(1-Math.abs(((h/60)%2+2)%2-1)),m=l-c/2;
    let r=0,g=0,b=0;
    const hh=((h%360)+360)%360;
    if(hh<60){r=c;g=x;}else if(hh<120){r=x;g=c;}else if(hh<180){g=c;b=x;}
    else if(hh<240){g=x;b=c;}else if(hh<300){r=x;b=c;}else{r=c;b=x;}
    return [Math.round((r+m)*255),Math.round((g+m)*255),Math.round((b+m)*255)];
  };
  for(let r=0;r<rows;r++){
    for(let c=0;c<cols;c++){
      const v=values[r][c];
      if(!Number.isFinite(v))continue;
      const ratio=amplitude===0?0:Math.max(-1,Math.min(1,v/amplitude));
      const [R,G,B]=hslToRgb(125-115*ratio,0.78,0.41);
      const p=((rows-1-r)*cols+c)*4;
      img.data[p]=R;img.data[p+1]=G;img.data[p+2]=B;img.data[p+3]=255;
    }
  }
  octx.putImageData(img,0,0);
  ctx.imageSmoothingEnabled=true;
  ctx.drawImage(off,60,60,400,400);
  const color=ratio=>`hsl(${125-115*ratio} 78% 41%)`;
  const scale=ctx.createLinearGradient(60,0,460,0);
  for(let i=0;i<=40;i++)scale.addColorStop(i/40,color(amplitude?i/20-1:0));
  ctx.fillStyle=scale;ctx.fillRect(60,526,400,10);
  ctx.font="17px sans-serif";ctx.fillStyle="#254762";ctx.textAlign="center";
  for(const sign of [-1,0,1])ctx.fillText(Number((sign*amplitude).toPrecision(4))+" λ",260+sign*200,559,114);
  const fig=document.createElement("figure");
  fig.append(reportElement("figcaption","Zemax 全瞳 OPD · "+fmtWaveNm(comp.wavelength_nm)+" nm · "+opticalFieldLabel(comp)),canvas);
  host.append(fig);
}
function drawZemaxFootprint(fp,card){
  const rMax=Math.max(fp.semi_diameter_mm||0,fp.max_radius_mm||0,1e-3)*1.12;
  const canvas=document.createElement("canvas");
  canvas.width=520;canvas.height=520;
  const ctx=canvas.getContext("2d");
  ctx.fillStyle="#ffffff";ctx.fillRect(0,0,520,520);
  const cx=260,cy=260,k=210/rMax;
  ctx.strokeStyle="#e2e8f0";ctx.lineWidth=1;
  ctx.beginPath();ctx.moveTo(40,cy);ctx.lineTo(480,cy);ctx.moveTo(cx,40);ctx.lineTo(cx,480);ctx.stroke();
  if(fp.semi_diameter_mm>0){
    ctx.strokeStyle="#334155";ctx.lineWidth=1.5;ctx.setLineDash([5,4]);
    ctx.beginPath();ctx.arc(cx,cy,fp.semi_diameter_mm*k,0,Math.PI*2);ctx.stroke();
    ctx.setLineDash([]);
  }
  fp.fields.forEach((f,i)=>{
    ctx.fillStyle=palette(i);
    for(const [x,y] of f.xy_mm??[]){
      ctx.beginPath();ctx.arc(cx+x*k,cy-y*k,2.2,0,Math.PI*2);ctx.fill();
    }
  });
  const fig=document.createElement("figure");
  fig.append(reportElement("figcaption","Zemax 镜面足迹 · 面 "+fp.surface+" · "+fmtWaveNm(fp.wavelength_nm)+" nm · 半口径 "+fmt(fp.semi_diameter_mm,3)+" mm"),canvas);
  card.append(fig);
  opticalTable(card,"Zemax 镜面足迹",["视场","到达 / 发射","最大半径 mm"],
    fp.fields.map(f=>[opticalFieldLabel(f),f.arrived+" / "+f.launched,fmt(f.max_radius_mm,4)]));
}
function drawZemaxSpotMatrix(sm,card){
  const table=document.createElement("table");
  table.className="spot-matrix";
  const slices=sm.slices??[];
  if(!slices.length)return;
  const fieldKeys=[...new Set(slices[0].rows.map(r=>r.field_number??r.field_deg))];
  const maxGeo=Math.max(...slices.flatMap(s=>s.rows.map(r=>r.geo_um??0)),0);
  const scale=maxGeo>0?2.2*maxGeo:10;
  const thead=table.createTHead().insertRow();
  thead.append(reportElement("th","视场 \ 离焦 mm"),...slices.map(s=>reportElement("th",fmt(s.defocus_mm,4)+" mm")));
  const tbody=table.createTBody();
  for(const fk of fieldKeys){
    const tr=tbody.insertRow();
    const sampleRow=slices[0].rows.find(r=>(r.field_number??r.field_deg)===fk);
    tr.append(reportElement("th",opticalFieldLabel(sampleRow)));
    for(const s of slices){
      const td=tr.insertCell();
      const fRows=s.rows.filter(r=>(r.field_number??r.field_deg)===fk);
      const c=document.createElement("canvas");
      c.width=140;c.height=140;
      const ctx=c.getContext("2d");
      ctx.fillStyle="#ffffff";ctx.fillRect(0,0,140,140);
      ctx.strokeStyle="#cbd5e1";ctx.strokeRect(4,4,132,132);
      const k=128/scale;
      for(const r of fRows){
        if(!r.center_mm||!r.spots_mm?.length)continue;
        const idx=(r.line??0)%SPOT_COLORS.length;
        const color=SPOT_COLORS[idx],marker=SPOT_MARKERS[idx%SPOT_MARKERS.length];
        for(const [x,y] of r.spots_mm){
          drawSpotMarker(ctx,marker,70+(x-r.center_mm[0])*1000*k,70-(y-r.center_mm[1])*1000*k,1.8,color);
        }
      }
      const sum=summarizeZemaxField(fRows);
      td.append(c,reportElement("small",sum.rms_um!=null?"RMS "+fmt(sum.rms_um,2)+" μm":"—"));
    }
  }
  card.append(reportElement("p","Zemax 点列图矩阵 · 图格 "+fmt(scale,3)+" μm · 参考 "+fmtWaveNm(sm.reference_nm)+" nm"),table);
}
function drawZemaxAnalysis(comp,card,nativeData=null){
  if(comp.rows?.length)drawZemaxSpots(comp,card,nativeData);
  if(comp.footprint)drawZemaxFootprint(comp.footprint,card);
  if(comp.spot_matrix)drawZemaxSpotMatrix(comp.spot_matrix,card);
  const tables=zemaxTables(comp);
  const multiGrid=tables.length>1&&(comp.native_analysis?.ray_fan||comp.native_analysis?.wavefront||comp.native_analysis?.field_curvature||comp.native_analysis?.relative_illumination);
  const chartHost=multiGrid?document.createElement("div"):card;
  if(multiGrid){chartHost.className="analysisCharts";card.append(chartHost);}
  for(const table of tables){
    const {title,x,values,labels,grid}=table;
    if(comp.native_analysis?.zernike_fields||comp.native_analysis?.zernike_vs_field){
      drawZemaxZernike(comp,table,card);
      continue;
    }
    if(comp.native_analysis?.wavefront||comp.native_analysis?.zernike){
      const map=comp.native_analysis.wavefront;
      card.append(control("导出 Zemax "+title+" CSV",()=>saveTableCsv("Zemax-"+title,
        ["波长 nm","场号","视场 X","视场 Y","单位","瞳面采样",map?"去倾斜":"制式",table.axis,...labels],
        values.map((row,i)=>[comp.wavelength_nm,comp.field_number,comp.field_x,comp.field_deg,comp.field_unit,
          comp.options.grid,map?map.settings.remove_tilt:"standard",x[i],...row]))));
    }
    if(grid){
      if(comp.native_analysis?.wavefront){
        drawZemaxWavefrontMap(comp,values,chartHost,card);
        continue;
      }
      let lo=Infinity,hi=-Infinity;
      for(const row of values)for(const v of row)if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}
      if(!Number.isFinite(lo)){chartHost.append(reportElement("p",title+" 无有效采样点"));continue;}
      densityMap(title+" · "+lo.toPrecision(5)+" 至 "+hi.toPrecision(5),values,false,hi-lo||1,chartHost,lo);
    }else if(comp.native_analysis?.huygens_mtf){
      chart("Zemax · "+title,x,zemaxMtfSeries(labels,values),chartHost,null,{axes:"频率 lp/mm → MTF",scaleMax:1});
      mtfFrequencyReadout(card,x,(i,target)=>analysisTable(["原生曲线","MTF"],
        labels.map((label,j)=>[label,textNum(values[i][j],7)]),target));
      const selected=comp.field_number!=null;
      card.append(control("导出 Zemax MTF CSV",()=>saveTableCsv("Zemax-Huygens-MTF",
        [...(selected?["场号","视场 X","视场 Y","视场单位"]:[]),"频率 lp/mm",...labels],
        values.map((row,i)=>[...(selected?[comp.field_number,comp.field_x,comp.field_deg,comp.field_unit]:[]),x[i],...row]))));
    }else if(comp.fft_mtf||comp.native_analysis?.geo_mtf){
      chart("Zemax · "+title,x,zemaxMtfSeries(labels,values),chartHost,null,{axes:"频率 lp/mm → MTF",scaleMax:1});
    }else if(comp.native_analysis?.focus_mtf||comp.native_analysis?.geo_focus_mtf||comp.native_analysis?.huygens_focus_mtf){
      chart("Zemax · "+title,x,zemaxMtfSeries(labels,values),chartHost,null,{axes:"离焦 mm → MTF",scaleMax:1});
    }else if(comp.native_analysis?.mtf_field||comp.native_analysis?.huygens_field_mtf){
      chart("Zemax · "+title,x,zemaxMtfSeries(labels,values),chartHost,null,{axes:"视场 → MTF",scaleMax:1});
    }else if(comp.native_analysis?.ray_fan){
      chart("Zemax · "+title,x,labels.map((name,i)=>({name,y:values.map(row=>row[i]),color:palette(i)})),
        chartHost,null,{axes:"归一化瞳坐标 → 像差 μm"});
    }else{
      const axes=table.axis?table.axis+" → 数值":"横坐标 → 纵坐标";
      chart("Zemax · "+title,x,labels.map((name,i)=>({name,y:values.map(row=>row[i]),
        color:palette(i),dashed:comp.options?.use_dashes&&i%2===1})),chartHost,null,{axes});
    }
  }
  if(comp.fft_mtf||comp.native_analysis){
    for(const analysis of Object.values(comp.fft_mtf?{fft_mtf:comp.fft_mtf}:comp.native_analysis)){
      if(!analysis)continue;
      if(analysis.metadata_note)card.append(reportElement("small",analysis.metadata_note+" 数值来自本次原生计算。"));
      if(analysis.text)card.append(reportElement("pre",analysis.text));
      else if(!tables.length&&analysis.data!=null)card.append(reportElement("pre",formatGenericText(analysis.data)));
    }
  }
}
function fftComparisonTable(comp){
  const d=comp.mtf_comparison;
  const notes=[];
  if(d.rows){
    const [lo,hi]=d.zemax_interval;
    notes.push((d.wavelength_nm==null?"复色":textWave(d.wavelength_nm)+" nm")+" · "+d.frequency+" lp/mm"+
      (lo===hi?"":" · Zemax 由 "+lo+"–"+hi+" lp/mm 线性插值"));
    notes.push("Optiland 逐谱线瞄准，瞳面 "+d.pupil_grid+"，FFT "+d.fft_grid+"，"+textPolLabel(d.polarization)+
      "。Zemax 主波长 "+textWave(comp.primary_wavelength_nm)+" nm，采样 "+comp.args.grid+
      (comp.options.use_polarization?"，启用偏振":"，忽略偏振"));
    if(d.weakest){
      const {optiland:a,zemax:b}=d.weakest;
      const label=(r,k)=>opticalFieldLabel(r)+" "+r.axis+" "+textNum(r[k]);
      notes.push("所选场最低 MTF　Optiland "+label(a,"optiland")+"　Zemax "+label(b,"zemax")+
        (a.field_number!==b.field_number?"　最弱场不同":a.axis!==b.axis?"　最弱方向不同":""));
    }
  }
  if(d.reason)notes.push(d.reason);
  return {notes,headers:["视场","方向","Optiland","Zemax","Zemax − Optiland"],
    rows:(d.rows??[]).map(r=>[opticalFieldLabel(r),r.axis,textNum(r.optiland),textNum(r.zemax),textNum(r.delta)])};
}
function renderEngineComparison(comp, host=null, nativeData=null) {
  if (host) host.replaceChildren();
  if (!comp) return null;
  const card = document.createElement("div");
  card.className = "engineCompareCard" + (comp.status === "unavailable" ? " unavailable" : "");
  const head = document.createElement("div");
  head.className = "engineCompareHead";
  const badge = document.createElement("span");
  badge.className = "engineBadge " + (comp.engine || "both");
  badge.textContent = comp.engine === "zemax" ? "Zemax 引擎" : "Optiland + Zemax";
  const meta = document.createElement("small");
  if (comp.status === "ok") {
    const parts = [
      comp.opticstudio ? "OpticStudio " + comp.opticstudio : "",
      comp.zos_mode === "extension" ? "交互扩展" : "独立实例",
      comp.prescription_checked ? "已回读核对处方" : "处方未核对",
      comp.reference === "chief_ray" ? fmt(comp.reference_nm, 2) + " nm 主光线参考" :
        comp.reference === "centroid" ? "按谱线权重取共同质心" :
        comp.reference === "per_line_centroid" ? "逐谱线质心" : "",
      comp.prescription_checked && comp.max_abs_delta_rms_um != null ? "最大 |ΔRMS| " + fmt(comp.max_abs_delta_rms_um, 4) + " μm" : "",
    ].filter(Boolean);
    meta.textContent = parts.join(" · ");
  } else {
    meta.textContent = comp.status === "unsupported" ? "仅支持 Optiland" : "Zemax 未完成，已保留 Optiland 结果";
  }
  head.append(badge, meta);
  card.append(head);

  if (comp.status === "ok") {
    if (comp.prescription_checked == null) {
      card.append(reportElement("p","旧记录缺少处方核对信息，请重新计算后比较。"));
    } else if(comp.engine==="both"){
      card.append(reportElement("small","下方依次显示 Zemax 和 Optiland 结果。"));
    }
    if (comp.readback_note) card.append(reportElement("p",comp.readback_note));
    if(comp.mtf_comparison){
      const table=fftComparisonTable(comp);
      for(const note of table.notes)card.append(reportElement("p",note));
      if(table.rows.length)analysisTable(table.headers,table.rows,card);
    }
    if(comp.fft_mtf&&zemaxFieldLabel(comp)){
      card.append(reportElement("p","FFT MTF · "+zemaxFieldLabel(comp)));
    }else if(comp.native_analysis?.huygens_mtf){
      card.append(reportElement("p",zemaxHuygensConditions(comp)));
    }else if(comp.native_analysis){
      const note={zernike:"单视场 Zernike 标准系数",zernike_fields:"全部系统场点 · Zernike Standard",
        zernike_vs_field:"Zernike 随视场 · 场密度 "+comp.native_analysis.zernike_vs_field?.settings.field_density,
        focus_mtf:"离焦 FFT MTF",huygens_psf:"惠更斯 PSF",fft_psf:"FFT PSF",wavefront:"波前图",
        ray_fan:"全视场光线扇",pupil_map:"偏振光瞳图",transmission:"偏振透过率",
        field_curvature:"场曲与畸变",longitudinal:"纵向像差",relative_illumination:"相对照度与横向色差",
        lateral_color:"横向色差",geo_energy:"几何包围能量",diff_energy:"衍射圈入能量",
        geo_mtf:"几何 MTF",geo_focus_mtf:"几何离焦 MTF",mtf_field:"FFT MTF 随视场",
        huygens_focus_mtf:"惠更斯离焦 MTF",huygens_field_mtf:"惠更斯 MTF 随视场",
        rms_field:"RMS 随视场",rms_field_map:"RMS 二维场分布",rms_focus:"RMS 离焦",rms_spectrum:"RMS 随波长",
        grid_distortion:"网格畸变",seidel:"赛德尔逐面像差",chromatic_focal_shift:"轴向色焦移",
        cardinal_points:"光学基点",interferogram:"干涉图",foucault:"傅科刀口阴影图",
        full_field:"全视场像差",fiber_coupling:"单模光纤耦合"};
      const op=Object.keys(comp.native_analysis)[0];
      card.append(reportElement("p",[note[op]??op,zemaxFieldLabel(comp),
        comp.wavelength_nm==null?"":comp.wavelength_nm+" nm",
        ["wavefront","zernike","zernike_fields","zernike_vs_field"].includes(op)&&comp.options?.grid?
          "瞳面 "+comp.options.grid+" × "+comp.options.grid:""].filter(Boolean).join(" · ")));
    }
    drawZemaxAnalysis(comp,card,nativeData);
  }
  if (comp.status === "unsupported") {
    card.append(reportElement("p",comp.message));
  } else if (comp.status === "unavailable") {
    const msg = reportElement("p", comp.message || "未检测到可用的本机 Zemax / OpticStudio 环境。");
    msg.className = "engineCompareMsg";
    card.append(msg);
  } else if (Array.isArray(comp.comparison_rows) && comp.comparison_rows.length) {
    const table = document.createElement("table");
    table.className = "engineCompareTable";
    const thead = document.createElement("thead");
    thead.innerHTML = "<tr><th>波长 nm</th><th>视场</th><th>Optiland RMS μm</th><th>Zemax RMS μm</th><th>ΔRMS μm</th><th>到达 (Optiland / Z)</th></tr>";
    const tbody = document.createElement("tbody");
    for (const r of comp.comparison_rows) {
      const tr = document.createElement("tr");
      const delta = !comp.prescription_checked || r.delta_rms_um == null ? "—" : (r.delta_rms_um >= 0 ? "+" : "") + fmt(r.delta_rms_um, 4);
      for (const value of [
        fmt(r.wavelength_nm, 2),opticalFieldLabel(r),
        r.native_rms_um == null ? "—" : fmt(r.native_rms_um, 3),
        r.zemax_rms_um == null ? "—" : fmt(r.zemax_rms_um, 3),
        r.reason || delta, (r.native_arrived ?? "—") + " / " + (r.zemax_arrived ?? "—")
      ]) tr.insertCell().textContent = value;
      tbody.append(tr);
    }
    table.append(thead, tbody);
    const scroll = document.createElement("div");
    scroll.className = "engineCompareRows";
    scroll.append(table);
    card.append(scroll, reportElement("small","ΔRMS = Zemax − Optiland。"));
    if (comp.mtf_note) card.append(reportElement("p","FFT MTF 未完成，"+comp.mtf_note));
  } else if (comp.single_ray || comp.polarization_ray) {
    const ray=comp.single_ray??comp.polarization_ray;
    for(const line of zemaxRayLines(ray))card.append(reportElement("p",line));
    card.append(control("导出 Zemax 光线 CSV",()=>{
      const {labels,values}=rayCsvConditions(ray);
      labels.push("像面 X mm","像面 Y mm","错误码","渐晕码");
      values.push(ray.xy_mm?.[0],ray.xy_mm?.[1],ray.error,ray.vignette);
      if(comp.polarization_ray){
        labels.push("透射强度","S0","S1","S2","S3","失败分量");
        values.push(ray.intensity,...(ray.stokes??[null,null,null,null]),ray.failed_state);
      }
      saveTableCsv("Zemax 光线",labels,[values]);
    }));
  }
  if (host) host.append(card);
  return card;
}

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
  const fieldName=f=>f.field_deg+"°";
  const current=[data.wavelength_nm!=null?data.wavelength_nm+" nm":"",data.field_deg!=null?fieldName(data):""].filter(Boolean).join(" · ");
  if(view==="working_fno"){
    const {x,y}=data.axes;
    item("入瞳直径 · X / Y",show(x.epd_mm)+" / "+show(y.epd_mm)+" mm",current+" · 光阑 S"+data.stop_surface);
    const rows=data.fields.map(({field_deg,working_fno})=>({field_deg,working_fno}));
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
    statistic("波前 RMS"+(rows.length>1?" 最大":""),"λ",rows,r=>r.rms_waves,fieldName);
    if(view==="opd")statistic("峰谷值 PV","λ",rows,r=>r.pv_waves,()=>current);
    else statistic("拟合残差 RMS"+(rows.length>1?" 最大":""),"λ",rows,r=>r.residual_waves,fieldName);
  }else if(view==="psf"){
    item("Strehl 比",Number.isFinite(data.strehl)?show(data.strehl):"—",current);
    item("像素尺寸",data.pixel_um.map(show).join(" × ")+" μm",data.shape.join(" × ")+" px");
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
function mtfAxis(fs){
  const frequency=fs[0].mtf.T.at_lp_mm;
  return {frequency,max:Math.max(100,frequency*1.25)};
}
function registerMtf(canvas,fs){
  if(!fs[0]?.mtf){curveData.delete(canvas);return;}
  const {max}=mtfAxis(fs);
  registerCurve(canvas,[],fs.flatMap(f=>["T","S"].map(k=>({
    name:f.field_deg+"° "+k,x:f.mtf[k].frequency,y:f.mtf[k].modulation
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

  if (isMain || isIndep) {
    settingsToggle = zBtn("▾ 设置", "打开或收起当前分析参数设置", "zSettingsBtn", (e) => {
      e.stopPropagation();
      setSettingsOpen(!win.classList.contains("zemaxSettingsOpen"));
    });
    settingsToggle.setAttribute("aria-expanded", "false");
    toolbar.append(settingsToggle);

    const refresh = zBtn("↻", "更新计算", "zRefreshBtn", () => {
      if (isMain) $("recalculate").click();
      else if (win.independentAnalysis?.update) win.independentAnalysis.update.click();
    });
    toolbar.append(refresh);

    const engSel = document.createElement("select");
    engSel.className = "zEngineSelect";
    engSel.title = "主图使用本地数据。Zemax 复算要求成功，双引擎对照可在复算失败时保留本地结果。";
    engSel.setAttribute("aria-label", "计算引擎");
    for (const [val, text] of [["native", "本地"], ["zemax", "Zemax 复算"], ["both", "双引擎对照"]]) {
      engSel.add(new Option(text, val));
    }
    const initEng = (typeof activeComputeEngine === "function" ? activeComputeEngine() : "native");
    engSel.value = initEng;
    engSel.dataset.engine = initEng;
    engSel.onchange = () => {
      engSel.dataset.overridden = "true";
      engSel.dataset.engine = engSel.value;
      if (isMain) $("recalculate").click();
      else if (win.independentAnalysis?.update) win.independentAnalysis.update.click();
    };
    toolbar.append(engSel);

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
      zBtn("数据", "查看原始数值表", "", () => $("inspectAnalysisData").click()),
      zBtn("副窗", "保留当前结果快照副窗", "", () => $("freeze").click()),
      zBtn("＋实时窗", "新建独立实时分析窗口", "", () => $("newIndependentAnalysis").click()),
      zBtn("报告", "加入多图报告", "", () => $("pinReport").click())
    );
  } else if (isIndep) {
    toolbar.append(
      zBtn("PNG", "保存分析图 PNG", "", () => win.independentAnalysis?.png?.click()),
      zBtn("数据", "查看原始数值表", "", () => win.independentAnalysis?.inspect?.click()),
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


function renderEngineComparison(comp, host=null) {
  if (host) host.replaceChildren();
  if (!comp) return null;
  const card = document.createElement("div");
  card.className = "engineCompareCard" + (comp.status === "unavailable" ? " unavailable" : "");
  const head = document.createElement("div");
  head.className = "engineCompareHead";
  const badge = document.createElement("span");
  badge.className = "engineBadge " + (comp.engine || "both");
  badge.textContent = comp.engine === "zemax" ? "Zemax 复算" : "双引擎对照";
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
    meta.textContent = comp.status === "unsupported" ? "仅本地计算" : "复算未完成，已保留本地结果";
  }
  head.append(badge, meta);
  card.append(head);

  if (comp.status === "ok") {
    if (comp.prescription_checked == null) {
      card.append(reportElement("p","旧记录缺少处方核对信息，请重新计算后比较。"));
    } else {
      card.append(reportElement("small","主图和主表使用本地数据，OpticStudio 结果单独列在此处。"));
    }
    if (comp.readback_note) card.append(reportElement("p",comp.readback_note));
    head.append(control("下载复算数据",()=>download(comp,"Zemax-"+comp.tool)));
  }
  if (comp.status === "unsupported") {
    card.append(reportElement("p",comp.message));
  } else if (comp.status === "unavailable") {
    const msg = reportElement("p", comp.message || "未检测到可用的本机 Zemax / OpticStudio 环境。");
    msg.className = "engineCompareMsg";
    const cfgBtn = control("配置 Zemax 安装目录", () => settingsDialog("engine"));
    card.append(msg, bar(cfgBtn));
  } else if (Array.isArray(comp.comparison_rows) && comp.comparison_rows.length) {
    const table = document.createElement("table");
    table.className = "engineCompareTable";
    const thead = document.createElement("thead");
    thead.innerHTML = "<tr><th>波长 nm</th><th>视场 °</th><th>本地 RMS μm</th><th>Zemax RMS μm</th><th>ΔRMS μm</th><th>到达 (本地 / Z)</th></tr>";
    const tbody = document.createElement("tbody");
    for (const r of comp.comparison_rows) {
      const tr = document.createElement("tr");
      const delta = !comp.prescription_checked || r.delta_rms_um == null ? "—" : (r.delta_rms_um >= 0 ? "+" : "") + fmt(r.delta_rms_um, 4);
      for (const value of [
        fmt(r.wavelength_nm, 2),fmt(r.field_deg, 2),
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
    card.append(scroll, reportElement("small","ΔRMS = Zemax − 本地。到达数不同时，两侧各自统计有效落点。"));
    if (comp.fft_mtf) card.append(reportElement("p","下载数据另含首视场、主波长的 Zemax FFT MTF 曲线。"));
    if (comp.mtf_note) card.append(reportElement("p","FFT MTF 未完成，"+comp.mtf_note));
  } else if (comp.single_ray) {
    const sr = comp.single_ray;
    const xy = sr.xy_mm ? "(" + fmt(sr.xy_mm[0], 5) + ", " + fmt(sr.xy_mm[1], 5) + ") mm" : "未到达像面";
    card.append(reportElement("p", "Zemax 实光线像面交点：" + xy + " · 错误码 " + sr.error + " · 渐晕 " + sr.vignette));
  } else if (comp.native_analysis) {
    const keys = Object.keys(comp.native_analysis);
    const condition = comp.field_deg == null ? "" : " · " + comp.field_deg + "° · " + comp.wavelength_nm + " nm";
    card.append(reportElement("p","OpticStudio " + keys.join("、") + condition + "。原生分析参数和数据可下载，未计算跨引擎差值。"));
  }
  if (host) host.append(card);
  return card;
}

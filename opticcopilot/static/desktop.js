"use strict";

let topLayer = 1, snapshotNumber = 0;
function front(win) {
  win.style.zIndex = ++topLayer;
  for (const w of $("desktop").children) {
    w.classList.toggle("front",w === win);
    w.tab?.classList.toggle("active",w === win);
  }
}
function fitWindow(win) {
  if (win.classList.contains("full") || win.classList.contains("compareHalf") || win.classList.contains("docked")) return;
  const box=$("desktop").getBoundingClientRect();
  win.style.left=Math.max(-box.left,Math.min(win.offsetLeft,innerWidth-box.left-win.offsetWidth))+"px";
  win.style.top=Math.max(-box.top,Math.min(win.offsetTop,innerHeight-box.top-win.offsetHeight))+"px";
}
function closeWindow(win, keep = false) {
  win.querySelector(".windowMenu:popover-open")?.hidePopover();
  win.hidden = true;
  if (!keep) {
    win.jobGeneration=(win.jobGeneration??0)+1;
    if(win.id==="analysis")discardLiveAnalysisState();
    win.tab.remove();
    if(win.independentAnalysis){
      win.independentAnalysis.closed=true;
      clearTimeout(win.independentAnalysis.timer);
    }
    if (win.classList.contains("snapshot")||win.independentAnalysis) win.remove();
  }
  win.tab.classList.remove("active");
  refreshDockLayout();
  if (win.id === "assistant") $("toggleAgent").setAttribute("aria-expanded","false");
}
function openWindow(id, title) {
  const win = $(id);
  if(win.dataset.dockSide&&[...$("desktop").children].some(other=>other!==win&&other.tab?.isConnected&&other.dataset.dockSide===win.dataset.dockSide))
    clearWindowDock(win,true);
  win.querySelector(".windowTitle strong").textContent = win.tab.textContent = title;
  win.hidden = false;
  if (!win.tab.isConnected) $("tray").append(win.tab);
  refreshDockLayout();
  if (id === "assistant") $("toggleAgent").setAttribute("aria-expanded","true");
  front(win);
  fitWindow(win);
}
function renameSnapshot(win, button) {
  const title = win.querySelector(".windowTitle strong");
  if (title.hidden) return;
  const input = document.createElement("input");
  input.className = "snapshotName";
  input.setAttribute("aria-label","快照名称");
  input.value = title.textContent;
  title.hidden = true;
  title.before(input);
  const finish = (accept, focus) => {
    const name = input.value.trim();
    if (accept && name) {
      title.textContent = win.tab.textContent = name;
      title.title = win.tab.title = name;
    }
    input.onblur = null;
    input.remove();
    title.hidden = false;
    if (focus) button.focus();
  };
  input.onpointerdown = input.ondblclick = e => e.stopPropagation();
  input.onkeydown = e => {
    if (!["Enter","Escape"].includes(e.key)) return;
    e.stopPropagation();
    if (e.isComposing) return;
    e.preventDefault();
    finish(e.key === "Enter",true);
  };
  input.onblur = () => { if (input.isConnected) finish(false,false); };
  input.focus();
  input.select();
}
function closeOtherWindows(win) {
  for (const other of [...$("desktop").children])
    if (other!==win && other.tab?.isConnected) closeWindow(other);
  front(win);
}
const windowLayoutKey="optic.workbenchLayout";
function refreshDockLayout() {
  const box=$("desktop"), sides=new Set([...box.children].filter(w=>w.tab?.isConnected&&w.classList.contains("docked"))
    .map(w=>w.dataset.dockSide));
  const horizontal=sides.has("left")||sides.has("right");
  const row=horizontal&&sides.has("top")&&sides.has("bottom")?"25%":"50%";
  box.style.setProperty("--dock-top",sides.has("top")?row:"0%");
  box.style.setProperty("--dock-bottom",sides.has("bottom")?row:"0%");
}
const windowGeometry=win=>Object.fromEntries(["left","top","width","height"].map(key=>[key,win.style[key]]));
function clearWindowDock(win,restore=false) {
  if(restore&&win.floatGeometry)Object.assign(win.style,win.floatGeometry);
  delete win.floatGeometry;delete win.dataset.dockSide;
  win.classList.remove("docked");
  refreshDockLayout();
}
function setWindowDock(win,side) {
  if(side==="float") {clearWindowDock(win,true);fitWindow(win);return;}
  const occupied=[...$("desktop").children].some(w=>w!==win&&w.tab?.isConnected&&w.dataset.dockSide===side);
  if(occupied)throw Error("此停靠位置已有窗口，请先取消其停靠。");
  if(!win.classList.contains("docked")){
    win.floatGeometry=win.classList.contains("compareHalf")?{
      left:win.offsetLeft+"px",top:win.offsetTop+"px",width:win.offsetWidth+"px",height:win.offsetHeight+"px"
    }:windowGeometry(win);
  }
  win.classList.remove("compareHalf","full");delete win.dataset.compareSide;
  win.classList.add("docked");win.dataset.dockSide=side;
  Object.assign(win.style,{left:"",top:"",width:"",height:""});refreshDockLayout();front(win);
}
function saveWindowLayout() {
  const windows=[...$("desktop").children].filter(w=>w.tab?.isConnected);
  if(!windows.length)throw Error("请先打开需要保存布局的窗口。");
  const layout=windows.map(w=>({
    id:w.id,snapshot_created:w.snapshotCreated??w.windowCreated??null,geometry:windowGeometry(w),
    dock:w.dataset.dockSide??null,compare:w.dataset.compareSide??null,float_geometry:w.floatGeometry??null,
    full:w.classList.contains("full"),minimized:w.hidden,z:Number(w.style.zIndex)||0,
  }));
  localStorage.setItem(windowLayoutKey,JSON.stringify(layout));status("已保存当前窗口布局（不包含计算结果）");
}
function restoreWindowLayout() {
  const raw=localStorage.getItem(windowLayoutKey);
  if(!raw)throw Error("尚未保存窗口布局。");
  const layout=JSON.parse(raw),restored=[];
  for(const item of layout.sort((a,b)=>a.z-b.z)) {
    const w=$(item.id);
    // A snapshot ID may be recycled on a later page load. Match its original
    // creation timestamp as well, never recreate a closed result.
    if(!w?.tab||(w.classList.contains("snapshot")||w.independentAnalysis)&&(!w.tab.isConnected||item.snapshot_created!==(w.snapshotCreated??w.windowCreated)))continue;
    const connected=w.tab.isConnected;
    clearWindowDock(w);w.classList.remove("compareHalf","full");delete w.dataset.compareSide;
    Object.assign(w.style,item.geometry);
    if(item.dock){
      if(![...$("desktop").children].some(other=>other!==w&&other.tab?.isConnected&&other.dataset.dockSide===item.dock&&!layout.some(entry=>entry.id===other.id))){
        w.classList.add("docked");w.dataset.dockSide=item.dock;w.floatGeometry=item.float_geometry;
      }
    }else if(item.compare){w.classList.add("compareHalf");w.dataset.compareSide=item.compare;}
    w.classList.toggle("full",item.full);
    if(connected){
      w.hidden=item.minimized;w.style.zIndex=++topLayer;
      if(w.id==="assistant")$("toggleAgent").setAttribute("aria-expanded",String(!w.hidden));
      if(!w.hidden)fitWindow(w);
      restored.push(w);
    }
  }
  refreshDockLayout();
  const top=restored.filter(w=>!w.hidden).at(-1);
  if(top)front(top);
  else for(const w of restored){w.classList.remove("front");w.tab.classList.remove("active");}
  status("已恢复窗口布局；已关闭窗口和历史结果未重新打开。");
}
function windowMenu(win, head, before) {
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.textContent = "⋯";
  toggle.title = "窗口菜单";
  toggle.setAttribute("aria-label",toggle.title);
  const menu = document.createElement("div");
  menu.className = "windowMenu";
  menu.setAttribute("popover","auto");
  const closeOthers = document.createElement("button");
  closeOthers.type = "button";
  closeOthers.textContent = "关闭其他窗口";
  menu.append(closeOthers);
  for(const [side,title] of [["left","停靠左侧"],["right","停靠右侧"],["top","停靠上侧"],["bottom","停靠下侧"],["float","取消停靠"]]){
    const btn=document.createElement("button");btn.type="button";btn.textContent=title;
    btn.onclick=()=>{menu.hidePopover();guard(()=>setWindowDock(win,side));};
    menu.append(btn);
  }
  head.insertBefore(toggle,before);
  head.append(menu);
  toggle.popoverTargetElement = menu;
  menu.addEventListener("beforetoggle",e=>{
    if(e.newState==="open") closeOthers.disabled = ![...$("desktop").children].some(w=>w!==win&&w.tab?.isConnected);
  });
  menu.addEventListener("toggle",e=>{
    if(e.newState!=="open")return;
    const r=toggle.getBoundingClientRect(), m=menu.getBoundingClientRect();
    menu.style.left=Math.max(0,Math.min(r.left,window.innerWidth-m.width))+"px";
    menu.style.top=(r.bottom+m.height<=window.innerHeight?r.bottom:Math.max(0,r.top-m.height))+"px";
    if (!closeOthers.disabled) closeOthers.focus();
  });
  closeOthers.onclick = () => {
    menu.hidePopover();
    closeOtherWindows(win);
    toggle.focus();
  };
  menu.onkeydown = e => {
    if(e.key!=="Escape")return;
    e.preventDefault();e.stopPropagation();menu.hidePopover();toggle.focus();
  };
}
// Anchor the opposite edge even when reaching minimum size or the desktop boundary.
function setupResize(win){
  const modal=win instanceof HTMLDialogElement;
  for(const edge of ["n","s","e","w","nw","ne","se","sw"]){
    const handle=document.createElement("span");
    handle.className="resizeHandle";handle.dataset.edge=edge;
    handle.setAttribute("aria-hidden","true");
    handle.style.cursor=edge+"-resize";
    win.append(handle);
    handle.onpointerdown=event=>{
      if(event.button!==0||!event.isPrimary||win.classList.contains("full"))return;
      event.preventDefault();
      const parent=modal?document.documentElement:$("desktop");
      const rect=win.getBoundingClientRect(),origin=parent.getBoundingClientRect();
      const left=rect.left-(modal?0:origin.left),top=rect.top-(modal?0:origin.top);
      const right=left+rect.width,bottom=top+rect.height;
      const minX=modal?0:-origin.left,minY=modal?0:-origin.top;
      const minWidth=Math.min(rect.width,modal?300:350),minHeight=Math.min(rect.height,modal?160:225);
      handle.setPointerCapture(event.pointerId);
      handle.onpointermove=e=>{
        if(e.pointerId!==event.pointerId||!handle.hasPointerCapture(e.pointerId))return;
        const dx=e.clientX-event.clientX,dy=e.clientY-event.clientY;
        const x=edge.includes("w")?Math.max(minX,Math.min(left+dx,right-minWidth)):left;
        const y=edge.includes("n")?Math.max(minY,Math.min(top+dy,bottom-minHeight)):top;
        const r=edge.includes("e")?Math.min(innerWidth+minX,Math.max(left+minWidth,right+dx)):right;
        const b=edge.includes("s")?Math.min(innerHeight+minY,Math.max(top+minHeight,bottom+dy)):bottom;
        if(modal)win.classList.add("resized");
        else{
          if(win.classList.contains("docked"))clearWindowDock(win);
          win.classList.remove("compareHalf");delete win.dataset.compareSide;
        }
        Object.assign(win.style,{left:x+"px",top:y+"px",width:r-x+"px",height:b-y+"px"});
      };
      handle.onlostpointercapture=()=>{handle.onpointermove=null;};
    };
  }
  if(modal)win.addEventListener("close",()=>{
    if(!win.classList.contains("resized"))return;
    win.classList.remove("resized");
    for(const key of ["left","top","width","height"])win.style.removeProperty(key);
  });
}
function windowIconKind(win) {
  if (win.id === "optics") return "lens";
  if (win.id === "assistant") return "model";
  if (win.classList.contains("snapshot")) return "page";
  return "spot";
}
function initWindow(win) {
  win.hidden = true;
  win.classList.add("floating");
  const head = document.createElement("div");
  head.className = "windowTitle";
  const badge = typeof icon === "function" ? '<span class="winIcon" aria-hidden="true">' + icon(windowIconKind(win)) + '</span>' : "";
  head.innerHTML = badge + '<strong></strong><button title="最小化">−</button><button title="最大化或还原">□</button><button title="关闭">×</button>';
  const [min,full,close] = head.querySelectorAll("button");
  min.onclick = () => closeWindow(win,true);
  close.onclick = () => closeWindow(win);
  full.onclick = () => {win.classList.toggle("full");fitWindow(win);};
  if(win.id==="analysis"||win.classList.contains("independentAnalysis")||win.classList.contains("snapshot")){
    full.className="analysisFull";full.textContent="";
    full.setAttribute("aria-label","全屏或还原");
  }
  if (win.classList.contains("snapshot")) {
    const rename = document.createElement("button");
    rename.type = "button";
    rename.textContent = "✎";
    rename.title = "重命名快照";
    rename.setAttribute("aria-label",rename.title);
    rename.onclick = () => renameSnapshot(win,rename);
    head.insertBefore(rename,min);
  }
  windowMenu(win,head,min);
  const body = document.createElement("div");
  body.className = "windowBody";
  body.append(...win.childNodes);
  win.append(head,body);
  if (typeof setupAnalysisViewport === "function") setupAnalysisViewport(win);
  setupResize(win);
  win.tab = document.createElement("button");
  win.tab.onclick = () => openWindow(win.id,win.tab.textContent);
  win.onpointerdown = () => front(win);
  head.ondblclick = e => { if (!e.target.closest("button")) full.click(); };
  let x,y;
  head.onpointerdown = e => {
    if (e.target.closest("button") || win.classList.contains("full")) return;
    if(win.classList.contains("docked")){clearWindowDock(win,true);fitWindow(win);}
    if(win.classList.contains("compareHalf")){
      Object.assign(win.style,{left:win.offsetLeft+"px",top:win.offsetTop+"px",
        width:win.offsetWidth+"px",height:win.offsetHeight+"px"});
      win.classList.remove("compareHalf");
      delete win.dataset.compareSide;
    }
    x = e.clientX-win.offsetLeft; y = e.clientY-win.offsetTop;
    head.setPointerCapture(e.pointerId);
  };
  head.onpointermove = e => {
    if (!head.hasPointerCapture(e.pointerId)) return;
    win.style.left = e.clientX-x+"px";
    win.style.top = e.clientY-y+"px";
    fitWindow(win);
  };
}
function restoreWindows() {
  // A connected taskbar button is the existing distinction between a
  // minimized window and one that has been closed.
  const wins=[...$("desktop").children].filter(w=>w.tab?.isConnected);
  if(!wins.length)return;
  for(const w of wins){
    w.hidden=false;
    if(w.id==="assistant")$("toggleAgent").setAttribute("aria-expanded","true");
  }
  const top=wins.reduce((a,b)=>(Number(a.style.zIndex)||0)>(Number(b.style.zIndex)||0)?a:b);
  for(const w of $("desktop").children){
    w.classList.toggle("front",w===top);
    w.tab?.classList.toggle("active",w===top);
  }
}
function arrangeWindows(tile) {
  const wins = Array.from($("desktop").children).filter(w => w.tab.isConnected);
  const columns = Math.ceil(Math.sqrt(wins.length));
  const rows = Math.ceil(wins.length/columns);
  wins.forEach((win,i) => {
    clearWindowDock(win);
    win.classList.remove("full","compareHalf");
    delete win.dataset.compareSide;
    Object.assign(win.style, tile ? {
      left: (i%columns)*100/columns+"%", top: Math.floor(i/columns)*100/rows+"%",
      width:100/columns+"%", height:100/rows+"%"
    } : {left:(i%7)*30+"px",top:(i%7)*25+"px",width:"",height:""});
    openWindow(win.id,win.tab.textContent);
  });
}
function compareWindows() {
  const wins=[...$("desktop").children].filter(w=>w.tab?.isConnected);
  if(wins.length<2)throw Error("请先打开两个不同的窗口。");
  const panel=info("左右对照");
  const left=document.createElement("select"), right=document.createElement("select");
  for(const w of wins){
    left.add(new Option(w.tab.textContent,w.id));
    right.add(new Option(w.tab.textContent,w.id));
  }
  left.setAttribute("aria-label","左侧窗口");
  right.setAttribute("aria-label","右侧窗口");
  left.value=wins.find(w=>w.dataset.compareSide==="left")?.id??wins[0].id;
  right.value=wins.find(w=>w.dataset.compareSide==="right"&&w.id!==left.value)?.id??
    wins.find(w=>w.id!==left.value).id;
  const swap=control("交换左右",()=>{[left.value,right.value]=[right.value,left.value];});
  const apply=control("对照",()=>guard(()=>{
    if(left.value===right.value)throw Error("请选择两个不同窗口。");
    const a=$(left.value),b=$(right.value);
    if(!a?.tab?.isConnected||!b?.tab?.isConnected)throw Error("所选窗口已关闭，请重新选择。");
    for(const [win,side] of [[a,"left"],[b,"right"]]){
      clearWindowDock(win);
      win.classList.remove("full");
      win.classList.add("compareHalf");
      win.dataset.compareSide=side;
      Object.assign(win.style,{left:"",top:"",width:"",height:""});
      openWindow(win.id,win.tab.textContent);
    }
    $("workspaceInfo").close();
  }));
  panel.append("选择两个任务栏窗口，其他窗口位置保持不变。拖动标题栏可退出该窗的对照布局。",
    bar("左侧",left,"右侧",right,swap,apply));
}
function snapshotConditions(record, analysisName) {
  const a = record.args ?? {}, r = record.result ?? {}, l = record.lens ?? {};
  const zos=r.engine_comparison;
  const ray=zos?.single_ray??zos?.polarization_ray;
  const entries = values => [...new Set(values.filter(v=>v!=null))];
  const asList = v => Array.isArray(v)?v:v==null?[]:[v];
  const fields = entries([
    ...asList(r.field_deg), ...asList(a.huygens_all_fields||record.name==="zernike"&&r.fields?null:a.field_deg),
    ...asList(r.samples).map(row=>row?.field_deg),
    ...asList(r.fields).map(f=>typeof f==="number"?f:f?.field_deg),
    ...asList(r.lines).flatMap(line=>asList(line.fields).map(f=>f?.field_deg)),
  ]);
  const waves = entries([
    ...asList(r.wavelengths_nm), ...asList(r.wavelength_nm),
    ...asList(r.lines).map(line=>line?.wavelength_nm),
  ]);
  if(zos?.status==="ok"&&r.source==="zemax"){
    fields.push(...entries([ray?.field_deg,zos.field_deg,...asList(zos.fields_deg),...(zos.rows??[]).map(row=>row.field_deg)]));
    waves.push(...entries([ray?.wavelength_nm,zos.wavelength_nm,...asList(zos.wavelengths_nm),...(zos.rows??[]).map(row=>row.wavelength_nm)]));
    if(zos.fft_mtf||zos.native_analysis?.ray_fan){
      if(!fields.length)fields.push(...(zos.options?.field_deg==null?l.fields:[zos.options.field_deg]));
      if(!waves.length)waves.push(...(zos.options?.wavelength==null?l.wavelengths:[l.wavelengths[zos.options.wavelength]]));
    }
  }
  if (!fields.length && a.field_deg===null) fields.push(...asList(l.fields));
  if (!waves.length && a.line===null) waves.push(...asList(l.wavelengths));
  if (!waves.length && Number.isInteger(a.line) && l.wavelengths?.[a.line]!=null)
    waves.push(l.wavelengths[a.line]);
  const show = v=>v==null||v===""?"未记录":typeof v==="object"?JSON.stringify(v):String(v);
  const withUnit=(values,unit)=>values.length?values.join(" / ")+" "+unit:"未记录";
  const fieldRows=r.source==="zemax"?(zos.field_points??zos.rows??[ray??zos]):
    r.field_number!=null?[r]:["standard_spot","zernike"].includes(record.name)?
      asList(r.fields):asList(r.lines?.[0]?.fields??r.samples);
  const numbered=entries(fieldRows.filter(f=>f?.field_number!=null).map(opticalFieldLabel));
  const displayedNumber=record.analysis_window?.display?.mtfFieldNumber;
  const displayField=record.display_field??record.analysis_window?.display_field;
  const fieldUnitLabel=fieldUnit(l.field_type??"angle");
  const zemaxScan=zos?.native_analysis?.zernike_vs_field;
  let fieldSummary=numbered.length?numbered.join(" / "):withUnit(fields,fieldUnitLabel);
  if(record.name==="zernike"&&zernikeAxis(r.scan)&&r.fields)
    fieldSummary=r.scan+" · 物方幅值 "+withUnit(fields,r.fields[0].field_unit??"°");
  if(zemaxScan){
    const axis="Zemax "+zos.args.scan+" · "+withUnit(zemaxScan.data.index,zos.field_unit);
    fieldSummary=r.source==="zemax"?axis:fieldSummary+" / "+axis;
  }
  const sampling = [
    ["rings","环数"],["sampling","采样密度"],["distribution","采样分布"],
    ["grid","FFT 设置"],["fft_grid","实际 FFT 网格"],["pupil_grid","实际瞳网格"],
    ["pupil_spokes","入瞳方位数"],["pupil_tolerance","归一化半径容差"],
    ["pupil_refinements","入瞳加密级数"],["pupil_area_tolerance","通光面积比容差"],
    ...Object.entries(waveInputs).map(([key,[,label]])=>[key,label]),
    ["px","Px"],["py","Py"],["input_state","入射偏振"],["jx","Jx"],["jy","Jy"],
    ["x_phase_deg","X 相位 °"],["y_phase_deg","Y 相位 °"],
    ["beam_a","测量臂"],["beam_b","参考臂"],["calibration_radius","标定弦半径"],
    ["basis","Zernike 制式"],["terms","拟合项数"],["obscuration","遮拦比 ε"],["scan","扫描方向"],
    ...(record.name==="full_field"?fullFieldControls.map(id=>[id,analysisPresetLabel(id)]):[]),
    ["section_points","截面点数"],["map_size","二维场网格"],["steps","扫描步数"],
    ["frequency","频率 lp/mm"],["frequency_samples","频率点数"],
    ["huygens_pupil","积分瞳点数 / 轴"],["huygens_image","像面点数 / 轴"],["huygens_pitch_um","间距 μm（0 自动）"],
    ["field_points",record.name==="zernike"?"沿轴采样（0 自动）":"视场点数（0 原场点）"],["energy_bins","能量分箱"],["remove_tilt","去倾斜"],
  ].flatMap(([key,label])=>r[key]!=null||a[key]!=null?[label+"："+show(r[key]??a[key])]:[]);
  const referenceNm=r.reference_nm??(record.name==="standard_spot"?zos?.reference_nm:null);
  const reference = [
    r.reference??a.reference??a.energy_reference,
    r.kind==="interferogram"&&r.beam_a==null?"测量臂为理想球面波":null,
    r.kind==="interferogram"&&r.beam_b==null?"参考臂为理想球面波":null,
    r.include_opl?"主光线 A − B "+r.chief_opl_difference_mm+" mm · 光程相位偏置 "+r.opl_offset_waves+" λ":null,
    r.comparison?.reference_name?("实测阴影 "+r.comparison.reference_name):null,
    r.kind==="vignetting"?"光阑 S"+r.stop+" · "+r.aiming+" · 入瞳 Z "+r.pupil_z_mm+" mm":null,
    l.aperture_type==="objectCone"&&l.cone_sampling?"物方半锥角 "+l.aperture_value+"° · "+coneSamplingLabel(l.cone_sampling):null,
    ["imageFNO","workingFNO"].includes(l.aperture_type)?
      (l.aperture_type==="imageFNO"?"像方":"近轴工作")+" F/# "+l.aperture_value+
      (l.surfaces?.some(s=>s.surface_type==="toroidal")?" · "+(l.fno_axis??"y").toUpperCase()+"Z":"")+
      " · 参考波长 "+l.wavelengths[l.working_fno_line??0]+" nm":null,
    referenceNm!=null?"参考波长 "+referenceNm+" nm":
      Number.isInteger(a.reference_line)&&l.wavelengths?.[a.reference_line]!=null?
        "参考波长 "+l.wavelengths[a.reference_line]+" nm":null,
    r.reference_xy_mm!=null?"像面参考坐标 mm "+show(r.reference_xy_mm):null,
  ].filter(v=>v!=null).map(show);
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "快照计算条件";
  details.append(summary);
  analysisTable(["条件","生成快照时的计算记录"],[
    ["镜头",show(l.name)],["分析",analysisName+" · "+show(record.name)],
    ["分析引擎",zos?.status==="ok"?(r.source==="zemax"?"Zemax":"Optiland + Zemax"):"Optiland"],
    ...(zos?.status==="ok"?[["Zemax 参数",show(zos.fft_mtf?.settings??Object.values(zos.native_analysis??{})[0]?.settings??zos.args)]]:[]),
    ["计算视场",record.name==="full_field"&&r.x&&r.y?
      "中心 "+withUnit(fields,"°")+" · X "+r.x[0]+" 至 "+r.x.at(-1)+" · Y "+r.y[0]+" 至 "+r.y.at(-1)+" "+r.unit:
      fieldSummary],["计算谱线",withUnit(waves,"nm")],
    ["显示谱线",Number.isInteger(record.display_line??record.analysis_window?.display_line)&&l.wavelengths?.[record.display_line??record.analysis_window?.display_line]!=null?l.wavelengths[record.display_line??record.analysis_window?.display_line]+" nm":"未记录"],
    ["显示视场",displayedNumber!=null?systemFieldLabel(l,displayedNumber-1):
      Number.isFinite(displayField)?displayField+fieldUnitLabel:numbered.length?"全部计算场点":"未记录"],
    ["独立窗结果状态",record.analysis_window?.display_state==="stale"?"旧结果":record.analysis_window?.display_state==="current"?"当前结果":"未记录"],
    ["采样",sampling.join("；")||"未记录"],["参考基准",reference.join("；")||"未记录"],
  ],details);
  return details;
}
// Export the actual rendered pixels, not a second optical calculation.
function displayedAnalysis() {
  return $($("view").value==="quality"?"standard":"diagnostic");
}
function analysisGraphImages(source,view=$("view").value,title=$("view").selectedOptions[0]?.text) {
  return [...source.querySelectorAll("canvas,img")].filter(node=>node.getClientRects().length).map((node,i)=>{
    const group=node.closest("figure")??node.closest(".plots > div");
    const cell=node.closest("td");
    const row=cell?.parentElement;
    const table=cell?.closest("table");
    const matrixLabel=table?.classList.contains("spot-matrix")?
      [row.cells[0].innerText,table.tHead.rows[0].cells[cell.cellIndex]?.innerText].filter(Boolean).join(" · "):"";
    const label=group?.querySelector("figcaption,h3")?.innerText||matrixLabel||node.getAttribute("aria-label")||
      node.alt||title||"图 "+(i+1);
    const legend=[...(group?.querySelectorAll(".legend span,.legend label")??[])].map(item=>({
      text:item.innerText,color:getComputedStyle(item).color
    }));
    if(!group&&view==="footprint"){
      for(const tr of source.querySelectorAll("tbody tr"))
        if(tr.style.color&&tr.cells[0])legend.push({text:tr.cells[0].innerText,color:getComputedStyle(tr).color});
    }
    // PSF/footprint display their physical dimensions as
    // a text sibling, rather than drawing it into the canvas.
    const notes=[...source.childNodes].filter(child=>child.nodeType===Node.TEXT_NODE)
      .map(child=>child.textContent.trim()).filter(Boolean);
    const caption=matrixLabel?[source.querySelector("p")?.innerText,cell.innerText].filter(Boolean).join("\n"):
      !group?[source.querySelector(":scope > p")?.innerText,...notes].filter(Boolean).join("\n"):"";
    return {label,legend,caption:caption??"",png:node instanceof HTMLCanvasElement?node.toDataURL("image/png"):node.src};
  });
}
function graphConditionRows(record,title) {
  return [...snapshotConditions(record,title).querySelectorAll("tbody tr")].map(row=>[...row.cells].map(cell=>cell.textContent));
}
async function graphPng(graph,title,conditions) {
  const image=new Image();
  image.src=graph.png;
  await image.decode();
  const canvas=document.createElement("canvas"), ctx=canvas.getContext("2d");
  const width=Math.max(680,image.naturalWidth+32);
  const lines=[];
  function addText(value,color="#223e52") {
    ctx.font="18px sans-serif";
    let line="";
    for(const char of String(value)) {
      if(char==="\n"||ctx.measureText(line+char).width>width-32) {
        lines.push({line,color});line="";
        if(char==="\n")continue;
      }
      line+=char;
    }
    if(line)lines.push({line,color});
  }
  addText(title);
  addText(graph.label);
  for(const [key,value] of conditions) addText(key+"："+value);
  if(graph.caption)addText(graph.caption);
  for(const item of graph.legend)addText(item.text,item.color);
  const top=24+lines.length*25;
  canvas.width=width;canvas.height=top+image.naturalHeight+16;
  ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.font="18px sans-serif";
  lines.forEach(({line,color},i)=>{ctx.fillStyle=color;ctx.fillText(line,16,24+i*25);});
  ctx.drawImage(image,(width-image.naturalWidth)/2,top);
  const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/png"));
  if(!blob)throw Error("图像编码失败。");
  return blob;
}
function analysisPngDialog(record=activeAnalysis,source=displayedAnalysis(),title=$("analysis").tab.textContent,view=$("view").value) {
  if(!record)throw Error("请先计算当前分析。");
  const images=analysisGraphImages(source,view,title);
  if(!images.length)throw Error("当前结果没有显示图形，请使用数据导出。");
  const conditions=graphConditionRows(record,title),panel=info("导出分析图 PNG"), select=document.createElement("select");
  images.forEach((graph,i)=>select.add(new Option(graph.label,i)));
  const preview=document.createElement("img");
  preview.style.maxWidth="100%";
  const update=()=>{const graph=images[+select.value];preview.src=graph.png;preview.alt=graph.label;};
  select.onchange=update;update();
  panel.append("仅导出当前显示的原始图形及计算条件，不重新追迹。",
    bar(select,control("保存选中图 PNG",()=>guard(async()=>{
      const graph=images[+select.value],blob=await graphPng(graph,title,conditions);
      saveBlob(blob,((record.lens?.name??"分析")+"-"+graph.label).replace(/[\\/:*?"<>|]/g,"_")+".png");
    }))),preview);
}
// 导入记录只作为离线数据；图片仅接受本工作台导出的 PNG data URL。
function validArchivedCalculation(item) {
  return item!=null&&typeof item==="object"&&!Array.isArray(item)&&
    typeof item.name==="string"&&item.name.trim()!==""&&Object.hasOwn(item,"result");
}
function archivedPng(value) {
  return typeof value==="string"&&/^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(value);
}
async function validateArchivedGraphs(graphs,label) {
  if(!Array.isArray(graphs))throw Error(label+"：缺少图形数组。");
  for(const [i,graph] of graphs.entries()){
    if(!graph||typeof graph.label!=="string"||typeof graph.caption!=="string"||
      !Array.isArray(graph.legend)||!graph.legend.every(item=>item&&typeof item.text==="string"&&typeof item.color==="string")||
      !archivedPng(graph.png))
      throw Error(label+" · 图 "+(i+1)+"：不是有效的 PNG 图形记录。");
    const img=new Image();
    img.src=graph.png;
    try{await img.decode();}catch{throw Error(label+" · 图 "+(i+1)+"：PNG 图像无法解码。");}
  }
}
function renderArchivedGraphs(graphs,target) {
  for(const graph of graphs){
    const figure=document.createElement("figure"), heading=document.createElement("figcaption");
    heading.textContent=graph.label;
    const img=document.createElement("img");
    img.src=graph.png;img.alt=graph.label;img.style.maxWidth="100%";img.style.height="auto";
    figure.append(heading,img);
    if(graph.caption){const caption=document.createElement("p");caption.textContent=graph.caption;caption.style.whiteSpace="pre-wrap";figure.append(caption);}
    const labels=document.createElement("p");
    for(const item of graph.legend){
      const span=document.createElement("span");
      span.textContent=item.text;span.style.color=item.color;span.style.marginRight="10px";
      labels.append(span);
    }
    if(graph.legend.length)figure.append(labels);
    target.append(figure);
  }
}
async function readSnapshotPackage(file) {
  const data=JSON.parse(await file.text());
  if(data?.format!=="opticcopilot.snapshots/1"||!Array.isArray(data.snapshots)||!data.snapshots.length)
    throw Error("请选择由「快照导出」生成的 opticcopilot.snapshots/1 JSON 文件。");
  return validateSnapshotEntries(data.snapshots);
}
async function validateSnapshotEntries(entries) {
  if(!Array.isArray(entries))throw Error("快照列表格式无效。");
  for(const [i,entry] of entries.entries()){
    const label="快照 "+(i+1);
    if(!entry||typeof entry.title!=="string"||!entry.title.trim()||typeof entry.analysis!=="string"||
      typeof entry.created_at!=="string"||!Number.isFinite(Date.parse(entry.created_at))||
      !Array.isArray(entry.conditions)||!entry.conditions.every(row=>Array.isArray(row)&&row.length===2&&row.every(v=>typeof v==="string"))||
      typeof entry.visible_text!=="string"||!validArchivedCalculation(entry.calculation)||
      (entry.imported_from!=null&&typeof entry.imported_from!=="string"))
      throw Error(label+"：缺少原始标题、条件或计算记录。");
    await validateArchivedGraphs(entry.graphs,label);
  }
  return entries;
}
function snapshotDataTools(item) {
  if(item.name==="wave_optics"&&item.result?.maps)
    return control("查看波前数据",()=>drawArchivedCalculation(item,info("波前快照 · 原始结果")));
  if(item.name==="full_field"&&item.result?.points)
    return control("查看全视场像差",()=>drawArchivedCalculation(item,info("全视场像差 · 原始格点")));
  if(item.name==="wavefront"&&(item.result?.sections||item.result?.engine_comparison))
    return control("查看原波前数据",()=>drawArchivedCalculation(item,info("波前快照 · 原始结果")));
  if(item.name==="zernike"&&(item.result?.convention||item.result?.engine_comparison))
    return control("查看原 Zernike 数据",()=>drawArchivedCalculation(item,info("Zernike 快照 · 原始拟合结果")));
  if(item.name!=="engineering"||item.result?.kind!=="vignetting")return "";
  return control("查看原入瞳数据",()=>drawArchivedCalculation(item,info("入瞳快照 · 原始追迹结果")));
}
function restoreArchivedSnapshot(entry,filename) {
  const win=document.createElement("section");
  win.id="snapshot"+(++snapshotNumber);win.className="snapshot";
  win.snapshotRecord=entry.calculation;
  win.snapshotAnalysis=entry.analysis;
  win.snapshotCreated=entry.created_at;
  win.snapshotConditionRows=entry.conditions;
  win.snapshotGraphs=entry.graphs;
  win.snapshotText=entry.visible_text;
  win.snapshotImportedFrom=entry.imported_from??filename;
  const provenance=document.createElement("p");
  provenance.textContent="离线导入 · "+filename+" · 原创建时间 "+entry.created_at+
    (entry.imported_from?" · 记录来源 "+entry.imported_from:"")+"。以下图文来自文件，不代表当前镜头结果。";
  const conditions=document.createElement("details"), summary=document.createElement("summary");
  summary.textContent="原始计算条件";conditions.open=true;
  conditions.append(summary);
  analysisTable(["条件","值"],entry.conditions,conditions);
  const text=document.createElement("details"), textTitle=document.createElement("summary"), pre=document.createElement("pre");
  textTitle.textContent="原始可见文字";pre.textContent=entry.visible_text;
  pre.style.whiteSpace="pre-wrap";text.append(textTitle,pre);
  const graphs=document.createElement("div");
  renderArchivedGraphs(entry.graphs,graphs);
  if(!entry.graphs.length)graphs.append("原快照无图像记录，请查看原始文字和计算数据。");
  win.append(provenance,bar(control("导出原计算数据",()=>download(entry.calculation,entry.calculation.name)),
    snapshotDataTools(entry.calculation)),conditions,graphs,text);
  $("desktop").append(win);initWindow(win);openWindow(win.id,entry.title);
  return win;
}
function importSnapshotDialog() {
  const panel=info("导入分析快照包"), file=document.createElement("input"), message=document.createElement("p");
  file.type="file";file.accept=".json,application/json";message.setAttribute("role","status");
  let snapshots=null, filename="",revision=0;
  const list=document.createElement("div"), importButton=control("打开选中快照",()=>guard(()=>{
    const selected=[...list.querySelectorAll("input:checked")].map(input=>snapshots[+input.value]);
    if(!selected.length)throw Error("请至少选择一项快照。");
    $("workspaceInfo").close();
    selected.forEach(entry=>restoreArchivedSnapshot(entry,filename));
    status("已打开 "+selected.length+" 项离线快照，当前镜头未修改。");
  }));
  importButton.disabled=true;
  file.onchange=async()=>{
    const current=++revision,source=file.files[0];snapshots=null;list.replaceChildren();importButton.disabled=true;
    if(!source){message.textContent="";return;}
    message.textContent="正在读取 "+source.name+"…";
    try{
      const entries=await readSnapshotPackage(source);
      if(current!==revision||!panel.contains(file))return;
      snapshots=entries;filename=source.name;
      entries.forEach((entry,i)=>{
        const label=document.createElement("label"), check=document.createElement("input");
        check.type="checkbox";check.checked=true;check.value=i;
        label.append(check," "+entry.title+" · "+entry.created_at+" · "+entry.graphs.length+" 张原图");
        list.append(label,document.createElement("br"));
      });
      message.textContent="已读取 "+entries.length+" 项，可选择打开。";
      importButton.disabled=false;
    }catch(error){if(current===revision)message.textContent=error.message;}
  };
  panel.append("只读恢复快照浮窗，不改变当前镜头。",file,message,list,importButton);
}
function exportSnapshotBatch() {
  const wins=[...$("desktop").children].filter(w=>w.classList.contains("snapshot")&&w.tab?.isConnected&&w.snapshotRecord);
  if(!wins.length)throw Error("没有保留的分析快照。");
  const panel=info("批量导出分析快照"),list=document.createElement("div");
  const selections=wins.map(win=>{
    const label=document.createElement("label"),check=document.createElement("input");
    check.type="checkbox";check.checked=true;
    label.append(check," "+win.tab.textContent+" · "+win.snapshotGraphs.length+" 张图");
    list.append(label,document.createElement("br"));
    return {win,check};
  });
  const exportButton=control("导出选中快照包 JSON",()=>guard(()=>{
    const snapshots=selections.filter(({check})=>check.checked).map(({win})=>({
      title:win.tab.textContent,analysis:win.snapshotAnalysis,created_at:win.snapshotCreated,
      imported_from:win.snapshotImportedFrom,
      conditions:win.snapshotConditionRows,graphs:win.snapshotGraphs,
      visible_text:win.snapshotText,calculation:win.snapshotRecord
    }));
    if(!snapshots.length)throw Error("请至少选择一个快照。");
    download({format:"opticcopilot.snapshots/1",snapshots},"分析快照包");
  }));
  panel.append("导出当前快照的原始记录与图像，不重新计算。",
    bar(control("全选",()=>selections.forEach(({check})=>check.checked=true)),
      control("取消全选",()=>selections.forEach(({check})=>check.checked=false)),exportButton),list);
}
function createAnalysisTextView() {
  const wrap = document.createElement("div");
  wrap.className = "analysisTextView";
  wrap.hidden = true;
  const copyBtn = control("复制文本", () => guard(() => copyPlainTextReport(pre.textContent)));
  const exportBtn = control("导出 TXT", () => guard(() => exportPlainTextReport(pre.textContent, wrap.dataset.reportName || "分析报告")));
  const meta = document.createElement("small");
  const pre = document.createElement("pre");
  pre.className = "analysisTextReport";
  wrap.append(bar(copyBtn, exportBtn, meta), pre);
  return { wrap, pre, meta, copyBtn, exportBtn };
}
function attachAnalysisTabs(win, textView, getEntry, getOptions) {
  const tabs = document.createElement("div");
  tabs.className = "analysisViewTabs";
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "分析结果视图");
  const plotBtn = document.createElement("button");
  plotBtn.type = "button";
  plotBtn.setAttribute("role", "tab");
  plotBtn.dataset.mode = "plot";
  plotBtn.textContent = "绘图";
  const textBtn = document.createElement("button");
  textBtn.type = "button";
  textBtn.setAttribute("role", "tab");
  textBtn.dataset.mode = "text";
  textBtn.textContent = "文本";
  tabs.append(plotBtn, textBtn);
  win.append(tabs);

  const refresh = () => {
    const entry = getEntry();
    const opts = getOptions?.() ?? {};
    const bodyText = entry ? formatAnalysisText(entry, opts) : "尚无计算结果，请先点击更新计算。";
    const prefix = opts.staleReason ? `【过期结果（只读）· ${opts.staleReason}】\n\n` : "";
    textView.pre.textContent = prefix + bodyText;
    textView.meta.textContent = entry ? `${entry.lens?.name ?? ""} · ${textView.pre.textContent.split("\n").length} 行` : "";
    textView.wrap.dataset.reportName = `${entry?.lens?.name ?? "分析"}-${opts.title || entry?.name || "文本"}`;
    const empty = !entry;
    if (textView.copyBtn) textView.copyBtn.disabled = empty;
    if (textView.exportBtn) textView.exportBtn.disabled = empty;
  };
  const setMode = (mode) => {
    const isText = mode === "text";
    win.classList.toggle("textMode", isText);
    textView.wrap.hidden = !isText;
    plotBtn.classList.toggle("active", !isText);
    plotBtn.setAttribute("aria-selected", String(!isText));
    textBtn.classList.toggle("active", isText);
    textBtn.setAttribute("aria-selected", String(isText));
    if (isText) refresh();
  };
  plotBtn.onclick = () => setMode("plot");
  textBtn.onclick = () => setMode("text");
  setMode("plot");
  win.refreshAnalysisText = refresh;
  win.setAnalysisMode = setMode;
  return { refresh, setMode };
}
function refreshPrimaryAnalysisText() {
  $("analysis")?.refreshAnalysisText?.();
}

function keepAnalysis(state=null) {
  const calculation=state?independentDisplayedRecord(state):activeAnalysis;
  if(!calculation)throw Error("请先计算当前分析。");
  const source=state?.body??displayedAnalysis();
  const copy = source.cloneNode(true);
  copy.classList.add("snapshotContent");
  const original = source.querySelectorAll("canvas");
  copy.querySelectorAll("canvas").forEach((c,i) => {
    const image = document.createElement("img");
    image.src = original[i].toDataURL();
    image.style.aspectRatio=c.style.aspectRatio;
    if(curveData.has(original[i]))curveData.set(image,curveData.get(original[i]));
    c.replaceWith(image);
  });
  copy.querySelectorAll("button,input").forEach(el=>el.remove());
  const selects=source.querySelectorAll("select");
  copy.querySelectorAll("select").forEach((el,i)=>el.replaceWith(selects[i].selectedOptions[0]?.text ?? ""));
  copy.removeAttribute("id");
  copy.querySelectorAll("[id]").forEach(el => el.removeAttribute("id"));
  const win = document.createElement("section");
  win.id = "snapshot"+(++snapshotNumber);
  win.className = "snapshot";
  win.dataset.plot = state?.win.dataset.plot??$("analysis").dataset.plot;
  const src = structuredClone(calculation);
  const analysisName = state?.title??$("analysis").tab.textContent;
  const viewSnap = state?.view??$("view").value;
  const lineSnap = state?.displayed?.line??Number($("line").value);
  const mtfModeSnap = resolveMtfMode(src.result?.polychromatic_mtf,state?.displayed?.mtfMode??$("mtfSpectrum")?.value);
  win.snapshotRecord=src;
  win.snapshotAnalysis=analysisName;
  win.snapshotCreated=new Date().toISOString();
  win.snapshotConditionRows=graphConditionRows(src,analysisName);
  win.snapshotGraphs=analysisGraphImages(source,viewSnap,analysisName);
  win.snapshotText=source.innerText;
  const save = document.createElement("button");
  save.textContent = "导出计算数据";
  save.onclick = () => download(src,src.name);
  const textView = createAnalysisTextView();
  win.append(save,snapshotDataTools(src),"　"+src.lens.name+"　"+(energyViews.has(src.result.kind) ? src.result.wavelengths_nm.join(" / ")+" nm" : src.result.wavelength_nm ? src.result.wavelength_nm+" nm" : ""),snapshotConditions(src,analysisName),copy,textView.wrap);
  $("desktop").append(win);
  initWindow(win);
  attachAnalysisTabs(win, textView, () => src, () => ({
    view: viewSnap, plot: win.dataset.plot, line: lineSnap, mtfMode: mtfModeSnap,
    title: analysisName, field: src.display_field??src.analysis_window?.display_field,
  }));
  openWindow(win.id,"快照 "+snapshotNumber+" · "+analysisName);
}
function openLayout(space) {
  $("layoutType").value = space ? "space" : "section";
  $("layoutType").onchange();
  openWindow("optics",space ? "三维布局" : "二维布局");
  if (lines.length) render();
  else guard(() => run());
}
function openAnalysis(view, plot="both", segment=null) {
  return guard(()=>prepareAnalysisWindow(view,plot,segment));
}
function prepareAnalysisWindow(view,plot,segment) {
  if(view==="stage_3d")return openStage3DWindow();
  if(plot==="mtf" && lens?.surfaces.some(isFreeformSurface)){
    status("自由曲面暂不支持本地 FFT MTF。请用几何追迹、点列图或表面截面分析。",true);
    return;
  }
  const current=read();
  updateSelectors(current);
  if(view==="cardinal_points"){
    const pick=selectedSurfaceRange();
    const range=segment??(pick&&pick.startRow!==pick.endRow?pick:null);
    $("first_surface").value=range ? range.startRow+1 : 1;
    $("last_surface").value=range ? range.endRow+1 : 0;
  }
  if(view==="surface" && lens?.surfaces[selected] && lens.surfaces[selected].surface_type!=="coordinate_break"){
    $("footSurface").value=String(selected+1);
  }
  const prior=$("view").value;
  $("view").value=view;
  try{
    analysisOptions();
    launchAnalysisWindow(view,plot);
  }finally{
    if($("analysis").tab.isConnected)$("view").value=prior;
  }
}
function launchAnalysisWindow(view,plot) {
  const {name,args,line,angle}=analysisRequest(view,plot);
  if(plot==="spots"){
    delete args.grid;
    delete args.frequency;
    delete args.with_distortion;
  }
  const title=analysisPresetTitle({view,plot});
  const win=createIndependentAnalysis({name,args,view,plot,line,angle,title});
  updateIndependentAnalysis(win);
  return win;
}


function openStage3DWindow() {
  const current=read();
  const maxField=Math.max(5,...(current.fields||[14]).map(v=>Math.abs(Number(v)||0)));
  let win=$("stage3dWindow");
  if(win&&win.tab?.isConnected){
    if(win._stage3dState){
      win._stage3dState.fovDeg=maxField;
      win._stage3dApi?.redraw?.();
      win._stage3dApi?.simulate?.();
    }
    openWindow(win.id,"3D 仿真");
    return win;
  }
  win=document.createElement("section");
  win.id="stage3dWindow";
  win.className="stage3dWindow";
  win.style.top="2%";
  win.style.left="3%";
  win.style.width="min(1180px, 94vw)";
  win.style.height="min(820px, 88vh)";
  const body=document.createElement("div");
  body.style.padding="8px 10px 10px";
  win.append(body);
  $("desktop").append(win);
  initWindow(win);
  openWindow(win.id,"3D 仿真");

  const st=createStage3DState({fovDeg:maxField,illumination:"daylight",open:true});
  win._stage3dState=st;
  win._stage3dApi=mountDirectorStage3D(body,st,{
    onSimulateFrame:async ({pngB64,objectDistanceM,illumination,refocus,imageSizePx,spectralMode,thermalNetdMk,exposureMs,motionSpeedMps,motionAngleDeg,jitterUrad,targetCriticalDimM})=>{
      let curLens=read();
      const rawMaxField=Math.max(0,...(curLens.fields||[]).map(v=>Math.abs(Number(v)||0)));
      let fieldFallbackNote="";
      if(rawMaxField<=0){
        curLens=structuredClone(curLens);
        curLens.fields=[0,5,10];
        fieldFallbackNote="（当前镜头仅 0° 视场，已按 ±10° 临时演示）";
      }
      const mf=Math.max(5,...(curLens.fields||[14]).map(v=>Math.abs(Number(v)||0)));
      st.fovDeg=mf;
      const args={
        target:"custom",
        source_image_b64:pngB64,
        object_distance_m:objectDistanceM,
        preprojected_fov:true,
        refocus_for_distance:Boolean(refocus),
        illumination_preset:illumination||"daylight",
        spectral_mode:spectralMode||"visible",
        thermal_netd_mk:Number(thermalNetdMk??50),
        exposure_ms:Number(exposureMs??33.3),
        motion_speed_mps:Number(motionSpeedMps??0),
        motion_angle_deg:Number(motionAngleDeg??0),
        jitter_urad:Number(jitterUrad??0),
        image_size_px:imageSizePx||256,
        psf_grid:64,
        psf_zones:3,
        include_distortion:true,
        include_illumination:true,
        include_psf:true,
      };
      if(targetCriticalDimM>0)args.target_critical_dim_m=Number(targetCriticalDimM);
      const res=await request("tool/image_simulation",{lens:curLens,args});
      if(res&&fieldFallbackNote)res._field_fallback_note=fieldFallbackNote;
      return res;
    },
  });
  return win;
}

let independentNumber=0;
function independentWindows() {
  return [...$("desktop").children].filter(w=>w.independentAnalysis&&w.tab?.isConnected);
}
function closeIndependentAnalyses() {
  for(const win of independentWindows())closeWindow(win);
}
const independentParameterControls={
  rings:"rings",grid:"grid",frequency:"frequency",distribution:"spotDistribution",sampling:"spotSampling",pupil_reference:"spotPupil",
  color_by:"spotColor",symbols:"spotSymbols",plot_scale_um:"spotScale",airy_disk:"spotAiry",compare_os:"spotCompare",
  half_span_mm:"span",steps:"steps",section_points:"cutPoints",remove_tilt:"removeTilt",projection:"projection",
  px:"px",py:"py",energy_reference:"energy_reference"
};
function independentParameterLabel(key,view) {
  if(view==="quality"&&key==="frequency")return "读数频率 lp/mm";
  if(view==="fiber_coupling"||view==="image_simulation"){
    const label={target:"靶标 / 场景",source_image_b64:"上传自定义图",image_size_px:"像面边长 px",
      psf_grid:"瞳面每轴点数",psf_zones:"径向分区数",object_distance_m:"目标物距 m",
      target_size_m:"目标物理宽 m",refocus_for_distance:"按物距自动对焦",preprojected_fov:"3D 导演台直出透视",
      illumination_preset:"照明条件",scene_lux:"自定义照度 lux",exposure_ms:"曝光时间 ms",
      quantum_efficiency:"量子效率 QE",read_noise_e:"读出噪声 e⁻",auto_gain:"自动增益 AGC",
      include_psf:"空变 PSF",include_illumination:"相对照度",include_distortion:"畸变与倍率色差",
      sensor_half_height_mm:"传感器半高 mm",mfd_um:"模场直径 μm",fiber_na:"光纤 NA（未填直径时）",
      decenter_x_um:"X 偏心 μm",decenter_y_um:"Y 偏心 μm",tilt_x_deg:"X 倾斜 °",tilt_y_deg:"Y 倾斜 °",
      defocus_um:"轴向离焦 μm",scan_points:"扫描点数",scan_decenter_um:"偏心半幅 μm",
      scan_tilt_deg:"倾斜半幅 °",scan_defocus_um:"离焦半幅 μm"}[key];
    if(label)return label;
  }
  if(view==="huygens_mtf"){
    const label={frequency:"频率上限 lp/mm",huygens_all:"全部谱线",rings:"Optiland 通量采样环数",
      frequency_samples:"Optiland 频率点数",huygens_pupil:"Optiland 瞳面点数 / 轴",huygens_image:"Optiland 像面点数 / 轴"}[key];
    if(label)return label;
  }
  if(view==="cardinal_points"&&key==="last_surface")return "末面";
  if(view==="full_field"&&key==="field_deg")return "网格中心场";
  const labels={
    px:"归一化瞳坐标 Px",py:"归一化瞳坐标 Py",input_state:"入射偏振",
    jx:"Jx 振幅",jy:"Jy 振幅",x_phase_deg:"X 相位 °",y_phase_deg:"Y 相位 °",
    beam_a:"测量臂",beam_b:"参考臂",shadow_image:"实测阴影图",kind:"分析类型（固定）",line:"计算谱线",reference_line:"参考谱线",pupil_reference:"入瞳瞄准",field_deg:"计算视场",
    surface:"面号（从 1 开始）",with_distortion:"计算畸变",configurations:"独立结构参数 JSON",
    selected_configuration:"结构名（空白为所有已选结构）",
    reference:"参考基准",defocus_mm:"离焦位置 mm（逗号分隔）",field_points:"视场点数（0 使用系统视场）",
    scaleMax:"纵轴上限（0 自动）",dashed:"使用虚线",rms_data:"数据",rms_reference:"参照",orientation:"取向",all_wavelengths:"所有波长（逐谱线）",
    primary_line:"Zemax 工程主波长",points:"采样点数",pupil:"光瞳采样",zos_grid:"Zemax 瞳面采样",image_grid:"Zemax 像面采样",
    image_delta:"Zemax 像面间隔 μm（0 自动）",normalize:"Zemax 归一化",
    maximum_frequency:"频率上限 lp/mm（0 自动）",mtfMode:"MTF 光谱",mtfFieldNumber:"MTF 视场",field_number:"计算视场",
    show_diffraction_limit:"显示衍射极限 · Zemax",use_polarization:"使用偏振 · Zemax",use_dashes:"使用虚线 · Zemax"
  };
  const id=(view==="zernike"?zernControls[key]:null)??independentParameterControls[key]??key;
  if(view==="zernike"&&key==="field_points")return "沿轴采样（0 自动）";
  return labels[key]??analysisPresetLabel(id);
}

function fillIndependentChoice(select,items,value,nullable=false) {
  select.replaceChildren();
  if(nullable)select.add(new Option("全部",""));
  for(const [key,label] of items)select.add(new Option(label,String(key)));
  const wanted=value==null?"":String(value);
  if(![...select.options].some(option=>option.value===wanted)){
    const option=new Option("原选择 "+wanted+" 不再可用，请重新选择",wanted);
    option.dataset.unavailable="true";
    select.add(option);
  }
  select.value=wanted;
}
function readIndependentChoice(select,nullable=false) {
  if(select.selectedOptions[0]?.dataset.unavailable==="true"||!select.selectedOptions.length)
    throw Error("当前镜头中没有所选视场或谱线，请重新选择。");
  if(select.value===""&&nullable)return null;
  if(select.value===""||!Number.isFinite(Number(select.value)))throw Error("请选择有效的谱线或视场。");
  return Number(select.value);
}

function legacyFieldNumber(y,fields) {
  if(y===""||y==null)return "";
  const index=fields.indexOf(Number(y));
  return index>=0&&fields.lastIndexOf(Number(y))===index?index+1:"Y="+y;
}
const analysisChoices={
  input_state:{unpolarized:"无偏振",H:"水平 H",V:"垂直 V",L45:"线偏振 +45°","L-45":"线偏振 −45°",RCP:"右旋 RCP",LCP:"左旋 LCP",custom:"自定义 Jones"},
  zos_grid:{32:32,64:64,128:128,256:256,512:512},image_grid:{32:32,64:64,128:128,256:256,512:512},
  mtfMode:{poly:"复色（全部波长）",mono:"单色（所选波长）"},
  rms_data:{spot:"光斑半径 μm",wavefront:"波前 RMS λ"},
  rms_reference:{centroid:"质心",chief_ray:"主光线"},
  orientation:{"+Y":"+Y","-Y":"−Y","+X":"+X","-X":"−X"}
};
function addIndependentParameter(state,key,value,displayOnly=false) {
  if(key==="kind"||key==="configurations"){
    state.readers.push([key,()=>key==="configurations"&&state.view==="spot_matrix"?
      (state.fields.selected_configuration.value===""?[]:state.configurations):value]);
    return;
  }
  const row=document.createElement("label");
  row.textContent=independentParameterLabel(key,state.view)+" ";
  const choices=["line","reference_line","primary_line"].includes(key)?"waves":
    ["field_number","mtfFieldNumber"].includes(key)?"numbers":key==="field_deg"?"fields":null;
  let input, readValue;
  if(key==="shadow_image"){
    const box=document.createElement("div");
    input=shadowPicker(box,value);
    state.form.append(box);
    state.fields[key]=input;
    state.readers.push([key,()=>JSON.parse(input.value||"null")]);
    return input;
  }
  if(key==="source_image_b64"){
    input=document.createElement("input");
    input.type="file";input.accept="image/png,image/jpeg,image/webp";
    input.dataset.b64=value??"";
    input.onchange=()=>{
      const file=input.files?.[0];
      if(!file)return;
      const reader=new FileReader();
      reader.onload=()=>{input.dataset.b64=String(reader.result||"");state.changed?.();};
      reader.readAsDataURL(file);
    };
    readValue=()=>input.dataset.b64||null;
  }else if(["mfd_um","fiber_na","sensor_half_height_mm","object_distance_m","target_size_m","scene_lux"].includes(key)){
    input=document.createElement("input");
    input.type="number";input.step="any";input.min="0";
    input.placeholder=key==="object_distance_m"?"无穷远（填米数按空间缩放）":key==="target_size_m"?"按靶标默认":key==="scene_lux"?"按预设照度":"自动";
    input.value=value??"";
    readValue=()=>input.value===""?null:input.valueAsNumber;
  }else if(state.view==="image_simulation"&&key==="illumination_preset"){
    input=document.createElement("select");
    const presets=[
      ["daylight","日光 · 理想无噪声"],
      ["overcast","阴天 · 1000 lux"],
      ["twilight","黄昏 / 黎明 · 10 lux"],
      ["urban_night","城市夜景 · 1 lux"],
      ["full_moon","满月夜 · 0.1 lux"],
      ["quarter_moon","半月夜 · 0.01 lux"],
      ["starlight","星光夜 · 0.001 lux (1 mlux)"],
      ["overcast_starlight","阴天无月星光 · 0.0001 lux"],
      ["custom_lux","自定义照度 (填写 lux)"],
    ];
    for(const [id,title] of presets)input.add(new Option(title,id));
    input.value=value;
    readValue=()=>input.value;
  }else if((state.view==="image_simulation"&&["target","psf_grid"].includes(key))||
           (state.view==="fiber_coupling"&&key==="grid")){
    input=document.createElement("select");
    if(key==="target"){
      const groups=[
        ["光学测试靶标",[["usaf_bars","USAF 分辨率条纹"],["grid","棋盘格畸变靶"],["slanted_edge","斜边 SFR 靶"],
          ["siemens_star","西门子星标 (72 辐条)"],["color_checker","24 色标准色卡"],["dot_array","点阵畸变标定板"],
          ["resolution_chart","ISO 12233 综合分辨率卡"]]],
        ["真实场景",[["scene_person","人物（人像细节）"],["scene_car","车辆与车牌"],["scene_drone","无人机（空中）"],
          ["scene_aircraft","飞机（远距长焦）"],["scene_landscape","雪山湖泊景色"],["scene_forest","森林步道"],
          ["scene_crowd","城市人群广场"],["scene_armored_vehicle","轮式装甲车"],["scene_night_street","夜景街灯（点光源/彗差）"],["scene_ship","海面船只"],["scene_ground_person","地面行人（草地小路）"],["scene_forest_person","树林里的人（遮挡/斑驳光影）"],["scene_camo_person","林间迷彩服（低对比度伪装）"],["scene_road_traffic","道路车与人（综合目标）"],["scene_harbor_boats","港口车船人（码头综合）"]]],
        ["自定义",[["custom","上传自定义图片..."]]],
      ];
      for(const [gLabel,entries] of groups){
        const og=document.createElement("optgroup");og.label=gLabel;
        for(const [id,title] of entries)og.append(new Option(title,id));
        input.append(og);
      }
    }else{
      const items=key==="psf_grid"?{32:32,64:64,128:128}:{64:64,128:128,256:256};
      for(const [id,title] of Object.entries(items))input.add(new Option(title,id));
    }
    input.value=value;
    readValue=()=>key==="target"?input.value:Number(input.value);
  }else if(analysisChoices[key]){
    input=document.createElement("select");
    for(const [id,title] of Object.entries(analysisChoices[key])){
      if(id==="custom"&&state.view!=="polarization_ray")continue;
      input.add(new Option(title,id));
    }
    input.value=value;
    readValue=()=>input.value;
  }else if(key==="defocus_mm"){
    input=document.createElement("input");input.value=value.join(", ");
    readValue=()=>{
      const dz=list(input.value);
      if(!dz.length||!dz.every(Number.isFinite))throw Error("请填写有效的离焦位置。");
      return dz;
    };
  }else if(key==="beam_a"||key==="beam_b"){
    input=document.createElement("select");
    beamOptions(input,state.configurations,value);
    readValue=()=>input.value||null;
  }else if(choices){
    input=document.createElement("select");
    const nullable=key==="mtfFieldNumber"||state.view==="standard_spot"&&["line","field_number"].includes(key)||
      state.view==="image_simulation"&&key==="line";
    state.selectors.push({input,choices,nullable,initial:value});
    readValue=()=>readIndependentChoice(input,nullable);
  }else if(key==="selected_configuration"){
    input=document.createElement("select");
    input.add(new Option("基准",""));
    if(state.configurations.length)input.add(new Option("基准和全部结构","*"));
    for(const cfg of state.configurations)input.add(new Option("基准 + "+cfg.name,"cfg/"+cfg.name));
    input.value=value?"cfg/"+value:state.includeConfigurations?"*":"";
    readValue=()=>input.value.startsWith("cfg/")?input.value.slice(4):null;
  }else if(Array.isArray(value)||value!==null&&typeof value==="object"||value===null){
    input=document.createElement("textarea");input.rows=Array.isArray(value)&&value.length>4?5:2;
    input.value=JSON.stringify(value,null,2);input.spellcheck=false;
    readValue=()=>{
      let parsed;
      try{parsed=JSON.parse(input.value);}catch{throw Error(key+" 不是有效 JSON。");}
      if(Array.isArray(value)&&!Array.isArray(parsed))throw Error(key+" 必须是 JSON 数组。");
      return parsed;
    };
  }else{
    const id=key==="reference"?(state.view==="standard_spot"?"spotReference":"matrixReference"):
      (state.view==="zernike"?zernControls[key]:null)??independentParameterControls[key]??key;
    const source=$(id);
    input=source&&source.matches("input,select")?source.cloneNode(true):document.createElement("input");
    input.removeAttribute("id");input.removeAttribute("name");input.disabled=false;input.hidden=false;
    if(typeof value==="boolean"){
      input.type="checkbox";input.checked=value;
      readValue=()=>input.checked;
    }else if(typeof value==="number"){
      if(input.tagName==="INPUT"){
        input.type="number";
        if(!source||!source.matches("input[type=number]"))input.step="any";
        input.required=true;
        if(["surface","first_surface","last_surface"].includes(key)){input.min=1;input.step=1;}
        if(["px","py"].includes(key))input.step="any";
        if(["frequency","maximum_frequency","image_delta","scaleMax"].includes(key)){input.min=0;input.step="any";}
        if(key==="points"){
          const survey=state.view==="field_survey";
          input.min=survey?3:5;input.max=survey?101:513;input.step=survey?1:2;
        }
        if(key==="field_points"&&state.view!=="zernike"){input.min=0;input.max=100;input.step=1;}
      }
      input.value=String(value);
      readValue=()=>{
        if(!input.value||!input.checkValidity()||!Number.isFinite(Number(input.value)))
          throw Error(independentParameterLabel(key,state.view)+" 无效。");
        return Number(input.value);
      };
    }else{
      input.value=String(value);
      readValue=()=>{
        if(!input.value||!input.checkValidity())throw Error(independentParameterLabel(key,state.view)+" 无效。");
        return input.value;
      };
    }
  }
  input.setAttribute("aria-label",independentParameterLabel(key,state.view));
  row.append(input);state.form.append(row);
  state.fields[key]=input;
  if(!displayOnly)state.readers.push([key,readValue]);
  return input;
}

function independentArgs(state,visibleOnly=false) {
  return Object.fromEntries(state.readers.filter(([key])=>!visibleOnly||!state.fields[key]?.parentElement.hidden)
    .map(([key,get])=>[key,get()]));
}
function independentDisplay(state) {
  const fields=state.fields;
  return {
    line:state.displayLine?readIndependentChoice(state.displayLine):null,
    field:state.displayField?readIndependentChoice(state.displayField):null,
    mtfMode:fields.mtfMode?.value,
    mtfFieldNumber:fields.mtfFieldNumber?readIndependentChoice(fields.mtfFieldNumber,true):null,
    maximum_frequency:fields.maximum_frequency?.valueAsNumber??0,
    scaleMax:fields.scaleMax?.valueAsNumber,
    dashed:fields.dashed?.checked
  };
}
function independentRequest(state) {
  const display=independentDisplay(state),args=independentArgs(state,["huygens_mtf","polarization_ray","opd","zernike"].includes(state.view)),engine=activeComputeEngine(state.win);
  const engine_options={plot:state.win.dataset.plot,view:state.view};
  if(state.fields.scaleMax&&!state.fields.scaleMax.checkValidity())throw Error("纵轴上限须为非负数。");
  if(state.fields.mtfMode){
    if(!Number.isFinite(display.maximum_frequency)||display.maximum_frequency<0)throw Error("频率上限须为非负数。");
    if(display.maximum_frequency>0)args.maximum_frequency=display.maximum_frequency;
    Object.assign(engine_options,{wavelength:display.mtfMode==="mono"?display.line:null,
      field_number:display.mtfFieldNumber,maximum_frequency:display.maximum_frequency});
  }
  if(engine!=="native"){
    for(const key of state.zosKeys){
      const input=state.fields[key];
      if(!input.checkValidity())throw Error(independentParameterLabel(key,state.view)+" 无效。");
      engine_options[key==="zos_grid"?"grid":key]=key==="primary_line"?readIndependentChoice(input):
        input.type==="checkbox"?input.checked:Number(input.value);
    }
  }
  return {args,engine,engine_options,display};
}
function refreshIndependentChoices(state,current) {
  if(!current)return;
  const axes=JSON.stringify([current.wavelengths,current.fields,current.fields_x,current.field_type]);
  if(state.axes===axes)return;
  state.fieldYs=current.fields;
  for(const selector of state.selectors){
    const {input,choices,nullable,initial}=selector;
    const value=state.axes==null?initial:input.value===""?null:input.value;
    const items=choices==="waves"?current.wavelengths.map((wave,i)=>[i,wave+" nm · "+i]):
      choices==="numbers"?current.fields.map((_,i)=>[i+1,systemFieldLabel(current,i)]):
      current.fields.map((field,i)=>[field,opticalFieldLabel({field_deg:field,
        field_x:current.fields_x?.[i],field_unit:fieldUnit(current.field_type)})]);
    fillIndependentChoice(input,items,value,nullable);
  }
  state.axes=axes;
}

function independentDisplayedRecord(state) {
  if(!state.entry)throw Error("本窗口还没有真实计算结果。");
  return {...state.entry,analysis_window:{
    ...state.entry.analysis_window,
    display_line:state.displayed?.line??null,
    display_field:state.displayed?.field??null,
    display_state:state.win.classList.contains("analysisOutdated")?"stale":"current"
  }};
}
function renderIndependentResult(state,entry,display) {
  state.displayed=display;
  const content=document.createElement("div");content.className="independentResult";
  if(entry.result.source==="zemax"){
    content.append(renderEngineComparison(entry.result.engine_comparison));
  }else if(state.view==="quality"){
    const data=selectMtfFields(entry.result.lines[display.line],display);
    if(!data)throw Error("该结果未返回所选谱线。");
    const standard=$("standard").cloneNode(true);
    standard.querySelector("#standardEngineCompare")?.remove();
    const table=standard.querySelector("#quality"),title=standard.querySelector("#mtftitle"),
      spot=standard.querySelector("#spots"),mtf=standard.querySelector("#mtf");
    standard.removeAttribute("id");standard.hidden=false;
    standard.querySelectorAll("[id]").forEach(el=>el.removeAttribute("id"));
    // The shared renderer repopulates the clone from this window's actual
    // analyze result; no copied bitmap or global line data are used.
    const polyData = selectMtfFields(entry.result.polychromatic_mtf,display);
    standard.querySelector(".mtfSpectrumLabel")?.remove();
    mtf.dataset.maxFrequency=String(display.maximum_frequency||0);
    drawQualityAnalysis(data,table,title,spot,mtf,polyData,display.mtfMode??"mono");
    if(polyData&&display.mtfMode==="poly"&&supportsMerit(entry.lens)){
      const diagnose=control("诊断全场复色 MTF",()=>guard(()=>{
        if(state.pending||state.win.classList.contains("analysisOutdated")||JSON.stringify(read())!==state.sourceSignature)
          throw Error("请先更新本窗口的 FFT MTF，再按当前条件诊断。");
        diagnosisDialog({frequency:polyData.at_lp_mm,grid:polyData.pupil_grid,rings:entry.result.rings});
      }));
      standard.querySelector(".mtfCondition").append(" ",diagnose);
    }
    content.append(standard);
  }else{
    const data=state.view==="energy"?entry.result.lines[display.line]:entry.result;
    if(!data)throw Error("该结果未返回所选谱线。");
    drawDiagnostic(state.view,data,entry.args,{
      target:content,lens:entry.lens,field:display.field,title:state.title,scaleMax:display.scaleMax,dashed:display.dashed
    });
  }
  if (entry.result.source!=="zemax" && entry.result.engine_comparison) {
    const cmpNode = renderEngineComparison(entry.result.engine_comparison, null, entry.result);
    if (cmpNode) content.prepend(cmpNode);
  }
  state.body.replaceChildren(...content.childNodes);
  if(state.win.classList.contains("textMode"))state.win.refreshAnalysisText?.();
  const displayed=independentDisplayedRecord(state);
  const conditions=snapshotConditions(displayed,state.title);
  conditions.querySelector("summary").textContent="显示结果的实际计算条件";
  conditions.querySelector("thead th:last-child").textContent="本次独立计算记录";
  conditions.open=false;
  state.conditions.replaceChildren(conditions);
}
function refreshIndependentState(win,current) {
  const state=win.independentAnalysis;
  if(!state||state.closed||!win.tab?.isConnected)return;
  refreshIndependentChoices(state,current);
  const lensKey=current&&JSON.stringify(current);
  if(lensKey&&lensKey!==state.lastLens){
    if(state.lastLens&&state.live.checked)state.schedule();
    state.lastLens=lensKey;
  }
  let same=false;
  try {
    same=!!state.entry&&lensKey===state.sourceSignature&&JSON.stringify(independentRequest(state))===state.argsSignature;
  }catch{/* 编辑中的值不完整，保留原结果 */}
  const stale=!!state.entry&&!same;
  const changed=win.classList.contains("analysisOutdated")!==stale;
  win.classList.toggle("analysisOutdated",stale);
  if(changed&&win.classList.contains("textMode"))win.refreshAnalysisText?.();
  const engine=state.entry?.engine;
  const source=engine==="zemax"?"Zemax":engine==="both"&&state.entry.result.engine_comparison?.status==="ok"?"Optiland + Zemax":"Optiland";
  const resultStatus=!stale?"已计算":lensKey===state.sourceSignature?"参数待应用":"旧结果";
  state.status.textContent=(state.live.checked?"实时更新 · ":"实时更新已关闭 · ")+(state.pending?"计算中…　":"")+
    (state.entry?resultStatus+" · "+source+" · "+state.entry.lens.name:state.pending?"":"等待应用设置");
  state.message.textContent=state.error||"";
  state.update.disabled=state.pending;
  state.export.disabled=!state.entry;
  state.png.disabled=!state.entry||state.renderFailed;
  state.report.disabled=!state.entry||state.renderFailed;
}
function refreshIndependentAnalyses() {
  const wins=independentWindows();
  if(!wins.length)return;
  let current=null;
  try{current=read();}catch{/* editor currently contains incomplete values */}
  for(const win of wins)refreshIndependentState(win,current);
}

async function updateIndependentAnalysis(win,automatic=false) {
  const state=win.independentAnalysis;
  clearTimeout(state.timer);
  if(state.closed||!win.tab.isConnected)return;
  if(automatic&&!state.auto.checked&&!state.live.checked)return;
  if(state.pending){
    if(!automatic||!state.queued)state.queued=automatic?"auto":"manual";
    return;
  }
  // 手动应用时，镜头变化只重算已提交的设置，不读取尚未应用的表单草稿。
  const followLens=automatic&&!state.auto.checked;
  let raw,submitted,sourceSignature,argsSignature;
  try{
    raw=read();refreshIndependentChoices(state,raw);
    submitted=followLens?state.appliedRequest:independentRequest(state);
    if(!submitted)throw Error("请先应用有效的分析设置。");
    sourceSignature=JSON.stringify(raw);argsSignature=JSON.stringify(submitted);
    const lensChanged=state.live.checked&&sourceSignature!==state.sourceSignature;
    const settingsChanged=state.auto.checked&&argsSignature!==state.argsSignature;
    if(automatic&&!lensChanged&&!settingsChanged)return;
  }catch(error){state.error=error.message;refreshIndependentAnalyses();return;}
  state.error="";
  const {display,...params}=submitted;
  const applied=followLens?state.applied:state.snapshot();
  state.appliedRequest??=submitted;
  if(state.entry&&!state.renderFailed&&sourceSignature===state.sourceSignature&&
     argsSignature!==state.argsSignature&&params.engine==="native"&&state.entry.engine==="native"&&
     JSON.stringify(params.args)===JSON.stringify(state.entry.args)){
    // 视场筛选、显示谱线和绘图范围只使用此窗口已有的完整数值。
    state.applied=applied;state.appliedRequest=submitted;state.argsSignature=argsSignature;
    state.entry={...state.entry,engine_options:params.engine_options,analysis_window:{
      ...state.entry.analysis_window,display,display_line:display.line,display_field:display.field}};
    try{renderIndependentResult(state,state.entry,display);}
    catch(error){state.renderFailed=true;state.error="显示失败："+error.message;state.body.replaceChildren(state.error);}
    refreshIndependentAnalyses();
    return;
  }
  state.pending=true;refreshIndependentAnalyses();
  const metadata={id:win.id,created:win.windowCreated,title:state.title,view:state.view,plot:win.dataset.plot,
    display_line:display.line,display_field:display.field,display};
  const canApply=()=>{
    if(state.closed||!win.tab?.isConnected)return false;
    try{
      if(JSON.stringify(read())!==sourceSignature)return false;
      if(followLens&&!state.auto.checked)return true;
      return JSON.stringify(independentRequest(state))===argsSignature;
    }
    catch{return false;}
  };
  const complete=entry=>{
    // A changed lens or draft is not replaced by a late background result.
    // Its actual input/result has already been archived under the owner.
    if(state.closed)return;
    if(!canApply()){
      state.error="更新期间镜头或本窗口参数已改变，本次结果仅存入所属工程的计算记录。";
      return;
    }
    state.applied=applied;state.appliedRequest=submitted;
    state.entry=entry;state.sourceSignature=sourceSignature;state.argsSignature=argsSignature;
    state.renderFailed=false;state.error="";
    try {renderIndependentResult(state,entry,display);}
    catch(error){
      state.renderFailed=true;state.error="实际计算成功，但显示失败："+error.message;
      state.body.replaceChildren(state.error);state.conditions.replaceChildren();
    }
  };
  const settled=detail=>{
    if(state.closed)return;
    state.pending=false;
    if(detail?.clientError||detail?.error)state.error=detail.clientError||detail.error;
    else if(detail?.state==="cancelled")state.error="本窗口的更新任务已取消。";
    else if(detail?.ownerArchiveOnly)state.error="任务已完成，结果仅存入所属工程的计算记录。";
    refreshIndependentAnalyses();
    const queued=state.queued;
    state.queued=null;
    if(queued&&(!state.entry||win.classList.contains("analysisOutdated")))updateIndependentAnalysis(win,queued==="auto");
  };
  try{
    // Use the same lens validation endpoint, including server-side solves,
    // without overwriting the editor or changing the primary analysis.
    const current=await request("validate",raw);
    if(!canApply()){settled(null);return;}
    await queueCalculation(state.name,{lens:current,...params},null,null,{title:state.title,metadata,canApply,complete,settled});
  }catch(error){state.error=error.message;settled(null);}
}

function setupWindowSettings(state,details,spec){
  const {win,fields,form}=state;
  const storageKey="optic.analysis.settings."+state.view+"."+win.dataset.plot;
  const auto=document.createElement("input");
  auto.type="checkbox";auto.checked=spec.auto??($("analysisUpdatePolicy").value==="existing");state.auto=auto;
  const live=document.createElement("input"),liveLabel=document.createElement("label");
  live.type="checkbox";live.checked=spec.live??auto.checked;state.live=live;
  liveLabel.title="镜头数据变化时自动重算本窗口，关闭后可用工具栏 ↻ 手动更新";
  liveLabel.append(live,"实时更新");
  details.querySelector(".zemaxPopoverHead").append(liveLabel);
  const controls={...fields};
  if(state.displayLine)controls.displayLine=state.displayLine;
  if(state.displayField)controls.displayField=state.displayField;
  state.snapshot=()=>({engine:activeComputeEngine(win),...Object.fromEntries(Object.entries(controls).map(([key,input])=>
    [key,input.type==="checkbox"?input.checked:input.value]))});
  state.savedSettings=()=>({...state.snapshot(),auto:auto.checked,live:live.checked});
  state.restore=values=>{
    if(fields.field_number&&Object.hasOwn(values,"field_deg")&&!Object.hasOwn(values,"field_number"))
      values={...values,field_number:legacyFieldNumber(values.field_deg,state.fieldYs)};
    if(fields.mtfFieldNumber&&Object.hasOwn(values,"mtfField")&&!Object.hasOwn(values,"mtfFieldNumber"))
      values={...values,mtfFieldNumber:legacyFieldNumber(values.mtfField,state.fieldYs)};
    auto.checked=values.auto??auto.checked;
    live.checked=values.live??live.checked;
    const selector=win.querySelector(".zEngineSelect");
    if(!selector.disabled&&["native","zemax","both"].includes(values.engine)){
      selector.value=selector.dataset.engine=values.engine;
    }
    for(const [key,input] of Object.entries(controls)){
      if(!Object.hasOwn(values,key))continue;
      if(input.type==="checkbox")input.checked=values[key];
      else if(key==="shadow_image")input.setImage(JSON.parse(values[key]||"null"));
      else input.value=values[key];
    }
    state.sync();
  };
  state.sync=()=>{
    const engine=activeComputeEngine(win);
    const show=(key,enabled)=>{if(controls[key])controls[key].parentElement.hidden=!enabled;};
    for(const key of state.zosKeys)show(key,engine!=="native");
    if(fields.primary_line)show("primary_line",engine!=="native"&&fields.primary_line.options.length>1);
    if(state.view==="polarization_ray"){
      for(const key of ["jx","jy","x_phase_deg","y_phase_deg"])show(key,fields.input_state.value==="custom");
    }
    if(state.view==="huygens")for(const key of ["huygens_pupil","huygens_image","huygens_pitch_um"])show(key,engine!=="zemax");
    if(state.view==="huygens_mtf"){
      show("line",!fields.huygens_all.checked);
      show("field_number",!fields.huygens_all_fields.checked);
      for(const key of ["rings","frequency_samples","huygens_pupil","huygens_image"])show(key,engine!=="zemax");
    }
    if(state.view==="through_focus"||state.view==="opd"||state.view==="zernike")show("rings",engine!=="zemax");
    if(state.view==="opd")show("section_points",engine!=="zemax");
    if(state.view==="image_simulation"){
      show("source_image_b64",fields.target?.value==="custom");
      show("preprojected_fov",false);
      if(fields.target?.value!=="custom"&&fields.preprojected_fov)fields.preprojected_fov.checked=false;
      const lowLight=fields.illumination_preset&&fields.illumination_preset.value!=="daylight";
      show("scene_lux",fields.illumination_preset?.value==="custom_lux");
      for(const k of ["exposure_ms","quantum_efficiency","read_noise_e","auto_gain"])show(k,lowLight);
    }
    if(state.view==="zernike")syncIndependentZernike(fields,engine);
    if(fields.mtfMode){
      show("displayLine",fields.mtfMode.value==="mono"||win.dataset.plot==="both"&&engine!=="zemax");
      show("with_distortion",engine!=="zemax");
      show("frequency",engine!=="zemax");
      show("rings",engine!=="zemax"||win.dataset.plot!=="mtf");
    }
    if(state.view==="rms_field"){
      show("line",!fields.all_wavelengths.checked);
      show("rms_reference",fields.rms_data.value==="spot");
      show("remove_tilt",fields.rms_data.value==="wavefront");
    }
    if(state.view==="standard_spot"){
      fields.sampling.parentElement.firstChild.textContent=({hexapolar:"环数",uniform:"每轴点数",random:"等效环数"})[fields.distribution.value];
      const uniform=fields.distribution.value==="uniform";
      fields.sampling.min=uniform?3:2;
      show("pupil_reference",fields.line.value===""&&engine!=="zemax");
      show("reference_line",fields.line.value===""&&(fields.reference.value==="chief_ray"||
        (engine!=="zemax"&&(fields.pupil_reference?.value==="common"||fields.airy_disk.checked))));
      show("compare_os",engine!=="zemax");
      show("airy_disk",engine!=="zemax");
      show("symbols",engine!=="zemax");
      show("color_by",engine!=="zemax");
    }
  };
  state.schedule=()=>{
    clearTimeout(state.timer);
    state.timer=setTimeout(()=>updateIndependentAnalysis(win,true),400);
  };
  state.changed=()=>{
    state.sync();
    state.error="";
    refreshIndependentAnalyses();
    if(auto.checked)state.schedule();
  };
  form.oninput=form.onchange=()=>state.changed();
  auto.onchange=live.onchange=event=>{
    refreshIndependentAnalyses();
    if(event.target.checked)state.schedule();
    else if(!auto.checked&&!live.checked)clearTimeout(state.timer);
  };
  const foot=document.createElement("div"),label=document.createElement("label");
  label.title="修改本窗口的分析参数后自动应用，关闭后点击应用或确定提交";
  label.append(auto," 自动应用");foot.className="zemaxPopoverFoot";
  const apply=control("应用",()=>updateIndependentAnalysis(win));
  apply.className="primary";
  const ok=control("确定",()=>{
    try{independentRequest(state);}catch(error){state.message.textContent=error.message;return;}
    win.setZemaxSettingsOpen(false);
    if(!state.entry||win.classList.contains("analysisOutdated"))updateIndependentAnalysis(win);
  });
  const cancel=control("取消",()=>{
    clearTimeout(state.timer);state.queued=null;
    state.restore(state.applied);state.error="";
    refreshIndependentAnalyses();win.setZemaxSettingsOpen(false);
    if(live.checked&&state.lastLens!==state.sourceSignature)state.schedule();
  });
  const save=control("保存",()=>guard(()=>{
    independentRequest(state);
    const saved=state.savedSettings();
    delete saved.shadow_image;
    localStorage.setItem(storageKey,JSON.stringify(saved));
    status("已保存 "+analysisPresetTitle(spec)+" 的设置");
  }));
  const loadSettings=values=>{
    const resume=values.live&&!live.checked;
    state.restore(values);state.changed();
    if(resume&&!auto.checked)state.schedule();
  };
  const load=control("载入",()=>guard(()=>{
    const saved=localStorage.getItem(storageKey);
    if(!saved)throw Error("尚未保存该分析的设置。");
    loadSettings(JSON.parse(saved));
  }));
  const reset=control("重置",()=>loadSettings(state.defaults));
  foot.append(label,apply,ok,cancel,save,load,reset,control("收藏",()=>guard(()=>saveAnalysisFavorite(state))));
  details.append(foot);
}
function createIndependentAnalysis(spec,current=read()) {
  const {view,name,args,line:initialLine,angle:initialField,plot,title}=spec;
  if(name!==analysisToolName(view))throw Error("分析入口与工具类型不一致。");
  const win=document.createElement("section");
  win.id="independentAnalysis"+(++independentNumber);win.className="independentAnalysis";
  win.dataset.plot=plot;win.windowCreated=new Date().toISOString();
  const fullTitle=spec.restored?title:independentNumber+" · "+title;
  const state={win,view,name,title:fullTitle,engine:spec.engine??activeComputeEngine(),fields:{},readers:[],selectors:[],axes:null,pending:false,entry:null,error:"",
    status:document.createElement("p"),message:document.createElement("p"),form:document.createElement("div"),
    body:document.createElement("div"),conditions:document.createElement("div"),displayLine:null,displayField:null};
  win.independentAnalysis=state;
  state.status.className="hint";state.status.setAttribute("aria-live","polite");
  state.message.className="error";state.message.setAttribute("role","alert");
  state.body.className="independentResult";state.form.className="independentParameters";
  const details=document.createElement("div");
  details.className="zemaxSettingsPopover indepSettingsPopover";
  const popHead=document.createElement("div");
  popHead.className="zemaxPopoverHead";
  popHead.append(reportElement("strong",analysisPresetTitle({view,plot})+" · 设置"));
  details.append(popHead,state.form);
  state.includeConfigurations=!!args.configurations?.length;
  state.configurations=view==="spot_matrix"&&!state.includeConfigurations?
    handLimits().configurations??[]:args.configurations??[];
  if(view==="standard_spot")args.pupil_reference??="per_wavelength";
  if(view==="rms_field")Object.assign(args,{rms_data:"spot",rms_reference:"centroid",orientation:"+Y",
    all_wavelengths:false,field_points:17,remove_tilt:true,...args});
  const params=view==="interferogram"?{...pupilDefaults,...args}:
    view==="zernike"?{basis:"osa",terms:28,obscuration:0,scan:"single",field_points:0,rings:15,remove_tilt:false,...args}:
    view==="opd"?{rings:15,section_points:65,...args}:
    view==="polarization_ray"?{jx:1,jy:0,x_phase_deg:0,y_phase_deg:0,...args}:args;
  for(const [key,value] of Object.entries(params)){
    if(view==="quality"&&key==="maximum_frequency")continue;
    if(key==="field_deg"&&(view==="standard_spot"||numberedFieldViews.has(view))){
      if(!Object.hasOwn(params,"field_number"))addIndependentParameter(state,"field_number",legacyFieldNumber(value,current.fields));
    }else addIndependentParameter(state,key,value);
  }
  if(view==="zernike"){
    if(!state.fields.field_number)addIndependentParameter(state,"field_number",1);
    state.fields.basis.oninput=()=>{state.fields.terms.value=zernikeCount(state.fields.basis.value);};
  }
  if(view==="quality"||view==="energy"){
    const line=document.createElement("select"),label=document.createElement("label");
    line.setAttribute("aria-label","结果显示谱线");label.append("显示谱线 ",line);state.form.append(label);
    state.displayLine=line;state.selectors.push({input:line,choices:"waves",nullable:false,initial:initialLine});
    if(view==="energy"){
      const field=document.createElement("select"),fieldLabel=document.createElement("label");
      field.setAttribute("aria-label","结果显示视场");fieldLabel.append("显示视场 ",field);state.form.append(fieldLabel);
      state.displayField=field;state.selectors.push({input:field,choices:"fields",nullable:false,initial:initialField});
    }
  }
  if(["rms_field","mtf_field"].includes(view)){
    addIndependentParameter(state,"scaleMax",0,true);
    addIndependentParameter(state,"dashed",false,true);
  }
  const psf={image_delta:0,normalize:false,use_polarization:false};
  let zos=({opd:{zos_grid:128},zernike:{zos_grid:128},fans:{use_dashes:false},
    through_focus:{use_polarization:false,use_dashes:false},psf,fft_sections:psf,
    huygens:{zos_grid:128,image_grid:128,...psf},
    huygens_mtf:{zos_grid:128,image_grid:128,use_polarization:false,use_dashes:true}})[view]??{};
  if(view==="quality"&&plot!=="spots"&&args.frequency){
    for(const [key,value] of Object.entries({mtfMode:"poly",mtfFieldNumber:null,maximum_frequency:args.maximum_frequency??0}))
      addIndependentParameter(state,key,value,true);
    zos={show_diffraction_limit:false,use_polarization:false,use_dashes:false};
  }
  if(zemaxViews.has(view))zos.primary_line=+$("line").value;
  state.zosKeys=Object.keys(zos);
  for(const [key,value] of Object.entries(zos))addIndependentParameter(state,key,value,true);
  state.update=control("更新计算",()=>updateIndependentAnalysis(win));
  state.export=control("导出显示结果 JSON",()=>guard(()=>download(independentDisplayedRecord(state),state.name)));
  state.png=control("保存图 PNG",()=>guard(()=>{
    const entry=independentDisplayedRecord(state);
    analysisPngDialog(entry,state.body,state.title+(entry.analysis_window.display_state==="stale"?" · 旧结果":""),state.view);
  }));
  state.report=control("加入报告",()=>guard(()=>{
    const entry=independentDisplayedRecord(state);
    pinAnalysisReport(state.body,entry,entry.lens.name+" · "+state.title+(entry.analysis_window.display_state==="stale"?" · 旧结果":""),state.view);
  }));
  setupWindowSettings(state,details,spec);
  const hiddenActions=bar(state.update,state.export,state.png,state.report);
  hiddenActions.hidden=true;
  const textView = createAnalysisTextView();
  win.append(hiddenActions,details,state.status,state.message,state.conditions,state.body,textView.wrap);
  $("desktop").append(win);initWindow(win);
  attachAnalysisTabs(win, textView, () => state.entry ? independentDisplayedRecord(state) : null, () => ({
    view: state.view, plot: win.dataset.plot,
    line: state.displayed?.line ?? null, field: state.displayed?.field ?? null,
    title: state.title,
    mtfMode: resolveMtfMode(state.entry?.result?.polychromatic_mtf, state.displayed?.mtfMode ?? null),
    staleReason: win.classList.contains("analysisOutdated") ? "镜头或本窗口参数已改变" : null,
  }));
  const offset=independentWindows().length%6*26;
  if(!spec.restored){
    win.style.top="calc(5% + "+offset+"px)";
    win.style.left="calc(12% + "+offset+"px)";
  }
  openWindow(win.id,fullTitle);
  refreshIndependentChoices(state,current);
  state.defaults=state.savedSettings();
  if(spec.settings)state.restore(spec.applied??spec.settings);
  state.sync();
  state.applied=state.snapshot();
  if(spec.restored){
    try{state.appliedRequest=independentRequest(state);}
    catch(error){state.error=error.message;}
    if(spec.applied&&spec.settings)state.restore(spec.settings);
  }
  refreshIndependentAnalyses();
  return win;
}
function captureIndependentSession(win) {
  const state=win.independentAnalysis;
  let args,display;
  try {args=structuredClone(independentArgs(state,["polarization_ray","zernike","opd"].includes(state.view)));display=independentDisplay(state);}
  catch(error){throw Error(state.title+" 的参数未完成："+error.message+"。请完成设置或仅导出工程。");}
  const archived=state.entry?workspaceLiveSnapshot(independentDisplayedRecord(state),state.body,state.title,state.view,win):null;
  const settings=state.snapshot();
  const draft=!state.auto.checked&&JSON.stringify(settings)!==JSON.stringify(state.applied);
  return {view:state.view,name:state.name,title:win.tab.textContent,plot:win.dataset.plot??"both",
    args,line:display.line,angle:display.field,displayed:state.displayed??null,
    engine:activeComputeEngine(win),settings,auto:state.auto.checked,live:state.live.checked,
    ...(draft?{applied:state.applied}:{}),
    archived_result:archived,was_pending:state.pending,
    geometry:windowGeometry(win),float_geometry:win.floatGeometry??null,
    dock:win.dataset.dockSide??null,compare:win.dataset.compareSide??null,
    full:win.classList.contains("full"),minimized:win.hidden,z:Number(win.style.zIndex)||0};
}
function validArchivedGeometry(geometry) {
  return geometry!=null&&typeof geometry==="object"&&["left","top","width","height"].every(key=>
    typeof geometry[key]==="string"&&(!geometry[key]||CSS.supports(key,geometry[key])));
}
async function validateIndependentSessions(entries) {
  if(!Array.isArray(entries))throw Error("分析窗口列表无效。");
  if(!entries.length)return [];
  const schemas=await request("tools");
  for(const [i,item] of entries.entries()){
    const label="分析窗口 "+(i+1);
    if(!item||typeof item.title!=="string"||!item.title.trim()||item.name!==analysisToolName(item.view)||
      !["both","spots","mtf"].includes(item.plot)||(item.view!=="quality"&&item.plot!=="both")||
      !item.args||typeof item.args!=="object"||Array.isArray(item.args)||
      !validArchivedGeometry(item.geometry)||(item.float_geometry!=null&&!validArchivedGeometry(item.float_geometry))||
      ![null,"left","right","top","bottom"].includes(item.dock)||
      ![null,"left","right"].includes(item.compare)||typeof item.full!=="boolean"||typeof item.minimized!=="boolean"||
      !Number.isFinite(item.z)||typeof item.was_pending!=="boolean"||!Object.hasOwn(item,"archived_result"))
      throw Error(label+"：分析入口、参数或窗口布局无效。");
    const schema=schemas[item.name]?.parameters;
    if(!schema?.properties||Object.keys(item.args).some(key=>!Object.hasOwn(schema.properties,key))||
        (schema.required??[]).some(key=>!Object.hasOwn(item.args,key))||
        (item.name==="engineering"&&item.args.kind!==item.view))
      throw Error(label+"：工具参数与当前版本不兼容。");
    if(["quality","energy"].includes(item.view)&&(!Number.isInteger(item.line)||item.line<0))
      throw Error(label+"：显示谱线无效。");
    if(item.view==="energy"&&!Number.isFinite(item.angle))throw Error(label+"：显示视场无效。");
    if(item.archived_result!==null){
      await validateSnapshotEntries([item.archived_result]);
      if(item.archived_result.calculation.name!==item.name||!item.archived_result.calculation.lens||
        !item.displayed||(item.view==="quality"||item.view==="energy")&&
          (!Number.isInteger(item.displayed.line)||item.displayed.line<0)||
        item.view==="energy"&&!Number.isFinite(item.displayed.field))
        throw Error(label+"：已归档结果与独立分析入口不一致。");
    }
  }
  return entries;
}
function restoreIndependentSession(item) {
  const win=createIndependentAnalysis({...item,restored:true}),state=win.independentAnalysis;
  if(item.archived_result){
    const archived=item.archived_result;
    state.entry=archived.calculation;state.displayed=item.displayed;
    // A restored file records an earlier computation, not a computation
    // performed by this running window. It remains stale until explicit update.
    state.sourceSignature=null;state.argsSignature=null;
    win.classList.add("analysisOutdated");
    if(archived.graphs.length){
      renderArchivedGraphs(archived.graphs,state.body);
      if(archived.visible_text){
        const detail=document.createElement("details"),title=document.createElement("summary"),pre=document.createElement("pre");
        title.textContent="原归档图表文字";pre.textContent=archived.visible_text;pre.style.whiteSpace="pre-wrap";
        detail.append(title,pre);state.body.append(detail);
      }
      state.conditions.replaceChildren(snapshotConditions(independentDisplayedRecord(state),state.title));
    }else{
      try{renderIndependentResult(state,state.entry,item.displayed);}
      catch(error){state.renderFailed=true;state.body.textContent="原归档无可直接恢复图形；原始计算记录仍可查看或导出。"+error.message;}
    }
    state.error="已恢复原归档结果；不是当前会话的新计算。请显式更新。";
  }
  if(item.was_pending)state.error=(state.error?state.error+" ":"")+"保存时任务尚未结束；未自动重放或提交任务。";
  const rect=Object.fromEntries(["left","top","width","height"].map(key=>[key,item.geometry[key]]));
  Object.assign(win.style,rect);
  if(item.dock){
    try {
      setWindowDock(win,item.dock);
      if(item.float_geometry)win.floatGeometry=Object.fromEntries(["left","top","width","height"].map(key=>[key,item.float_geometry[key]]));
    }catch(error){state.error=(state.error?state.error+" ":"")+"原停靠位置无法还原："+error.message;}
  }else if(item.compare){win.classList.add("compareHalf");win.dataset.compareSide=item.compare;}
  win.classList.toggle("full",item.full);fitWindow(win);
  if(item.minimized)closeWindow(win,true);
  refreshIndependentAnalyses();
  return win;
}
let surfaceRange=null;
function surfaceCellAt(target) {
  const td=target.closest("td");
  if(!td||td.parentElement.parentElement!==$("rows")||
     !td.querySelector("[data-param]")||target.closest("button"))return null;
  return {row:td.parentElement.sectionRowIndex,col:td.cellIndex};
}
function selectedSurfaceRange() {
  if(!surfaceRange)return null;
  const {anchor,end}=surfaceRange, rows=$("rows").rows;
  const startRow=Math.min(anchor.row,end.row), endRow=Math.max(anchor.row,end.row);
  if(endRow>=rows.length)return null;
  const columns=[...rows[startRow].cells].filter(td=>td.cellIndex>=Math.min(anchor.col,end.col)&&
    td.cellIndex<=Math.max(anchor.col,end.col)&&td.getClientRects().length).map(td=>td.cellIndex);
  if(!columns.length)return null;
  return {startRow,endRow,columns};
}
function paintSurfaceRange() {
  for(const td of $("rows").querySelectorAll(".surfaceRangeCell"))td.classList.remove("surfaceRangeCell");
  const range=selectedSurfaceRange();
  $("copySurfaceRange").disabled=$("copySurfaceHeaders").disabled=!range;
  $("batchSurfaceVariables").disabled=!range;
  $("fillSurfaceRange").disabled=!range||range.endRow===range.startRow;
  if(!range){$("surfaceRangeStatus").textContent="";return;}
  for(let i=range.startRow;i<=range.endRow;i++)
    for(const k of range.columns)$("rows").rows[i].cells[k].classList.add("surfaceRangeCell");
  $("surfaceRangeStatus").textContent="选区 "+(range.endRow-range.startRow+1)+" 行 × "+range.columns.length+" 列";
}
function clearSurfaceRange() {
  surfaceRange=null;
  paintSurfaceRange();
}
function surfaceSelectionClick(e) {
  const cell=surfaceCellAt(e.target);
  if(!cell)return;
  const anchor=surfaceRange?.anchor;
  if(e.shiftKey&&anchor){
    // Shift within the same input retains ordinary text selection.
    if(cell.row===anchor.row&&cell.col===anchor.col)return;
    e.preventDefault();e.stopPropagation();
    surfaceRange={anchor,end:cell};
  }else surfaceRange={anchor:cell,end:cell};
  paintSurfaceRange();
}
function surfaceRangeTsv(includeHeaders=false) {
  const range=selectedSurfaceRange();
  if(!range)throw Error("请先选择面数据区域。");
  const rows=$("rows").rows, values=[];
  const cellText=td=>{
    const input=td.querySelector("[data-param]");
    return input?surfaceParameterText(input):td.textContent.trim();
  };
  if(includeHeaders){
    const header=$("lde").tHead.rows[0].cells;
    values.push(range.columns.map(k=>header[k].textContent.trim()));
  }
  for(let i=range.startRow;i<=range.endRow;i++)
    values.push(range.columns.map(k=>cellText(rows[i].cells[k])));
  const quote=value=>/[\t\r\n"]/.test(value)?'"'+value.replaceAll('"','""')+'"':value;
  return values.map(row=>row.map(quote).join("\t")).join("\n");
}
// 将选定独立数值参数映射到真实共享变量表；拾取和求解不在批量状态切换范围内。
function surfaceBatchVariables() {
  const range=selectedSurfaceRange();
  if(!range)throw Error("请先选择镜头参数格。");
  if(anyPendingJobs())throw Error("请先等待后台任务队列结束。");
  const original=read(),rawPlan=savedPlans.get("optimize");
  const saved=JSON.parse(rawPlan??'{"variables":[]}');
  const names=new Map(surfaceParams),chosen=[],skipped=[];
  for(let i=range.startRow;i<=range.endRow;i++)for(const column of range.columns) {
    const input=$("rows").rows[i].cells[column].querySelector("[data-param]");
    if(!input)continue;
    const parameter=input.dataset.param,surface=i+1,id="S"+surface+"."+parameter;
    const value=original.surfaces[i][parameter];
    const variable=(saved.variables??[]).find(v=>v.surface===surface&&v.parameter===parameter);
    const issue=!names.has(parameter)?"不是独立数值变量":
      ruleFor(original,surface,parameter)||input.readOnly||input.disabled?"受控参数，保留拾取或求解":
      !Number.isFinite(value)?"当前值不是有限数值（例如平面半径）":"";
    if(issue){skipped.push(id+" · "+issue);continue;}
    chosen.push({surface,parameter,id,value,variable});
  }
  if(!chosen.length)throw Error("选区没有可独立设置的数值参数。"+(skipped.length?" "+skipped.join("；"):""));
  const panel=info("选区 · 批量固定或变量");
  panel.append("仅设置或固定共享优化变量，不修改镜头数值；零值新变量请填边界。");
  if(skipped.length)panel.append("以下 "+skipped.length+" 个参数保持原状："+skipped.join("；"));
  const form=document.createElement("form"),mode=document.createElement("select");
  mode.add(new Option("设为共享优化变量","variable"));
  mode.add(new Option("批量固定（移除共享变量）","fixed"));
  mode.value=chosen.every(item=>item.variable)?"fixed":"variable";
  const table=document.createElement("table"),head=table.createTHead().insertRow(),body=table.createTBody();
  for(const title of ["参数","当前真实值","当前状态","下限","上限"]){
    const th=document.createElement("th");th.textContent=title;head.append(th);
  }
  const bounds=chosen.map(item=>{
    const row=body.insertRow();
    row.insertCell().textContent=item.id+" · "+names.get(item.parameter);
    row.insertCell().textContent=String(item.value);
    row.insertCell().textContent=item.variable?"共享变量":"固定";
    const span=Math.abs(item.value)*0.2;
    const fields=["lower","upper"].map((key,j)=>{
      const input=document.createElement("input");input.type="number";input.required=true;input.step="any";
      input.value=item.variable?(item.variable[key]??""):(span?item.value+(j===0?-span:span):"");
      input.setAttribute("aria-label",item.id+" "+(j===0?"下限":"上限"));
      row.insertCell().append(input);return input;
    });
    return {item,fields};
  });
  const action=document.createElement("button");action.className="primary";action.textContent="校验并应用";
  const error=document.createElement("p");error.className="error";error.setAttribute("role","alert");
  function refresh() {
    for(const {fields} of bounds)for(const input of fields)input.disabled=mode.value==="fixed";
    error.textContent="";
  }
  mode.onchange=refresh;refresh();
  form.append(bar("批量操作",mode),table,error,bar(action));panel.append(form);
  form.onsubmit=e=>{
    e.preventDefault();
    guard(async()=>{
      error.textContent="";
      try{
        if(!form.reportValidity())return;
        const next=structuredClone(saved);
        const selectedIds=new Set(chosen.map(item=>item.id));
        const replacements=new Map();
        if(mode.value==="variable")for(const {item,fields} of bounds) {
          const [lower,upper]=fields.map(input=>input.valueAsNumber);
          replacements.set(item.id,{surface:item.surface,parameter:item.parameter,lower,upper});
        }
        const kept=(saved.variables??[]).flatMap(v=>{
          const id="S"+v.surface+"."+v.parameter;
          if(!selectedIds.has(id))return [v];
          const replacement=replacements.get(id);replacements.delete(id);
          return replacement?[replacement]:[];
        });
        next.variables=[...kept,...replacements.values()];
        if(JSON.stringify(next.variables)===JSON.stringify(saved.variables??[])){
          error.textContent="共享变量未发生变化。";return;
        }
        form.inert=true;
        await request("plan/optimize",{lens:original,args:next});
        if(!form.isConnected||!$("workspaceInfo").open)return;
        if(JSON.stringify(read())!==JSON.stringify(original)||savedPlans.get("optimize")!==rawPlan)
          throw Error("当前镜头或优化方案已变化，请重新选择参数。");
        remember(original);
        savedPlans.set("optimize",JSON.stringify(next,null,2));
        if(!hasDesignVariables(next))$("lockPlan").checked=false;
        if($("mode").value==="optimize")$("args").value=savedPlans.get("optimize");
        variableLabels();
        $("workspaceInfo").close();
        status("共享变量状态已更新 · "+chosen.length+" 个独立参数，"+skipped.length+" 个受控 / 不适用参数保留；可一次撤销。");
      }catch(e){error.textContent=e.message;}
      finally{form.inert=false;}
    });
  };
}

async function fillSurfaceRange() {
  const range=selectedSurfaceRange();
  if(!range||range.endRow===range.startRow)throw Error("请选择同一参数列至少两个面。");
  if(range.columns.length!==1)throw Error("S"+(range.startRow+1)+"：请只选择同一个参数列，整批未修改。");
  const col=range.columns[0], rows=$("rows").rows;
  const first=rows[range.startRow].cells[col].querySelector("[data-param]");
  const key=first?.dataset.param;
  if(!key||key==="stop")throw Error("S"+(range.startRow+1)+"：不支持填充光阑或非参数格，整批未修改。");
  const original=read(), draft=structuredClone(original);
  for(let i=range.startRow;i<=range.endRow;i++){
    const field=rows[i].cells[col].querySelector("[data-param]");
    if(!field||field.dataset.param!==key||field.readOnly||field.disabled||ruleFor(original,i+1,key))
      throw Error("S"+(i+1)+"."+key+" 为受控或不兼容参数，整批未修改。");
  }
  for(let i=range.startRow+1;i<=range.endRow;i++)
    draft.surfaces[i][key]=structuredClone(original.surfaces[range.startRow][key]);
  let parsed;
  try{parsed=await request("validate",draft);}
  catch(error){throw Error("S"+(range.startRow+1)+" 至 S"+(range.endRow+1)+"."+key+
    " 整批未修改："+error.message);}
  remember(original);
  lens=parsed;selected=range.startRow;
  resetResults();editor();updateMode();
  status("已向下填充 "+(range.endRow-range.startRow)+" 个面："+key);
}
let lastSurfaceParameter="radius";
function surfaceParameterText(input) {
  if(input.dataset.param==="stop")return String(input.checked);
  if(input.dataset.param==="radius"&&!input.value.trim())return "∞";
  return input.value;
}
function parameterContextMenu(input,index) {
  const key=input.dataset.param;
  selected=index;lastSurfaceParameter=key;highlight();
  const label="S"+(index+1)+"."+key, original=surfaceParameterText(input);
  const panel=info("参数菜单 · "+label);
  panel.append("当前原值："+original);
  const copyValue=control("复制原值",()=>copyWorkbenchText(original,"复制原值"));
  const copyName=control("复制面号与参数名",()=>copyWorkbenchText(label,"复制参数名"));
  const solve=control("拾取 / 求解",()=>guard(()=>solveDialog(index,key)));
  const variable=control("优化变量",()=>guard(()=>solveDialog(index,key,"variable")));
  const properties=control("查看面属性",()=>guard(()=>{
    selected=index;highlight();surfaceProperties();
  }));
  solve.disabled=key==="stop";
  variable.disabled=key==="stop"||key==="n"||input.readOnly||
    !input.value.trim()||!Number.isFinite(Number(input.value));
  panel.append(bar(copyValue,copyName,solve,variable,properties));
  const pick=selectedSurfaceRange();
  const segment=pick&&index>=pick.startRow&&index<=pick.endRow?pick:{startRow:index,endRow:index};
  panel.append(control("光学基点 · S"+(segment.startRow+1)+"–S"+(segment.endRow+1),()=>{
    $("workspaceInfo").close();
    openAnalysis("cardinal_points","both",segment);
  }));
  const edit=action=>()=>{
    $("workspaceInfo").close();
    guard(()=>editSurfaceOrder(action));
  };
  panel.append(reportElement("p","前插和后插会创建参与追迹的平面，面后为空气，初始间隔 1 mm。"),
    bar(control("前插一面 · Insert",edit("insertBefore")),
    control("后插一面 · Ctrl+Insert",edit("add")),
    control("插入镜头…",()=>guard(insertLensDialog)),control("翻转镜组…",()=>guard(()=>reverseDialog())),
    control("删除此面",edit("remove"))));
}
function locateSurface(number) {
  const rows=$("rows").rows;
  if(!Number.isInteger(number)||number<1||number>rows.length)
    throw Error("面号有效范围：1 至 "+rows.length+"。");
  selected=number-1;
  const row=rows[selected];
  const input=[...row.querySelectorAll("[data-param]")].find(el=>
    el.dataset.param===lastSurfaceParameter&&el.getClientRects().length) ??
    row.querySelector('[data-param="radius"]');
  highlight();
  $("goSurface").value=number;
  // guard temporarily makes the editor inert; focus after it releases the UI.
  requestAnimationFrame(()=>{
    if(!input.isConnected||selected!==number-1)return;
    input.focus({preventScroll:true});
    input.scrollIntoView({block:"nearest",inline:"nearest"});
  });
}
function navigateSurfaceTable(event) {
  const el=event.target,cell=surfaceCellAt(el);
  if(!cell||event.isComposing||event.altKey||!el.matches("input[data-param]"))return;
  const rows=[...$("rows").rows];
  const inputs=row=>[...row.cells].flatMap(td=>{
    const input=td.querySelector("input[data-param]:not(:disabled)");
    return input&&td.getClientRects().length?[input]:[];
  });
  const all=rows.flatMap(inputs),row=inputs(rows[cell.row]),position=row.indexOf(el),index=all.indexOf(el);
  if(index<0)return;
  const ctrl=event.ctrlKey||event.metaKey, key=event.key;
  if(key==="Insert"&&!event.shiftKey){
    event.preventDefault();
    selected=cell.row;
    guard(()=>editSurfaceOrder(ctrl?"add":"insertBefore"));
    return;
  }
  let next=null;
  if(key==="Tab"&&!ctrl)next=all[index+(event.shiftKey?-1:1)];
  else if(ctrl&&["Home","End"].includes(key))next=key==="Home"?all[0]:all.at(-1);
  else if(!ctrl&&(!event.shiftKey||key==="Enter")){
    if(["ArrowUp","ArrowDown","Enter"].includes(key)){
      const delta=key==="ArrowUp"||event.shiftKey?-1:1;
      const target=rows[cell.row+delta];
      next=target&&inputs(target).find(input=>input.dataset.param===el.dataset.param);
      // Don't let arrows change the selected stop as a side effect.
      if(!next&&el.type==="radio"&&key!=="Enter")event.preventDefault();
    }else if(["ArrowLeft","ArrowRight","Home","End"].includes(key)){
      const left=key==="ArrowLeft"||key==="Home";
      // Text input retains caret motion until its corresponding edge.
      const caret=el.selectionStart;
      if(caret!=null&&(caret!==el.selectionEnd||caret!==(left?0:el.value.length)))return;
      next=key==="Home"?row[0]:key==="End"?row.at(-1):row[position+(left?-1:1)];
      if(!next&&el.type==="radio")event.preventDefault();
    }
  }
  if(!next||next===el)return;
  event.preventDefault();
  next.focus();
  if(next.selectionStart!=null) {
    const end=key==="ArrowLeft"||key==="Home"?0:next.value.length;
    if(key==="Tab")next.select();else next.setSelectionRange(end,end);
  }
  next.scrollIntoView({block:"nearest",inline:"nearest"});
}
const surfaceColumnKey="opticcopilot.surface-columns";
let hiddenSurfaceColumns=[];
function applySurfaceColumns() {
  let style=$("surfaceColumnRules");
  if(!style){
    style=document.createElement("style");style.id="surfaceColumnRules";document.head.append(style);
  }
  style.textContent=hiddenSurfaceColumns.map(col=>"#lde tr>:nth-child("+col+"){display:none}").join("\n");
  clearSurfaceRange();
}
function surfaceColumnDialog() {
  const panel=info("镜头表显示列"),list=document.createElement("div");
  const headers=[...$("lde").tHead.rows[0].cells];
  const choices=headers.slice(2).map((header,i)=>{
    const col=i+3,label=document.createElement("label"),check=document.createElement("input");
    check.type="checkbox";check.checked=!hiddenSurfaceColumns.includes(col);
    label.append(check," "+header.textContent);
    list.append(label,document.createElement("br"));
    return {col,check};
  });
  const defaultColumns=control("全部显示",()=>choices.forEach(({check})=>check.checked=true));
  const save=control("应用",()=>guard(()=>{
    const hidden=choices.filter(({check})=>!check.checked).map(({col})=>col);
    localStorage.setItem(surfaceColumnKey,JSON.stringify(hidden));
    hiddenSurfaceColumns=hidden;applySurfaceColumns();
    $("workspaceInfo").close();
  }));
  panel.append("仅控制列显示，不改变处方数据。",
    bar(defaultColumns,save),list);
}
function setupDesktop() {
  for(const dialog of document.querySelectorAll("dialog"))setupResize(dialog);
  for (const w of $("desktop").children) initWindow(w);
  $("copyAnalysisText").onclick = () => guard(() => copyPlainTextReport($("analysisTextPre").textContent));
  $("exportAnalysisText").onclick = () => guard(() => exportPlainTextReport($("analysisTextPre").textContent, $("analysisTextView").dataset.reportName || "分析报告"));
  attachAnalysisTabs(
    $("analysis"),
    {
      wrap: $("analysisTextView"),
      pre: $("analysisTextPre"),
      meta: $("analysisTextMeta"),
      copyBtn: $("copyAnalysisText"),
      exportBtn: $("exportAnalysisText"),
    },
    () => activeAnalysis ?? staleLiveAnalysis?.record ?? null,
    () => ({
      view: $("view").value,
      plot: $("analysis").dataset.plot,
      line: +$("line").value || 0,
      field: Number($("angle").value),
      mtfMode: $("mtfSpectrum")?.value,
      title: $("analysis").tab?.textContent || $("view").selectedOptions[0]?.text,
      staleReason: staleLiveAnalysis ? ($("staleAnalysisReason")?.textContent || "结果已过期") : null,
    }),
  );
  setupGraphViewer();
  new ResizeObserver(()=>{
    for(const w of $("desktop").children)if(!w.hidden)fitWindow(w);
  }).observe($("desktop"));
  try {
    const stored=JSON.parse(localStorage.getItem(surfaceColumnKey)??"[]");
    hiddenSurfaceColumns=Array.isArray(stored)?stored.filter(col=>Number.isInteger(col)&&col>=3&&col<=$("lde").tHead.rows[0].cells.length):[];
  } catch { status("未能读取镜头表显示列设置。",true); }
  applySurfaceColumns();
  $("surfaceColumns").onclick=()=>guard(surfaceColumnDialog);
  $("freeze").onclick = () => guard(keepAnalysis);
  $("saveAnalysisPng").onclick=()=>guard(analysisPngDialog);
  setupAnalysisPolicies();
  $("windowSampling").onclick=()=>guard(windowSamplingDialog);
  $("refreshLayout").onclick = () => $("run").click();
  $("arrange").onclick = () => arrangeWindows(true);
  $("cascade").onclick = () => arrangeWindows(false);
  $("hideAll").onclick = () => { for (const w of $("desktop").children) if(w.tab?.isConnected) closeWindow(w,true); };
  $("restoreAll").onclick = restoreWindows;
  $("compareWindows").onclick = () => guard(compareWindows);
  $("exportSnapshots").onclick=()=>guard(exportSnapshotBatch);
  $("saveWindowLayout").onclick=()=>guard(saveWindowLayout);
  $("restoreWindowLayout").onclick=()=>guard(restoreWindowLayout);
  $("closeAll").onclick = () => { for (const w of [...$("desktop").children]) closeWindow(w); };
  window.addEventListener("resize",() => {
    for (const w of $("desktop").children) if (!w.hidden) fitWindow(w);
  });
  document.addEventListener("keydown",e => {
    if (document.querySelector("dialog[open], :popover-open")) return;
    if (e.key === "Escape" && surfaceRange && !e.isComposing) {
      clearSurfaceRange();e.preventDefault();return;
    }
    if (e.key === "Escape") {
      const win = [...$("desktop").children].filter(w => !w.hidden).sort((a,b) => b.style.zIndex-a.style.zIndex)[0];
      if(win?.classList.contains("full")){win.classList.remove("full");fitWindow(win);}
      else if(win)closeWindow(win,true);
    }
    handleWorkbenchShortcut(e);
  });
  $("rows").addEventListener("focusin",e=>{
    if(e.target.dataset.param)lastSurfaceParameter=e.target.dataset.param;
  });
  $("goSurfaceBtn").onclick=()=>guard(()=>locateSurface($("goSurface").valueAsNumber));
  $("goSurface").onkeydown=e=>{
    if(e.key==="Enter"&&!e.isComposing){e.preventDefault();e.stopPropagation();$("goSurfaceBtn").click();}
  };
  $("goStop").onclick=()=>guard(()=>{
    const stop=$("rows").querySelector('[data-param="stop"]:checked');
    if(!stop)throw Error("当前镜头未指定光阑。");
    locateSurface(stop.closest("tr").sectionRowIndex+1);
  });
  $("goLast").onclick=()=>guard(()=>locateSurface($("rows").rows.length));
  $("rows").addEventListener("pointerdown",e=>{
    const cell=surfaceCellAt(e.target),anchor=surfaceRange?.anchor;
    if(e.shiftKey&&cell&&anchor&&(cell.row!==anchor.row||cell.col!==anchor.col))
      e.preventDefault();
  },true);
  $("rows").addEventListener("click",surfaceSelectionClick,true);
  $("copySurfaceRange").onclick=()=>guard(()=>copyWorkbenchText(surfaceRangeTsv(),"复制选区"));
  $("copySurfaceHeaders").onclick=()=>guard(()=>copyWorkbenchText(surfaceRangeTsv(true),"带表头复制"));
  $("fillSurfaceRange").onclick=()=>guard(fillSurfaceRange);
  $("batchSurfaceVariables").onclick=()=>guard(surfaceBatchVariables);
  $("rows").addEventListener("copy",e=>{
    if(!selectedSurfaceRange())return;
    const input=e.target;
    if(input instanceof HTMLInputElement&&input.selectionStart!=null&&input.selectionStart!==input.selectionEnd)return;
    if(!e.clipboardData)return;
    e.preventDefault();
    try{e.clipboardData.setData("text/plain",surfaceRangeTsv());}
    catch{copyWorkbenchText(surfaceRangeTsv(),"复制选区");}
  });
  $("rows").onpaste = pasteSurfaces;
  $("rows").onkeydown=navigateSurfaceTable;
  $("sheetTabs").onclick = e => {
    if (e.target.dataset.sheet) switchSheet(e.target.dataset.sheet);
  };
  $("setVariable").onclick = () => variableDialog(selected);
  $("append").onclick = () => {selected = $("rows").rows.length-1; $("add").click();};
}
function variableDialog(index) {
  guard(() => {
    const l = read();
    const plan = JSON.parse(savedPlans.get("optimize") || '{"variables":[]}');
    const s = l.surfaces[index], key = ["radius","gap","clear"].find(k=>s[k]!=null && !ruleFor(l,index+1,k));
    if(!key) throw Error("半径、厚度和口径均不可独立调整，请在变量表选择其他参数。");
    if (!plan.variables.some(v => v.surface === index+1 && v.parameter === key)) {
      const value = s[key], span = Math.abs(value)*0.2;
      plan.variables.push({surface:index+1,parameter:key,lower:value-span,upper:value+span});
    }
    openPlan("optimize","optimize",plan,true);
  });
}
function variableLabels() {
  const raw = savedPlans.get("optimize");
  let vars;
  try {
    const plan=raw?JSON.parse(raw):null;
    vars=plan?.variables??[];
    $("lockLabel").hidden=$("mode").value==="design" || !hasDesignVariables(plan);
  } catch { return; }
  if (!Array.isArray(vars)) return;
  for (const row of $("rows").rows) {
    const names = vars.filter(v => typeof v?.parameter === "string" && v.surface === row.sectionRowIndex+1).map(v =>
      ({radius:"R",gap:"T",conic:"K",clear:"D"}[v.parameter] ?? v.parameter.toUpperCase()));
    row.querySelector(".variable").textContent = names.join(" ") || "＋";
    for(const input of row.querySelectorAll("[data-param]:not(.solved)")){
      const v=vars.find(x=>x?.surface===row.sectionRowIndex+1 && x.parameter===input.dataset.param);
      input.classList.toggle("variableCell",!!v);
      if(input.dataset.param!=="stop") input.title=v?(v.lower==null?"优化变量 · 待填上下限":"优化变量 ["+v.lower+", "+v.upper+"]")+" · 右键编辑":"右键设置参数状态";
    }
  }
}
function edgeRows() {
  for (const [id,title,dist] of [["objectRow","物面",$("objectDistance").value || "∞"],["imageRow","像面","—"]]) {
    const block = $(id);
    block.replaceChildren();
    const tr = block.insertRow();
    for (const val of [id === "objectRow" ? 0 : $("rows").rows.length+1,title,"","∞",dist,"空气","—","—","—","—","—","—",...asphericKeys.map(()=>"")])
      tr.insertCell().textContent = val;
  }
}
function switchSheet(tab) {
  if(tab!=="surfaces")clearSurfaceRange();
  if (tab === "merit") return guard(() => openPlan("optimize","merit"));
  for (const el of $("sheetTabs").querySelectorAll("button")) el.classList.toggle("active",el.dataset.sheet === tab);
  $("surfaceGrid").hidden = tab !== "surfaces";
  const panel = $("sheetBody");
  panel.hidden = tab === "surfaces";
  panel.replaceChildren();
  if (panel.hidden) return;
  if (tab === "summary") {
    const table = document.createElement("table");
    panel.append(table);
    const add = values => {
      const row = table.insertRow();
      for (const v of values) row.insertCell().textContent = v;
    };
    add(["工程",$("name").value,"面数",$("rows").rows.length]);
    add(["孔径",$("apertureType").selectedOptions[0].text,"设定值",$("epd").value || "浮动"]);
    if($("apertureType").value==="objectCone")add(["光锥采样",$("coneSampling").selectedOptions[0].text,"积分权重","立体角"]);
    if(!$("workingFnoLabel").hidden)add(["F/# 参考波长",$("workingFnoLine").selectedOptions[0]?.text??"—",
      "F/# 方向",$("fnoAxisLabel").hidden?"旋转对称":$("fnoAxis").selectedOptions[0].text]);
    add(["视场 °",$("fields").value,"波长 nm",$("waves").value]);
    add(["瞄准",$("aiming").selectedOptions[0].text,"物距 mm",$("objectDistance").value || "∞"]);
    if (!lines.length) panel.append("点击追迹计算有效焦距、后焦距与实际入瞳。");
    else if(lines.some(row=>row.paraxial_axes)){
      add(["波长 nm","方向","有效焦距 mm","后焦距 mm","当前物距近轴像距 mm","入瞳直径 mm","入瞳位置 mm","像方 F/#","近轴工作 F/#"]);
      for(const row of lines){
        if(!row.paraxial_axes){add([row.wavelength_nm,row.paraxial_note]);continue;}
        for(const [key,label] of [["x","XZ"],["y","YZ"]]){
          const axis=row.paraxial_axes[key];
          add([row.wavelength_nm,label,axis.afocal?"无焦或近无焦":fmt(axis.efl_mm,6),fmt(axis.bfl_mm,6),fmt(axis.image_distance_mm,6),
            fmt(axis.epd_mm,6),fmt(axis.epl_mm,6),fmt(axis.image_fno,6),fmt(axis.paraxial_working_fno,6)]);
        }
      }
    }else {
      add(["波长 nm","有效焦距 mm","后焦距 mm","入瞳直径 mm"]);
      for (const row of lines) add([row.wavelength_nm,fmt(row.efl_mm,6),fmt(row.bfl_mm,6),fmt(row.epd_mm,6)]);
    }
    return;
  }
  const field = tab === "fields", axis = $(tab), weights = $(field ? "fieldWeights":"waveWeights");
  const split = el => el.value.split(/[,，]/).map(v=>v.trim());
  const add = document.createElement("button");
  if (field) {
    const ftype = $("fieldType")?.value || "angle";
    const unit = fieldUnit(ftype);
    const typeSel = document.createElement("select");
    const convSel = document.createElement("select");
    for (const [k, meta] of Object.entries(FIELD_TYPE_META)) {
      typeSel.add(new Option(meta.label + " (" + meta.unit + ")", k));
      convSel.add(new Option(meta.label + " (" + meta.unit + ")", k));
    }
    typeSel.value = ftype;
    convSel.value = ftype === "angle" ? "paraxial_image_height" : "angle";
    typeSel.onchange = () => {
      $("fieldType").value = typeSel.value;
      $("fieldType").onchange();
    };
    const convBtn = control("换算到目标类型", () => guard(async () => {
      const current = read();
      const target_type = convSel.value;
      if (target_type === current.field_type) return status("当前已是该视场类型。");
      remember(current);
      const res = await request("tool/convert_fields", {
        lens: current,
        args: { target_type, line: +$("line").value || 0 },
      });
      $("fieldType").value = res.target_type;
      $("fieldReferenceLine").value = res.line;
      $("fields").value = res.fields.join(",");
      $("fieldsX").value = res.fields_x ? res.fields_x.join(",") : "";
      syncFieldTypeLabels();
      resetResults();
      refreshSolves();
      switchSheet("fields");
      const resNote = res.max_residual_mm > 0 ? " · 最大残差 " + res.max_residual_mm.toExponential(2) + " mm" : "";
      status("已按 " + res.wavelength_nm + " nm 换算为" + (FIELD_TYPE_META[res.target_type]?.label || res.target_type) + resNote);
    }));
    const toolsBar = bar(reportElement("label", "视场类型 "), typeSel, reportElement("label", "换算目标 "), convSel, convBtn);
    const table = document.createElement("table");
    table.innerHTML = "<thead><tr><th>#</th><th>X (" + unit + ")</th><th>Y (" + unit + ")</th><th>权重</th><th></th></tr></thead>";
    const body = table.createTBody();
    function syncFields() {
      future=[]; $("redo").disabled=true;
      const data = Array.from(body.rows, row => [...row.querySelectorAll("input")].map(i => i.value));
      const xs = data.map(v => v[0] === "" ? "0" : v[0]);
      $("fieldsX").value = xs.some(v => Number(v) !== 0) ? xs.join(",") : "";
      axis.value = data.map(v => v[1]).join(",");
      weights.value = data.map(v => v[2]).join(",");
      resetResults();
      refreshSolves();
    }
    function appendField(vx, vy, w) {
      const row = body.insertRow();
      row.insertCell().textContent = body.rows.length;
      for (const [label, value] of [["X 视场", vx], ["Y 视场", vy], ["权重", w]]) {
        const input = document.createElement("input");
        input.type="number"; input.step="any"; input.value=value;
        input.setAttribute("aria-label", label + body.rows.length);
        input.oninput = syncFields;
        row.insertCell().append(input);
      }
      const del = document.createElement("button");
      del.textContent="删除";
      del.onclick=() => {
        if (body.rows.length === 1) return;
        try {remember(read());} catch {}
        row.remove(); syncFields(); switchSheet(tab);
      };
      row.insertCell().append(del);
    }
    const xs = $("fieldsX").value.trim() ? split($("fieldsX")) : [];
    const ws = split(weights);
    split(axis).forEach((vy, i) => appendField(xs[i] ?? "0", vy, ws[i] || "1"));
    add.textContent = "＋ 添加视场";
    add.onclick = () => {
      if (body.rows.length >= 20) return;
      try {remember(read());} catch(e) {status(e.message,true); return;}
      appendField("0", "", "1"); syncFields();
      body.lastElementChild.querySelectorAll("input")[1].focus();
    };
    panel.append(toolsBar, table, add);
    return;
  }
  const table = document.createElement("table");
  table.innerHTML = "<thead><tr><th>#</th><th>波长 nm</th><th>权重</th><th></th></tr></thead>";
  const body = table.createTBody();
  function sync() {
    future=[]; $("redo").disabled=true;
    const data = Array.from(body.rows,row => [...row.querySelectorAll("input")].map(i => i.value));
    axis.value = data.map(v => v[0]).join(",");
    weights.value = data.map(v => v[1]).join(",");
    resetResults();
    refreshSolves();
  }
  function append(v,w) {
    const row = body.insertRow();
    row.insertCell().textContent = body.rows.length;
    for (const [label,value] of [["波长",v],["权重",w]]) {
      const input = document.createElement("input");
      input.type="number"; input.step="any"; input.value=value;
      input.setAttribute("aria-label",label+body.rows.length);
      input.oninput=sync;
      row.insertCell().append(input);
    }
    const del = document.createElement("button");
    del.textContent="删除";
    del.onclick=() => {
      if (body.rows.length === 1) return;
      try {remember(read());} catch { /* 可删除未填完的行 */ }
      row.remove(); sync(); switchSheet(tab);
    };
    row.insertCell().append(del);
  }
  const ws=split(weights);
  split(axis).forEach((v,i)=>append(v,ws[i] || "1"));
  add.textContent = "＋ 添加波长";
  add.onclick = () => {
    if (body.rows.length >= 12) return;
    try {remember(read());} catch(e) {status(e.message,true); return;}
    append("",1); sync();
    body.lastElementChild.querySelector("input").focus();
  };
  panel.append(table,add);
}

// 同一次表格粘贴形成一个撤销步骤。光阑和膜层由各自的控件管理。
function pasteSurfaces(event) {
  const key=event.target.dataset.param;
  if (!key || key==="stop") return;
  const input=event.clipboardData.getData("text/plain").replace(/\r/g,"").replace(/\n+$/,"");
  if (!/[\t\n]/.test(input)) return;
  event.preventDefault();
  const group=keys.includes(key) ? keys : asphericKeys;
  const columns=group.slice(group.indexOf(key));
  const cells=input.split("\n").map(line=>line.split("\t"));
  const start=event.target.closest("tr").sectionRowIndex;
  guard(async()=>{
    if (cells.some(row=>row.length>columns.length)) throw Error("请分别粘贴半径到圆锥系数列，或 A3 到 A10 列。");
    const original=read(), data=structuredClone(original);
    cells.forEach((row,i)=>{
      if (!data.surfaces[start+i]) data.surfaces.push({radius:null,gap:1,n:1,clear:5});
      const surface=data.surfaces[start+i];
      row.forEach((raw,j)=>{
        const field=columns[j], value=raw.trim();
        if(ruleFor(data,start+i+1,field)) throw Error("粘贴区域包含受控参数 S"+(start+i+1)+"."+field+"，请先解除求解。");
        if (field==="radius" && ["","∞","inf","infinity"].includes(value.toLowerCase())) surface.radius=null;
        else if (field==="mech" && ["","—","-","自动","auto"].includes(value.toLowerCase())) surface.mech=null;
        else if (field==="n" && value.includes(":")) surface.n=value;
        else if (field==="n" && /[,，]/.test(value)) surface.n=list(value);
        else {
          if (!value || !Number.isFinite(Number(value))) throw Error("第 "+(start+i+1)+" 面的 "+field+" 需要数值。");
          surface[field]=Number(value);
        }
      });
    });
    if(data.surfaces.length>original.surfaces.length){
      const order=data.surfaces.map((_,i)=>i<original.surfaces.length?i+1:0);
      const edit=await prepareSurfaceEdit(original,order,data.surfaces);
      applySurfaceEdit(original,edit,start,"已粘贴 "+cells.length+" 个面的数据。");
      return;
    }
    const parsed=await request("validate",data);
    remember(original);
    lens=parsed;
    selected=start;
    resetResults(); editor(); updateMode();
    status("已粘贴 "+cells.length+" 个面的数据");
  });
}

// 只带入来源镜头的已求解面数据。当前工程继续控制光阑、工况和优化方案。
async function insertLensDialog() {
  const original=read(), panel=info("插入镜头");
  panel.classList.add("candidateStudy");
  const error=reportElement("p","正在读取当前镜头…");
  error.setAttribute("role","status");
  panel.append(error);
  const checkLens=(model,label)=>{
    if(!isLensCoaxial(model)||model.surfaces.some(isMirrorSurface))
      throw Error(label+"含反射、偏心或倾斜面。插入复算目前支持同轴纯透射镜头。");
  };
  let host;
  try{
    checkLens(original,"当前镜头");
    host=await request("validate",original);
  }catch(e){error.textContent=e.message;return;}
  if(!error.isConnected||!$("workspaceInfo").open)return;
  const source=document.createElement("select"), files=document.createElement("input");
  files.type="file";files.multiple=true;files.accept=".json,.zmx,.agf,.dat";
  files.setAttribute("aria-label","镜头、工程 JSON 或 ZMX 及材料和膜系附件");
  source.setAttribute("aria-label","镜头来源");
  source.add(new Option("从文件读取",""));
  candidateArchive.forEach((c,i)=>source.add(new Option("收藏 · "+c.name,i)));
  source.hidden=!candidateArchive.length;
  const position=document.createElement("select"), gap=document.createElement("input");
  position.setAttribute("aria-label","插入位置");
  gap.type="number";gap.step="any";gap.setAttribute("aria-label","插入镜头末面后的空气间隔 mm");
  const count=host.surfaces.length;
  for(let i=0;i<=count;i++){
    const air=!i||isAirMedium(host.surfaces[i-1].n);
    const label=i===count?"像面前":"S"+(i+1)+" 前";
    const opt=new Option(label+(air?"":"（玻璃内，请另选）"),i);
    opt.disabled=!air;
    position.add(opt);
  }
  position.selectedIndex=selected;
  const details=document.createElement("div"), result=document.createElement("div");
  const load=control("读取镜头",()=>perform(loadSource));
  const preview=control("复算并对照",()=>perform(compare));
  preview.className="primary";
  const settings=bar("插入位置",position,"末面后空气间隔 mm",gap,preview);
  const spacing=reportElement("p","");
  const inputs=document.createElement("div");
  inputs.append(bar(source,files,load),details,settings,spacing);
  panel.replaceChildren(reportElement("p","选择镜头或工程 JSON，也可同时选择一份 ZMX 和配套 AGF、DAT。仅插入已求解的面，保留当前物距、光阑、孔径、波长、视场和环境。"),
    reportElement("p","当前镜头 · "+host.name+"　波长 "+host.wavelengths.join(" / ")+" nm　半视场 "+host.fields.join(" / ")+"°"+
      (host.aperture_type==="objectCone"?"　物方半锥角 "+host.aperture_value+"° · "+coneSamplingLabel(host.cone_sampling):"")),
    inputs,error,result);
  let donor,before;
  function resetSource(){
    donor=null;settings.hidden=true;files.hidden=source.value!=="";
    details.replaceChildren();result.replaceChildren();error.textContent=spacing.textContent="";
  }
  files.onchange=source.onchange=resetSource;
  position.onchange=gap.oninput=()=>{
    result.replaceChildren();error.textContent="";
    const at=+position.value;
    preview.disabled=position.selectedOptions[0].disabled;
    spacing.textContent=preview.disabled?"所选面前方是玻璃，请选择空气间隔。":
      at?"原 S"+at+" 到插入首面的初始间隔为 "+host.surfaces[at-1].gap+" mm。已有求解会按新面序重新计算。":
      "物距从插入镜头的首面起算。";
  };
  resetSource();
  function perform(action){
    guard(async()=>{
      inputs.inert=true;
      result.replaceChildren();
      error.className="";
      try{await action();error.textContent="";}
      catch(e){error.className="error";error.textContent=e.message;}
      finally{inputs.inert=false;}
    });
  }
  async function loadSource(){
    resetSource();
    error.textContent="正在校验来源镜头…";
    let model,conversion;
    if(source.value!=="") model=candidateArchive[+source.value].lens;
    else{
      const selectedFiles=[...files.files];
      if(!selectedFiles.length)throw Error("请先选择来源镜头。");
      if(selectedFiles.length===1&&/\.json$/i.test(selectedFiles[0].name)){
        const data=JSON.parse(await selectedFiles[0].text());
        model=data.lens??data;
      }else{
        const {design,attached}=zmxSelection(selectedFiles);
        conversion=await readZmxFiles(design,attached);
        model=conversion.candidate;
      }
    }
    donor=await request("validate",model);
    checkLens(donor,"来源镜头");
    if(JSON.stringify(host.wavelengths)!==JSON.stringify(donor.wavelengths)){
      const at=donor.surfaces.findIndex(s=>Array.isArray(s.n));
      if(at>=0)throw Error("来源 S"+(at+1)+" 用逐色折射率，请统一两支镜头的波长和顺序，或改用目录玻璃。");
    }
    details.append(reportElement("p",donor.name+" · "+donor.surfaces.length+" 面，原光阑 S"+
      (donor.surfaces.findIndex(s=>s.stop)+1)+" 改为普通面。"+donor.solves.length+" 项求解取当前值，忽略来源物距、变量和评价函数。"));
    if(conversion){
      const omitted=conversion.unmapped_lines??conversion.omitted_records??[];
      details.append(reportElement("p",conversion.notes.join(" ")),
        expandable("ZMX 转换明细 · "+omitted.length+" 条未映射记录",()=>JSON.stringify({
          materials:conversion.glass_sources,coatings:conversion.source_coatings,controls:conversion.controls,omitted
        },null,2)));
    }
    gap.value=donor.surfaces.at(-1).gap;
    settings.hidden=false;
    position.onchange();
  }
  async function compare(){
    const at=+position.value, added=donor.surfaces.map(s=>({...s,stop:false}));
    if(!(gap.valueAsNumber>0))throw Error("请输入正的末面后空气间隔，单位 mm。");
    added.at(-1).gap=gap.valueAsNumber;
    const rows=structuredClone(host.surfaces),order=rows.map((_,i)=>i+1);
    rows.splice(at,0,...added);
    order.splice(at,0,...added.map(()=>0));
    error.textContent="正在核对面序、求解和已有方案…";
    const edit=await prepareSurfaceEdit(original,order,rows);
    const originalLimits=handLimits(), limits=edit.plans.optimize?.limits??{};
    if(!before){
      error.textContent="正在复算原镜头…";
      before=await request("tool/merit",{lens:host,args:originalLimits});
      archive({name:"merit",lens:host,args:originalLimits,result:before});
    }
    if(!inputs.isConnected||!$("workspaceInfo").open)return;
    error.textContent="正在复算插入后的全部结构和视场…";
    const after=await request("tool/merit",{lens:edit.design,args:limits});
    if(!inputs.isConnected||!$("workspaceInfo").open)return;
    archive({name:"merit",lens:edit.design,args:limits,result:after});
    const range="S"+(at+1)+"–S"+(at+added.length);
    const apply=control(after.violations.length?"保留超限结果并插入":"插入 "+range,()=>guard(()=>{
      $("workspaceInfo").close();
      applySurfaceEdit(original,edit,at,"已插入 "+donor.name+" · "+range+"。硬约束超限 "+after.violations.length+" 项。");
    }));
    apply.className="primary";
    result.append(bar(apply,"来源 S1–S"+added.length+" → "+range+"　原光阑 → S"+
      (edit.design.surfaces.findIndex(s=>s.stop)+1)+"　"+after.rings+" 环复核，未优化"),
      meritComparison(before,after,"插入前","插入后"));
    for(const violation of after.violations)result.append(reportElement("p",violation));
    const mapping=document.createElement("details");
    mapping.append(reportElement("summary","查看全部面号、材料和求解后的间隔"));
    opticalTable(mapping,"插入镜头面号对照",["来源","原面","新面","半径 mm","间隔 mm","面后介质","半口径 mm","孔径与遮光区域数","备注"],
      edit.design.surfaces.map((s,i)=>[order[i]?"原镜头":"插入镜头","S"+(order[i]||i-at+1),
        "S"+(i+1),s.radius??"∞",s.gap,s.n,s.clear,s.apertures.length,s.stop?"光阑":s.comment]));
    result.append(mapping);
    studyCurves(result,[{label:"插入前",report:before},{label:"插入后",report:after}]);
  }
}

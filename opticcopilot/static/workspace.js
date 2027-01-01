"use strict";

const viewport = {x: 0, y: 0, zoom: 1};
const hiddenFields = new Set();
let records = [];

// 测量使用引擎提供的离散 Z/Y 样点，不从屏幕像素估计物理点。
const layoutMeasurement={active:false,line:null,start:null,items:[]};
function layoutMeasurementLine() {
  const line=lines[Number($("line").value)]??null;
  if(line!==layoutMeasurement.line){
    Object.assign(layoutMeasurement,{line,start:null,items:[]});
  }
  return line;
}
function layoutPointAt(event) {
  const line=layoutMeasurementLine(), svg=$("layout");
  const matrix=svg.getScreenCTM();
  if(!line||!matrix||!Number.isFinite(viewport.sc))return null;
  let nearest=null, distance=13;
  function inspect(p,label){
    const [z,y]=p;
    if(!Number.isFinite(z)||!Number.isFinite(y))return;
    const screen=new DOMPoint(viewport.originZ+z*viewport.sc,viewport.originY-y*viewport.sc).matrixTransform(matrix);
    const d=Math.hypot(screen.x-event.clientX,screen.y-event.clientY);
    if(d<distance){nearest={z,y,label};distance=d;}
  }
  line.profiles_mm.forEach((points,i)=>points.forEach((point,j)=>inspect(point,"S"+(i+1)+" · 曲面样点 "+(j+1))));
  line.fields.forEach((field,i)=>{
    if(hiddenFields.has(i))return;
    field.paths.forEach((path,j)=>path.forEach((point,k)=>inspect(point,
      "F"+(i+1)+" "+field.field_deg+"° · 光线记录 "+(j+1)+" · 点 "+(k+1)+(k===0?"（显示起点）":""))));
  });
  return nearest;
}
function updateLayoutMeasurementList() {
  const state=layoutMeasurement, panel=$("layoutMeasurementRows");
  $("measureLayout").setAttribute("aria-pressed",state.active);
  $("measureLayout").textContent=state.active?"退出测量":"尺寸测量";
  $("measurePrompt").textContent=!state.active?"":state.start?
    "起点："+state.start.label+"（Z "+fmt(state.start.z,5)+"，Y "+fmt(state.start.y,5)+" mm），请选择终点。":
    "请选择曲面或可见光线的实际记录点。";
  $("layoutMeasurementSummary").textContent="尺寸记录（"+state.items.length+" 项）";
  panel.replaceChildren();
  state.items.forEach(({a,b},i)=>{
    const dz=b.z-a.z,dy=b.y-a.y;
    const row=document.createElement("div");
    row.textContent="尺寸 "+(i+1)+" · "+a.label+" [Z "+fmt(a.z,5)+", Y "+fmt(a.y,5)+"] → "+
      b.label+" [Z "+fmt(b.z,5)+", Y "+fmt(b.y,5)+"]；ΔZ "+fmt(dz,5)+"，ΔY "+fmt(dy,5)+
      "，平面距离 "+fmt(Math.hypot(dz,dy),5)+" mm";
    row.append(control("删除",()=>{state.items.splice(i,1);drawLayoutMeasurements();}));
    panel.append(row);
  });
}
function drawLayoutMeasurements(refreshList=true) {
  const line=layoutMeasurementLine(),svg=$("layout"),state=layoutMeasurement;
  svg.querySelector("#layoutDimensions")?.remove();
  if(!line){if(refreshList)updateLayoutMeasurementList();return;}
  const ns="http://www.w3.org/2000/svg", group=document.createElementNS(ns,"g");
  group.id="layoutDimensions";group.setAttribute("pointer-events","none");
  const zoom=viewport.zoom||1;
  function add(tag,attrs,text){
    const node=document.createElementNS(ns,tag);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
    if(text!=null)node.textContent=text;
    group.append(node);
  }
  const point=({z,y})=>[viewport.originZ+z*viewport.sc,viewport.originY-y*viewport.sc];
  const mark=p=>{const [cx,cy]=point(p);add("circle",{cx,cy,r:3/zoom,fill:"#fff",stroke:"#b8580a","stroke-width":1.6,"vector-effect":"non-scaling-stroke"});};
  state.items.forEach(({a,b},i)=>{
    const [x1,y1]=point(a),[x2,y2]=point(b);
    add("line",{x1,y1,x2,y2,stroke:"#b8580a","stroke-width":1.6,"stroke-dasharray":"4 3","vector-effect":"non-scaling-stroke"});
    mark(a);mark(b);
    add("text",{x:(x1+x2)/2,y:(y1+y2)/2-7/zoom,fill:"#813d08","font-size":10/zoom,"text-anchor":"middle",
      stroke:"#fbfdfe","stroke-width":2/zoom,"paint-order":"stroke"},
      (i+1)+" · "+fmt(Math.hypot(b.z-a.z,b.y-a.y),4)+" mm");
  });
  if(state.start)mark(state.start);
  svg.append(group);if(refreshList)updateLayoutMeasurementList();
}
function measureLayoutPoint(event) {
  const p=layoutPointAt(event),state=layoutMeasurement;
  if(!p){$("measurePrompt").textContent="附近没有实际记录点；可放大后选择。";return;}
  if(!state.start)state.start=p;
  else{
    if(p.z===state.start.z&&p.y===state.start.y){$("measurePrompt").textContent="不能选择相同坐标作为两个端点。";return;}
    state.items.push({a:state.start,b:p});state.start=null;
    $("layoutMeasurementDetails").open=true;
  }
  drawLayoutMeasurements();
}

function showSide(open) {
  if (open) openWindow("assistant",chatModes.includes($("mode").value) ? "澄光 · 设计助手" : "计算工具");
  else closeWindow($("assistant"));
}

function resetViewport() {
  Object.assign(viewport, {x:0, y:0, zoom:1});
  $("layout").setAttribute("viewBox", "0 0 720 340");
  $("position").textContent = "Z / Y · mm";
  drawLayoutMeasurements();
  if(!lines.length)resetSpaceRayInspection();
}

function setupViewport() {
  const svg = $("layout"), v = viewport;
  const point = e => new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  const apply = () => {
    svg.setAttribute("viewBox", [v.x, v.y, 720/v.zoom, 340/v.zoom].join(" "));
    drawLayoutMeasurements(false);
  };
  $("measureLayout").onclick=()=>{
    if(!layoutMeasurementLine()){status("请先追迹，当前没有可测量的光路。",true);return;}
    layoutMeasurement.active=!layoutMeasurement.active;layoutMeasurement.start=null;drawLayoutMeasurements();
  };
  $("clearLayoutMeasurements").onclick=()=>{
    Object.assign(layoutMeasurement,{start:null,items:[]});drawLayoutMeasurements();
  };
  let start;
  svg.onwheel = e => {
    e.preventDefault();
    const cursor = point(e);
    const zoom = Math.min(48, Math.max(0.4, v.zoom * Math.exp(-0.0015 * e.deltaY)));
    v.x = cursor.x - (cursor.x-v.x)*v.zoom/zoom;
    v.y = cursor.y - (cursor.y-v.y)*v.zoom/zoom;
    v.zoom = zoom;
    apply();
  };
  svg.onpointerdown = e => {
    if(layoutMeasurement.active){if(e.button===0)measureLayoutPoint(e);return;}
    if (e.target.hasAttribute("data-surface")) {
      selected = +e.target.dataset.surface;
      highlight();
      $("rows").rows[selected].scrollIntoView({block:"nearest"});
      return;
    }
    start = point(e);
    svg.setPointerCapture(e.pointerId);
  };
  svg.onpointermove = e => {
    if (!lines.length) return;
    const p = point(e);
    if (svg.hasPointerCapture(e.pointerId)) {
      v.x += start.x-p.x;
      v.y += start.y-p.y;
      apply();
    }
    $("position").textContent = "Z " + fmt((p.x-v.originZ)/v.sc) +
      "　Y " + fmt((v.originY-p.y)/v.sc) + " mm";
  };
  svg.ondblclick = resetViewport;
  $("fit").onclick = () => {
    resetViewport();
    if (!$("space").hidden) $("space").ondblclick();
  };
}

function infoDialogTone(title) {
  const t = String(title || "");
  if (/设置|快捷键|备份/.test(t)) return "settings";
  if (/澄光|终端|记忆|断点|外部工具|MCP/.test(t)) return "agent";
  if (/优化|公差|变量|向导|轨迹|非球面|多方案|候选|变焦/.test(t)) return "optim";
  if (/玻璃|材料|面型|口径|求解|拾取/.test(t)) return "material";
  if (/ZMX|ZOS|Zemax|LDE|存档/.test(t)) return "zemax";
  if (/分析|诊断|波前|Zernike|点列|入瞳|光锥|视场|快照|报告|对照|预设/.test(t)) return "analysis";
  return "project";
}

function info(title) {
  const dlg = $("workspaceInfo");
  dlg.dataset.tone = infoDialogTone(title);
  $("infoTitle").textContent = title;
  $("infoContent").className="panel";
  $("infoContent").replaceChildren();
  if (!dlg.open) dlg.showModal();
  return $("infoContent");
}

async function copyWorkbenchText(value, label="复制文本") {
  try {
    await navigator.clipboard.writeText(String(value));
    status(label+"成功");
  } catch {
    const dialog=$("workspaceInfo");
    const panel=dialog.open?$("infoContent"):info(label);
    const box=document.createElement("textarea");
    box.readOnly=true;
    box.rows=6;
    box.style.width="100%";
    box.setAttribute("aria-label",label+"（手动复制）");
    box.value=String(value);
    panel.append("剪贴板不可用，请手动复制以下文本。",box);
    box.focus();box.select();
  }
}
const hiddenInputKeys=new Set(["apikey","accesstoken","refreshtoken","token","authorization","password","secret","clientsecret","accesskey","privatekey","credentials","credential","headers","modelkey","xmodelkey","xapikey","apisecret","secretkey"]);
function historyToolArgs(args) {
  return JSON.stringify(args,(key,value)=>{
    if(key==="attachments"&&value?.[0]?.images)return value.map(fileSummary);
    return hiddenInputKeys.has(key.toLowerCase().replace(/[-_]/g,""))?"[已隐藏]":value;
  },2);
}
function historyFieldLabels(lens){
  return Array.isArray(lens?.fields)?lens.fields.map((_,i)=>systemFieldLabel(lens,i)).join(" / "):"未记录";
}
function showHistoricalInput(item,time) {
  const panel=info("历史输入 · "+item.name+" · "+time);
  const lens=item.lens, args=item.args;
  const values=v=>Array.isArray(v)?v.join(" / "):v==null?"未记录":String(v);
  const sampling=["rings","grid","sampling","distribution","points","section_points","frequency","frequency_samples","steps","map_size"].flatMap(k=>
    args&&typeof args==="object"&&args[k]!=null?[k+" = "+values(args[k])]:[]);
  panel.append(control("返回记录",showRecords),"只读查看，不替换当前镜头或触发计算。");
  analysisTable(["输入条件","历史记录"],[
    ["镜头名称",lens?.name??"独立任务 / 未记录"],
    ["工具",item.name],["波长 nm",values(lens?.wavelengths)],
    ["视场",historyFieldLabels(lens)],["采样",sampling.join("；")||"未记录"],
  ],panel);
  if(args!=null){
    const text=historyToolArgs(args),pre=document.createElement("pre");
    pre.textContent=text;
    panel.append(control("复制工具参数 JSON",()=>copyWorkbenchText(text,"复制工具参数")),pre);
  }else panel.append("未记录工具参数。");
}
// 仅重放服务端注册的数值工具，不重放对话、原生文件导入或旧记录里的模型设置。
async function rerunHistoricalCalculation(item,time) {
  const body={lens:item.lens==null?null:structuredClone(item.lens),args:structuredClone(item.args)};
  if(item.engine)body.engine=item.engine;
  if(item.engine_options)body.engine_options=structuredClone(item.engine_options);
  const replay={time,name:item.name,lens_name:item.lens?.name??null};
  const background=["analyze","aberrations","diffraction","wavefront","field_survey","footprint","single_ray","polarization_ray","polarization_pupil_map","polarization_transmission","image_simulation","fiber_coupling","element_drawing","sag_table","export_dxf","merit_wizard","diagnose","reverse_elements","candidate_study","asphere_study","optimize","tolerance","scan","zoom_sweep","sensitivity","inverse_sensitivity","merit","tolerance_replay","spot_matrix","standard_spot","through_focus","zernike","full_field","wave_optics","substitute","split_element","merge_element","insert_element","edit_surface_ops","engineering","professional_report","version_compare"].includes(item.name);
  if(!background&&anyPendingJobs())throw Error("此工具为同步计算，请先等待后台队列结束。");
  $("workspaceInfo").close();
  status("正在按历史输入重新计算 · "+item.name);
  if(background)return queueCalculation(item.name,body,null,replay);
  const result=await request("tool/"+item.name,body);
  archive({name:item.name,...body,result,replay_of:replay});
  status("历史计算完成；当前镜头和候选未改变。");
  showRecords();
}
// 离线导入记录与正常会话记录分开，不能触发复算或采用候选。
let offlineCalculationRecords=[];
async function readCalculationFile(file) {
  const data=JSON.parse(await file.text());
  const rows=data?.format==="opticcopilot.calculations/1"?data.records:[{time:null,item:data}];
  if(!Array.isArray(rows)||!rows.length)throw Error("文件没有计算记录。");
  return rows.map((row,i)=>{
    if(!row||!validArchivedCalculation(row.item)||(row.time!=null&&typeof row.time!=="string")||
      (row.imported_from!=null&&typeof row.imported_from!=="string"))
      throw Error("第 "+(i+1)+" 项不是工作台导出的计算记录。");
    return {item:row.item,time:row.time??null,source:file.name,imported_from:row.imported_from??file.name};
  });
}
function archivedResultBrowser(item,target) {
  const section=document.createElement("section"), roots=document.createElement("select");
  const navigation=document.createElement("div"), content=document.createElement("div");
  const sections={result:item.result,args:item.args,lens:item.lens,record:item};
  for(const [key,title] of [["result","原始结果"],["args","原始参数"],["lens","原始镜头"],["record","完整记录"]])
    if(sections[key]!==undefined)roots.add(new Option(title,key));
  let path=[],page=0;
  const pageSize=100;
  const go=key=>{path.push(key);page=0;draw();};
  function draw(){
    let value=sections[roots.value];
    for(const part of path)value=value[part];
    const breadcrumb=document.createElement("output");
    breadcrumb.textContent=roots.selectedOptions[0].text+path.map(key=>" / "+key).join("");
    const back=control("上一级",()=>{path.pop();page=0;draw();});back.disabled=!path.length;
    navigation.replaceChildren(bar(back,breadcrumb,
      control("复制当前 JSON",()=>copyWorkbenchText(JSON.stringify(value,null,2),"复制原始数据")),
      control("导出当前 JSON",()=>download(value,"离线-"+item.name+"-"+roots.value))));
    content.replaceChildren();
    if(value===null||typeof value!=="object"){
      const pre=document.createElement("pre");pre.style.whiteSpace="pre-wrap";pre.style.wordBreak="break-word";
      pre.textContent=typeof value==="string"?value:JSON.stringify(value);
      content.append(pre);return;
    }
    const entries=Object.keys(value),start=page*pageSize;
    const prev=control("上一页",()=>{page--;draw();}), next=control("下一页",()=>{page++;draw();});
    prev.disabled=page===0;next.disabled=start+pageSize>=entries.length;
    content.append(bar(prev,next,entries.length?String(start+1)+"—"+Math.min(start+pageSize,entries.length)+" / "+entries.length:"空数据"));
    const table=document.createElement("table"), header=table.createTHead().insertRow();
    for(const label of ["字段 / 索引","值","操作"]) {
      const th=document.createElement("th");th.textContent=label;header.append(th);
    }
    const body=table.createTBody();
    for(const key of entries.slice(start,start+pageSize)){
      const child=value[key], complex=child!==null&&typeof child==="object";
      const row=body.insertRow();
      row.insertCell().textContent=key;
      const display=complex?(Array.isArray(child)?"数组 · "+child.length+" 项":"对象"):(typeof child==="string"?child:JSON.stringify(child));
      row.insertCell().textContent=display.length>240?display.slice(0,240)+"…":display;
      row.insertCell().append(control(complex?"展开":"查看原值",()=>go(key)));
    }
    content.append(table);
  }
  roots.onchange=()=>{path=[];page=0;draw();};
  section.append(bar("查看",roots),navigation,content);target.append(section);draw();
}
function drawArchivedCalculation(item,target) {
  const data=item.result;
  if(!data||typeof data!=="object")return;
  const graph=document.createElement("div");target.append(graph);
  try{
    // 这些既有绘图入口只读取传入的结果，不读取当前镜头或调用计算工具。
    if(data.engine_comparison){
      graph.append(renderEngineComparison(data.engine_comparison));
      if(data.source==="zemax")return;
    }
    if(item.name==="optimize"&&data.trajectory)
      graph.append(control("回放优化轨迹",()=>optimizationTrajectory(data)));
    else if(data.actions?.some(a=>a.name==="optimize"&&a.result?.trajectory)){
      for(const action of data.actions)if(action.name==="optimize"&&action.result?.trajectory)
        graph.append(trajectoryButton(action));
    }
    else if(item.name==="wave_optics"&&data.maps)drawWaveOptics(graph,data);
    else if(item.name==="zernike"&&data.convention)drawZernike(graph,data);
    else if(item.name==="full_field"&&data.points)drawFullField(graph,data);
    else if(item.name==="wavefront"&&data.sections||["single_ray","polarization_ray"].includes(item.name)&&data.path?.length){
      const panel=document.createElement("div");
      graph.append(panel);
      const view={single_ray:"ray",polarization_ray:"polarization_ray",wavefront:"opd"}[item.name];
      drawDiagnostic(view,data,item.args,{target:panel,lens:item.lens});
    }
    else if(item.name==="standard_spot"&&Array.isArray(data.fields)&&data.fields.length&&Number.isFinite(data.plot_scale_um))
      drawStandardSpot(data,graph);
    else if(item.name==="spot_matrix"&&Number.isFinite(data.extent_um)&&data.extent_um>0&&
      Array.isArray(data.lines)&&data.lines.length&&data.lines.every(line=>Array.isArray(line.fields)&&line.fields.length&&
      line.fields.every(field=>field.error||Array.isArray(field.spots_um))))
      drawSpotMatrix(data,graph);
    else if(item.name==="engineering"&&data.kind==="field_map"&&Number.isFinite(data.extent)&&Number.isInteger(data.size)&&data.size>1&&Array.isArray(data.points))
      drawFieldMap(graph,data);
    else if(item.name==="engineering"&&data.kind==="vignetting"&&Number.isFinite(data.epd_mm)&&data.epd_mm>0&&Array.isArray(data.fields)&&data.fields.length)
      drawPupilBoundary(graph,data);
    else if(item.name==="engineering"&&["cardinal_points","working_fno"].includes(data.kind))
      drawDiagnostic(data.kind,data,item.args,{target:graph,lens:item.lens});
    else if(item.name==="engineering"&&data.kind==="huygens_mtf")
      drawEngineering(data,graph,"惠更斯 MTF");
    else if(item.name==="engineering"&&data.kind==="object_cone")
      drawCone(graph,data);
    else if(item.name==="footprint"&&data.fields)
      surveyPlots("footprint",data,item.args,graph);
    else if(typeof data.png==="string"&&archivedPng("data:image/png;base64,"+data.png))
      renderArchivedGraphs([{label:item.name+" · 记录内原图",legend:[],caption:"",png:"data:image/png;base64,"+data.png}],graph);
    else graph.append("此记录无专用离线图形入口；下方保留原始数据可逐级查看。");
  }catch(error){
    graph.replaceChildren("无法按现有绘图入口显示：",error.message,"。原始结果仍可查看。");
  }
}
function huygensRecordButton(item,label){
  const title="惠更斯 MTF · "+label;
  return control("查看"+title,()=>drawArchivedCalculation(item,info(title)));
}
function showOfflineCalculation(entry) {
  const {item}=entry, panel=info("离线计算记录 · "+item.name);
  panel.append(bar(control("返回离线记录",showOfflineCalculations),
    control("导出原始记录",()=>download(item,item.name))),
    "来源文件："+entry.source+" · 原记录时间 "+(entry.time??"未记录")+
    (entry.imported_from!==entry.source?" · 记录来源 "+entry.imported_from:"")+"。只查看文件内容，不复算、不采用候选。");
  analysisTable(["记录","值"],[["工具",item.name],["原镜头",item.lens?.name??"独立任务 / 未记录"],
    ["谱线 nm",Array.isArray(item.lens?.wavelengths)?item.lens.wavelengths.join(" / "):"未记录"],
    ["视场",historyFieldLabels(item.lens)]],panel);
  drawArchivedCalculation(item,panel);
  const title=document.createElement("h3");title.textContent="原始数据浏览";
  panel.append(title);archivedResultBrowser(item,panel);
}
function showOfflineCalculations() {
  const panel=info("导入与查看离线计算记录"),file=document.createElement("input"),
    message=document.createElement("p"), query=document.createElement("input"), list=document.createElement("div"),count=document.createElement("output");
  file.type="file";file.accept=".json,application/json";file.multiple=true;
  query.type="search";query.placeholder="搜索工具、镜头、文件名";
  message.setAttribute("role","status");
  let revision=0;
  const exportButton=control("导出匹配离线记录",()=>{});
  function draw(){
    const keyword=query.value.trim().toLocaleLowerCase();
    const matches=offlineCalculationRecords.filter(entry=>[entry.item.name,entry.item.lens?.name,entry.time,entry.source,entry.imported_from]
      .some(value=>String(value??"").toLocaleLowerCase().includes(keyword)));
    list.replaceChildren();count.textContent="匹配 "+matches.length+" / "+offlineCalculationRecords.length+" 条";
    exportButton.disabled=!matches.length;
    exportButton.onclick=()=>download({format:"opticcopilot.calculations/1",records:matches.map(({item,time,imported_from})=>({item,time,imported_from}))},"离线计算记录");
    if(!matches.length)list.append("暂无匹配离线记录。");
    for(const entry of matches){
      const row=bar(entry.item.name+" · "+(entry.item.lens?.name??"独立任务")+" · "+entry.source+" · "+(entry.time??"时间未记录"),
        control("离线查看",()=>showOfflineCalculation(entry)),
        control("移除",()=>{offlineCalculationRecords.splice(offlineCalculationRecords.indexOf(entry),1);draw();}));
      list.append(row);
    }
  }
  query.oninput=draw;
  file.onchange=async()=>{
    const current=++revision, sources=[...file.files];
    const imported=[], errors=[];
    message.textContent="正在读取 "+sources.length+" 个文件…";
    for(const source of sources){
      try{imported.push(...await readCalculationFile(source));}
      catch(error){errors.push(source.name+"："+error.message);}
    }
    if(current!==revision||!panel.contains(file))return;
    offlineCalculationRecords.push(...imported);
    message.textContent="已导入 "+imported.length+" 条记录。"+(errors.length?" 未导入："+errors.join("；"):"");
    file.value="";draw();
  };
  panel.append("支持单条或批量 JSON；仅在本次会话离线查看。",file,message,bar(query,count,exportButton),list);
  draw();
}
const recordFilters={tool:"",lens:"",query:""};
function showRecords() {
  const panel = info("本次会话 · 最近 12 次计算");
  const tool=document.createElement("select"), lensName=document.createElement("input"),
    keyword=document.createElement("input"), count=document.createElement("output"),list=document.createElement("div");
  tool.add(new Option("所有工具",""));
  for(const name of [...new Set(records.map(r=>r.item.name))])tool.add(new Option(name,name));
  tool.setAttribute("aria-label","筛选工具");
  tool.value=recordFilters.tool;
  if(!tool.value)recordFilters.tool="";
  lensName.placeholder="镜头名称";lensName.value=recordFilters.lens;
  keyword.placeholder="关键词（工具、参数、说明）";keyword.value=recordFilters.query;
  const lower=v=>String(v??"").toLocaleLowerCase();
  const exportMatching=control("导出匹配记录 JSON",()=>{});
  const replayNote=document.createElement("p");
  replayNote.textContent="读取可重放工具…";
  let replayTools={};
  function draw(){
    recordFilters.tool=tool.value;recordFilters.lens=lensName.value;recordFilters.query=keyword.value;
    const matches=records.filter(({time,item})=>
      (!tool.value||item.name===tool.value)&&lower(item.lens?.name??"独立任务").includes(lower(lensName.value.trim()))&&
      lower([time,item.name,item.lens?.name,historyToolArgs(item.args??{}),item.result?.note,item.result?.error,item.result?.reason].join(" ")).includes(lower(keyword.value.trim())));
    count.textContent="匹配 "+matches.length+" / "+records.length+" 条";
    exportMatching.disabled=!matches.length;
    exportMatching.onclick=()=>download({format:"opticcopilot.calculations/1",
      filters:{...recordFilters},records:matches},"OpticcoPilot-计算记录");
    list.replaceChildren();
    if(!matches.length)list.append(records.length?"没有匹配记录。":"本次会话还没有计算结果。");
    for (const {time, item} of matches) {
      const row = document.createElement("div");
      row.className = "bar";
      const save = document.createElement("button");
      save.textContent = "导出 JSON";
      save.onclick = () => download(item, item.name);
      row.append(time + " · " + item.name + " · " + (item.lens?.name || "独立任务")+
        (item.replay_of?" · 历史复算":""),save);
      const schema=replayTools[item.name];
      if(schema && item.args && typeof item.args==="object" && !Array.isArray(item.args) &&
          (!schema.requires_lens || item.lens))
        row.append(control("按原输入复算",()=>guard(()=>rerunHistoricalCalculation(item,time))));
      if (item.name === "requirements" && item.result?.record)
        row.append(control("审阅需求",()=>openRequirementsReview(item.result.record)));
      if (["merit","optimize","tolerance","tolerance_replay","sensitivity","inverse_sensitivity","scan","zoom_sweep"].includes(item.name))
        row.append(control("查看结果",()=>{
          $("workspaceInfo").close();
          studyResult(item.name,item.result,item);
        }));
      if (item.name==="zos_lde"&&item.args?.report)
        row.append(control("查看 LDE 复算",()=>{
          const panel=info("历史 LDE 复算 · "+time);
          if(item.result.after)ldeEvaluation(panel,item.result);
          for(const text of item.result.blockers)panel.append(reportElement("p",text));
          offerLdeReview(panel,{...item.args.report,state:"mismatch"},item.result.selected);
        }));
      if (["zos_compare","zos_optimize"].includes(item.name)&&item.result?.zip)
        row.append(control("查看 ZOS-API 对照",()=>zosReport(item.result)));
      if (item.name==="professional_report") row.append(control("查看工程报告",()=>reportLayout(item.result)));
      if (item.name==="version_compare") row.append(control("查看同条件复算",()=>versionComparisonPanel(item.result)));
      if (item.name==="merit_wizard"&&item.result?.links)
        row.append(control("查看优化向导",()=>meritWizardPanel(item.result)));
      if (item.name==="diagnose"&&item.result?.worst)
        row.append(control("查看像质诊断",()=>diagnosisPanel(item.result)));
      if(item.result?.kind==="structure_edit")row.append(control("结构复核",()=>structurePanel(item.result,item)));
      if (item.name==="reverse_elements"&&item.result?.reversed_lens)
        row.append(control("镜组翻转复核",()=>reversePanel(item.result)));
      if (item.name==="substitute")
        row.append(control("玻璃逐工况复核",()=>glassTrialPanel({...item,time})));
      if (item.name==="candidate_study")
        row.append(control("查看多方案比较",()=>candidateStudyPanel(item.result)));
      if (item.name==="asphere_study")
        row.append(control("非球面化收益",()=>candidateStudyPanel(item.result)));
      for(const action of item.result?.actions??[]){
        if(action.name==="engineering"&&action.result?.kind==="huygens_mtf")
          row.append(huygensRecordButton(action,"v"+action.input_revision));
        if(action.name==="wave_optics"&&action.result?.maps)
          row.append(control("波前分析 · v"+action.input_revision,()=>drawWaveOptics(info("澄光 · 波前分析"),action.result)));
        if(action.name==="zernike"&&action.result?.convention)
          row.append(control("Zernike · v"+action.input_revision,()=>drawZernike(info("澄光 · Zernike 系数"),action.result)));
        if(action.name==="full_field"&&action.result?.points)
          row.append(control("全视场像差 · v"+action.input_revision,()=>drawFullField(info("澄光 · 全视场像差"),action.result)));
        if(action.name==="optimization_targets"&&action.result?.dimensions?.length)
          row.append(savedDimensions(action));
        if(action.name==="merit_wizard"&&action.result?.links)
          row.append(control("优化向导 · v"+action.input_revision,()=>meritWizardPanel(action.result)));
        if(action.name==="diagnose"&&action.result?.worst)
          row.append(control("像质诊断 · v"+action.input_revision,()=>diagnosisPanel(action.result)));
        if(action.name==="reverse_elements"&&action.result?.reversed_lens)
          row.append(control("镜组翻转复核 · v"+action.input_revision,()=>reversePanel(action.result)));
        if(action.result?.kind==="structure_edit")
          row.append(control("结构复核 · v"+action.input_revision,()=>structurePanel(action.result,null,action)));
        if(action.name==="optimize"&&action.result?.trajectory)
          row.append(trajectoryButton(action));
        if(action.name==="substitute"&&action.result?.samples)
          row.append(control("玻璃逐工况复核 · v"+action.input_revision,()=>glassTrialPanel({...action,time})));
        if(action.name==="candidate_study"&&action.result?.scores)
          row.append(control("多方案比较 · v"+action.input_revision,()=>candidateStudyPanel(action.result)));
        if(action.name==="asphere_study"&&action.result?.scores)
          row.append(control("非球面化收益 · v"+action.input_revision,()=>candidateStudyPanel(action.result)));
      }
      if (item.name==="candidate_comparison" && item.result?.format==="opticcopilot.candidate-comparison/1")
        row.append(control("查看多候选复算",()=>candidateComparisonPanel(item.result)));
      if(item.name==="wave_optics"&&item.result?.maps)row.append(control("查看波前图层",()=>{
        const p=info("历史波前分析 · "+item.lens.name+" · "+time);
        p.append(control("返回记录",showRecords));drawWaveOptics(p,item.result);
      }));
      if(item.name==="full_field")row.append(control("全视场像差",()=>{
        const p=info("全视场像差 · "+item.lens.name+" · "+time);
        p.append(control("返回记录",showRecords));drawFullField(p,item.result);
      }));
      if (["standard_spot","single_ray","polarization_ray","wavefront","zernike"].includes(item.name)){
        const title={standard_spot:"标准点列图",single_ray:"逐面光线",polarization_ray:"逐面偏振",
          wavefront:"波前与 OPD",zernike:"Zernike"}[item.name];
        row.append(control("查看"+title,()=>{
          const p=info("历史"+title+" · "+item.lens.name+" · "+time);
          p.append(control("返回记录",showRecords));
          drawArchivedCalculation(item,p);
        }));
      }
      if (item.name==="spot_matrix") row.append(control("查看点列矩阵",()=>{
        const matrix=info("历史点列矩阵 · "+item.lens.name+" · "+time);
        matrix.append(control("返回记录",showRecords));
        drawSpotMatrix(item.result,matrix);
      }));
      if(item.name==="footprint" && item.result?.fields)row.append(control("查看镜面足迹",()=>{
        const p=info("历史镜面足迹 · "+item.lens.name+" · "+time);
        p.append(control("返回记录",showRecords));
        surveyPlots("footprint",item.result,item.args,p);
      }));
      if(item.name==="engineering"&&(item.result.kind==="huygens_mtf"||item.result.engine_comparison?.native_analysis?.huygens_mtf))
        row.append(huygensRecordButton(item,time));
      if (item.name==="engineering" && ["cardinal_points","working_fno"].includes(item.result.kind)){
        const title=engineeringGroups["光线与场"][item.result.kind];
        row.append(control("查看"+title,()=>{
          const p=info("历史"+title+" · "+item.lens.name+" · "+time);
          p.append(control("返回记录",showRecords),resultHighlights(item.result.kind,item.result));
          drawEngineering(item.result,p);
        }));
      }
      if (item.name==="engineering" && item.result.kind==="vignetting")
        row.append(control("查看有效入瞳",()=>{
          const p=info("历史有效入瞳 · "+item.lens.name+" · "+time);
          p.append(bar(control("返回记录",showRecords),item.result.note));
          drawPupilBoundary(p,item.result);
        }));
      if (item.name==="engineering" && item.result.kind==="object_cone")
        row.append(control("查看物方光锥",()=>{
          const p=info("历史物方光锥 · "+item.lens.name+" · "+time);
          p.append(bar(control("返回记录",showRecords),item.result.note));
          drawCone(p,item.result);
        }));
      if (item.name==="engineering" && item.result.kind==="field_map")
        row.append(control("查看视场图",()=>{
          const map=info("历史视场图 · "+item.lens.name+" · "+time);
          map.append(bar(control("返回记录",showRecords),item.result.note));
          drawFieldMap(map,item.result);
        }));
      if (item.result?.candidate && item.result.improved !== false) {
        const review = document.createElement("button");
        review.textContent = "查看计算候选";
        review.onclick = () => {
          $("workspaceInfo").close();
          guard(() => {
            lens = read();
            setCandidate(item.result.candidate,item.result.candidate_plan,item,time);
            showSide(true);
          });
        };
        row.append(review);
      }
      if(item.lens||item.args!=null)row.append(control("只读查看历史输入",()=>showHistoricalInput(item,time)));
      if (item.lens) {
        const load = document.createElement("button");
        load.textContent = "复核输入镜头数据";
        load.onclick = () => {
          $("workspaceInfo").close();
          guard(() => {
            lens = read();
            setCandidate(item.lens);
            showSide(true);
            status("已将历史输入作为候选，请检查差异。");
          });
        };
        row.append(load);
      }
      list.append(row);
    }
  }
  tool.onchange=lensName.oninput=keyword.oninput=draw;
  panel.append(bar(tool,lensName,keyword,control("清除筛选",()=>{
    tool.value=lensName.value=keyword.value="";draw();
  }),count,exportMatching,control("导入 / 查看离线记录",showOfflineCalculations)),replayNote,list);
  draw();
  request("tools").then(tools=>{
    if(!list.isConnected)return;
    replayTools=tools;
    replayNote.textContent="按原镜头与原参数复算并新增一条记录。";
    draw();
  }).catch(error=>{
    if(list.isConnected)replayNote.textContent="无法读取可复算工具："+error.message;
  });
}

function setupWorkspace() {
  setupViewport();
  $("chooseGlass").onclick = () => guard(chooseGlass);
  $("glassCatalog").onclick = () => guard(openGlassCatalog);
  $("quickSave").onclick = () => $("saveProject").click();
  $("jobDetails").onclick=showJobDetails;
  $("jobPick").onchange=()=>{selectedJobKey=$("jobPick").value;refreshProjectJobs();};
  $("cancelJob").onclick=()=>cancelJobDetail(selectVisibleJob());
  $("jobTrajectory").onclick=()=>liveTrajectory(selectVisibleJob());
  $("closeInfo").onclick = () => $("workspaceInfo").close();
  const splitter = $("split");
  const setWidth = width => {
    const max = Math.max(210, Math.min(520, $("editor").clientWidth - 350));
    const px = Math.max(210, Math.min(width, max));
    document.body.style.setProperty("--editor-width", px + "px");
    splitter.setAttribute("aria-valuenow", Math.round(px));
  };
  splitter.onpointerdown = e => splitter.setPointerCapture(e.pointerId);
  splitter.onpointermove = e => {
    if (splitter.hasPointerCapture(e.pointerId))
      setWidth(e.clientX - $("editor").getBoundingClientRect().left);
  };
  splitter.onkeydown = e => {
    if (!["ArrowLeft","ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    setWidth($("system").offsetWidth + (e.key === "ArrowRight" ? 24 : -24));
  };
  // 在单元格第一次变更前记下整份镜头数据，避免把每个按键都作为撤销步骤。
  let origin;
  const capture = e => {
    if (!e.target.matches("input,select")) return;
    try { origin = read(); } catch { origin = null; }
  };
  for (const container of [$("editor"), $("name")]) {
    container.addEventListener("focusin", capture);
    container.addEventListener("pointerdown", capture);
    container.addEventListener("input", e => {
      if (!origin || ["advanced","frequency","grid","rings","line"].includes(e.target.id)) return;
      remember(origin);
      origin = null;
    }, true);
  }
}

function glassCatalogOptions(select, catalogs) {
  select.replaceChildren(new Option("全部目录",""));
  for (const [title, entries] of [
    ["系统内置玻璃库",catalogs.filter(c=>c.origin==="builtin")],
    ["自定义与外部玻璃目录",catalogs.filter(c=>c.origin!=="builtin")],
  ]) {
    if (!entries.length) continue;
    const group=document.createElement("optgroup");
    group.label=title;
    for (const c of entries) group.append(new Option(
      c.catalog+" · "+c.source+" · "+c.count+" 项",c.id));
    select.append(group);
  }
}

function glassEditIssue(input) {
  if (!input) return "请先在镜头数据编辑器中选中一个面。";
  if (input.readOnly) return "面后介质由拾取控制，请修改源面，或右键编辑拾取规则。";
  if (isMirrorSurface({n:input.value})) return "此面是反射镜。请先在面属性中取消反射面，再选择玻璃。";
}

async function applyGlassToSurface(surfaceIndex, input, code, button) {
  const prior=read(), design=structuredClone(prior);
  design.surfaces[surfaceIndex].n=code;
  // Always validate at the lens wavelengths, even when browsing a different band.
  const validated=await request("validate",design);
  if (!$("workspaceInfo").open || !button.isConnected || !input.isConnected) return;
  remember(prior);
  input.value=code;
  clearTimeout(refreshTimer);
  ++solveRevision;
  updateSolvedCells(validated);
  $("workspaceInfo").close();
  resetResults();
  highlight();
  input.scrollIntoView({block:"nearest",inline:"nearest"});
  status("第 "+(surfaceIndex+1)+" 面已应用 "+code+"，可撤销");
}

function isAirMedium(n) {
  return Array.isArray(n) ? n.every(value=>value===1) : n===1;
}

function chooseGlass() {
  const surfaceIndex=selected, target="第 "+(surfaceIndex+1)+" 面";
  const input=$("rows").rows[surfaceIndex]?.querySelector('[data-param="n"]');
  const issue=glassEditIssue(input);
  if (issue) return info("选择玻璃").append(issue);
  const lens=read(), panel=info("为"+target+"选择玻璃");
  panel.classList.add("glassPicker");
  panel.append($("glassPickerTemplate").content.cloneNode(true));
  const search=$("glassSearch"), catalog=$("glassSource"), results=$("glassOptions");
  const count=$("glassCount"), preview=$("glassPreview"), apply=$("applyGlass");
  const error=$("glassError"), original=input.value.trim();
  const air=isAirMedium(lens.surfaces[surfaceIndex].n);
  $("glassCurrent").textContent=original.includes(":") ? original :
    !original ? "继承" : air ? "空气 (n = 1)" : "n = "+original;
  const review=$("reviewGlass");
  const canReview=supportsAxialAnalysis(lens) && !lens.surfaces.some(isMirrorSurface) &&
    surfaceIndex<lens.surfaces.length-1;
  function reviewAction(code) {
    review.hidden=!canReview || (!code && air);
    review.textContent=code ? "试换此牌号…" : "找相近玻璃…";
    review.title="打开整镜替换复核，保留当前处方";
    review.onclick=()=>guard(()=>replaceGlass({code,catalog:catalog.value,find:!code}));
  }
  apply.textContent="应用到"+target;
  $("cancelGlass").onclick=()=>$("workspaceInfo").close();
  apply.onclick=()=>guard(async()=>{
    const code=results.querySelector("input:checked").value;
    apply.disabled=search.disabled=catalog.disabled=results.inert=true;
    error.textContent="";
    apply.textContent="校验中…";
    try {
      await applyGlassToSurface(surfaceIndex,input,code,apply);
    } catch (e) {
      error.textContent=target+"的介质未更改。"+e.message;
      apply.disabled=search.disabled=catalog.disabled=results.inert=false;
      apply.textContent="应用到"+target;
    }
  });

  function option(row) {
    const label=document.createElement("label"), radio=document.createElement("input");
    radio.type="radio"; radio.name="glassCode"; radio.value=row.code;
    const name=row.code.split(":").at(-1), meta=row.provenance;
    const source=row.code.startsWith("agf:") ?
      ({builtin:"内置 AGF",imported:"已导入 AGF",configured:"外部 AGF"}[meta?.origin] ?? "AGF") : "Optiland";
    const catalogName=meta?.catalog ?? row.code.split(":").at(-2);
    label.title=row.code;
    label.append(radio,reportElement("strong",name),reportElement("span",catalogName+" · "+source),
      reportElement("span",fmt(row.nd,5)),reportElement("span",fmt(row.vd,2)));
    if (!row.indices.every(Number.isFinite)) {
      radio.disabled=true;
      const why=row.errors.find(message=>message.includes("折射率")) || row.errors[0];
      label.append(reportElement("small","当前条件不可用 · "+why));
    } else {
      label.title+=" · 双击应用到"+target;
    }
    radio.onchange=()=>{
      error.textContent="";
      preview.textContent=row.code===original ? "已是当前介质" : "将改为 "+row.code;
      apply.disabled=row.code===original;
      reviewAction(apply.disabled ? "" : row.code);
    };
    radio.onkeydown=e=>{if(e.key==="Enter") apply.click();};
    label.ondblclick=()=>{if(radio.checked) apply.click();};
    return label;
  }

  let timer, revision=0;
  async function load(offset=0) {
    const requestId=++revision;
    count.textContent="正在查询…";
    try {
      const data=await request("tool/glass_catalog",{args:{
        operation:"browse", catalog:catalog.value||null, query:search.value.trim(), offset, limit:30,
        wavelengths:lens.wavelengths, ...lens.environment,
      }});
      if (requestId!==revision) return;
      const end=offset+data.rows.length;
      count.textContent=data.matches ? end+" / "+data.matches+" 项" : "0 项";
      if (!data.matches) results.append(reportElement("p","没有匹配的玻璃，请缩短牌号或切换到全部目录。"));
      results.append(...data.rows.map(option));
      if (end<data.matches) {
        const more=control("加载更多",()=>{more.remove();load(end);});
        results.append(more);
      }
    } catch (e) {
      if (requestId===revision) count.textContent=e.message;
    }
  }
  function refresh(delay=0) {
    clearTimeout(timer);
    ++revision;
    results.replaceChildren();
    error.textContent="";
    preview.textContent="请选择一行玻璃";
    reviewAction("");
    apply.disabled=true;
    count.textContent="正在查询…";
    timer=setTimeout(load,delay);
  }
  search.oninput=()=>refresh(180);
  search.onkeydown=e=>{
    if (e.isComposing) return;
    if (e.key==="Enter") refresh();
    if (e.key==="ArrowDown") {
      e.preventDefault();
      const first=results.querySelector("input:enabled");
      first?.focus();
      first?.click();
    }
  };
  catalog.onchange=()=>refresh();
  request("tool/glass_catalog",{args:{operation:"catalogs"}})
    .then(data=>glassCatalogOptions(catalog,data.catalogs))
    .catch(e=>{error.textContent=e.message;});
  refresh();
  search.focus();
}

function openGlassCatalog() {
  const surfaceIndex=selected;
  const input = $("rows").rows[surfaceIndex]?.querySelector('[data-param="n"]');
  const panel = info("玻璃目录 · 管理、玻璃图与材料比较");
  const form = document.createElement("div");
  const catalog = document.createElement("select"), query = document.createElement("input");
  const waves = document.createElement("input"), thickness = document.createElement("input");
  const temp = document.createElement("input"), pressure = document.createElement("input");
  const thermalWave = document.createElement("input"), matches = document.createElement("div");
  const sources = document.createElement("details"), sourceTitle = document.createElement("summary");
  const selectedPanel = document.createElement("div");
  const importFile = document.createElement("input"), importResults = document.createElement("div");
  importFile.type="file"; importFile.accept=".agf"; importFile.multiple=true; importFile.hidden=true;
  const current = read(), env = current.environment;
  const chosen = new Set(input?.value.includes(":") ? [input.value] : []);
  const favoritesKey="optic.glassFavorites";
  let favorites=JSON.parse(localStorage.getItem(favoritesKey)||"[]");
  const favoriteRows=[];
  const favoritePanel=document.createElement("details"), favoriteTitle=document.createElement("summary"),
    favoriteList=document.createElement("div");
  favoritePanel.append(favoriteTitle,favoriteList);
  let offset = 0, total = 0, busy = false;
  const catalogActions=[];
  function setCatalogBusy(value) {
    busy=value;
    for(const action of catalogActions) action.disabled=value;
    favoriteList.inert=value;
  }
  const sameFavorite=(a,b)=>a.code===b.code && a.sha256===b.sha256;
  function saveFavorites(next) {
    try {
      localStorage.setItem(favoritesKey,JSON.stringify(next));
      favorites=next;
      drawFavorites();
    } catch(error) {status("收藏保存失败："+error.message,true);}
  }
  function drawFavorites() {
    favoriteTitle.textContent="常用玻璃 · "+favorites.length+" 项";
    favoriteList.replaceChildren();
    if (!favorites.length) favoriteList.append("尚无收藏。可在材料结果行收藏。");
    for (const f of favorites) {
      const source=document.createElement("small");
      source.textContent=[f.source,f.catalog,f.version,"SHA-256 "+f.sha256].filter(Boolean).join(" · ");
      favoriteList.append(bar(f.code,control("查看材料",()=>{
        if(busy)return;
        catalog.value="";
        query.value=f.code;offset=0;
        runCatalog("browse");
      }),control("移除收藏",()=>saveFavorites(favorites.filter(item=>!sameFavorite(item,f))))),source);
    }
    for (const {material,button,notice} of favoriteRows) {
      const saved=favorites.some(f=>sameFavorite(f,material));
      button.textContent=saved?"取消收藏":"收藏";
      button.setAttribute("aria-pressed",saved);
      notice.textContent=!saved&&favorites.some(f=>f.code===material.code)?"收藏的目录版本与本次结果不同":"";
    }
  }
  drawFavorites();
  query.placeholder = "筛选牌号、厂商或目录";
  waves.value = current.wavelengths.join(", ");
  waves.size = 21;
  thickness.type = temp.type = pressure.type = thermalWave.type = "number";
  for (const n of [thickness,temp,pressure,thermalWave]) n.step = "any";
  thickness.value = selected < current.surfaces.length ? (Math.abs(current.surfaces[selected].gap) || 10) : 10;
  thickness.min = 0.00001; pressure.min = 0; thermalWave.min = 1;
  temp.placeholder = "目录参考";
  temp.value = env?.temperature_c ?? "";
  pressure.value = env?.pressure_atm ?? 1;
  thermalWave.value = 587.5618;
  function labeled(name, el) {
    const label = document.createElement("label");
    label.append(name + " ", el);
    return label;
  }
  function args(operation) {
    const wavelengths = list(waves.value).sort((a,b)=>a-b);
    if (!wavelengths.length || wavelengths.some(w=>!(w>0))) throw Error("波长须为正数。");
    return {operation, catalog:catalog.value || null, query:query.value, offset, limit:50,
      materials:[...chosen], wavelengths, temperature_c:temp.value===""?null:+temp.value,
      pressure_atm:+pressure.value, thickness_mm:+thickness.value,
      thermal_wavelength_nm:+thermalWave.value};
  }
  function fmtValue(v,d=6) { return Number.isFinite(v)?Number(v.toPrecision(d)):"—"; }
  function drawSelected() {
    selectedPanel.replaceChildren("比较材料（首项为基准）： ");
    for (const code of chosen) {
      const b = control(code+" ×",()=>{chosen.delete(code);drawSelected();});
      selectedPanel.append(b);
    }
  }
  drawSelected();
  function toggle(code, checked) {
    if (checked && !chosen.has(code) && chosen.size >= 12) throw Error("最多比较 12 种材料。");
    if (checked) chosen.add(code); else chosen.delete(code);
    drawSelected();
  }
  const sourceRows = [];
  sourceTitle.textContent = "系统内置及自定义目录 · 数据来源、版本与校验值";
  sources.append(sourceTitle);
  async function refreshCatalogs() {
    if (busy) return;
    setCatalogBusy(true);
    matches.textContent="正在加载玻璃目录，请稍候…";
    try {
      const old = catalog.value;
      const r = await request("tool/glass_catalog",{args:{operation:"catalogs"}});
      glassCatalogOptions(catalog,r.catalogs);
      const prefix=input?.value.startsWith("agf:")?input.value.split(":").slice(0,2).join(":"):
        input?.value.includes(":")?"optiland:"+input.value.split(":")[0]:"";
      catalog.value=[...catalog.options].some(o=>o.value===old)&&old?old:
        [...catalog.options].find(o=>o.value.toLowerCase()===prefix.toLowerCase())?.value??"";
      sources.replaceChildren(sourceTitle);
      for(const message of Object.values(r.conflicts))sources.append(reportElement("p",message));
      sourceRows.splice(0,sourceRows.length,...r.catalogs.map(c=>[c.id,c.origin==="builtin"?"系统内置 · "+c.source:c.origin==="imported"?"已导入 AGF":c.source,c.count,c.usable_count??"—",c.unavailable_count??"—",c.catalog_version??c.package_version??"未注明",
        c.sha256??"逐材料校验",c.modified_utc??"—"]));
      analysisTable(["来源/厂商","类型","材料数","代表波长通过","未通过","目录记录/包版本","SHA-256","文件修改 UTC"],sourceRows,sources);
      const builtins=r.catalogs.filter(c=>c.origin==="builtin");
      matches.textContent="系统内置 "+builtins.length+" 个目录 / "+builtins.reduce((n,c)=>n+c.count,0)+" 条记录（不同来源可能同名）；选择目录可查看玻璃图。";
    } catch (error) { matches.textContent=error.message; }
    finally {setCatalogBusy(false);}
  }
  async function runCatalog(operation) {
    if (busy) return;
    setCatalogBusy(true);
    matches.textContent="正在读取实际材料数据并计算…";
    try {
      const settings=args(operation);
      const data=await request("tool/glass_catalog",{args:settings});
      render(data);
    } catch(error) {matches.textContent=error.message;}
    finally {setCatalogBusy(false);}
  }
  const importButton=control("导入 AGF 玻璃库",()=>{
    if(busy) {importResults.textContent="请等待当前目录操作完成。";return;}
    importFile.click();
  });
  importFile.onchange=async()=>{
    const selectedFiles=[...importFile.files]; importFile.value="";
    if(!selectedFiles.length||busy)return;
    setCatalogBusy(true);
    const records=[],failures=[];
    try {
      for(const file of selectedFiles) {
        importResults.textContent="正在校验并导入 "+file.name+"…";
        try {
          records.push(await request("glass-catalog/import?filename="+encodeURIComponent(file.name),file));
        } catch(error) {failures.push([file.name,error.message]);}
      }
      importResults.replaceChildren();
      const summary=document.createElement("p");
      summary.textContent="导入完成："+records.filter(r=>r.status==="imported").length+
        " 个新目录，"+records.filter(r=>r.status==="already_present").length+
        " 个已存在目录，"+failures.length+" 个失败。原始 AGF 内容不修改，也不会覆盖同名目录。";
      importResults.append(summary);
      if(records.length) {
        analysisTable(["文件","结果","材料数","代表波长可用","未通过检查","原文件 SHA-256"],
          records.map(r=>[r.filename,r.status==="imported"?"已保存":"已存在",r.count,r.usable_count,r.unavailable_count,r.sha256]),importResults);
        for(const r of records) if(r.issues.length){
          const details=document.createElement("details"), title=document.createElement("summary");
          title.textContent=r.filename+" · "+r.issues.length+" 项未通过色散检查";
          details.append(title);
          analysisTable(["玻璃牌号","原因"],r.issues.map(v=>[v.glass,v.error]),details);
          importResults.append(details);
        }
        importResults.append(control("导出导入核对记录",()=>download({records,failures},"agf-import")));
      }
      if(failures.length) analysisTable(["未导入文件","原因"],failures,importResults);
    } finally {
      setCatalogBusy(false);
    }
    if(records.length) {
      await refreshCatalogs();
      const id=records.at(-1).id;
      if([...catalog.options].some(o=>o.value===id)) {
        catalog.value=id;query.value="";offset=0;await runCatalog("browse");
      }
    }
  };
  function tableRows(data) {
    const dataWaves=data.operation==="diagram"?[]:data.settings.wavelengths;
    const headers=["材料","厂商","状态","nd","Vd","dn/dT (1/K)","CTE (ppm/K)","热光焦度 (ppm/K)",
      "相对成本",...dataWaves.map(w=>"n @ "+w+" nm"),...dataWaves.map(w=>"内透射率 @ "+w+" nm"),
      ...(data.operation==="compare"?["Δn RMS","ΔVd",...dataWaves.map(w=>"Δn @ "+w+" nm")]:[]),
      "目录版本/原始引用","源文件","SHA-256","缺失原因"];
    const rows=data.rows.map(r=>[r.code,r.provenance?.catalog??"—",r.status??"未知",fmtValue(r.nd),fmtValue(r.vd),
      fmtValue(r.dn_dt_per_k),fmtValue(r.cte_ppm_k),fmtValue(r.thermal_power_ppm_k),fmtValue(r.relative_cost),
      ...(r.indices??[]).map(x=>fmtValue(x,9)),...(r.internal_transmission??[]).map(x=>fmtValue(x,9)),
      ...(data.operation==="compare"?[fmtValue(r.delta_n_rms),fmtValue(r.delta_vd),...(r.delta_n??[]).map(x=>fmtValue(x,9))]:[]),
      r.provenance?.catalog_version??r.provenance?.package_version??"未注明",
      r.provenance?.file??"—",r.provenance?.sha256??"—",(r.errors??[]).join("；")]);
    return {headers,rows};
  }
  function pin(data, charts) {
    if (reportPages.length===9) throw Error("已加入九项，请先移除旧报告。");
    const block=document.createElement("article"), title=document.createElement("h3");
    title.textContent="玻璃目录 · "+({diagram:"玻璃图与热光焦度",compare:"材料比较",browse:"目录查询"}[data.operation]);
    const clone=charts.cloneNode(true), canvases=charts.querySelectorAll("canvas");
    clone.querySelectorAll("canvas").forEach((c,i)=>{
      const img=document.createElement("img");img.src=canvases[i].toDataURL();c.replaceWith(img);
    });
    clone.querySelectorAll("button,input,select").forEach(e=>e.remove());
    block.append(title,clone);
    block.reportRecord={name:"glass_catalog",args:structuredClone(data.settings),lens:null,result:structuredClone(data)};
    block.reportGraphs=analysisGraphImages(charts);
    block.reportText=charts.innerText;
    block.reportVisualsRecorded=true;
    reportPages.push(block);
    status("已加入材料报告 "+reportPages.length+" 项");
  }
  function render(data) {
    total=data.matches;
    const body=document.createElement("div");
    matches.replaceChildren("匹配 "+total+" 项 · 当前 "+data.rows.length+" 项",
      bar(control("导出 JSON",()=>download(data,"glass-"+data.operation)),
        control("导出 CSV",()=>{const {headers,rows}=tableRows(data);saveTableCsv("glass-"+data.operation,headers,rows);}),
        control("加入专业报告",()=>pin(data,body))));
    if(data.operation==="browse") {
      const back=control("上一页",()=>{offset=Math.max(0,offset-50);runCatalog("browse");});
      const next=control("下一页",()=>{offset+=50;runCatalog("browse");});
      back.disabled=offset===0; next.disabled=offset+50>=total;
      matches.append(bar(back,next,"从 "+(data.rows.length?offset+1:0)+" 到 "+(offset+data.rows.length)));
    } else {
      if(data.operation==="diagram") {
        drawGlassCatalogScatter(body,data.rows,"vd","nd","玻璃图 · Vd（高到低）","nd");
        drawGlassCatalogScatter(body,data.rows,"vd","thermal_power_ppm_k","热光焦度图 · Vd（高到低）","dln(Φ)/dT ppm/K");
      } else {
        const x=data.settings.wavelengths;
        chart("实际相对折射率 / 波长 nm",x,data.rows.map(r=>({name:r.code,y:r.indices})),body);
        chart("内部透射率 / 波长 nm（"+data.settings.thickness_mm+" mm）",x,
          data.rows.map(r=>({name:r.code,y:r.internal_transmission})),body);
        chart("相对基准 Δn / 波长 nm",x,data.rows.map(r=>({name:r.code,y:r.delta_n})),body);
      }
      archive({name:"glass_catalog",args:structuredClone(data.settings),lens:null,result:structuredClone(data)});
    }
    const notes=document.createElement("p");notes.textContent=data.notes.join(" ");body.append(notes);
    const {headers,rows}=tableRows(data);
    analysisTable(["比较","应用","复制牌号","复制行","收藏",...headers],rows.map(row=>["","","","","",...row]),body);
    const table=body.querySelector("table");
    const tbody=table.tBodies[0];
    favoriteRows.length=0;
    data.rows.forEach((r,i)=>{
      const check=document.createElement("input");check.type="checkbox";check.checked=chosen.has(r.code);
      check.onchange=()=>{try{toggle(r.code,check.checked);}catch(e){check.checked=false;status(e.message,true);}};
      tbody.rows[i].cells[0].append(check);
      const button=control("应用到第 "+(surfaceIndex+1)+" 面",()=>guard(()=>applyGlassToSurface(surfaceIndex,input,r.code,button)));
      button.title=glassEditIssue(input)||"";
      button.disabled=!!button.title||(data.operation!=="diagram"&&!r.indices.every(Number.isFinite));
      tbody.rows[i].cells[1].append(button);
      tbody.rows[i].cells[2].append(control("复制",()=>copyWorkbenchText(r.code,"复制完整玻璃牌号")));
      tbody.rows[i].cells[3].append(control("复制",()=>{
        const cell=v=>{
          const text=String(v??"");
          return /[\t\r\n"]/.test(text)?'"'+text.replaceAll('"','""')+'"':text;
        };
        copyWorkbenchText(rows[i].map(cell).join("\t"),"复制可见材料行");
      }));
      const provenance=r.provenance??{}, material={code:r.code,source:provenance.source,
        catalog:provenance.catalog,version:provenance.catalog_version??provenance.package_version,
        sha256:provenance.sha256};
      const favorite=control("收藏",()=>{
        const saved=favorites.some(f=>sameFavorite(f,material));
        saveFavorites(saved?favorites.filter(f=>!sameFavorite(f,material)):[...favorites,material]);
      }), notice=document.createElement("small");
      favorite.disabled=!material.sha256;
      if(favorite.disabled) favorite.title="未返回数据来源校验值，无法记录确切版本";
      tbody.rows[i].cells[4].append(favorite,notice);
      favoriteRows.push({material,button:favorite,notice});
    });
    drawFavorites();
    matches.append(body);
  }
  const refreshButton=control("刷新目录",refreshCatalogs),
    browseButton=control("查询目录",()=>{offset=0;runCatalog("browse");}),
    diagramButton=control("玻璃图 / 无热化图",()=>runCatalog("diagram")),
    compareButton=control("比较选中材料",()=>runCatalog("compare"));
  catalogActions.push(refreshButton,importButton,browseButton,diagramButton,compareButton);
  form.append(bar(labeled("目录",catalog),query,refreshButton,importButton,importFile),
    bar(labeled("波长 nm",waves),labeled("厚度 mm",thickness),labeled("温度 °C",temp),
      labeled("压力 atm",pressure),labeled("热分析波长 nm",thermalWave)),
    bar(browseButton,diagramButton,compareButton));
  panel.append(form,importResults,sources,favoritePanel,selectedPanel,matches);
  refreshCatalogs();
}

function drawGlassCatalogScatter(target, rows, xKey, yKey, xLabel, yLabel) {
  const points=rows.filter(r=>Number.isFinite(r[xKey])&&Number.isFinite(r[yKey]));
  const fig=document.createElement("figure"), caption=document.createElement("figcaption");
  caption.textContent=xLabel+" / "+yLabel+" · "+points.length+"/"+rows.length+" 项有真实数据";
  fig.append(caption);
  target.append(fig);
  if(!points.length){fig.append("该目录没有支持此图的有效数据；请查看逐材料缺失原因。");return;}
  const canvas=document.createElement("canvas"), out=document.createElement("output");
  canvas.width=840;canvas.height=440;canvas.style.maxWidth="100%";
  fig.append(canvas,out);
  const ctx=canvas.getContext("2d"), W=840,H=440,left=96,right=810,top=22,bottom=380;
  const extent=key=>{
    const vs=points.map(p=>p[key]),lo=Math.min(...vs),hi=Math.max(...vs);
    const pad=(hi-lo||Math.max(Math.abs(hi)*0.01,0.01))*0.05;
    return [lo-pad,hi+pad];
  };
  const [xmin,xmax]=extent(xKey),[ymin,ymax]=extent(yKey);
  const X=x=>left+(xmax-x)/(xmax-xmin)*(right-left);
  const Y=y=>bottom-(y-ymin)/(ymax-ymin)*(bottom-top);
  ctx.fillStyle="#fff";ctx.fillRect(0,0,W,H);
  ctx.font="14px sans-serif";ctx.textAlign="center";
  for(let i=0;i<=5;i++){
    const x=xmax-(xmax-xmin)*i/5, px=X(x);
    ctx.strokeStyle="#d4dce7";ctx.beginPath();ctx.moveTo(px,top);ctx.lineTo(px,bottom);ctx.stroke();
    ctx.fillStyle="#24384c";ctx.fillText(+x.toPrecision(5),px,bottom+20);
    const y=ymin+(ymax-ymin)*i/5,py=Y(y);
    ctx.beginPath();ctx.moveTo(left,py);ctx.lineTo(right,py);ctx.stroke();
    ctx.textAlign="right";ctx.fillText(+y.toPrecision(5),left-8,py+4);ctx.textAlign="center";
  }
  ctx.fillText(xLabel,(left+right)/2,H-10);
  ctx.save();ctx.translate(15,(top+bottom)/2);ctx.rotate(-Math.PI/2);ctx.fillText(yLabel,0,0);ctx.restore();
  ctx.fillStyle="#116cb5";
  for(const p of points){ctx.beginPath();ctx.arc(X(p[xKey]),Y(p[yKey]),4,0,Math.PI*2);ctx.fill();}
  out.textContent="移入图中查看牌号及数值。";
  canvas.onpointermove=e=>{
    const rect=canvas.getBoundingClientRect(),px=(e.clientX-rect.left)*W/rect.width,py=(e.clientY-rect.top)*H/rect.height;
    let closest=null,best=100;
    for(const p of points){const d=(px-X(p[xKey]))**2+(py-Y(p[yKey]))**2;if(d<best){best=d;closest=p;}}
    out.textContent=closest?closest.code+" · Vd "+closest.vd.toPrecision(6)+" · "+yKey+" "+closest[yKey].toPrecision(6):
      "移入图中查看牌号及数值。";
  };
}

let activeJob;
function archive(item,target=records) {
  target.unshift({time:new Date().toLocaleTimeString(), item});
  if (target.length > 12) target.pop();
}

function jobContext(target) {
  if(target==="analysis"){
    const view=$("view").value;
    return JSON.stringify([liveAnalysisSequence,view,analysisRequest(view).args,read()]);
  }
  if(target==="requirements")return JSON.stringify([conversation,requirementsRecord]);
  const inputs=Array.from($("editor").querySelectorAll("#system input,#system select,#rows input:not(.solved)"),el=>[el.value,el.checked]);
  const design=[inputs,$("rows").solves,$("name").value,Array.from($("rows").rows,tr=>tr.film),
    candidate,candidatePlan,candidateLine,candidatePlanIssue,candidateContext,requirementsRecord,[...savedPlans],$("lockPlan").checked];
  if(target==="agent")return JSON.stringify([...design,projectMemory,$("line").value]);
  return JSON.stringify([...design,$("args").value,$("mode").value]);
}

const jobNames={split_element:"拆片",merge_element:"合片",insert_element:"插片",edit_surface_ops:"结构编辑",scale_lens:"镜头缩放",merit_wizard:"优化向导",diagnose:"像质诊断",reverse_elements:"镜组翻转复核",candidate_study:"多方案比较",asphere_study:"非球面化收益",terminal:"本机终端",standard_spot:"标准点列图 / 同瞳对照",spot_matrix:"点列图矩阵",optimize:"优化",tolerance:"公差",
  agent:"设计对话",requirements:"需求整理",tolerance_replay:"公差复算",zoom_sweep:"变焦行程",sensitivity:"灵敏度/RSS",inverse_sensitivity:"逆灵敏度",tolerance_wizard:"公差向导",
  scan:"变量扫描",merit:"评价函数",through_focus:"离焦扫描",zernike:"Zernike 系数",full_field:"全视场像差",wave_optics:"波前分析",engineering:"工程分析",match_glasses:"相近玻璃",substitute:"玻璃替换",
  professional_report:"专业工程报告",version_compare:"同条件版本复算"};
const jobStateLabels={pausing:"正在暂停",paused:"已暂停",queued:"排队中",running:"计算中",cancelling:"等待当前计算步结束",cancelled:"已取消",failed:"失败",done:"服务端已完成"};
// 本页可同时跟踪多个工程的服务端任务。
const jobDetails=[];

let jobSequence=0,latestJobDetail=null,jobDetailView=null,selectedJobKey="";
function jobText(value, secret=""){
  let text=String(value??"");
  if(secret)text=text.replaceAll(secret,"[已隐藏]");
  return text.replace(/\bBearer\s+[\w.~+/=-]+/gi,"Bearer [已隐藏]")
    .replace(/([?&](?:api[_-]?key|token|password|secret)=)[^&#\s]+/gi,"$1[已隐藏]")
    .replace(/\bsk-[A-Za-z0-9_-]{12,}\b/g,"[已隐藏]");
}
// Same-origin, browser-local reconnection ledger. The server task identifier
// is a capability, so never put this ledger in project/setting exports.
const jobReconnectPrefix="optic.job-reconnect/1/";
const jobReconnectPreference="optic.job-reconnect.enabled";
function jobReconnectEnabled() {
  try{return localStorage.getItem(jobReconnectPreference)!=="false";}catch{return false;}
}
function validReconnectId(id) {return typeof id==="string"&&/^[A-Za-z0-9_-]{20,64}$/.test(id);}
function reconnectEntry(key) {
  const row=JSON.parse(localStorage.getItem(key)??"null");
  if(!row||row.format!=="opticcopilot.job-reconnect/1"||!validReconnectId(row.task_id)||
    key!==jobReconnectPrefix+row.task_id||typeof row.name!=="string"||
    !Number.isFinite(row.started_epoch)||typeof row.submitted_at!=="string"||
    typeof row.project_name!=="string"||typeof row.destination_title!=="string"||
    (row.input!==null&&(typeof row.input!=="object"||Array.isArray(row.input))))
    throw Error("本机接回信息损坏。");
  return row;
}
function recordJobReconnect(detail,checkpoint=false) {
  if((!checkpoint&&!jobReconnectEnabled())||!validReconnectId(detail.id))return;
  const key=jobReconnectPrefix+detail.id;
  try{
    pruneReconnectEntries();
    const original=JSON.parse(detail.input);
    // Deliberately keep only the already redacted numeric request inputs.
    // Model conversation, enabled memory, service configuration and keys
    // must not be persisted in this separate reconnection ledger.
    const input={};
    if(Object.hasOwn(original,"lens"))input.lens=original.lens;
    if(Object.hasOwn(original,"args"))input.args=original.args;
    const row={format:"opticcopilot.job-reconnect/1",task_id:detail.id,name:detail.name,
      project_name:detail.owner.project_name,destination_title:detail.owner.destination_title,
      started_epoch:detail.startedEpoch,submitted_at:detail.submittedAt,model_task:detail.modelTask,
      input:checkpoint?null:input,last_state:checkpoint?"pausing":null,last_seen:null,server_missing:false};
    try{localStorage.setItem(key,JSON.stringify(row));}
    catch(error){
      // A full browser quota is visible; if possible keep just the handle,
      // never pretend the original input survived.
      row.input=null;
      localStorage.setItem(key,JSON.stringify(row));
      detail.reconnectError="空间不足；仅保存任务标识，原输入未保存。";
    }
    detail.reconnectKey=key;detail.persistedState=row.last_state;
  }catch(error){detail.reconnectError="本机接回登记失败："+detail.redact(error.message);}
}
function pruneReconnectEntries() {
  let kept=0;
  for(const {row,key} of listReconnectEntries()){
    if(!row)continue;
    if(row.server_missing || (["done","failed","cancelled"].includes(row.last_state)&&++kept>32)){
      localStorage.removeItem(key);
      for(const detail of jobDetails)if(detail.reconnectKey===key)detail.reconnectKey=null;
    }
  }
}
function updateJobReconnect(detail) {
  const state=detail.pauseRequested&&!detail.terminal?"pausing":detail.state;
  if(!detail.reconnectKey||detail.persistedState===(detail.serverMissing?"missing":state))return;
  try{
    if(localStorage.getItem(detail.reconnectKey)===null){detail.reconnectKey=null;return;}
    const row=reconnectEntry(detail.reconnectKey);
    row.last_state=state;row.last_seen=detail.observedAt;row.server_missing=!!detail.serverMissing;
    localStorage.setItem(detail.reconnectKey,JSON.stringify(row));
    detail.persistedState=detail.serverMissing?"missing":state;
    if(detail.terminal)pruneReconnectEntries();
  }catch(error){detail.reconnectError="接回信息更新失败："+detail.redact(error.message);}
}
function listReconnectEntries() {
  const rows=[];
  for(let i=0;i<localStorage.length;i++){
    const key=localStorage.key(i);
    if(!key?.startsWith(jobReconnectPrefix))continue;
    try{rows.push({key,row:reconnectEntry(key)});}
    catch(error){rows.push({key,error:error.message});}
  }
  return rows.sort((a,b)=>(b.row?.started_epoch??0)-(a.row?.started_epoch??0));
}
function showReconnectJobs() {
  const panel=info("后台任务断线接回"), enabled=document.createElement("input"), label=document.createElement("label"),
    message=document.createElement("p"),list=document.createElement("div");
  enabled.type="checkbox";enabled.checked=jobReconnectEnabled();
  label.append(enabled," 在本机浏览器登记新后台任务的接回信息");
  panel.append(bar(control("返回任务队列",()=>showJobDetails())),label,message,
    reportElement("small","仅保存任务 ID、时间与脱敏参数，不随工程导出；服务重启可能清空运行记录。"),list);
  enabled.onchange=()=>{
    try{localStorage.setItem(jobReconnectPreference,String(enabled.checked));message.textContent="接回登记偏好已更新。";}
    catch(error){enabled.checked=jobReconnectEnabled();message.textContent=error.message;}
  };
  function draw(){
    list.replaceChildren();
    let rows;
    try{rows=listReconnectEntries();}
    catch(error){message.textContent="无法读取本机接回信息："+error.message;return;}
    if(!rows.length){list.append("没有已登记的旧任务。");return;}
    const table=document.createElement("table"),header=table.createTHead().insertRow(),body=table.createTBody();
    for(const text of ["原任务 / 工程","提交时间","最后已知状态","操作"]){
      const th=document.createElement("th");th.textContent=text;header.append(th);
    }
    for(const entry of rows){
      const {key,row,error}=entry,tr=body.insertRow();
      tr.insertCell().textContent=row?(jobNames[row.name]??row.name)+" · "+row.project_name:error;
      tr.insertCell().textContent=row?.submitted_at??"—";
      tr.insertCell().textContent=row?.server_missing?"上次服务端无记录":row?.last_state?jobStateLabels[row.last_state]??row.last_state:"未核对";
      const actions=tr.insertCell();
      if(row&&["pausing","paused"].includes(row.last_state)){
        actions.append(control("管理断点",()=>showAgentCheckpoints(row.task_id)));
      }
      if(row){
        const tracked=jobDetails.find(detail=>detail.id===row.task_id);
        actions.append(control(tracked?"查看本页任务":"查询并接回原任务",()=>guard(()=>{
          if(tracked)return showJobDetails(tracked);
          attachRecoveredJob(row,key);
        })));
      }
      actions.append(control("删除本机登记",()=>{
        const paused=["pausing","paused"].includes(row?.last_state);
        if(!confirm(paused?"仅移除浏览器登记？本机服务仍保留断点，没有任务 ID 将无法找回。":"删除这项本机接回记录？该操作不会取消服务端任务。"))return;
        try{
          localStorage.removeItem(key);
          for(const detail of jobDetails)if(detail.reconnectKey===key)detail.reconnectKey=null;
          message.textContent="已删除本机登记；未取消服务端计算。";draw();
        }catch(error){message.textContent=error.message;}
      }));
    }
    list.append(table);
  }
  draw();
}
function attachRecoveredJob(row,key) {
  if(!validReconnectId(row.task_id))throw Error("任务标识无效。");
  const existing=jobDetails.find(detail=>detail.id===row.task_id);
  if(existing){showJobDetails(existing);return;}
  const detail={key:++jobSequence,name:row.name,owner:{project_id:null,project_name:row.project_name,
    window_id:null,destination_title:row.destination_title},modelTask:!!row.model_task,
    input:JSON.stringify(row.input??{},null,2),redact:value=>jobText(value),
    startedAt:performance.now()-Math.max(0,Date.now()-row.started_epoch),startedEpoch:row.started_epoch,
    submittedAt:row.submitted_at,id:row.task_id,state:null,progress:null,observedAt:null,terminal:false,
    reconnected:true,noApply:true,ownerArchiveOnly:true,reconnectKey:key,reconnectInputMissing:row.input===null};
  jobDetails.unshift(detail);selectedJobKey=String(detail.key);
  startJobPolling(detail,result=>{
    const original=row.input??{};
    const entry={name:row.name,result,reconnected:true,input_partial:true,
      recovered_from:{project_name:row.project_name,destination_title:row.destination_title,submitted_at:row.submitted_at}};
    if(Object.hasOwn(original,"lens"))entry.lens=original.lens;
    if(Object.hasOwn(original,"args"))entry.args=original.args;
    detail.resultRecord=entry;
    detail.archiveStatus="原服务端已完成；只在接回详情保存真实结果，可显式加入当前工程的离线记录。";
  },()=>{
    detail.archiveStatus="原任务未返回完成结果；不改变当前工程。";
  });
  showJobDetails(detail);
}
async function readJobStatus(id) {
  const response=await fetch("/api/jobs/"+encodeURIComponent(id));
  let data;
  try{data=await response.json();}catch{data=null;}
  if(!response.ok){
    const error=Error(typeof data?.detail==="string"?data.detail:"服务端 HTTP "+response.status);
    error.httpStatus=response.status;throw error;
  }
  if(!data||typeof data.state!=="string")throw Error("服务端没有返回有效任务状态。");
  return data;
}
function startJobPolling(detail,finishResult,onTerminal=()=>{},onEnd=()=>{}) {
  async function poll(){
    if(detail.terminal||detail.trackingStopped||detail.polling)return;
    clearTimeout(detail.timer);detail.polling=true;
    try{
      const state=await readJobStatus(detail.id);
      detail.accepting=state.accepting;
      detail.pauseRequested=!!state.pause_requested&&!["done","failed","cancelled"].includes(state.state);
      if(["agent","terminal","optimize"].includes(detail.name)){
        const {round,reply,console,truncated,timeline,approval,question,steps,clarifications,subagents,budget_usage,active_toolsets}=state;
        detail.live={round,reply,console,truncated,timeline,approval,mcp_approval:state.mcp_approval,question,steps,clarifications,subagents,budget_usage,active_toolsets,
          context_usage:state.context_usage,frame:state.lens_preview,tool:state.active_tool,
          call:state.active_call,trials:state.trials};
      }
      detail.state=state.state;detail.observedAt=new Date().toLocaleString();
      const p=state.progress;
      detail.progress=p?{...p,stage:detail.redact(p.stage)}:null;
      detail.error=state.error?detail.redact(state.error):"";detail.clientError="";
      if(["running","queued","cancelling"].includes(state.state)){
        detail.timer=setTimeout(poll,state.state==="running"?(detail.live?.tool?125:300):850);return;
      }
      if(!["done","failed","cancelled","paused"].includes(state.state))throw Error("服务端返回未知任务状态："+String(state.state));
      detail.terminal=true;detail.endedAt=performance.now();
      if(state.state==="done")finishResult(state.result);
      else if(state.state==="paused"){
        detail.archiveStatus="已在本机服务保存断点，原设计未改动。";
        if(detail.session)pausedChat(detail);
      }else onTerminal(state);
      detail.settle?.();onEnd();pruneJobDetails();
    }catch(error){
      if(error.httpStatus===404){
        // Absence is not proof that the calculation failed or was cancelled.
        detail.serverMissing=true;detail.terminal=true;detail.endedAt=performance.now();
        detail.clientError="服务端已无该任务记录（可能已过期或重启）；最终计算状态无法确认。";
        detail.archiveStatus="无法取得原结果，不重新执行。";
        detail.settle?.();onEnd();pruneJobDetails();
      }else{
        detail.clientError=(detail.terminal?"服务端状态已知，结果处理异常：":"读取后台状态失败，是否继续执行未知：")+detail.redact(error.message);
        if(detail.terminal)detail.settle?.();
      }
    }finally{
      detail.polling=false;updateJobReconnect(detail);refreshProjectJobs();
      detail.refreshTrajectory?.();
    }
  }
  detail.poll=poll;
  detail.timer=setTimeout(poll,["agent","optimize"].includes(detail.name)?100:350);
  refreshProjectJobs();
}

function jobPending(detail){
  return !detail.terminal&&!detail.trackingStopped;
}
function anyPendingJobs(){return jobDetails.some(jobPending);}
function projectHasJobs(id){
  return jobDetails.some(detail=>detail.owner.project_id===id&&jobPending(detail));
}
function jobLabel(detail){
  return (jobNames[detail.name]??detail.name)+" · "+(detail.reconnected?"原工程 ":"工程 "+detail.owner.project_id+" ")+detail.owner.project_name+" · "+detail.owner.destination_title;
}
function jobStateText(detail){
  if(detail.checkpointClosed)return detail.archiveStatus;
  if(detail.serverMissing)return "服务端已无记录 · 最终状态未知";
  if(detail.pauseRequested&&!detail.terminal)return jobStateLabels.pausing;
  const observed=detail.state==null?(detail.reconnected?"等待核对原任务":detail.terminal?"提交未成功":"提交中"):jobStateLabels[detail.state]??detail.state;
  if(detail.trackingStopped)return "停止跟踪（最后状态："+observed+"）";
  if(!detail.terminal&&detail.clientError)return "状态读取失败（最后状态："+observed+"）";
  return observed;
}
function jobProgressText(detail){
  const p=detail.progress;
  return p?(p.stage??"服务端未报告阶段")+" "+(p.count??"—")+(p.total==null?" / 总量未报告":" / "+p.total):"服务端未报告";
}
function jobElapsed(detail){
  return (((detail.endedAt??performance.now())-detail.startedAt)/1000).toFixed(1)+" s";
}
function jobCanCancel(detail){
  return !!detail?.id&&jobPending(detail)&&!detail.cancelPending&&detail.state!=="cancelling";
}
function selectVisibleJob(){
  return jobDetails.find(detail=>String(detail.key)===$("jobPick").value&&jobPending(detail));
}
function refreshProjectJobs(){
  const pending=jobDetails.filter(jobPending), ownerJobs=pending.filter(d=>d.owner.project_id===currentProjectTabId);
  activeJob=ownerJobs[0]?(ownerJobs[0].id??"submitting"):null;
  latestJobDetail=jobDetails.find(d=>d.owner.project_id===currentProjectTabId)??null;
  agentBusy(ownerJobs.some(d=>d.modelTask));
  refreshAgentLive(ownerJobs);
  const targets=ownerJobs.filter(d=>d.name==="agent" && d.session===conversation && !d.reconnected && d.accepting!==false && jobCanCancel(d));
  const guide=$("guideJob");
  if(targets.map(d=>d.id).join()!==Array.from(guide.options,o=>o.value).join()){
    const previous=guide.value;
    guide.replaceChildren(...targets.map(d=>new Option("#"+d.key+" · "+d.submittedAt,d.id)));
    if(targets.some(d=>d.id===previous)) guide.value=previous;
  }
  guide.hidden=targets.length<2;
  $("guideForm").hidden=!targets.length;
  if(chatModes.includes($("mode").value))$("launch").textContent=targets.length?"另发":"发送";
  $("jobBar").hidden=!pending.length;
  const picker=$("jobPick");
  const values=pending.map(d=>String(d.key));
  if(values.join(",")!==[...picker.options].map(o=>o.value).join(",")){
    picker.replaceChildren(...pending.map(d=>new Option(jobLabel(d),String(d.key))));
  }
  if(values.includes(selectedJobKey))picker.value=selectedJobKey;
  else if(pending.length)picker.value=String((ownerJobs[0]??pending[0]).key);
  selectedJobKey=picker.value;
  $("jobName").textContent="本页待结束 "+pending.length+" 项";
  const detail=selectVisibleJob(), progress=$("jobProgress");
  if(detail){
    const p=detail.progress;
    $("jobStatus").textContent=jobStateText(detail)+" · "+jobProgressText(detail)+(detail.cancelError?" · "+detail.cancelError:"");
    if(!detail.terminal&&!detail.clientError&&p?.total>0&&Number.isFinite(p.count)){
      progress.max=p.total;progress.value=p.count;
    }else progress.removeAttribute("value");
  }else {
    $("jobStatus").textContent="";
    progress.removeAttribute("value");
  }
  $("cancelJob").disabled=!jobCanCancel(detail);
  $("jobTrajectory").hidden=!hasLiveTrajectory(detail);
  refreshJobDetails();
}
async function cancelJobDetail(detail){
  if(!jobCanCancel(detail))return;
  detail.cancelPending=true;refreshProjectJobs();
  try{
    const res=await fetch("/api/jobs/"+encodeURIComponent(detail.id),{method:"DELETE"});
    if(!res.ok)throw Error("取消请求失败（HTTP "+res.status+"）");
    detail.cancelError="";
    // DELETE 与轮询可能交错；最终以随后的 GET 真实返回状态为准。
    detail.poll();
  }catch(err){
    detail.cancelError=detail.redact(err.message);
  }finally{
    detail.cancelPending=false;refreshProjectJobs();
  }
}
function stopJobTracking(detail){
  if(!jobPending(detail)||detail.polling||!detail.clientError)return;
  if(!confirm("停止本页跟踪，不会取消服务端计算。当前任务的最终结果可能无法取得。继续？"))return;
  clearTimeout(detail.timer);
  detail.trackingStopped=true;detail.noApply=true;detail.endedAt=performance.now();
  detail.ownerArchiveOnly=true;
  detail.settle?.();
  refreshProjectJobs();
}
function retryJobTracking(detail){
  if(detail.terminal||!detail.id||detail.polling)return;
  if(detail.trackingStopped){
    detail.trackingStopped=false;detail.endedAt=null;
  }
  detail.poll();
  refreshProjectJobs();
}
function pruneJobDetails(){
  // 不清理未结束或已明确停止跟踪、可能仍需恢复查询的任务。
  let completed=0;
  for(let i=0;i<jobDetails.length;i++){
    if(jobDetails[i].terminal&&++completed>32){jobDetails.splice(i,1);i--;}
  }
}
function showJobDetails(selection=null){
  const panel=info("后台任务队列与详情");
  panel.append(bar(control("接回上一会话任务",showReconnectJobs),control("澄光断点",()=>showAgentCheckpoints())));
  if(!jobDetails.length){panel.append("本次页面会话尚未提交后台任务。");return;}
  const heading=document.createElement("p");
  heading.textContent="服务端最多接收 8 个未完成任务。多起点并行求解时，各起点的评价次数分别计数。";
  const table=document.createElement("table"), head=table.createTHead().insertRow(),body=table.createTBody();
  for(const title of ["任务 / 工程及目标","状态","阶段 / 计数","用时","操作"]){
    const cell=document.createElement("th");cell.textContent=title;head.append(cell);
  }
  const detailPanel=document.createElement("div");
  const choose=detail=>{
    jobDetailView.selected=detail;
    renderSelectedJobDetail(detail);
    refreshJobDetails();
  };
  panel.append(heading,table,detailPanel);
  jobDetailView={root:panel,table,body,detailPanel,rows:new Map(),selected:null,cells:null,choose};
  const detail=jobDetails.includes(selection)?selection:(selectVisibleJob()??latestJobDetail??jobDetails[0]);
  choose(detail);
}
function renderSelectedJobDetail(detail){
  const view=jobDetailView;
  if(!view)return;
  const table=document.createElement("table"),cells={};
  for(const [key,label] of [
    ["id","服务端任务 ID"],["kind","工具"],["owner","提交工程"],["destination","结果目标"],["started","提交时间"],
    ["state","服务端状态"],["stage","最近计算阶段"],["counts","阶段计数 / 总量"],["elapsed","已用时间"],
    ["observed","最后读取时间"],["failure","失败或读取/显示异常"],["cancel","取消请求错误"],["archive","结果归属"],["reconnect","本机接回登记"]
  ]){
    const row=table.insertRow();
    row.insertCell().textContent=label;cells[key]=row.insertCell();
  }
  const heading=document.createElement("h3"),pre=document.createElement("pre");
  heading.textContent="所选任务 · 原提交输入（只读）";pre.textContent=detail.input;
  const exportButton=control("导出此任务真实结果 JSON",()=>download(detail.resultRecord,detail.name+"-job"));
  const explanation=detail.reconnected?
    (detail.reconnectInputMissing?"原提交输入未保存在本机；仅从服务端获取仍存在的原任务状态和真实结果。":
      "仅含脱敏镜头与工具参数（不含对话或密钥）；旧结果不自动应用。"):
    detail.modelTask?"模型服务配置、启用的私人记忆及凭据不展示。":"保存发送时的镜头及参数，凭据字段已隐藏。";
  const actions=bar(control("复制提交输入",()=>copyWorkbenchText(detail.input,"复制任务输入")),exportButton);
  let offlineButton=null;
  if(detail.reconnected){
    offlineButton=control("加入当前工程的离线记录",()=>guard(()=>{
      if(!detail.resultRecord)throw Error("尚未取得原任务完成结果。");
      if(offlineCalculationRecords.some(row=>row.item===detail.resultRecord)){status("该接回结果已经在当前工程的离线记录中。");return;}
      offlineCalculationRecords.push({item:detail.resultRecord,time:detail.submittedAt,
        source:"后台任务断线接回",imported_from:detail.owner.project_name});
      status("已加入当前工程离线记录，未修改镜头。");
    }));
    actions.append(offlineButton);
  }
  view.detailPanel.replaceChildren(heading,table,explanation,actions,pre);
  view.cells=cells;view.exportButton=exportButton;view.offlineButton=offlineButton;
}
function refreshJobDetails(){
  const view=jobDetailView;
  if(!view||!view.table.isConnected||!$("workspaceInfo").open)return;
  const present=new Set(jobDetails);
  for(const [detail,row] of view.rows)if(!present.has(detail)){row.node.remove();view.rows.delete(detail);}
  for(const detail of [...jobDetails].reverse()){
    let row=view.rows.get(detail);
    if(!row){
      const node=document.createElement("tr"),label=node.insertCell(),state=node.insertCell(),progress=node.insertCell(),elapsed=node.insertCell(),actions=node.insertCell();
      const inspect=control("详情",()=>view.choose(detail)),
        cancel=control("取消",()=>cancelJobDetail(detail)),
        retry=control("重试状态",()=>retryJobTracking(detail)),
        stop=control("停止跟踪",()=>stopJobTracking(detail));
      actions.append(inspect,cancel,retry,stop);
      row={node,label,state,progress,elapsed,cancel,retry,stop};view.rows.set(detail,row);
      view.body.insertBefore(node,view.body.firstChild);
    }
    row.label.textContent=jobLabel(detail);
    row.state.textContent=jobStateText(detail);
    row.progress.textContent=jobProgressText(detail);
    row.elapsed.textContent=jobElapsed(detail);
    row.cancel.disabled=!jobCanCancel(detail);
    row.retry.hidden=detail.terminal||!detail.id||(!detail.clientError&&!detail.trackingStopped);
    row.retry.disabled=detail.polling;
    row.stop.hidden=!jobPending(detail)||!detail.clientError;
    row.stop.disabled=detail.polling;
  }
  if(!present.has(view.selected)){view.selected=jobDetails[0];renderSelectedJobDetail(view.selected);}
  const detail=view.selected,progress=detail.progress;
  const values={
    id:detail.id??"尚未取得",kind:jobNames[detail.name]??detail.name,
    owner:detail.owner.project_name+(detail.reconnected?"（原会话标签）":"（工程 ID "+detail.owner.project_id+"）"),
    destination:detail.owner.destination_title+(detail.owner.window_id?"（窗口 "+detail.owner.window_id+"）":""),
    started:detail.submittedAt,state:jobStateText(detail),stage:progress?.stage??"服务端未报告",
    counts:progress?.count==null?"服务端未报告":String(progress.count)+(progress.total==null?" / 总量未报告":" / "+progress.total),
    elapsed:jobElapsed(detail)+(detail.reconnected?"（按原本机提交时间估算，含断线）":"（从浏览器提交计，含排队及通信）"),observed:detail.observedAt??"尚未读取",
    failure:[detail.error,detail.clientError].filter(Boolean).join("；")||"—",
    cancel:detail.cancelError||"—",archive:detail.archiveStatus??"尚未取得完成结果",
    reconnect:detail.reconnectError??(detail.reconnectKey?"已登记（仅本浏览器）":"未登记")
  };
  for(const [key,value] of Object.entries(values))view.cells[key].textContent=value;
  view.exportButton.disabled=!detail.resultRecord;
  if(view.offlineButton)view.offlineButton.disabled=!detail.resultRecord;
}
async function queueCalculation(name, body, apply, replay=null, destination=null, resumeKey=null) {
  const projectId=currentProjectTabId, ownerRecords=projectRecordsFor(projectId);
  const submitted=structuredClone(body),modelTask=["agent","requirements"].includes(name);
  const secret=modelTask?modelKey:"";
  const notes=name==="agent"?agentMemorySnapshot():null;
  const baseWindow=!replay&&!destination?(modelTask?$("assistant"):
    ["standard_spot","spot_matrix","through_focus","zernike","full_field","wave_optics","engineering"].includes(name)?$("analysis"):null):null;
  const target=modelTask?name:baseWindow?.id??"workspace";
  const latest=projectTabs.get(projectId).latestJobs,session=conversation;
  const context=replay||destination?null:jobContext(target);
  const targetWindow=baseWindow?.tab?.isConnected?baseWindow:null,windowGeneration=targetWindow?.jobGeneration??0;
  const owner={project_id:projectId,project_name:projectTabs.get(projectId)?.name??submitted.lens?.name??$("name").value??"未命名",
    window_id:destination?.metadata?.id??targetWindow?.id??null,
    destination_title:destination?.title??targetWindow?.tab?.textContent??(replay?"历史复算":(jobNames[name]??name))};
  const {settings:ignoredSettings,...visibleInput}=submitted;
  const input=JSON.stringify(JSON.parse(historyToolArgs(visibleInput)),(key,value)=>typeof value==="string"?jobText(value,secret):value,2);
  const detail={key:++jobSequence,name,owner,modelTask,input,redact:value=>jobText(value,secret),startedAt:performance.now(),startedEpoch:Date.now(),
    submittedAt:new Date().toLocaleString(),id:null,state:null,progress:null,observedAt:null,terminal:false};
  if(modelTask)Object.assign(detail,{question:detail.redact(submitted.task),session,attachments:submitted.attachments,
    modelTarget:$("model").textContent+" · "+(preferences.endpoint?new URL(preferences.endpoint).origin:"服务端配置")});
  const run=modelTask?beginRunLog(detail,submitted,!!resumeKey):null;
  jobDetails.unshift(detail);selectedJobKey=String(detail.key);latestJobDetail=detail;
  refreshProjectJobs();
  let job;
  try{
    job=await request(resumeKey?"checkpoints/"+resumeKey+"/resume":"jobs/"+name,modelTask?{...submitted,settings:assistantOptions()}:submitted);
  }catch(err){
    detail.clientError="提交失败："+jobText(err.message,secret);
    detail.terminal=true;detail.endedAt=performance.now();
    finishRunLog(run,detail);
    pruneJobDetails();refreshProjectJobs();
    throw Error(detail.clientError);
  }
  detail.id=job.id;
  if(resumeKey)forgetCheckpoint(resumeKey,"已恢复");
  recordJobReconnect(detail);
  if(!replay&&!destination)latest.set(target,detail.key);
  const ownerStillPresent=()=>ownerRecords!=null&&projectRecordsFor(projectId)===ownerRecords;
  const ownerActive=()=>ownerStillPresent()&&currentProjectTabId===projectId;
  if(["agent","optimize"].includes(name)&&!replay&&!destination)detail.canPreview=()=>
    ownerActive()&&!detail.noApply&&latest.get(target)===detail.key&&
    (!targetWindow||targetWindow.tab?.isConnected&&(targetWindow.jobGeneration??0)===windowGeneration)&&
    (name==="optimize"||session===conversation&&submitted.history.length===conversation.length)&&context===jobContext(target);
  detail.settle=()=>{
    if(detail.destinationSettled)return;
    detail.destinationSettled=true;
    finishRunLog(run,detail);
    try{destination?.settled?.(detail);}catch(error){
      detail.clientError=[detail.clientError,"窗口状态更新失败："+jobText(error.message,secret)].filter(Boolean).join("；");
    }
  };
  function finishResult(result){
    const provenance={...owner,submitted_at:detail.submittedAt};
    const raw={name,...submitted,result,job_owner:provenance,
      ...(replay?{replay_of:replay}:{}),...(destination?{analysis_window:destination.metadata}:{})};
    let entry=raw,applied=false;
    try{
      if(!detail.noApply&&name==="agent"&&ownerStillPresent()&&session!==conversation){
        detail.replyOnly=deliverChatReply(projectTabs.get(projectId),session,submitted.task,{...result,attachments:submitted.attachments},notes);
      }else if(!detail.noApply&&ownerActive()&&!replay){
        if(destination){
          if(destination.canApply?.()!==false){
            destination.complete(raw);applied=true;
          }
        }else {
          const current=!busy&&latest.get(target)===detail.key&&(!modelTask||session===conversation)&&
            (!targetWindow||targetWindow.tab?.isConnected&&(targetWindow.jobGeneration??0)===windowGeneration)&&
            context===jobContext(target);
          if(current&&(name!=="agent"||submitted.history.length===conversation.length)){
            const prior=record;
            if(name==="agent")apply(result,notes);else apply(result);
            if(record&&record!==prior){record.job_owner=provenance;entry=record;}
            applied=true;
          }else if(name==="agent"&&session===conversation){
            logTurn(submitted.task,{...result,attachments:submitted.attachments},notes);
            detail.replyOnly=true;
          }
        }
      }
    }catch(error){detail.clientError="结果已完成，显示或上下文检查失败："+jobText(error.message,secret);}
    detail.resultRecord=entry;
    detail.ownerArchiveOnly=!applied;
    if(ownerStillPresent()){
      archive(entry,ownerRecords);
      detail.archiveStatus=applied?"已更新所属实时结果并归档":detail.replyOnly?"已追加回复。原输入已变化或窗口忙，候选仅归档。":"仅保存到所属工程记录，未更改当前设计或窗口";
      if(ownerActive()&&!applied&&!busy)status(detail.archiveStatus);
    }else detail.archiveStatus="原工程已关闭或替换；仅在任务详情中保留可下载结果";
  }
  startJobPolling(detail,finishResult,state=>{
    detail.ownerArchiveOnly=!ownerActive();
    if(name==="agent"&&ownerStillPresent())interruptedChat(projectTabs.get(projectId),detail);
    if(ownerActive()&&!busy){
      if(state.state==="failed")status((jobNames[name]??name)+"失败："+(detail.error||"服务端未提供失败原因")+"（详情见工具 → 后台任务详情）",true);
      else status("后台任务已取消。");
    }
  },()=>{
    if(ownerActive())refreshProjectState();
  });
}

function surfaceProperties() {
  const current = read();
  const s = current.surfaces[selected];
  const panel = info("第 " + (selected+1) + " 面 · 面型、孔径、坐标与膜系");
  const form = document.createElement("form");
  form.innerHTML = `<div class="bar">
    <label>面型 <select name="kind"><option value="standard">标准二次曲面</option><option value="even">偶次非球面</option><option value="odd">一般径向非球面</option><option value="qbfs">Qbfs · 斜率正交</option><option value="qcon">Qcon · 圆锥基底</option><option value="toroidal">柱面 / 环曲面 · Toroidal</option><option value="polynomial">XY 多项式 · Extended Polynomial</option><option value="zernike">Zernike 自由曲面 · Zernike Sag</option><option value="coordinate_break">坐标断点</option></select></label>
    <label id="mirrorLabel"><input type="checkbox" name="is_mirror"> 反射面 (MIRROR)</label>
    <label><span id="baseCurvature">顶点曲率</span> 1/mm <input name="curvature" type="number" step="any" required></label>
    <label>X 旋转半径 mm <input name="radius_x" type="number" step="any" placeholder="∞"></label>
    <label>圆锥系数 <input name="conic" type="number" step="any" required></label>
  </div>
  <p id="toroidHint" class="hint">镜头表半径为 Y 基圆半径。X 留空或填 0 得到沿 X 延伸的柱面。Y 曲率及偶次项全为零时只在 X 方向弯曲。各项按局部 Y 的幂次计，A2 会改变顶点曲率。</p>
  <div id="freeformPanel">
    <div class="bar">
      <label>归一化半径 mm <input name="norm_radius" type="number" min="0.000001" step="any" placeholder="留空按口径或物理坐标"></label>
      <label id="zernikeTypeLabel">Zernike 排序 <select name="zernike_type"><option value="noll">Noll · Zemax Standard (SZERNIKE)</option><option value="fringe">Fringe · Zemax Fringe (FZERNSAG)</option><option value="standard">OSA / ANSI</option></select></label>
    </div>
    <div id="polyPanel">
      <label style="display:block">XY 多项式系数（如 x2y0=1e-4, x0y2=-1e-4, x2y1=5e-6）<textarea name="poly_coeffs" rows="2" style="width:100%" placeholder="x2y0=1e-4, x0y2=-1e-4"></textarea></label>
      <p class="hint">设归一化半径时系数按 u=x/R, v=y/R 计（单位 mm，对齐 Zemax XPOLYNOM）；留空则按物理坐标 x^i·y^j 计，最高 10 阶。</p>
    </div>
    <div id="zernikePanel">
      <label style="display:block">Zernike 矢高系数 mm（按所选排序从第 1 项起，逗号分隔）<textarea name="zernike_coeffs" rows="2" style="width:100%" placeholder="0, 0, 0, 0.001, -0.0005"></textarea></label>
      <p class="hint">有效域为单位圆盘 r ≤ 归一化半径（留空默认取净半口径），最多 66 项。</p>
    </div>
  </div>
  <div class="bar" id="coefficients"></div>
  <div class="bar" id="aperturePanel">
    <label>口径模式 <select name="clear_mode"><option value="fixed">固定净半口径 (fixed)</option><option value="auto">自动口径 (auto)</option></select></label>
    <label>机械半直径 mm <input name="mech" type="number" min="0.000001" step="any" placeholder="留空按元件自动推导"></label>
  </div>
  <fieldset id="surfaceRegions"><legend>孔径与遮光</legend></fieldset>
  <div class="bar" id="coordTransform">
    <label>偏心 X mm <input name="decenter_x_mm" type="number" step="any" required></label>
    <label>偏心 Y mm <input name="decenter_y_mm" type="number" step="any" required></label>
    <label>倾斜 X ° <input name="tilt_x_deg" type="number" step="any" required></label>
    <label>倾斜 Y ° <input name="tilt_y_deg" type="number" step="any" required></label>
    <label>倾斜 Z ° <input name="tilt_z_deg" type="number" step="any" required></label>
    <label>顺序 <select name="tilt_order"><option value="decenter_then_tilt">先偏心后倾斜 (X→Y→Z)</option><option value="tilt_then_decenter">先倾斜后偏心 (Z→Y→X)</option></select></label>
  </div>
  <div class="bar" id="coordReturnPanel">
    <label>坐标返回 <select name="coord_return"><option value="none">无（使用手动偏心/倾斜）</option><option value="orientation">仅恢复姿态</option><option value="orientation_xy">恢复姿态与 XY</option><option value="orientation_xyz">恢复姿态与 XYZ</option></select></label>
    <label>返回目标面号 <input name="return_surface" type="number" min="0" step="1" placeholder="0=全局基准"></label>
  </div>
  <div class="bar" id="coatingBar"><label>界面模型 <select name="coating"><option value="ideal">理想透射</option>
    <option value="fresnel">裸面 Fresnel</option><option value="film">多层薄膜</option></select></label></div>
  <div id="layersPanel">按入射侧到基底的顺序输入。输入常数 n、k 或 COATING.DAT 膜材名。膜材名按波长查表，k 留为 0。
  <table><thead><tr><th>n 或膜材</th><th>厚度 nm</th><th>k</th><th></th></tr></thead><tbody></tbody></table>
  <button type="button" id="addLayer">添加膜层</button></div>
  <p class="hint">普通面的偏心与倾斜仅作用于当前面；反射面将材料设为 mirror（当前仅支持理想反射），同轴奇数次反射后厚度为负；坐标断点会改变后续全部面的局部坐标系，返回目标面号 0 表示全局基准。机械半直径留空时按所属单片或胶合组最大净半口径自动推导。切换面型并应用将清除不适用参数。</p>
  <p role="alert" class="error"></p><button class="primary">应用到镜头数据</button>
  <button name="pickup" type="submit">应用并设置拾取</button>`;
  panel.append(form);
  const f = form.elements;
  const regions = surfaceApertureEditor($("surfaceRegions"),s);
  f.kind.value = ["toroidal", "polynomial", "zernike", "qbfs", "qcon", "coordinate_break"].includes(s.surface_type) ? s.surface_type :
    asphericKeys.some(k => s[k] && +k.slice(1)%2) ? "odd" :
    asphericKeys.some(k => s[k]) ? "even" : "standard";
  if(!["toroidal", "polynomial", "zernike", "qbfs", "qcon", "coordinate_break"].includes(s.surface_type) && asphericKeys.some(key=>ruleFor(current,selected+1,key))) f.kind.value="odd";
  f.radius_x.value=s.radius_x??"";
  f.radius_x.readOnly=!!ruleFor(current,selected+1,"radius_x");
  f.norm_radius.value = s.norm_radius ?? "";
  f.zernike_type.value = s.zernike_type ?? "noll";
  f.poly_coeffs.value = Object.entries(s.poly_coeffs ?? {}).map(([k, v]) => `${k}=${v}`).join(", ");
  f.zernike_coeffs.value = (s.zernike_coeffs ?? []).join(", ");
  f.is_mirror.checked = isMirrorSurface(s);
  f.curvature.value = s.radius == null ? 0 : 1/s.radius;
  f.conic.value = s.conic ?? 0;
  f.clear_mode.value = s.clear_mode ?? "fixed";
  f.mech.value = s.mech ?? "";
  f.decenter_x_mm.value = s.decenter_x_mm ?? 0;
  f.decenter_y_mm.value = s.decenter_y_mm ?? 0;
  f.tilt_x_deg.value = s.tilt_x_deg ?? 0;
  f.tilt_y_deg.value = s.tilt_y_deg ?? 0;
  f.tilt_z_deg.value = s.tilt_z_deg ?? 0;
  f.tilt_order.value = s.tilt_order ?? "decenter_then_tilt";
  f.coord_return.value = s.coord_return ?? "none";
  f.return_surface.value = s.return_surface ?? "";
  f.return_surface.max = String(selected);
  f.coating.value = s.coating ?? "ideal";
  f.curvature.readOnly=!!ruleFor(current,selected+1,"radius");
  f.conic.readOnly=!!ruleFor(current,selected+1,"conic");
  const coeffKeys=["a2",...asphericKeys,"a12","a14",...qKeys];
  for (const key of coeffKeys) {
    const label = document.createElement("label");
    label.innerHTML = key.toUpperCase() + (qKeys.includes(key)?' mm':'') + ' <input type="number" step="any" name="' + key + '" required>';
    $("coefficients").append(label);
    f[key].value = s[key] ?? 0;
    f[key].readOnly=!!ruleFor(current,selected+1,key);
  }
  for(const key of ["radius_x",...coeffKeys]){
    const rule=ruleFor(current,selected+1,key);
    if(rule)f[key].parentNode.append(" · 拾取 S"+rule.source);
  }
  function addLayer(layer = {}) {
    const row = form.querySelector("tbody").insertRow();
    for (const key of ["n","thickness_nm","k"]) {
      const input = document.createElement("input");
      Object.assign(input, {type:key === "n" ? "text" : "number", step:"any", min:"0",
        required:true, value:key === "n" ? layer.material ?? layer.n ?? "" : layer[key] ?? 0});
      row.insertCell().append(input);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "移除";
    remove.onclick = () => row.remove();
    row.insertCell().append(remove);
    update();
  }
  function update() {
    const isCB = f.kind.value === "coordinate_break";
    const usesReturn = isCB && f.coord_return.value !== "none";
    const isMirror = !isCB && f.is_mirror.checked;
    $("mirrorLabel").hidden = isCB;
    f.is_mirror.disabled = isCB || !!ruleFor(current, selected + 1, "n");
    f.curvature.disabled = f.curvature.parentNode.hidden = isCB;
    const toroidal=f.kind.value==="toroidal";
    const isPoly=f.kind.value==="polynomial";
    const isZernike=f.kind.value==="zernike";
    const isFreeform=isPoly || isZernike;
    f.radius_x.disabled=f.radius_x.parentNode.hidden=$("toroidHint").hidden=!toroidal;
    f.pickup.hidden=!toroidal;
    const isQ = ["qbfs","qcon"].includes(f.kind.value);
    $("freeformPanel").hidden = f.norm_radius.disabled = !isFreeform && !isQ;
    f.norm_radius.required = isQ;
    if (isQ && !f.norm_radius.value) f.norm_radius.value = s.clear ?? "";
    $("zernikeTypeLabel").hidden = !isZernike;
    f.zernike_type.disabled = !isZernike;
    $("polyPanel").hidden = !isPoly;
    f.poly_coeffs.disabled = !isPoly;
    $("zernikePanel").hidden = !isZernike;
    f.zernike_coeffs.disabled = !isZernike;
    $("baseCurvature").textContent=toroidal?"Y 基圆曲率":f.kind.value==="qbfs"?"基底曲率":"顶点曲率";
    f.conic.disabled = f.conic.parentNode.hidden = isCB;
    $("aperturePanel").hidden = isCB;
    $("surfaceRegions").disabled = $("surfaceRegions").hidden = isCB;
    f.clear_mode.disabled = isCB;
    f.mech.disabled = isCB;
    for (const key of coeffKeys) {
      f[key].disabled = f[key].parentNode.hidden = isQ ? !qKeys.includes(key) :
        qKeys.includes(key) || isCB || isFreeform || f.kind.value === "standard" ||
        (!toroidal && !asphericKeys.includes(key)) ||
        ((toroidal || f.kind.value === "even") && +key.slice(1)%2 === 1);
    }
    $("coordReturnPanel").hidden = !isCB;
    f.coord_return.disabled = !isCB;
    f.return_surface.disabled = !usesReturn;
    f.return_surface.required = usesReturn;
    for (const key of ["decenter_x_mm","decenter_y_mm","tilt_x_deg","tilt_y_deg","tilt_z_deg","tilt_order"]) {
      f[key].disabled = usesReturn;
    }
    $("coatingBar").hidden = isCB || isMirror;
    f.coating.disabled = isCB || isMirror;
    $("layersPanel").hidden = isCB || isMirror || f.coating.value !== "film";
    for (const input of form.querySelectorAll("tbody input")) input.disabled = $("layersPanel").hidden;
  }
  $("addLayer").onclick = () => addLayer();
  (s.layers ?? []).forEach(addLayer);
  f.kind.onchange = f.is_mirror.onchange = f.coating.onchange = f.coord_return.onchange = update;
  update();
  form.onsubmit = async e => {
    e.preventDefault();
    const isCB = f.kind.value === "coordinate_break";
    const usesReturn = isCB && f.coord_return.value !== "none";
    const isMirror = !isCB && f.is_mirror.checked;
    const layers = !isCB && !isMirror && f.coating.value === "film" ? Array.from(form.querySelectorAll("tbody tr"), tr => {
      const [index, thickness, loss] = tr.querySelectorAll("input");
      const text = index.value.trim();
      const source = Number.isFinite(+text) ? {n:+text} : {material:text};
      return {...source, thickness_nm:thickness.valueAsNumber, k:loss.valueAsNumber};
    }) : [];
    const error=form.querySelector("[role=alert]");
    if (!isCB && !isMirror && f.coating.value === "film" && (!layers.length || layers.some(l => !(l.n > 0 || (l.material && !l.k)) || !l.thickness_nm))) {
      error.textContent = "请输入至少一层正折射率、正厚度的膜层。";
      return;
    }
    if(!isCB && asphericKeys.some(key=>f[key].readOnly && f[key].disabled)){
      error.textContent="此面有求解控制的非球面项，请选择可显示该项的面型。";
      return;
    }
    const isPoly = f.kind.value === "polynomial";
    const isZernike = f.kind.value === "zernike";
    let parsedPoly = {};
    if (isPoly) {
      const raw = f.poly_coeffs.value.trim();
      if (raw) {
        for (const item of raw.split(/[\n,;]+/)) {
          const token = item.trim();
          if (!token) continue;
          const m = token.match(/^([xX]\d+[yY]\d+)\s*[:=]\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)$/); 
          if (!m) { error.textContent = `XY 多项式项「${token}」格式无效，请使用 x2y0=1e-4。`; return; }
          parsedPoly[m[1].toLowerCase()] = Number(m[2]);
        }
      }
    }
    let parsedZernike = [];
    if (isZernike) {
      const raw = f.zernike_coeffs.value.trim();
      if (raw) {
        for (const item of raw.split(/[\s,;]+/)) {
          if (!item) continue;
          const v = Number(item);
          if (!Number.isFinite(v)) { error.textContent = `Zernike 系数「${item}」不是有效数字。`; return; }
          parsedZernike.push(v);
        }
      }
    }
    s.surface_type = isCB ? "coordinate_break" : ["toroidal", "polynomial", "zernike", "qbfs", "qcon"].includes(f.kind.value) ? f.kind.value : "standard";
    s.radius_x = f.radius_x.disabled ? null : f.radius_x.valueAsNumber || null;
    s.norm_radius = !f.norm_radius.disabled && f.norm_radius.value.trim() !== "" ? f.norm_radius.valueAsNumber : null;
    if (!["qbfs","qcon"].includes(s.surface_type)) s.q_count=null;
    s.poly_coeffs = isPoly ? parsedPoly : {};
    s.zernike_type = isZernike ? f.zernike_type.value : "noll";
    s.zernike_coeffs = isZernike ? parsedZernike : [];
    for(const key of coeffKeys)s[key]=f[key].disabled?0:f[key].valueAsNumber;
    s.apertures = isCB ? [] : regions.readRegions();
    s.decenter_x_mm = usesReturn ? 0 : f.decenter_x_mm.valueAsNumber;
    s.decenter_y_mm = usesReturn ? 0 : f.decenter_y_mm.valueAsNumber;
    s.tilt_x_deg = usesReturn ? 0 : f.tilt_x_deg.valueAsNumber;
    s.tilt_y_deg = usesReturn ? 0 : f.tilt_y_deg.valueAsNumber;
    s.tilt_z_deg = usesReturn ? 0 : f.tilt_z_deg.valueAsNumber;
    s.tilt_order = f.tilt_order.value;
    s.coord_return = isCB ? f.coord_return.value : "none";
    s.return_surface = usesReturn ? Number(f.return_surface.value) : null;
    if (isCB) {
      s.radius = null;
      s.conic = 0;
      s.clear = null;
      s.mech = null;
      s.clear_mode = "fixed";
      s.stop = false;
      s.coating = "ideal";
      s.layers = [];
      s.n = null;
    } else {
      if (f.curvature.valueAsNumber !== (s.radius == null ? 0 : 1/s.radius))
        s.radius = f.curvature.valueAsNumber === 0 ? null : 1/f.curvature.valueAsNumber;
      s.conic = f.conic.disabled ? 0 : f.conic.valueAsNumber;
      s.clear_mode = f.clear_mode.value;
      s.mech = f.mech.value.trim() === "" ? null : f.mech.valueAsNumber;
      if (s.clear == null) s.clear = 10;
      if (isMirror) {
        s.n = "mirror";
        s.coating = "ideal";
        s.layers = [];
      } else {
        if (s.n == null || isMirrorSurface(s)) s.n = 1;
        s.coating = f.coating.value;
        s.layers = layers;
        if (s.coating !== "ideal" && current.polarization === "ignore") current.polarization = "unpolarized";
      }
      const hasMirrors = current.surfaces.some(isMirrorSurface);
      if (!Number.isFinite(s.gap) || (!hasMirrors && isLensCoaxial(current) && !(s.gap > 0))) s.gap = 1;
    }
    form.inert=true;
    try {
      const validateLens=current.solves.length || !isLensCoaxial(current) || current.surfaces.some(isMirrorSurface)
        || (current.surfaces.length>=2 && current.surfaces.some(s=>s.surface_type==="toroidal" || isFreeformSurface(s)));
      if(s.apertures.length && !validateLens)await regions.show();
      const result=validateLens ? await request("validate",current) : current;
      if(!form.isConnected || !$("workspaceInfo").open) return;
      remember(read());
      lens=result;
    } catch (e) {
      error.textContent=e.message;
      return;
    } finally {form.inert=false;}
    $("workspaceInfo").close();
    editor();
    resetResults();
    if(e.submitter===f.pickup)solveDialog(current.surfaces.indexOf(s),"radius_x","pickup");
  };
}

function autoApertureDialog() {
  const original = read();
  const panel = info("自动计算净半口径与机械半直径");
  const form = document.createElement("form");
  form.innerHTML = `<p class="hint">按全视场、全波长实光线（含主轴四方位边缘光线）计算各面最大入射高度。光阑面与受求解控制的口径始终受保护。</p>
  <div class="bar">
    <label>计算范围 <select name="scope">
      <option value="all_non_stop">全部非光阑面（并标记为自动口径）</option>
      <option value="auto_only">仅已标为自动口径 (auto) 的面</option>
    </select></label>
    <label>瞳面环数 <input name="rings" type="number" min="3" max="64" step="1" value="12" required></label>
  </div>
  <div class="bar">
    <label>净半口径余量 % <input name="clear_margin_pct" type="number" min="0" max="50" step="any" value="0" required></label>
    <label>净半口径附加 mm <input name="clear_margin_mm" type="number" min="0" max="50" step="any" value="0" required></label>
    <label>机械半直径附加 mm <input name="mech_margin_mm" type="number" min="0" max="50" step="any" value="0.5" required></label>
    <label class="check"><input name="update_mech" type="checkbox" checked> 同步更新元件机械半直径</label>
  </div>
  <div class="bar">
    <button type="submit">预览计算</button>
    <button type="button" id="applyAutoAperture" class="primary" disabled>应用到镜头数据</button>
  </div>
  <p role="alert" class="error"></p>
  <div id="autoAperturePreview"></div>`;
  panel.append(form);
  const f = form.elements, error = form.querySelector(".error");
  const preview = form.querySelector("#autoAperturePreview"), applyBtn = form.querySelector("#applyAutoAperture");
  let pendingLens = null;
  form.oninput = () => { pendingLens = null; applyBtn.disabled = true; };
  form.onsubmit = async e => {
    e.preventDefault();
    error.textContent = "";
    preview.replaceChildren();
    pendingLens = null;
    applyBtn.disabled = true;
    form.inert = true;
    try {
      const args = {
        scope: f.scope.value,
        rings: f.rings.valueAsNumber,
        clear_margin_pct: f.clear_margin_pct.valueAsNumber,
        clear_margin_mm: f.clear_margin_mm.valueAsNumber,
        mech_margin_mm: f.mech_margin_mm.valueAsNumber,
        update_mech: f.update_mech.checked,
      };
      const data = await request("tool/auto_apertures", { lens: original, args });
      pendingLens = data.lens;
      applyBtn.disabled = false;
      analysisTable(
        ["面", "模式", "最大光线半径 mm", "原净半口径 mm", "新净半口径 mm", "原有效机械 mm", "新有效机械 mm", "说明"],
        data.rows.map(r => [
          r.surface + (r.stop ? " (光阑)" : ""),
          r.surface_type === "coordinate_break" ? "CB" : r.clear_mode,
          fmt(r.ray_max_mm, 4),
          fmt(r.old_clear_mm, 4),
          fmt(r.new_clear_mm, 4),
          fmt(r.old_effective_mech_mm, 4),
          fmt(r.effective_mech_mm, 4),
          r.note,
        ]),
        preview,
      );
      if (data.elements?.length) {
        preview.append(reportElement("p", "元件分组：" + data.elements.map(el =>
          `元件 ${el.index} (S${el.surfaces.join("/S")} · 机械半直径 ${fmt(el.mech_mm, 3)} mm)`
        ).join("；")));
      }
    } catch (err) {
      error.textContent = err.message;
    } finally { form.inert = false; }
  };
  applyBtn.onclick = () => {
    if (!pendingLens) return;
    remember(original);
    lens = pendingLens;
    $("workspaceInfo").close();
    editor();
    resetResults();
    status("已应用自动口径与机械半直径，请重新追迹。");
  };
}

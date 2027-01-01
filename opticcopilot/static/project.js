"use strict";

// 手工设置的任务随工程保存，只有镜面结构改变时才移除失去对应关系的面号。
const savedPlans = new Map();

function emptyProjectMemory() {
  return {enabled:true,auto:true,entries:[]};
}
let projectMemory = emptyProjectMemory();

function savePlanDraft() {
  const mode = $("mode").value;
  if (["optimize", "tolerance"].includes(mode))
    savedPlans.set(mode, $("args").value);
  variableLabels();
  if (mode==="optimize" && $("lockLabel").hidden) $("lockPlan").checked=false;
}

function clearPlans() {
  savedPlans.clear();
  $("lockPlan").checked = false;
}

function currentAnalysis() {
  const frequency = $("frequency").valueAsNumber;
  if (!Number.isFinite(frequency) || frequency <= 0)
    throw Error("请输入正的空间频率。");
  return {
    frequency,
    rings: $("rings").valueAsNumber,
    grid: Number($("grid").value),
    with_distortion: true,
  };
}

function projectInput() {
  return {
    format:"opticcopilot.project/1", lens:read(), candidate:candidate ?? null, candidate_plan:candidatePlan,
    candidate_line:candidateLine,candidate_plan_issue:candidatePlanIssue,candidate_context:candidateContext,
    history:conversation, chat_title:chatTitle,saved_chats:savedChats,requirements:requirementsRecord, lock_plan:$("lockPlan").checked && savedPlans.has("optimize"),
    analysis:currentAnalysis(),
    stage3d:projectTabs.get(currentProjectTabId)?.stage3d??null,
    optimize:JSON.parse(savedPlans.get("optimize") ?? "null"),
    zoom:JSON.parse(savedPlans.get("zoom") ?? "null"),
    tolerance:JSON.parse(savedPlans.get("tolerance") ?? "null"),
    line:+$("line").value,
    project_memory:structuredClone(projectMemory),candidate_archive:structuredClone(candidateArchive)
  };
}

function captureProject(input=projectInput()) {
  return request("project",input);
}


const projectTabs=new Map();
let currentProjectTabId=null, nextProjectTabId=0, initialProjectInput=null, initialProjectControls=null, initialProjectWindows=null;
const fixedProjectWindows=["optics","analysis","assistant"];
// These are actual result and editor nodes, not HTML strings or regenerated plots.
const projectTabContents=[
  "rows","sheetBody","chat","changes","comparison","diagnostic","staleAnalysis","stats","layout",
  "legend","quality","qualityHighlights","mtfLegend","mtftitle","log","status","desc","position","windowSamplingState","analysisValidity",
  "layoutMeasurementRows","measurePrompt","layoutMeasurementSummary","spaceRayRows","spaceRayPrompt","spaceRaySummary","chatSearchCount",
];
const projectTabCanvases=["spots","mtf","space"];
function projectTabAttributes(el) {
  return [...el.attributes].filter(a=>a.name!=="id").map(a=>[a.name,a.value]);
}
function applyProjectTabAttributes(el,attributes) {
  for(const a of [...el.attributes])if(a.name!=="id")el.removeAttribute(a.name);
  for(const [name,value] of attributes)el.setAttribute(name,value);
}
function captureProjectControls() {
  const content=projectTabContents.map(id=>$(id)).filter(Boolean);
  const roots=["system",...fixedProjectWindows].map(id=>$(id));
  const elements=[...roots.flatMap(root=>[...root.querySelectorAll("[id]")]),$("editor"),$("name"),$("advanced"),$("goSurface"),$("surfaceGrid"),$("sheetBody")];
  // 站点级模型设置、分析更新偏好和显示列偏好继续共用；不从其他工程复制这些值。
  return [...new Set(elements)].filter(el=>el&& !["model","reasoningEffort","agentLive","guideJob","guideForm","analysisRetention","analysisUpdatePolicy"].includes(el.id)&&
    !content.some(root=>root!==el&&root.contains(el))).map(el=>({
      id:el.id,attributes:projectTabAttributes(el),value:"value" in el?el.value:undefined,
      checked:"checked" in el?el.checked:undefined,
      options:el.tagName==="SELECT"?[...el.childNodes].map(node=>node.cloneNode(true)):null,
      text:!content.includes(el)&&["BUTTON","OUTPUT"].includes(el.tagName)&&!el.childElementCount?el.textContent:undefined,
  }));
}
function applyProjectControls(items) {
  for(const item of items){
    const el=$(item.id);
    if(!el)continue;
    applyProjectTabAttributes(el,item.attributes);
    if(item.options)el.replaceChildren(...item.options.map(node=>node.cloneNode(true)));
    if(item.value!==undefined&&!(el instanceof HTMLInputElement&&el.type==="file"))el.value=item.value;
    if(item.checked!==undefined)el.checked=item.checked;
    if(item.text!==undefined)el.textContent=item.text;
  }
  applyPreferences();
}
function captureProjectWindows() {
  return fixedProjectWindows.map(id=>{
    const win=$(id);
    return {id,jobGeneration:win.jobGeneration??0,attributes:projectTabAttributes(win),title:win.querySelector(".windowTitle strong").textContent,
      tabText:win.tab.textContent,tabAttributes:projectTabAttributes(win.tab),floatGeometry:win.floatGeometry?{...win.floatGeometry}:null,
      scroll:win.querySelector(".windowBody").scrollTop};
  });
}
function applyProjectWindows(items) {
  for(const item of items){
    const win=$(item.id);
    win.jobGeneration=item.jobGeneration??0;
    applyProjectTabAttributes(win,item.attributes);
    win.querySelector(".windowTitle strong").textContent=item.title;
    win.tab.textContent=item.tabText;applyProjectTabAttributes(win.tab,item.tabAttributes);
    if(item.floatGeometry)win.floatGeometry={...item.floatGeometry};else delete win.floatGeometry;
    win.querySelector(".windowBody").scrollTop=item.scroll;
  }
  $("toggleAgent").setAttribute("aria-expanded",String(!$("assistant").hidden));
}
function projectRecordsFor(id) {
  const tab=projectTabs.get(id);
  return !tab?null:id===currentProjectTabId?records:tab.state?.records??null;
}
function newProjectTabMeta() {
  const id=++nextProjectTabId;
  const tab={id,name:"新工程",dirty:false,state:null,latestJobs:new Map(),version:{active:null,checkout:null}};
  projectTabs.set(id,tab);
  return tab;
}
function renderProjectTabs() {
  const strip=$("projectTabStrip");
  strip.replaceChildren();
  for(const tab of projectTabs.values()){
    const group=document.createElement("span"),button=control((tab.name||"未命名工程")+(tab.dirty?" *":"")+
      (tab.terminal?.active?" · 终端":""),()=>guard(()=>switchProjectTab(tab.id))),
      close=control("×",()=>guard(()=>closeProjectTab(tab.id)));
    group.className="projectTab";
    button.setAttribute("role","tab");button.setAttribute("aria-selected",String(tab.id===currentProjectTabId));
    button.classList.toggle("active",tab.id===currentProjectTabId);
    close.setAttribute("aria-label","关闭工程 "+(tab.name||"未命名工程"));
    close.title=close.getAttribute("aria-label");
    group.append(button,close);strip.append(group);
  }
  refreshProjectJobs();
}
function updateProjectTabMeta(dirty) {
  const tab=projectTabs.get(currentProjectTabId);
  if(!tab)return;
  const name=$("name").value.trim()||"未命名工程";
  if(tab.name!==name||tab.dirty!==dirty){tab.name=name;tab.dirty=dirty;renderProjectTabs();}
}
function ensureProjectSwitchAllowed() {
  if(jobDetails.some(detail=>detail.owner.project_id===currentProjectTabId&&!detail.id&&jobPending(detail)))
    throw Error("当前任务提交尚未确认，请稍等再切换工程标签。");
}
function ensureProjectReplacementAllowed() {
  if(projectHasJobs(currentProjectTabId))throw Error("当前工程仍有未结束任务，请等待、取消或明确停止跟踪后再替换。");
}
function ensureProjectCloseAllowed(id) {
  if(projectHasJobs(id))throw Error("此工程仍有未结束任务，请从任务队列查看、取消或明确停止跟踪后再关闭。");
}
function initializeProjectTabs() {
  initialProjectInput=structuredClone(projectInput());
  initialProjectControls=captureProjectControls();
  initialProjectWindows=captureProjectWindows();
  const tab=newProjectTabMeta();currentProjectTabId=tab.id;
  try {
    const empty=readVersionTree().branches.find(branch=>branch.head==null);
    if(empty)tab.version.active=empty.name;
  }catch{ /* 版本库读取失败不阻止建立空白工程。 */ }
  updateProjectTabMeta(hasUnsavedProject());renderProjectTabs();
  $("newProjectTab").onclick=()=>$("new").click();
  $("openProjectTab").onclick=()=>$("loadProject").click();
}
function initialTabData(nextLens=blankDesign) {
  return {...structuredClone(initialProjectInput),lens:structuredClone(nextLens),line:0};
}

// 标签切换只挂起编辑器。校验失败或断网时保留上一次有效恢复草稿。
function suspendProjectTab() {
  const tab=projectTabs.get(currentProjectTabId);
  let signature=null;
  try{signature=projectSignature();}catch{/* 未完成的编辑只保留在当前页面。 */}
  const dirty=signature===null||signature!==savedProjectSignature;
  clearTimeout(projectStateTimer);cancelRecoveryWrite();
  clearTimeout(refreshTimer);++solveRevision;
  // 浏览器将未完成的指数等显示为非空，但 value 为空，必须保留原控件。
  const incomplete=[...$("system").querySelectorAll('input[type="number"]')].filter(el=>el.validity.badInput);
  for(const el of incomplete)el.replaceWith(el.cloneNode());
  const nodes=Object.fromEntries(projectTabContents.filter(id=>$(id)).map(id=>[id,[...$(id).childNodes]]));
  const windows=captureProjectWindows(),dynamic=[...$("desktop").children].filter(win=>!fixedProjectWindows.includes(win.id)),
    tray=[...$("tray").children];
  const canvases=lines.length?Object.fromEntries(projectTabCanvases.map(id=>{
    const canvas=$(id);
    return [id,canvas.getContext("2d").getImageData(0,0,canvas.width,canvas.height)];
  })):{};
  tab.name=$("name").value;tab.dirty=dirty;
  tab.state={conversation,chatTitle,savedChats,incomplete,controls:captureProjectControls(),nodes,windows,dynamic,tray,canvases,
    lens,lines,selected,candidate,candidatePlan,candidateLine,candidatePlanIssue,candidateContext,candidateArchive,candidateProvenance,projectMemory,requirementsRecord,
    record,activeAnalysis,staleLiveAnalysis,liveAnalysisSequence,previous,future,records,offlineCalculationRecords,reportPages,latestJobDetail,
    recordFilters:{...recordFilters},plans:[...savedPlans],sampling:[...windowSampling],
    viewport:{...viewport},camera:{...camera},layoutMeasurement:{...layoutMeasurement},spaceInspection:{...spaceInspection},
    hiddenFields:[...hiddenFields],surfaceRange:surfaceRange?structuredClone(surfaceRange):null,lastSurfaceParameter,
    solves:structuredClone($("rows").solves??[]),sheet:$("sheetTabs").querySelector(".active")?.dataset.sheet??"surfaces",
    chatDraft:$("chat").dataset.draft,chatScroll:$("chatFeed").scrollTop,surfaceScroll:$("surfaceGrid").scrollTop,
    samplingLabel:$("spotSamplingLabel").firstChild.textContent,
    recovery:{savedProjectSignature,currentSignature:signature,recoveryKey,recoveryAttempt:recoveryWritten?lastWrittenSignature:null,recoveryWritten,recoverySuppressedSignature,
      label:$("autosaveState").textContent,detail:$("autosaveState").title,error:$("autosaveState").classList.contains("error")}};
  // Keep event handlers and bitmap nodes alive only in their owner tab.
  for(const id of Object.keys(nodes))$(id).replaceChildren();
  for(const win of dynamic){
    win._stage3dApi?.suspend?.();
    win.remove();
  }
  $("tray").replaceChildren();refreshDockLayout();
}

function clearProjectTabSession() {
  clearTimeout(projectStateTimer);cancelRecoveryWrite();
  savedProjectSignature=null;recoveryKey=null;recoveryAttempt=null;recoveryWritten=false;recoverySuppressedSignature=null;
  discardLiveAnalysisState();closeIndependentAnalyses();
  for(const win of [...$("desktop").children])closeWindow(win);
  records=[];offlineCalculationRecords=[];reportPages=[];latestJobDetail=null;jobDetailView=null;
  Object.assign(recordFilters,{tool:"",lens:"",query:""});
  lines=[];hiddenFields.clear();surfaceRange=null;lastSurfaceParameter="radius";
  Object.assign(layoutMeasurement,{active:false,line:null,start:null,items:[]});
  Object.assign(spaceInspection,{active:false,line:null,selected:null,candidates:[],displayed:[]});
  Object.assign(camera,{yaw:-0.54,pitch:0.31,scale:1});
  Object.assign(viewport,{x:0,y:0,zoom:1});
  if(initialProjectControls)applyProjectControls(initialProjectControls);
  if(initialProjectWindows)applyProjectWindows(initialProjectWindows);
  $("spotSamplingLabel").firstChild.textContent="环数 ";
  for(const id of ["layoutMeasurementRows","spaceRayRows","measurePrompt","spaceRayPrompt"])$(id).replaceChildren();
  $("layoutMeasurementSummary").textContent="尺寸记录（0 项）";
  $("spaceRaySummary").textContent="所选光线记录（未选择）";
  $("spaceRayCandidates").replaceChildren();
  $("editor").classList.remove("collapsed","aspheric");
  $("advanced").checked=false;clearSurfaceRange();
  $("view").value="quality";$("analysis").dataset.plot="both";engineeringOptions("quality");
  $("layoutType").value="section";$("layout").style.display="block";$("space").hidden=true;
  $("analysisValidity").textContent="尚未计算";
  $("toggleAgent").setAttribute("aria-expanded","false");
  refreshDockLayout();
}

function restoreProjectTabState(tab) {
  const state=tab.state;
  if(!state)throw Error("该工程标签没有可恢复的会话状态。");
  currentProjectTabId=tab.id;
  clearProjectTabSession();
  conversation=state.conversation;chatTitle=state.chatTitle;savedChats=state.savedChats;
  // Install the owner arrays before showing any record/panel.
  records=state.records;offlineCalculationRecords=state.offlineCalculationRecords;reportPages=state.reportPages;
  latestJobDetail=state.latestJobDetail;jobDetailView=null;Object.assign(recordFilters,state.recordFilters);
  previous=state.previous;future=state.future;
  savedPlans.clear();for(const [key,value] of state.plans)savedPlans.set(key,value);
  windowSampling.clear();for(const [key,value] of state.sampling)windowSampling.set(key,value);
  lens=state.lens;lines=state.lines;selected=state.selected;
  candidate=state.candidate;candidatePlan=state.candidatePlan;candidateLine=state.candidateLine;candidatePlanIssue=state.candidatePlanIssue;candidateContext=state.candidateContext;
  candidateArchive=state.candidateArchive;candidateProvenance=state.candidateProvenance;
  projectMemory=state.projectMemory;requirementsRecord=state.requirementsRecord;record=state.record;activeAnalysis=state.activeAnalysis;staleLiveAnalysis=state.staleLiveAnalysis;liveAnalysisSequence=state.liveAnalysisSequence;
  Object.assign(viewport,state.viewport);Object.assign(camera,state.camera);
  Object.assign(layoutMeasurement,state.layoutMeasurement);Object.assign(spaceInspection,state.spaceInspection);
  hiddenFields.clear();for(const field of state.hiddenFields)hiddenFields.add(field);
  applyProjectControls(state.controls);
  renderAttachments();
  for(const el of state.incomplete)$(el.id).replaceWith(el);
  for(const [id,nodes] of Object.entries(state.nodes))$(id).replaceChildren(...nodes);
  // Dynamically created engineering labels have no IDs of their own; restore their visibility from this tab’s actual analysis type.
  engineeringOptions($("view").value);
  edgeRows();
  $("count").textContent=$("rows").rows.length+" 个面";
  $("apertureUnit").textContent=$("apertureType").selectedOptions[0].text;
  $("rows").solves=state.solves;surfaceRange=state.surfaceRange;lastSurfaceParameter=state.lastSurfaceParameter;
  $("spotSamplingLabel").firstChild.textContent=state.samplingLabel;
  if(state.chatDraft!==undefined)$("chat").dataset.draft=state.chatDraft;else delete $("chat").dataset.draft;
  if(lines[+$("line").value])registerMtf($("mtf"),lines[+$("line").value].fields);
  else curveData.delete($("mtf"));
  for(const [id,image] of Object.entries(state.canvases))$(id).getContext("2d").putImageData(image,0,0);
  for(const button of $("sheetTabs").querySelectorAll("button[data-sheet]"))button.classList.toggle("active",button.dataset.sheet===state.sheet);
  $("surfaceGrid").hidden=state.sheet!=="surfaces";$("sheetBody").hidden=state.sheet==="surfaces";
  for(const win of state.dynamic)$("desktop").append(win);
  $("tray").append(...state.tray);applyProjectWindows(state.windows);refreshDockLayout();
  for(const win of $("desktop").children)if(!win.hidden)fitWindow(win);
  $("chatFeed").scrollTop=state.chatScroll;$("surfaceGrid").scrollTop=state.surfaceScroll;
  $("undo").disabled=!previous.length;$("redo").disabled=!future.length;
  highlight();variableLabels();paintSurfaceRange();refreshRequirementsState();refreshConversationExports();refreshChatSearch();
  const recovery=state.recovery;
  savedProjectSignature=recovery.savedProjectSignature;recoveryKey=recovery.recoveryKey;
  lastWrittenSignature=recoveryAttempt=recovery.recoveryAttempt;recoveryWritten=recovery.recoveryWritten;recoverySuppressedSignature=recovery.recoverySuppressedSignature;
  recoveryState(recovery.label,recovery.detail,recovery.error);
  if(recoveryWritten){
    try{
      if(localStorage.getItem(recoveryKey)===null){
        recoveryWritten=false;recoveryAttempt=recoverySuppressedSignature=recovery.currentSignature;
        recoveryState("草稿已删除","其他页面的删除已同步；再次修改或主动重试后才保存。");
      }
    }catch(e){recoveryState("草稿存储不可用",e.message,true);}
  }
  renderProjectTabs();refreshProjectState();refreshIndependentAnalyses();tab.state=null;
  if($("rows").querySelector(".solved.pending"))refreshSolves();
  status("已切换工程 · "+$("name").value);
}
async function switchProjectTab(id) {
  if(id===currentProjectTabId)return;
  ensureProjectSwitchAllowed();
  const target=projectTabs.get(id);
  if(!target?.state)throw Error("目标工程标签不存在。");
  const previous=projectTabs.get(currentProjectTabId);
  suspendProjectTab();
  try{restoreProjectTabState(target);}
  catch(e){
    for(const win of target.state?.dynamic??[]){win.tab.remove();win.remove();}
    restoreProjectTabState(previous);throw e;
  }
}
async function openProjectInTab(data,recovered=false) {
  ensureProjectSwitchAllowed();
  const prior=projectTabs.get(currentProjectTabId);
  if(prior)suspendProjectTab();
  const tab=newProjectTabMeta();currentProjectTabId=tab.id;
  try{
    restoreProject(data,recovered);
    if($("workspaceInfo").open)$("workspaceInfo").close();
    renderProjectTabs();
    status("已打开新标签 · "+$("name").value);
  }catch(e){
    projectTabs.delete(tab.id);
    if(prior)restoreProjectTabState(prior);
    throw e;
  }
}
async function closeProjectTab(id) {
  ensureProjectCloseAllowed(id);
  const tab=projectTabs.get(id);
  if(!tab)return;
  const active=id===currentProjectTabId,dirty=active?hasUnsavedProject():tab.dirty;
  if(dirty&&!confirm("关闭「"+(active?$("name").value:tab.name)+"」并放弃未保存的修改？上次有效恢复草稿仍保留。"))return;
  if(tab.terminal?.active&&!confirm("关闭工程会结束这个标签中的交互终端和前台程序。继续关闭？"))return;
  tab.terminal?.dispose();
  if(active)suspendProjectTab();
  for(const win of tab.state?.dynamic??[]){
    if(win.independentAnalysis)win.independentAnalysis.closed=true;
    win._stage3dApi?.dispose?.();
  }
  const ids=[...projectTabs.keys()],index=ids.indexOf(id);
  projectTabs.delete(id);
  if(active){
    if(projectTabs.size){
      const target=projectTabs.get(ids[index+1]??ids[index-1]);
      restoreProjectTabState(target);
    }else{
      const blank=newProjectTabMeta();currentProjectTabId=blank.id;
      restoreProject(initialTabData());
    }
  }
  renderProjectTabs();
}

let savedProjectSignature=null, projectStateTimer=null;
function projectSignature() {
  // 无法组成有效工程数据时，仍当作未保存修改，而不是遗漏无效输入。
  return JSON.stringify(projectInput());
}

function hasUnsavedProject() {
  if (savedProjectSignature===null) return false;
  try { return projectSignature()!==savedProjectSignature; }
  catch { return true; }
}

function refreshProjectState() {
  if (savedProjectSignature===null) return;
  let signature=null;
  try { signature=projectSignature(); } catch { /* 尚有无效输入，不能自动保存。 */ }
  const dirty=signature!==savedProjectSignature, indicator=$("projectState");
  const label=dirty?"未保存":"未修改";
  if (indicator.textContent!==label) indicator.textContent=label;
  indicator.title=dirty?"工程存在未保存的参数、方案或对话":"工程自载入或保存后没有修改";
  indicator.classList.toggle("error",dirty);
  updateProjectTabMeta(dirty);
  scheduleProjectRecovery(signature,dirty);
  refreshIndependentAnalyses();
}

function markProjectSaved(signature,replaced=false) {
  if (signature===undefined) {
    try { signature=projectSignature(); }
    catch { signature=""; } // 新设计保留的旧采样可能仍需填写。
  }
  if(replaced || !recoveryKey) beginProjectRecovery();
  savedProjectSignature=signature;
  refreshProjectState();
}

function confirmProjectReplacement(action) {
  ensureProjectReplacementAllowed();
  return !hasUnsavedProject() || confirm("当前工程有未保存的修改。"+action+"会替换当前工程，继续？");
}

function observeProjectChanges() {
  // 多个同步事件合并为一次，等待控件自身更新完毕。
  const schedule=()=>{
    clearTimeout(projectStateTimer);
    projectStateTimer=setTimeout(refreshProjectState,0);
  };
  for (const type of ["input","change","click","submit"]) document.addEventListener(type,schedule,true);
  window.addEventListener("beforeunload",event=>{
    if (!hasUnsavedProject() && ![...projectTabs.values()].some(tab=>tab.terminal?.active||(tab.id!==currentProjectTabId&&tab.dirty))) return;
    event.preventDefault();
    event.returnValue="";
  });
}

// 自动保存只采用完整工程接口校验后的对象，不包含模型设置、密钥或工具日志。
// 每个工作副本使用独立键；切换设计不会重写另一份草稿或用户磁盘上的工程。
const recoveryPrefix="optic.projectRecovery.";
let recoveryKey=null, recoveryTimer=null, recoveryRevision=0, lastWrittenSignature=null,
  recoveryAttempt=null, recoveryWritten=false, recoveryAvailable=true, recoverySuppressedSignature=null;

function recoveryState(label,detail="",error=false) {
  const el=$("autosaveState");
  el.textContent=label;
  el.title=detail || label;
  el.classList.toggle("error",error);
}

function recoveryDrafts() {
  const items=[];
  for (let i=0;i<localStorage.length;i++) {
    const key=localStorage.key(i);
    if(!key?.startsWith(recoveryPrefix)) continue;
    const raw=localStorage.getItem(key);
    if(raw===null)continue;
    try {
      const entry=JSON.parse(raw);
      if(entry.format!=="opticcopilot.recovery/1" || entry.data?.format!=="opticcopilot.project/1" ||
          typeof entry.data.lens?.name!=="string" || !Number.isFinite(Date.parse(entry.time)))
        throw Error("草稿格式无效。");
      items.push({key,entry,raw});
    } catch {
      items.push({key,raw,error:"此草稿无法读取或格式已损坏。"});
    }
  }
  return items.sort((a,b)=>(b.entry?.time??"").localeCompare(a.entry?.time??""));
}

function refreshRecoveryButton() {
  try {
    let count=0;
    for(let i=0;i<localStorage.length;i++)
      if(localStorage.key(i)?.startsWith(recoveryPrefix)) count++;
    $("projectRecovery").lastChild.textContent="恢复草稿"+(count?" ("+count+")":"");
    recoveryAvailable=true;
  } catch(e) {
    recoveryAvailable=false;
    recoveryState("草稿存储不可用",e.message,true);
  }
}

function cancelRecoveryWrite() {
  clearTimeout(recoveryTimer);
  recoveryRevision++;
}

function beginProjectRecovery() {
  cancelRecoveryWrite();
  // getRandomValues 也适用于没有 https 的本机局域网工作台。
  recoveryKey=recoveryPrefix+Array.from(crypto.getRandomValues(new Uint32Array(4)),
    n=>n.toString(16).padStart(8,"0")).join("");
  recoveryAttempt=null;recoverySuppressedSignature=null;
  recoveryWritten=false;
  recoveryState("自动保存待命","有有效修改时自动保存本浏览器的独立恢复草稿，不替代保存工程。");
  refreshRecoveryButton();
}

function scheduleProjectRecovery(signature,dirty) {
  if(!recoveryKey) return;
  if(!dirty) {
    if(recoveryAttempt!==null || recoveryWritten) cancelRecoveryWrite();
    recoveryAttempt=null;recoverySuppressedSignature=null;
    if(recoveryWritten){
      try { localStorage.removeItem(recoveryKey); recoveryWritten=false; }
      catch(e) { recoveryState("清除草稿失败",e.message,true); return; }
      refreshRecoveryButton();
    }
    if(recoveryAvailable) recoveryState("自动保存待命");
    return;
  }
  if(signature===null) {
    cancelRecoveryWrite();
    recoveryAttempt=null;recoverySuppressedSignature=null;
    recoveryState("输入未完成",recoveryWritten?"保留上次有效草稿；当前无效输入尚未保存。":"尚无有效草稿，需先完成输入。",true);
    return;
  }
  if(signature===recoverySuppressedSignature)return;
  recoverySuppressedSignature=null;
  if(signature===recoveryAttempt) return;
  cancelRecoveryWrite();
  recoveryAttempt=signature;
  const key=recoveryKey, revision=recoveryRevision;
  recoveryState("等待自动保存","停止编辑 1.2 秒后校验并写入恢复草稿。");
  recoveryTimer=setTimeout(async()=>{
    const stillCurrent=()=>{
      if(key!==recoveryKey || revision!==recoveryRevision || !hasUnsavedProject()) return false;
      try { return projectSignature()===signature; } catch { return false; }
    };
    if(!stillCurrent()) return;
    try {
      const data=await captureProject(JSON.parse(signature));
      if(!stillCurrent()) return;
      const time=new Date().toISOString();
      localStorage.setItem(key,JSON.stringify({format:"opticcopilot.recovery/1",time,data}));
      recoveryWritten=true;lastWrittenSignature=signature;
      recoveryState("草稿已保存 "+new Date(time).toLocaleTimeString(),"仅保存在本浏览器；工程文件未被修改。");
      refreshRecoveryButton();
    } catch(e) {
      if(stillCurrent()) recoveryState(e.name==="QuotaExceededError"?"草稿空间不足":"自动保存失败",
        e.message+"；上次有效草稿未被覆盖，可在恢复草稿中重试。",true);
    }
  },1200);
}

function removeRecoveryDraft(item) {
  if(localStorage.getItem(item.key)!==item.raw)
    throw Error("草稿已更新或删除，请刷新列表并重新选择。");
  localStorage.removeItem(item.key);
  if(item.key===recoveryKey){
    cancelRecoveryWrite();
    recoveryWritten=false;
    // 删除恢复草稿不改变当前编辑数据；修改或主动重试后才生成新草稿。
    try { recoveryAttempt=projectSignature(); } catch { recoveryAttempt=null; }
    recoverySuppressedSignature=recoveryAttempt;
    recoveryState("当前草稿已删除","再次修改或主动重试后会自动保存。");
  }else{
    for(const tab of projectTabs.values()){
      const recovery=tab.state?.recovery;
      if(recovery?.recoveryKey!==item.key)continue;
      recovery.recoveryWritten=false;recovery.recoveryAttempt=recovery.recoverySuppressedSignature=recovery.currentSignature;
      recovery.label="草稿已删除";recovery.detail="再次修改或主动重试后会自动保存。";recovery.error=false;
    }
  }
}

function showProjectRecovery() {
  const panel=info("本地工程草稿 · 恢复");
  panel.append("草稿仅保存在本浏览器，恢复后请另存工程文件。");
  const list=document.createElement("div"), message=document.createElement("p"),query=document.createElement("input"),
    count=document.createElement("output"),stateFilter=document.createElement("select");
  query.placeholder="搜索工程名称、时间或状态";
  stateFilter.append(new Option("全部状态","all"),new Option("可读取草稿","valid"),new Option("损坏或不可读","invalid"));
  message.className="error";
  const selected=new Map();
  let drafts=[],visible=[];
  const labelFor=item=>item.error||item.entry.data.lens.name+" · "+new Date(item.entry.time).toLocaleString()+
    (item.key===recoveryKey?" · 当前工作副本":"");
  function selection() {
    if(!selected.size)throw Error("请先勾选草稿。");
    const latest=recoveryDrafts(),rows=latest.filter(item=>selected.has(item.key));
    if(rows.length!==selected.size||rows.some(item=>selected.get(item.key)!==item.raw))
      throw Error("所选草稿已更新或删除，请刷新列表并重新选择。");
    return rows;
  }
  const exportSelected=control("导出选中草稿包",notice(message,()=>{
    const rows=selection();
    if(rows.some(item=>!item.entry))throw Error("选中项含损坏草稿，无法导出为完整工程，请取消勾选损坏项。");
    download({format:"opticcopilot.recovery-bundle/1",drafts:rows.map(item=>item.entry)},"工程恢复草稿包");
    message.textContent="已导出 "+rows.length+" 份实际草稿及原保存时间。";
  }));
  function deleteRows(rows){
    const active=rows.some(item=>item.key===recoveryKey);
    if(!confirm("删除选中的 "+rows.length+" 份本地恢复草稿？"+(active?"包含当前工作副本的草稿；当前编辑内容仍保留。":"")+
      "不会删除任何已导出的工程文件。"))return;
    // 先核对全部原始记录，避免用陈旧选择删除其他页面刚保存的版本。
    if(rows.some(item=>localStorage.getItem(item.key)!==item.raw))
      throw Error("草稿已更新或删除，请刷新列表并重新选择。");
    let removed=0;const failures=[];
    for(const item of rows){
      try{removeRecoveryDraft(item);selected.delete(item.key);removed++;}
      catch(e){failures.push(labelFor(item)+"："+e.message);}
    }
    refreshRecoveryButton();draw();
    message.textContent="已删除 "+removed+" 份草稿。"+(failures.length?" 未删除 "+failures.length+" 份："+failures.join("；"):"");
  }
  const deleteSelected=control("删除选中草稿",notice(message,()=>deleteRows(selection())));
  function updateSelectionCount(){
    const matched=visible.filter(item=>selected.has(item.key)).length;
    count.textContent="匹配 "+visible.length+" / "+drafts.length+" 条 · 已选 "+selected.size+" 条（其中当前筛选 "+matched+" 条）";
    exportSelected.disabled=deleteSelected.disabled=!selected.size;
  }
  const selectMatching=control("勾选全部匹配",()=>{
    visible.forEach(item=>selected.set(item.key,item.raw));draw();
  });
  const clearSelection=control("清除勾选",()=>{selected.clear();draw();});
  panel.append(bar(control("重试当前工程自动保存",()=>{
    if(!hasUnsavedProject()) { message.textContent="当前工程没有未保存修改。"; return; }
    recoveryAttempt=null;recoverySuppressedSignature=null;
    refreshProjectState();
    message.textContent=$("autosaveState").textContent;
  }),control("刷新草稿",()=>{message.textContent="";draw();})),
    bar(query,stateFilter,control("清除筛选",()=>{query.value="";stateFilter.value="all";draw();})),
    bar(selectMatching,clearSelection,count,exportSelected,deleteSelected),
    reportElement("p","支持单条恢复/导出或勾选批量导出 JSON 备份；损坏草稿仅支持清理。"),
    message,list);
  function draw(){
    list.replaceChildren();
    try {drafts=recoveryDrafts();}
    catch(e) {message.textContent=e.message;drafts=[];visible=[];selected.clear();updateSelectionCount();return;}
    const current=new Map(drafts.map(item=>[item.key,item.raw]));
    let changed=0;
    for(const [key,raw] of selected)if(!current.has(key)||current.get(key)!==raw){selected.delete(key);changed++;}
    if(changed)message.textContent=changed+" 份已选草稿已更新或删除，已取消其勾选，请重新核对。";
    const q=query.value.trim().toLocaleLowerCase();
    visible=drafts.filter(item=>(stateFilter.value==="all"||(stateFilter.value==="valid")===!!item.entry)&&
      (labelFor(item)+" "+(item.entry?.time??"")).toLocaleLowerCase().includes(q));
    if(!visible.length)list.append(drafts.length?"没有匹配的恢复草稿。":"没有恢复草稿。");
    for (const item of visible) {
      const {key,entry,raw}=item,row=document.createElement("div"),label=document.createElement("label"),
        check=document.createElement("input");
      row.className="bar";check.type="checkbox";check.checked=selected.has(key);
      label.className="inline";label.append(check,labelFor(item));
      check.onchange=()=>{if(check.checked)selected.set(key,raw);else selected.delete(key);updateSelectionCount();};
      row.append(label);
      if(entry) row.append(
        control("恢复",()=>guard(async()=>{
          message.textContent="";
          try {
            if(localStorage.getItem(key)!==raw)throw Error("草稿已更新或删除，请刷新列表并重新选择。");
            ensureProjectSwitchAllowed();
            const data=await request("project",entry.data);
            await openProjectInTab(data,true);
            $("workspaceInfo").close();
            status("已恢复本地草稿 · 请保存完整工程");
          }catch(e){message.textContent=e.message;}
        })),
        control("导出工程",notice(message,()=>{
          if(localStorage.getItem(key)!==raw)throw Error("草稿已更新或删除，请刷新列表。");
          download(entry.data,entry.data.lens.name+".optic");
        }))
      );
      row.append(control("删除草稿",notice(message,()=>deleteRows([item]))));
      list.append(row);
    }
    updateSelectionCount();
  }
  query.oninput=stateFilter.onchange=draw;
  draw();
}

function restoreProject(data,recovered=false) {
  ensureProjectReplacementAllowed();
  const tab=projectTabs.get(currentProjectTabId);
  if(tab)tab.version={active:null,checkout:null};
  clearProjectTabSession();
  clearChat(true); clearPlans();
  if(tab)tab.stage3d=data.stage3d??null;
  projectMemory=structuredClone(data.project_memory ?? emptyProjectMemory());
  candidateArchive=structuredClone(data.candidate_archive ?? []);
  requirementsRecord=data.requirements ?? null;
  refreshRequirementsState();
  previous = []; future = []; selected = 0;
  lens = data.lens;
  resetResults();
  switchSheet("surfaces");
  $("frequency").value = data.analysis.frequency;
  $("grid").value = data.analysis.grid;
  $("rings").value = data.analysis.rings;
  for (const key of ["optimize","tolerance","zoom"]) {
    if (data[key]) savedPlans.set(key, JSON.stringify(data[key],null,2));
  }
  editor();
  updateSelectors(lens);
  $("line").value = $("spotRefWave").value = data.line;
  $("lockPlan").checked = data.lock_plan && hasDesignVariables(data.optimize);
  chatTitle=data.chat_title??"";savedChats=structuredClone(data.saved_chats??[]);
  for (const turn of data.history) logTurn(turn.task,{...turn,actions:[]});
  refreshConversationExports();
  setCandidate(data.candidate,data.candidate_plan,null,null,data.candidate_line,data.candidate_plan_issue,data.candidate_context);
  $("mode").value = data.candidate ? "continue" : "agent";
  updateMode();
  status("已载入工程 · "+lens.name);
  if(recovered){
    beginProjectRecovery();
    savedProjectSignature=""; // 恢复的是尚未保存的工作副本，不能标作已保存工程。
    refreshProjectState();
  } else markProjectSaved(undefined,true);
}

function projectFiles() {
  observeProjectChanges();
  $("projectRecovery").onclick=showProjectRecovery;
  window.addEventListener("storage",event=>{
    if(event.key===null || event.key.startsWith(recoveryPrefix)) refreshRecoveryButton();
  });
  $("saveProject").onclick = () => guard(async () => {
    const input=projectInput(), signature=JSON.stringify(input);
    const data = await captureProject(input);
    download(data,data.lens.name+".optic");
    markProjectSaved(signature);
  });
  $("loadProject").onclick = () => $("projectFile").click();
  $("projectFile").onchange = () => guard(async () => {
    const file = $("projectFile").files[0];
    if (!file) return;
    $("projectFile").value = "";
    ensureProjectSwitchAllowed();
    const restored=await request("project", JSON.parse(await file.text()));
    await openProjectInTab(restored);
  });
  $("exportCsv").onclick = () =>
    guard(() => {
      if (!lines.length) throw Error("请先运行追迹与分析。");
      const directional=lines.some(line=>line.paraxial_axes);
      const data = [
        [
          "波长 nm",
          "视场 °",
          "通过",
          "发射",
          "入瞳 mm", "透过通量", "最大半径 μm", "主光线角 °",
          "RMS μm",
          "R80 μm",
          "畸变 %",
          "频率 lp/mm",
          "MTF T",
          "MTF S",
          "RMS X μm", "RMS Y μm",
          ...(directional?["XZ 有效焦距 mm","XZ 后焦距 mm","YZ 有效焦距 mm","YZ 后焦距 mm","XZ 近轴像距 mm","YZ 近轴像距 mm"]:[]),
        ],
      ];
      for (const line of lines) {
        for (const f of line.fields) {
          data.push([
            line.wavelength_nm,
            f.field_deg,
            f.arrived,
            f.launched,
            line.epd_mm, f.mean_intensity, f.geo_um, f.chief?.angle_deg,
            f.rms_um,
            f.ee80_um,
            f.distortion_pct,
            f.mtf?.T.at_lp_mm,
            f.mtf?.T.value,
            f.mtf?.S.value,
            f.rms_x_um, f.rms_y_um,
            ...(directional?[line.paraxial_axes?.x.efl_mm,line.paraxial_axes?.x.bfl_mm,
              line.paraxial_axes?.y.efl_mm,line.paraxial_axes?.y.bfl_mm,
              line.paraxial_axes?.x.image_distance_mm,line.paraxial_axes?.y.image_distance_mm]:[]),
          ]);
        }
      }
      const csv = data.map((row) => row.join(",")).join("\r\n");
      saveBlob(
        new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }),
        lens.name + ".csv",
      );
    });
  const fileInput = $("externalFile");
  const form = $("nativeForm");
  if ($("nativeSettings")) $("nativeSettings").onclick = () => $("nativeDialog").showModal();
  $("nativeCancel").onclick = () => $("nativeDialog").close();
  $("nativeOp").onchange = () => {
    const op = $("nativeOp").value;
    const detector = op === "detector";
    const timed = op === "hammer" || op === "global";
    const analysis = !detector && !timed && op !== "optimize";
    for (const el of form.querySelectorAll("[name]")) {
      const enabled = {
        surface: op === "surface",
        hx: op === "spot", hy: op === "spot", rings: op === "spot", seconds: timed,
        detector, scatter:detector, polarization:detector, split:detector,
        field: analysis && !["spot","report","surface","transmission"].includes(op),
        wavelength: analysis && !["report","surface","transmission"].includes(op),
        frequency: op === "focus_mtf" || op === "huygens_mtf",
        grid: analysis && !["spot","ray_fan","pupil_map","surface"].includes(op),
      };
      el.disabled = el.parentElement.hidden = op === "catalog" || !enabled[el.name];
    }
  };
  $("nativeOp").onchange();
  form.elements.split.onchange = () => {
    if (form.elements.split.value === "1") form.elements.polarization.value = "1";
  };
  form.elements.polarization.onchange = () => {
    if (form.elements.polarization.value === "0") form.elements.split.value = "0";
  };
  form.onsubmit = event => {
    event.preventDefault();
    fileInput.accept = ".zmx,.zos";
    fileInput.dataset.engine = "zemax";
    $("nativeDialog").close();
    fileInput.click();
  };
  $("importOs").onclick = () => {
    fileInput.accept = ".zmx,.seq,.len";
    fileInput.dataset.engine = "os";
    fileInput.click();
  };
  fileInput.onchange = () =>
    guard(async () => {
      const file = fileInput.files[0];
      if (!file) return;
      fileInput.value = "";
      const engine = fileInput.dataset.engine;
      const suffix = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
      showSide(true);
      status("正在读取 " + file.name);
      $("download").disabled = true;
      $("log").replaceChildren();
      const query = new URLSearchParams({extension:suffix});
      if (engine === "zemax") {
        const options = {operation:$("nativeOp").value};
        for (const [key, value] of new FormData(form)) options[key] = Number(value);
        query.set("options", JSON.stringify(options));
      }
      const result = await request(
        "exchange/" + engine + "?" + query,
        file,
      );
      if (result.candidate_zos) {
        const bytes = Uint8Array.from(atob(result.candidate_zos), c => c.charCodeAt(0));
        delete result.candidate_zos;
        const button = document.createElement("button");
        button.textContent = "下载优化副本 .zos";
        button.onclick = () => saveBlob(new Blob([bytes]), file.name + ".optimized.zos");
        $("log").append(button);
      }
      record = { name: file.name + "." + engine, options: JSON.parse(query.get("options")), result };
      $("download").disabled = false;
      status(
        file.name +
          (engine === "zemax"
            ? " · OpticStudio · " + $("nativeOp").selectedOptions[0].text
            : " · OS Optics 导入报告"),
      );
      if (engine === "os") {
        const save = document.createElement("button");
        save.textContent = "保存 OS Optics 项目";
        save.onclick = () => download(result.project, file.name + ".project");
        $("log").append(save);
      }
      if (result.spot || result.detector) {
        drawNativeTrace(file.name, record.options, result);
        return;
      }
      if (result.analysis_ids) {
        installedAnalyses(file, suffix, result.analysis_ids);
        return;
      }
      const pre = document.createElement("pre");
      pre.textContent = JSON.stringify(
        engine === "os" ? result.report : result,
        null,
        2,
      );
      $("log").append(pre);
    });
}

// Optional workspace artifacts use the existing snapshot/report/record formats.
// They are historical evidence, not executable project input or server task IDs.
function workspaceRecord(item) {
  const result=structuredClone(item);
  if(result.job_owner)result.job_owner=exportValue("job_owner",result.job_owner);
  return result;
}
function workspaceSnapshot(win) {
  return {
    title:win.tab.textContent,analysis:win.snapshotAnalysis,created_at:win.snapshotCreated,
    imported_from:win.snapshotImportedFrom,conditions:structuredClone(win.snapshotConditionRows),
    graphs:structuredClone(win.snapshotGraphs),visible_text:win.snapshotText,
    calculation:workspaceRecord(win.snapshotRecord),minimized:win.hidden
  };
}
function workspaceLiveSnapshot(item,source,title,view,win) {
  const visible=!win.hidden&&source.getClientRects().length;
  return {title:title+" · 会话归档",analysis:title,created_at:new Date().toISOString(),
    calculation:workspaceRecord(item),conditions:graphConditionRows(item,title),
    graphs:visible?analysisGraphImages(source,view,title):[],
    visible_text:visible?source.innerText:"归档时窗口收起或未显示；仅保留实际计算记录。",
    minimized:win.hidden};
}
function captureWorkspaceArchive() {
  const snapshots=[...$("desktop").children].filter(win=>win.classList.contains("snapshot")&&win.tab?.isConnected&&win.snapshotRecord).map(workspaceSnapshot);
  const primary=$("analysis");
  if(primary.tab?.isConnected){
    if(activeAnalysis) snapshots.push(workspaceLiveSnapshot(activeAnalysis,displayedAnalysis(),primary.tab.textContent,$("view").value,primary));
    else if(staleLiveAnalysis) snapshots.push(workspaceLiveSnapshot(staleLiveAnalysis.record,$("staleAnalysis"),staleLiveAnalysis.title+" · 旧结果",null,primary));
  }
  const live_analyses=independentWindows().map(captureIndependentSession);
  return {format:"opticcopilot.workspace/1",captured_at:new Date().toISOString(),
    records:records.map(({time,item})=>({time,item:workspaceRecord(item)})),
    offline_records:offlineCalculationRecords.map(({time,item,source,imported_from})=>({time,item:workspaceRecord(item),source,imported_from})),
    snapshots,live_analyses,attachments:reportPages.map(page=>{
      const attachment=structuredClone(reportAttachment(page));
      if(attachment.calculation)attachment.calculation=workspaceRecord(attachment.calculation);
      return attachment;
    })};
}
async function prepareWorkspaceArchive(data,filename) {
  if(data?.format!=="opticcopilot.workspace/1"||typeof data.captured_at!=="string"||
      !Number.isFinite(Date.parse(data.captured_at))||
      !["records","offline_records","snapshots","attachments"].every(key=>Array.isArray(data[key])))
    throw Error("工作会话附件格式无效。");
  const archived=[...data.records,...data.offline_records].map((row,i)=>{
    if(!row||!validArchivedCalculation(row.item)||(row.time!=null&&typeof row.time!=="string")||
      (row.source!=null&&typeof row.source!=="string")||(row.imported_from!=null&&typeof row.imported_from!=="string"))
      throw Error("会话记录 "+(i+1)+" 格式无效。");
    return {item:row.item,time:row.time??null,source:filename,imported_from:row.imported_from??row.source??"原工作会话"};
  });
  if(data.attachments.length>9)throw Error("工作会话报告附件超过九项。");
  const snapshots=await validateSnapshotEntries(data.snapshots);
  if(snapshots.some(row=>row.minimized!=null&&typeof row.minimized!=="boolean"))throw Error("会话快照窗口状态无效。");
  const attachments=await validateReportAttachments(data.attachments,filename);
  const live_analyses=await validateIndependentSessions(data.live_analyses??[]);
  return {archived,snapshots,attachments,live_analyses,captured_at:data.captured_at,filename};
}
function restoreWorkspaceArchive(prepared) {
  // Only a newly opened tab receives this archive. Imported historical results
  // remain separate from actionable live calculation records.
  for(const entry of prepared.archived)offlineCalculationRecords.push(entry);
  prepared.attachments.forEach(attachment=>reportPages.push(restoreImportedReportAttachment(attachment)));
  for(const entry of prepared.snapshots){
    const win=restoreArchivedSnapshot(entry,prepared.filename);
    if(entry.minimized)closeWindow(win,true);
  }
  for(const item of [...prepared.live_analyses].sort((a,b)=>a.z-b.z))restoreIndependentSession(item);
  refreshDockLayout();
}

async function exportProjectPackage(includeWorkspace=false, converted=null) {
  if(!confirm("导出可移植工程包将包含完整工程（含对话、候选档案）及所引用的原始外部 AGF、膜系文件。"+
    (includeWorkspace?"本次还归档当前标签的计算记录、真实分析图、固定快照及报告附件；不包含后台任务访问标识、其他工程或模型密钥。":"")+
    "仅在本机下载，请按授权保管。继续？"))return;
  const workspace=includeWorkspace?captureWorkspaceArchive():null;
  const project=converted??await captureProject();
  const response=await fetch("/api/project-package/export",{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(workspace?{project,workspace}:project)
  });
  if(!response.ok){
    const data=await response.json();
    throw Error(typeof data.detail==="string"?data.detail:JSON.stringify(data.detail));
  }
  saveBlob(await response.blob(),project.lens.name.replace(/[\\/:*?"<>|]/g,"_")+(workspace?".workspace.optic.zip":".optic.zip"));
  status(workspace?"已导出完整工程工作会话 ZIP":"已导出工程及引用材料的可移植 ZIP");
}

function openProjectPackage() {
  const picker=document.createElement("input");
  picker.type="file";picker.accept=".zip,application/zip";
  picker.onchange=()=>guard(async()=>{
    const file=picker.files[0];
    if(!file)return;
    const review=await request("project-package/import",file);
    const panel=info("可移植工程包 · 恢复核对");
    panel.append(reportElement("p","工程："+review.project_name+" · SHA-256："+review.package_sha256.slice(0,16)+"…"),
      reportElement("small","预览仅校验不修改当前工程；外部同名 AGF 拒绝覆盖，不同膜材改用独立字节存档引用。"));
    panel.append(reportTable(["来源标识","引用材料","SHA-256","状态","说明"],review.dependencies.map(dep=>[
      dep.key,dep.codes.join(" · "),dep.sha256,
      {present:"已存在且匹配",restore:"需恢复原始附件",blocked:"阻塞"}[dep.status],
      dep.error??(dep.scoped_alias?"使用内容寻址膜系存档":"")
    ])));
    if(review.rewrites.length)panel.append("需要显式转换的当前工程、待审与档案镜头膜材引用",
      reportTable(["原引用","同字节存档引用"],review.rewrites.map(row=>[row.before,row.after])));
    if(!review.ready)panel.append("存在阻塞项；不会修改工程或安装附件。");
    let prepared=null;
    const include=document.createElement("input");include.type="checkbox";include.checked=true;
    if(review.workspace){
      prepared=await prepareWorkspaceArchive(review.workspace,file.name);
      const label=document.createElement("label");
      label.append(include," 同时恢复归档工作会话");
      panel.append(bar(label),"原归档时间："+prepared.captured_at+" · "+prepared.archived.length+" 条历史记录 · "+prepared.snapshots.length+" 个固定快照 · "+prepared.attachments.length+" 个报告附件 · "+prepared.live_analyses.length+" 个可恢复的分析窗口。",
        reportElement("small","历史图文只读恢复。分析窗口保留各自的参数和旧结果，载入时不自动重算。"));
    }
    const apply=control("确认恢复附件并在新标签打开",()=>guard(async()=>{
      ensureProjectSwitchAllowed();
      // Confirm the current editable project can be retained before installing dependencies.
      await captureProject();
      const result=await request("project-package/import?restore=true&expected_package="+
        encodeURIComponent(review.package_sha256)+"&expected_plan="+encodeURIComponent(review.plan_sha256),file);
      await openProjectInTab(result.project);
      if(prepared&&include.checked)restoreWorkspaceArchive(prepared);
      $("workspaceInfo").close();
      status("已验证并载入工程包，恢复独立材料来源 "+result.restored.length+" 项"+
        (prepared&&include.checked?"；已恢复归档工作会话（历史结果为只读）":""));
    }));
    apply.disabled=!review.ready;
    panel.append(bar(apply));
  });
  picker.click();
}

function installedAnalyses(file, suffix, ids) {
  const log = $("log");
  const search = document.createElement("input");
  search.placeholder = "查找分析，如 Spot、MTF、Zernike";
  const select = document.createElement("select");
  select.size = 10;
  const run = document.createElement("button");
  run.textContent = "按原生默认设置执行";
  const filter = () => {
    const matches = ids.filter(id => id.toLowerCase().includes(search.value.trim().toLowerCase()));
    select.replaceChildren(...matches.map(id => new Option(id,id)));
    select.selectedIndex = matches.length ? 0 : -1;
    run.disabled = !matches.length;
  };
  search.oninput = filter;
  filter();
  log.append("本机枚举共 " + ids.length + " 项。各项可用性取决于许可证、系统模式和 ZOS-API 数据接口。每次执行会重新加载所选文件的副本。",search,select,run);
  run.onclick = () => guard(async () => {
    const options = {operation:"installed",analysis_id:select.value};
    const query = new URLSearchParams({extension:suffix,options:JSON.stringify(options)});
    status("OpticStudio · " + select.value);
    const result = await request("exchange/zemax?" + query, file);
    record = {name:file.name + "." + select.value, options, result};
    activeAnalysis = null;
    $("download").disabled = false;
    $("view").value = "study";
    analysisOptions();
    const panel = $("diagnostic"), data = result.installed;
    panel.replaceChildren("OpticStudio · " + file.name + " · " + data.id);
    for (const msg of data.messages) panel.append(" · "+msg.join(" "));
    for (const series of data.series) {
      const labels = series.columns.map(c => Array.isArray(c) ? c.join(" · ") : String(c));
      if (series.index.every(Number.isFinite) && series.index.length <= 16000 &&
          series.index.length*labels.length <= 60000)
        chart(series.description + " / " + (series.axis ?? ""),series.index,
          labels.map((name,i) => ({name,y:series.data.map(row => row[i])})));
      else panel.append("曲线请导出完整 JSON 查看。");
    }
    for (const grid of data.grids) {
      const frame = document.createElement("details");
      const title = document.createElement("summary");
      title.textContent = grid.description + " · " + grid.index.length + " × " + grid.columns.length +
        " · 展开前 50 × 50 个样点";
      const pre = document.createElement("pre");
      pre.textContent = [["Y / X",...grid.columns.slice(0,50)],...grid.data.slice(0,50).map((r,i) =>
        [grid.index[i],...r.slice(0,50)])].map(r => r.join("\t")).join("\n");
      frame.append(title,pre);
      panel.append(frame);
    }
    if (data.text) {
      const text = document.createElement("pre");
      text.textContent = data.text;
      panel.append(text);
    }
    openWindow("analysis","OpticStudio · 原生结果");
    $("analysis").scrollIntoView({block:"nearest"});
    status("已提取原生结果，完整坐标与采样可导出。");
  });
}

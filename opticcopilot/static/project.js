"use strict";

// 手工设置的任务随工程保存，只有镜面结构改变时才移除失去对应关系的面号。
const savedPlans = new Map();

function emptyProjectMemory() {
  return {enabled:false,entries:[]};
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
    history:conversation, requirements:requirementsRecord, lock_plan:$("lockPlan").checked && savedPlans.has("optimize"),
    analysis:currentAnalysis(),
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

let savedProjectSignature=null, projectStateTimer=null;
function projectSignature() {
  // 无法组成有效工程数据时，仍当作未保存修改，而不是遗漏无效输入。
  if ([...$("editor").querySelectorAll('input[type="number"]')].some(input=>input.validity.badInput))
    throw Error("镜头或采样数值尚未填写完整。");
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
  return !hasUnsavedProject() || confirm("当前工程有未保存的修改。"+action+"会替换当前工程，继续？");
}

function rememberBeforeProjectReplacement() {
  let prior;
  try { prior=read(); }
  catch { previous=[]; future=[]; return; } // 已确认离开，未完成的输入无法成为撤销记录。
  remember(prior);
}

function observeProjectChanges() {
  // 多个同步事件合并为一次，等待控件自身更新完毕。
  const schedule=()=>{
    clearTimeout(projectStateTimer);
    projectStateTimer=setTimeout(refreshProjectState,0);
  };
  for (const type of ["input","change","click","submit"]) document.addEventListener(type,schedule,true);
  window.addEventListener("beforeunload",event=>{
    if (!hasUnsavedProject()) return;
    event.preventDefault();
    event.returnValue="";
  });
}

// 自动保存只采用完整工程接口校验后的对象，不包含模型设置、密钥或工具日志。
// 每个工作副本使用独立键；切换设计不会重写另一份草稿或用户磁盘上的工程。
const recoveryPrefix="optic.projectRecovery.";
let recoveryKey=null, recoveryTimer=null, recoveryRevision=0,
  recoveryAttempt=null, recoveryWritten=false, recoveryAvailable=true;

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
  recoveryAttempt=null;
  recoveryWritten=false;
  recoveryState("自动保存待命","有有效修改时自动保存本浏览器的独立恢复草稿，不替代保存工程。");
  refreshRecoveryButton();
}

function scheduleProjectRecovery(signature,dirty) {
  if(!recoveryKey) return;
  if(!dirty) {
    if(recoveryAttempt!==null || recoveryWritten) cancelRecoveryWrite();
    recoveryAttempt=null;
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
    recoveryAttempt=null;
    recoveryState("输入未完成",recoveryWritten?"保留上次有效草稿；当前无效输入尚未保存。":"尚无有效草稿，需先完成输入。",true);
    return;
  }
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
      recoveryWritten=true;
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
    recoveryState("当前草稿已删除","再次修改或主动重试后会自动保存。");
  }
}

function showProjectRecovery() {
  const panel=info("本地工程草稿 · 恢复");
  panel.append("恢复草稿只保存在本浏览器。每个工作副本独立保存，加载新工程仍保持原有草稿。恢复需主动选择，页面启动仍为空白；恢复后需要保存工程文件。");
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
    recoveryAttempt=null;
    refreshProjectState();
    message.textContent=$("autosaveState").textContent;
  }),control("刷新草稿",()=>{message.textContent="";draw();})),
    bar(query,stateFilter,control("清除筛选",()=>{query.value="";stateFilter.value="all";draw();})),
    bar(selectMatching,clearSelection,count,exportSelected,deleteSelected),
    reportElement("p","勾选随搜索保留。批量导出是包含完整工程与原保存时间的 JSON 备份包；单个草稿可直接导出工程文件或恢复。损坏草稿只可清理，不会伪装为有效工程。"),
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
            if(!confirmProjectReplacement("恢复草稿"))return;
            const data=await request("project",entry.data);
            restoreProject(data,true);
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
  clearChat(true); clearPlans();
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
  $("line").value = data.line;
  $("lockPlan").checked = data.lock_plan && hasDesignVariables(data.optimize);
  for (const {task,answer} of data.history) logTurn(task,{answer,actions:[]});
  setCandidate(data.candidate,data.candidate_plan);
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
    const restored=await request("project", JSON.parse(await file.text()));
    if (!confirmProjectReplacement("打开工程")) return;
    restoreProject(restored);
  });
  $("exportCsv").onclick = () =>
    guard(() => {
      if (!lines.length) throw Error("请先运行追迹与分析。");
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
            f.mtf.T.at_lp_mm,
            f.mtf.T.value,
            f.mtf.S.value,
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
  $("nativeSettings").onclick = () => $("nativeDialog").showModal();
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
        frequency: op === "focus_mtf",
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

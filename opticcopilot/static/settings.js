"use strict";

// 模型口令只跟随当前页面的对话请求。配置、记忆和工程各自独立存放。
let modelKey = "", subagentKey = "", serverModel = "";
const defaultBudget = {max_model_requests:0, max_tool_calls:0, max_total_tokens:0, max_wall_seconds:0, max_compute_seconds:0};
const preferences = {
  provider:"", endpoint:"", model:"", planModel:"", subagent_provider:"", subagent_endpoint:"", subagent_model:"",
  progressive_tools:true, budget:{...defaultBudget},
  instructions:"", disabled_tools:[], memory:[], useMemory:false, autoGlobal:false,
  accent:"blue", density:"normal", motion:true, plugins:[], mcpServers:[], shortcuts:{},
  compute_engine:"native", zemax_dir:"", zos_mode:"standalone", zos_instance:0,
  analysisPresets:[], reasoning_effort:"auto", stream:true, terminal:false, system_prompt:"", history_turns:0, modelLimits:{},modelThinking:{},
  ...JSON.parse(localStorage.getItem("optic.preferences") || "{}")
};
function activeComputeEngine(win=null) {
  const localSel=win?.querySelector?.(".zEngineSelect");
  const val=localSel?.value || $("computeEngine")?.value || preferences.compute_engine || "native";
  return ["native","zemax","both"].includes(val) ? val : "native";
}
function syncComputeEngineUI(engine=preferences.compute_engine||"native") {
  const val=["native","zemax","both"].includes(engine) ? engine : "native";
  const top=$("computeEngine");
  if(top){
    top.value=val;
    top.dataset.engine=val;
  }
}
async function syncEngineSettingsFromServer() {
  try{
    const data=await request("engine/settings");
    if(data?.settings){
      const next={
        zemax_dir:data.settings.zemax_dir||"",
        zos_mode:data.settings.zos_mode||"standalone",
        zos_instance:data.settings.zos_instance??0,
      };
      if(!localStorage.getItem("optic.preferences") && data.settings.default_engine){
        next.compute_engine=data.settings.default_engine;
      }
      Object.assign(preferences,next);
      syncComputeEngineUI(preferences.compute_engine);
    }
  }catch{}
}
const shortcutActions={
  save:{label:"保存工程",button:"saveProject",initial:"Mod+s"},
  run:{label:"追迹 / 发送对话",button:"run",initial:"Mod+Enter"},
  undo:{label:"工程撤销",button:"undo",initial:"Mod+z"},
  redo:{label:"工程重做",button:"redo",initial:"Mod+Shift+z"},
  records:{label:"计算记录",button:"recordsBtn",initial:""},
  assistant:{label:"显示 / 隐藏澄光",button:"toggleAgent",initial:""},
  help:{label:"快捷键设置与帮助",button:"keysHelp",initial:""}
};
const shortcutChoices=["","Mod+s","Mod+Enter","Mod+Shift+Enter","Mod+z","Mod+Shift+z",
  ...Array.from({length:9},(_,i)=>"Mod+Shift+"+(i+1))];
function shortcutLabel(key) {
  return key ? key.replace("Mod","Ctrl/⌘").split("+").map(k=>k.length===1?k.toUpperCase():k).join(" + ") : "未设置";
}
function workbenchShortcuts() {
  const used=new Set(), result={};
  for(const [action,item] of Object.entries(shortcutActions)){
    const saved=preferences.shortcuts?.[action];
    const key=shortcutChoices.includes(saved)?saved:item.initial;
    result[action]=key&&!used.has(key)?key:"";
    if(result[action])used.add(key);
  }
  return result;
}
function applyShortcutHints(){
  const bindings=workbenchShortcuts();
  for(const [action,item] of Object.entries(shortcutActions)){
    const button=$(item.button);
    if(button)button.title=item.label+(bindings[action]?" · "+shortcutLabel(bindings[action]):"");
  }
  $("quickSave").title="保存工程"+(bindings.save?" · "+shortcutLabel(bindings.save):"");
}
function handleWorkbenchShortcut(e){
  if(e.defaultPrevented||e.isComposing||e.keyCode===229||e.repeat||e.altKey||
     !(e.ctrlKey||e.metaKey)||e.ctrlKey&&e.metaKey||busy)return;
  const key=e.shiftKey&&/^Digit[1-9]$/.test(e.code)?e.code.slice(-1):e.key.length===1?e.key.toLowerCase():e.key;
  const binding="Mod+"+(e.shiftKey?"Shift+":"")+key;
  const bindings=workbenchShortcuts();
  const action=Object.keys(bindings).find(a=>bindings[a]===binding);
  if(!action)return;
  const target=e.target, editing=target instanceof Element&&!!target.closest("input,textarea,select,[contenteditable]:not([contenteditable='false'])");
  // 工程撤销/重做等快捷键不抢占普通字段的文字编辑；显式保存和编辑器/澄光中的计算键保留。
  if(editing&&action!=="save"&&(action!=="run"||target!==$("args")&&!$("editor").contains(target)))return;
  const button=action==="run"&&target===$("args")?$("launch"):$(shortcutActions[action].button);
  if(!button||button.disabled)return;
  e.preventDefault();
  button.click();
}
function modelKeyForLimits(endpoint,model){
  return JSON.stringify([endpoint.trim().replace(/\/+$/,""),model.trim()||serverModel]);
}
function activeModelKey(){
  return modelKeyForLimits(preferences.endpoint,($("agentMode").value==="plan"&&preferences.planModel)||preferences.model);
}
function updateReasoningOptions(){
  const model=preferences.modelThinking[activeModelKey()],field=$("reasoningEffort");
  const labels={auto:"自动",none:"无",minimal:"极低",low:"低",medium:"中",high:"高",xhigh:"极高",max:"最高",ultra:"超高",on:"开",off:"关"};
  const choices=["auto",...(model?.levels??["low","medium","high"])];
  field.replaceChildren(...choices.map(level=>new Option("思考 · "+labels[level],level)));
  const choice=model?.choice??preferences.reasoning_effort;
  field.value=choices.includes(choice)?choice:"auto";
  field.title=model?.source??"尚未探测，可在模型设置中探测思考等级";
}
const defaultModelLengths={context_window:1000000,max_output_tokens:384000,compaction_percent:80,
  summary_tokens:0,keep_recent_tokens:0};
function limitsFor(key){
  const limits={...defaultModelLengths,output_parameter:"max_tokens"};
  if(preferences.context_chars!=null&&!Object.keys(preferences.modelLimits).length){
    if(preferences.context_chars===0)limits.compaction_percent=0;
    else limits.keep_recent_tokens=Math.ceil(preferences.context_chars/4);
  }
  return {...limits,...preferences.modelLimits[key]};
}
function assistantOptions(memory=preferences.memory,project=projectMemory) {
  const {provider,endpoint,model,subagent_provider,subagent_endpoint,subagent_model,progressive_tools,budget,
    instructions,disabled_tools,useMemory} = preferences;

  const active=useMemory ? memory.filter(m=>m.on).map(m=>m.text):[];
  const project_notes=[];
  if(project.enabled) {
    for(const item of project.entries.filter(m=>m.on)) {
      const reference=item.version ? "；记录版本 "+item.version.id+"（"+item.version.branch+" · "+item.version.lens_name+"）" : "";
      project_notes.push("【项目记忆，适用："+item.scope+reference+"】"+item.text);
    }
  }
  if(active.length+project_notes.length>40 || active.concat(project_notes).reduce((n,m)=>n+m.length,0)>12000)
    throw Error("本次启用的全局与项目记忆合计超过 40 条或 12000 字，请减少启用项。");
  const mode=$("agentMode").value;
  const selected=mode==="plan" && preferences.planModel ? preferences.planModel : model;
  return {provider:provider||null,endpoint,mode,model:selected,
    subagent_provider:subagent_provider||null,subagent_endpoint:subagent_endpoint||"",subagent_model:subagent_model||"",
    progressive_tools:progressive_tools!==false,budget:{...defaultBudget,...(budget||{})},
    instructions,disabled_tools,memory:active,mcp_tools:mcpSelection(),
    auto_memory:[...(useMemory&&preferences.autoGlobal?["global"]:[]),...(project.enabled&&project.auto?["project"]:[])],
    project_notes,memory_scopes:[...(useMemory?["global"]:[]),...(project.enabled?["project"]:[])],
    reasoning_effort:$("reasoningEffort").value,reasoning_mode:preferences.modelThinking[activeModelKey()]?.mode??"effort",
    stream:preferences.stream,terminal:preferences.terminal,system_prompt:preferences.system_prompt,
    history_turns:preferences.history_turns,...limitsFor(modelKeyForLimits(endpoint,selected))};
}
function agentBusy(yes) {
  document.body.classList.toggle("thinking",yes);
  $("orbState").textContent = yes ? "计算中" : "设计助手";
}
function applyPreferences(defaultModel=serverModel) {
  serverModel=defaultModel;
  updateReasoningOptions();
  document.body.dataset.accent=preferences.accent;
  syncComputeEngineUI(preferences.compute_engine);
  document.body.dataset.density=preferences.density;
  document.body.classList.toggle("still",!preferences.motion);
  $("model").textContent=($("agentMode").value==="plan" && preferences.planModel) || preferences.model || serverModel || "未配置模型";
  applyShortcutHints();
}
function storedPreferences(){
  return JSON.parse(localStorage.getItem("optic.preferences")||"{}");
}
function sameGlobalMemory(stored){
  return JSON.stringify(stored.memory??[])===JSON.stringify(preferences.memory)
    && !!stored.useMemory===!!preferences.useMemory && !!stored.autoGlobal===!!preferences.autoGlobal;
}
window.addEventListener("storage",event=>{
  if(event.key!==null&&event.key!=="optic.preferences")return;
  const stored=storedPreferences();
  if(!sameGlobalMemory(stored)){
    preferences.memory=stored.memory??[];
    preferences.useMemory=!!stored.useMemory;
    preferences.autoGlobal=!!stored.autoGlobal;
  }
});
function storePreferences(changes) {
  localStorage.setItem("optic.preferences",JSON.stringify({...storedPreferences(),...changes}));
  Object.assign(preferences,changes);
  applyPreferences();
}
function control(text,action) {
  const button=document.createElement("button");
  button.type="button";
  button.textContent=text;
  button.onclick=action;
  return button;
}
function bar(...items) {
  const div=document.createElement("div");
  div.className="bar";
  div.append(...items);
  return div;
}
function notice(target,action) {
  return async () => {
    target.textContent="";
    try { await action(); }
    catch (e) { target.textContent=e.message; }
    finally { refreshProjectState(); }
  };
}
// 只迁移白名单中的本机操作偏好；不序列化整份 preferences。
const workbenchBackupGroups={
  appearance:"主题、表格密度与动效",
  shortcuts:"工作台快捷键",
  permissions:"澄光内置工具权限",
  columns:"镜头表显示列",
};
function workbenchSettingsBackup() {
  return {format:"opticcopilot.workbench-settings/1",settings:{
    appearance:{accent:preferences.accent,density:preferences.density,motion:preferences.motion},
    shortcuts:workbenchShortcuts(),
    permissions:{disabled_tools:[...new Set(preferences.disabled_tools)].sort()},
    columns:{hidden:[...hiddenSurfaceColumns].sort((a,b)=>a-b).map(index=>({index,title:$("lde").tHead.rows[0].cells[index-1].textContent}))},
  }};
}
function validateBackupGroup(group,value,tools) {
  if(!value||typeof value!=="object"||Array.isArray(value)) throw Error("设置组格式无效。");
  if(group==="appearance"){
    const {accent,density,motion}=value;
    if(!["blue","jade","indigo"].includes(accent)||!["normal","compact","airy"].includes(density)||typeof motion!=="boolean")
      throw Error("主题、表格密度或动效选项不受支持。");
    return {accent,density,motion};
  }
  if(group==="shortcuts"){
    const shortcuts={},used=new Set();
    for(const [action,item] of Object.entries(shortcutActions)){
      if(!Object.hasOwn(value,action)||!shortcutChoices.includes(value[action]))
        throw Error(item.label+"的快捷键缺失或不受支持。");
      const key=value[action];
      if(key&&used.has(key)) throw Error(item.label+"的快捷键重复。");
      if(key) used.add(key);
      shortcuts[action]=key;
    }
    return shortcuts;
  }
  if(group==="columns"){
    const headers=[...$("lde").tHead.rows[0].cells];
    if(!Array.isArray(value.hidden)||value.hidden.some(item=>
      !Number.isInteger(item?.index)||item.index<3||item.index>headers.length||
      item.title!==headers[item.index-1].textContent))
      throw Error("隐藏列与当前表头不匹配，不能迁移。");
    return {hidden:[...new Map(value.hidden.map(item=>[item.index,{index:item.index,title:item.title}])).values()]
      .sort((a,b)=>a.index-b.index)};
  }
  if(!tools) throw Error("当前工具目录不可用，不能核对权限。");
  if(!Array.isArray(value.disabled_tools)||value.disabled_tools.some(name=>typeof name!=="string"))
    throw Error("工具权限列表格式无效。");
  const unknown=value.disabled_tools.filter(name=>!Object.hasOwn(tools,name));
  if(unknown.length) throw Error("当前版本不存在这些工具："+unknown.join("、"));
  return {disabled_tools:[...new Set([...preferences.disabled_tools.filter(name=>!Object.hasOwn(tools,name)),...value.disabled_tools])].sort()};
}
function settingsBackupPanel(form,error) {
  const preview=document.createElement("div"),file=document.createElement("input");
  file.type="file";file.accept=".json,application/json";
  let serial=0;
  form.append(reportElement("p","含外观、快捷键、工具权限与镜头表列；不含模型密钥、记忆与工程数据。"),
    control("导出工作台设置 JSON",notice(error,()=>download(workbenchSettingsBackup(),"工作台设置"))),
    bar("选择设置备份",file),preview);
  file.onchange=notice(error,async()=>{
    const selected=file.files[0],version=++serial;
    file.value="";preview.replaceChildren();
    if(!selected)return;
    const incoming=JSON.parse(await selected.text());
    if(incoming?.format!=="opticcopilot.workbench-settings/1"||!incoming.settings||
       typeof incoming.settings!=="object"||Array.isArray(incoming.settings))
      throw Error("不是本工作台导出的设置备份。");
    let tools=null;
    if(Object.hasOwn(incoming.settings,"permissions")){
      try {tools=await request("tools?agent=true");} catch { /* 仍可迁移不依赖工具目录的设置组。 */ }
    }
    if(version!==serial||!form.isConnected)return;
    const current=workbenchSettingsBackup().settings,choices=[];
    preview.append(reportElement("h3","迁移预览 · "+selected.name),
      reportElement("p","勾选需要导入的设置组："));
    for(const [group,label] of Object.entries(workbenchBackupGroups)){
      if(!Object.hasOwn(incoming.settings,group))continue;
      const block=document.createElement("fieldset");
      block.append(reportElement("legend",label),reportElement("p","当前："+JSON.stringify(current[group])));
      try {
        const value=validateBackupGroup(group,incoming.settings[group],tools);
        const check=document.createElement("input"),line=document.createElement("label");
        check.type="checkbox";
        const unchanged=JSON.stringify(value)===JSON.stringify(current[group]);
        check.disabled=unchanged;
        line.className="inline";line.append(check,unchanged?"与当前设置相同":"采用导入值（替换本组）");
        block.append(reportElement("p","导入："+JSON.stringify(value)),line);
        choices.push({group,value,check});
      } catch(e){block.append(reportElement("p","未通过校验，保留本机设置："+e.message));}
      preview.append(block);
    }
    const unknown=Object.keys(incoming.settings).filter(group=>!Object.hasOwn(workbenchBackupGroups,group));
    if(unknown.length)preview.append(reportElement("p","文件含 "+unknown.length+" 个不支持的设置组，未读取或应用。"));
    if(!choices.length) {preview.append(reportElement("p","没有可迁移的有效设置组。"));return;}
    preview.append(control("应用已勾选的设置组",notice(error,()=>{
      const selected=choices.filter(item=>item.check.checked);
      if(!selected.length)throw Error("尚未勾选要迁移的设置组。");
      const live=workbenchSettingsBackup().settings,changes={};
      let columns=null;
      for(const {group,value} of selected) {
        if(JSON.stringify(live[group])!==JSON.stringify(current[group]))
          throw Error("本机设置已变化，请重新选择备份核对。");
        if(group==="appearance")Object.assign(changes,value);
        else if(group==="shortcuts")changes.shortcuts=value;
        else if(group==="permissions")changes.disabled_tools=value.disabled_tools;
        else columns=value.hidden.map(item=>item.index);
      }
      const applied=selected.filter(item=>item.group!=="columns").map(item=>workbenchBackupGroups[item.group]);
      if(Object.keys(changes).length)storePreferences(changes);
      if(columns!==null){
        try{
          localStorage.setItem(surfaceColumnKey,JSON.stringify(columns));
          hiddenSurfaceColumns=columns;applySurfaceColumns();
          applied.push(workbenchBackupGroups.columns);
        }catch(e){
          preview.replaceChildren(reportElement("p","已迁移："+(applied.join("、")||"无")+"；镜头表显示列写入失败，原设置保留："+e.message));
          return;
        }
      }
      preview.replaceChildren(reportElement("p","已迁移："+applied.join("、")));
      status("工作台设置已迁移，未覆盖其他设置");
    })));
  });
}

function modelLimitFields(label,values){
  const group=document.createElement("fieldset"),hint=document.createElement("small");
  group.className="modelLimits";
  group.append(reportElement("legend",label));
  const fields={};
  for(const [key,title,min] of [["context_window","上下文长度",1],["max_output_tokens","最大输出长度",1],
    ["compaction_percent","自动压缩阈值 (%)",0],["summary_tokens","摘要上限（0 自动）",0],["keep_recent_tokens","保留近期原文",0]]){
    const wrap=reportElement("label",title),field=document.createElement("input");
    field.type="number";field.min=min;field.required=true;field.value=values[key];
    if(key==="compaction_percent")field.max=100;
    field.oninput=()=>{values[key]=field.valueAsNumber;update();};
    fields[key]=field;wrap.append(field);group.append(wrap);
  }
  const wrap=reportElement("label","输出参数"),param=document.createElement("select");
  for(const key of ["max_tokens","max_completion_tokens"])param.add(new Option(key,key));
  param.value=values.output_parameter;
  param.onchange=()=>{values.output_parameter=param.value;};
  wrap.append(param);group.append(wrap,hint);
  function update(){
    const {context_window:window,max_output_tokens:out,compaction_percent:pct,summary_tokens:summary,keep_recent_tokens:recent}=values;
    const trigger=Math.min(window-Math.min(16384,out),Math.max(1,Math.floor(window*pct/100)));
    const error=out>=window?"最大输出必须小于上下文长度":"";
    fields.max_output_tokens.setCustomValidity(error);
    const keep=recent||Math.floor(window/10);
    hint.textContent=error||(!Object.values(values).every(v=>!Number.isNaN(v))?"请填写完整长度":!pct?"自动压缩已关闭":
      "达到 "+trigger.toLocaleString()+" tokens 时压缩 · 保留约 "+(keep<trigger?keep:Math.floor(trigger/2)).toLocaleString()+
      " · 摘要最多 "+Math.min(out,summary||Math.max(1,Math.floor((window-trigger)*.8))).toLocaleString());
  }
  update();
  return group;
}
async function settingsDialog(page,initial="") {
  const panel=info("设置");
  panel.className="panel settings settingsLayout";
  const nav=document.createElement("nav");
  nav.className="settingsNav";
  nav.setAttribute("aria-label","设置分类");
  const navItems=[
    ["engine","tune","分析引擎"],
    ["model","model","模型与协议"],
    ["agent","tune","智能体"],
    ["personal","person","外观与偏好"],
    ["tools","grid","工具权限"],
    ["mcp","plugin","MCP 服务"],
    ["plugins","run","插件管理"],
    ["memory","clock","全局记忆"],
    ["projectMemory","page","项目记忆"],
    ["shortcuts","focus","快捷键"],
    ["backup","save","备份与迁移"],
  ];
  for (const [key,glyph,title] of navItems) {
    const item=document.createElement("button");
    item.type="button";
    item.innerHTML=(typeof icon==="function"?icon(glyph):"")+"<span>"+title+"</span>";
    if (page===key) item.className="active";
    item.onclick=()=>settingsDialog(key);
    nav.append(item);
  }
  const main=document.createElement("div");
  main.className="settingsMain";
  const form=document.createElement("form"), error=document.createElement("p");
  error.className="error";
  main.append(form,error);
  panel.append(nav,main);
  const p=preferences;
  let save;
  if(page==="backup") return settingsBackupPanel(form,error);
  if (page==="engine") {
    form.innerHTML =
      '<label>默认分析引擎<select name="compute_engine">' +
        '<option value="native">Optiland 原生引擎</option>' +
        '<option value="zemax">Zemax 引擎</option>' +
        '<option value="both">Optiland + Zemax</option>' +
      '</select></label>' +
      '<small class="hint">仅影响新窗口。支持 ZOS-API 的分析可单独运行 Zemax 或同时运行两种引擎。连接测试只确认实例可用，分析时还会核对当前工程。</small>' +
      '<fieldset class="modelLimits"><legend>Zemax / OpticStudio 配置</legend>' +
        '<label>Zemax 安装文件夹<input name="zemax_dir" placeholder="例如 C:\\Program Files\\Ansys Zemax OpticStudio 2024 R1.03"></label>' +
        '<small class="hint">填写包含 OpticStudio.exe 与 ZOSAPI.dll 的安装目录（留空则自动从 Windows 注册表查找）。</small>' +
        '<label>ZOS-API 连接方式<select name="zos_mode">' +
          '<option value="standalone">独立后台实例 (Standalone · 自动打开临时副本)</option>' +
          '<option value="extension">交互扩展 (Extension · 连接已打开的 OpticStudio)</option>' +
        '</select></label>' +
        '<label class="zosInstanceRow">交互扩展实例编号<input name="zos_instance" type="number" min="0" step="1" value="0"></label>' +
      '</fieldset>';
    const f=form.elements;
    const instRow=form.querySelector(".zosInstanceRow");
    const syncInst=()=>{instRow.hidden=f.zos_mode.value!=="extension";};
    f.compute_engine.value=p.compute_engine||"native";
    f.zemax_dir.value=p.zemax_dir||"";
    f.zos_mode.value=p.zos_mode||"standalone";
    f.zos_instance.value=String(p.zos_instance??0);
    f.zos_mode.onchange=syncInst;
    syncInst();

    const envBox=document.createElement("div");
    envBox.className="engineEnvStatus";
    envBox.textContent="正在检查本机 Zemax 环境…";
    const testOut=reportElement("p","");
    testOut.className="hint";
    const testBtn=control("测试 Zemax 连接",async()=>{
      testBtn.disabled=true;
      testOut.textContent="正在连接 OpticStudio…";
      try{
        const res=await request("engine/test-zemax",{
          zemax_dir:f.zemax_dir.value.trim(),
          zos_mode:f.zos_mode.value,
          zos_instance:f.zos_mode.value==="extension"?Math.max(0,Number(f.zos_instance.value)||0):null,
        });
        testOut.textContent="连接成功 · OpticStudio "+(res.opticstudio||"")+" · 许可 "+(res.license||"有效")+" · 模式 "+(res.system_mode||"");
      }catch(e){
        testOut.textContent="连接失败："+e.message;
      }finally{
        testBtn.disabled=false;
      }
    });
    const offlineWrap=document.createElement("details");
    offlineWrap.className="engineOfflineDetails";
    offlineWrap.append(
      reportElement("summary","跨机离线复核包（Linux 服务端 / 无本机 OpticStudio 时使用）"),
      bar(
        control("生成 / 导入离线复核包",()=>{
          $("workspaceInfo").close();
          if(typeof openZosCompare==="function") guard(openZosCompare);
        }),
        control("打开原生 .zmx/.zos 文件",()=>{
          $("workspaceInfo").close();
          if($("nativeDialog")) $("nativeDialog").showModal();
        })
      )
    );
    form.append(envBox,bar(testBtn),testOut,offlineWrap);

    request("engine/settings").then(data=>{
      if(!form.isConnected||!data)return;
      if(data.settings){
        if(!f.zemax_dir.value && data.settings.zemax_dir) f.zemax_dir.value=data.settings.zemax_dir;
        f.zos_mode.value=data.settings.zos_mode||f.zos_mode.value;
        f.zos_instance.value=String(data.settings.zos_instance??0);
        syncInst();
      }
      const env=data.environment||{};
      const parts=[
        "服务端系统："+(env.platform||"unknown"),
        "ZOSPy："+(env.zospy||"未安装"),
        env.zemax_dir?(env.zemax_dir_exists?(env.zemax_dll_found?"目录已检测到 ZOSAPI":"目录存在（未检测到 ZOSAPI.dll）"):"目录不存在"):"未指定目录（自动检测）",
      ];
      if(env.restart_required) parts.push("切换目录需重启服务");
      envBox.textContent=parts.join(" · ");
      envBox.dataset.ready=String(!!env.ready);
    }).catch(()=>{envBox.textContent="无法读取服务端引擎状态。";});

    save=async()=>{
      const compute_engine=f.compute_engine.value;
      const zemax_dir=f.zemax_dir.value.trim();
      const zos_mode=f.zos_mode.value;
      const zos_instance=Math.max(0,Number(f.zos_instance.value)||0);
      await request("engine/settings",{
        zemax_dir,
        default_engine:compute_engine,
        zos_mode,
        zos_instance,
      });
      storePreferences({compute_engine,zemax_dir,zos_mode,zos_instance});
      syncComputeEngineUI(compute_engine);
    };
  } else if (page==="model") {
    const providerOptions='<option value="">自动识别</option>'+
      '<option value="openai_compatible">OpenAI Chat Completions</option>'+
      '<option value="openai_responses">OpenAI Responses</option>'+
      '<option value="anthropic">Anthropic Messages</option>'+
      '<option value="gemini">Google Gemini REST</option>';
    form.innerHTML='<label>协议类型<select name="provider">'+providerOptions+'</select></label>'+
      '<label>服务地址<input name="endpoint" type="url" placeholder="http://127.0.0.1:11434/v1"></label>'+
      '<label>模型名称<input name="model" placeholder="填写服务端模型 ID"></label>'+
      '<label>规划模型<input name="planModel" placeholder="留空沿用设计模型"></label>'+
      '<label>API 密钥<input name="secret" type="password" autocomplete="off" placeholder="仅在当前页面有效"></label>'+
      '<small class="hint">更换服务地址时需重填密钥。</small>'+
      '<fieldset class="modelLimits"><legend>并行子 Agent 模型（可选，留空沿用主模型）</legend>'+
      '<label>子 Agent 协议<select name="subagent_provider"><option value="">沿用主模型</option>'+
      '<option value="openai_compatible">OpenAI Chat Completions</option>'+
      '<option value="openai_responses">OpenAI Responses</option>'+
      '<option value="anthropic">Anthropic Messages</option>'+
      '<option value="gemini">Google Gemini REST</option></select></label>'+
      '<label>子 Agent 服务地址<input name="subagent_endpoint" type="url" placeholder="留空沿用主模型地址"></label>'+
      '<label>子 Agent 模型名称<input name="subagent_model" placeholder="留空沿用主模型（建议较快/低价模型）"></label>'+
      '<label>子 Agent API 密钥<input name="subagent_secret" type="password" autocomplete="off" placeholder="独立服务地址时填写，仅当前页面有效"></label>'+
      '<small>独立服务地址不继承主模型密钥、全局记忆和项目记忆。</small></fieldset>';
    const f=form.elements;
    f.provider.value=p.provider||"";
    f.endpoint.value=p.endpoint;
    f.model.value=p.model;
    f.planModel.value=p.planModel;
    f.model.placeholder=serverModel || "填写服务端模型 ID";
    f.secret.value=modelKey;
    f.subagent_provider.value=p.subagent_provider||"";
    f.subagent_endpoint.value=p.subagent_endpoint||"";
    f.subagent_model.value=p.subagent_model||"";
    f.subagent_secret.value=subagentKey;
    const editors=document.createElement("div"),drafts={},thinking={...p.modelThinking};
    let keys=[];
    function showLimits(){
      keys=[modelKeyForLimits(f.endpoint.value,f.model.value)];
      const plan=f.planModel.value.trim(),planKey=modelKeyForLimits(f.endpoint.value,plan);
      if(plan&&keys[0]!==planKey)keys.push(planKey);
      editors.replaceChildren(...keys.map((key,i)=>{
        const [endpoint,name]=JSON.parse(key),model=i?plan:f.model.value.trim();
        const group=modelLimitFields((i?"规划模型":"设计模型")+" · "+(name||"服务端默认"),drafts[key]??=limitsFor(key));
        const note=reportElement("small","");
        function describe(){
          const current=thinking[key];
          if(!current?.source){note.textContent="仅发送极短探测请求，可能产生少量费用";return;}
          const parts=[current.source];
          if(current.levels?.length)parts.push("思考 "+current.levels.join("/"));
          if(current.context_window)parts.push("上下文 "+fmt(current.context_window));
          if(current.max_output_tokens)parts.push("输出 "+fmt(current.max_output_tokens));
          const m=current.modalities;
          if(m){
            const mark=v=>v===true?"✓":v===false?"✗":"?";
            parts.push("图像"+mark(m.image)+" 音频"+mark(m.audio)+" 视频"+mark(m.video));
          }
          note.textContent=parts.join(" · ");
        }
        describe();
        const probe=control("探测模型能力",async()=>{
          if(!f.endpoint.reportValidity())return;
          if(endpoint&&!model){note.textContent="请填写模型名称。";return;}
          probe.disabled=true;note.textContent="正在探测思考等级、长度上限与图像/音频/视频支持…";
          try{
            const found=await request("agent/probe",{provider:f.provider.value||null,endpoint,model,output_parameter:drafts[key].output_parameter},
              endpoint&&f.secret.value.trim()?{"X-Model-Key":f.secret.value.trim()}:{});
            if(!group.isConnected)return;
            const choice=thinking[key]?.choice??p.reasoning_effort;
            thinking[key]={...found,choice:found.levels.includes(choice)?choice:"auto"};
            let updated=false;
            if(found.context_window>0){drafts[key].context_window=found.context_window;updated=true;}
            if(found.max_output_tokens>0){
              drafts[key].max_output_tokens=found.max_output_tokens;
              updated=true;
            }
            if(updated&&drafts[key].max_output_tokens>=drafts[key].context_window)
              drafts[key].max_output_tokens=drafts[key].context_window-1;
            if(updated){showLimits();return;}
            describe();note.textContent+=" · 保存后生效";
          }catch(e){note.textContent=e.message;}
          finally{probe.disabled=false;}
        });
        const reset=control("恢复默认长度",()=>{
          Object.assign(drafts[key],defaultModelLengths);showLimits();
        });
        const row=bar(probe,reset,note);row.style.gridColumn="1/-1";group.append(row);
        return group;
      }));
    }
    f.endpoint.oninput=()=>{ f.secret.value="";showLimits(); };
    f.subagent_endpoint.oninput=()=>{ f.subagent_secret.value=""; };
    f.model.oninput=f.planModel.oninput=showLimits;
    form.append(control("使用服务端配置",()=>{
      f.provider.value=f.endpoint.value=f.model.value=f.planModel.value=f.secret.value="";
      f.subagent_provider.value=f.subagent_endpoint.value=f.subagent_model.value=f.subagent_secret.value="";
      showLimits();
    }),reportElement("p","单位：token（压缩阈值 0 = 关闭，保留原文 0 = 约 10%）。"),editors);
    showLimits();
    function checkHttpUrl(raw,label){
      const url=new URL(raw);
      if (!["http:","https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash)
        throw Error(label+"请输入不含账户、密钥或查询参数的 HTTP(S) 地址。");
    }
    save=()=>{
      const endpoint=f.endpoint.value.trim().replace(/\/+$/,""),model=f.model.value.trim();
      const subagent_endpoint=f.subagent_endpoint.value.trim().replace(/\/+$/,""),subagent_model=f.subagent_model.value.trim();
      if (endpoint) {
        checkHttpUrl(endpoint,"服务地址");
        if (!model) throw Error("请输入模型名称。");
      } else if (f.secret.value) throw Error("输入页面密钥时请同时指定服务地址。");
      if (subagent_endpoint) {
        checkHttpUrl(subagent_endpoint,"子 Agent 服务地址");
        if (!subagent_model) throw Error("指定子 Agent 服务地址时请填写子 Agent 模型名称。");
      } else if (f.subagent_secret.value) throw Error("输入子 Agent 密钥时请同时指定子 Agent 服务地址。");
      const modelLimits={...p.modelLimits};
      for(const key of keys)modelLimits[key]=drafts[key];
      storePreferences({provider:f.provider.value,endpoint,model,planModel:f.planModel.value.trim(),
        subagent_provider:f.subagent_provider.value,subagent_endpoint,subagent_model,
        modelLimits,modelThinking:thinking,context_chars:undefined});
      modelKey=endpoint ? f.secret.value.trim() : "";
      subagentKey=subagent_endpoint ? f.subagent_secret.value.trim() : "";
    };
    $("workspaceInfo").addEventListener("close",()=>{f.secret.value="";f.subagent_secret.value="";},{once:true});
  } else if (page==="agent") {
    form.innerHTML='<label class="inline"><input type="checkbox" name="stream">流式回复（OpenAI / Anthropic / Gemini SSE）</label>'+
      '<label class="inline"><input type="checkbox" name="progressive_tools">按需分层加载光学工具（常驻 4 个核心工具 + 7 个按需领域工具包）</label>'+
      '<small class="hint">同组调用连续 3 次无变化自动停机；运行中可追加、暂停或停止。</small>'+
      '<fieldset class="modelLimits"><legend>执行总预算与停止条件（0 为不限）</legend>'+
      '<label>最大模型请求次数<input type="number" name="max_model_requests" min="0" max="1000" step="1" required></label>'+
      '<label>最大工具调用次数<input type="number" name="max_tool_calls" min="0" max="2000" step="1" required></label>'+
      '<label>最大总 Token 数<input type="number" name="max_total_tokens" min="0" max="50000000" step="1000" required></label>'+
      '<label>墙钟限时（秒）<input type="number" name="max_wall_seconds" min="0" max="86400" step="10" required></label>'+
      '<label>累计数值计算限时（秒）<input type="number" name="max_compute_seconds" min="0" max="86400" step="10" required></label>'+
      '<small>触达上限时自动停机并保留已有候选。</small></fieldset>'+
      '<label>携带历史轮数（0 = 全部）<input type="number" name="history_turns" min="0" max="200" required></label>'+
      '<label>系统提示词 · 补充工作规范<textarea name="system_prompt" rows="8" maxlength="8000" placeholder="例如，评估变焦系统时，逐位置列出最弱视场的 T/S 值和采样条件。"></textarea></label>'+
      '<small class="hint">附加于内置光学规则之后。</small>'+
      '<label class="inline"><input type="checkbox" name="terminal">允许澄光在设计模式申请终端命令</label>'+
      '<small class="hint">每步终端操作均需确认；使用本机服务权限。</small>';
    const poolNote=reportElement("p","并行数值计算池状态查询中…");
    form.append(poolNote);
    request("compute-pool").then(info=>{
      if(!poolNote.isConnected)return;
      poolNote.textContent="并行数值计算池："+(info.mode==="inprocess"?"进程内模式":"进程隔离 ("+info.max_workers+" 槽)")+
        " · 存活 "+info.alive_workers+" · 空闲 "+info.idle_workers+" · 玻璃目录版本 v"+info.catalog_revision;
    }).catch(()=>{if(poolNote.isConnected)poolNote.textContent="";});
    const f=form.elements, b={...defaultBudget,...(p.budget||{})};
    for(const key of ["stream","terminal"]) f[key].checked=p[key];
    f.progressive_tools.checked=p.progressive_tools!==false;
    for(const key of ["history_turns","system_prompt"]) f[key].value=p[key];
    for(const key of Object.keys(defaultBudget)) f[key].value=b[key]??0;
    save=()=>storePreferences({
      stream:f.stream.checked,progressive_tools:f.progressive_tools.checked,terminal:f.terminal.checked,
      system_prompt:f.system_prompt.value.trim(),history_turns:f.history_turns.valueAsNumber,
      budget:{
        max_model_requests:Math.max(0,Math.floor(f.max_model_requests.valueAsNumber||0)),
        max_tool_calls:Math.max(0,Math.floor(f.max_tool_calls.valueAsNumber||0)),
        max_total_tokens:Math.max(0,Math.floor(f.max_total_tokens.valueAsNumber||0)),
        max_wall_seconds:Math.max(0,f.max_wall_seconds.valueAsNumber||0),
        max_compute_seconds:Math.max(0,f.max_compute_seconds.valueAsNumber||0),
      },
    });
  } else if (page==="personal") {
    form.innerHTML='<label>主题色<select name="accent"><option value="blue">光谱蓝</option><option value="jade">孔雀青</option><option value="indigo">靛青</option></select></label>'+
      '<label>表格密度<select name="density"><option value="normal">标准</option><option value="compact">紧凑</option><option value="airy">宽松</option></select></label>'+
      '<label class="inline"><input name="motion" type="checkbox">光球动效</label>'+
      '<label>对澄光的偏好<textarea rows="5" name="instructions" maxlength="2000" placeholder="例如，先列最差视场和不合格项，给出可调整的变量。"></textarea></label>';
    const f=form.elements;
    for (const k of ["accent","density","instructions"]) f[k].value=p[k];
    f.motion.checked=p.motion;
    save=()=>storePreferences({motion:f.motion.checked,accent:f.accent.value,density:f.density.value,instructions:f.instructions.value.trim()});
  } else if (page==="shortcuts") {
    const current=workbenchShortcuts(), inputs={};
    form.append(reportElement("small","Windows/Linux 用 Ctrl，macOS 用 ⌘；组合键不可重复。"));
    for(const [action,item] of Object.entries(shortcutActions)){
      const label=document.createElement("label"), select=document.createElement("select");
      for(const key of shortcutChoices)select.add(new Option(shortcutLabel(key),key));
      select.value=current[action];inputs[action]=select;
      label.append(item.label,select);form.append(label);
    }
    form.append(control("恢复默认快捷键",()=>{
      for(const [action,item] of Object.entries(shortcutActions))inputs[action].value=item.initial;
      error.textContent="";
    }));
    const fixed=document.createElement("p");
    fixed.textContent="固定键：Enter/Shift+Enter 换行 · Esc 取消/收起 · 双击标题栏最大化 · Ctrl/⌘+C 复制选区";
    form.append(fixed);
    save=()=>{
      const shortcuts={},used=new Map();
      for(const [action,item] of Object.entries(shortcutActions)){
        const key=inputs[action].value;
        if(key&&used.has(key))throw Error(item.label+" 与 "+used.get(key)+" 的快捷键重复。");
        if(key)used.set(key,item.label);
        shortcuts[action]=key;
      }
      storePreferences({shortcuts});
    };
  } else if (page==="memory") {
    form.innerHTML='<label class="inline"><input type="checkbox" name="enabled">在新请求中使用勾选的记忆</label><small class="hint">仅保存在本地浏览器。</small>';
    const original=p.memory,items=structuredClone(p.memory);
    const auto=document.createElement("input"),autoLabel=document.createElement("label");
    auto.type="checkbox";auto.checked=!!p.autoGlobal;autoLabel.className="inline";
    autoLabel.append(auto,"自动保存有原话依据的跨工程长期偏好");
    form.append(autoLabel);
    form.elements.enabled.checked=p.useMemory;
    const list=document.createElement("div"),query=document.createElement("input"),enabledOnly=document.createElement("input"),
      usage=document.createElement("output");
    query.placeholder="搜索记忆内容";
    enabledOnly.type="checkbox";
    const enabledLabel=document.createElement("label");enabledLabel.append(enabledOnly,"只看已启用项");
    function updateUsage(){
      const valid=items.filter(i=>i.text.trim()), length=valid.reduce((n,m)=>n+m.text.length,0);
      const countLeft=40-valid.length,charLeft=12000-length;
      usage.textContent="有效 "+valid.length+" / 40 条 · "+length+" / 12000 字 · "+
        (countLeft>=0?"剩余 "+countLeft+" 条":"超出 "+(-countLeft)+" 条")+"、"+
        (charLeft>=0?"剩余 "+charLeft+" 字":"超出 "+(-charLeft)+" 字");
    }
    function draw() {
      list.replaceChildren();
      const q=query.value.trim().toLocaleLowerCase();
      for (const item of items.filter(i=>(!enabledOnly.checked||i.on)&&i.text.toLocaleLowerCase().includes(q))) {
        const on=document.createElement("input"), note=document.createElement("textarea");
        on.type="checkbox"; on.checked=item.on; on.title="启用这条记忆";
        on.onchange=()=>{item.on=on.checked;if(enabledOnly.checked)draw();else updateUsage();};
        note.rows=2; note.value=item.text; note.placeholder="输入偏好、材料限制或常用指标";
        note.oninput=()=>{delete item.source;item.text=note.value;updateUsage();};
        if(item.source)list.append(memoryEvidence(item.source));
        list.append(bar(on,note,control("删除",()=>{items.splice(items.indexOf(item),1);draw();})));
      }
      if(!list.childElementCount)list.append("没有匹配的记忆。");
      updateUsage();
    }
    if (initial || !items.length) items.unshift({on:true,text:initial});
    query.oninput=enabledOnly.onchange=draw;
    form.append(bar(query,enabledLabel,control("清除筛选",()=>{query.value="";enabledOnly.checked=false;draw();}),usage),
      list,control("＋ 新增记忆",()=>{
        items.push({on:true,text:""});query.value="";draw();list.lastChild.querySelector("textarea").focus();
      }));
    draw();
    save=()=>{
      const memory=items.filter(i=>i.text.trim());
      if (memory.length>40 || memory.reduce((n,m)=>n+m.text.length,0)>12000) throw Error("最多 40 条记忆，共 12000 字。");
      if(original!==p.memory||!sameGlobalMemory(storedPreferences()))
        throw Error("全局记忆已更新，请重新打开设置。");
      storePreferences({memory,useMemory:form.elements.enabled.checked,autoGlobal:auto.checked});
    };
  } else if (page==="projectMemory") {
    save=projectMemoryEditor(form,error,initial);
  } else if (page==="mcp") {
    save=await mcpSettings(form,error);
    if(!save)return;
  } else if (page==="tools") {
    const [tools,meta]=await Promise.all([
      request("tools?agent=true").catch(e=>{error.textContent=e.message;}),
      request("toolsets").catch(()=>null),
    ]);
    if (!tools || !form.isConnected) return;
    const packTitles={core:"常驻核心"};
    for(const [name,pack] of Object.entries(meta?.toolsets??{}))packTitles[name]=pack.title;
    const list=document.createElement("div"), search=document.createElement("input"),
      packFilter=document.createElement("select"), count=document.createElement("output");
    list.className="toolList";
    search.className="toolSearch";
    search.placeholder="搜索工具名称或功能";
    packFilter.className="toolPackFilter";
    packFilter.add(new Option("全部分类",""));
    for(const [k,title] of Object.entries(packTitles))packFilter.add(new Option(title,k));
    const toolbar=document.createElement("div");
    toolbar.className="toolToolbar";
    const statusRow=document.createElement("div");
    statusRow.className="toolStatusRow";
    statusRow.append(reportElement("small","勾选允许澄光调用的内置工具（外部工具见 MCP 服务）"),count);
    const entries=[], groups=new Map();
    const shortDesc=raw=>{
      const s=String(raw??"").trim();
      const idx=s.search(/[。！？；]/);
      return idx>0?s.slice(0,idx+1):s;
    };
    function getGroup(toolset,packTitle){
      if(groups.has(toolset))return groups.get(toolset);
      const details=document.createElement("details");
      details.className="toolGroup";
      details.open=true;
      const summary=document.createElement("summary");
      const groupBox=document.createElement("input");
      groupBox.type="checkbox";
      groupBox.title="全选或取消本组";
      const titleEl=reportElement("span",packTitle);
      titleEl.className="toolGroupTitle";
      const groupCount=reportElement("span","");
      groupCount.className="toolGroupCount";
      summary.append(groupBox,titleEl,groupCount);
      const grid=document.createElement("div");
      grid.className="toolGrid";
      details.append(summary,grid);
      list.append(details);
      const g={toolset,details,groupBox,groupCount,grid,items:[]};
      groupBox.onclick=e=>{
        e.stopPropagation();
        const visibleItems=g.items.filter(it=>!it.label.hidden);
        for(const it of visibleItems)it.box.checked=groupBox.checked;
        draw();
      };
      groups.set(toolset,g);
      return g;
    }
    for (const [name,schema] of Object.entries(tools)) {
      const box=document.createElement("input"), label=document.createElement("label");
      const toolset=schema.toolset||"core", packTitle=packTitles[toolset]||toolset;
      const fullDesc=String(schema.description??"").trim();
      box.type="checkbox"; box.value=name; box.checked=!p.disabled_tools.includes(name);
      label.className="toolItem";
      if(fullDesc)label.title=fullDesc;
      const body=document.createElement("span");
      body.className="toolItemBody";
      const nameEl=reportElement("strong",name);
      nameEl.className="toolItemName";
      const descEl=reportElement("span",shortDesc(fullDesc));
      descEl.className="toolItemDesc";
      body.append(nameEl,descEl);
      label.append(box,body);
      const g=getGroup(toolset,packTitle);
      g.grid.append(label);
      const text=name+" "+toolset+" "+packTitle+" "+fullDesc;
      const entry={box,label,text,toolset};
      g.items.push(entry);
      entries.push(entry);
      box.onchange=draw;
    }
    function matching(){
      const q=search.value.trim().toLocaleLowerCase(), pk=packFilter.value;
      return entries.filter(e=>(!pk||e.toolset===pk)&&e.text.toLocaleLowerCase().includes(q));
    }
    function draw(){
      const visible=new Set(matching());
      for(const e of entries){
        e.label.hidden=!visible.has(e);
        e.label.classList.toggle("off",!e.box.checked);
      }
      for(const g of groups.values()){
        const vis=g.items.filter(it=>visible.has(it));
        g.details.hidden=!vis.length;
        const on=vis.filter(it=>it.box.checked).length;
        g.groupCount.textContent=on+" / "+vis.length;
        g.groupBox.checked=vis.length>0&&on===vis.length;
        g.groupBox.indeterminate=on>0&&on<vis.length;
      }
      const totalOn=entries.filter(e=>e.box.checked).length;
      const filtering=Boolean(search.value.trim()||packFilter.value);
      count.textContent=filtering
        ?`已启用 ${totalOn} / ${entries.length} · 当前显示 ${visible.size} 项`
        :`已启用 ${totalOn} / ${entries.length}`;
    }
    function toggle(on){for(const e of matching())e.box.checked=on;draw();}
    toolbar.append(search,packFilter,
      control("启用匹配项",()=>toggle(true)),
      control("关闭匹配项",()=>toggle(false)),
      control("清除",()=>{search.value="";packFilter.value="";draw();}));
    form.append(statusRow,toolbar,list);
    search.oninput=packFilter.onchange=draw;draw();
    save=()=>storePreferences({disabled_tools:entries.filter(e=>!e.box.checked).map(e=>e.box.value)});
  } else return pluginPanel(form,error);
  const submit=document.createElement("button");
  submit.className="primary";
  submit.textContent="保存";
  form.append(submit);
  form.onsubmit=e=>{
    e.preventDefault();
    notice(error,async()=>{await save();$("workspaceInfo").close();status("设置已保存");})();
  };
}

function projectMemoryEditor(form,error,initial="") {
  const original=projectMemory,draft=structuredClone(projectMemory), list=document.createElement("div"),
    enabled=document.createElement("input"), usage=document.createElement("output");
  enabled.type="checkbox";enabled.checked=draft.enabled;
  const enabledLabel=document.createElement("label");
  enabledLabel.className="inline";enabledLabel.append(enabled,"在后续澄光请求中启用本工程的勾选项");
  const auto=document.createElement("input"),autoLabel=document.createElement("label");
  auto.type="checkbox";auto.checked=!!draft.auto;autoLabel.className="inline";
  autoLabel.append(auto,"澄光主动保存有原话依据的工程决定和纠正，允许撤销");
  form.append(enabledLabel,autoLabel,reportElement("small","随当前工程保存；启用项会发给模型，请勿写入密钥。"),usage,list);
  const add=(text="")=>draft.entries.push({on:true,scope:"",text,version:null});
  if(initial || !draft.entries.length) add(initial);
  const populated=()=>draft.entries.filter(item=>item.scope.trim()||item.text.trim()||item.version);
  function updateUsage() {
    const entries=populated();
    const chars=entries.reduce((n,item)=>n+item.scope.length+item.text.length,0);
    usage.textContent="本工程 "+entries.length+" / 40 条 · "+chars+" / 12000 字；全局与项目启用项合计仍限 40 条、12000 字。";
  }
  function draw() {
    list.replaceChildren();
    for(const [i,item] of draft.entries.entries()) {
      const block=document.createElement("fieldset"), title=document.createElement("legend");
      title.textContent="设计决定 "+(i+1);
      const on=document.createElement("input"), scope=document.createElement("input"), text=document.createElement("textarea");
      const onLabel=document.createElement("label"),scopeLabel=document.createElement("label"),textLabel=document.createElement("label");
      on.type="checkbox";on.checked=item.on;onLabel.className="inline";onLabel.append(on,"启用本条");
      scope.value=item.scope;scope.maxLength=2000;scope.placeholder="如 S3 材料限制、变焦位置 A，或整个工程";
      scopeLabel.append("适用范围（必填）",scope);
      text.value=item.text;text.rows=4;text.maxLength=12000;textLabel.append("设计决定与依据（必填）",text);
      on.onchange=()=>{item.on=on.checked;};
      scope.oninput=()=>{delete item.source;item.scope=scope.value;updateUsage();};
      text.oninput=()=>{delete item.source;item.text=text.value;updateUsage();};
      const reference=reportElement("p","");
      const link=control("关联当前已保存版本",notice(error,async()=>{
        const project=await captureProject();
        const context=versionContext(project);
        if(context.state!=="saved") throw Error("请先在版本管理保存当前工程，再关联实际版本。");
        const version=readVersionTree().items.find(v=>v.id===context.id);
        if(!version) throw Error("所选版本已不存在。");
        item.version={id:version.id,branch:version.branch,lens_name:project.lens.name};
        if(form.isConnected) renderReference();
      }));
      const unlink=control("解除版本关联",()=>{item.version=null;renderReference();updateUsage();});
      function renderReference() {
        reference.textContent=item.version ?
          "记录版本："+item.version.id+" · "+item.version.branch+" · "+item.version.lens_name :
          "未关联版本";
        unlink.disabled=!item.version;
        updateUsage();
      }
      renderReference();
      block.append(title,onLabel,scopeLabel,textLabel);
      if(item.source)block.append(memoryEvidence(item.source));
      block.append(reference,bar(link,unlink,
        control("删除本条",()=>{draft.entries.splice(i,1);draw();})));
      list.append(block);
    }
    updateUsage();
  }
  form.append(control("＋ 新增项目决定",()=>{add();draw();list.lastElementChild.querySelector('input:not([type="checkbox"])').focus();}));
  draw();
  return ()=>{
    const entries=populated().map(item=>({...item,scope:item.scope.trim(),text:item.text.trim()}));
    const invalid=entries.findIndex(item=>!item.scope||!item.text);
    if(invalid>=0) throw Error("第 "+(invalid+1)+" 条项目决定需填写适用范围及决定与依据。");
    if(entries.length>40 || entries.reduce((n,item)=>n+item.scope.length+item.text.length,0)>12000)
      throw Error("项目记忆最多 40 条，适用范围与决定共 12000 字。");
    if(projectMemory!==original)throw Error("项目记忆已更新，请重新打开设置。");
    projectMemory={enabled:enabled.checked,auto:auto.checked,entries};
  };
}

const builtInPlugins=[
  {name:"多色成像与能量",steps:[
    {tool:"engineering",args:{kind:"poly_mtf",frequency:100}},
    {tool:"engineering",args:{kind:"fft_sections"}}
  ]},
  {name:"轴上波前与像差",steps:[
    {tool:"wavefront",args:{remove_tilt:true}},{tool:"aberrations",args:{}}
  ]}
];
async function pluginPanel(panel,error) {
  panel.append("分析插件按顺序调用已登记的计算工具。可导入或导出 JSON，不加载外部脚本。");
  panel.onsubmit=e=>e.preventDefault();
  const tools=await request("tools").catch(e=>{error.textContent=e.message;});
  if (!tools || !panel.isConnected) return;
  const allowed=Object.keys(tools).filter(k=>tools[k].requires_lens && !["optimize","substitute","tolerance","tolerance_replay","sensitivity","inverse_sensitivity","tolerance_wizard","scan"].includes(k));
  const upload=document.createElement("input"), list=document.createElement("div");
  upload.type="file"; upload.accept=".json";
  const draw=()=>{
    list.replaceChildren();
    for (const plugin of [...builtInPlugins,...preferences.plugins]) {
      const row=bar(plugin.name,control("运行",notice(error,()=>runPlugin(plugin))),
        control("导出",()=>download(plugin,plugin.name)));
      if (!builtInPlugins.includes(plugin))
        row.append(control("卸载",notice(error,()=>{
          storePreferences({plugins:preferences.plugins.filter(x=>x!==plugin)});draw();
        })));
      list.append(row);
    }
  };
  const preview=document.createElement("div");
  function pluginIssues(data){
    const issues=[];
    if(typeof data?.name!=="string"||!data.name.trim())issues.push("插件名称不能为空。");
    if(!Array.isArray(data?.steps)||!data.steps.length)issues.push("插件需要至少一个步骤。");
    else data.steps.forEach((step,i)=>{
      if(!allowed.includes(step?.tool))issues.push("第 "+(i+1)+" 步：不支持工具 "+String(step?.tool??"未指定")+"。");
      if(!step?.args||typeof step.args!=="object"||Array.isArray(step.args))
        issues.push("第 "+(i+1)+" 步：args 必须为对象。");
    });
    if(typeof data?.name==="string"&&[...builtInPlugins,...preferences.plugins].some(p=>p.name===data.name))
      issues.push("已存在同名插件："+data.name+"。");
    return issues;
  }
  upload.onchange=notice(error,async()=>{
    if (!upload.files.length) return;
    const file=upload.files[0];upload.value="";
    preview.replaceChildren();
    const data=JSON.parse(await file.text());
    const issues=pluginIssues(data);
    const headline=document.createElement("h3");
    headline.textContent="安装预览 · "+(typeof data?.name==="string"?data.name:"未命名插件");
    preview.append(headline);
    if(Array.isArray(data?.steps))analysisTable(["步骤","工具","参数 JSON","支持状态"],data.steps.map((step,i)=>[
      i+1,step?.tool??"",JSON.stringify(step?.args)??"",allowed.includes(step?.tool)&&step?.args&&typeof step.args==="object"&&!Array.isArray(step.args)?"可安装":"不支持或参数格式无效",
    ]),preview);
    if(issues.length){
      const ul=document.createElement("ul");
      for(const issue of issues){const li=document.createElement("li");li.textContent=issue;ul.append(li);}
      preview.append(ul);
    }
    const install=control("确认安装",notice(error,()=>{
      const problems=pluginIssues(data);
      if(problems.length)throw Error(problems.join("；"));
      storePreferences({plugins:[...preferences.plugins,{name:data.name,steps:data.steps}]});
      preview.replaceChildren();draw();
    }));
    install.disabled=issues.length>0;
    preview.append(bar(install,control("取消",()=>preview.replaceChildren())));
  });

  const composer=document.createElement("details"),title=document.createElement("summary");
  title.textContent="从最近的计算创建插件";
  composer.append(title);
  const recent=records.filter(({item})=>allowed.includes(item.name) && item.args).reverse();
  if (!recent.length) composer.append("完成一次分析后，可在这里选取步骤。");
  else {
    const name=document.createElement("input");
    name.placeholder="插件名称";
    const steps=recent.map(({item,time})=>{
      const box=document.createElement("input"),label=document.createElement("label");
      box.type="checkbox";
      label.append(box,time+"　"+(item.args.kind || item.name)+"　"+JSON.stringify(item.args));
      composer.append(bar(label));
      return {box,tool:item.name,args:item.args};
    });
    composer.append(bar(name,control("创建插件",notice(error,()=>{
      const selected=steps.filter(s=>s.box.checked).map(({tool,args})=>({tool,args}));
      const title=name.value.trim();
      if (!title || !selected.length) throw Error("请填写名称并选择计算步骤。");
      if ([...builtInPlugins,...preferences.plugins].some(p=>p.name===title)) throw Error("已存在同名插件。");
      storePreferences({plugins:[...preferences.plugins,{name:title,steps:selected}]});
      draw(); composer.open=false;
    }))));
  }
  panel.append(list,composer,bar("安装插件",upload),preview,"可用工具　"+allowed.join(" · "));
  draw();
}
async function runPlugin(plugin) {
  const input=read(), results=[];
  const panel=info(plugin.name);
  const msg=document.createElement("p");
  panel.append(msg);
  try {
    for (const step of plugin.steps) {
      if (!$("workspaceInfo").open || !msg.isConnected) return;
      msg.textContent="计算中 · "+step.tool;
      const data=await request("tool/"+step.tool,{lens:input,args:step.args});
      if (!$("workspaceInfo").open || !msg.isConnected) return;
      if (data.note) panel.append(document.createElement("br"),data.note);
      if(step.tool==="spot_matrix") drawSpotMatrix(data,panel);
      if(step.tool==="wave_optics") drawWaveOptics(panel,data);
      if(data.kind==="field_map") drawFieldMap(panel,data);
      for (const curve of data.curves ?? []) chart(curve.title,curve.x,curve.series,panel);
      const detail=document.createElement("details"), title=document.createElement("summary"), pre=document.createElement("pre");
      title.textContent=step.args.kind || step.tool;
      pre.textContent=JSON.stringify(data,null,2);
      detail.append(title,pre);
      panel.append(detail);
      results.push({...step,data});
    }
    if (!msg.isConnected) return;
    const item={name:plugin.name,lens:input,result:results};
    archive(item);
    msg.textContent="已完成 "+results.length+" 项计算 · "+input.name;
    panel.append(control("下载完整数据",()=>download(item,item.name)));
  } catch (e) {msg.textContent=e.message; msg.className="error";}
}

// 本地版本树：快照不可变，分支是指向快照的引用，历史恢复不会移动分支头。
const versionFormat="opticcopilot.versions/2";
function versionId() {
  const bytes=crypto.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&15)|64;
  bytes[8]=(bytes[8]&63)|128;
  return Array.from(bytes,(n,i)=>([4,6,8,10].includes(i)?"-":"")+n.toString(16).padStart(2,"0")).join("");
}
function readVersionTree() {
  const raw=JSON.parse(localStorage.getItem("optic.versions") || "[]");
  let state=raw;
  if(Array.isArray(raw)){
    state={format:versionFormat,branches:[{name:"main",head:null}],active:"main",checkout:null,items:[]};
    // 旧版按倒序保存。首次修改前仅读取，避免页面初始化覆盖其他页面的写入。
    for(const item of [...raw].reverse()) {
      const id="legacy-"+state.items.length;
      state.items.unshift({...item,id,parent:state.branches[0].head,branch:"main"});
      state.branches[0].head=state.checkout=id;
    }
  }
  const tab=projectTabs.get(currentProjectTabId);
  if(tab){
    // 版本条目与分支头仍为本浏览器共享库；仅检出状态属于当前工程标签。
    state.active=state.branches.some(branch=>branch.name===tab.version.active)?tab.version.active:null;
    state.checkout=state.items.some(item=>item.id===tab.version.checkout)?tab.version.checkout:null;
  }
  return state;
}
function withVersionLock(write) {
  if(navigator.locks)return navigator.locks.request("optic.versions",write);
  // 普通 HTTP 无 Web Locks，用同一对象仓库的读写事务串行进入写入段。
  // 版本仍只存入原有 localStorage，不复制工程数据。
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open("optic.version-lock",1);
    open.onupgradeneeded=()=>open.result.createObjectStore("lock");
    open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result,tx=db.transaction("lock","readwrite");
      tx.onabort=()=>reject(tx.error);
      tx.objectStore("lock").get(0).onsuccess=()=>{
        try{write();resolve();}catch(error){reject(error);}
      };
      db.close();
    };
  });
}
function checkoutVersion(state) {
  const tab=projectTabs.get(currentProjectTabId);
  if(tab)tab.version={active:state.active,checkout:state.checkout};
}
function versionContext(project) {
  const state=readVersionTree(), item=state.items.find(v=>v.id===state.checkout);
  const saved=item&&{...item.data,project_memory:item.data.project_memory??emptyProjectMemory(),
    candidate_archive:item.data.candidate_archive??[],saved_chats:item.data.saved_chats??[],chat_title:item.data.chat_title??""};
  // Early conversation records have no plan or in-turn answers.
  const signature=data=>JSON.stringify(data,(key,value)=>
    (key==="steps"||key==="clarifications")&&Array.isArray(value)&&!value.length?undefined:value);
  return {id:item?.id ?? null,branch:state.active,reason:item?.note ?? null,
    state:item?(signature(saved)===signature(project)?"saved":"dirty"):"unsaved"};
}
function validateVersionTree(tree) {
  if(tree.format!==versionFormat || !Array.isArray(tree.items) || !Array.isArray(tree.branches) || !tree.branches.length)
    throw Error("文件不是可识别的 OpticcoPilot 版本树。");
  const names=new Set(tree.branches.map(b=>b.name)), ids=new Set(tree.items.map(v=>v.id));
  if(names.size!==tree.branches.length || ids.size!==tree.items.length ||
     tree.branches.some(b=>!String(b.name).trim() || b.head!=null&&!ids.has(b.head)) ||
     tree.items.some(v=>!v.id || !v.data?.lens || !v.time || v.parent!=null&&!ids.has(v.parent)) ||
     tree.active!=null&&!names.has(tree.active) || tree.checkout!=null&&!ids.has(tree.checkout))
    throw Error("版本树包含无效或重复的分支、快照或引用。");
  const map=new Map(tree.items.map(v=>[v.id,v]));
  for(const item of tree.items) {
    const seen=new Set();
    let v=item;
    while(v) {
      if(seen.has(v.id)) throw Error("版本树父节点循环。");
      seen.add(v.id); v=map.get(v.parent);
    }
  }
  return tree;
}
function versionComparisonPanel(data) {
  const panel=info("同条件版本复算");
  panel.append(reportElement("p","参考版本的波长、视场、物距、孔径、环境、偏振、采样及约束用于两个版本；保持各自曲面、光阑位置和求解规则。"),
    reportElement("p","参考 SHA-256："+data.original_hashes.before+"　比较 SHA-256："+data.original_hashes.after),
    reportElement("p","参考："+reportStatus[data.before.constraints_status]+"　比较："+reportStatus[data.after.constraints_status]+
      (data.complete?"":"　部分工况不可复算，请查看原始原因。")),
    bar(control("导出完整比较 JSON",()=>download(data,"opticcopilot-version-comparison"))),
    reportElement("h3","系统输入差异"),
    reportTable(["项目","参考","比较"],data.differences.system.map(r=>[r.parameter,r.before,r.after])),
    reportElement("h3","逐面差异（按面序号对应；增删面后请核对实际对应关系）"),
    bar(control("导出逐面差异 CSV",()=>{
      const before=data.before.input?.args?.version??{},after=data.after.input?.args?.version??{};
      const value=v=>v==null?null:typeof v==="object"?JSON.stringify(v):v;
      const unit=k=>["radius","gap","clear"].includes(k)?"mm":
        /^a(?:[3-9]|10)$/.test(k)?"mm^"+(1-Number(k.slice(1))):
        ["n","conic"].includes(k)?"无量纲":k==="layers"?"厚度 nm（层数据）":"";
      saveTableCsv("版本逐面差异",[
        "参考版本 ID","参考分支","参考状态","参考镜头 SHA-256","比较版本 ID","比较分支","比较状态","比较镜头 SHA-256",
        "面对应方式","面号","变更","参数","单位","原值","比较值",
      ],data.differences.surfaces.flatMap(s=>(s.changes.length?s.changes:[{}]).map(r=>[
        before.id,before.branch,before.state,data.original_hashes.before,after.id,after.branch,after.state,data.original_hashes.after,
        data.differences.surface_match,s.surface,s.kind,r.parameter,unit(r.parameter??""),value(r.before),value(r.after),
      ])));
    })),
    reportTable(["面号","变更","参数","参考","比较"],data.differences.surfaces.flatMap(s=>
      s.changes.map(r=>[s.surface,s.kind,r.parameter,r.before,r.after]))),
    reportElement("h3","同一工况下的指标变化（参考 → 比较；Δ）"));
  const metrics=data.conditions.length?Object.keys(data.conditions[0].metrics):[];
  const number=n=>n==null?"—":String(Number(n.toPrecision(7)));
  panel.append(reportTable(["结构","波长 nm","视场 °",...metrics.map(k=>reportMetrics[k]??k)],
    data.conditions.map(r=>[r.configuration,r.wavelength_nm,r.field_deg,...metrics.map(key=>{
      const m=r.metrics[key];return number(m.before)+" → "+number(m.after)+"；Δ "+number(m.delta);
    })])));
  for(const [title,value] of [["参考版本报告",data.before],["比较版本在共同工况下的报告",data.after]]) {
    const detail=document.createElement("details");
    detail.append(reportElement("summary",title),renderEngineeringReport(value));
    panel.append(detail);
  }
}
function versionDialog() {
  const panel=info("版本管理 · 分支与快照");
  let state=readVersionTree();
  const owner=currentProjectTabId;
  async function commitTree(base,next) {
    function write() {
      if(owner!==currentProjectTabId)throw Error("工程已切换，请重新打开版本管理。");
      const latest=readVersionTree();
      if(state!==base || latest.revision!==base.revision){
        state=latest;
        draw();
        throw Error("版本库已更改，列表已刷新。请核对分支后再操作，或新建分支保存当前修改。");
      }
      next.revision=versionId();
      localStorage.setItem("optic.versions",JSON.stringify(next));
      state=next;
      checkoutVersion(state);
    }
    await withVersionLock(write);
  }
  const list=document.createElement("div"), error=document.createElement("p");
  const note=document.createElement("textarea"), branchName=document.createElement("input"), branch=document.createElement("select"),
    target=document.createElement("select"), constraints=document.createElement("select");
  for(const [v,label] of [["auto","参考版本已保存约束（优先优化）"],["optimize","参考版本优化约束"],["tolerance","参考版本公差约束"],["none","不声明验收要求"]])
    constraints.add(new Option(label,v));
  note.placeholder="修改原因（必填，例如调整 S2 厚度以满足近摄像质）";
  note.rows=2; note.maxLength=2000; error.className="error";
  branchName.placeholder="新分支名称"; branchName.maxLength=80;
  const active=reportElement("p","");
  const short=id=>id ? id.slice(0,8) : "无";
  const itemById=id=>state.items.find(v=>v.id===id);
  const save=control("保存当前版本",notice(error,async()=>{
    const base=state;
    const activeBranch=state.branches.find(b=>b.name===state.active);
    if(!activeBranch || activeBranch.head!==state.checkout)
      throw Error("当前标签尚未关联可保存的分支头，请新建空分支或从所选版本创建分支，再保存。");
    const reason=note.value.trim();
    if(!reason) throw Error("填写本次修改原因后再保存。");
    const input=projectInput(),signature=JSON.stringify(input);
    const data=await captureProject(input),id=versionId();
    const item={id,parent:base.checkout,branch:activeBranch.name,time:new Date().toISOString(),note:reason,data};
    await commitTree(base,{...base,checkout:id,items:[item,...base.items],
      branches:base.branches.map(b=>b===activeBranch?{...b,head:id}:b)});
    markProjectSaved(signature); note.value=""; draw();
  }));
  save.className="primary";
  async function restore(item, name=null) {
    if(!item) throw Error("该分支没有保存的版本。");
    const restored=await request("project",item.data);
    if(owner!==currentProjectTabId)throw Error("工程已切换，请重新打开版本管理。");
    if(!confirm((hasUnsavedProject()?"当前工程有未保存的修改。":"")+"恢复此版本会替换当前编辑内容及对话。继续？")) return false;
    restoreProject(restored); state={...state,checkout:item.id,active:name};
    checkoutVersion(state);
    status("已恢复版本 "+short(item.id)+(name?" · "+name:" · 历史检出"));
    draw();
    return true;
  }
  const switchBranch=control("切换并恢复分支",notice(error,async()=>{
    const selectedBranch=state.branches.find(b=>b.name===branch.value);
    if(selectedBranch.head) await restore(itemById(selectedBranch.head),selectedBranch.name);
    else {
      state={...state,active:selectedBranch.name,checkout:null};
      checkoutVersion(state);draw();
    }
  }));
  const createEmpty=control("新建空分支用于当前工程",notice(error,async()=>{
    const name=branchName.value.trim();
    if(!name||state.branches.some(b=>b.name===name))throw Error("填写尚未存在的分支名称。");
    await commitTree(state,{...state,branches:[...state.branches,{name,head:null}],active:name,checkout:null});
    branchName.value="";draw();
    status("已为当前工程创建独立空分支，尚未保存版本。");
  }));
  const fork=async(item)=>{
    const base=state;
    const name=branchName.value.trim();
    if(!name || state.branches.some(b=>b.name===name)) throw Error("填写尚未存在的分支名称。");
    const restored=await request("project",item.data);
    if(!confirm((hasUnsavedProject()?"当前工程有未保存的修改。":"")+"创建分支并恢复所选版本会替换当前编辑内容及对话。继续？")) return;
    ensureProjectReplacementAllowed();
    await commitTree(base,{...base,branches:[...base.branches,{name,head:item.id}],active:name,checkout:item.id});
    restoreProject(restored);
    checkoutVersion(state);branchName.value="";draw();
    status("已从 "+short(item.id)+" 创建分支 "+name);
  };
  const removeBranch=control("删除所选分支",notice(error,async()=>{
    const name=branch.value;
    if(name===state.active || state.branches.length===1 || [...projectTabs.values()].some(tab=>tab.version.active===name)) throw Error("不能删除任何已打开工程检出的分支或唯一分支。");
    if(!confirm("删除分支引用？快照仍保留。")) return;
    await commitTree(state,{...state,branches:state.branches.filter(b=>b.name!==name)});draw();
  }));
  const upload=document.createElement("input");upload.type="file";upload.accept=".json";
  const importTree=control("导入版本树",()=>upload.click());
  upload.hidden=true;
  upload.onchange=notice(error,async()=>{
    if(!upload.files.length) return;
    const base=state;
    const tree=validateVersionTree(JSON.parse(await upload.files[0].text()));
    upload.value="";
    if(!confirm("导入版本树将替换本浏览器的现有版本列表。先导出旧版本树可备份。继续？")) return;
    // 当前编辑器未恢复导入版本，故检出状态设为独立工作副本。
    tree.checkout=null;tree.active=null;
    await commitTree(base,tree);
    for(const tab of projectTabs.values())tab.version={active:null,checkout:null};
    versionDialog();
  });
  const versionSearch=document.createElement("input"), versionMatches=document.createElement("output");
  versionSearch.placeholder="搜索分支、镜头名、修改原因或版本 ID";
  versionSearch.oninput=drawList;
  panel.append(active,bar(branch,switchBranch,removeBranch),
    bar(note,save),bar(branchName,createEmpty),bar("比较目标", target, "所选快照用作参考工况", constraints),
    bar(control("导出版本树",()=>download(state,"opticcopilot-versions")),importTree,upload),error,
    bar(versionSearch,control("清除筛选",()=>{versionSearch.value="";drawList();}),versionMatches),list);
  function draw() {
    const prior=target.value;
    branch.replaceChildren(...state.branches.map(b=>new Option(b.name+" · "+short(b.head),b.name)));
    branch.value=state.active ?? state.branches[0].name;
    target.replaceChildren(new Option("当前工作镜头","current"),...state.items.map(v=>
      new Option(v.branch+" / "+short(v.id)+" · "+v.note,v.id)));
    if([...target.options].some(o=>o.value===prior)) target.value=prior;
    active.textContent="当前分支："+(state.active ?? "历史检出")+
      "　基于版本："+short(state.checkout)+"　版本库本浏览器共享；检出状态属于当前标签。建议导出版本树。";
    drawList();
  }
  function drawList(){
    const q=versionSearch.value.trim().toLocaleLowerCase();
    const matching=state.items.filter(v=>[v.branch,v.data.lens.name,v.note,v.id,
      ...state.branches.filter(b=>b.head===v.id).map(b=>b.name)].join(" ").toLocaleLowerCase().includes(q));
    versionMatches.textContent="匹配 "+matching.length+" / "+state.items.length+" 个版本";
    list.replaceChildren();
    if(!matching.length)list.append(state.items.length?"没有匹配的版本。":"尚未保存版本。");
    for (const item of matching) {
      const {data,time,note,id,parent}=item;
      const block=document.createElement("section"), diff=document.createElement("div");
      block.className="version";
      const comparison=async()=>target.value==="current"?await captureProject():itemById(target.value).data;
      const compare=control("逐面差异",notice(error,async()=>{
        if(diff.childElementCount) return diff.replaceChildren();
        const now=await comparison(),table=document.createElement("table");
        table.innerHTML="<thead><tr><th>参数（按面序号对应）</th><th>参考快照</th><th>比较目标</th></tr></thead>";
        function visit(a,b,path) {
          if(JSON.stringify(a)===JSON.stringify(b)) return;
          if(a && b && typeof a==="object" && typeof b==="object") {
            for(const k of new Set([...Object.keys(a),...Object.keys(b)]))
              visit(a[k],b[k],path+(Array.isArray(a)?" "+(Number(k)+1):" "+k));
          } else {
            const row=table.insertRow();
            for(const val of [path,JSON.stringify(a)??"—",JSON.stringify(b)??"—"]) row.insertCell().textContent=val;
          }
        }
        visit(data.lens.surfaces,now.lens.surfaces,"面");
        const a={...data,lens:{...data.lens}},b={...now,lens:{...now.lens}};
        delete a.lens.surfaces;delete b.lens.surfaces;
        visit(a,b,"系统/工程");
        if(table.rows.length===1) table.insertRow().insertCell().textContent="无差异";
        diff.append(table);
      }));
      const evaluate=control("按参考工况复算",notice(error,()=>guard(async()=>{
        const now=await comparison(), compared=itemById(target.value);
        const context={id:item.id,branch:item.branch,reason:item.note,state:"saved"},
          otherContext=compared?{id:compared.id,branch:compared.branch,reason:compared.note,state:"saved"}:versionContext(now);
        const source=constraints.value==="auto"?(data.optimize?.limits?"optimize":data.tolerance?.limits?"tolerance":"none"):constraints.value;
        if(source!=="none" && !data[source]?.limits) throw Error("参考版本未保存所选约束。");
        const body={lens:data.lens,args:{other:now.lens,report:reportArgs(data,context,source),other_version:otherContext}};
        $("workspaceInfo").close();
        return queueCalculation("version_compare",body,r=>{
          record={name:"version_compare",...body,result:r};
          $("download").disabled=false;status(r.complete?"两版本同工况复算完成":"复算有缺测，请查看工程报告。",!r.complete);
          versionComparisonPanel(r);
        });
      })));
      const restoreButton=control("恢复",notice(error,()=>restore(item,state.branches.find(b=>b.head===id&&b.name===state.active)?.name ??
        state.branches.find(b=>b.head===id)?.name ?? null)));
      const remove=control("删除",notice(error,async()=>{
        if(state.checkout===id || [...projectTabs.values()].some(tab=>tab.version.checkout===id) || state.branches.some(b=>b.head===id) || state.items.some(v=>v.parent===id))
          throw Error("快照被分支、当前检出或后续版本引用，不能删除。");
        if(confirm("删除此本地快照？")) {
          await commitTree(state,{...state,items:state.items.filter(v=>v.id!==id)});draw();
        }
      }));
      const heads=state.branches.filter(b=>b.head===id).map(b=>b.name);
      block.append(reportElement("strong",(state.checkout===id?"当前 · ":"")+item.branch+" / "+short(id)+
        (heads.length?" · 分支头 "+heads.join("、"):"")+"　父版本 "+short(parent)),
        reportElement("p",data.lens.name+"　"+new Date(time).toLocaleString()+"　修改原因："+(note||"旧版未填写")),
        bar(compare,evaluate,restoreButton,control("从此版本创建分支",notice(error,()=>fork(item))),
          control("导出工程",()=>download(data,data.lens.name+".optic")),remove),diff);
      list.append(block);
    }
  }
  draw();
}

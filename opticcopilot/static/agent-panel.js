"use strict";

// Markdown is rendered locally. Model HTML and automatic remote images are disabled.
const agentMarkdown=markdownit({html:false,breaks:true}).disable("image");
function agentMessage(text){
  const body=document.createElement("div");
  body.className="agentMarkdown";
  body.innerHTML=agentMarkdown.render(text);
  for(const link of body.querySelectorAll("a")){
    const url=link.getAttribute("href");
    if(!/^https?:\/\//i.test(url))link.removeAttribute("href");
    else {link.target="_blank";link.rel="noopener noreferrer";}
  }
  for(const pre of [...body.querySelectorAll("pre")]){
    const codeEl=pre.querySelector("code");
    const cls=codeEl?.className||"";
    const code=pre.textContent;
    if(/\blanguage-(?:mermaid|mmd)\b/i.test(cls)&&typeof mountDiagramWidget==="function"){
      const host=document.createElement("div");
      pre.replaceWith(host);
      mountDiagramWidget(host,{
        code,
        compact:true,
        title:"流程图 · Mermaid",
        onOpenCanvas:src=>openAgentCanvas({kind:"diagram",title:"流程图 · Mermaid",code:src,showEditor:false})
      });
      continue;
    }
    pre.after(control("复制代码",()=>copyWorkbenchText(code,"复制代码")));
  }
  return body;
}

// Preserve interactive cards and drafts only in the live tab.
let savedChats=[], chatTitle="";
const chatViews=new WeakMap();
function currentChatName(){
  return chatTitle||Array.from(conversation[0]?.task??"").slice(0,44).join("").trim()||"新对话";
}
function composeAgent(text,files=[]){
  if(!chatModes.includes($("mode").value))selectMode("agent");
  const box=$("args");
  if(box.value.trim()&&box.value!==text&&!confirm("替换尚未发送的内容？"))return;
  box.value=text;$("chat").dataset.draft=text;box.focus();
  if(files.length)attachAgain(files);
}
function switchChat(index=-1){
  const next=index<0?null:savedChats.splice(index,1)[0];
  const log=$("chat"),draft=$("args").value;
  if(conversation.length||log.childElementCount||draft.trim()||draftFiles().length||jobDetails.some(d=>d.session===conversation&&jobPending(d))){
    savedChats.unshift({title:currentChatName(),history:conversation});
    chatViews.set(conversation,{nodes:[...log.childNodes],draft});
  }
  clearChat();
  if(!next&&$("mode").value==="continue")selectMode("agent");
  if(next){
    const view=chatViews.get(next.history);
    chatTitle=next.title;
    if(view){
      conversation=next.history;log.replaceChildren(...view.nodes);
      $("args").value=log.dataset.draft=view.draft;
    }else for(const turn of next.history)logTurn(turn.task,{...turn,actions:[]});
  }
  renderAttachments();refreshConversationExports();refreshChatSearch();refreshProjectState();refreshProjectJobs();
  scrollChatEnd();$("args").focus();
}
function chatDestination(tab,session){
  if(session===conversation)return $("chat");
  if(tab.state?.conversation===session)return tab.state.nodes.chat;
  if((tab.state?.savedChats??savedChats).some(t=>t.history===session))return chatViews.get(session).nodes;
}
function interruptedChat(tab,d){
  const target=chatDestination(tab,d.session);
  if(!target)return;
  const notice=document.createElement("section");
  notice.className="agentInterruption";
  notice.append(reportElement("strong",d.state==="cancelled"?"任务已停止":"任务失败"),
    reportElement("p",d.question));
  if(d.error)notice.append(reportElement("p",d.error));
  if(d.live?.clarifications?.length)notice.append(clarificationView(d.live.clarifications));
  if(d.live?.reply)notice.append(expandable("未完成的回复",()=>d.redact(d.live.reply)));
  notice.append(control("取回提问",()=>composeAgent(d.question,d.attachments)));
  if(Array.isArray(target))target.push(notice);else target.append(notice);
}
function deliverChatReply(tab,session,task,response,notes){
  // A late reply belongs only to its original transcript. Never apply it to the active lens.
  const nodes=chatDestination(tab,session);
  if(!nodes)return false;
  const fragment=document.createDocumentFragment();
  logTurn(task,response,notes,session,fragment);
  nodes.push(...fragment.childNodes);
  if(tab.state){tab.dirty=true;renderProjectTabs();}
  return true;
}
function sessionManager(){
  const panel=info("澄光 · 当前工程会话");
  const title=document.createElement("input"),query=document.createElement("input"),list=document.createElement("div");
  title.value=currentChatName();title.maxLength=120;query.type="search";query.placeholder="搜索会话标题与正文";
  const update=()=>{chatTitle=title.value.trim();refreshConversationExports();refreshProjectState();};
  const collect=control("整理当前记忆",()=>reviewChatMemory({title:currentChatName(),history:conversation}));
  collect.disabled=!conversation.length;
  panel.append(bar("当前",title,control("重命名",update),collect),bar(query),list);
  function render(){
    list.replaceChildren();
    savedChats.forEach((chat,index)=>{
      const q=query.value.trim().toLowerCase();
      if(q&&![chat.title,...chat.history.flatMap(t=>[t.task,t.answer,...(t.steps??[]).map(s=>s.text),...(t.clarifications??[]).flatMap(c=>[c.question,c.answer])])].some(t=>t.toLowerCase().includes(q)))return;
      const name=reportElement("span",chat.title);name.className="grow";
      const running=jobDetails.find(d=>d.session===chat.history&&jobPending(d));
      const state=running?(running.live?.approval||running.live?.mcp_approval?"等待确认":running.live?.question?"等待回答":"运行中"):chat.history.length+" 轮";
      list.append(bar(name,state,control("打开",()=>{
        $("workspaceInfo").close();switchChat(index);
      }),control("整理记忆",()=>reviewChatMemory(chat)),control("删除",()=>{
        if(confirm("删除「"+chat.title+"」？")){savedChats.splice(index,1);render();refreshProjectState();}
      })));
    });
    if(!list.childElementCount)list.append(reportElement("p",query.value?"没有匹配会话":"暂无其他会话。新对话会保留当前会话。"));
  }
  query.oninput=render;render();
}

function expandable(title,body){
  const d=document.createElement("details");
  d.append(reportElement("summary",title));
  d.ontoggle=()=>{if(d.open&&d.childElementCount===1)d.append(reportElement("pre",body()));};
  return d;
}
function toolLabel(step){
  const outcome=step.error?"失败":step.stale?"记忆建议已失效":step.name==="memory"?"已提议":step.timed_out?"超时":step.exit_code!=null?"退出 "+step.exit_code:
    step.session_open===true?"会话保持中":step.session_open===false?"会话已结束":
    step.output_revision!==step.input_revision?"候选 v"+step.output_revision:"完成";
  if(step.name==="terminal"){
    const op={start:"启动会话",input:"输入",read:"查看屏幕",interrupt:"发送 Ctrl+C",close:"退出会话"}[step.operation]??"单次命令";
    return "#"+step.number+" 本机终端 · "+op+" · "+outcome+" · "+step.elapsed_s+" s";
  }
  const label=({optimize:"优化",propose:"建立候选",analyze:"追迹分析",merit:"评价复核",diagnose:"像质诊断",
    search:"检索镜头",match_glasses:"查找相近玻璃",substitute:"玻璃替换复核",read_record:"回查记录",load_toolset:"加载工具包",spawn_subagents:"并行子 Agent 探索",
    adopt_subagent_candidate:"升格分支候选",zos_optimize:"ZOS-API 优化",zos_lde:"ZOS-API 回读",candidate_study:"多方案比较",
    asphere_study:"非球面化收益",reverse_elements:"镜组翻转复核"})[step.name];
  return (step.number?"#"+step.number+" ":"")+(step.label??(label?label+" ("+step.name+")":step.name))+" · "+outcome+" · "+step.elapsed_s+" s";
}
function budgetSummaryElement(b){
  if(!b)return null;
  const el=document.createElement("div");el.className="budgetBar";
  const lim=b.limits||{}, tok=b.usage?.total_tokens??0;
  const item=(label,val,max)=>reportElement("span",label+" "+val+(max?"/"+max:""));
  el.append(
    item("请求",b.model_requests??0,lim.max_model_requests),
    item("工具",b.tool_calls??0,lim.max_tool_calls),
    item("Token",tok.toLocaleString(),lim.max_total_tokens?lim.max_total_tokens.toLocaleString():0),
    item("计算",Number(b.compute_seconds??0).toFixed(1)+"s",lim.max_compute_seconds?lim.max_compute_seconds+"s":0),
    item("墙钟",Number(b.wall_seconds??0).toFixed(1)+"s",lim.max_wall_seconds?lim.max_wall_seconds+"s":0),
  );
  return el;
}
const subagentStatusLabels={queued:"排队",running:"探索中",verifying:"统一复算",done:"完成",failed:"失败",timeout:"超时",cancelled:"已取消"};
const subagentStrategyLabels={initial_structure:"初始结构",glass_substitution:"换玻璃",optimization_strategy:"优化策略",diagnostic_probe:"像质探查",custom:"自定义"};
function subagentLiveGrid(list,runData=null){
  const grid=document.createElement("div");grid.className="subagentGrid";
  for(const s of list){
    const card=document.createElement("button");
    card.type="button";
    card.className="subagentCard";
    card.dataset.status=s.status||"queued";
    card.title="点击在画布查看子 Agent 会话详情";
    const head=document.createElement("header");
    const idWrap=document.createElement("span");idWrap.className="subagentIdWrap";
    const dot=document.createElement("i");dot.className="subagentDot";
    idWrap.append(dot,reportElement("strong",s.rank?"#"+s.rank+" "+s.id:s.id));
    const pill=reportElement("span",subagentStatusLabels[s.status]??s.status);
    pill.className="subagentStatusPill";
    head.append(idWrap,pill);
    card.append(head);
    const strat=subagentStrategyLabels[s.strategy]??s.strategy;
    const meta=[strat,s.rounds?"第 "+s.rounds+" 轮":null,
      s.active_tool?"调用 "+s.active_tool:s.stage,s.elapsed_s?Number(s.elapsed_s).toFixed(1)+" s":null].filter(Boolean).join(" · ");
    card.append(reportElement("small",meta||s.goal||"等待分配任务"));
    if(s.worst_rms_um!=null||s.merit!=null||s.passed!=null){
      const m=[s.passed===true?"✓ 约束通过":s.passed===false?"⚠ 存在超限":s.status==="done"?"未判定":null,
        s.merit!=null?"评价 "+Number(s.merit).toPrecision(5):null,
        s.worst_rms_um!=null?"RMS "+Number(s.worst_rms_um).toPrecision(5)+" μm":null,
        s.worst_mtf!=null?"MTF "+Number(s.worst_mtf).toPrecision(4):null].filter(Boolean).join(" · ");
      if(m){const ml=reportElement("small",m);ml.className="subagentMetrics";card.append(ml);}
    }
    card.onclick=()=>openSubagentInCanvas(s,list,runData);
    grid.append(card);
  }
  return grid;
}
function foldedLabel(usage){
  const parts=[];
  if(usage?.folded_answers)parts.push(usage.folded_answers+" 条历史回答");
  if(usage?.folded_actions)parts.push(usage.folded_actions+" 条工具记录");
  return parts.length?(usage.context_window?" · 已压缩 ":" · 已折叠 ")+parts.join("、"):"";
}
function contextMeter(usage){
  const meter=document.createElement("details"),title=document.createElement("summary"),track=document.createElement("progress");
  meter.className="contextMeter";
  const fmt=n=>n.toLocaleString(),last=usage.last_compaction;
  const source=({provider:"服务商回报",reported_plus_estimate:"回报加估算",estimate:"估算"})[usage.source];
  track.max=usage.context_window;track.value=usage.tokens;track.setAttribute("aria-label","上下文占用");
  title.append(track,(usage.compacting?"正在压缩":"上下文")+" "+usage.percent+"% · "+fmt(usage.tokens)+" / "+fmt(usage.context_window)+
    " · "+source+(usage.compactions?" · 已压缩 "+usage.compactions+" 次":""));
  meter.append(title);
  const lines=["最大输出 "+fmt(usage.max_output_tokens)+" tokens",
    usage.trigger_tokens?"触发线 "+fmt(usage.trigger_tokens)+" · 保留近期 "+fmt(usage.keep_recent_tokens)+" · 摘要上限 "+fmt(usage.summary_tokens):"自动压缩已关闭"];
  if(usage.prompt_tokens)lines.unshift("服务商输入 "+fmt(usage.prompt_tokens)+(usage.completion_tokens!=null?" · 输出 "+fmt(usage.completion_tokens):""));
  if(usage.reused_answers)lines.push("已复用 "+usage.reused_answers+" 条历史回答的摘要");
  if(usage.available_output<usage.max_output_tokens)
    lines.push("按输入余量可用输出约 "+fmt(usage.available_output)+" tokens");
  if(last)lines.push("最近压缩 "+fmt(last.before_tokens)+" → 约 "+fmt(last.after_tokens)+" · 摘要约 "+fmt(last.summary_tokens)+" tokens");
  for(const line of lines)meter.append(reportElement("div",line));
  return meter;
}

let _contextRingOutsideBound=false;
function updateContextRing(usage){
  const host=$("contextRingHost");
  if(!host)return;
  if(!usage||!usage.context_window){
    host.hidden=true;
    host.dataset.usage="";
    host.replaceChildren();
    return;
  }
  const key=JSON.stringify(usage);
  if(host.dataset.usage===key&&host.firstChild){host.hidden=false;return;}
  const wasOpen=host.querySelector(".contextRingPopover")?.hidden===false;
  host.dataset.usage=key;
  host.hidden=false;

  const pct=Math.max(0,Math.min(100,Math.round(usage.percent??(100*usage.tokens/usage.context_window))));
  const r=11,circ=2*Math.PI*r,offset=circ*(1-pct/100);
  const stroke=pct>=90?"#dc2626":pct>=70?"#d97706":"#0b65ad";
  const fmt=n=>Number(n).toLocaleString();
  const source=({provider:"服务商回报",reported_plus_estimate:"回报加估算",estimate:"估算"})[usage.source]??"估算";

  const btn=document.createElement("button");
  btn.type="button";
  btn.className="contextRingBtn"+(usage.compacting?" compacting":"");
  btn.setAttribute("aria-label","上下文占用 "+pct+"%");
  btn.setAttribute("aria-expanded",String(wasOpen));
  btn.title=(usage.compacting?"正在压缩 · ":"上下文 ")+pct+"%（"+fmt(usage.tokens)+" / "+fmt(usage.context_window)+"）· 点击查看详情";
  btn.innerHTML=
    `<svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">`+
    `<circle cx="14" cy="14" r="${r}" fill="none" stroke="#dbe7f2" stroke-width="2.6"/>`+
    `<circle cx="14" cy="14" r="${r}" fill="none" stroke="${stroke}" stroke-width="2.6" stroke-linecap="round" `+
    `stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}" transform="rotate(-90 14 14)"/>`+
    `</svg><span style="color:${stroke}">${pct}%</span>`;

  const pop=document.createElement("div");
  pop.className="contextRingPopover";
  pop.hidden=!wasOpen;
  const head=document.createElement("div");head.className="contextRingHead";
  head.append(reportElement("strong",(usage.compacting?"正在压缩 · ":"上下文 ")+pct+"%"),reportElement("span",source));
  const barEl=document.createElement("progress");
  barEl.max=usage.context_window;barEl.value=usage.tokens;
  const mainLine=reportElement("div",fmt(usage.tokens)+" / "+fmt(usage.context_window)+" tokens"+
    (usage.compactions?" · 已压缩 "+usage.compactions+" 次":""));
  mainLine.className="contextRingMain";
  pop.append(head,barEl,mainLine);

  const lines=["最大输出 "+fmt(usage.max_output_tokens)+" tokens",
    usage.trigger_tokens?"触发线 "+fmt(usage.trigger_tokens)+" · 保留近期 "+fmt(usage.keep_recent_tokens)+" · 摘要上限 "+fmt(usage.summary_tokens):"自动压缩已关闭"];
  if(usage.prompt_tokens)lines.unshift("服务商输入 "+fmt(usage.prompt_tokens)+(usage.completion_tokens!=null?" · 输出 "+fmt(usage.completion_tokens):""));
  if(usage.reused_answers)lines.push("已复用 "+usage.reused_answers+" 条历史回答的摘要");
  if(usage.available_output<usage.max_output_tokens)
    lines.push("按输入余量可用输出约 "+fmt(usage.available_output)+" tokens");
  if(usage.last_compaction)
    lines.push("最近压缩 "+fmt(usage.last_compaction.before_tokens)+" → 约 "+fmt(usage.last_compaction.after_tokens)+" · 摘要约 "+fmt(usage.last_compaction.summary_tokens)+" tokens");
  for(const line of lines)pop.append(reportElement("div",line));

  btn.onclick=(e)=>{
    e.stopPropagation();
    pop.hidden=!pop.hidden;
    btn.setAttribute("aria-expanded",String(!pop.hidden));
  };
  pop.onclick=(e)=>e.stopPropagation();
  if(!_contextRingOutsideBound){
    _contextRingOutsideBound=true;
    document.addEventListener("click",()=>{
      const p=$("contextRingHost")?.querySelector(".contextRingPopover");
      const b=$("contextRingHost")?.querySelector(".contextRingBtn");
      if(p&&!p.hidden){p.hidden=true;b?.setAttribute("aria-expanded","false");}
    });
  }
  host.replaceChildren(btn,pop);
}

function toolCard(action){
  const data=action.result,failed=data.error||data.timed_out||data.exit_code;
  const card=expandable(toolLabel({...action,error:data.error,timed_out:data.timed_out,exit_code:data.exit_code}),()=>{
    const args=typeof action.arguments==="string"?action.arguments:JSON.stringify(action.arguments,null,2);
    if(action.name==="terminal"&&data.output!==undefined){
      return "申请参数\n"+args+"\n\n"+("session_open" in data?"终端屏幕":"命令输出")+
        (data.truncated?" · 仅末 16 KiB":"")+"\n"+data.output+(data.error?"\n"+data.error:"");
    }
    return "输入 v"+action.input_revision+" → v"+action.output_revision+"\n"+args+"\n\n"+
      JSON.stringify(data,data.mcp?null:(key,v)=>["zip","zmx"].includes(key)?"见下载文件":v,2);
  });
  const toolCat=failed?"error":action.name==="spawn_subagents"||action.name==="adopt_subagent_candidate"?"subagent":
    ["optimize","propose","substitute","candidate_study","asphere_study","zos_optimize"].includes(action.name)?"optimize":
    ["analyze","merit","diagnose","reverse_elements","zos_compare","zos_lde"].includes(action.name)?"analyze":
    action.name==="terminal"?"terminal":action.result?.mcp?"mcp":"other";
  card.className="agentTool"+(failed?" error":"");
  card.dataset.category=toolCat;
  if(data.error)card.firstChild.title=data.error;
  if(action.mcp_files?.length){
    const group=document.createElement("div");
    group.append(card,...action.mcp_files.map(file=>mcpFileView(action.number,file)));
    return group;
  }
  return card;
}
async function previewAgent(){
  const task=agentTaskText($("args").value),body=agentRequest($("mode").value,task||"预览");
  const settings=assistantOptions();
  const preview=await request("agent/context",{...body,settings});
  const turns=settings.history_turns?body.history.slice(-settings.history_turns):body.history;
  const panel=info("澄光 · 本轮上下文");
  const toolStat=preview.progressive_tools?
    "首轮挂载 "+preview.tools.length+" / 全部 "+preview.total_permitted_tools+" 个工具":
    preview.tools.length+" 个工具";
  panel.append(bar($("model").textContent,settings.mode==="plan"?"只读规划":"设计",
    turns.length+" / "+body.history.length+" 轮",toolStat,
    control("模型设置",()=>settingsDialog("model")),control("智能体设置",()=>settingsDialog("agent")),
    control("工具权限",()=>settingsDialog("tools")),control("MCP 服务",()=>settingsDialog("mcp"))));
  if(preview.progressive_tools){
    const packs=preview.active_toolsets?.length?preview.active_toolsets.join("、"):"仅核心工具（按需调用 load_toolset）";
    panel.append(reportElement("p","分层按需加载已启用 · 首轮预挂载工具包："+packs));
  }
  const meter=contextMeter(preview.context_usage);
  meter.open=true;panel.append(meter);
  for(const message of preview.mcp_notices??[])panel.append(reportElement("p",message));
  for(const file of body.attachments)panel.append(expandable(fileSummary(file),()=>file.text||"图片随任务发送"));
  const pending=preview.folded_answers-preview.context_usage.reused_answers;
  if(pending)panel.append(reportElement("p","发送时预计再压缩 "+pending+" 条历史回答。预览仅估算压缩前用量。"));
  else if(preview.context_usage.should_compact)panel.append(reportElement("p","已到触发线，当前没有可压缩的早期回答。可减少携带的对话或工具。"));
  panel.append(expandable("系统提示词",()=>preview.system),
    expandable("镜头、需求与启用记忆",()=>preview.context),
    expandable("首轮预计携带的历史对话",()=>preview.history.map(m=>(m.role==="user"?"我":"澄光")+" · "+m.content).join("\n\n")),
    expandable("当前输入",()=>task||"尚未输入"));
  if(preview.folded_answers)panel.append(expandable("查看摘要对应的回答原文",()=>
    turns.slice(0,preview.folded_answers).map((t,i)=>"#"+(body.history.length-turns.length+i+1)+" "+t.task+"\n"+t.answer).join("\n\n")));
  const query=document.createElement("input"),list=document.createElement("div");
  query.placeholder="筛选本轮可用工具";query.type="search";
  query.oninput=()=>{
    const match=preview.tools.filter(t=>(t.name+" "+t.description).toLowerCase().includes(query.value.toLowerCase()));
    list.replaceChildren(...match.map(t=>{
      const row=expandable(t.name+" · "+t.description.slice(0,36),()=>
        t.description+"\n\n"+JSON.stringify(t.parameters,null,2));
      row.firstChild.append(control("引用",e=>{
        e.preventDefault();$("workspaceInfo").close();
        const box=$("args");
        box.setRangeText(" "+t.name+" ",box.selectionStart,box.selectionEnd,"end");
        box.dispatchEvent(new Event("input"));box.focus();
      }));
      return row;
    }));
  };
  query.oninput();panel.append(bar(query),list);
}
function agentMemorySnapshot(){
  return {global:preferences.useMemory?preferences.memory.filter(x=>x.on):[],
    project:projectMemory.enabled?projectMemory.entries.filter(x=>x.on):[],
    owner:currentProjectTabId,projectRef:projectMemory,globalRef:preferences.memory};
}
function memoryEvidence(source){
  const type={preference:"长期偏好",correction:"明确纠正",constraint:"工程约束",decision:"设计决定"};
  return reportElement("small",type[source.category]+" · 来源第 "+source.turn+" 轮「"+source.quote+"」");
}
function memoryCard(result,notes,allowAuto=false){
  const {proposal:change,source}=result;
  const global=change.target==="global",remove=change.action==="delete";
  const original=change.action==="add"?null:notes[change.target][change.entry-1];
  const card=document.createElement("section"),error=reportElement("div","");
  card.className="agentMemory";error.className="error";
  const label=(global?"全局":"项目")+"记忆 · "+({add:"新增",update:"修改",delete:"删除"})[change.action];
  const scope=document.createElement("input"),text=document.createElement("textarea");
  scope.value=change.scope;scope.placeholder="适用范围";scope.maxLength=2000;
  text.value=change.text;text.rows=2;text.maxLength=12000;
  function current(){
    if(notes.owner!==currentProjectTabId)throw Error("工程已切换。");
    if(!(global?preferences.useMemory:projectMemory.enabled))throw Error("该记忆库已关闭。");
    const items=global?preferences.memory:projectMemory.entries;
    if(global&&!sameGlobalMemory(storedPreferences()))throw Error("其他页面修改了全局记忆，请先刷新。");
    return [...items];
  }
  function save(items){
    if(items.length>40||items.reduce((n,i)=>n+i.text.length+(i.scope?.length??0),0)>12000)
      throw Error("该记忆库最多 40 条、12000 字。");
    assistantOptions(global?items:preferences.memory,global?projectMemory:{...projectMemory,entries:items});
    if(global){
      storePreferences({memory:items});notes.globalRef=preferences.memory;
    }else{
      projectMemory={...projectMemory,entries:items};notes.projectRef=projectMemory;
    }
    refreshProjectState();
  }
  function apply(auto=false){
    const items=current();
    if(auto&&(preferences.disabled_tools.includes("memory")||$("agentMode").value==="plan"||
       (global?notes.globalRef!==preferences.memory||!preferences.autoGlobal:
               notes.projectRef!==projectMemory||!projectMemory.auto)))
      throw Error("保存条件已改变，请重新核对。");
    const index=original?items.indexOf(original):items.length;
    if(index<0||(!original&&change.action!=="add"))throw Error("原条目已变更，请在记忆设置中核对。");
    if(remove){
      items.splice(index,1);save(items);
      card.replaceChildren(label+"已应用");return;
    }
    const row={on:true,text:text.value.trim()};
    if(!global)Object.assign(row,{scope:scope.value.trim(),version:original?.version??null});
    if(!row.text||!global&&!row.scope)throw Error("请补充适用范围与正文。");
    if(source&&row.text===change.text.trim()&&(global||row.scope===change.scope.trim()))row.source=source;
    const same=i=>i.text===row.text&&i.scope===row.scope;
    if(items.some(same)){
      card.replaceChildren(label+" · 已有相同内容，未重复写入");return;
    }
    items[index]=row;save(items);
    const undo=control("撤销",notice(error,()=>{
      const latest=current(),i=latest.indexOf(row);
      if(i<0)throw Error("条目已有后续改动，无法撤销。");
      if(original)latest[i]=original;else latest.splice(i,1);
      save(latest);card.replaceChildren(label+"已撤销");
    }));
    card.replaceChildren(bar(reportElement("strong",label+(auto?" · 已自动保存":" · 已保存")),undo),
      reportElement("p",[row.scope,row.text].filter(Boolean).join(" · ")),error);
    if(row.source)card.append(memoryEvidence(row.source));
  }
  if(allowAuto&&result.auto&&source&&!remove&&!original?.version){
    try{apply(true);return card;}catch(e){error.textContent=e.message;}
  }
  card.append(reportElement("strong",label+"待审阅"));
  if(source)card.append(memoryEvidence(source));
  if(original)card.append(reportElement("p",[original.scope,original.text].filter(Boolean).join("\n")));
  if(!remove){if(!global)card.append(scope);card.append(text);}
  card.append(error,bar(control(remove?"确认删除":"保存",notice(error,()=>apply())),
    control("忽略",()=>card.replaceChildren(label+"已忽略"))));
  return card;
}

function reviewChatMemory(chat){
  const panel=info("整理历史记忆 · "+chat.title);
  const turns=chat.history.map(t=>[t.task,...(t.clarifications??[]).map(c=>c.answer)]);
  const message=reportElement("p",""),error=reportElement("p",""),results=document.createElement("div");
  error.className="error";
  const run=control("开始整理",notice(error,async()=>{
    const notes=agentMemorySnapshot(),settings=assistantOptions();
    if(!settings.memory_scopes.length||settings.disabled_tools.includes("memory")||settings.mode==="plan")
      throw Error("请先在设置中启用记忆库和记忆工具，并使用可执行权限。");
    run.disabled=true;message.textContent="正在核对历史决定与已有条目…";
    try{
      const response=await request("agent/memory",{turns,settings});
      if(!run.isConnected||!$("workspaceInfo").open||notes.owner!==currentProjectTabId)return;
      if(chat.history.length!==turns.length)throw Error("会话已更新，请重新打开整理。");
      for(const item of response.items)results.append(memoryCard(item,notes,true));
      message.textContent=response.items.length?"整理出 "+response.items.length+" 条，处理结果如下。":"没有需要新增或更新的长期记忆。";
    }catch(e){run.disabled=false;message.textContent="";throw e;}
  }));
  panel.append(reportElement("p","将这段会话 "+turns.length+" 轮用户消息与已启用记忆；修改已有记忆需确认。"),
    bar(run,control("返回会话",sessionManager)),message,error,results);
}

function terminalPassword(){
  const key=document.createElement("input");
  key.type="password";key.autocomplete="off";key.placeholder="本机终端令牌";
  return key;
}
function confirmCommand(detail,command){
  const op=command.operation;
  const label={start:"启动交互终端",input:"向前台程序输入",read:"查看终端屏幕",interrupt:"发送 Ctrl+C",close:"退出交互终端"}[op];
  const panel=info("澄光申请"+(label??"执行本机命令")),key=terminalPassword(),error=reportElement("p","");
  error.className="error";
  const approve=control("批准这一条",notice(error,async()=>{
    approve.disabled=true;
    try{
      await request("jobs/"+detail.id+"/terminal",{ticket:command.ticket,allow:true},{"X-Terminal-Key":key.value});
      $("workspaceInfo").close();
    }finally{key.value="";approve.disabled=false;}
  }));
  panel.append(reportElement("p",command.shell+" · 起始目录 "+command.cwd+
    (op?(op==="close"?"":" · 观察 "+command.wait_ms+" ms"):" · 超时 "+command.timeout+" s")));
  if(command.screen){
    const screen=reportElement("pre",command.screen);
    screen.className="terminalSnapshot";
    panel.append(reportElement("strong","申请时的屏幕 · 前台程序可能继续运行"),screen);
    screen.scrollTop=screen.scrollHeight;
  }
  if(op==="input")panel.append(reportElement("strong",command.enter?"发送下列内容并回车":"发送下列内容，不回车"),
    reportElement("pre",JSON.stringify(command.text)));
  if(command.command)panel.append(reportElement("strong",op?"启动后执行":"执行命令"),reportElement("pre",command.command));
  panel.append(reportElement("p","使用服务进程的本机权限。请确认输出不含敏感信息。"),
    reportElement("strong","输出将发送给 "+detail.modelTarget),
    bar(key,approve,control("拒绝",notice(error,async()=>{
      await request("jobs/"+detail.id+"/terminal",{ticket:command.ticket,allow:false});
      $("workspaceInfo").close();
    }))),error);
  $("workspaceInfo").addEventListener("close",()=>{key.value="";},{once:true});
}
function atChatEnd(){
  const feed=$("chatFeed");
  return feed.scrollHeight-feed.scrollTop-feed.clientHeight<48;
}
function scrollChatEnd(){
  const feed=$("chatFeed");
  feed.scrollTop=feed.scrollHeight;$("jumpChat").hidden=true;
}
function forkChat(count,draft=""){
  const priorMode=conversation[draft?count:count-1]?.mode;
  const files=draft?conversation[count]?.attachments:[];
  const history=structuredClone(conversation.slice(0,count));
  const title=Array.from(currentChatName()).slice(0,90).join("")+" · 分支 "+(savedChats.length+1);
  switchChat();
  chatTitle=title;
  if(priorMode){$("agentMode").value=priorMode;applyPreferences();}
  for(const turn of history)logTurn(turn.task,{...turn,actions:[]});
  composeAgent(draft,files);
  refreshConversationExports();refreshProjectState();scrollChatEnd();
  status("已从第 "+(draft?count+1:count)+" 轮分支，后续计算使用当前选择的设计。");
}
const stepLabels={completed:"完成",in_progress:"进行中",pending:"待办",blocked:"受阻"};
function planView(steps,open){
  const box=document.createElement("details"),list=document.createElement("ol");
  box.className="agentPlan";box.open=open;
  const done=steps.filter(s=>s.status==="completed").length;
  const active=steps.find(s=>s.status==="in_progress"||s.status==="blocked");
  box.append(reportElement("summary","执行计划 · "+done+" / "+steps.length+(active?"　"+active.text:"")));
  for(const step of steps){
    const row=document.createElement("li");
    row.dataset.phase=step.status;
    row.dataset.chatText=stepLabels[step.status]+" "+step.text;
    row.append(reportElement("span",stepLabels[step.status]),step.text);list.append(row);
  }
  box.append(list);
  box.title="步骤由澄光更新，数值与达标判定请查看工具记录。";
  return box;
}
function clarificationView(items){
  const box=document.createElement("div");box.className="agentClarifications";
  for(const c of items){
    for(const [label,content] of [["澄光",c.question],["我",c.answer]]){
      const line=document.createElement("p");line.dataset.chatText=content;
      line.append(reportElement("b",label),content);box.append(line);
    }
  }
  return box;
}
function questionForm(d,prompt){
  const form=document.createElement("form"),input=document.createElement("textarea"),error=reportElement("p","");
  const choices=bar(),send=document.createElement("button");
  form.className="agentQuestion";form.dataset.ticket=prompt.ticket;
  input.rows=2;input.maxLength=2000;input.required=true;input.placeholder="填写回答或选择一项后修改";
  input.setAttribute("aria-label",prompt.question);
  if(d.answerDraft?.ticket===prompt.ticket)input.value=d.answerDraft.value;
  input.oninput=()=>{d.answerDraft={ticket:prompt.ticket,value:input.value};};
  for(const choice of prompt.choices)choices.append(control(choice,()=>{
    input.value=choice;input.oninput();input.focus();
  }));
  error.className="error";send.className="primary";send.type="submit";send.textContent="回答并继续";
  form.append(reportElement("strong",prompt.question),choices,input,error,bar("等待回答 · 最长 10 分钟",send));
  form.onsubmit=async event=>{
    event.preventDefault();
    const message=input.value.trim();
    if(!message||send.disabled)return;
    send.disabled=input.disabled=true;error.textContent="";
    try{
      await request("jobs/"+d.id+"/answer",{ticket:prompt.ticket,message});
      delete d.answerDraft;
      form.replaceChildren("已回答 · "+message);d.poll();
    }catch(e){
      error.textContent=e.message;send.disabled=input.disabled=false;
    }
  };
  return form;
}
async function pauseAgent(d){
  if(!confirm("当前步骤结束后暂停并保存断点？"))return;
  d.pauseRequested=true;
  if(!d.reconnectKey)recordJobReconnect(d,true);
  updateJobReconnect(d);refreshProjectJobs();
  try{
    await request("jobs/"+d.id+"/pause",{});
    if(!d.reconnectKey||d.reconnectError)status("请在关闭页面前从任务详情另存任务 ID。",true);
  }catch(error){
    d.pauseRequested=false;updateJobReconnect(d);refreshProjectJobs();
    status(error.message,true);
  }
}

function pausedChat(d){
  const tab=projectTabs.get(d.owner.project_id);
  if(!tab)return;
  const target=chatDestination(tab,d.session);
  if(!target)return;
  const card=document.createElement("section");
  card.className="agentInterruption checkpoint";
  d.checkpointButton=control("查看断点",()=>showAgentCheckpoints(d.id));
  card.append(bar(reportElement("strong","已暂停"),d.checkpointButton),reportElement("p",d.question));
  if(Array.isArray(target))target.push(card);else target.append(card);
}

function forgetCheckpoint(id,label){
  const d=jobDetails.find(item=>item.id===id);
  if(d){
    d.reconnectKey=null;d.archiveStatus=label;d.checkpointClosed=true;
    if(d.checkpointButton){
      d.checkpointButton.disabled=true;d.checkpointButton.textContent=label;
    }
  }
  try{localStorage.removeItem(jobReconnectPrefix+id);}
  catch{status("无法移除本机的旧断点登记。",true);}
}

function showAgentCheckpoints(selectedId){
  const panel=info("澄光 · 断点"),entries=new Map(),list=document.createElement("div");
  try{
    for(const {row} of listReconnectEntries()){
      if(row&&["pausing","paused"].includes(row.last_state))
        entries.set(row.task_id,row.project_name+" · "+row.submitted_at);
    }
  }catch{panel.append(reportElement("p","无法读取浏览器登记，仅显示本页断点。"));}
  for(const d of jobDetails)if(d.state==="paused"&&!d.checkpointClosed)
    entries.set(d.id,d.owner.project_name+" · "+d.submittedAt);
  const input=document.createElement("input"),error=reportElement("p","");
  input.placeholder="用任务 ID 找回断点";input.type="password";input.autocomplete="off";
  error.className="error";
  panel.append(list,bar(input,control("查找",notice(error,async()=>{
    if(!validReconnectId(input.value.trim()))throw Error("请输入完整任务 ID。");
    await load(input.value.trim());
  }))),error);
  if(!entries.size)list.append(reportElement("p","暂无本机登记的断点。"));
  for(const [id,title] of entries){
    const open=control("查看",notice(error,()=>load(id)));
    list.append(bar(reportElement("strong",title),open));
  }
  if(selectedId)notice(error,()=>load(selectedId))();

  async function load(id){
    let saved;
    try{saved=await request("checkpoints/"+id);}
    catch(error){
      const job=await readJobStatus(id);
      if(job.state==="paused")throw error;
      if(job.pause_requested)throw Error("当前步骤结束后保存断点，请稍后查看。");
      throw Error("原任务"+(jobStateLabels[job.state]??job.state)+"，请在后台任务队列查询。");
    }
    if(!list.isConnected||!$("workspaceInfo").open)return;
    const source=saved.source,actions=bar(),details=document.createElement("section");
    details.className="checkpointSummary";
    details.append(reportElement("strong",source.lens?.name??"新建设计"),
      reportElement("p",source.task),
      reportElement("div",[saved.mode==="plan"?"只读规划":"设计",saved.model,
        "已请求模型 "+saved.used+" 次","工具记录 "+saved.actions.length,"工作版本 v"+saved.revision,
        saved.active_toolsets?.length?"已挂载工具包 "+saved.active_toolsets.join(" / "):null].filter(Boolean).join("　·　")));
    const savedBudget=budgetSummaryElement(saved.budget_usage);
    if(savedBudget)details.append(savedBudget);
    for(const text of saved.guidance)details.append(reportElement("p","追加 · "+text));
    if(saved.steps.length)details.append(planView(saved.steps,true));
    if(saved.clarifications.length)details.append(clarificationView(saved.clarifications));
    if(saved.remaining.length)details.append(reportElement("p","待执行　"+saved.remaining.join(" → ")));
    details.append(expandable("原始输入",()=>JSON.stringify(source,null,2)));
    if(saved.candidate)details.append(expandable("候选 v"+saved.revision,()=>JSON.stringify({
      lens:saved.candidate,line:saved.line,optimize:saved.candidate_plan},null,2)));
    if(saved.actions.length){
      const records=document.createElement("details");
      records.append(reportElement("summary","已执行的工具与结果"));
      for(const action of saved.actions)records.append(toolCard(action));
      records.append(control("导出计算记录 JSON",()=>download({lens:source.lens,line:source.line,
        actions:saved.actions,candidate:saved.candidate,candidate_plan:saved.candidate_plan,
        candidate_line:saved.line,revision:saved.revision},"澄光-断点计算记录")));
      details.append(records);
    }
    const resume=control("在当前会话继续",()=>guard(()=>resumeAgent(id,saved,false)));
    resume.className="primary";
    if(saved.requires_key&&preferences.endpoint&&!modelKey)
      actions.append("请重新填写模型密钥",control("模型设置",()=>settingsDialog("model")));
    else actions.append(resume,control("在新标签继续",()=>guard(()=>resumeAgent(id,saved,true))));
    actions.append(control("删除断点",notice(error,async()=>{
        if(!confirm("永久删除本机服务中的这个断点和浏览器登记？"))return;
        const response=await fetch("/api/checkpoints/"+id,{method:"DELETE"});
        if(!response.ok&&response.status!==404)throw Error("删除断点失败，请检查本机服务。");
        forgetCheckpoint(id,"已删除");showAgentCheckpoints();
      })));
    list.replaceChildren(bar(control("返回断点列表",()=>showAgentCheckpoints())),details,
      reportElement("p","恢复后将自动移除此断点。"),actions);
  }
}

async function resumeAgent(id,saved,newTab){
  const source=saved.source;
  let mode=source.lens?"agent":"design";
  if(newTab){
    const zoom=source.zoom?{...source.zoom}:null;
    if(zoom)delete zoom.limits;
    await openProjectInTab({...initialTabData(source.lens??blankDesign),history:source.history,
      line:source.line,requirements:source.requirements,optimize:source.plan??source.working_plan,
      lock_plan:!!source.plan,zoom},true);
  }else if(source.lens&&$("mode").value==="continue")mode="continue";
  const body=newTab?source:agentRequest(mode,source.task,source.attachments??[]);
  $("agentMode").value=saved.mode;applyPreferences();
  $("workspaceInfo").close();
  if($("mode").value!==mode)selectMode(mode);else showSide(true);
  await queueCalculation("agent",body,(result,notes)=>finishChat(mode,body,result,notes),null,null,id);
  scrollChatEnd();
}

// Trial rows share the editor's columns, but never its input controls, solves or undo state.
let previewOwner=null,previewSequence=0;
const originalView=new WeakSet(),candidateViews=new WeakMap(),revealedChange=new WeakSet();
function metricText(point){
  const compact=n=>Number(n.toPrecision(6));
  return [
    point.method && point.method.toUpperCase()+" · "+point.variables+" 个变量",
    point.start && "起点 "+point.start+"/"+point.starts+" · 第 "+point.evaluation+" 次",
    point.merit!=null && "评价值 "+compact(point.merit),
    point.rms_um!=null && "加权 RMS "+compact(point.rms_um)+" μm",
    point.worst_rms && worstRmsText(point.worst_rms),
    point.violations!=null && "超限 "+point.violations+" 项"
  ].filter(Boolean).join("　");
}
function fillPreviewRows(design,baseline){
  const rows=document.createDocumentFragment();
  const text=value=>value==null?"∞":typeof value==="number"?String(+value.toPrecision(10)):String(value);
  const edge=(index,title,dist)=>[index,title,"","∞",dist,"空气","—","—","—","—","—","—",...asphericKeys.map(()=>"")];
  function values(s,index){
    return [index+1,asphericKeys.some(k=>s[k])?"非球面":"标准",s.comment??"",s.radius,s.gap,s.n,s.clear,
      s.mech??"自动",s.conic??0,s.stop?"是":"",({ideal:"理想",fresnel:"裸面",film:"薄膜"})[s.coating??"ideal"],"—",
      ...asphericKeys.map(k=>s[k]??0)];
  }
  function append(cells,old){
    const row=document.createElement("tr");
    cells.forEach((value,i)=>{
      const cell=row.insertCell();
      cell.textContent=text(value);
      const changed=!old||JSON.stringify(value)!==JSON.stringify(old[i]);
      if(changed&&i)cell.className="previewChange";
      cell.title=!old?"新增面":changed?"原值 "+(old[i]??"∞")+" → "+(value??"∞"):String(value??"∞");
    });
    rows.append(row);
  }
  append(edge(0,"物面",design.object_distance_mm),edge(0,"物面",baseline.object_distance_mm));
  design.surfaces.forEach((s,i)=>append(values(s,i),baseline.surfaces[i]&&values(baseline.surfaces[i],i)));
  const image=edge(design.surfaces.length+1,"像面","—");
  append(image,image);
  $("previewRows").replaceChildren(rows);
}
function fitLensPreview(){
  const sheet=$("sheet");
  if(!sheet.classList.contains("previewing"))return;
  const editor=sheet.getBoundingClientRect(),assistant=$("assistant").getBoundingClientRect();
  const room=assistant.width&&assistant.left>editor.left+340?Math.max(0,editor.right-assistant.left+6):0;
  sheet.style.setProperty("--preview-space",room+"px");
}
function refreshLensPreview(active){
  const ready=d=>d.live?.frame&&d.state==="running"&&!d.clientError&&!d.cancelPending&&d.canPreview?.();
  const job=active.find(d=>String(d.key)===selectedJobKey&&ready(d))??active.find(ready);
  const saved=candidate&&candidateViews.get(candidate);
  const review=!active.length&&saved?.session===conversation;
  const owner=job||(review?candidate:null);
  const frame=job?.live.frame??(review?{seq:1,lens:candidate,stage:"待采用候选",...saved.metrics}:null);
  let baseline;
  if(owner&&!originalView.has(owner)){
    try{baseline=read();}catch{/* Keep any incomplete edit visible. */}
  }
  const show=!!baseline;
  $("previewBar").hidden=!owner;
  $("previewTrajectory").hidden=!hasLiveTrajectory(job);
  if(show!==$("sheet").classList.contains("previewing")){
    $("sheet").classList.toggle("previewing",show);
    fitLensPreview();
  }
  $("previewRows").hidden=!show;
  if(!show){
    $("previewRows").replaceChildren();
    previewSequence=0;
  }
  if(owner){
    $("togglePreview").textContent=show?"查看原稿":job?"跟随试算":"查看候选";
    if(owner!==previewOwner||frame.seq!==previewSequence){
      $("previewStage").textContent=(show?frame.stage+" · 只读":"原稿")+" · "+frame.lens.name+
        " · "+frame.lens.surfaces.length+" 面"+(frame.revision!=null?" · v"+frame.revision:"");
      if(show){
        fillPreviewRows(frame.lens,baseline);
        if(owner!==previewOwner||!previewSequence||!revealedChange.has(owner)){
          const first=[...$("previewRows").querySelectorAll(".previewChange")].find(cell=>cell.offsetWidth);
          if(first&&!$("surfaceGrid").hidden){
            first.scrollIntoView({block:"center",inline:"nearest"});
            revealedChange.add(owner);
          }
        }
      }
      if(show)previewSequence=frame.seq;
    }
    const last=job?.live.trials?.at(-1);
    const warning=hasLiveTrajectory(job)&&last.error?
      "起点 "+last.start+" · "+last.stage+" #"+last.evaluation+" 无效，表中保留最近有效处方。":"";
    $("previewMetrics").textContent=show?warning+metricText(frame):"";
  }
  previewOwner=owner;
}

function trialTable(trials){
  const box=document.createElement("details");
  box.className="trialTable";
  box.append(reportElement("summary","收敛记录 · 最近 "+trials.length+" 次有效评价"));
  const table=document.createElement("table"),heading=table.createTHead().insertRow();
  for(const label of ["阶段","起点","次数","评价值","加权 RMS (μm)","超限","变量值（前 4 项）"])
    heading.append(reportElement("th",label));
  const body=table.createTBody();
  for(const t of trials){
    const row=body.insertRow();
    const values=Object.entries(t.parameters??{}).map(([key,val])=>key+" = "+Number(val.toPrecision(9)));
    for(const value of [t.stage,t.start,t.evaluation,+t.merit.toPrecision(7),+t.rms_um.toPrecision(7),t.violations,values.join("　")])
      row.insertCell().textContent=value??"—";
  }
  box.append(table);
  return box;
}

function refreshAgentLive(ownerJobs){
  const live=$("agentLive"),active=ownerJobs.filter(d=>d.name==="agent"&&d.session===conversation&&!d.reconnected);
  refreshLensPreview(ownerJobs.filter(d=>d.name==="optimize"||active.includes(d)));
  const ids=active.map(d=>String(d.key)),follow=atChatEnd();
  live.hidden=!active.length;
  $("agentWelcome").hidden=!!$("chat").childElementCount||!!active.length;
  if(!active.length){
    delete $("assistant").dataset.agentState;
  }else{
    const top=active[0]?.live??{};
    const hasActiveSub=(top.subagents??[]).some(x=>["queued","running","verifying"].includes(x.status));
    $("assistant").dataset.agentState=hasActiveSub?"subagents":top.tool?"tool":top.reply?"streaming":"thinking";
    syncDrawerAutoSubagent(hasActiveSub);
  }
  if(!active.length)syncDrawerAutoSubagent(false);
  for(const el of [...live.children])if(!ids.includes(el.dataset.key))el.remove();
  for(const d of active.slice().reverse()){
    let row=live.querySelector('[data-key="'+d.key+'"]');
    if(!row){
      row=document.createElement("section");row.dataset.key=d.key;row.className="agentLiveRun";
      const stage=reportElement("strong","");stage.className="grow";
      const pause=control("暂停",()=>pauseAgent(d));
      const stop=control("停止",()=>cancelJobDetail(d));
      const review=control("审阅终端命令",()=>d.live.mcp_approval?
        confirmMcp(d,d.live.mcp_approval):confirmCommand(d,d.live.approval));
      review.className="reviewCommand";
      const process=document.createElement("details");
      process.className="toolGroup";process.open=true;
      const sum=reportElement("summary","思考过程");
      const phaseStrip=document.createElement("div");phaseStrip.className="agentLivePhase";
      process.append(sum,phaseStrip,document.createElement("div"),
        document.createElement("div"),reportElement("p",""));
      row.append(reportElement("p",d.question),bar(stage,pause,stop),process,
        document.createElement("div"),document.createElement("div"),document.createElement("div"),
        review,document.createElement("div"),document.createElement("div"),document.createElement("div"));
      for(const file of d.attachments??[])row.firstChild.append(attachmentButton(file));
      live.append(row);
    }
    const [,head,process,subagentsBox,answers,reply,review,question,budget,runtimeMeta]=row.children,s=d.live??{};
    const subKey=JSON.stringify(s.subagents??[]);
    if(subagentsBox.dataset.value!==subKey){
      subagentsBox.dataset.value=subKey;
      subagentsBox.replaceChildren();
      if(s.subagents?.length)subagentsBox.append(subagentCollapsibleSection(s.subagents,null,true));
    }
    if(s.context_usage?.context_window)updateContextRing(s.context_usage);
    const metaKey=JSON.stringify([s.budget_usage??null,s.active_toolsets??[]]);
    if(runtimeMeta.dataset.value!==metaKey){
      runtimeMeta.dataset.value=metaKey;
      runtimeMeta.replaceChildren();
      const bEl=budgetSummaryElement(s.budget_usage);
      if(bEl)runtimeMeta.append(bEl);
      if(s.active_toolsets?.length){
        const packs=document.createElement("div");packs.className="budgetBar";
        packs.append(reportElement("span","已挂载工具包："));
        for(const pk of s.active_toolsets){
          const badge=reportElement("span",pk);badge.className="toolsetBadge";
          packs.append(badge);
        }
        runtimeMeta.append(packs);
      }
    }
    const [title,phaseStrip,plan,trace,activity]=process.children;
    const pause=head.children[1];
    pause.disabled=!jobCanCancel(d)||d.accepting===false||d.pauseRequested;
    pause.textContent=d.pauseRequested?"正在暂停…":"暂停";
    const stage="#"+d.key+" · "+(d.clientError||d.progress?.stage||jobStateText(d))+(s.round?" · 第 "+s.round+" 轮":"");
    if(head.firstChild.textContent!==stage)head.firstChild.textContent=stage;
    head.lastChild.disabled=!jobCanCancel(d);
    const planKey=JSON.stringify(s.steps);
    if(s.steps?.length&&plan.dataset.value!==planKey){
      plan.replaceChildren(planView(s.steps,plan.firstChild?.open??true));plan.dataset.value=planKey;
    }
    const events=s.timeline??[];
    if(events.length!==Number(trace.dataset.count??0)){
      trace.dataset.count=events.length;
      const lines=events.filter(t=>t.text||t.error||!["ask_user","update_plan"].includes(t.name));
      trace.className="agentTrace";
      trace.replaceChildren(...lines.map(t=>{
        if(t.text)return agentMessage(d.redact(t.text));
        const item=reportElement("div",d.redact(toolLabel(t)));
        item.className="traceToolDone"+(t.error?" error":"");
        return item;
      }));
    }
    if(s.clarifications?.length&&answers.dataset.count!==String(s.clarifications.length)){
      answers.dataset.count=s.clarifications.length;
      answers.replaceChildren(clarificationView(s.clarifications));
    }
    const value=d.redact(s.reply||s.console||"");
    const activeSubs=(s.subagents??[]).filter(x=>["queued","running","verifying"].includes(x.status));
    const state=activeSubs.length?"subagents":s.reply?"answer":s.tool?"tool":"waiting";
    if(process.dataset.phase!==state){
      process.open=state!=="answer";
      process.dataset.phase=state;
    }
    const phaseKey=state+"|"+(s.tool||"")+"|"+activeSubs.length+"|"+(s.subagents?.length||0)+"|"+!!s.context_usage?.compacting;
    if(phaseStrip.dataset.key!==phaseKey){
      phaseStrip.dataset.key=phaseKey;
      phaseStrip.dataset.phase=state;
      if(state==="tool"){
        phaseStrip.innerHTML='<span class="liveSpinner" aria-hidden="true"></span><span class="phaseText">正在调用 <b>'+escapeHtml(s.tool)+'</b></span>';
      }else if(state==="subagents"){
        phaseStrip.innerHTML='<span class="livePulseBars" aria-hidden="true"><i></i><i></i><i></i></span><span class="phaseText">并行子 Agent 探索中（'+activeSubs.length+' / '+(s.subagents?.length||0)+' 运行中）</span>';
      }else if(state==="answer"){
        phaseStrip.innerHTML='<span class="liveStreamDot" aria-hidden="true"></span><span class="phaseText">正在生成回复…</span>';
      }else{
        phaseStrip.innerHTML='<span class="liveThinkDots" aria-hidden="true"><i></i><i></i><i></i></span><span class="phaseText">'+(s.context_usage?.compacting?"正在压缩较早上下文…":"澄光正在思考…")+'</span>';
      }
    }
    title.textContent="思考过程 · "+(s.tool?"调用 "+s.tool:activeSubs.length?"并行子 Agent ("+activeSubs.length+")":s.reply?"生成回复":events.length?"整理结果":"思考中")+foldedLabel(s.context_usage);
    activity.textContent=s.context_usage?.compacting?"正在整理较早记录…":s.frame?[s.frame.stage,metricText(s.frame)].filter(Boolean).join(" · "):
      s.tool?jobProgressText(d):!events.length?"等待模型响应…":"";
    reply.classList.toggle("agentStreaming",!!value&&state==="answer");
    if(row.lastReply!==value){
      row.lastReply=value;
      reply.replaceChildren();
      if(value){
        reply.append(s.console?reportElement("pre",value):agentMessage(value));
        if(!s.console){
          const liveActions=bar(control("在画布实时阅读",()=>openAgentCanvas({kind:"markdown",title:"澄光 · 实时回复",markdown:value})));
          liveActions.className="liveReplyBar";
          reply.append(liveActions);
        }
      }
    }
    review.hidden=!(s.approval||s.mcp_approval)||d.pauseRequested;
    review.textContent=s.mcp_approval?"审阅 MCP · "+s.mcp_approval.tool:"审阅终端操作";
    if(s.question&&!d.pauseRequested){
      if(question.firstChild?.dataset.ticket!==s.question.ticket)question.replaceChildren(questionForm(d,s.question));
    }else if(question.firstChild)question.replaceChildren();
  }
  if(follow)scrollChatEnd();
  else $("jumpChat").hidden=atChatEnd();
  if(typeof refreshAgentDrawer==="function")refreshAgentDrawer();
}

// Manual commands have no model connection. Sending output to a model is a separate user action.
async function terminalDialog(){
  const owner=currentProjectTabId,config=await request("terminal");
  if(owner!==currentProjectTabId)return;
  const panel=info("本机终端");
  if(!config){
    panel.append("未启用。启动工作台前请配置 OPTIC_TERMINAL_ROOT 和 OPTIC_TERMINAL_TOKEN，并安装 Bash 或 PowerShell。");
    return;
  }
  panel.classList.add("terminalPanel");
  const session=projectTerminal(projectTabs.get(owner)),single=document.createElement("section");
  const live=control("交互会话",()=>switchView(true)),once=control("单次命令",()=>switchView(false));
  function switchView(active){
    session.view.hidden=!active;single.hidden=active;
    live.classList.toggle("primary",active);once.classList.toggle("primary",!active);
    if(active)session.focus();else command.focus();
  }
  const command=document.createElement("textarea"),key=terminalPassword(),
    timeout=document.createElement("input"),log=document.createElement("div"),error=reportElement("p","");
  timeout.type="number";timeout.min=1;timeout.max=600;timeout.value=60;
  command.rows=3;command.placeholder="每次从配置的工作目录启动新进程";command.className="commandInput";
  error.className="error";
  const submit=control("执行命令",notice(error,async()=>{
    if(!command.value.trim()||!key.value)throw Error("请填写命令和终端令牌。");
    const input=command.value,secret=key.value;
    submit.disabled=true;key.value="";
    try{
      const job=await request("terminal",{command:input,timeout:timeout.valueAsNumber},{"X-Terminal-Key":secret});
      const d={id:job.id,key:++jobSequence,name:"terminal",command:input,modelTask:false,
        owner:{project_id:owner,project_name:$("name").value,destination_title:"本机终端"},
        redact:jobText,input:JSON.stringify({timeout:timeout.valueAsNumber}),startedAt:performance.now(),submittedAt:new Date().toLocaleString(),
        state:"queued",terminal:false};
      jobDetails.unshift(d);
      startJobPolling(d,result=>{d.commandResult=result;d.archiveStatus="命令输出保留在本工程终端窗口。";});
      command.value="";draw();
    }finally{submit.disabled=false;}
  }));
  const views=new Map();
  function draw(){
    for(const d of jobDetails.filter(d=>d.name==="terminal"&&d.owner.project_id===owner).reverse()){
      if(!views.has(d)){
        const item=document.createElement("section");
        item.append(reportElement("pre",d.command),reportElement("pre",""),bar(
          reportElement("small",""),control("停止",()=>cancelJobDetail(d)),
          control("复用命令",()=>{command.value=d.command;command.focus();}),
          control("加入输入框",()=>{
            $("workspaceInfo").close();composeAgent("请分析以下本机终端结果。\n"+d.command+"\n"+JSON.stringify(d.commandResult,null,2));
          })));
        log.prepend(item);views.set(d,item);
      }
      const [,out,actions]=views.get(d).children,r=d.commandResult;
      const text=r?.output??d.live?.console??"";
      if(out.textContent!==text){out.textContent=text;out.scrollTop=out.scrollHeight;}
      actions.firstChild.textContent=r?((r.timed_out?"超时":"退出 "+r.exit_code)+" · "+r.elapsed_s+" s"+(r.truncated?" · 仅末 16 KiB":"")):
        d.error||d.clientError||jobStateText(d);
      actions.children[1].hidden=!jobCanCancel(d);
      actions.lastChild.hidden=!r;
    }
  }
  panel.append(bar(live,once,$("name").value+" · "+config.shell),
    reportElement("small","目录："+config.cwd+"（本机服务权限，输出保留末 16 KiB）"),session.view,single);
  single.append(command,bar(key,"超时 / 秒",timeout,submit),error,log);
  switchView(session.active||!jobDetails.some(d=>d.name==="terminal"&&d.owner.project_id===owner&&jobPending(d)));
  log.className="terminalLog";draw();
  const timer=setInterval(draw,400);
  $("workspaceInfo").addEventListener("close",()=>{
    key.value="";session.view.querySelector("input").value="";clearInterval(timer);
  },{once:true});
}
function setupAgentPanel(){
  setupAgentFiles();
  $("candidateToggle").onclick=()=>expandCandidate($("candidateDetails").hidden);
  const layout=new ResizeObserver(fitLensPreview);
  layout.observe($("sheet"));layout.observe($("assistant"));
  new MutationObserver(fitLensPreview).observe($("assistant"),{attributes:true,attributeFilter:["style","hidden"]});
  $("reasoningEffort").onchange=()=>{
    const key=activeModelKey(),settings=preferences.modelThinking;
    storePreferences({modelThinking:{...settings,[key]:{...settings[key],choice:$("reasoningEffort").value}}});
  };
  $("agentSource").onclick=()=>{
    if(candidate)originalView.add(candidate);
    selectMode("agent");refreshProjectJobs();
  };
  $("manualTools").onclick=()=>selectMode("optimize");
  $("withoutLens").onclick=()=>{
    if($("lockPlan").checked)return status("当前方案已锁定，请先解除锁定。",true);
    selectMode("design");
  };
  $("agentMenu").addEventListener("click",event=>{
    if(event.target.closest("button"))$("agentMenu").hidePopover();
  },true);
  $("previewTrajectory").onclick=()=>liveTrajectory(previewOwner);
  $("togglePreview").onclick=()=>{
    if(!previewOwner)return;
    if(originalView.has(previewOwner))originalView.delete(previewOwner);
    else originalView.add(previewOwner);
    refreshProjectJobs();
    if(!$("previewRows").hidden)switchSheet("surfaces");
  };
  $("inspectCandidate").onclick=()=>{
    if(!candidate)return;
    originalView.delete(candidate);
    candidateViews.set(candidate,{...candidateViews.get(candidate),session:conversation});
    switchSheet("surfaces");refreshProjectJobs();
  };
  refreshConversationExports();
  $("chatFeed").onscroll=()=>{$("jumpChat").hidden=atChatEnd();};
  $("jumpChat").onclick=scrollChatEnd;
  $("chatManageToggle").onclick=()=>{
    const box=$("chatManage");
    box.hidden=!box.hidden;$("agentRequirementsPanel").hidden=true;
    $("chatManageToggle").setAttribute("aria-expanded",String(!box.hidden));
    if(!box.hidden)$("chatSearch").focus();
  };
  $("agentRequirements").onclick=()=>{
    $("chatManage").hidden=true;$("chatManageToggle").setAttribute("aria-expanded","false");
    $("agentRequirementsPanel").hidden=!$("agentRequirementsPanel").hidden;
  };
  $("mentionSurface").onclick=async()=>{
    await guard(()=>{
      const s=read().surfaces[selected];
      if(!s)throw Error("请先在镜头表选择一个面。");
      const input=$("args");
      input.setRangeText(" @S"+(selected+1)+(s.comment?"（"+s.comment+"）":"")+" ",input.selectionStart,input.selectionEnd,"end");
      input.dispatchEvent(new Event("input"));
    });
    $("args").focus();
  };
  for(const [label,message] of [
    ["设计新镜头","请帮我新设计一支镜头。先核对用途、波段、焦距、孔径和尺寸要求，缺少必要条件时向我提问。"],
    ["诊断当前像质","请用真实追迹检查当前设计各视场的点列图和 MTF，找出最弱场点并解释可能原因。"],
    ["拟定优化计划","请先核对现有设计的约束和求解，提出可调变量、优化步骤和复核方法。"]
  ])$("agentStarters").append(control(label,()=>{
    composeAgent(message);
  }));
  $("agentConfig").onclick=()=>settingsDialog("agent");
  $("agentTools").onclick=()=>settingsDialog("tools");
  $("agentMcp").onclick=()=>settingsDialog("mcp");
  $("agentNotes").onclick=()=>settingsDialog("projectMemory");
  $("agentShell").onclick=()=>guard(terminalDialog);
  $("chatSessions").onclick=()=>toggleAgentDrawer();
  $("newChat").onclick=()=>switchChat();
  $("agentContext").onclick=()=>guard(previewAgent);
  setupAgentDrawerAndCanvas();
  $("agentCheckpoints").onclick=()=>showAgentCheckpoints();
}


// ---- 澄光内嵌会话侧栏、子 Agent 会话与分栏画布 (Canvas) ----
let agentDrawerTab="sessions";
let agentCanvasState={open:false,kind:"empty",title:"澄光画布",markdown:"",subagentId:null,subagents:null,runData:null};

function escapeHtml(str){
  return String(str??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

function collectSessionSubagents(){
  const items=[];
  for(const d of jobDetails){
    if(d.name==="agent"&&d.session===conversation&&!d.reconnected&&d.live?.subagents?.length){
      for(const s of d.live.subagents){
        items.push({...s,_live:true,_jobKey:d.key,_groupList:d.live.subagents,_runData:null});
      }
    }
  }
  conversation.forEach((turn,tIdx)=>{
    for(const run of turn.subagent_runs??[]){
      const list=(run.ranked??[]).map(r=>({
        id:r.id,status:r.status,strategy:r.strategy,rounds:r.model_requests,elapsed_s:r.elapsed_s,
        passed:r.verification?.passed_hard_constraints,merit:r.verification?.merit,
        worst_rms_um:r.verification?.worst_rms_um,worst_mtf:r.verification?.worst_mtf,
        goal:r.goal||r.summary||"",summary:r.summary,error:r.error,candidate_ref:r.candidate_ref,
        verification:r.verification,rank:r.rank,delta_merit:r.delta_merit,delta_worst_rms_um:r.delta_worst_rms_um,
        _live:false,_turn:tIdx+1,_runData:run
      }));
      for(const item of list){
        item._groupList=list;
        items.push(item);
      }
    }
  });
  return items;
}

let drawerAutoMode=(()=>{try{return localStorage.getItem("opticcopilot.drawerAuto")!=="0";}catch{return true;}})();
let drawerAutoOpened=false, drawerManualDismissed=false;
let subagentDisplayMode=(()=>{try{const v=localStorage.getItem("opticcopilot.subagentMode");return ["auto","open","collapsed"].includes(v)?v:"auto";}catch{return "auto";}})();

function setSubagentDisplayMode(mode){
  subagentDisplayMode=["auto","open","collapsed"].includes(mode)?mode:"auto";
  try{localStorage.setItem("opticcopilot.subagentMode",subagentDisplayMode);}catch{}
  for(const sec of document.querySelectorAll(".subagentSection")){
    const hasActive=sec.dataset.active==="true";
    sec.open=subagentDisplayMode==="open"?true:subagentDisplayMode==="collapsed"?false:hasActive;
    for(const b of sec.querySelectorAll("[data-sub-mode]")){
      b.classList.toggle("active",b.dataset.subMode===subagentDisplayMode);
    }
  }
}

function subagentCollapsibleSection(list,runData=null,isLive=false){
  const activeCount=list.filter(x=>["queued","running","verifying"].includes(x.status)).length;
  const doneCount=list.filter(x=>x.status==="done").length;
  const passedCount=list.filter(x=>x.passed===true).length;
  const hasActive=activeCount>0;
  const details=document.createElement("details");
  details.className="subagentSection";
  details.dataset.active=String(hasActive);
  details.open=subagentDisplayMode==="open"?true:subagentDisplayMode==="collapsed"?false:hasActive;

  const summary=document.createElement("summary");
  summary.className="subagentSectionHead";
  const title=document.createElement("span");
  title.className="subagentSectionTitle";
  const best=list.filter(x=>x.passed===true&&x.worst_rms_um!=null).sort((a,b)=>a.worst_rms_um-b.worst_rms_um)[0];
  const parts=[
    "子 Agent ("+(hasActive?activeCount+"/"+list.length+" 运行中":doneCount+"/"+list.length+" 完成")+")",
    passedCount?"通过 "+passedCount:null,
    best?"最优 RMS "+Number(best.worst_rms_um).toPrecision(4)+" μm":null
  ].filter(Boolean);
  title.textContent=parts.join(" · ");

  const modeGroup=document.createElement("span");
  modeGroup.className="subagentModePills";
  modeGroup.onclick=e=>e.stopPropagation();
  for(const [m,lbl] of [["auto","自动"],["open","展开"],["collapsed","收起"]]){
    const btn=document.createElement("button");
    btn.type="button";
    btn.dataset.subMode=m;
    btn.textContent=lbl;
    btn.className=subagentDisplayMode===m?"active":"";
    btn.title=m==="auto"?"运行时自动展开，完成后自动收起":m==="open"?"始终展开子 Agent 卡片":"始终收起为摘要条";
    btn.onclick=e=>{e.preventDefault();e.stopPropagation();setSubagentDisplayMode(m);};
    modeGroup.append(btn);
  }
  summary.append(title,modeGroup);
  if(runData){
    const canvasBtn=control("画布",e=>{e.preventDefault();e.stopPropagation();openSubagentRunInCanvas(runData);});
    canvasBtn.className="subagentQuickBtn";
    const popBtn=control("排行",e=>{e.preventDefault();e.stopPropagation();subagentStudyPanel(runData);});
    popBtn.className="subagentQuickBtn";
    summary.append(canvasBtn,popBtn);
  }
  details.append(summary,subagentLiveGrid(list,runData));
  return details;
}

function syncDrawerAutoSubagent(hasActiveSub){
  const drawer=$("agentSessionsDrawer");
  if(!drawer||!drawerAutoMode)return;
  if(hasActiveSub){
    if(drawer.hidden&&!drawerManualDismissed){
      drawerAutoOpened=true;
      toggleAgentDrawer(true,false);
      switchAgentDrawerTab("subagents");
    }else if(!drawer.hidden&&drawerAutoOpened){
      switchAgentDrawerTab("subagents");
    }
  }else{
    drawerManualDismissed=false;
    if(drawerAutoOpened&&!drawer.hidden){
      drawerAutoOpened=false;
      toggleAgentDrawer(false,false);
    }
  }
}

function toggleAgentDrawer(force,manual=true){
  const drawer=$("agentSessionsDrawer"),btn=$("chatSessions"),aside=$("assistant");
  if(!drawer)return;
  const open=force!=null?!!force:drawer.hidden;
  if(manual){
    drawerAutoOpened=false;
    drawerManualDismissed=!open;
  }
  drawer.hidden=!open;
  aside.classList.toggle("drawerOpen",open);
  if(btn)btn.setAttribute("aria-expanded",String(open));
  if(open){
    refreshAgentDrawer();
    if(agentDrawerTab==="sessions"&&manual)$("drawerSessionSearch")?.focus();
  }
}

function switchAgentDrawerTab(tab){
  agentDrawerTab=tab==="subagents"?"subagents":"sessions";
  const drawer=$("agentSessionsDrawer");
  if(!drawer)return;
  for(const b of drawer.querySelectorAll("[data-drawer-tab]")){
    const active=b.dataset.drawerTab===agentDrawerTab;
    b.classList.toggle("active",active);
    b.setAttribute("aria-selected",String(active));
  }
  $("drawerSessionsPane").hidden=agentDrawerTab!=="sessions";
  $("drawerSubagentsPane").hidden=agentDrawerTab!=="subagents";
  refreshAgentDrawer();
}

function refreshAgentDrawer(){
  const drawer=$("agentSessionsDrawer");
  if(!drawer)return;
  const subItems=collectSessionSubagents();
  const sCount=$("drawerSessionCount"),subCount=$("drawerSubagentCount");
  if(sCount)sCount.textContent=String(savedChats.length+1);
  if(subCount)subCount.textContent=String(subItems.length);
  if(drawer.hidden)return;

  const sList=$("drawerSessionList");
  const q=($("drawerSessionSearch")?.value||"").trim().toLowerCase();
  if(sList){
    sList.replaceChildren();
    const curTitle=currentChatName();
    const curPreview=conversation.at(-1)?.task||"尚未开始对话";
    const curRunning=jobDetails.find(d=>d.session===conversation&&jobPending(d));
    const curMatch=!q||curTitle.toLowerCase().includes(q)||conversation.some(t=>(t.task+" "+t.answer).toLowerCase().includes(q));
    if(curMatch){
      const card=document.createElement("div");card.className="sessionCard active";
      const top=document.createElement("div");top.className="sessionCardTop";
      const titleEl=reportElement("strong",curTitle);titleEl.className="sessionCardTitle";
      const badge=reportElement("span",curRunning?"运行中":"当前");
      badge.className="sessionStateBadge"+(curRunning?" running":" current");
      top.append(titleEl,badge);
      const meta=reportElement("small",conversation.length+" 轮 · "+Array.from(curPreview).slice(0,26).join(""));
      meta.className="sessionCardMeta";
      const ops=document.createElement("div");ops.className="sessionCardOps";
      ops.append(
        control("重命名",e=>{
          e.stopPropagation();
          const next=prompt("重命名当前会话：",curTitle);
          if(next!=null&&next.trim()){chatTitle=next.trim();refreshConversationExports();refreshProjectState();}
        }),
        control("整理记忆",e=>{
          e.stopPropagation();
          if(conversation.length)reviewChatMemory({title:curTitle,history:conversation});
        })
      );
      ops.lastChild.disabled=!conversation.length;
      card.append(top,meta,ops);
      sList.append(card);
    }

    savedChats.forEach((chat,index)=>{
      if(q&&![chat.title,...chat.history.flatMap(t=>[t.task,t.answer,...(t.steps??[]).map(s=>s.text)])].some(t=>String(t||"").toLowerCase().includes(q)))return;
      const card=document.createElement("div");card.className="sessionCard";
      const running=jobDetails.find(d=>d.session===chat.history&&jobPending(d));
      const stateText=running?(running.live?.approval||running.live?.mcp_approval?"待确认":running.live?.question?"待回答":"运行中"):chat.history.length+" 轮";
      const top=document.createElement("div");top.className="sessionCardTop";
      const titleEl=reportElement("strong",chat.title||"未命名会话");titleEl.className="sessionCardTitle";
      const badge=reportElement("span",stateText);
      badge.className="sessionStateBadge"+(running?" running":"");
      top.append(titleEl,badge);
      const preview=chat.history.at(-1)?.task||"空白会话";
      const meta=reportElement("small",Array.from(preview).slice(0,30).join(""));meta.className="sessionCardMeta";
      const ops=document.createElement("div");ops.className="sessionCardOps";
      ops.append(
        control("重命名",e=>{
          e.stopPropagation();
          const next=prompt("重命名会话：",chat.title);
          if(next!=null&&next.trim()){chat.title=next.trim();refreshAgentDrawer();refreshProjectState();}
        }),
        control("删除",e=>{
          e.stopPropagation();
          if(confirm("删除「"+chat.title+"」？")){savedChats.splice(index,1);refreshConversationExports();refreshProjectState();}
        })
      );
      card.append(top,meta,ops);
      card.onclick=()=>{switchChat(index);};
      sList.append(card);
    });
    if(!sList.childElementCount){
      sList.append(reportElement("p",q?"没有匹配的会话":"暂无历史会话，点击 ＋ 新建对话会自动归档当前会话。"));
    }
  }

  const subList=$("drawerSubagentList");
  if(subList){
    subList.replaceChildren();
    if(!subItems.length){
      subList.append(reportElement("p","暂无子 Agent 会话。当澄光执行并行探索（spawn_subagents）时，各分支会话会显示在这里。"));
    }else{
      for(const s of subItems){
        const card=document.createElement("button");
        card.type="button";
        card.className="subagentCard drawerSubCard"+(agentCanvasState.open&&agentCanvasState.subagentId===s.id?" selected":"");
        card.dataset.status=s.status||"queued";
        const head=document.createElement("header");
        const idWrap=document.createElement("span");idWrap.className="subagentIdWrap";
        const dot=document.createElement("i");dot.className="subagentDot";
        idWrap.append(dot,reportElement("strong",(s.rank?"#"+s.rank+" ":"")+s.id));
        const pill=reportElement("span",subagentStatusLabels[s.status]??s.status);pill.className="subagentStatusPill";
        head.append(idWrap,pill);
        card.append(head);
        const strat=subagentStrategyLabels[s.strategy]??s.strategy;
        const meta=[s._live?"实时运行":s._turn?"第 "+s._turn+" 轮":null,strat,
          s.elapsed_s?Number(s.elapsed_s).toFixed(1)+" s":null].filter(Boolean).join(" · ");
        card.append(reportElement("small",meta));
        if(s.worst_rms_um!=null||s.merit!=null){
          const m=[s.passed===true?"✓ 通过":s.passed===false?"⚠ 超限":s.status==="done"?"未判定":null,
            s.worst_rms_um!=null?"RMS "+Number(s.worst_rms_um).toPrecision(4)+" μm":null,
            s.worst_mtf!=null?"MTF "+Number(s.worst_mtf).toPrecision(3):null].filter(Boolean).join(" · ");
          if(m){const ml=reportElement("small",m);ml.className="subagentMetrics";card.append(ml);}
        }
        card.onclick=()=>openSubagentInCanvas(s,s._groupList||subItems,s._runData||null);
        subList.append(card);
      }
    }
  }
}

function toggleAgentCanvas(force){
  const pane=$("agentCanvas"),btn=$("agentCanvasToggle"),aside=$("assistant");
  if(!pane)return;
  const open=force!=null?!!force:pane.hidden;
  agentCanvasState.open=open;
  pane.hidden=!open;
  aside.classList.toggle("canvasOpen",open);
  if(btn)btn.setAttribute("aria-expanded",String(open));
  if(open&&agentCanvasState.kind==="empty")renderCanvasEmpty();
  fitLensPreview();
}

function openAgentCanvas(spec){
  agentCanvasState={...agentCanvasState,...spec,open:true};
  const pane=$("agentCanvas"),body=$("agentCanvasBody"),tabs=$("agentCanvasTabs");
  if(!pane||!body)return;
  toggleAgentCanvas(true);
  const kindLabels={markdown:"文档画布",diagram:"节点图画布",subagent:"子 Agent 会话",candidate:"候选对比",empty:"澄光画布"};
  $("agentCanvasKind").textContent=kindLabels[spec.kind]??"画布";
  $("agentCanvasKind").dataset.kind=spec.kind||"empty";
  $("agentCanvasTitle").textContent=spec.title||"澄光画布";
  tabs.hidden=true;tabs.replaceChildren();
  body.replaceChildren();

  if(spec.kind==="markdown"){
    body.append(agentMessage(spec.markdown||""));
  }else if(spec.kind==="diagram"&&typeof mountDiagramWidget==="function"){
    const initCode=spec.code||spec.markdown||(typeof DIAGRAM_TEMPLATES!=="undefined"?DIAGRAM_TEMPLATES[0].code:"");
    agentCanvasState.markdown=initCode;
    mountDiagramWidget(body,{
      code:initCode,
      compact:false,
      title:spec.title||"流程图",
      showEditor:Boolean(spec.showEditor),
      onChange:(nextCode,nextTitle)=>{
        agentCanvasState.markdown=nextCode;
        if(nextTitle)$("agentCanvasTitle").textContent=nextTitle;
      }
    });
  }else if(spec.kind==="candidate"){
    const wrap=document.createElement("div");wrap.className="canvasCandidateView";
    if($("changes").innerHTML)wrap.append(reportElement("h4","处方变更摘要"),Object.assign(document.createElement("div"),{innerHTML:$("changes").innerHTML}));
    if($("comparison").innerHTML)wrap.append(reportElement("h4","基准与候选对比"),Object.assign(document.createElement("div"),{innerHTML:$("comparison").innerHTML}));
    if(!wrap.childElementCount)wrap.append(reportElement("p","当前没有待审阅的候选设计。"));
    body.append(wrap);
  }else if(spec.kind==="subagent"){
    renderSubagentCanvas(spec);
  }else{
    renderCanvasEmpty();
  }
}

function renderCanvasEmpty(){
  const body=$("agentCanvasBody");
  if(!body)return;
  $("agentCanvasKind").textContent="画布";
  $("agentCanvasKind").dataset.kind="empty";
  $("agentCanvasTitle").textContent="澄光画布";
  $("agentCanvasTabs").hidden=true;
  body.replaceChildren();
  const box=document.createElement("div");box.className="canvasEmpty";
  box.append(reportElement("h4","侧边画布"),reportElement("p","并排阅读长回复、绘制可拖拽 Mermaid 流程图，或核对候选处方与子 Agent 分支。"));
  const actions=document.createElement("div");actions.className="canvasEmptyActions";
  const lastTurn=conversation.at(-1);
  if(lastTurn?.answer){
    actions.append(control("打开最新澄光回复",()=>openAgentCanvas({kind:"markdown",title:"第 "+conversation.length+" 轮 · 澄光回复",markdown:lastTurn.answer})));
  }
  const subs=collectSessionSubagents();
  if(subs.length){
    actions.append(control("查看子 Agent 会话（"+subs.length+"）",()=>openSubagentInCanvas(subs[0],subs[0]._groupList||subs,subs[0]._runData||null)));
  }
  if(typeof candidate!=="undefined"&&candidate){
    actions.append(control("查看当前候选对比",()=>openCandidateInCanvas()));
  }
  if(typeof mountDiagramWidget==="function"){
    actions.append(control("新建流程图 / Mermaid",()=>openAgentCanvas({
      kind:"diagram",
      title:"光学设计闭环流程",
      code:typeof DIAGRAM_TEMPLATES!=="undefined"?DIAGRAM_TEMPLATES[0].code:"",
      showEditor:true
    })));
  }
  if(actions.childElementCount)box.append(actions);
  body.append(box);
}

function openSubagentRunInCanvas(runData){
  const list=(runData.ranked??[]).map(r=>({
    id:r.id,status:r.status,strategy:r.strategy,rounds:r.model_requests,elapsed_s:r.elapsed_s,
    passed:r.verification?.passed_hard_constraints,merit:r.verification?.merit,
    worst_rms_um:r.verification?.worst_rms_um,worst_mtf:r.verification?.worst_mtf,
    goal:r.goal||r.summary||"",summary:r.summary,error:r.error,candidate_ref:r.candidate_ref,
    verification:r.verification,rank:r.rank,delta_merit:r.delta_merit,delta_worst_rms_um:r.delta_worst_rms_um
  }));
  if(!list.length)return;
  openSubagentInCanvas(list[0],list,runData);
}

function openSubagentInCanvas(sub,list=null,runData=null){
  const group=list&&list.length?list:[sub];
  const mdLines=[
    "# 子 Agent · "+sub.id,
    "- 策略："+(subagentStrategyLabels[sub.strategy]??sub.strategy??"—"),
    "- 状态："+(subagentStatusLabels[sub.status]??sub.status??"—"),
    sub.elapsed_s?"- 耗时："+sub.elapsed_s+" s":null,
    sub.merit!=null?"- 评价值："+Number(sub.merit).toPrecision(6):null,
    sub.worst_rms_um!=null?"- 最差 RMS："+Number(sub.worst_rms_um).toPrecision(6)+" μm":null,
    sub.worst_mtf!=null?"- 最低 MTF："+Number(sub.worst_mtf).toPrecision(4):null,
    sub.candidate_ref?"- 候选引用：`"+sub.candidate_ref+"`":null,
    sub.goal?"\n## 目标\n"+sub.goal:null,
    sub.summary?"\n## 分支总结\n"+sub.summary:null,
    sub.error?"\n## 错误信息\n"+sub.error:null,
  ].filter(Boolean).join("\n");
  openAgentCanvas({
    kind:"subagent",
    title:"子 Agent · "+sub.id,
    markdown:mdLines,
    subagentId:sub.id,
    subagent:sub,
    subagents:group,
    runData
  });
  refreshAgentDrawer();
}

function renderSubagentCanvas(spec){
  const body=$("agentCanvasBody"),tabs=$("agentCanvasTabs");
  const sub=spec.subagent,group=spec.subagents||[sub];
  if(group.length>1){
    tabs.hidden=false;
    for(const item of group){
      const b=document.createElement("button");
      b.type="button";
      b.className="canvasSubTab"+(item.id===sub.id?" active":"");
      b.dataset.status=item.status||"queued";
      b.innerHTML='<i class="subagentDot"></i><span>'+escapeHtml((item.rank?"#"+item.rank+" ":"")+item.id)+'</span>';
      b.onclick=()=>openSubagentInCanvas(item,group,spec.runData);
      tabs.append(b);
    }
  }
  const wrap=document.createElement("div");wrap.className="canvasSubagentDetail";
  const metaBar=document.createElement("div");metaBar.className="canvasMetaBar";
  const st=reportElement("span",subagentStatusLabels[sub.status]??sub.status);
  st.className="subagentStatusPill";st.dataset.status=sub.status;
  const strat=reportElement("span",subagentStrategyLabels[sub.strategy]??sub.strategy??"并行分支");
  strat.className="toolsetBadge";
  metaBar.append(st,strat);
  if(sub.rounds)metaBar.append(reportElement("small","第 "+sub.rounds+" 轮"));
  if(sub.elapsed_s)metaBar.append(reportElement("small",Number(sub.elapsed_s).toFixed(1)+" s"));
  wrap.append(metaBar);

  const kpis=document.createElement("div");kpis.className="canvasKpiGrid";
  const addKpi=(label,val,tone="")=>{
    const card=document.createElement("div");card.className="canvasKpi"+(tone?" "+tone:"");
    card.append(reportElement("small",label),reportElement("strong",val));
    kpis.append(card);
  };
  if(sub.passed!=null)addKpi("硬约束",sub.passed?"通过":"存在超限",sub.passed?"ok":"warn");
  else if(sub.verification)addKpi("硬约束","未判定");
  if(sub.verification?.limits_note)wrap.append(reportElement("p",sub.verification.limits_note));
  if(sub.merit!=null)addKpi("评价值",Number(sub.merit).toPrecision(5)+(sub.delta_merit!=null?" ("+(sub.delta_merit>0?"+":"")+Number(sub.delta_merit).toPrecision(3)+")":""));
  if(sub.worst_rms_um!=null)addKpi("最差 RMS",Number(sub.worst_rms_um).toPrecision(5)+" μm");
  if(sub.worst_mtf!=null)addKpi("最低 MTF",Number(sub.worst_mtf).toPrecision(4));
  if(sub.verification?.min_ray_fraction!=null)addKpi("最低通光",(sub.verification.min_ray_fraction*100).toFixed(1)+"%");
  if(sub.verification?.verify_rings)addKpi("复核采样",sub.verification.verify_rings+" 环");
  if(kpis.childElementCount)wrap.append(kpis);

  const saved=spec.runData?.ranked?.find(row=>row.candidate_ref===sub.candidate_ref);
  if(sub.candidate_ref&&saved?.candidate){
    const refBar=bar(
      reportElement("code",sub.candidate_ref),
      control("复核并选用候选",()=>{
        composeAgent("请调用 adopt_subagent_candidate，按当前条件复核并选用候选 "+sub.candidate_ref+"。");
      })
    );
    refBar.className="canvasRefBar";
    wrap.append(refBar);
  }else if(sub.candidate_ref){
    wrap.append(reportElement("small","此记录未保存分支镜头，仅可查看原报告。"));
  }
  if(sub.goal){
    wrap.append(reportElement("h4","探索目标"),reportElement("p",sub.goal));
  }
  if(sub.error){
    const err=reportElement("div",sub.error);err.className="canvasErrorBox";
    wrap.append(reportElement("h4","异常信息"),err);
  }
  if(sub.summary){
    wrap.append(reportElement("h4","分支结论"),agentMessage(sub.summary));
  }
  if(sub.verification&&Object.keys(sub.verification).length){
    wrap.append(expandable("统一复算指标 JSON",()=>JSON.stringify(sub.verification,null,2)));
  }
  if(spec.runData){
    wrap.append(bar(control("打开完整排行榜弹窗",()=>subagentStudyPanel(spec.runData))));
  }
  body.append(wrap);
}

function openCandidateInCanvas(){
  openAgentCanvas({kind:"candidate",title:"候选处方对比",markdown:$("changes").textContent+"\n\n"+$("comparison").textContent});
}

function setupAgentDrawerAndCanvas(){
  const drawer=$("agentSessionsDrawer");
  if(drawer){
    for(const b of drawer.querySelectorAll("[data-drawer-tab]")){
      b.onclick=()=>switchAgentDrawerTab(b.dataset.drawerTab);
    }
    $("closeAgentDrawer").onclick=()=>toggleAgentDrawer(false,true);
    const autoBtn=$("drawerAutoToggle");
    if(autoBtn){
      autoBtn.setAttribute("aria-pressed",String(drawerAutoMode));
      autoBtn.classList.toggle("active",drawerAutoMode);
      autoBtn.onclick=()=>{
        drawerAutoMode=!drawerAutoMode;
        try{localStorage.setItem("opticcopilot.drawerAuto",drawerAutoMode?"1":"0");}catch{}
        autoBtn.setAttribute("aria-pressed",String(drawerAutoMode));
        autoBtn.classList.toggle("active",drawerAutoMode);
        autoBtn.title=drawerAutoMode?"自动模式：子 Agent 运行时自动展开，完成后自动收起":"手动模式：仅手动展开或隐藏侧栏";
      };
    }
    $("drawerSessionSearch").oninput=()=>refreshAgentDrawer();
    $("drawerNewChat").onclick=()=>{switchChat();refreshAgentDrawer();};
  }
  const toggleBtn=$("agentCanvasToggle");
  if(toggleBtn)toggleBtn.onclick=()=>toggleAgentCanvas();
  const closeBtn=$("agentCanvasClose");
  if(closeBtn)closeBtn.onclick=()=>toggleAgentCanvas(false);
  const wideBtn=$("agentCanvasWide");
  if(wideBtn)wideBtn.onclick=()=>{
    const wide=$("assistant").classList.toggle("canvasWide");
    wideBtn.setAttribute("aria-pressed",String(wide));
    wideBtn.textContent=wide?"还原":"宽屏";
    fitLensPreview();
  };
  const copyBtn=$("agentCanvasCopy");
  if(copyBtn)copyBtn.onclick=()=>{
    const content=agentCanvasState.markdown||$("agentCanvasBody")?.innerText||"";
    if(content)copyWorkbenchText(content,"复制画布内容");
  };
  const exportBtn=$("agentCanvasExport");
  if(exportBtn)exportBtn.onclick=()=>{
    const content=agentCanvasState.markdown||$("agentCanvasBody")?.innerText||"";
    if(!content)return;
    const isDiag=agentCanvasState.kind==="diagram";
    const ext=isDiag?".mmd":".md";
    const mime=isDiag?"text/plain;charset=utf-8":"text/markdown;charset=utf-8";
    const fname=(agentCanvasState.title||"澄光画布").replace(/[\\/:*?"<>|]/g,"_")+ext;
    saveBlob(new Blob([content+"\n"],{type:mime}),fname);
  };
  const candCanvas=$("candidateCanvasBtn");
  if(candCanvas)candCanvas.onclick=()=>openCandidateInCanvas();
}

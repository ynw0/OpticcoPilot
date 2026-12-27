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
  for(const pre of body.querySelectorAll("pre")){
    const code=pre.textContent;
    pre.after(control("复制代码",()=>copyWorkbenchText(code,"复制代码")));
  }
  return body;
}

// Only conversation text is portable. Keep live tool cards and unfinished edits in this tab.
let savedChats=[], chatTitle="";
const chatViews=new WeakMap();
function currentChatName(){
  return chatTitle||Array.from(conversation[0]?.task??"").slice(0,44).join("").trim()||"新对话";
}
function composeAgent(text){
  if(!chatModes.includes($("mode").value))selectMode("agent");
  const box=$("args");
  if(box.value.trim()&&box.value!==text&&!confirm("替换尚未发送的内容？"))return;
  box.value=text;$("chat").dataset.draft=text;box.focus();
}
function switchChat(index=-1){
  const next=index<0?null:savedChats.splice(index,1)[0];
  const log=$("chat"),draft=$("args").value;
  if(conversation.length||draft.trim()||jobDetails.some(d=>d.session===conversation&&jobPending(d))){
    savedChats.unshift({title:currentChatName(),history:conversation});
    chatViews.set(conversation,{nodes:[...log.childNodes],draft});
  }
  clearChat();
  if(next){
    const view=chatViews.get(next.history);
    chatTitle=next.title;
    if(view){
      conversation=next.history;log.replaceChildren(...view.nodes);
      $("args").value=log.dataset.draft=view.draft;
    }else for(const turn of next.history)logTurn(turn.task,{...turn,actions:[]});
  }
  refreshConversationExports();refreshChatSearch();refreshProjectState();refreshProjectJobs();
  log.scrollTop=log.scrollHeight;$("args").focus();
}
function deliverChatReply(tab,session,task,response,notes){
  const state=tab.state;
  // A late reply may append to its own transcript, never to the current lens or another chat.
  const current=state?.conversation===session;
  const view=chatViews.get(session);
  if(!current&&!(state?.savedChats??savedChats).some(t=>t.history===session))return false;
  const nodes=current?state.nodes.chat:view.nodes,fragment=document.createDocumentFragment();
  logTurn(task,response,notes,session,fragment);
  nodes.push(...fragment.childNodes);
  if(state){tab.dirty=true;renderProjectTabs();}
  return true;
}
function sessionManager(){
  const panel=info("澄光 · 当前工程会话");
  const title=document.createElement("input"),query=document.createElement("input"),list=document.createElement("div");
  title.value=currentChatName();title.maxLength=120;query.type="search";query.placeholder="搜索会话标题与正文";
  const update=()=>{chatTitle=title.value.trim();refreshConversationExports();refreshProjectState();};
  panel.append(bar("当前",title,control("重命名",update)),bar(query),list);
  function render(){
    list.replaceChildren();
    savedChats.forEach((chat,index)=>{
      const q=query.value.trim().toLowerCase();
      if(q&&![chat.title,...chat.history.flatMap(t=>[t.task,t.answer])].some(t=>t.toLowerCase().includes(q)))return;
      const name=reportElement("span",chat.title);name.className="grow";
      const running=jobDetails.find(d=>d.session===chat.history&&jobPending(d));
      const state=running?(running.live?.approval?"等待确认":"运行中"):chat.history.length+" 轮";
      list.append(bar(name,state,control("打开",()=>{
        $("workspaceInfo").close();switchChat(index);
      }),control("删除",()=>{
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
  const outcome=step.error?"失败":step.name==="memory"?"已提议":step.timed_out?"超时":step.exit_code!=null?"退出 "+step.exit_code:
    step.output_revision!==step.input_revision?"候选 v"+step.output_revision:"完成";
  return step.name+" · "+outcome+" · "+step.elapsed_s+" s";
}
function toolCard(action){
  const data=action.result,failed=data.error||data.timed_out||data.exit_code;
  const card=expandable(toolLabel({...action,error:data.error,timed_out:data.timed_out,exit_code:data.exit_code}),()=>{
    const args=typeof action.arguments==="string"?action.arguments:JSON.stringify(action.arguments,null,2);
    return "输入 v"+action.input_revision+" → v"+action.output_revision+"\n"+args+"\n\n"+
      JSON.stringify(data,(key,v)=>["zip","zmx"].includes(key)?"见下载文件":v,2);
  });
  card.className="agentTool"+(failed?" error":"");
  if(data.error)card.firstChild.title=data.error;
  return card;
}
async function previewAgent(){
  const task=$("args").value.trim(),body=agentRequest($("mode").value,task||"预览");
  const settings=assistantOptions();
  const preview=await request("agent/context",{...body,settings});
  const turns=settings.history_turns?conversation.slice(-settings.history_turns):conversation;
  const panel=info("澄光 · 本轮上下文");
  panel.append(bar($("model").textContent,settings.mode==="plan"?"只读规划":"设计",
    turns.length+" / "+conversation.length+" 轮",preview.tools.length+" 个工具",
    control("智能体设置",()=>settingsDialog("agent")),control("工具权限",()=>settingsDialog("tools"))));
  panel.append(expandable("系统提示词",()=>preview.system),
    expandable("镜头、需求与启用记忆",()=>preview.context),
    expandable("携带的历史对话",()=>turns.map(t=>t.task+"\n"+t.answer).join("\n\n")),
    expandable("当前输入",()=>task||"尚未输入"));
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
    project:projectMemory.enabled?projectMemory.entries.filter(x=>x.on):[]};
}
function memoryCard(change,notes){
  const global=change.target==="global",remove=change.action==="delete";
  const original=change.action==="add"?null:notes[change.target][change.entry-1];
  const card=document.createElement("section"),error=reportElement("div","");
  card.className="agentMemory";error.className="error";
  const label=(global?"全局":"项目")+"记忆 · "+({add:"新增",update:"修改",delete:"删除"})[change.action];
  card.append(reportElement("strong",label+"待审阅"));
  if(original)card.append(reportElement("p",[original.scope,original.text].filter(Boolean).join("\n")));
  const scope=document.createElement("input"),text=document.createElement("textarea");
  scope.value=change.scope;scope.placeholder="适用范围";scope.maxLength=2000;
  text.value=change.text;text.rows=3;text.maxLength=12000;
  if(!remove){if(!global)card.append(scope);card.append(text);}
  function apply(){
    if(!(global?preferences.useMemory:projectMemory.enabled))throw Error("该记忆库已关闭。");
    const items=[...(global?preferences.memory:projectMemory.entries)];
    if(global){
      const stored=JSON.parse(localStorage.getItem("optic.preferences")||"{}");
      if(JSON.stringify(stored.memory??[])!==JSON.stringify(items)||!stored.useMemory)
        throw Error("其他页面修改了全局记忆，请先刷新。");
    }
    const index=original?items.indexOf(original):items.length;
    if(index<0||(!original&&change.action!=="add"))throw Error("原条目已变更，请在记忆设置中核对。");
    if(remove)items.splice(index,1);
    else{
      const row={on:true,text:text.value.trim()};
      if(!global)Object.assign(row,{scope:scope.value.trim(),version:original?.version??null});
      if(!row.text||!global&&!row.scope)throw Error("请补充适用范围与正文。");
      if(items.some((i,j)=>j!==index&&i.text===row.text&&i.scope===row.scope))throw Error("相同条目已存在。");
      items[index]=row;
    }
    if(items.length>40||items.reduce((n,i)=>n+i.text.length+(i.scope?.length??0),0)>12000)
      throw Error("该记忆库最多 40 条、12000 字。");
    assistantOptions(global?items:preferences.memory,global?projectMemory:{...projectMemory,entries:items});
    if(global)storePreferences({memory:items});else projectMemory={...projectMemory,entries:items};
    card.replaceChildren(label+"已应用");refreshProjectState();
  }
  card.append(error,bar(control(remove?"确认删除":"保存",notice(error,apply)),
    control("忽略",()=>card.replaceChildren(label+"已忽略"))));
  return card;
}

function terminalPassword(){
  const key=document.createElement("input");
  key.type="password";key.autocomplete="off";key.placeholder="本机终端令牌";
  return key;
}
function confirmCommand(detail,command){
  const panel=info("澄光申请执行本机命令"),key=terminalPassword(),error=reportElement("p","");
  error.className="error";
  const approve=control("批准这一条",notice(error,async()=>{
    approve.disabled=true;
    try{
      await request("jobs/"+detail.id+"/terminal",{ticket:command.ticket,allow:true},{"X-Terminal-Key":key.value});
      $("workspaceInfo").close();
    }finally{key.value="";approve.disabled=false;}
  }));
  panel.append(reportElement("p",command.shell+" · "+command.cwd+" · "+command.timeout+" s"),
    reportElement("pre",command.command),reportElement("p","使用服务进程的本机权限。请确认输出不含敏感信息。"),
    reportElement("strong","输出将发送给 "+detail.modelTarget),
    bar(key,approve,control("拒绝",notice(error,async()=>{
      await request("jobs/"+detail.id+"/terminal",{ticket:command.ticket,allow:false});
      $("workspaceInfo").close();
    }))),error);
  $("workspaceInfo").addEventListener("close",()=>{key.value="";},{once:true});
}
function refreshAgentLive(ownerJobs){
  const live=$("agentLive"),active=ownerJobs.filter(d=>d.name==="agent"&&d.session===conversation&&!d.reconnected);
  const ids=active.map(d=>String(d.key));
  live.hidden=!active.length;
  for(const el of [...live.children])if(!ids.includes(el.dataset.key))el.remove();
  for(const d of active){
    let row=live.querySelector('[data-key="'+d.key+'"]');
    if(!row){
      row=document.createElement("section");row.dataset.key=d.key;
      const stage=reportElement("strong","");stage.className="grow";
      row.append(bar(stage,control("停止",()=>cancelJobDetail(d))),reportElement("small",d.question),
        reportElement("div",""),reportElement("pre",""),control("审阅终端命令",()=>confirmCommand(d,d.live.approval)));
      live.append(row);
    }
    const [head,,trace,reply,review]=row.children,s=d.live??{};
    head.firstChild.textContent="#"+d.key+" · "+(d.clientError||d.progress?.stage||jobStateText(d))+(s.round?" · "+s.round+" 轮":"");
    head.lastChild.disabled=!jobCanCancel(d);
    const steps=d.redact((s.timeline??[]).map(t=>t.text??toolLabel(t)).join("\n"));
    if(trace.textContent!==steps){trace.textContent=steps;trace.scrollTop=trace.scrollHeight;}
    const value=d.redact(s.reply||s.console||"");
    if(reply.textContent!==value){
      const follow=reply.scrollTop+reply.clientHeight>=reply.scrollHeight-15;
      reply.textContent=value;if(follow)reply.scrollTop=reply.scrollHeight;
    }
    review.hidden=!s.approval;
  }
}

// Manual commands have no model connection. Sending output to a model is a separate user action.
async function terminalDialog(){
  const config=await request("terminal"),panel=info("本机终端");
  if(!config){
    panel.append("未启用。启动工作台前请配置 OPTIC_TERMINAL_ROOT 和 OPTIC_TERMINAL_TOKEN，并安装 Bash 或 PowerShell。");
    return;
  }
  const owner=currentProjectTabId,command=document.createElement("textarea"),key=terminalPassword(),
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
  panel.append(reportElement("p",config.shell+" · "+config.cwd),
    reportElement("p","命令以本机服务权限运行，工作目录不限制文件访问。输出保留末 16 KiB，仅在手动加入对话并发送后提供给模型。"),
    command,bar(key,"超时 / 秒",timeout,submit),error,log);
  log.className="terminalLog";draw();
  const timer=setInterval(draw,400);
  $("workspaceInfo").addEventListener("close",()=>{key.value="";clearInterval(timer);},{once:true});
}
function setupAgentPanel(){
  refreshConversationExports();
  $("agentConfig").onclick=()=>settingsDialog("agent");
  $("agentTools").onclick=()=>settingsDialog("tools");
  $("agentNotes").onclick=()=>settingsDialog("projectMemory");
  $("agentShell").onclick=()=>guard(terminalDialog);
  $("chatSessions").onclick=sessionManager;
  $("newChat").onclick=()=>switchChat();
  $("agentContext").onclick=()=>guard(previewAgent);
}

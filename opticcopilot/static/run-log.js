"use strict";

// A conversation owns its runs. Changing tabs or switching conversations cannot
// redirect a late response. Keep heavy arrays by reference, outside model history.
const conversationRuns=new WeakMap();
function beginRunLog(detail,submitted,resumed){
  const session=detail.session;
  const runs=conversationRuns.get(session)??[];
  conversationRuns.set(session,runs);
  const {task,lens,line,plan,working_plan,zoom,requirements}=submitted;
  const run={
    name:detail.name,started_at:new Date(detail.startedEpoch).toISOString(),status:"pending",resumed,
    previous_turns:submitted.history?.length??0,model:$("model").textContent,
    mode:$("agentMode").value,reasoning_effort:$("reasoningEffort").value,
    input:{task,lens,line,plan,working_plan,zoom,requirements,attachments:submitted.attachments?.map(fileSummary)}
  };
  runs.push(run);
  return run;
}
function finishRunLog(run,detail){
  if(!run)return;
  const result=detail.resultRecord?.result;
  run.status=result?.incomplete?"incomplete":detail.serverMissing?"unknown":detail.state??"submission_failed";
  run.finished_at=new Date().toISOString();
  run.elapsed_ms=Math.round(detail.endedAt-detail.startedAt);
  run.error=detail.error||detail.clientError||undefined;
  run.disposition=detail.archiveStatus;
  if(result){
    run.result=result;
  }else if(detail.live){
    const {round,reply,timeline,steps,clarifications,question,context_usage}=detail.live;
    run.partial={round,reply,timeline,steps,clarifications,question:question?.question,context_usage};
  }
}

function logSession(title,history){
  const runs=conversationRuns.get(history)??[];
  return {title,turns:history,runs};
}
function runLogSessions(){
  return [logSession(currentChatName(),conversation),...savedChats.map(c=>logSession(c.title,c.history))];
}

// Do not export service settings, reconnection capabilities or terminal I/O.
// Tool arguments can be a serialized JSON value and need the same filtering.
function logValue(key,value){
  if(key==="attachments"&&value?.[0]?.images)return value.map(fileSummary);
  const normalized=key.toLowerCase().replace(/[-_]/g,"");
  if(hiddenInputKeys.has(normalized)||["taskid","jobid","checkpointid","resumekey","ticket","settings",
     "reasoningcontent","reasoning","systemprompt","console","authorization"].includes(normalized))return undefined;
  if(["zip","zmx","mcp_files"].includes(key))return "[独立文件已省略]";
  if(value?.name==="terminal"&&(value.arguments!==undefined||value.result!==undefined)){
    return {tool:"terminal",omitted:true,elapsed_s:value.elapsed_s,exit_code:value.result?.exit_code,
      timed_out:value.result?.timed_out,error:value.result?.error?"终端执行失败":undefined};
  }
  if(typeof value!=="string")return value;
  if(key==="arguments"){
    try{return JSON.parse(value);}catch{return "[无法解析的工具参数已省略]";}
  }
  const redacted = typeof subagentKey==="string" && subagentKey ? jobText(jobText(value,modelKey),subagentKey) : jobText(value,modelKey);
  return redacted.replace(/https?:\/\/[^\s'"]+(?:\/chat\/completions|\/responses|\/v1\/messages|:streamGenerateContent|:generateContent)\b/gi,"[模型服务地址]").replace(/((?:api[_-]?key|access[_-]?token|password|密钥|口令|密码)\s*[:=：]\s*)[^\s,，;；]+/gi,"$1[已隐藏]");
}
function exportRunLog(){
  const sessions=runLogSessions();
  const manual=records.filter(({item})=>!["agent","design","continue","terminal","requirements"].includes(item.name));
  let editor=null,editor_error;
  try{if($("rows").rows.length)editor=read();}catch(error){editor_error=error.message;}
  const data={
    format:"opticcopilot.run-log/1",exported_at:new Date().toISOString(),
    coverage:"当前工程保留的会话和本次页面内的澄光运行。旧工程只恢复已存对话。中断、运行中或未记录的步骤可能缺失。手动计算仅附最近记录。可见过程不含模型私有推理。",
    editor,editor_error,candidate:candidate??null,candidate_plan:candidatePlan??null,
    requirements:requirementsRecord??null,sessions,manual
  };
  const content=JSON.stringify(data,logValue,2);
  saveBlob(new Blob([content],{type:"application/json"}),"澄光运行日志-"+Date.now()+".json");
}
function showRunLog(){
  const panel=info("澄光 · 导出运行日志");
  const sessions=runLogSessions(),runs=sessions.flatMap(s=>s.runs);
  const calls=runs.flatMap(r=>r.result?.actions??[]);
  panel.append(reportElement("p","当前工程 · "+sessions.length+" 个会话 · "+runs.length+" 次运行 · "+calls.length+" 次工具调用"),
    reportElement("p","含对话、可见过程、工具参数、原始数值、错误、输入镜头、候选和编辑器快照。文件包含设计数据，分享前请检查。"),
    reportElement("p","本地生成，不调用模型。仅保留当前页面实际记录的运行，刷新前请导出。旧工程和重新打开的草稿无法补回历史工具明细。省略服务配置、终端输入输出和独立 ZMX / ZIP 附件。"));
  if(runs.some(r=>r.status==="pending"))panel.append(reportElement("p","当前有运行中的任务，结束后重新导出可取得最终结果。"));
  analysisTable(["发起时间","任务","状态","工具数","请求或错误"],runs.slice().reverse().map(r=>[
    new Date(r.started_at).toLocaleString(),r.name==="requirements"?"整理需求":"对话",({done:"完成",incomplete:"中断",pending:"进行中",failed:"失败",paused:"暂停",cancelled:"取消",submission_failed:"提交失败",unknown:"状态未知"})[r.status]??r.status,
    r.result?.actions?.length??"—",jobText(r.error||r.input.task,modelKey).slice(0,110)
  ]),panel);
  const error=reportElement("p","");error.className="error";
  panel.append(error,bar(control("下载运行日志 JSON",notice(error,exportRunLog))));
}

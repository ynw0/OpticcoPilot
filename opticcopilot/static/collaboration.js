"use strict";

let conversation = [];
const chatModes = ["agent", "design", "continue"];

// 只导出已显示的对话正文；不从计算记录、模型设置或请求对象取值。
function exportConversation(format) {
  const turns=conversation.map(({task,answer,steps,clarifications})=>({task,answer,steps,clarifications}));
  if (!turns.length) return;
  if (format==="json") return download({turns},"澄光对话");
  const markdown=turns.map(({task,answer,steps,clarifications},i)=>
    ["## 第 "+(i+1)+" 轮 · 我",task,
      ...(steps.length?["## 执行计划",steps.map(s=>"- "+stepLabels[s.status]+" · "+s.text).join("\n")]:[]),
      ...clarifications.flatMap(c=>["## 澄光",c.question,"## 我",c.answer]),
      "## 澄光",answer].join("\n\n")).join("\n\n");
  saveBlob(new Blob([markdown+"\n"],{type:"text/markdown;charset=utf-8"}),"澄光对话.md");
}
function refreshConversationExports() {
  $("agentWelcome").hidden=!!conversation.length||!$("agentLive").hidden;
  $("chatSessions").textContent="会话 · "+(savedChats.length+1);
  $("chatSessions").title="切换历史会话与子 Agent（当前："+currentChatName()+"）";
  $("chatTitleLine").textContent=currentChatName()+" · "+conversation.length+" 轮";
  for (const id of ["exportChatMarkdown","exportChatJson"]) $(id).disabled=!conversation.length;
  if (!conversation.length && $("agentLive").hidden && typeof updateContextRing==="function") updateContextRing(null);
  if (typeof refreshAgentDrawer==="function") refreshAgentDrawer();
}

let refreshChatSearch=()=>{};
function setupChatSearch() {
  const input=$("chatSearch"), count=$("chatSearchCount"),
    previous=$("chatSearchPrevious"), next=$("chatSearchNext");
  let matches=[], current=-1;
  function paint(scroll) {
    for (const entry of $("chat").querySelectorAll(".chatSearchHit")) entry.classList.remove("chatSearchHit");
    const active=matches[current];
    if (active) {
      active.classList.add("chatSearchHit");
      if(scroll){
        const process=active.closest(".toolGroup");
        if(process)process.open=true;
        const plan=active.closest(".agentPlan");
        if(plan)plan.open=true;
        active.scrollIntoView({block:"nearest"});
      }
    }
    previous.disabled=next.disabled=!matches.length;
    count.textContent=input.value.trim()?
      (matches.length?(current+1)+" / "+matches.length+" 条消息":"没有匹配消息"):"";
  }
  refreshChatSearch=(scroll=false, reset=false)=>{
    const active=reset?null:matches[current], q=input.value.trim().toLocaleLowerCase();
    matches=q?[...$("chat").querySelectorAll("[data-chat-text]")].filter(el=>
      el.dataset.chatText.toLocaleLowerCase().includes(q)):[];
    current=matches.length?Math.max(0,matches.indexOf(active)):-1;
    paint(scroll);
  };
  const move=delta=>{
    if (!matches.length) return;
    current=(current+delta+matches.length)%matches.length;
    paint(true);
  };
  input.oninput=()=>refreshChatSearch(true,true);
  input.onkeydown=e=>{
    if(e.key==="Enter"&&!e.isComposing&&!e.ctrlKey&&!e.metaKey){
      e.preventDefault();e.stopPropagation();move(e.shiftKey?-1:1);
    }
  };
  previous.onclick=()=>move(-1);
  next.onclick=()=>move(1);
  $("clearChatSearch").onclick=()=>{input.value="";refreshChatSearch();input.focus();};
  refreshChatSearch();
}

function clearChat(clearProject=false) {
  if (clearProject === true) {
    discardLiveAnalysisState();
    closeIndependentAnalyses();
    const tab=projectTabs.get(currentProjectTabId);
    if(tab)tab.stage3d=null;
    windowSampling.clear();
    savedChats=[];
    projectMemory = emptyProjectMemory();
    candidateArchive = [];
    requirementsRecord = null;
    refreshRequirementsState();
  }
  conversation = [];chatTitle="";
  renderAttachments();
  delete $("chat").dataset.draft;
  $("chat").replaceChildren();
  refreshConversationExports();
  $("chatSearch").value="";refreshChatSearch();
  if (chatModes.includes($("mode").value)) $("args").value = "";
  refreshProjectJobs();
}

function logTurn(task, response, notes, history=conversation, target=$("chat"), allowAuto=false) {
  if (response.guidance?.length) task += "\n"+response.guidance.map(t=>"追加 · "+t).join("\n");
  const steps=response.steps??[],clarifications=response.clarifications??[],turn=history.length;
  const follow=history===conversation&&atChatEnd();
  let processGroup;
  const timeline=response.timeline??[];
  const process=response.process??timeline.map(t=>t.text??toolLabel(t));
  const attachments=response.attachments??[];
  const subagentRuns=response.subagent_runs??(response.actions??[]).filter(a=>a.name==="spawn_subagents"&&a.result?.ranked).map(a=>a.result);
  history.push({task,attachments,answer:response.answer,mode:response.mode??"design",steps,clarifications,process,
    history_summary:response.history_summary,subagent_runs:subagentRuns.length?subagentRuns:undefined});
  for (const [who, message] of [
    ["我", task],
    [(response.mode==="plan"?"澄光 · 规划":"澄光"), response.answer],
  ]) {
    const entry = document.createElement("article");
    const author = document.createElement("strong");
    author.textContent = who;
    entry.dataset.chatText=message;
    entry.className=who==="我"?"agentUser":"agentAnswer";
    const actions=bar();
    entry.append(author,who==="我"?document.createTextNode(message):agentMessage(message),actions);
    const pin = document.createElement("button");
    pin.textContent = "全局记忆";
    pin.onclick = () => settingsDialog("memory",message);
    actions.append(control("项目记忆",()=>settingsDialog("projectMemory",message)));
    actions.append(pin,control("复制正文",()=>copyWorkbenchText(message,"复制"+who+"的消息")));
    if(who==="我"){
      for(const file of attachments)entry.insertBefore(attachmentButton(file),actions);
      actions.append(control("编辑分支",()=>forkChat(turn,message)));
      actions.append(control("再次提问",()=>composeAgent(message,attachments)));
      target.append(entry);
      if(clarifications.length)target.append(clarificationView(clarifications));
      const calls=response.actions.filter(a=>a.result.error||!["ask_user","update_plan"].includes(a.name));
      if(calls.length||steps.length||process.length){
        const group=document.createElement("details");
        group.className="toolGroup";
        const failures=calls.filter(a=>a.result.error||a.result.timed_out||a.result.exit_code).length;
        const stats=calls.length?" · "+calls.length+" 次工具调用"+(failures?" · "+failures+" 项异常":"")+
          " · "+calls.reduce((sum,a)=>sum+a.elapsed_s,0).toFixed(1)+" s":"";
        group.append(reportElement("summary","思考过程"+stats+foldedLabel(response.context_usage)));
        if(steps.length)group.append(planView(steps,true));
        if(timeline.length){
          let index=0;
          for(const event of timeline){
            if(event.text){group.append(agentMessage(event.text));continue;}
            const action=response.actions[index++];
            if(calls.includes(action))group.append(toolCard(action));
            if(event.trials?.length)group.append(trialTable(event.trials));
          }
        }else{
          for(const text of process)group.append(agentMessage(text));
          for(const action of calls)group.append(toolCard(action));
        }
        processGroup=group;target.append(group);
      }else author.textContent+=foldedLabel(response.context_usage);
      for(const action of calls)if(action.name==="memory"&&!action.stale&&action.result.proposal&&notes)
        target.append(memoryCard(action.result,notes,allowAuto&&!response.incomplete));
    }else {
      const openCanvasBtn=control("画布打开",()=>{
        if(typeof openAgentCanvas==="function"){
          const heading=Array.from(task).slice(0,28).join("").trim()||"澄光回复";
          openAgentCanvas({kind:"markdown",title:"第 "+(turn+1)+" 轮 · "+heading,markdown:message});
        }
      });
      openCanvasBtn.className="canvasActionBtn";
      actions.prepend(openCanvasBtn);
      actions.append(control("从这里分支",()=>forkChat(turn+1)));
      target.append(entry);
      const stopLabels={
        budget_exhausted_requests:"预算停机：已达模型请求上限",
        budget_exhausted_tools:"预算停机：已达工具调用上限",
        budget_exhausted_tokens:"预算停机：已达 Token 上限",
        budget_exhausted_time:"预算停机：已达任务时长上限",
        budget_exhausted_compute:"预算停机：已达数值计算时长上限",
        lock_conflict:"锁定方案冲突",
        no_qualified_candidate:"未找到满足硬约束的改进候选",
        infeasible_with_evidence:"存在不可行或冲突依据",
        repeated_cycle:"重复调用自动停止",
        model_error:"模型请求中断",
        ask_timeout:"等待回答超时",
      };
      if(response.stop_reason && response.stop_reason!=="completed"){
        const badge=reportElement("span",stopLabels[response.stop_reason]??response.stop_reason);
        badge.className="stopBadge";badge.dataset.kind="warning";
        target.append(badge);
      }
      if(response.budget_usage){
        const b=budgetSummaryElement(response.budget_usage);
        if(b)target.append(b);
      }
      if(response.context_usage?.context_window&&typeof updateContextRing==="function")updateContextRing(response.context_usage);
    }
  }
  if(response.incomplete||/导出.{0,12}日志|下载.{0,12}日志/.test(task))
    target.append(control("查看并导出运行日志",showRunLog));
  if (response.mode==="plan") {
    target.append(control("转入设计",()=>{
      if ($("agentMode").disabled) return;
      $("agentMode").value="design";
      applyPreferences();
      composeAgent("请先核对当前镜头和锁定条件，再执行并复核以下规划。\n"+response.answer);
      $("args").focus();
    }));
  }
  if (response.actions.length) {
    for (const action of response.actions) {
      if (["zos_compare","zos_optimize"].includes(action.name) && action.result.zip)
        target.append(control("查看 ZOS-API 对照 · v"+action.input_revision,()=>zosReport(action.result)));
      if (action.name==="zos_lde"&&action.result.after)
        target.append(control("查看 LDE 复算 · v"+action.input_revision,()=>{
          const panel=info("LDE 本地复算记录");
          ldeEvaluation(panel,action.result);
          for(const text of action.result.blockers)panel.append(reportElement("p",text));
          const prior=response.actions.slice(0,response.actions.indexOf(action)).reverse()
            .find(item=>["zos_compare","zos_optimize"].includes(item.name)&&item.input_revision===action.input_revision);
          if(prior)offerLdeReview(panel,prior.result,action.result.selected);
        }));
      if (action.name==="zmx_export" && action.result.zmx)
        target.append(zmxDownloads(action.result,"澄光-版本"+action.input_revision));
      if(action.name==="merit_wizard"&&action.result.links)
        target.append(control("查看需求与评价行 · v"+action.input_revision,()=>meritWizardPanel(action.result)));
      if(action.name==="diagnose"&&action.result.worst)
        target.append(control("查看像质诊断 · v"+action.input_revision,()=>diagnosisPanel(action.result)));
      if(action.result.kind==="structure_edit")
        target.append(control("结构复核 · v"+action.input_revision,()=>structurePanel(action.result,null,action)));
      if(action.name==="reverse_elements"&&action.result.reversed_lens)
        target.append(control("镜组翻转复核 · v"+action.input_revision,()=>reversePanel(action.result)));
      if(action.name==="engineering"&&action.result.kind==="huygens_mtf")
        target.append(huygensRecordButton(action,"v"+action.input_revision));
      if(action.name==="engineering"&&["cardinal_points","working_fno"].includes(action.result.kind)){
        const title=engineeringGroups["光线与场"][action.result.kind]+" · v"+action.input_revision;
        target.append(control("查看"+title,()=>{
          const panel=info(title);
          drawDiagnostic(action.result.kind,action.result,action.args,{target:panel});
        }));
      }
      if(action.name==="optimize"&&action.result.trajectory)
        target.append(trajectoryButton(action));
      if(action.name==="substitute"&&action.result.samples)
        target.append(control("玻璃逐工况复核 · v"+action.input_revision,()=>glassTrialPanel(action)));
      if(action.name==="candidate_study"&&action.result.scores)
        target.append(control("查看 "+action.result.scores.length+" 个方案的复核结果",()=>candidateStudyPanel(action.result)));
      if(action.name==="asphere_study"&&action.result.scores)
        target.append(control("非球面化收益 · v"+action.input_revision,()=>candidateStudyPanel(action.result)));
      if(action.name==="spawn_subagents"&&action.result.ranked){
        const subBox=document.createElement("div");
        subBox.className="subagentHistoryBlock";
        const items=(action.result.ranked??[]).map(r=>({
          id:r.id,status:r.status,strategy:r.strategy,rounds:r.model_requests,elapsed_s:r.elapsed_s,
          passed:r.verification?.passed_hard_constraints,merit:r.verification?.merit,
          worst_rms_um:r.verification?.worst_rms_um,worst_mtf:r.verification?.worst_mtf,
          goal:r.goal||r.summary||"",summary:r.summary,error:r.error,candidate_ref:r.candidate_ref,
          verification:r.verification,rank:r.rank,delta_merit:r.delta_merit,delta_worst_rms_um:r.delta_worst_rms_um
        }));
        if(items.length&&typeof subagentCollapsibleSection==="function"){
          subBox.append(subagentCollapsibleSection(items,action.result,false));
        }else{
          subBox.append(control("查看子 Agent 并行排行榜（"+action.result.completed+"/"+action.result.total+"）",()=>subagentStudyPanel(action.result)));
        }
        target.append(subBox);
      }
      const wizard=action.name==="optimization_targets";
      if(wizard&&action.result.dimensions?.length)target.append(savedDimensions(action));
      if (wizard && !action.result.added_count) continue;
      if ((!wizard && action.name!=="optimize") || action.result.error) continue;
      const edit = document.createElement("button");
      edit.textContent = "查看并编辑第 " + (action.input_revision ?? 0) + " 版优化方案";
      edit.onclick = () => guard(() => {
        const args = wizard ? action.result.plan : typeof action.arguments === "string"
          ? JSON.parse(action.arguments) : action.arguments;
        const current = read();
        const faces=wizard ? action.result.surface_count : action.result.candidate.surfaces.length;
        if (current.surfaces.length !== faces)
          throw Error("面数不同，请先核对并采用对应镜头数据。");
        if ($("lockPlan").checked)
          throw Error("手工方案已锁定。需要替换时请先解除锁定。");
        openPlan("optimize", "optimize", args);
      });
      (processGroup??target).append(edit);
    }
  }
  if(history!==conversation)return;
  if(follow)scrollChatEnd();
  refreshConversationExports();
  refreshChatSearch(!!$("chatSearch").value.trim());
}

function subagentStudyPanel(data){
  const panel=info("并行子 Agent 探索排行榜");
  panel.className="panel candidateStudy";
  const base=data.baseline;
  const baseText=base?[
    "复算环数 "+data.verify_rings,
    base.error?"基准复算失败 · "+base.error:null,
    base.verify_frequency_lp_mm?"监测频率 "+base.verify_frequency_lp_mm+" lp/mm":null,
    base.merit!=null?"基准评价 "+Number(base.merit).toPrecision(6):null,
    base.worst_rms_um!=null?"基准最差 RMS "+Number(base.worst_rms_um).toPrecision(6)+" μm":null,
    base.worst_mtf!=null?"基准最低 MTF "+Number(base.worst_mtf).toPrecision(4):null,
  ].filter(Boolean).join(" · "):"复算环数 "+data.verify_rings+" · 无基准镜头";
  panel.append(reportElement("p",baseText+" · 通过硬约束 "+data.passed_count+"/"+data.total+
    (data.best_candidate_ref?" · 推荐候选 "+data.best_candidate_ref:"")));
  const fmt=(v,p=5)=>v==null?"—":Number(v).toPrecision(p);
  const rows=(data.ranked??[]).map(r=>{
    const v=r.verification||{};
    return [
      r.rank??"—", r.id, subagentStrategyLabels[r.strategy]??r.strategy, subagentStatusLabels[r.status]??r.status,
      v.passed_hard_constraints===true?"通过":v.passed_hard_constraints===false?"超限("+v.violations_count+")":r.verification?"未判定":"—",
      fmt(v.merit), fmt(r.delta_merit), fmt(v.worst_rms_um), fmt(r.delta_worst_rms_um),
      fmt(v.worst_mtf,4), v.min_ray_fraction!=null?(v.min_ray_fraction*100).toFixed(1)+"%":"—",
      r.elapsed_s+" s", r.model_requests, r.error||v.first_violation||v.limits_note||(r.summary||"").slice(0,120),
    ];
  });
  const headers=["排名","分支","策略","状态","硬约束","评价值","Δ评价","最差 RMS (μm)","ΔRMS","最低 MTF","最低通光","耗时","请求","说明/首项超限"];
  analysisTable(headers,rows,panel);
  for(const r of data.ranked??[]){
    if(r.summary||r.error)
      panel.append(expandable((r.rank?"#"+r.rank+" ":"")+r.id+(r.candidate_ref?" ("+r.candidate_ref+")":""),()=>
        (r.error?"错误："+r.error+"\n\n":"")+(r.summary||"")+"\n\n"+JSON.stringify(r.verification??{},null,2)));
  }
  panel.append(bar(
    control("导出排行榜 CSV",()=>saveTableCsv("子Agent并行排行",headers,rows)),
    control("导出完整 JSON",()=>download(data,"子Agent并行排行")),
  ));
}

let candidatePlan=null, candidateLine=null, candidatePlanIssue=null, candidateContext=null;
let candidateArchive=[];
let candidateProvenance=null;

// 精确匹配当前候选镜头及结构方案。没有对应记录即保留空来源；
// 不从当前镜头推测候选的原始条件，也不保存模型对话或服务配置。
function candidateArchiveSource(next,plan,item,time=null) {
  const same=(data,p)=>JSON.stringify(data)===JSON.stringify(next)&&
    JSON.stringify(p??null)===JSON.stringify(plan??null);
  if(item) {
    if(item.name==="comparison"&&same(item.candidate,item.candidate_plan)) {
      const {before,after,structureReport}=item;
      return structuredClone({tool:item.name,time,input_lens:item.lens,arguments:item.args,
        result:{before,after,structureReport}});
    }
    if(item.name==="substitute"){
      const trial=item.result.samples.find(r=>same(r.alternative?.lens,r.alternative?.candidate_plan));
      if(trial)return structuredClone(glassTrialSource(item,trial,time));
    }
    if(["optimize","substitute","zemax_import","zos_lde"].includes(item.name)&&same(item.result?.candidate,item.result?.candidate_plan))
      return structuredClone({tool:item.name,time,input_lens:item.name==='zemax_import'?null:item.lens??null,
        arguments:item.args??null,source:item.source??null,result:item.result});
    if(item.name==="optimize"){
      const run=item.result?.runs?.find(run=>same(run.alternative?.lens,run.alternative?.candidate_plan));
      if(run)return structuredClone({tool:"optimize",time,input_lens:item.lens??null,arguments:item.args??null,result:run});
    }
    for(const action of [...(item.result?.actions??[])].reverse()){
      if(["candidate_study","asphere_study"].includes(action.name)&&same(action.result?.candidate,action.result?.candidate_plan)){
        const data=action.result;
        return structuredClone({...studyProvenance(data,data.trials[data.best_number-1]),time,input_revision:action.input_revision});
      }
      if(action.name==="substitute"&&same(action.result?.candidate,action.result?.candidate_plan)){
        const trial=action.result.samples.find(r=>r.glass===action.result.selected_glass);
        if(trial)return structuredClone(glassTrialSource(action,trial,time));
      }
      if(["optimize","substitute","propose","adopt_subagent_candidate"].includes(action.name)&&same(action.result?.candidate,action.result?.candidate_plan))
        return structuredClone({tool:action.name,time,input_revision:action.input_revision??null,
          input_lens:null,arguments:action.arguments??null,result:action.result});
    }
  }
  return null;
}

function storeCandidate(name,description,copy){
  const id=Array.from(crypto.getRandomValues(new Uint32Array(4)),n=>n.toString(16).padStart(8,"0")).join("");
  candidateArchive.push({id,name,description,saved_at:new Date().toISOString(),...structuredClone(copy)});
}

function reviewStoredCandidate(name,next,plan,source,line=null,issue=null,context=null){
  const current=read();
  if(candidate&&!confirm("替换当前待审阅候选？工作镜头保持不变。"))return;
  lens=current;
  setCandidate(structuredClone(next),structuredClone(plan),null,null,line,issue,structuredClone(context));
  candidateProvenance=structuredClone(source);
  $("workspaceInfo").close();showSide(true);refreshProjectState();
  status("已载入 "+name+" 供审阅，尚未采用。");
  return true;
}

function candidateArchiveDialog(addCurrent=false) {
  const panel=info("工程候选档案"),error=document.createElement("p"),list=document.createElement("div");
  error.className="error";
  panel.append("仅存档查看，不修改当前镜头。",error);
  const refresh=()=>{
    list.replaceChildren();
    if(!candidateArchive.length)list.append("此工程暂无候选档案。");
    for(const entry of candidateArchive){
      const box=document.createElement("details"),summary=document.createElement("summary");
      summary.textContent=entry.name+" · "+entry.lens.surfaces.length+" 面 · "+new Date(entry.saved_at).toLocaleString();
      const name=document.createElement("input"),desc=document.createElement("textarea");
      name.value=entry.name;name.maxLength=120;name.setAttribute("aria-label","候选名称");
      desc.value=entry.description;desc.maxLength=4000;desc.rows=3;desc.setAttribute("aria-label","候选说明");
      const source=document.createElement("details"),sourceTitle=document.createElement("summary"),pre=document.createElement("pre");
      sourceTitle.textContent=entry.source?"原计算来源与条件 · "+entry.source.tool:"未保存对应计算来源";
      source.append(sourceTitle);
      source.ontoggle=()=>{
        if(source.open){
          pre.textContent=JSON.stringify(entry.source??{source:null},null,2);
          source.append(pre);
        }else pre.remove();
      };
      box.append(summary,bar("名称",name),"说明",desc,bar(
        control("保存名称与说明",notice(error,()=>{
          const next=name.value.trim();
          if(!next)throw Error("候选名称不能为空。");
          entry.name=next;entry.description=desc.value.trim();refreshProjectState();refresh();
        })),
        control("载入候选审阅",()=>guard(()=>reviewStoredCandidate(entry.name,entry.lens,entry.plan,entry.source,entry.line,entry.plan_issue,entry.context))),
        control("导出档案 JSON",()=>download({format:"opticcopilot.candidate-archive/1",entries:[entry]},entry.name+"-候选档案")),
        control("删除档案",()=>{
          if(!confirm("删除此候选档案？当前镜头与候选不会更改。"))return;
          candidateArchive=candidateArchive.filter(item=>item.id!==entry.id);
          refreshProjectState();refresh();
        })),source);
      if(entry.source?.tool==="substitute" && entry.source.result?.samples?.some(r=>r.field_comparison))
        box.append(control("查看保存的玻璃复核",()=>glassTrialPanel(entry.source)));
      if(entry.source?.tool==="optimize" && entry.source.result?.trajectory)
        box.append(control("回放优化轨迹",()=>optimizationTrajectory(entry.source.result)));
      if(entry.source?.tool==="asphere_study" && entry.source.profile)
        box.append(control("查看面型与拟合",()=>{
          const panel=info(entry.name+" · 非球面化收益");
          panel.classList.add("candidateStudy");
          asphereDetails(panel,entry.source);
        }));
      list.append(box);
    }
  };
  if(candidate){
    const copy=structuredClone({lens:candidate,plan:candidatePlan,line:candidateLine,plan_issue:candidatePlanIssue,context:candidateContext,source:candidateProvenance});
    const name=document.createElement("input"),desc=document.createElement("textarea");
    name.maxLength=120;name.value=copy.lens.name;name.setAttribute("aria-label","新候选名称");
    desc.rows=3;desc.maxLength=4000;desc.placeholder="设计依据或说明";desc.setAttribute("aria-label","新候选说明");
    const form=document.createElement("div");
    form.append("收藏当前待审阅候选",bar(name),desc,bar(control("确认收藏",notice(error,()=>{
      if(!name.value.trim())throw Error("候选名称不能为空。");
      if(candidateArchive.length>=30)throw Error("每个工程最多收藏 30 个候选，请先导出或删除不需要的档案。");
      storeCandidate(name.value.trim(),desc.value.trim(),copy);
      refreshProjectState();refresh();status("已收藏候选档案");
    }))));
    panel.append(form);
    if(addCurrent)name.focus();
  }
  panel.append(bar(control("导出全部档案 JSON",()=>{
    if(!candidateArchive.length){error.textContent="没有可导出的候选档案。";return;}
    download({format:"opticcopilot.candidate-archive/1",entries:candidateArchive},"工程候选档案");
  })),list);
  panel.append(bar(control("多候选同工况复算",()=>candidateCompareDialog()),control("多方案比较",()=>guard(candidateStudyDialog))));
  refresh();
}

// Compare only actual archived base prescriptions; version_compare enforces
// the reference system conditions without altering either stored lens.
function candidateComparisonPanel(bundle) {
  const panel=info("多候选同工况复算结果");
  const sampling=bundle.report;
  panel.append("参考镜头："+bundle.baseline.name+" · "+sampling.rings+" 环 · FFT "+sampling.grid+
    " · "+sampling.frequency_lp_mm+" lp/mm","按同一参考工况比较基准结构，不含多重结构增量。");
  const csvRows=[];
  for(const entry of bundle.entries){
    const title=document.createElement("h3");
    title.textContent=entry.name+" · "+entry.id;
    panel.append(title);
    if(entry.error){
      panel.append("未完成复算："+entry.error);
      csvRows.push([entry.id,entry.name,null,null,null,null,null,null,null,"失败",entry.error]);
      continue;
    }
    const data=entry.result;
    panel.append("参考 SHA-256："+data.original_hashes.before+" · 比较 SHA-256："+data.original_hashes.after,
      "复算状态："+(data.complete?"完成":"部分工况未获得结果"));
    const metrics=Object.keys(data.conditions[0]?.metrics??{});
    const number=value=>value==null?"—":String(value);
    if(data.conditions.length){
      panel.append(reportTable(["结构","波长 nm","视场",...metrics.map(key=>reportMetrics[key]??key)],
        data.conditions.map(row=>[
          row.configuration,row.wavelength_nm,opticalFieldLabel(row),...metrics.map(key=>{
            const metric=row.metrics[key];
            return number(metric.before)+" → "+number(metric.after)+"；Δ "+number(metric.delta);
          })
        ])));
      for(const row of data.conditions)
        for(const [key,metric] of Object.entries(row.metrics))
          csvRows.push([entry.id,entry.name,row.configuration,row.wavelength_nm,opticalFieldLabel(row),key,
            metric.before,metric.after,metric.delta,data.complete?"完成":"部分工况缺失",null]);
    }else panel.append("引擎没有返回可配对的工况指标。");
    for(const [side,report] of [["参考",data.before],["候选",data.after]])
      for(const state of report.states.filter(state=>state.error)){
        panel.append(side+" · "+state.name+"："+state.error);
        csvRows.push([entry.id,entry.name,state.name,null,null,null,null,null,null,side+"未复算",state.error]);
      }
    if(!data.conditions.length&&!data.before.states.some(s=>s.error)&&!data.after.states.some(s=>s.error))
      csvRows.push([entry.id,entry.name,null,null,null,null,null,null,null,"无配对工况",null]);
    const detail=document.createElement("details"),summary=document.createElement("summary");
    summary.textContent="原始共同工况及版本差异";
    const pre=document.createElement("pre");
    pre.textContent=JSON.stringify({common_conditions:data.common_conditions,differences:data.differences},null,2);
    detail.append(summary,pre);panel.append(detail);
  }
  panel.append(bar(
    control("导出完整复算 JSON",()=>download(bundle,"候选同工况复算")),
    control("导出指标 CSV",()=>saveTableCsv("候选同工况复算",[
      "档案 ID","名称","结构","波长 nm","视场","指标","参考","候选","差异","状态","失败原因"
    ],csvRows)),
    control("返回工程候选档案",()=>candidateArchiveDialog())));
}

function candidateCompareDialog() {
  const panel=info("多候选同工况复算"),error=document.createElement("p"),message=document.createElement("p");
  error.className="error";
  if(candidateArchive.length<2){
    panel.append("请先在工程候选档案收藏至少两个候选。",bar(control("返回候选档案",()=>candidateArchiveDialog())));
    return;
  }
  const baseline=structuredClone(read()),sampling=currentAnalysis(),
    report={rings:sampling.rings,grid:sampling.grid,frequency_lp_mm:sampling.frequency,limits:null};
  panel.append("参考当前镜头："+baseline.name+" · "+report.rings+" 环 · FFT "+report.grid+
    " · "+report.frequency_lp_mm+" lp/mm。",
    "按当前镜头工况逐项复算基准结构，不修改或采用候选。");
  const selected=candidateArchive.map(entry=>{
    const check=document.createElement("input"),label=document.createElement("label");
    check.type="checkbox";check.checked=true;
    label.append(check," "+entry.name+" · "+entry.lens.surfaces.length+" 面");
    panel.append(bar(label));
    return {entry,check};
  });
  const execute=control("复算选中候选",()=>guard(async()=>{
    if(anyPendingJobs())throw Error("同步对比前请先等待后台任务队列结束。");
    error.textContent="";
    const entries=structuredClone(selected.filter(item=>item.check.checked).map(item=>item.entry));
    if(entries.length<2){error.textContent="请选择至少两个候选。";return;}
    const bundle={format:"opticcopilot.candidate-comparison/1",baseline,report,
      generated_at:new Date().toISOString(),entries:[]};
    execute.disabled=true;selected.forEach(item=>item.check.disabled=true);
    for(const [i,entry] of entries.entries()){
      message.textContent="复算 "+(i+1)+"/"+entries.length+" · "+entry.name;
      status(message.textContent);
      const output={id:entry.id,name:entry.name,lens:entry.lens};
      try{
        output.result=await request("tool/version_compare",{lens:baseline,args:{other:entry.lens,report}});
      }catch(err){output.error=err.message||String(err);}
      bundle.entries.push(output);
    }
    archive({name:"candidate_comparison",lens:baseline,args:report,result:bundle});
    message.textContent="复算结束；原镜头与所有候选保持不变。";
    status(message.textContent);
    if(panel.isConnected&&$("workspaceInfo").open&&message.isConnected)candidateComparisonPanel(bundle);
  }));
  panel.append(bar(execute,control("返回候选档案",()=>candidateArchiveDialog())),message,error);
}

function expandCandidate(open){
  $("candidateToggle").setAttribute("aria-expanded",String(open));
  $("candidateDetails").hidden=!open;
}
function setCandidate(next,plan=null,sourceRecord=null,sourceTime=null,line=null,issue=null,context=null) {
  candidateContext=next?(context??sourceRecord?.result?.candidate_context??null):null;
  expandCandidate(!!next&&!chatModes.includes($("mode").value));
  candidatePlan=next?plan:null;
  candidatePlanIssue=next&&!plan?(issue??sourceRecord?.result?.plan_issue??null):null;
  const wave=sourceRecord?.lens?.wavelengths?.[sourceRecord.line]??lens?.wavelengths?.[+$("line").value];
  const primary=line??sourceRecord?.result?.candidate_line??sourceRecord?.result?.primary_line;
  candidateLine=next?(next.wavelengths[primary]!=null?primary:Math.max(0,next.wavelengths.indexOf(wave))):null;
  candidateProvenance=next?candidateArchiveSource(next,candidatePlan,sourceRecord,sourceTime):null;
  candidate = next;
  if(!next)refreshLensPreview([]);
  $("comparison").replaceChildren();
  $("candidate").hidden = !next;
  $("mode").querySelector('[value="continue"]').hidden = !next;
  $("changes").replaceChildren();
  if (!next) {
    if ($("mode").value === "continue") {
      $("mode").value = "agent";
      updateMode();
    }
    return;
  }
  const summary = document.createElement("strong");
  summary.textContent = next.name + " · " + next.surfaces.length + " 个面 · " + next.wavelengths[candidateLine] + " nm";
  if(candidatePlanIssue)$("changes").append(reportElement("p",candidatePlanIssue));
  const details = document.createElement("details");
  const title = document.createElement("summary");
  title.textContent = "对比当前设计";
  details.append(title);
  const rows=[];
  function change(category,label,key,a,b,face=null) {
    if (JSON.stringify(a) === JSON.stringify(b)) return;
    rows.push({category,label,key,face,text:label+"　"+JSON.stringify(a??null)+" → "+JSON.stringify(b??null)});
  }
  for (const [key, label] of [
    ["name","镜头名称"],["epd", "入瞳 mm"], ["aperture_type","孔径定义"], ["aperture_value","孔径值"],["working_fno_line","F/# 参考谱线（从 0 起）"],["fno_axis","F/# 方向"],
    ["agf_absorption","AGF 体吸收"], ["environment","温压"], ["polarization","偏振"], ["field_weights","视场权重"],
    ["wavelength_weights","谱线权重"], ["aiming", "瞄准方式"], ["object_distance_mm", "物距 mm"],
    ["wavelengths", "波长 nm"], ["fields", "视场 °"], ["solves","参数求解"],
  ]) change("system",label,key,lens[key],next[key]);
  if(lens.aperture_type==="objectCone"||next.aperture_type==="objectCone")
    change("system","光锥采样","cone_sampling",lens.cone_sampling??"solid_angle",next.cone_sampling??"solid_angle");
  const names = {
    comment: "备注", radius: "半径", gap: "轴向间距", n: "折射率",
    clear: "通光半径", conic: "圆锥系数", stop: "光阑",
    surface_type:"面型",radius_x:"X 旋转半径",a2:"A2",a12:"A12",a14:"A14",
    norm_radius:"归一化半径 mm", ...Object.fromEntries(qKeys.map(k=>[k,k.toUpperCase()+" mm"])),
    coating:"界面", layers:"膜层", apertures:"孔径与遮光", ...Object.fromEntries(asphericKeys.map(k => [k,k.toUpperCase()])),
  };
  for(let i=0;i<Math.max(lens.surfaces.length,next.surfaces.length);i++){
    const a=lens.surfaces[i], b=next.surfaces[i], face=i+1;
    if(!a||!b){
      const label="面 "+face+" · "+(!a?"新增面":"删除面");
      rows.push({category:"surface",label,key:"surface",face,text:label});
    }
    for(const [key,label] of Object.entries(names))
      change("surface","面 "+face+" · "+label,key,a?.[key],b?.[key],face);
  }
  if(candidateContext){
    const labels={tolerance:"公差",zoom:"变焦",requirements:"需求"};
    const affected=Object.keys(labels).filter(k=>candidateContext[k]||
      (k==="requirements"?requirementsRecord:savedPlans.has(k)));
    if(affected.length)summary.append(" · 同步"+affected.map(k=>labels[k]).join("、"));
    for(const key of affected){
      const label=labels[key],data=candidateContext[key];
      let value="采用后清除";
      if(data)value=key==="tolerance"?data.deviations.length+" 项偏差":
        key==="zoom"?data.blanks.length+" 片毛坯":data.draft.requirements.length+" 条要求";
      rows.push({category:"structure",label,key,face:null,text:label+" · "+value});
    }
  }
  if(candidatePlan) {
    summary.append(" · 采用时同步更新优化方案及结构增量");
    for(const [i,op] of (candidatePlan.limits?.operands??[]).entries()){
      const label="评价行 "+(i+1)+" · "+op.metric;
      const scope=[op.configuration,op.condition_row?"条件 #"+op.condition_row:"",
        op.row_a?"A #"+op.row_a:"",op.row_b?"B #"+op.row_b:"",
        op.surface?"S"+op.surface:"",op.wavelength_nm?op.wavelength_nm+" nm":"",
        op.field_number!=null?"F"+op.field_number:op.field_deg!=null?op.field_deg+"°":""].filter(Boolean).join(" / ");
      rows.push({category:"operand",label,key:op.metric,face:op.surface??null,
        text:label+" "+op.relation+" "+op.target+" · "+scope+" · 权重 "+op.weight+" · 尺度 "+op.scale});
    }
    for(const v of candidatePlan.variables??[]){
      const label="S"+v.surface+"."+v.parameter;
      rows.push({category:"structure",label,key:v.parameter,face:v.surface,lastFace:v.surface,
        text:label+" · 共享变量 "+(v.lower==null?"待填上下限":"["+v.lower+", "+v.upper+"]")});
    }
    for(const c of candidatePlan.limits?.configurations??[]){
      const {offsets,...conditions}=c;
      rows.push({category:"structure",label:c.name+" · 结构工况",key:"configuration",face:null,
        text:c.name+" · 工况 "+JSON.stringify(conditions)});
      for(const o of offsets??[]){
        const label=c.name+" · S"+o.surface+(o.group_end?"–S"+o.group_end:"."+o.parameter);
        rows.push({category:"structure",label,key:o.parameter,face:o.surface,lastFace:o.group_end??o.surface,
          text:label+" · 增量 "+o.delta+(o.lower!=null?" ["+o.lower+", "+o.upper+"]":"")+
          (o.pickup?" · 拾取 "+o.pickup+" × "+o.factor:"")});
      }
    }
    details.open=true;
  }
  const category=document.createElement("select"),face=document.createElement("input"),query=document.createElement("input"),
    count=document.createElement("output"),list=document.createElement("div");
  for(const [value,label] of [["","全部"],["system","系统参数"],["surface","镜面数据"],["structure","结构与变量"],["operand","评价行"]])
    category.add(new Option(label,value));
  face.type="number";face.min=1;face.step=1;face.placeholder="面号";face.setAttribute("aria-label","筛选面号");
  query.placeholder="搜索参数名";
  const draw=()=>{
    const q=query.value.trim().toLocaleLowerCase(), n=face.valueAsNumber;
    const matches=rows.filter(r=>(!category.value||r.category===category.value)&&
      (!face.value||Number.isInteger(n)&&r.face!=null&&n>=r.face&&n<=(r.lastFace??r.face))&&
      (r.key+" "+r.label).toLocaleLowerCase().includes(q));
    count.textContent="匹配 "+matches.length+" / "+rows.length+" 项";
    list.replaceChildren();
    for(const r of matches){const line=document.createElement("div");line.textContent=r.text;list.append(line);}
    if(!matches.length)list.append("没有匹配差异。");
  };
  category.onchange=face.oninput=query.oninput=draw;
  details.append("逐面差异按面序号对应；筛选仅影响展示。",bar(category,face,query,control("清除筛选",()=>{
    category.value=face.value=query.value="";draw();
  }),count),list);
  draw();
  if(candidatePlan)details.append(control("导出候选方案",()=>download(candidatePlan,"候选结构方案")));
  $("changes").append(summary, details);
}

function focusLabel(line){
  if(line.paraxial_axes)return ["x","y"].map(k=>{
    const f=line.paraxial_axes[k].efl_mm;
    return "EFL "+k.toUpperCase()+" "+(f==null?"无焦或近无焦":fmt(f,5)+" mm");
  }).join(" · ");
  return "EFL "+fmt(line.efl_mm,5)+" mm";
}

async function reviewCandidate() {
  const baseline = read();
  const args = qualityArgs(supportsAxialAnalysis(baseline)?candidate:baseline,false);
  if (
    JSON.stringify(baseline.fields) !== JSON.stringify(candidate.fields) ||
    JSON.stringify(baseline.wavelengths) !==
      JSON.stringify(candidate.wavelengths) ||
    baseline.object_distance_mm !== candidate.object_distance_mm ||
    ["agf_absorption","polarization","environment","aperture_type","aperture_value","field_weights","wavelength_weights"].some(
      k => JSON.stringify(baseline[k]) !== JSON.stringify(candidate[k])) ||
    (baseline.working_fno_line??0)!==(candidate.working_fno_line??0) ||
    (baseline.fno_axis??"y")!==(candidate.fno_axis??"y") ||
    (baseline.cone_sampling??"solid_angle")!==(candidate.cone_sampling??"solid_angle") ||
    baseline.aiming !== candidate.aiming || baseline.epd !== candidate.epd
  )
    throw Error("两份镜头数据的物距、瞄准方式、孔径、视场、偏振、环境、权重或波长不同，无法按相同条件比较。");
  const panel = $("comparison");
  panel.replaceChildren();
  status("正在按相同采样复算两份镜头数据…");
  // 保持同一引擎、像质采样和频率，逐个视场列出原值与候选值。
  const before = await request("tool/analyze", { lens: baseline, args });
  const after = await request("tool/analyze", { lens: candidate, args });
  const rows = [];
  before.lines.forEach((line, i) => {
    const other = after.lines[i];
    rows.push(
      line.wavelength_nm +
        " nm · "+focusLabel(line)+" → "+focusLabel(other)+
        " · 入瞳基准 " + fmt(line.epd_mm) + " → " + fmt(other.epd_mm) +
        " mm",
    );
    line.fields.forEach((field, j) => {
      const next = other.fields[j];
      rows.push(
        opticalFieldLabel(field) +
          "　RMS " +
          fmt(field.rms_um, 2) +
          " → " +
          fmt(next.rms_um, 2) +
          " μm",
      );
      rows.push(
        "通过 " +
          field.arrived +
          "/" +
          field.launched +
          " → " +
          next.arrived +
          "/" +
          next.launched,
      );
      if(Number.isFinite(field.rms_x_um)&&Number.isFinite(next.rms_x_um))
        rows.push(...["x","y"].map(k=>"RMS "+k.toUpperCase()+"　"+fmt(field["rms_"+k+"_um"],3)+" → "+fmt(next["rms_"+k+"_um"],3)+" μm"));
      if(!field.mtf || !next.mtf)return;
      for (const dir of ["T", "S"])
        rows.push(
          "MTF " +
            dir +
            "　" +
            fmt(field.mtf[dir].value) +
            " → " +
            fmt(next.mtf[dir].value),
        );
      if (field.distortion_pct!=null&&next.distortion_pct!=null)
        rows.push(
          "畸变 " +
            fmt(field.distortion_pct) +
            " → " +
            fmt(next.distortion_pct) +
            " %",
        );
    });
  });
  let structureReport=null;
  if(candidatePlan?.limits.configurations.length && supportsMerit(candidate)){
    structureReport=await request("tool/merit",{lens:candidate,args:candidatePlan.limits});
    rows.push("候选多重结构 · "+structureReport.rings+" 环复核");
    for(const c of structureReport.configurations)
      rows.push(c.name+" · 加权 RMS "+fmt(c.weighted_rms_um,5)+" μm · "+(c.violations.join("，")||"通过"));
  }
  panel.textContent = rows.join("\n");
  record = {
    name: "comparison",
    candidate_plan:candidatePlan, candidate_line:candidateLine, structureReport,
    lens: baseline,
    candidate,
    args,
    before,
    after,
  };
  candidateProvenance=candidateArchiveSource(candidate,candidatePlan,record);
  $("download").disabled = false;
  status("当前 → 候选 · " + args.rings + " 环" + (args.frequency?" · "+args.frequency+" lp/mm":" · 几何追迹"));
}

function setupAgentGuidance() {
  $("agentMode").onchange=()=>applyPreferences();
  $("guideForm").onsubmit=event=>{
    event.preventDefault();
    guard(async()=>{
      const box=$("args"),message=box.value.trim(),id=$("guideJob").value;
      if(draftFiles().length)throw Error("追加要求只接收文字。请使用「另发」随新任务发送附件。");
      if(!message||!id)throw Error("请输入追加要求并选择任务。");
      if(message.length>2000)throw Error("追加要求最多 2000 字。");
      await request("jobs/"+id+"/guide",{message});
      box.value="";delete $("chat").dataset.draft;
      status("已追加到当前任务");
    });
  };
}

function agentRequest(mode, task, attachments=readyAttachments()) {
  const body = { task, attachments, history: conversation.slice() };
  const editing=mode==="continue"&&candidateContext;
  const requirements=editing?candidateContext.requirements:requirementsRecord;
  if(requirements&&(mode!=="design"||requirements.confirmed))body.requirements=requirements;
  if(mode!=="design"){
    const tolerance=editing?candidateContext.tolerance:savedPlans.has("tolerance")?JSON.parse(savedPlans.get("tolerance")):null;
    if(tolerance)body.tolerance=tolerance;
  }
  if (mode === "agent") {
    body.lens = read();
    body.line=+$("line").value;
  }
  if (mode!=="design" && !(mode==="continue"&&candidatePlanIssue) && (editing?candidateContext.zoom:savedPlans.has("zoom"))) {
    const limits=mode==="continue" && candidatePlan ? candidatePlan.limits : handLimits();
    body.zoom={...(editing?candidateContext.zoom:JSON.parse(savedPlans.get("zoom"))),limits};
  }
  if (mode === "continue") {
    body.lens=candidate;
    body.line=candidateLine;
    if(candidatePlanIssue)body.plan_issue=candidatePlanIssue;
    if($("lockPlan").checked&&!candidatePlan)throw Error("候选没有可沿用的锁定方案，请先核对候选和手工方案。");
  }
  if (body.lens && $("lockPlan").checked)
    body.plan = mode==="continue" && candidatePlan ? candidatePlan : JSON.parse(savedPlans.get("optimize"));
  else if(mode==="continue" && candidatePlan) body.working_plan=candidatePlan;
  else if(mode==="agent" && savedPlans.has("optimize")) body.working_plan=JSON.parse(savedPlans.get("optimize"));
  return body;
}
function agentTaskText(input){
  return input.trim()||(draftFiles().length?"请阅读附件并概述与光学设计有关的内容。":"");
}
async function chat(mode,input) {
  const task=agentTaskText(input);
  if(!task)throw Error("请先输入设计或分析要求。");
  const body=agentRequest(mode,task);
  status("澄光正在处理…");
  await queueCalculation("agent", body, (response,notes)=>finishChat(mode,body,response,notes));
  attachmentDrafts.delete(conversation);renderAttachments();
  $("args").value="";delete $("chat").dataset.draft;
  scrollChatEnd();
}
function finishChat(mode, body, response, notes) {
  const task = body.task;
  record = { name: mode, ...body, result: response };
  $("download").disabled = false;
  logTurn(task, {...response,attachments:body.attachments}, notes,conversation,$("chat"),true);
  const editingChat=chatModes.includes($("mode").value);

  if (response.candidate) {
    if (mode === "agent") lens = body.lens;
    const carried=mode==="continue"&&candidate?.surfaces.length===response.candidate.surfaces.length?candidateContext:null;
    setCandidate(response.candidate,response.candidate_plan,record,null,null,null,response.candidate_context??carried);
    const latest=response.actions.findLast(action=>action.result.adopted);
    const after=latest?.name==="optimize"?latest.result.after:null;
    const metrics=after?{merit:after.merit,rms_um:after.weighted_rms_um,violations:after.violations.length}:{};
    candidateViews.set(response.candidate,{session:conversation,metrics});
    if(previewOwner&&originalView.has(previewOwner))originalView.add(response.candidate);
    if(editingChat&&!$("args").value.trim()){
      $("mode").value = "continue";
      updateMode();
    }
  }
  $("log").replaceChildren();
  if(response.incomplete)status("本轮中断，已保留完成的工具记录。",true);
  else status("本轮完成 · " + response.actions.length + " 次工具调用");
}

function selectMode(mode) {
  const wasChat = chatModes.includes($("mode").value);
  const nextChat = chatModes.includes(mode);
  if (wasChat && !nextChat) $("chat").dataset.draft = $("args").value;
  $("mode").value = mode;
  updateMode();
  showSide(true);
  $("assistant").scrollIntoView({ block: "nearest" });
}

// 需求整理是独立于镜头和求解器的工程师审阅数据，不自动改写镜头或评价函数。
let requirementsRecord = null;
// Keep the exact input available during review without copying pixels into the
// requirements JSON or matching unrelated files with the same name on reload.
const requirementPictures = new WeakMap();

function refreshRequirementsState() {
  const el = $("requirementsState");
  if (el) el.textContent = requirementsRecord ?
    (requirementsRecord.confirmed ? "已审阅需求 · " : "需求草稿 · ") +
      requirementsRecord.draft.requirements.length + " 项指标" : "尚未整理需求";
}

function requirementTable(title, fields, entries, newRow) {
  const section = document.createElement("section");
  const h = document.createElement("h3");
  h.textContent = title;
  const wrapper = document.createElement("div");
  wrapper.style.overflowX = "auto";
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  const main=fields.filter(f=>!f.condition), detail=fields.filter(f=>f.condition);
  for (const field of [...main,...(detail.length?[{label:"限定条件"}]:[]), {label:"操作"}]) {
    const th = document.createElement("th");
    th.textContent = field.label;
    head.append(th);
  }
  const body = table.createTBody(), rows = [];
  wrapper.append(table);
  function add(item) {
    const row = body.insertRow(), controls = {};
    let options;
    for (const field of [...main,...detail]) {
      let td;
      if (field.condition) {
        if (!options) {
          options=document.createElement("details");
          options.className="criterionScope";
          options.append(reportElement("summary","工况和权重"));
          row.insertCell().append(options);
        }
        td=document.createElement("label");
        td.append(field.label);
        options.append(td);
      } else td=row.insertCell();
      let input;
      if (field.options) {
        input = document.createElement("select");
        input.append(...field.options.map(value=>new Option(value,value)));
      } else {
        input = document.createElement("input");
        input.type = field.type || "text";
        if (input.type === "number") input.step = "any";
      }
      input.setAttribute("aria-label", field.label);
      input.style.minWidth = field.wide ? "12em" : "6em";
      const value = item[field.key];
      input.value = Array.isArray(value) ?
        (field.key === "choices" ? value.join("，") : JSON.stringify(value)) : value ?? "";
      td.append(input);
      controls[field.key] = input;
    }
    if(options){
      const describe=()=>{
        const labels=detail.filter(f=>controls[f.key].value!=="").map(f=>f.label+" "+controls[f.key].value);
        options.firstChild.textContent=labels.join(" · ")||"工况和权重";
      };
      options.oninput=describe;
      describe();
    }
    const entry = {row, controls};
    rows.push(entry);
    row.insertCell().append(control("移除",()=>{
      rows.splice(rows.indexOf(entry),1); row.remove();
    }));
  }
  entries.forEach(add);
  section.append(h, wrapper, control("新增"+title,()=>add({...newRow})));
  return {section, collect:()=>rows.map(({controls})=>{
    const output = {};
    for (const field of fields) {
      if(controls[field.key].validity.badInput)throw Error("请补齐 "+field.label+" 的数值。");
      const raw = controls[field.key].value.trim();
      if (field.key === "value" && controls.relation.value !== "text") {
        if (!raw) output[field.key] = null;
        else {
          try {
            const value = JSON.parse(raw);
            output[field.key] = typeof value === "number" || Array.isArray(value) ? value : raw;
          } catch { output[field.key] = raw; }
        }
      } else if (field.key === "choices") output[field.key] = raw.split(/[，,]/).map(s=>s.trim()).filter(Boolean);
      else if (field.type === "number") output[field.key] = raw === "" ? null : Number(raw);
      else output[field.key] = field.condition && !raw ? null : raw;
    }
    return output;
  })};
}

function showRequirementReport(panel, report) {
  panel.replaceChildren();
  const state = document.createElement("strong");
  state.textContent = report.ready ? "未发现所列指标的单位缺失或同工况硬约束冲突" : "仍有待澄清的问题";
  panel.append(state);
  for (const [label, values] of [["缺失",report.missing],["冲突",report.conflicts],["来源核对",report.notices]]) {
    if (!values.length) continue;
    const list = document.createElement("ul");
    for (const value of values) {
      const li = document.createElement("li");
      li.textContent = label + " · " + value;
      list.append(li);
    }
    panel.append(list);
  }
  const normalized = document.createElement("pre");
  normalized.textContent = [
    "单位转换后（不改写原始记录）",
    ...report.normalized_requirements.map(r=>r.name+" "+[r.scope,r.configuration,r.surface&&"S"+r.surface,
      r.field_number!=null?"F"+r.field_number:r.field_deg!=null?r.field_deg+"°":"",r.wavelength_nm&&r.wavelength_nm+" nm",
      r.frequency_lp_mm&&r.frequency_lp_mm+" lp/mm",r.inner_radius_mm!=null?"内半径 "+r.inner_radius_mm+" mm":"",r.outer_radius_mm!=null?"外半径 "+r.outer_radius_mm+" mm":"",
      r.diameter_mm!=null?boreLabel(r):""].filter(Boolean).join(" · ")+" "+r.priority+" "+r.relation+
      " "+JSON.stringify(r.value)+(r.upper==null?"":(r.relation==="±"?" ± ":" 至 ")+r.upper)+" "+r.unit+
      (r.normalized?"":" · 待澄清")),
    ...report.normalized_variables.map(v=>v.parameter+(v.surface?" S"+v.surface:"")+
      " "+v.scope+" "+(v.choices.length?v.choices.join(" / "):"["+v.lower+", "+v.upper+"] "+v.unit)),
    report.notice
  ].join("\n");
  panel.append(normalized);
}

function openRequirementsReview(initial) {
  const panel = info("澄光 · 设计需求审阅");
  panel.classList.add("wizardReview");
  const source = document.createElement("details");
  const sourceTitle = document.createElement("summary");
  sourceTitle.textContent = "用户需求原文";
  const original = document.createElement("pre");
  original.textContent = initial.source_text;
  source.append(sourceTitle, original);
  const pictures = requirementPictures.get(initial) ?? [];
  if (initial.source_images?.length) {
    sourceTitle.textContent = "对照原文和图片 · "+initial.source_images.length+" 张";
    source.open = true;
    initial.source_images.forEach((caption,i)=>{
      const label = "图 "+(i+1)+" · "+caption;
      const entry = document.createElement("details");
      entry.append(reportElement("summary", label));
      if (pictures[i]) {
        const img = document.createElement("img");
        img.alt=label; img.src=pictures[i].url; img.loading="lazy";
        img.style.maxWidth="100%";
        img.style.cursor="zoom-in";
        img.onclick=()=>{
          const full=img.style.maxWidth==="none";
          img.style.maxWidth=full?"100%":"none";
          img.style.cursor=full?"zoom-in":"zoom-out";
        };
        entry.style.overflow="auto";
        entry.style.maxHeight="50vh";
        entry.append(img);
      } else entry.append("需求记录只保存图号和转录。请对照原会话附件核实。");
      source.append(entry);
    });
  }
  panel.append("只记录用户明确条件；工程师可补充和修正。确认需求不会自动修改镜头、变量或评价函数。", source);
  const purpose = document.createElement("input");
  purpose.value = initial.draft.purpose;
  purpose.setAttribute("aria-label","系统用途");
  purpose.placeholder = "系统用途或设计目的";
  const purposeLabel = document.createElement("label");
  purposeLabel.textContent = "系统用途";
  purposeLabel.append(purpose);
  const reqRef=document.createElement("details");
  reqRef.className="reqRefDetails";
  reqRef.append(
    reportElement("summary","指标代码与工况速查（点击展开）"),
    reportElement("p","外径：assembly_diameter · 入瞳：EPD · 质量：mass · 良率：yield_rate · 机械后焦：IMGDIST · 离焦偏差：FOCUS_OFFSET"),
    reportElement("p","片厚/边厚：min_thickness / min_rim · 轴向包络：axial_span · 隔圈：spacer_capacity · 镜筒间隙：bore_gap（留空取全部适用工况）")
  );
  panel.append(purposeLabel, reqRef);
  const metricCodes = ["EFL","BFL","IMGDIST","FOCUS_OFFSET","TTL","EPD","FNO","WFNO","SFNO","TFNO","NA","magnification","object_distance",
    "working_distance","object_height","image_height","field_angle","wavelength","RMS","R80","GEO",
    "WFE","MTFT","MTFS","MECS","MECT","MECA","POLYT","POLYS","frequency","DIST","PASS","FLUX","STREHL","CRA",
    "chief_height","edge_thickness","gap","min_gap","min_thickness","min_rim","spacer_capacity","bore_gap","axial_span","clear_aperture","assembly_diameter","mass","yield_rate","temperature","pressure","element_count","other"];
  const imageColumn=initial.source_images?.length?[{key:"source_image",label:"来源图号",type:"number"}]:[];
  const criteria = requirementTable("指标",[
    {key:"metric",label:"量",options:metricCodes},{key:"name",label:"名称",wide:true},
    {key:"scope",label:"文字工况"},{key:"priority",label:"性质",options:["hard","target","unspecified"]},
    {key:"relation",label:"关系",options:["=","<=",">=","<",">","range","±","include","text"]},
    {key:"value",label:"数值、数组或文字",wide:true},{key:"upper",label:"范围上限/±公差",type:"number"},
    {key:"unit",label:"原始单位"},...imageColumn,{key:"source",label:"用户原话/补充",wide:true},
    {key:"upper_unit",label:"上限单位",condition:true},
    {key:"configuration",label:"结构名",condition:true},
    ...[["surface","面号"],["field_number","场号"],["field_deg","Y 场角 °"],["wavelength_nm","波长 nm"],
        ["frequency_lp_mm","频率 lp/mm"],["inner_radius_mm","环带内半径 mm"],["outer_radius_mm","隔圈外半径 mm"],
        ["diameter_mm","镜片外径 mm"],["start_mm","筒段起点 Z mm"],["end_mm","筒段终点 Z mm"],
        ["inner_diameter_mm","筒内径 mm"],["weight","权重"],["scale","尺度"]]
      .map(([key,label])=>({key,label,type:"number",condition:true})),
  ],initial.draft.requirements,{metric:"other",name:"",scope:"",priority:"unspecified",relation:"text"});
  const variables = requirementTable("可调变量",[
    {key:"parameter",label:"参数"},{key:"surface",label:"面号",type:"number"},
    {key:"scope",label:"工况/结构",wide:true},{key:"lower",label:"下界",type:"number"},
    {key:"upper",label:"上界",type:"number"},{key:"unit",label:"单位"},
    {key:"choices",label:"离散候选（逗号分隔）",wide:true},...imageColumn,{key:"source",label:"用户原话/补充",wide:true}
  ],initial.draft.variables,{parameter:"",source:""});
  panel.append(criteria.section,variables.section);
  function multiline(label, value) {
    const lbl = document.createElement("label");
    lbl.textContent = label + "（每行一项，修正后请移除）";
    const input = document.createElement("textarea");
    input.rows = 3;
    input.value = value.join("\n");
    lbl.append(input);
    panel.append(lbl);
    return ()=>input.value.split("\n").map(v=>v.trim()).filter(Boolean);
  }
  const missing = multiline("模型标记的缺失",initial.draft.missing);
  const conflicts = multiline("模型标记的冲突",initial.draft.conflicts);
  const reportPanel = document.createElement("div"), error = document.createElement("p");
  error.className = "error";
  function collect(confirmed) {
    return {
      source_text:initial.source_text,source_images:initial.source_images??[],
      confirmed,
      draft:{purpose:purpose.value.trim(),requirements:criteria.collect(),
        variables:variables.collect(),missing:missing(),conflicts:conflicts()}
    };
  }
  async function apply(confirmed, exportResult=false) {
    const report = await request("tool/requirements_validate",{args:collect(confirmed)});
    showRequirementReport(reportPanel,report);
    if (exportResult) { download(report,"设计需求"); return; }
    requirementsRecord = report.record;
    if (pictures.length) requirementPictures.set(requirementsRecord,pictures);
    refreshRequirementsState();
    status(confirmed ? (report.ready?"已确认需求表":"已确认需求表，仍有待澄清项") : "已保留需求草稿");
  }
  panel.append(bar(
    control("核对并保留草稿",notice(error,()=>apply(false))),
    control("确认采用需求表",notice(error,()=>apply(true))),
    control("确认并生成评价表",notice(error,async()=>{
      await apply(true);
      await startMeritWizard();
    })),
    control("导出当前需求 JSON",notice(error,()=>apply(false,true))),
    control("清除需求",()=>{requirementsRecord=null;refreshRequirementsState();$("workspaceInfo").close();})
  ),reportPanel,error);
  request("tool/requirements_validate",{args:initial})
    .then(report=>showRequirementReport(reportPanel,report)).catch(err=>error.textContent=err.message);
}

function reviewCurrentRequirements(){
  const current=chatModes.includes($("mode").value)?$("args").value.trim():"";
  openRequirementsReview(requirementsRecord || {
    source_text:[...conversation.flatMap(t=>[t.task,...t.clarifications.map(c=>c.answer)]),current].filter(Boolean).join("\n"),
    confirmed:false,draft:{purpose:"",requirements:[],variables:[],missing:[],conflicts:[]},
  });
}

function setupRequirementsReview() {
  $("exportRunLog").onclick=showRunLog;
  $("exportChatMarkdown").onclick=()=>exportConversation("markdown");
  $("exportChatJson").onclick=()=>exportConversation("json");
  refreshConversationExports();
  setupChatSearch();
  const group = bar(
    control("整理设计需求",()=>guard(async ()=>{
      const input = $("args").value.trim();
      const last=conversation.at(-1);
      const draft=readyAttachments(),current=input||draft.length;
      const attachments=current?draft:last?.attachments??[];
      const task=input||(draft.length?"请整理附件中的光学设计要求。":last&&[last.task,...last.clarifications.map(c=>c.answer)].join("\n"));
      if (!task) throw Error("请先输入光学设计需求。");
      const body = {task,attachments,history:current?conversation.slice():conversation.slice(0,-1)};
      const pictures=[...body.history.flatMap(turn=>turn.attachments??[]),...attachments].flatMap(file=>file.images);
      status("澄光正在整理需求…");
      return queueCalculation("requirements",body,response=>{
        requirementsRecord = response.record;
        const count=requirementsRecord.source_images?.length;
        if(count)requirementPictures.set(requirementsRecord,pictures.slice(-count));
        refreshRequirementsState();
        record = {name:"requirements",...body,result:response};
        $("download").disabled=false;
        status("需求已提取，等待工程师核对");
        openRequirementsReview(requirementsRecord);
      });
    })),
    control("需求审阅",reviewCurrentRequirements),
    control("优化向导",()=>guard(startMeritWizard))
  );
  const state = document.createElement("small");
  state.id = "requirementsState";
  $("agentRequirementsPanel").append(group,state);
  refreshRequirementsState();
}

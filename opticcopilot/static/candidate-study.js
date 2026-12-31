"use strict";

function candidateStudyDialog(){
  const current=read(),plan=JSON.parse(savedPlans.get("optimize")??"{}"),refine=hasDesignVariables(plan);
  const rings=plan.limits?.verification_rings??12;
  const panel=info("多方案比较 · "+current.name),error=reportElement("p","");
  error.className="error";
  const generated=document.createElement("input");
  const missingBounds=plan.variables?.some(v=>v.lower==null||v.upper==null);
  Object.assign(generated,{type:"number",min:0,max:8,step:1,value:refine?3:0,disabled:!refine,required:true});
  generated.setAttribute("aria-label","生成初始方案数");
  const count=reportElement("output","");
  panel.append(bar(reportElement("strong",refine?"独立优化与复核":"固定设计复核"),count),
    reportElement("p","当前镜头与所选档案按同一系统工况参与对比，各自保留曲面与求解。"),
    bar("边界内分层采样",generated,"个初始方案",control("编辑变量与评价函数",()=>guard(()=>{
      $("workspaceInfo").close();openPlan("optimize");
    }))));
  if(refine){
    panel.append(reportElement("p",(plan.method??"least_squares")+"　每方案 "+(plan.starts??(plan.method==="hammer"?6:1))+" 个起点　每起点评价设置 "+
      (plan.max_evaluations??40)+"　种子 "+(plan.seed??42)+"　搜索 "+(plan.search_rings??6)+" 环，复核 "+rings+" 环"));
  }else{
    panel.append(reportElement("p","未设置变量。可勾选档案镜头做 "+rings+" 环复核，或先在变量编辑器保留带上下限的方案。"));
  }
  panel.append(expandable("公共方案与约束",()=>JSON.stringify(plan,null,2)));
  const options=candidateArchive.map(entry=>{
    const check=document.createElement("input"),label=document.createElement("label");
    check.type="checkbox";check.onchange=update;
    label.append(check," "+entry.name+" · "+entry.lens.surfaces.length+" 面");
    panel.append(bar(label));
    return {entry,check};
  });
  const selected=()=>options.filter(o=>o.check.checked);
  const start=control(refine?"执行多方案优化":"复核所选方案",()=>guard(async()=>{
    const alternatives=selected().map(({entry})=>({...entry.lens,name:entry.name}));
    const body={lens:current,args:{plan,generated:+generated.value,alternatives}};
    $("workspaceInfo").close();
    await queueCalculation("candidate_study",body,result=>{
      record={name:"candidate_study",...body,result};
      $("download").disabled=false;
      if(!$("workspaceInfo").open)candidateStudyPanel(result);
      status("多方案比较完成 · 结果已存入计算记录");
    });
  }));
  start.className="primary";
  function update(){
    const n=+generated.value+selected().length;
    count.textContent="共 "+(n+1)+" 个方案 · 含当前镜头";
    start.disabled=!!missingBounds||!generated.checkValidity()||n<1||n>8;
    error.textContent=missingBounds?"请先补齐优化变量上下限，再保留方案。":
      start.disabled?"请生成或勾选合计 1 至 8 个初始方案。":"";
  }
  generated.oninput=update;update();
  panel.append(error,bar(start,control("候选档案",()=>candidateArchiveDialog())));
}

function asphereStudyDialog(){
  const lens=read(),plan=JSON.parse(savedPlans.get("optimize")??"{}");
  const panel=info("非球面化收益 · "+lens.name),range=selectedSurfaceRange();
  panel.classList.add("candidateStudy");
  const order=document.createElement("select"),edge=document.createElement("input");
  for(const n of [4,6,8,10])order.add(new Option("A"+n,n));
  order.value="6";order.setAttribute("aria-label","最高阶数");
  Object.assign(edge,{type:"number",step:"any",value:10,required:true});
  edge.setAttribute("aria-label","各项边缘矢高变化幅度 μm");
  const table=reportTable(["选择","面号","备注","面型","半径 mm","净半口径 mm","面后介质"],
    lens.surfaces.map((s,i)=>["","S"+(i+1),s.comment,asphericKeys.some(k=>s[k])?"非球面":
      s.conic?"圆锥面":s.radius==null?"平面":"球面",s.radius??"∞",s.clear,s.n]));
  const checks=Array.from(table.tBodies[0].rows,(row,i)=>{
    const check=document.createElement("input");
    check.type="checkbox";check.setAttribute("aria-label","比较 S"+(i+1));
    check.checked=range?i>=range.startRow&&i<=range.endRow:i===selected;
    check.onchange=update;row.cells[0].append(check);
    row.onclick=e=>{if(e.target!==check)check.click();};
    return check;
  });
  const surfaces=()=>checks.flatMap((c,i)=>c.checked?[i+1]:[]);
  const count=reportElement("strong",""),error=reportElement("p","");
  error.className="error";
  const run=control("逐面求解并复核",()=>guard(async()=>{
    const body={lens,args:{plan,surfaces:surfaces(),max_order:+order.value,edge_um:edge.valueAsNumber}};
    $("workspaceInfo").close();
    await queueCalculation("asphere_study",body,result=>{
      record={name:"asphere_study",...body,result};
      $("download").disabled=false;
      if(!$("workspaceInfo").open)candidateStudyPanel(result);
      status("非球面化复核完成，已保存到计算记录。");
    });
  }));
  run.className="primary";
  function update(){
    const n=surfaces().length;
    count.textContent="原结构 + "+n+" 个单面方案";
    error.textContent=$("lockPlan").checked?"优化方案已锁定，新增非球面变量前请先解除锁定。":
      plan.variables?.some(v=>v.lower==null||v.upper==null)?"请先补齐公共优化变量的上下限。":
      !n?"请勾选待比较的面。":!(edge.valueAsNumber>0)?"请输入大于零的矢高变化幅度。":"";
    run.disabled=!!error.textContent;
  }
  const pick=flag=>{checks.forEach(c=>c.checked=flag);update();};
  edge.oninput=update;update();
  const wrap=document.createElement("div");wrap.className="opticalResults asphereSelection";wrap.append(table);
  panel.append(reportElement("p","每方案单面拟合偶次非球面（A4 起），保留基底圆锥系数。"),
    bar("最高阶",order,"每项边缘变化 ±",edge,"μm"),
    bar(control("全选",()=>pick(true)),control("清空",()=>pick(false)),count),wrap,
    reportElement("p",(hasDesignVariables(plan)?"原结构也按公共变量独立优化。":"原结构固定复核，各方案只优化新增的偶次项。")+
      "求解器 "+(plan.method??"least_squares")+" · 复核 "+(plan.limits?.verification_rings??12)+" 环"),
    expandable("公共变量与约束",()=>JSON.stringify(plan,null,2)),error,
    bar(run,control("编辑公共方案",()=>guard(()=>{$("workspaceInfo").close();openPlan("optimize");}))));
}

function studyProvenance(data,trial){
  if(data.kind==="asphere_study"){
    const reference=data.trials[0];
    return {tool:data.kind,number:trial.number,origin:trial.origin,input_lens:reference.initial,
      arguments:{plan:reference.initial_plan,surfaces:data.trials.slice(1).map(t=>t.surface),
        max_order:data.max_order,edge_um:data.edge_um},
      reference_score:data.scores[0],score:data.scores[trial.number-1],result:trial.result,
      surface:trial.surface,terms:trial.terms,profile:trial.profile,fit:trial.fit};
  }
  return {tool:"candidate_study",number:trial.number,origin:trial.origin,point:trial.point,
    overrides:trial.overrides,input_lens:trial.initial,arguments:trial.initial_plan,
    score:data.scores[trial.number-1],result:trial.result};
}

function asphereDetails(panel,trial){
  const {fit,terms,profile}=trial;
  panel.append(reportElement("h3","S"+trial.surface+" · 转换拟合与最终面型"),
    reportElement("p","输入净半口径 "+fit.clear_mm+" mm。高阶项面积加权拟合 RMS "+fmt(fit.rms_um,6)+
      " μm，最大绝对误差 "+fmt(fit.max_abs_um,6)+" μm，位于半径 "+fmt(fit.peak_radius_mm,5)+" mm。"));
  opticalTable(panel,"S"+trial.surface+" 非球面系数",["系数","单位","原值","转换初值","复核值","相对初值边缘变化 μm"],
    terms.map(t=>["A"+t.order,"mm^"+(1-t.order),t.original,t.fitted,t.optimized,t.edge_change_um]));
  chart("相对输入面顶点矢高变化 · 半径 mm → Δz μm",profile.radius_mm,
    [{name:"转换后",y:profile.conversion_um},{name:"优化后",y:profile.final_um}],panel);
  panel.append(bar(control("矢高曲线 CSV",()=>saveTableCsv("S"+trial.surface+"-矢高变化",
    ["半径 mm","转换后 Δz μm","优化后 Δz μm"],profile.radius_mm.map((h,i)=>[h,profile.conversion_um[i],profile.final_um[i]]))),
    "共同净口径内 "+profile.radius_mm.length+" 个径向采样点，包含基底变化。"));
}

function studyCurves(panel,measured,initial=null){
  if(!measured.length)return;
  const states=t=>t.report.configurations??[t.report];
  const config=document.createElement("select"),wave=document.createElement("select"),
    metric=document.createElement("select"),plot=document.createElement("div");
  config.setAttribute("aria-label","比较结构");wave.setAttribute("aria-label","比较波长");
  metric.setAttribute("aria-label","比较指标");
  states(measured[0]).forEach((s,i)=>config.add(new Option(s.name??"基准",i)));
  states(measured[0])[0].lines.forEach((l,i)=>wave.add(new Option(l.wavelength_nm+" nm",i)));
  if(initial){
    config.selectedIndex=states(measured[0]).findIndex(s=>(s.name??"基准")===initial.configuration);
    wave.selectedIndex=states(measured[0])[0].lines.findIndex(l=>l.wavelength_nm===initial.wavelength_nm);
  }
  const fields=t=>states(t)[+config.value].lines[+wave.value].fields;
  function draw(){
    const samples=measured.flatMap(fields);
    const values=new Map([
      ["RMS 半径 μm",f=>f.rms_um],["到达光线条数比",f=>f.arrived/f.launched],["相对通量",f=>f.mean_intensity]
    ]);
    if(samples.every(f=>f.passed_weight!=null))values.set("通过立体角比例",f=>f.passed_weight);
    if(samples.some(f=>f.distortion_pct!=null))values.set("畸变 %",f=>f.distortion_pct);
    const frequencies=new Set();
    for(const f of samples)if(f.mtf){
      frequencies.add(f.mtf.T.at_lp_mm);
      for(const item of f.mtf.T.samples??[])frequencies.add(item.frequency);
    }
    for(const freq of frequencies)for(const axis of ["T","S"]){
      values.set("FFT MTF "+axis+" · "+freq+" lp/mm",f=>{
        const point=f.mtf?.[axis];
        return point?.at_lp_mm===freq?point.value:point?.samples?.find(x=>x.frequency===freq)?.value??null;
      });
    }
    const selected=metric.value;
    metric.replaceChildren(...Array.from(values.keys(),key=>new Option(key,key)));
    if(values.has(selected))metric.value=selected;
    const value=values.get(metric.value),points=fields(measured[0]);
    const xy=points.some(f=>f.field_x);
    const angles=points.map((f,i)=>xy?i+1:f.field_deg);
    const series=measured.map(t=>({name:t.label,y:fields(t).map(value)}));
    plot.replaceChildren();
    chart(metric.value+(xy?" / 场号":" / 视场 "+(points[0].field_unit??"°")),angles,series,plot);
    if(series.length===2) {
      const [a,b]=series;
      plot.append(reportTable(["视场",a.name,b.name,"差值"],points.map((f,i)=>[
        opticalFieldLabel(f),a.y[i],b.y[i],a.y[i]==null||b.y[i]==null ? null : b.y[i]-a.y[i]
      ])));
    }
    plot.append(control("导出当前曲线 CSV",()=>saveTableCsv("多方案-"+metric.value.replaceAll("/","-"),
      ["结构","波长 nm","视场","指标",...series.map(s=>s.name)],
      points.map((f,i)=>[config.selectedOptions[0].text,states(measured[0])[0].lines[+wave.value].wavelength_nm,
        opticalFieldLabel(f),metric.value,...series.map(s=>s.y[i])]))));
  }
  config.onchange=wave.onchange=metric.onchange=draw;
  panel.append(bar("结构",config,"波长",wave,"指标",metric),plot);
  draw();
}

function candidateStudyPanel(data){
  const asphere=data.kind==="asphere_study",title=asphere?"非球面化收益":"多方案比较";
  const panel=info(title+" · "+data.rings+" 环复核"),detail=document.createElement("section");
  panel.classList.add("candidateStudy");
  const names={pass:"通过",fail:"超限",error:"未完成"};
  const passed=data.scores.filter(s=>s.state==="pass");
  const summary=data.best_number==null?"无通过方案":
    "通过方案中评价值最低　"+passed.filter(s=>s.rank===1).map(s=>"#"+s.number).join("、");
  panel.append(bar(reportElement("strong",summary),"通过 "+passed.length+" / "+data.scores.length,
    data.complete?"":"部分方案未完成"),
    reportElement("p",data.method?data.method+"　每方案 "+data.starts+" 个起点　每起点评价设置 "+data.max_evaluations+
      "　种子 "+data.seed+"　搜索 "+(data.search_rings??6)+" 环，复核 "+data.rings+" 环":"固定设计复核 · 未执行优化"));
  const change=asphere?(data.scores[0].state==="error"?"原结构复核未完成，无法判断收益":
    data.improved?data.scores[data.best_number-1].name+" 相对原结构改善":"未选出优于原结构的非球面方案"):
    data.original_merit==null?"原始输入未能复核，无法判断改善":
    data.improved?"#"+data.best_number+" 相对原始输入改善":"未找到相对原始输入改善的通过方案";
  panel.append(reportElement("p",change+"。通过仅指满足本次设置的硬约束。"));
  if(asphere)panel.append(reportElement("p","最高 A"+data.max_order+"，每项边缘变化 ±"+data.edge_um+
    " μm。差值为单面方案减去"+(data.reference_refined?"重优化后的原结构":"固定原结构")+"，负值表示降低。点面号查看系数和逐场对照。"));
  const table=asphere?reportTable(["序号","方案","排名","复核评价","Δ评价","加权 RMS μm","ΔRMS μm",
    "最差 RMS μm","拟合峰值 μm","最终 |Δz| 采样峰值 μm","约束"],
    data.scores.map(s=>[s.number,s.name,s.rank,s.merit,s.delta_merit,s.weighted_rms_um,s.delta_rms_um,
      s.worst_rms?.rms_um,s.fit?.max_abs_um,s.sampled_peak_um,names[s.state]])):
    reportTable(["序号","方案","排名","初始评价","复核评价","加权 RMS μm","最差 RMS μm","约束"],
    data.scores.map(s=>[s.number,s.name,s.rank,s.initial_merit,s.merit,s.weighted_rms_um,s.worst_rms?.rms_um,names[s.state]]));
  const buttons=[];
  for(const s of data.scores){
    const row=table.tBodies[0].rows[s.number-1];
    const pick=control(s.name,()=>inspect(s.number));
    row.cells[1].replaceChildren(pick);row.dataset.state=s.state;
    buttons.push(pick);
  }
  const archived=new Set();
  const archiveAll=control("收藏通过方案",()=>archivePassingDesigns(passed));
  archiveAll.disabled=!passed.length;
  const note=reportElement("p","");
  function archivePassingDesigns(selection){
    const unsaved=selection.filter(s=>!archived.has(s.number));
    if(candidateArchive.length+unsaved.length>30){
      note.textContent="收藏后将超过 30 项，请先整理候选档案。";return;
    }
    for(const s of unsaved){
      const trial=data.trials[s.number-1],r=trial.result;
      storeCandidate(s.name,title+" · #"+s.number+" · 复核评价 "+s.merit,
        {lens:r.candidate,plan:r.candidate_plan,source:studyProvenance(data,trial)});
      archived.add(s.number);
    }
    archiveAll.disabled=archived.size===passed.length;
    note.textContent="已收藏 "+archived.size+" 项，请保存工程。";refreshProjectState();
    return true;
  }
  function exportScores(){
    const extra=asphere?["面号","最高阶","每项边缘范围 ±μm","拟合 RMS μm","拟合峰值 μm","峰值半径 mm",
      "转换后加权 RMS μm","仅转换 ΔRMS μm","Δ评价","Δ加权 RMS μm","最终 |Δz| 采样峰值 μm"]:[];
    saveTableCsv(title,["序号","方案","来源","排名","状态","初始评价","复核评价","加权 RMS μm",
      "最差 RMS μm","最差结构","最差 λ nm","最差视场","最小通光比例","最小入瞳 mm","最大入瞳 mm","最小焦距 mm","最大焦距 mm",
      "搜索次数","无效搜索","额外复核次数","求解收敛","原因",...extra],data.scores.map(s=>[
      s.number,s.name,s.origin,s.rank,names[s.state],s.initial_merit,s.merit,s.weighted_rms_um,s.worst_rms?.rms_um,
      s.worst_rms?.configuration,s.worst_rms?.wavelength_nm,s.worst_rms?opticalFieldLabel(s.worst_rms):null,s.min_ray_fraction,
      s.epd_range_mm?.[0],s.epd_range_mm?.[1],s.efl_range_mm?.[0],s.efl_range_mm?.[1],
      s.evaluations,s.invalid,s.verification_evaluations,s.converged,
      s.error??s.violations.join("、"),...(asphere?[s.surface,data.max_order,data.edge_um,s.fit?.rms_um,
        s.fit?.max_abs_um,s.fit?.peak_radius_mm,s.converted_rms_um,s.conversion_delta_rms_um,s.delta_merit,s.delta_rms_um,s.sampled_peak_um]:[])]));
  }
  const wrap=document.createElement("div");wrap.className="opticalResults";wrap.append(table);
  panel.append(wrap,bar(archiveAll,control("比较表 CSV",exportScores),
    control("完整记录 JSON",()=>download(data,title)),control("候选档案",()=>candidateArchiveDialog())),note);
  if(!asphere)studyCurves(panel,data.trials.filter(t=>t.result).map(t=>({
    label:"#"+t.number+" "+t.name,report:t.result.after
  })));
  panel.append(detail);
  function inspect(number){
    const t=data.trials[number-1],s=data.scores[number-1],r=t.result;
    buttons.forEach((b,i)=>b.setAttribute("aria-pressed",String(i===number-1)));
    detail.replaceChildren(reportElement("h3","#"+number+"　"+t.name+" · "+names[s.state]));
    if(t.point)detail.append(reportElement("p","初始变量　"+t.point.join(" / ")));
    if(t.overrides&&Object.keys(t.overrides).length)
      detail.append(expandable("统一工况前的档案参数",()=>JSON.stringify(t.overrides,null,2)));
    if(t.original)detail.append(expandable("原始备选镜头",()=>JSON.stringify(t.original,null,2)));
    if(t.initial)detail.append(expandable("初始设计与方案",()=>JSON.stringify({lens:t.initial,plan:t.initial_plan},null,2)));
    if(s.state==="error"){detail.append(reportElement("p",s.error));return;}
    const w=s.worst_rms;
    detail.append(reportElement("p","最差 RMS　"+w.configuration+" · "+w.wavelength_nm+" nm · "+opticalFieldLabel(w)+" · "+
      fmt(w.rms_um,5)+" μm　最低通光 "+fmt(s.min_ray_fraction*100,3)+"%"));
    detail.append(reportElement("p","实际入瞳 "+s.epd_range_mm.map(v=>fmt(v,4)).join(" 至 ")+" mm　焦距 "+
      s.efl_range_mm.map(v=>fmt(v,4)).join(" 至 ")+" mm"));
    for(const v of s.violations)detail.append(reportElement("p",v));
    const actions=bar(control("导出方案 JSON",()=>download(t,"方案-"+number)));
    if(s.state==="pass"){
      const review=()=>reviewStoredCandidate("方案 #"+number,r.candidate,r.candidate_plan,studyProvenance(data,t));
      const save=control("收藏此方案",()=>{if(archivePassingDesigns([s]))save.disabled=true;});
      save.disabled=archived.has(s.number);
      actions.prepend(control("送入候选区",()=>guard(review)),save,control("与澄光继续设计",()=>guard(()=>{
        if(!review())return;
        selectMode("continue");$("args").focus();
      })));
    }
    detail.append(actions);
    if(asphere&&t.surface){
      const base=data.trials[0].result;
      const series=[];
      if(base)series.push({label:"输入处方",report:base.before??base.after});
      series.push({label:"转换未优化",report:r.before});
      if(base?.before)series.push({label:"原结构重优化",report:base.after});
      series.push({label:t.name+" 复核",report:r.after});
      detail.append(reportTable(["加权 RMS μm","原结构",t.name,"差值"],[
        ["仅转换面型",data.scores[0].input_rms_um,s.converted_rms_um,s.conversion_delta_rms_um],
        ["最终复核",data.scores[0].weighted_rms_um,s.weighted_rms_um,s.delta_rms_um]
      ]));
      if(!s.changed)detail.append(reportElement("p","高阶系数与输入相同。"));
      studyCurves(detail,series,w);
      asphereDetails(detail,t);
    }
    if(r.runs){
      detail.append(reportElement("p","求解器"+(r.converged?"已收敛":"未收敛")+"　搜索 "+r.evaluations+" 次 · 无效 "+
        r.invalid+" 次 · 额外复核 "+r.verification_evaluations+" 次"));
      if(["dls","orthogonal","hammer"].includes(r.method))solverReport(r,detail,{args:t.initial_plan},true);
      else detail.append(reportTable(["起点","停止状态","评价次数","求解收敛","改善"],
        r.runs.map((run,i)=>[i+1,run.solver_status,run.evaluations,run.converged?"是":"否",run.improved?"是":"否"])));
    }
    if(r.after.configurations)configurationReport(r.before,r.after,detail);
    else {
      showLines(r.after,detail);
      if(r.after.operands.length)operandReport(r.before,r.after,detail);
    }
  }
  inspect(data.best_number??1);
}

function meritComparison(before,after,left,right){
  return reportTable(["指标",left,right,"差值"],[
    ["评价值",before.merit,after.merit,after.merit-before.merit],
    ["加权 RMS μm",before.weighted_rms_um,after.weighted_rms_um,after.weighted_rms_um-before.weighted_rms_um],
    ["硬约束超限数",before.violations.length,after.violations.length,after.violations.length-before.violations.length]
  ]);
}

async function reverseDialog(prior=null){
  const original=read(),range=selectedSurfaceRange();
  const panel=info("翻转镜组");
  if(!supportsAxialAnalysis(original)||original.surfaces.some(isMirrorSurface)){
    panel.append("镜组翻转支持旋转对称的同轴纯透射镜头。");return;
  }
  const message=reportElement("p","正在核对镜片边界…");
  panel.append(message);
  let current;
  try{current=await request("validate",original);}
  catch(e){message.textContent=e.message;return;}
  if(!message.isConnected||!$("workspaceInfo").open)return;
  const elements=editorLensElements(current.surfaces);
  if(!elements.length){message.textContent="没有两侧为空气的完整镜片。";return;}
  const first=document.createElement("select"),last=document.createElement("select");
  first.setAttribute("aria-label","起始镜片");last.setAttribute("aria-label","终止镜片");
  first.add(new Option("选择镜片",""));last.add(new Option("选择镜片",""));
  for(const group of elements){
    const a=group[0]+1,b=group.at(-1)+1;
    const label="S"+a+"–S"+b+" · "+(group.length===2?"单片":(group.length-1)+" 片胶合");
    first.add(new Option(label,a));last.add(new Option(label,b));
    if(group.includes(range?.startRow??selected))first.value=a;
    if(group.includes(range?.endRow??selected))last.value=b;
  }
  if(prior){first.value=prior.first;last.value=prior.last;}
  const run=control("翻转并复算",()=>guard(async()=>{
    const plan=JSON.parse(savedPlans.get("optimize")??"{}");
    const body={lens:original,args:{first:+first.value,last:+last.value,plan}};
    $("workspaceInfo").close();
    await queueCalculation("reverse_elements",body,result=>{
      record={name:"reverse_elements",...body,result};
      $("download").disabled=false;
      if(!$("workspaceInfo").open)reversePanel(result,body);
      status("镜组翻转复核完成，原处方未改动。");
    });
  }));
  run.className="primary";
  function update(){
    const a=+first.value,b=+last.value;
    run.disabled=!a||!b||a>=b;
    message.textContent=run.disabled?"请按光线传播顺序选择起始和终止镜片。":
      "将翻转 S"+a+"–S"+b+"，共 "+(b-a+1)+" 面。包含组内空气间隔和光阑，保留末面以后的间隔及其求解。";
  }
  first.onchange=()=>{
    if(+last.value<=+first.value)last.selectedIndex=first.selectedIndex;
    update();
  };
  last.onchange=update;update();
  panel.replaceChildren(bar("起始",first,"终止",last),message,
    reportElement("p","沿光轴反转面序和面型，薄膜改按反向入射排列。按当前方案复核全部结构，不重新优化。"),bar(run));
}

// 公差偏差和加工要求可能带有方向、相关性或装配语义，不能仅靠重排面号迁移。
function reverseConflicts(data,plans){
  const {first,last}=data, conflicts=[];
  const check=(row,name)=>{
    if(row?.surface>=first && row.surface<=last && !(row.surface===last&&row.parameter==="gap"))
      conflicts.push(name+"引用 S"+row.surface);
  };
  const tolerance=plans.tolerance;
  tolerance?.deviations?.forEach((r,i)=>check(r,"公差偏差第 "+(i+1)+" 行"));
  check(tolerance?.compensator,"公差补偿器");
  tolerance?.limits?.operands?.forEach((r,i)=>check(r,"公差评价第 "+(i+1)+" 行"));
  for(const cfg of tolerance?.limits?.configurations??[]){
    for(const r of cfg.offsets??[]){
      if(r.group_end>=last&&r.surface<=first)continue;
      if(r.group_end>=first&&r.surface<=last)conflicts.push("公差结构「"+cfg.name+"」的镜组边界");
      else check(r,"公差结构「"+cfg.name+"」");
    }
  }
  plans.zoom?.blanks?.forEach((r,i)=>check(r,"变焦毛坯第 "+(i+1)+" 行"));
  requirementsRecord?.draft.requirements.forEach((r,i)=>check(r,"需求第 "+(i+1)+" 行"));
  requirementsRecord?.draft.variables.forEach((r,i)=>check(r,"需求变量第 "+(i+1)+" 行"));
  return conflicts;
}

function reversePanel(data,body=null){
  const {first,last,before,after,mapping,input_lens:original,reversed_lens:design}=data;
  const panel=info("镜组翻转 · 本地 Optiland · S"+first+"–S"+last+" · "+original.name);
  panel.classList.add("candidateStudy");
  const error=reportElement("p","");error.className="error";
  const actions=bar(control("按当前镜头重新复核",()=>guard(()=>reverseDialog(data))),
    control("下载复核记录",()=>download(data,original.name+"-镜组翻转")));
  if(body){
    const apply=control("采用翻转并定位",()=>guard(async()=>{
      try{
        if(JSON.stringify(read())!==JSON.stringify(body.lens)||
            JSON.stringify(JSON.parse(savedPlans.get("optimize")??"{}"))!==JSON.stringify(body.args.plan))
          throw Error("镜头或方案已经改变，请重新复核。");
        const plans=mappedPlans(original.surfaces.map((_,i)=>i+1));
        const conflicts=reverseConflicts(data,plans);
        if(conflicts.length)throw Error("请先调整相关引用。"+conflicts.join("，"));
        if(plans.optimize)plans.optimize.variables=data.reversed_plan.variables;
        await validateSurfacePlans(design,plans);
        if(!apply.isConnected||!$("workspaceInfo").open)return;
        $("workspaceInfo").close();
        applySurfaceEdit(body.lens,{design,plans,requirements:requirementsRecord},first-1,"已翻转 S"+first+"–S"+last+"。");
      }catch(e){error.textContent=e.message;}
    }));
    apply.className="primary";
    apply.disabled=$("lockPlan").checked||after.violations.length>0;
    if(apply.disabled)error.textContent=$("lockPlan").checked?"方案已锁定，仅可查看复核结果。":"翻转后存在硬约束超限，保留原处方。";
    actions.prepend(apply);
  }
  const stop=model=>"S"+(model.surfaces.findIndex(s=>s.stop)+1);
  panel.append(actions,error,reportElement("p",(body?"尚未写入":"只读记录")+" · 光阑 "+stop(original)+" → "+stop(design)+
    " · "+after.rings+" 环 · "+data.condition_count+" 个工况，其中 "+data.increased_count+" 个 RMS 增大。"),
    meritComparison(before,after,"翻转前","翻转后"));
  for(const v of after.violations)panel.append(reportElement("p",v));
  const point=data.largest_rms_increase??data.worst_rms;
  panel.append(reportElement("strong",(data.largest_rms_increase?"RMS 增幅最大":"翻转后 RMS 最大")+" · "+
    point.configuration+" · "+point.wavelength_nm+" nm · "+opticalFieldLabel(point)+" · "+
    fmt(point.reference_rms_um)+" → "+fmt(point.rms_um)+" μm"));
  studyCurves(panel,[{label:"翻转前",report:before},{label:"翻转后",report:after}],point);
  const paraxial=document.createElement("details");
  paraxial.append(reportElement("summary","逐结构、逐色近轴核对 · 矩阵与 Optiland 绝对差容限 "+data.paraxial_tolerance_mm+" mm"));
  const rows=[];
  for(const [stage,report] of [["翻转前",before],["翻转后",after]]){
    for(const state of report.configurations??[report])for(const line of state.lines){
      for(const [key,label] of [["efl_mm","有效焦距"],["bfl_mm","后焦距"]]){
        const ref=line.optiland[key];
        rows.push([stage,state.name??"基准",line.wavelength_nm,label,line[key],ref,Math.abs(line[key]-ref)]);
      }
    }
  }
  opticalTable(paraxial,"镜组翻转近轴核对",["处方","结构","波长 nm","指标","矩阵 mm","Optiland mm","绝对差 mm"],rows);
  panel.append(paraxial);
  opticalTable(panel,"镜组翻转面号对照",["原面","新面","原 R mm","新 R mm","间隔来源","原间隔 mm","新间隔 mm","面后介质","膜层数","矢高误差 nm"],
    mapping.map(m=>{
      const src=original.surfaces[m.original-1],dst=design.surfaces[m.surface-1];
      return ["S"+m.original,"S"+m.surface,src.radius??"∞",dst.radius??"∞","原 S"+m.space,
        original.surfaces[m.space-1].gap,dst.gap,dst.n,dst.layers.length,m.max_sag_error_nm];
    }));
  panel.append(reportElement("p","矢高误差取轴上至净半口径 "+data.sag_samples+" 个位置，比较 Optiland 和写回面型相对原面反向矢高的最大绝对差。"));
  if(data.reversed_plan.variables.length)opticalTable(panel,"翻转后共享变量",
    ["面","参数","下限","上限"],data.reversed_plan.variables.map(v=>["S"+v.surface,v.parameter,v.lower,v.upper]));
  panel.append(expandable("翻转后的完整镜头数据",()=>JSON.stringify(design,null,2)));
}

function scaleLensDialog(){
  const lens=read(), panel=info("镜头缩放 · "+lens.name);
  const box=document.createElement("form");
  box.className="controls";
  function field(key,title,options,value=""){
    const label=document.createElement("label"), input=document.createElement(options?"select":"input");
    if(options)for(const [v,t] of options)input.add(new Option(t,v));
    else {input.type="number";input.step="any";}
    input.name=key;
    input.value=value;
    label.append(title,input);box.append(label);
    return input;
  }
  const mode=field("mode","定标方式",[["factor","比例"],["target_efl_mm","目标焦距"],["diagonal_fov_deg","靶面与对角视场"]],"factor");
  const factor=field("factor","比例",null,1), efl=field("target_efl_mm","焦距 mm");
  const fov=field("diagonal_fov_deg","对角全视场 °");
  const width=field("width","有效宽 mm"),height=field("height","有效高 mm");
  field("target_fno","目标 F/#");
  field("line","参考波长",lens.wavelengths.map((w,i)=>[i,w+" nm"]),$("line").value||0);
  const preserve=field("preserve","轴向尺寸",[["none","等比缩放"],["bfl","保持近轴后焦距"],["ttl","保持首面至像面总长"]],"none");
  const focus=field("focus","像面",[["scale","随比例缩放"],["refocus","近轴调焦"]],"scale");
  field("min_edge_mm","最小片厚 mm",null,0).min="0";
  const fraction=field("fraction","最低到达率 %",null,0);fraction.min=0;fraction.max=100;
  function sync(){
    for(const input of [factor,efl,fov]){
      input.required=input.name===mode.value;
      input.disabled=input.parentElement.hidden=!input.required;
    }
    width.required=height.required=fov.required||!!(width.value||height.value);
    focus.disabled=focus.parentElement.hidden=preserve.value!=="none";
  }
  box.oninput=sync;sync();
  if(lens.solves?.length)panel.append(reportElement("p","候选将固定 "+lens.solves.length+" 项求解的当前值。"));
  const run=reportElement("button","计算并预览");run.className="primary";run.type="submit";box.append(run);
  panel.append(box);
  box.onsubmit=event=>{
    event.preventDefault();
    guard(async()=>{
      const form=new FormData(box);
      const args={[mode.value]:Number(form.get(mode.value)),line:Number(form.get("line")),
        preserve:preserve.value,refocus:form.get("focus")==="refocus",min_edge_mm:Number(form.get("min_edge_mm")),
        min_ray_fraction:fraction.valueAsNumber/100,rings:$("rings").valueAsNumber};
      if(width.value)args.sensor_mm=[width.valueAsNumber,height.valueAsNumber];
      if(form.get("target_fno"))args.target_fno=Number(form.get("target_fno"));
      $("workspaceInfo").close();
      await queueCalculation("scale_lens",{lens,args},result=>{
        record={name:"scale_lens",lens,args,result};
        $("download").disabled=false;
        const out=info("缩放复核 · "+lens.name);
        analysisTable(["尺寸","输入","候选"],[["焦距 mm","efl_mm"],["后焦距 mm","bfl_mm"],["总长 mm","ttl_mm"],["F/#","fno"],["入瞳 mm","epd_mm"]]
          .map(([name,key])=>[name,result.before[key],result.after[key]]),out);
        const s=result.sensor;
        if(s)out.append(reportElement("p","水平 / 垂直 / 对角全视场 "+[s.horizontal_fov_deg,s.vertical_fov_deg,s.diagonal_fov_deg].map(x=>x.toFixed(4)+"°").join(" / ")+
          " · 半对角 "+s.target_corner_mm.toFixed(5)+" mm · 主光线像高 "+(s.actual_corner_mm?.toFixed(5)??"未通过")+" mm"));
        if(result.adjusted_surfaces.length)analysisTable(["面号","等比半径 mm","定向半径 mm"],
          result.adjusted_surfaces.map(v=>[v.surface,v.scaled_radius_mm??"∞",v.radius_mm??"∞"]),out);
        if(result.thickness.length)analysisTable(["镜片起始面","最小厚度 mm","所在半径 mm"],
          result.thickness.map(v=>[v.surface,v.mm,v.height_mm]),out);
        analysisTable(["波长 nm","视场","到达 / 发射","RMS μm"],result.fields.flatMap(w=>w.points.map(p=>
          [w.wavelength_nm,opticalFieldLabel(p),p.arrived+" / "+p.launched,p.rms_um])),out);
        out.append(control("送入候选对比",()=>{
          if(JSON.stringify(read())!==JSON.stringify(lens)){status("输入已改变，请重新定标。");return;}
          setCandidate(result.candidate,null,{name:"scale_lens",lens,args,result});
          expandCandidate(true);$("workspaceInfo").close();
        }));
      });
    });
  };
}

"use strict";

function worstRmsText(worst) {
  return "最差 RMS "+Number(worst.rms_um.toPrecision(7))+" μm · "+worst.configuration+
    " · "+worst.wavelength_nm+" nm · "+opticalFieldLabel(worst);
}

function trajectoryButton(action) {
  return control("回放优化轨迹 · 第 "+action.number+" 次调用 · v"+action.input_revision,
    ()=>optimizationTrajectory(action.result));
}

function hasLiveTrajectory(job) {
  const live=job?.live;
  return live?.tool==="optimize" && live.frame?.labels && live.trials?.length>0;
}

function liveTrajectory(job) {
  if(hasLiveTrajectory(job)) optimizationTrajectory(null,job);
}

function trajectoryParameter(label) {
  const key=label.split(".").at(-1);
  const names={radius:"曲率半径 mm",gap:"轴向间隔 mm",clear:"通光半径 mm",conic:"圆锥系数"};
  const unit=names[key]??(asphericKeys.includes(key)?key.toUpperCase()+" mm^"+(1-Number(key.slice(1))):key);
  return label.slice(0,-key.length-1)+" "+unit;
}

function optimizationTrajectory(data,job=null) {
  const call=job?.live.call;
  const panel=info("优化轨迹 · "+(data?.method??job.live.frame.method).toUpperCase()+
    (job?" · "+job.owner.project_name+(call?" · 第 "+call+" 次调用":""):""));
  panel.classList.add("optimizationTrajectory");
  const labels=(data?.trajectory.labels??job.live.frame.labels).map(trajectoryParameter);
  const statusLine=reportElement("strong",""), plot=document.createElement("div");
  const details=document.createElement("section"), current=reportElement("strong","");
  const slider=document.createElement("input");
  slider.type="range";slider.min=0;slider.setAttribute("aria-label","当前阶段的评价记录");
  const select=title=>{
    const el=document.createElement("select");
    el.setAttribute("aria-label",title);
    return el;
  };
  const start=select("起点"),stage=select("阶段"),metric=select("曲线指标");
  const metrics=[["评价函数",p=>p.merit],["加权 RMS μm",p=>p.rms_um],
    ["最差 RMS μm",p=>p.worst_rms?.rms_um],["超限项数",p=>p.violations],
    ...labels.map((label,i)=>[label,p=>p.values[i]])];
  for(const [label] of metrics) metric.add(new Option(label));
  const sources={terminal:"求解器末点",shortlist:"搜索入围点",backtrack:"回退点"};
  const number=v=>v==null?"—":Number(v.toPrecision(11));
  let points=[],rows=[],baseline,chosen,index=0,timer,following=!!job;
  const open=()=>$("workspaceInfo").open&&plot.isConnected;
  const previous=control("上一步",()=>seek(index-1)),next=control("下一步",()=>seek(index+1));
  const play=control("播放",()=>{
    if(timer){pause();return;}
    if(index===rows.length-1)seek(0);
    freeze();
    play.textContent="暂停回放";
    timer=setInterval(()=>{
      if(!open()||index===rows.length-1){pause();return;}
      index++;draw();
      if(index===rows.length-1)pause();
    },450);
  });
  const follow=control("跟随最新",()=>{pause();following=true;job.refreshTrajectory();});
  const stop=control(job?.name==="agent"?"停止澄光任务":"停止优化",()=>cancelJobDetail(job));
  const winner=control("定位入选复核点",()=>{pause();focus(chosen);});
  const csv=control("导出轨迹 CSV",()=>{
    const header=["起点","阶段","来源","评价序号","采样环数","评价函数","加权 RMS μm","最差 RMS μm",
      "结构","波长 nm","视场","超限项数","首项超限","失败原因","入选复核点",...labels];
    saveTableCsv(data?"优化轨迹":"优化轨迹-局部记录",header,points.map(p=>{
      const w=p.worst_rms;
      return [p.start,p.stage,sources[p.source],p.evaluation,p.rings,p.merit,p.rms_um,w?.rms_um,w?.configuration,
        w?.wavelength_nm,w?opticalFieldLabel(w):"",p.violations,p.first_violation,p.error,p.selected?"是":"",...p.values];
    }));
  });
  const controls=bar(statusLine,follow,stop,winner,csv);
  const scrub=bar(previous,play,next,slider,current);
  scrub.classList.add("trajectoryScrub");
  panel.append(controls,bar(start,stage,metric),plot,scrub,details);
  function pause(){
    clearInterval(timer);timer=null;play.textContent="播放";
  }
  function freeze(){
    following=false;
    follow.disabled=false;
    if(!follow.hidden)statusLine.textContent="已固定当前记录，后台计算继续";
  }
  function seek(i){
    pause();freeze();index=i;draw();
  }
  function draw(){
    const point=rows[index], [label,readValue]=metrics[metric.selectedIndex];
    slider.max=rows.length-1;slider.value=index;
    previous.disabled=index===0;next.disabled=index===rows.length-1;play.disabled=rows.length===1;
    current.textContent=(index+1)+" / "+rows.length;
    const steps=rows.map(p=>p.evaluation??0);
    plot.replaceChildren();
    chart("横轴为本阶段评价序号 · "+point.rings+" 环",steps,
      [{name:label,y:rows.map(p=>readValue(p)??null)}],plot,index);
    const canvas=plot.querySelector("canvas");
    if(canvas)canvas.onclick=event=>{
      const bounds=canvas.getBoundingClientRect(), {left,right}=curveData.get(canvas);
      const fraction=((event.clientX-bounds.left)/bounds.width-left)/(right-left);
      if(fraction>=0&&fraction<=1)seek(Math.round(fraction*(rows.length-1)));
    };
    const at=point.start==null?"原稿基准":"起点 "+point.start+" · "+point.stage+" #"+point.evaluation;
    const title=reportElement("strong",[at,sources[point.source],point.selected&&"入选复核点"].filter(Boolean).join(" · "));
    const reason=reportElement("p",point.error?"无法评价 · "+point.error:point.violations?
      "超限 "+point.violations+" 项 · "+point.first_violation:"满足本次采样下的硬约束");
    if(point.error||point.violations)reason.className="trajectoryWarning";
    details.replaceChildren(title);
    if(!point.error)details.append(reportElement("p","评价函数 "+number(point.merit)+"　加权 RMS "+number(point.rms_um)+" μm"),
      reportElement("p",worstRmsText(point.worst_rms)));
    details.append(reason);
    const prior=rows[index-1];
    analysisTable(["变量","当步值","较上一步 Δ","较基准 Δ"],labels.map((name,i)=>{
      const value=point.values[i];
      const change=ref=>value==null||ref?.values[i]==null?"—":number(value-ref.values[i]);
      return [name,number(value),change(prior),change(baseline)];
    }),details);
    const table=details.lastElementChild;
    for(const [i,row] of Array.from(table.tBodies[0].rows).entries()){
      const button=control(labels[i],()=>{metric.selectedIndex=4+i;draw();});
      button.setAttribute("aria-pressed",String(metric.selectedIndex===4+i));
      row.cells[0].replaceChildren(button);
    }
  }
  function filter(point){
    const group=points.filter(p=>String(p.start??0)===start.value);
    const stages=[...new Set(group.map(p=>p.stage))];
    const wanted=point?.stage??stage.value;
    stage.replaceChildren(...stages.map(s=>new Option(s,s)));
    if(stages.includes(wanted))stage.value=wanted;
    rows=group.filter(p=>p.stage===stage.value);
    index=point?rows.indexOf(point):0;
    draw();
  }
  function focus(point){
    start.value=String(point.start??0);
    filter(point);
  }
  function load(samples,initial){
    points=samples;
    baseline=points.find(p=>p.start==null)??baseline;
    chosen=points.find(p=>p.selected);
    winner.hidden=!chosen;
    const starts=[...new Set(points.map(p=>p.start??0))].sort((a,b)=>a-b);
    start.replaceChildren(...starts.map(i=>new Option(i?"起点 "+i:"优化基准",i)));
    focus(initial??chosen??points.find(p=>p.start!=null)??points[0]);
  }
  start.onchange=stage.onchange=()=>{pause();freeze();filter();};
  for(const field of [start,stage,slider]) field.onpointerdown=()=>{pause();freeze();};
  slider.oninput=()=>seek(+slider.value);
  metric.onchange=draw;
  function complete(result){
    const prior=!following&&rows[index];
    const kept=prior&&result.trajectory.points.find(p=>
      p.start===prior.start&&p.stage===prior.stage&&p.evaluation===prior.evaluation);
    pause();data=result;following=false;follow.hidden=stop.hidden=true;
    statusLine.textContent=result.evaluations+" 次搜索 · "+result.verification_evaluations+" 次复核 · "+
      (result.selected_start?"入选起点 "+result.selected_start:"未选出改善方案");
    load(result.trajectory.points,kept||null);
  }
  if(data){complete(data);return;}

  // The live feed is a rolling window. Bind it to one tool call even if the agent optimizes again.
  job.refreshTrajectory=()=>{
    if(!open()){delete job.refreshTrajectory;return;}
    const live=job.live, active=jobPending(job)&&hasLiveTrajectory(job)&&live.call===call;
    follow.hidden=stop.hidden=!active;
    stop.disabled=!jobCanCancel(job);
    if(active){
      if(!following)return;
      follow.disabled=true;
      statusLine.textContent="实时跟随 · 最近 "+live.trials.length+" 条";
      const last=live.trials.at(-1), prior=points.at(-1);
      if(prior&&last.start===prior.start&&last.stage===prior.stage&&last.evaluation===prior.evaluation)return;
      load(live.trials,last);
      return;
    }
    const result=job.resultRecord?.result;
    const finished=job.name==="agent"?result?.actions.find(a=>a.number===call)?.result:result;
    if(finished?.trajectory)complete(finished);
    else statusLine.textContent=jobPending(job)?"本次调用已结束，任务完成后可查看完整轨迹":
      jobStateText(job)+" · 仅保留已显示的局部记录";
    if(!jobPending(job))delete job.refreshTrajectory;
  };
  job.refreshTrajectory();
}

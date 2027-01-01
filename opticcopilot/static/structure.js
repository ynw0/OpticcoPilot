"use strict";

const structureNames = {
  split_element:"拆片", merge_element:"合片", insert_element:"插片", delete_element:"删除镜组",
  flip_element:"翻转镜组", insert_stop:"插入光阑", move_stop:"移动光阑", toggle_asphere:"调整非球面"
};

function chooseSurfaceReferences(edit) {
  const dialog=document.createElement("dialog"),design=edit.preview??edit.design;
  dialog.className="structureReferences";
  dialog.append(reportElement("h3","指定结构变化后的引用"));
  const table=reportTable(["原引用","类型","原面","新面"],edit.conflicts.map(c=>[c.path,c.kind,"S"+c.original,""]));
  const picks=edit.conflicts.map((item,i)=>{
    const select=document.createElement("select");
    select.setAttribute("aria-label",item.path);
    select.add(new Option("请选择",""));
    for(const index of item.choices){
      const s=design.surfaces[index-1];
      select.add(new Option("S"+index+"　"+(s.comment||s.n||s.surface_type||"")+"　"+s.gap+" mm",index));
    }
    table.tBodies[0].rows[i].cells[3].append(select);
    return select;
  });
  const error=reportElement("p","");
  error.className="error";
  dialog.append(table,error,bar(control("取消",()=>dialog.close()),control("按指定面复核",()=>{
    if(picks.some(s=>!s.value)){
      error.textContent="请逐项指定。无可选面时需先修改原方案。";return;
    }
    dialog.close("confirm");
  })));
  document.body.append(dialog);
  return new Promise((resolve,reject)=>{
    dialog.onclose=()=>{
      dialog.remove();
      if(dialog.returnValue!=="confirm")return reject(Error("已取消，原镜头和方案保持不变。"));
      resolve(Object.fromEntries(edit.conflicts.map((item,i)=>[item.path,+picks[i].value])));
    };
    dialog.showModal();
  });
}

function structureDialog(prior=null) {
  const lens=read(),context=structureContext(),selection=selectedSurfaceRange();
  const panel=info("结构编辑 · "+lens.name),error=reportElement("p","");
  panel.classList.add("structurePanel");error.className="error";
  if(!supportsAxialAnalysis(lens)||lens.surfaces.some(isMirrorSurface)){
    panel.append("结构对照支持同轴、旋转对称的透射系统。");return;
  }
  if($("lockPlan").checked){panel.append("当前方案已锁定，不能改动镜头结构。");return;}
  const first=(selection?.startRow??selected)+1, last=(selection?.endRow??selected)+1;
  const action=document.createElement("select"),params=document.createElement("div");
  params.className="structureParams";
  action.setAttribute("aria-label","结构操作");
  for(const [id,title] of Object.entries(structureNames))action.add(new Option(title,id));
  const old=prior?.args??{};
  if(prior)action.value=old.insert_stop_after!=null?"insert_stop":old.action??prior.name;
  const fields=new Map();
  function field(key,title,value,type="number",options=null){
    const label=reportElement("label",title),input=document.createElement(options?"select":"input");
    if(options)for(const [k,v] of options)input.add(new Option(v,k));
    else {input.type=type;if(type==="number")input.step="any";}
    if(type==="checkbox")input.checked=!!(old[key]??value);
    else input.value=old[key]??value??"";
    input.setAttribute("aria-label",title);
    fields.set(key,input);label.append(input);params.append(label);
    return input;
  }
  const faces=lens.surfaces.map((s,i)=>[i+1,"S"+(i+1)+" · "+(s.comment||s.n||s.surface_type)]);
  const positions=[[0,"首面之前"],...faces];
  const waves=lens.wavelengths.map((w,i)=>[i,w+" nm"]);
  const material=typeof lens.surfaces[first-1]?.n==="string"?lens.surfaces[first-1].n:"schott:N-BK7";
  function update(){
    fields.clear();params.replaceChildren();error.textContent="";
    const kind=action.value;
    if(["split_element","merge_element","flip_element","delete_element"].includes(kind))
      field("first_surface","首面",first,"number",faces);
    if(["merge_element","flip_element","delete_element"].includes(kind)){
      const end=last>first?last:Math.min(faces.length,first+(kind==="merge_element"?2:1));
      field("last_surface","末面",end,"number",faces);
    }
    if(kind==="split_element"){
      const mode=field("mode","拆分方式","air_spaced","text",[["air_spaced","空气双片"],["doublet","胶合双片"]]);
      field("second_glass","第二片材料（可留空）","","text");
      field("power_ratio","空气双片前片光焦度占比",0.5);
      field("air_gap_mm","空气间隔 mm",0.5);
      mode.onchange=()=>{
        for(const key of ["power_ratio","air_gap_mm"])fields.get(key).disabled=mode.value==="doublet";
        fields.get("second_glass").placeholder=mode.value==="doublet"?"schott:N-SF2":"沿用原玻璃";
      };
      mode.onchange();
    }
    if(kind==="insert_element"){
      const position=field("after_surface","插在面后",first,"number",positions);
      const element=field("kind","元件","singlet","text",[["singlet","单片"],["doublet","双胶合"],["window","保护窗"]]);
      field("glass","材料",material,"text");
      field("thickness_mm","中心厚度 mm",3);
      field("second_glass","胶合后片材料","schott:N-SF2","text");
      field("second_thickness_mm","胶合后片厚度 mm",2);
      field("focal_length_mm","初始焦距 mm（可留空）",null);
      const gap=field("front_gap_mm","前气隙 mm（留空自动）",null);
      field("clear_mm","通光半径 mm（留空自动）",null);
      element.onchange=()=>{
        for(const key of ["second_glass","second_thickness_mm"])fields.get(key).disabled=element.value!=="doublet";
        fields.get("focal_length_mm").disabled=element.value==="window";
      };
      position.onchange=()=>gap.parentElement.firstChild.textContent=(+position.value?"前气隙":"至原首面气隙")+" mm（留空自动）";
      element.onchange();position.onchange();
    }
    if(kind==="merge_element"){
      field("glass","合片材料",material,"text");
      params.append(reportElement("small","保留外顶点和前面，调整后面曲率以保持参考色光焦度。"));
    }
    if(kind==="insert_stop")field("insert_stop_after","插在面后",first,"number",positions);
    if(kind==="move_stop")field("stop_surface","新光阑面",first,"number",faces);
    if(kind==="toggle_asphere"){
      field("surfaces","目标面号（逗号分隔）",Array.from({length:last-first+1},(_,i)=>first+i).join(","),"text");
      const keep=field("enable_asphere","保留高阶项，取消则还原球面",true,"checkbox");
      const conic=field("init_conic","圆锥系数",lens.surfaces[first-1].conic);
      keep.onchange=()=>conic.disabled=!keep.checked;
      keep.onchange();
    }
    field("line","参考谱线",+$("line").value,"number",waves);
    field("frequency_lp_mm","MTF 观察频率 lp/mm",context.optimize?.limits?.frequency_lp_mm??+$("frequency").value);
    field("grid","FFT 瞳面采样",+$("grid").value,"number",[64,128,256,512].map(n=>[n,n+" × "+n]));
    if(kind!=="merge_element")field("refocus","近轴对焦",["split_element","insert_element"].includes(kind),"checkbox");
    const search=field("reoptimize","同预算再优化",false,"checkbox");
    search.disabled=!hasDesignVariables(context.optimize);
    if(search.disabled)search.checked=false;
  }
  const run=control("生成并复核",notice(error,async()=>{
    const kind=action.value,edit=!["split_element","merge_element","insert_element"].includes(kind);
    const args={context};
    if(edit)args.action=kind==="insert_stop"?"move_stop":kind;
    for(const [key,input] of fields){
      if(input.disabled)continue;
      if(input.type==="checkbox"){args[key]=input.checked;continue;}
      if(!input.value.trim())continue;
      if(key==="surfaces"){args[key]=input.value.trim().split(/[,，\s]+/).map(Number);continue;}
      args[key]=["kind","mode"].includes(key)?input.value:
        key.endsWith("glass")&&!Number.isFinite(Number(input.value))?input.value.trim():Number(input.value);
    }
    if(kind==="merge_element"&&!args.glass)throw Error("请指定合片材料。");
    await runStructure(edit?"edit_surface_ops":kind,{lens,args});
  }));
  run.className="primary";
  action.onchange=update;update();
  panel.append(bar(action,run),params,error);
  panel.append(reportTable(["面","备注","半径 mm","间隔 mm","材料","半口径 mm"],
    lens.surfaces.map((s,i)=>["S"+(i+1)+(s.stop?" · 光阑":""),s.comment,s.radius??"∞",s.gap,s.n,s.clear])));
}

async function runStructure(name,body){
  $("workspaceInfo").close();
  await queueCalculation(name,body,result=>{
    record={name,...body,result};
    $("download").disabled=false;
    if(!$("workspaceInfo").open)structurePanel(result,record);
    status(result.conflicts.length?"有需要指定的引用":"结构复核完成 · 工作镜头未更改");
  });
}

function structurePanel(result,recordInput=null,action=null){
  const name=result.operation;
  const lens=result.candidate??result.preview, args=recordInput?.args??(action?JSON.parse(action.arguments):null);
  const panel=info("结构复核 · "+(structureNames[args?.insert_stop_after!=null?"insert_stop":result.action??name]??"镜头"));
  panel.classList.add("structurePanel");
  const error=reportElement("p","");error.className="error";
  const actions=bar(control("导出复核 JSON",()=>download(result,"结构复核")));
  if(args)actions.prepend(control("修改参数",()=>guard(()=>structureDialog({name,args}))));
  panel.append(actions,error);
  const origin=recordInput?.lens??result.input_lens;
  if(result.conflicts.length){
    panel.append(reportElement("h3","待指定引用 · "+result.conflicts.length));
    panel.append(reportTable(["路径","类型","原面"],result.conflicts.map(c=>[c.path,c.kind,"S"+c.original])));
    if(result.conflicts.some(c=>!c.choices.length))error.textContent="没有符合条件的新面，请先调整原方案。";
    else if(origin&&args)actions.prepend(control("指定新面并复算",notice(error,async()=>{
      if($("lockPlan").checked)throw Error("方案已锁定。");
      const assignments=await chooseSurfaceReferences(result);
      await runStructure(name,{lens:origin,args:{...args,assignments}});
    })));
  }
  if(result.power){
    const p=result.power;
    panel.append(reportElement("h3","合片初值 · "+p.wavelength_nm+" nm"),
      reportTable(["原双片 D","合片 D","残差 D","合片厚度 mm"],[[p.target_dpt,p.actual_dpt,p.error_dpt,p.thickness_mm]]));
  }
  if(result.comparison){
    const {reference,changed,reoptimized}=result.comparison;
    const sample=changed.sampling;
    const labels=reoptimized?["原结构优化后","改后结构优化后"]:["原结构","改后结构"];
    panel.append(reportElement("h3",sample.rings+" 环 · "+sample.frequency_lp_mm+" lp/mm · FFT "+sample.fft_grid));
    const pair=[reference,changed];
    panel.append(reportTable(["结构","评价值","最差 RMS μm","最低 MTF T","最低 MTF S","最低到达率","缺测 T/S","硬约束"],
      pair.map((s,i)=>[labels[i],s.merit,s.worst.rms_um?.rms_um,s.worst.mtf_t?.mtf_t,s.worst.mtf_s?.mtf_s,
        s.worst.ray_fraction?.ray_fraction,s.mtf_coverage.missing.length,
        ({not_declared:"未指定",not_evaluated:"未判定",satisfied:"通过",violated:"超限"})[s.constraints_status]])));
    for(const [i,r] of pair.entries()){
      if(!r.complete)panel.append(reportElement("p",labels[i]+" · 复核不完整，详见逐工况数据。"));
      for(const v of r.violations)panel.append(reportElement("p",labels[i]+" · "+v));
      for(const gap of r.mtf_coverage.missing)
        panel.append(reportElement("p",[labels[i],gap.configuration,gap.wavelength_nm+" nm","F"+gap.field_number,gap.axis,gap.reason].join(" · ")));
    }
    if(result.search){
      const s=result.search;
      panel.append(reportElement("p",s.method+" · 种子 "+s.seed+" · "+s.starts+" 起点 · 每起点预算 "+s.max_evaluations+" · 搜索 "+s.search_rings+" 环"),
        reportTable(["结构","初值","最终评价","评价次数","复核次数","无效步"],s.scores.map(row=>[row.name,row.initial_merit,row.merit,row.evaluations,row.verification_evaluations,row.invalid])));
      if(result.improved===false&&reference.complete)panel.append(reportElement("p","改后结构未优于同预算原结构。"));
    }
    const detailRows=pair.flatMap((r,i)=>r.conditions.map(row=>[labels[i],row.configuration,row.wavelength_nm,
      "F"+row.field_number,row.efl_mm,row.bfl_mm,row.working_fno,row.rms_um,row.mtf_t,row.mtf_s,row.distortion_pct,
      row.arrived+"/"+row.launched,row.ray_fraction,row.mean_intensity,row.fno_note]));
    const headers=["结构","工况","nm","场号","EFL mm","BFL mm","工作 F/#","RMS μm","MTF T","MTF S","畸变 %","到达","到达率","平均强度","工作 F/# 备注"];
    panel.append(reportElement("h3","逐色逐场 · 工作 F/# 忽略面孔径"),reportTable(headers,detailRows));
    actions.append(control("逐工况 CSV",()=>saveTableCsv("结构复核",headers,detailRows)));
    panel.append(reportElement("h3","全口径尺寸"),
      reportTable(["结构","工况","总长 mm","前面","介质","最薄处半径 mm","最小间隔 mm"],
        pair.flatMap((r,i)=>r.states.flatMap(state=>["thickness","air_gaps"].flatMap(key=>
          (state[key]??[]).map(t=>[labels[i],state.name,state.ttl_mm,"S"+t.surface,key==="thickness"?"玻璃":"空气",t.height_mm,t.mm]))))));
    if(result.candidate&&result.adoptable){
      const review=control("送入候选审阅",notice(error,()=>{
        if($("lockPlan").checked)throw Error("方案已锁定。");
        reviewStoredCandidate("结构复核",lens,result.candidate_plan,{tool:name},args?.line,null,result.candidate_context);
      }));
      review.className="primary";actions.prepend(review);
    }
    if(result.optimized_reference&&args?.context&&reference.complete&&!reference.violations.length){
      const ref=result.optimized_reference;
      actions.append(control("审阅原结构优化结果",notice(error,()=>{
        if($("lockPlan").checked)throw Error("方案已锁定。");
        const {optimize,...context}=args.context;
        reviewStoredCandidate("原结构优化",ref.lens,ref.plan,{tool:name},args.line,null,context);
      })));
    }
  }
  panel.append(reportElement("h3","面序与间隔来源"),
    reportTable(["新面","原面","原间隔","半径 mm","间隔 mm","材料"],lens.surfaces.map((s,i)=>[
      "S"+(i+1),result.surface_order[i]||"新增",result.space_order[i]||"改变",s.radius??"∞",s.gap,s.n])));
  if(result.moved.length)panel.append(reportTable(["引用","原面","新面"],result.moved.map(v=>[v.path,v.original,v.surface])));
}

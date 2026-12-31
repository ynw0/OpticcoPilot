"use strict";

function wizardInput(){
  return {lens:read(),args:{record:requirementsRecord,plan:JSON.parse(savedPlans.get("optimize")??"{}")}};
}

async function startMeritWizard(){
  if(!requirementsRecord?.confirmed)return reviewCurrentRequirements();
  const body=wizardInput();
  if(!body.lens.surfaces.length)throw Error("已保留确认需求。请先建立镜头，再生成评价表。");
  const result=await request("tool/merit_wizard",body);
  meritWizardPanel(result,body);
}

function meritWizardPanel(data,body=null){
  const panel=info(body?"优化向导 · "+body.lens.name:"优化向导 · 计算记录");
  panel.classList.add("wizardReview");
  const error=reportElement("p","");
  error.className="error";
  const plan=data.proposal, ops=plan?.limits.operands??[], sampling=data.sampling;
  const links=data.links.filter(l=>l.rows), unresolved=data.links.filter(l=>l.reason);
  const mapped=new Set(links.flatMap(l=>l.rows));
  const partial=data.unresolved||data.missing.length||data.conflicts.length;
  const items=bar(control("导出对照 JSON",()=>download(data,"需求与评价行")));
  panel.append(bar(reportElement("strong","已关联 "+mapped.size+" 行评价"),
    "保留原表 "+data.original_rows+" 行",
    "关联变量 "+data.links.filter(l=>l.variable).length+" 项",
    "待处理 "+unresolved.length+" 项"),items,error);
  if(body){
    const check=()=>{
      if(JSON.stringify(wizardInput())!==JSON.stringify(body))
        throw Error("当前镜头、需求或优化方案已有变化，请重新生成。");
    };
    const evaluate=control("复算草案",notice(error,async()=>{
      check();
      const input={lens:body.lens,args:{...body.args,evaluate:true}};
      await queueCalculation("merit_wizard",input,result=>{
        record={name:"merit_wizard",...input,result};
        $("download").disabled=false;
        if(!$("workspaceInfo").open)meritWizardPanel(result,body);
        status(result.evaluation_error?"草案复算失败，详见计算记录":"草案复算完成 · 尚未修改工作方案");
      });
      if(evaluate.isConnected)$("workspaceInfo").close();
    }));
    const edit=control(partial?"审阅已映射部分":"送入评价函数编辑器",notice(error,async()=>{
      check();
      $("workspaceInfo").close();
      openPlan("optimize","merit",structuredClone(plan),true);
      $("planTitle").textContent=partial?"部分需求未映射 · 请核对后保留":"需求生成的评价表 · 尚未保存";
    }));
    if(plan){
      items.prepend(evaluate);
      if(mapped.size||data.links.some(l=>l.variable))items.prepend(edit);
    }
    items.append(control("修订需求",reviewCurrentRequirements));
    panel.append(reportElement("p","送入编辑器后可补充约束，点击「保留参数」或「执行」后生效。"));
  }else{
    items.append(control("按当前工程重新生成",()=>guard(startMeritWizard)));
    panel.append(reportElement("p","以下结果来自当时的镜头和需求。要修改当前方案，请先按当前工程重新生成。"));
  }
  for(const warning of [data.plan_error,data.evaluation_error,...data.conflicts,...data.missing]){
    if(warning){
      const warningLine=reportElement("p",warning);
      warningLine.className="error";
      panel.append(warningLine);
    }
  }
  panel.append(reportElement("p","半场角 "+sampling.fields_deg.join(" / ")+"°　谱线 "+
    sampling.wavelengths_nm.join(" / ")+" nm　复算 "+sampling.rings+" 环　FFT "+sampling.grid));
  for(const note of data.notices)panel.append(reportElement("p",note));
  if(data.evaluation){
    const ev=data.evaluation;
    panel.append(bar(reportElement("strong",(ops.length?"草案评价值 ":"加权 RMS 平方 μm² ")+Number(ev.merit.toPrecision(8))),
      ev.configurations.length+" 个结构",
      "已计算的硬约束超限 "+ev.violations.length+" 项"));
    if(ev.violations.length)panel.append(expandable("查看超限项",()=>ev.violations.join("\n")));
    if(partial)panel.append(reportElement("p","复算只覆盖当前表中的评价行及已有约束。未解决的要求仍需单独核对。"));
  }
  function value(r){
    if(r.parameter)return r.choices.length?r.choices.join(" / "):"["+[r.lower??"?",r.upper??"?"].join(", ")+"] "+r.unit;
    const extra=r.upper==null?"":(r.relation==="±"?" ± ":" 至 ")+r.upper;
    return (r.relation==="±"||r.relation==="range"?"":r.relation+" ")+
      (Array.isArray(r.value)?r.value.join(", "):r.value??"—")+extra+" "+r.unit;
  }
  function scope(r){
    return [r.scope,r.configuration,r.surface&&"S"+r.surface,r.field_number!=null?"F"+r.field_number:r.field_deg!=null?r.field_deg+"°":"",
      r.wavelength_nm&&r.wavelength_nm+" nm",r.frequency_lp_mm&&r.frequency_lp_mm+" lp/mm",
      r.inner_radius_mm!=null?"内半径 "+r.inner_radius_mm+" mm":"",r.outer_radius_mm!=null?"外半径 "+r.outer_radius_mm+" mm":"",
      r.diameter_mm!=null?boreLabel(r):""].filter(Boolean).join(" · ");
  }
  function outcome(l){
    if(l.reason)return l.reason;
    if(l.rows)return l.rows.map(i=>(i>data.original_rows?"新增":"复用")+" #"+i).join("、");
    if(l.variable)return l.action+"变量 #"+l.variable;
    return "镜头采样已包含";
  }
  opticalTable(panel,"需求对照",["编号","指标或变量","工况","数值","性质","原文","处理结果"],
    data.links.map(l=>{
      const r=l.input,variable=l.kind==="variables";
      return [(variable?"变量 ":"指标 ")+l.number,variable?r.parameter:r.metric+" · "+r.name,scope(r),value(r),
        variable?"":({hard:"硬约束",target:"目标",unspecified:"待确认"})[r.priority],r.source,outcome(l)];
    }));
  if(mapped.size&&plan)opticalTable(panel,"关联评价行",["行号","操作数","适用范围","关系","目标","权重","尺度","硬约束"],
    ops.flatMap((op,i)=>mapped.has(i+1)?[[i+1,op.metric,scope(op)||"全部适用工况",op.relation,
      op.target,op.weight,op.scale,op.hard?"是":"否"]]:[]));
  if(data.evaluation)opticalTable(panel,"逐工况复算",["结构","评价行","操作数","范围","实测值","单位","目标","残差","平方贡献","判定"],
    data.evaluation.configurations.flatMap(c=>c.operands.map(r=>[c.name,r.number,r.metric,r.source_scope?r.scope+" · "+r.source_scope:r.scope,r.value,r.unit,
      r.relation+" "+r.target,r.residual,r.contribution,r.applicable===false?"轴向分离":r.violated?"超限":r.hard?"满足":ops[r.number-1].weight?"目标":"监视"])));
  if(plan)panel.append(reportElement("p","基准最低通光比例 "+plan.limits.min_ray_fraction+"，各附加结构沿用原有限值或单独设置。"));
  if(plan?.variables.length)opticalTable(panel,"共享变量",["行号","面","参数","下限","上限"],
    plan.variables.map((v,i)=>[i+1,v.surface,v.parameter,v.lower,v.upper]));
  panel.append(expandable("需求原文",()=>data.source_text));
  if(plan)panel.append(expandable("完整草案 · 含原有操作数、变量与结构",()=>JSON.stringify(plan,null,2)));
}

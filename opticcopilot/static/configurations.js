"use strict";

const surfaceParams = [
  ["radius","曲率半径 mm"], ["gap","间隔 mm"], ["conic","圆锥系数"], ["clear","通光半径 mm"],
  ...Array.from({length:8},(_,i)=>["a"+(i+3),"A"+(i+3)])
];

function parameterPicker(container,current,item,select) {
  const surface=select(container,current.surfaces.map((_,i)=>[i+1,"面 "+(i+1)]),item.surface,"面号");
  const key=select(container,surfaceParams,item.parameter,"参数");
  return ()=>({surface:+surface.value,parameter:key.value});
}

function hasDesignVariables(plan) {
  return !!plan?.variables?.length || !!plan?.limits?.configurations?.some(c=>
    c.offsets?.some(o=>o.lower!=null && o.upper!=null));
}

function editConfigurations(current, configs, number, select, action) {
  const box=$("configs");
  box.replaceChildren();
  $("configSection").open=action==="configurations" || !!configs.length;
  const aperture=$("apertureType").selectedOptions[0].text;
  function refreshSources() {
    for(const s of box.children) for(const row of s.changes.children) row.refreshSources();
  }
  function add(spec) {
    const section=document.createElement("section");
    section.className="configuration";
    const name=document.createElement("input");
    name.value=spec.name; name.required=true; name.maxLength=60;
    name.setAttribute("aria-label","结构名");
    section.label=()=>name.value.trim();
    name.oninput=refreshSources;
    const grid=document.createElement("div"), offsets=document.createElement("div");
    section.changes=offsets;
    grid.className="controls";
    const fields=[
      ["weight","权重"],["object_distance_mm","物距 mm"],["aperture",aperture],
      ["temperature_c","温度 °C"],["pressure_atm","压力 atm"],["expansion_ppm_k","整体热膨胀 ppm/K"],
      ["efl_mm","目标焦距 mm"],["efl_tolerance_mm","焦距公差 ±mm"],["max_rms_um","RMS 上限 μm"],
      ["min_ray_fraction","通光比例下限"],["max_distortion_pct","畸变上限 %"],
      ["min_mtf","T/S MTF 下限"],["frequency_lp_mm","频率 lp/mm"]
    ];
    const inputs=fields.map(([k,label])=>[k,number(grid,label,spec[k],k==="weight")]);
    for(const input of grid.querySelectorAll("input")) input.placeholder="继承基准";
    grid.children[5].querySelector("input").placeholder="不缩放";
    if(current.aperture_type==="float_by_stop_size") grid.children[2].hidden=true;
    function addOffset(o) {
      const row=bar(), group=o.group_end!=null;
      row.classList.add("configOffset");
      let parameter;
      if(group) {
        const faces=current.surfaces.slice(1).map((_,i)=>[i+2,"S"+(i+2)]);
        row.append("镜组");
        const start=select(row,faces,o.surface,"镜组首面");
        row.append("至");
        const end=select(row,faces,o.group_end,"镜组末面");
        parameter=()=>({surface:+start.value,parameter:"gap",group_end:+end.value});
      } else parameter=parameterPicker(row,current,o,select);
      const mode=select(row,[["fixed","固定"],["variable","独立变量"],["pickup","跨结构拾取"]],
        o.pickup?"pickup":o.lower!=null?"variable":"fixed","增量方式");
      const delta=number(row,"增量",o.delta,true);
      const label=row.lastChild.firstChild;
      const bounds=bar(), link=bar();
      const lower=number(bounds,"下限",o.lower,true), upper=number(bounds,"上限",o.upper,true);
      const source=select(link,[],"","来源结构");
      const factor=number(link,"倍率",o.factor??1,true);
      let origin=null, pending=o.pickup?.trim();
      source.onchange=()=>{origin=source.selectedOptions[0]?.source; pending=null;};
      row.refreshSources=()=>{
        const options=[...box.children].filter(c=>c!==section);
        if(pending) origin=options.find(c=>c.label()===pending);
        if(origin) pending=null;
        source.replaceChildren(new Option("选择来源结构",""));
        for(const c of options) {
          const op=new Option(c.label(),c.label());
          op.source=c;
          source.add(op);
          if(c===origin) op.selected=true;
        }
      };
      mode.onchange=()=>{
        label.textContent=mode.value==="pickup"?"附加偏移":group?"平移 mm":"增量";
        for(const [part,key] of [[bounds,"variable"],[link,"pickup"]]){
          part.hidden=mode.value!==key;
          for(const input of part.querySelectorAll("input,select")) input.disabled=part.hidden;
        }
      };
      row.append(bounds,link,control("移除",()=>row.remove()));
      mode.onchange();
      row.valueOfOffset=()=>({...parameter(),delta:delta(),
        ...(mode.value==="variable"?{lower:lower(),upper:upper()}:{}),
        ...(mode.value==="pickup"?{pickup:source.value,factor:factor()}:{}),
      });
      offsets.append(row);
      row.refreshSources();
    }
    for(const offset of spec.offsets??[]) addOffset(offset);
    section.values=()=>({
      ...Object.fromEntries(inputs.map(([k,get])=>[k,get()])),name:section.label(),
      offsets:Array.from(offsets.children,row=>row.valueOfOffset())
    });
    section.append(bar("结构",name,
      control("＋ 参数增量",()=>addOffset({surface:selected+1,parameter:"gap",delta:0})),
      control("＋ 镜组平移",()=>addOffset({surface:Math.max(2,selected+1),parameter:"gap",group_end:current.surfaces.length,delta:0})),
      control("上移",()=>{if(section.previousElementSibling) box.insertBefore(section,section.previousElementSibling);}),
      control("下移",()=>{if(section.nextElementSibling) box.insertBefore(section.nextElementSibling,section);}),
      control("复制",()=>add({...section.values(),name:name.value+" 副本"})),
      control("删除",()=>{section.remove(); refreshSources();})),grid,offsets);
    box.append(section);
    refreshSources();
  }
  configs.forEach(add);
  $("addConfig").onclick=()=>add({name:"结构 "+(box.children.length+2),weight:1});
  return ()=>Array.from(box.children,s=>s.values());
}

function editCompensation(current,plan,number,select,action) {
  const panel=$("compensation");
  panel.hidden=false;
  const enable=document.createElement("input"),save=document.createElement("input");
  enable.type=save.type="checkbox";
  enable.checked=!!plan.compensator || action==="compensator";
  save.checked=plan.keep_samples ?? true;
  const choice=document.createElement("label"), keep=document.createElement("label");
  choice.append(enable,"启用装调补偿");
  keep.append(save,"保留逐件数据与 CSV");
  const options=bar();
  const c=plan.compensator ?? {surface:current.surfaces.length,parameter:"gap",steps:4};
  const parameter=parameterPicker(options,current,c,select);
  const span=number(options,"调节范围 ±",c.span,true), steps=number(options,"单侧步数",c.steps,true,true);
  const description=document.createElement("p");
  description.textContent="同一工件在所有结构中共用一个调节量。组号 0 独立抽样，绝对组号相同共用随机量，负号反向。";
  panel.replaceChildren(bar(choice,keep),options,description);
  enable.onchange=()=>{
    options.hidden=!enable.checked;
    for (const el of options.querySelectorAll("select,input")) el.disabled=!enable.checked;
  };
  enable.onchange();
  return ()=>({keep_samples:save.checked,
    compensator:enable.checked ? {...parameter(),span:span(),steps:steps()} : null});
}

function configurationReport(before,after) {
  if (!after.configurations) return;
  const states=after.configurations;
  const panel=$("diagnostic");
  panel.append("逐结构复核 · 每一项硬约束分别判断");
  analysisTable(["结构","权重","原评价值","评价值","加权 RMS μm","判定"],states.map((s,i)=>[
    s.name,s.weight,fmt(before?.configurations[i].merit,6),fmt(s.merit,6),fmt(s.weighted_rms_um,5),
    s.violations.join("，") || "通过"
  ]));
  const table=panel.lastElementChild;
  const pick=document.createElement("select");
  states.forEach((s,i)=>pick.add(new Option(s.name,i)));
  const detail=document.createElement("div");
  const save=control("导出此结构",()=>{
    const s=states[+pick.value];
    download(s.lens,s.lens.name+"-"+s.name);
  });
  const csv=control("导出全结构 CSV",()=>saveTableCsv("逐结构复核",
    ["结构","权重","评价值","目标焦距 mm","焦距容差 mm",...lineColumns,"超限"],
    states.flatMap(s=>lineRows(s).map(row=>[s.name,s.weight,s.merit,s.efl_target,s.efl_tolerance,...row,s.violations.join("，")]))));
  table.after(bar("查看结构",pick,save,csv),detail);
  pick.onchange=()=>{
    const s=states[+pick.value],old=before?.configurations[+pick.value];
    detail.replaceChildren();
    const limits=s.requirements??{};
    detail.append(bar("通光 ≥ "+limits.min_ray_fraction,
      limits.max_rms_um!=null?"RMS ≤ "+limits.max_rms_um+" μm":"",
      limits.max_distortion_pct!=null?"畸变 ≤ "+limits.max_distortion_pct+"%":"",
      limits.min_mtf!=null?"MTF ≥ "+limits.min_mtf+" @ "+limits.frequency_lp_mm+" lp/mm":"",
      s.efl_target!=null?"焦距 "+s.efl_target+" ± "+s.efl_tolerance+" mm":""));
    if(s.offsets?.length) analysisTable(["参数 / 镜组","原增量","实际增量","下限","上限"],
      s.offsets.map((o,i)=>[o.group_end?"S"+o.surface+"–S"+o.group_end+" mm":"S"+o.surface+"."+o.parameter,
        old?.offsets?.[i]?.delta??"—",o.delta,o.lower??"—",o.upper??"—"]),detail);
    showLines(s,detail);
    if(s.operands.length) operandReport(old,s,detail);
  };
  pick.onchange();
}
const lineColumns=["λ nm","视场 °","EFL mm","入瞳 mm","RMS μm","到达","发射","通量","畸变 %","lp/mm","MTF T","MTF S"];
function lineRows(s) {
  return s.lines.flatMap(l=>l.fields.map(f=>[l.wavelength_nm,f.field_deg,l.efl_mm,l.epd_mm,
    f.rms_um,f.arrived,f.launched,f.mean_intensity,f.distortion_pct,f.mtf?.T.at_lp_mm,
    f.mtf?.T.value,f.mtf?.S.value]));
}
function showLines(s,detail) {
  analysisTable(lineColumns,lineRows(s).map(row=>row.map(n=>n==null?"—":+n.toPrecision(7))),detail);
}
function operandReport(a,b,container) {
  analysisTable(["行","指标","条件","要求","原值","复核值","平方贡献"],
    b.operands.map((v,i)=>[v.number,metrics[v.metric],v.scope,
      v.relation+" "+v.target+(v.hard?" *":""),fmt(a?.operands[i].value,6),
      fmt(v.value,6)+(v.violated?" 超限":""),fmt(v.contribution,6)]),container);
}

function toleranceReport(data,entry) {
  const panel=$("diagnostic");
  const limits=entry.args.limits;
  if(data.frozen_solves?.length) panel.append(bar("固定名义解 · "+data.frozen_solves.map(r=>"S"+r.surface+"."+r.parameter).join("、")));
  if (limits.max_rms_um==null && limits.min_mtf==null && limits.max_distortion_pct==null &&
      limits.efl_mm==null && !limits.field_rms?.length && !limits.operands?.some(o=>o.hard) &&
      !limits.configurations?.some(c=>[c.efl_mm,c.max_rms_um,c.min_mtf,c.max_distortion_pct].some(v=>v!=null)))
    panel.append(bar("本次仅按几何有效性与通光比例判定，未设置像质硬约束。"));
  if (data.wilson95) panel.append("　Wilson 95% 区间 "+data.wilson95.map(x=>fmt(x*100,2)+"%").join(" – "));
  if (entry.args.compensator) {
    panel.append(bar("未调节时合格 "+data.raw_passed+" 件，未知 "+data.raw_unknown+
      " 件。补偿后由超差转为合格 "+data.rescued+" 件。存在未确定调节点的样本 "+data.incomplete_searches+" 件。"));
    if (data.adjustments) analysisTable(["所选调节量","工件数"],
      data.adjustments.values.map((v,i)=>[v.toPrecision(6),data.adjustments.counts[i]]));
  }
  if (data.histogram) chart("累计频率 / 评价函数分组上界",data.histogram.edges.slice(1),
    [{name:"有数值的样本",y:data.histogram.cdf}]);
  const index=document.createElement("input");
  Object.assign(index,{type:"number",min:1,max:data.trials,step:1,value:1});
  const replay=control("复算此件",()=>guard(()=>{
    if (!index.checkValidity() || !index.value) throw Error("请输入有效样本号。");
    const args={plan:entry.args,sample:+index.value};
    const body={lens:entry.lens,args};
    return queueCalculation("tolerance_replay",body,data=>{
      record={name:"tolerance_replay",...body,result:data};
      $("download").disabled=false;
      studyResult("tolerance_replay",data);
      status("已复算样本 "+data.sample);
    });
  }));
  panel.append(bar("样本号",index,replay));
  if (!data.samples) return;
  const labels=entry.args.deviations.map(d=>"S"+d.surface+" "+d.parameter+" Δ");
  const header=["样本","原状态","状态","补偿量","原评价值","评价值","RMS μm","未知调节点",...labels,"首项超限或错误"];
  const fields=r=>[r.sample,r.raw_state,r.state,r.shift,r.raw_merit,r.merit,r.rms_um,r.missing_positions,...r.errors,r.reason||r.error];
  const csv=control("导出逐件 CSV",()=>saveTableCsv(entry.lens.name+"-公差",header,data.samples.map(fields)));
  const filter=document.createElement("select");
  for (const [key,title] of Object.entries({all:"全部",pass:"合格",fail:"超差",invalid:"几何无效",unknown:"未确定"}))
    filter.add(new Option(title,key));
  let page=0;
  const table=document.createElement("div"),position=document.createElement("span");
  const prev=control("上一页",()=>{page--;draw();}), next=control("下一页",()=>{page++;draw();});
  function draw() {
    const rows=filter.value==="all"?data.samples:data.samples.filter(r=>r.state===filter.value);
    table.replaceChildren();
    position.textContent="第 "+(page+1)+" 页 · "+rows.length+" 件";
    prev.disabled=page===0;
    next.disabled=(page+1)*40>=rows.length;
    analysisTable(header,rows.slice(page*40,(page+1)*40).map(r=>fields(r).map(v=>typeof v==="number"?+v.toPrecision(7):v??"—")),table);
    for (const row of table.querySelectorAll("tbody tr")) row.onclick=()=>{index.value=row.cells[0].textContent;};
  }
  filter.onchange=()=>{page=0;draw();};
  panel.append(bar(filter,prev,position,next,csv),table);
  draw();
}
function replayReport(data,entry) {
  const panel=$("diagnostic");
  panel.append("样本 "+data.sample+" · "+data.state+"　"+(data.error || data.reason || ""));
  analysisTable(["面","参数","制造偏差"],entry.args.plan.deviations.map((d,i)=>[d.surface,d.parameter,data.errors[i]]));
  const actions=bar(control("导出复算数据",()=>download(data,"样本-"+data.sample)));
  if(data.unadjusted) actions.append(control("未调节镜头",()=>download(data.unadjusted,"制造样本-"+data.sample)));
  if(data.adjusted) actions.append(control("调节后镜头",()=>download(data.adjusted,"调节样本-"+data.sample)));
  panel.append(actions);
  if (data.positions) {
    const points=[...data.positions].sort((a,b)=>a.shift-b.shift);
    if (points.length>1) chart("评价函数 / 补偿量",points.map(p=>p.shift),
      [{name:"调节曲线",y:points.map(p=>p.merit??null)}]);
    analysisTable(["调节量","状态","评价值","RMS μm","错误"],points.map(p=>[
      p.shift+(p.shift===data.shift?" ✓":""),p.state,fmt(p.merit,6),fmt(p.rms_um,6),p.error||p.reason||""
    ]));
  }
  if (data.report?.configurations) configurationReport(data.raw_report,data.report);
  else if (data.report) {
    showLines(data.report,panel);
    if (data.report.operands.length) operandReport(data.raw_report,data.report,panel);
    panel.append(data.report.violations.join("，"));
  }
}

function zoomDialog() {
  const limits=handLimits(), configs=limits.configurations??[];
  if(!configs.length) {
    openPlan("optimize","configurations");
    $("planError").textContent="请先添加机械位置，保留参数后再打开变焦行程。";
    return;
  }
  const panel=info("变焦行程 · 机械位置扫描");
  const form=document.createElement("form"), path=bar();
  panel.append(form);
  const positions=["基准",...configs.map(c=>c.name.trim())];
  for(const name of positions){
    const choice=document.createElement("input"), label=document.createElement("label");
    choice.type="checkbox";
    choice.value=name;
    choice.checked=true;
    label.append(choice,name);
    path.append(label);
  }
  form.innerHTML=`<p>按多重结构表顺序扫描所选位置。只改变空气间隔、镜组位置与孔径。固定基准光学解，端点使用结构限值，中间点使用共用限值。</p>
    <div class="controls">
      <label>每段等分数<input type="number" name="intervals" min="2" max="100" value="8" required></label>
      <label>光瞳环数<input type="number" name="rings" min="2" max="64" required></label>
      <label>MTF 观测频率 lp/mm<input type="number" name="frequency" min="0" step="any" required></label>
      <label>最小空气间隙 mm<input type="number" name="clearance" value="0" min="0" step="any" required></label>
      <label>近轴焦面偏差上限 ±mm<input type="number" name="focusError" min="0" step="any" placeholder="不限"></label>
    </div><p class="error" role="alert"></p><button class="primary">扫描行程</button>`;
  form.prepend(path);
  const f=form.elements;
  f.rings.value=$("rings").value;
  f.frequency.value=$("frequency").value;
  form.onsubmit=e=>{
    e.preventDefault();
    const selectedPositions=Array.from(path.querySelectorAll(":checked"),el=>el.value);
    if(selectedPositions.length<2 || +f.frequency.value<=0 || (f.focusError.value!=="" && +f.focusError.value<=0)){
      form.querySelector(".error").textContent="请选择至少两个位置，频率和已填写的焦面偏差上限必须为正。";
      return;
    }
    const args={limits,positions:selectedPositions,intervals:+f.intervals.value,rings:+f.rings.value,
      frequency_lp_mm:+f.frequency.value,min_clearance_mm:+f.clearance.value,
      max_focus_error_mm:f.focusError.value===""?null:+f.focusError.value};
    $("workspaceInfo").close();
    guard(()=>run("zoom_sweep",args));
  };
}

function zoomReport(data,entry) {
  const panel=$("diagnostic"), rows=data.samples, counts=data.counts;
  const label={pass:"通过",fail:"超限",unknown:"未确定",invalid:"几何无效"};
  const state=r=>[label[r.state],r.error,...r.violations].filter(Boolean).join(" · ");
  const x=rows.map(r=>r.position);
  panel.append(bar(data.positions.map((n,i)=>i+" "+n).join(" → ")),
    bar(data.rings+" 环 · 每段 "+data.intervals+" 等分 · "+Object.keys(label).map(k=>label[k]+" "+counts[k]).join("　")),
    "横轴为结构序号，段内按位移线性插值。只检查采样位置和相邻面的公共通光口径。");
  const columns=["位置","最小空气间隙 mm","面号","径向高度 mm","最大焦面偏差绝对值 mm",
    "最大 RMS μm","最低通光比例","最低 MTF","判定"];
  const values=rows.map(r=>[r.position,r.clearance?.mm,r.clearance?.surface,r.clearance?.height_mm,
    r.worst_focus_mm,r.worst_rms_um,r.min_ray_fraction,r.min_mtf,state(r)]);
  const fields=r=>(r.fields??[]).map(f=>[r.position,f.wavelength_nm,f.field_deg,f.efl_mm,
    r.focus_error_mm[data.wavelengths_nm.indexOf(f.wavelength_nm)],f.rms_um,f.arrived,f.launched,
    data.frequency_lp_mm,f.mtf_t,f.mtf_s]);
  const header=["位置","波长 nm","视场 °","EFL mm","近轴焦面偏差 mm","RMS μm","到达","发射","lp/mm","MTF T","MTF S"];
  panel.append(bar(control("行程 CSV",()=>saveTableCsv("变焦行程",columns,values)),
    control("逐色逐场 CSV",()=>saveTableCsv("变焦像质",header,rows.flatMap(fields))),
    control("完整数据",()=>download(entry,"变焦行程"))));
  const picker=document.createElement("select"),detail=document.createElement("div");
  rows.forEach((r,i)=>picker.add(new Option(+r.position.toFixed(4)+" · "+label[r.state],i)));
  const rounded=row=>row.map(v=>typeof v==="number"?+v.toPrecision(7):v??"—");
  picker.onchange=()=>{
    const r=rows[+picker.value];
    detail.replaceChildren(bar(state(r)));
    if(r.gaps_mm) detail.append(bar("面后间隔 mm",r.gaps_mm.map((g,i)=>"S"+(i+1)+" "+(+g.toPrecision(7))).join("　")));
    if(r.fields) analysisTable(header,fields(r).map(rounded),detail);
  };
  panel.append(bar("采样位置",picker),detail);
  picker.onchange();
  chart("近轴焦面相对像面位置 / mm",x,data.wavelengths_nm.map((w,i)=>({
    name:w+" nm",y:rows.map(r=>r.focus_error_mm?.[i]??null)})));
  chart("全视场最大 RMS / μm",x,[{name:"最大值",y:rows.map(r=>r.worst_rms_um??null)}]);
  chart("通光与像质",x,[{name:"最低通光比例",y:rows.map(r=>r.min_ray_fraction??null)},
    {name:"最低 T/S MTF · "+data.frequency_lp_mm+" lp/mm",y:rows.map(r=>r.min_mtf??null)}]);
  chart("最小空气间隙 / mm",x,[{name:"含像面",y:rows.map(r=>r.clearance?.mm??null)}]);
  analysisTable(columns,values.map(rounded));
}

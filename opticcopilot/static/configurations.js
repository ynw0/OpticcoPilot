"use strict";

const surfaceParams = [
  ["radius","曲率半径 mm"], ["gap","间隔 mm"], ["conic","圆锥系数"], ["clear","通光半径 mm"],
  ...Array.from({length:8},(_,i)=>["a"+(i+3),"A"+(i+3)])
];

const decenterTiltParams = [
  ["decenter_x_mm","面偏心 X mm"], ["decenter_y_mm","面偏心 Y mm"],
  ["tilt_x_deg","面倾斜 X °"], ["tilt_y_deg","面倾斜 Y °"], ["tilt_z_deg","面旋转 Z °"],
];
const engineeringTolParams = [
  ...decenterTiltParams,
  ["wedge_x_mm","X 楔形/跳动 mm"], ["wedge_y_mm","Y 楔形/跳动 mm"],
  ["element_decenter_x_mm","元件偏心 X mm (TEDX)"], ["element_decenter_y_mm","元件偏心 Y mm (TEDY)"],
  ["element_tilt_x_deg","元件倾斜 X ° (TETX)"], ["element_tilt_y_deg","元件倾斜 Y ° (TETY)"],
  ["irregularity_fringes","面形不规则度 光圈 (TIRR)"], ["zernike_mm","Zernike 矢高 mm (TEZI)"],
  ["index_nd","折射率熔炼 Δnd"], ["abbe_vd_pct","阿贝数熔炼 ΔVd %"],
];
function parameterLabel(key) {
  const names={gap:"面后间隔",conic:"圆锥系数",radius:"曲率半径",radius_x:"X 旋转半径",clear:"通光半径"};
  const unit=key==="conic"?"":key.startsWith("a")?" mm^"+(1-Number(key.slice(1))):" mm";
  return (names[key]||key.toUpperCase())+unit;
}
function designParams(s) {
  if (["qbfs","qcon"].includes(s?.surface_type)) {
    return [...surfaceParams.slice(0,4),...qKeys.map(k=>[k,k.toUpperCase()+" mm"])];
  }
  if(s?.surface_type!=="toroidal")return surfaceParams;
  return [["radius","Y 基圆半径 mm"],["radius_x","X 旋转半径 mm"],
    ...surfaceParams.slice(1,4),...[2,4,6,8,10,12,14].map(n=>["a"+n,"Y · "+parameterLabel("a"+n)])];
}
function linkedParams(s) {
  if(s?.surface_type==="coordinate_break")return [];
  if(["qbfs","qcon","polynomial","zernike"].includes(s?.surface_type))return surfaceParams.slice(0,4);
  return designParams(s);
}
function toleranceParams(s) {
  return [...designParams(s), ...engineeringTolParams];
}
function compensatorParams(s) {
  return [...designParams(s), ...decenterTiltParams];
}
function toleranceParameter(container,current,surface,value,select,forComp=false) {
  const choices=()=>forComp?compensatorParams(current.surfaces[+surface.value-1]):toleranceParams(current.surfaces[+surface.value-1]);
  const key=select(container,choices(),value,"参数");
  surface.addEventListener("change",()=>{
    const previous=key.value;
    const params=choices();
    key.replaceChildren(...params.map(([k,name])=>new Option(name,k)));
    key.value=params.some(([k])=>k===previous)?previous:"gap";
  });
  return key;
}
function designParameter(container,current,surface,value,select,options=designParams) {
  const choices=()=>options(current.surfaces[+surface.value-1]);
  const key=select(container,choices(),value,"参数");
  surface.addEventListener("change",()=>{
    const previous=key.value;
    const params=choices();
    key.replaceChildren(...params.map(([k,name])=>new Option(name,k)));
    key.value=params.some(([k])=>k===previous)?previous:"gap";
  });
  return key;
}

function parameterPicker(container,current,item,select,compensator=false) {
  const surface=select(container,current.surfaces.map((_,i)=>[i+1,"面 "+(i+1)]),item.surface,"面号");
  const key=compensator?toleranceParameter(container,current,surface,item.parameter,select,true):
    designParameter(container,current,surface,item.parameter,select,linkedParams);
  return ()=>({surface:+surface.value,parameter:key.value});
}

function hasDesignVariables(plan) {
  return !!plan?.stages?.glass_surfaces?.length || !!plan?.stages?.asphere_surfaces?.length ||
    !!plan?.variables?.length || !!plan?.limits?.configurations?.some(c=>
    c.offsets?.some(o=>o.lower!=null && o.upper!=null));
}

function editConfigurations(current, configs, number, select, action) {
  const box=$("configs");
  box.replaceChildren();
  $("configSection").open=action==="configurations" || !!configs.length;
  const aperture=$("apertureType").selectedOptions[0].text;
  function refreshSources() {
    for(const s of box.children) for(const row of s.changes.children) row.refreshSources();
    for(const row of $("operands").rows) row.refreshConfigs?.();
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
      control("删除",()=>{
        const dependent=Array.from($("operands").rows).find(row=>row.referencesConfig(section));
        if(dependent){
          $("planError").textContent="评价函数第 "+(dependent.sectionRowIndex+1)+" 行正在使用此结构，请先修改适用结构。";
          return;
        }
        section.remove();
        $("planError").textContent="";
        refreshSources();
      })),grid,offsets);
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
  const existing = plan.compensators?.length ? plan.compensators : (plan.compensator ? [plan.compensator] : []);
  const enable=document.createElement("input"),save=document.createElement("input");
  enable.type=save.type="checkbox";
  enable.checked=existing.length>0 || action==="compensator";
  save.checked=plan.keep_samples ?? true;
  const choice=document.createElement("label"), keep=document.createElement("label");
  choice.append(enable,"启用装调补偿（支持多补偿器有界调节）");
  keep.append(save,"保留逐件数据与 CSV");
  const list=document.createElement("div");
  const addBtn=control("＋ 添加补偿器",()=>addComp({surface:current.surfaces.length,parameter:"gap",span:0.5,steps:4}));
  function addComp(c) {
    const row=bar();
    const parameter=parameterPicker(row,current,c,select,true);
    const spanVal=c.span ?? (c.lower!=null && c.upper!=null && Math.abs(c.lower+c.upper)<1e-12 ? c.upper : undefined);
    const span=number(row,"对称 ±",spanVal,false);
    const lo=number(row,"下限",spanVal==null?c.lower:undefined,false);
    const hi=number(row,"上限",spanVal==null?c.upper:undefined,false);
    const res=number(row,"分辨率",c.resolution,false);
    const steps=number(row,"步数",c.steps??4,true,true);
    const cfgInput=document.createElement("input");
    cfgInput.type="text"; cfgInput.size=8; cfgInput.placeholder="全结构共享";
    cfgInput.value=c.configuration??"";
    const cfgLabel=document.createElement("label");
    cfgLabel.append("结构 ",cfgInput);
    row.append(cfgLabel,control("移除",()=>row.remove()));
    row.readComp=()=>{
      const base=parameter();
      const sVal=span(), lVal=lo(), uVal=hi(), rVal=res(), stVal=steps();
      const cfg=cfgInput.value.trim()||null;
      const item={...base,steps:stVal};
      if(sVal!=null) item.span=sVal;
      else { item.lower=lVal; item.upper=uVal; }
      if(rVal!=null) item.resolution=rVal;
      if(cfg) item.configuration=cfg;
      return item;
    };
    list.append(row);
  }
  (existing.length ? existing : [{surface:current.surfaces.length,parameter:"gap",span:0.5,steps:4}]).forEach(addComp);
  const description=document.createElement("p");
  description.textContent="组号 0 独立抽样；同组号共用随机量（负号反向）。多补偿器按行程边界与分辨率联合装调；结构留空为工件共享调节。";
  const options=document.createElement("div");
  options.append(list,bar(addBtn));
  panel.replaceChildren(bar(choice,keep),options,description);
  enable.onchange=()=>{
    options.hidden=!enable.checked;
    for (const el of options.querySelectorAll("select,input,button")) el.disabled=!enable.checked;
  };
  enable.onchange();
  const getter = ()=>{
    if(!enable.checked) return {keep_samples:save.checked,compensator:null,compensators:[]};
    const items=Array.from(list.children,r=>r.readComp());
    if(items.length===1 && items[0].span!=null && !items[0].configuration && items[0].resolution==null)
      return {keep_samples:save.checked,compensator:items[0],compensators:[]};
    return {keep_samples:save.checked,compensator:null,compensators:items};
  };
  getter.replace = comps => {
    list.replaceChildren();
    if (comps?.length) {
      comps.forEach(addComp);
      enable.checked = true;
    } else {
      addComp({surface:current.surfaces.length,parameter:"gap",span:0.5,steps:4});
      enable.checked = false;
    }
    enable.onchange();
  };
  return getter;
}

function configurationReport(before,after,panel=$("diagnostic")) {
  if (!after.configurations) return;
  const states=after.configurations;
  panel.append("逐结构复核 · 每一项硬约束分别判断");
  analysisTable(["结构","权重","原评价值","评价值","加权 RMS μm","判定"],states.map((s,i)=>[
    s.name,s.weight,fmt(before?.configurations?.find(x=>x.name===s.name)?.merit,6),fmt(s.merit,6),fmt(s.weighted_rms_um,5),
    s.violations.join("，") || "通过"
  ]),panel);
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
  const operandCsv=control("导出全结构评价函数 CSV",()=>saveTableCsv("全结构评价函数",
    operandCsvHeader,states.flatMap(s=>operandCsvRows(before?.configurations?.find(x=>x.name===s.name),s))));
  operandCsv.disabled=!states.some(s=>s.operands?.length);
  table.after(bar("查看结构",pick,save,csv,operandCsv),detail);
  pick.onchange=()=>{
    const s=states[+pick.value],old=before?.configurations?.find(x=>x.name===s.name);
    detail.replaceChildren();
    const limits=s.requirements??{};
    detail.append(bar("通光 ≥ "+limits.min_ray_fraction,
      limits.max_rms_um!=null?"RMS ≤ "+limits.max_rms_um+" μm":"",
      limits.max_distortion_pct!=null?"畸变 ≤ "+limits.max_distortion_pct+"%":"",
      limits.min_mtf!=null?"MTF ≥ "+limits.min_mtf+" @ "+limits.frequency_lp_mm+" lp/mm":"",
      s.efl_target!=null?"焦距 "+s.efl_target+" ± "+s.efl_tolerance+" mm":""));
    if(s.offsets?.length) analysisTable(["参数 / 镜组","基准值","原增量","实际增量","结构值","下限","上限"],
      s.offsets.map((o,i)=>{
        const value=state=>o.group_end?"—":state.lens.surfaces[o.surface-1][o.parameter]??"∞";
        return [o.group_end?"S"+o.surface+"–S"+o.group_end+" mm":"S"+o.surface+" "+parameterLabel(o.parameter),
          value(states[0]),old?.offsets?.[i]?.delta??"—",o.delta,value(s),o.lower??"—",o.upper??"—"];
      }),detail);
    showLines(s,detail);
    if(s.operands.length) operandReport(old,s,detail);
  };
  pick.onchange();
}
const lineColumns=["λ nm","视场","EFL mm","入瞳 mm","RMS μm","到达","发射","通量","畸变 %","lp/mm","MTF T","MTF S",
  "RMS X μm","RMS Y μm","EFL X mm","EFL Y mm","BFL X mm","BFL Y mm"];
function lineRows(s) {
  return s.lines.flatMap(l=>l.fields.map(f=>[l.wavelength_nm,opticalFieldLabel(f),l.efl_mm,l.epd_mm,
    f.rms_um,f.arrived,f.launched,f.mean_intensity,f.distortion_pct,f.mtf?.T.at_lp_mm,
    f.mtf?.T.value,f.mtf?.S.value,f.rms_x_um,f.rms_y_um,
    ...["efl_mm","bfl_mm"].flatMap(k=>["x","y"].map(axis=>l.paraxial_axes?l.paraxial_axes[axis][k]:l[k]))]));
}
function showLines(s,detail) {
  analysisTable(lineColumns,lineRows(s).map(row=>row.map(n=>typeof n==="number"?+n.toPrecision(7):n??"—")),detail);
}
const operandCsvHeader=["结构","行号","指标","条件","关系","目标","原值","复核值","归一残差","平方贡献","硬约束状态","单位","原值来源","复核值来源","场号","视场 X","视场 Y","视场单位"];
function operandPairs(a,b) {
  const key=v=>JSON.stringify([v.number,v.metric,v.scope]);
  const originals=new Map();
  for(const v of a?.operands??[]){
    const id=key(v);
    if(!originals.has(id))originals.set(id,[]);
    originals.get(id).push(v);
  }
  return (b.operands??[]).map(v=>[originals.get(key(v))?.shift(),v]);
}
function operandCsvRows(a,b) {
  return operandPairs(a,b).map(([old,v])=>[
    b.name??"基准",v.number,v.metric,v.scope,v.relation,v.target,old?.value,v.value,
    v.residual,v.contribution,v.applicable===false?"轴向分离":v.hard===true?(v.violated===true?"超限":v.violated===false?"通过":"未判定"):
      v.hard===false?"非硬约束":"",
    v.unit,old?.source_scope,v.source_scope,v.field_number,v.field_x,v.field_deg,v.field_unit,
  ]);
}
function operandReport(a,b,container=$("diagnostic")) {
  const groups=new Map();
  let total=0;
  for(const v of b.operands??[]){
    if(!Number.isFinite(v.contribution))continue;
    const key="第 "+v.number+" 行 "+v.metric;
    groups.set(key,(groups.get(key)??0)+v.contribution);
    total+=v.contribution;
  }
  const parts=[];
  if(total>0){
    const [label,amount]=[...groups].sort((x,y)=>y[1]-x[1])[0];
    parts.push(label+" 占本表平方贡献 "+fmt(100*amount/total,1)+"%");
  }
  if(b.soft_residual_count)parts.push("软目标非零残差 "+b.soft_residual_count+" 项");
  if(!b.operands?.some(r=>r.hard))parts.push("本表未设硬约束行");
  if(parts.length)container.append(reportElement("p",parts.join(" · ")));
  container.append(bar(control("导出评价函数逐行 CSV",()=>saveTableCsv("评价函数-"+(b.name??"基准"),
    operandCsvHeader,operandCsvRows(a,b)))));
  analysisTable(["行","指标","条件","要求","原值","复核值","归一残差","平方贡献"],
    operandPairs(a,b).map(([old,v])=>[v.number,metrics[v.metric],v.scope+(v.source_scope?" · "+v.source_scope:""),
      v.relation+" "+v.target+(v.hard?" *":""),fmt(old?.value,6),
      v.applicable===false?"轴向分离":fmt(v.value,6)+(v.violated?" 超限":""),fmt(v.residual,6),fmt(v.contribution,6)]),container);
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
  const hasComp = !!entry.args.compensator || !!(entry.args.compensators?.length);
  if (hasComp) {
    panel.append(bar("未调节时合格 "+data.raw_passed+" 件，未知 "+data.raw_unknown+
      " 件。补偿后由超差转为合格 "+data.rescued+" 件。存在未确定调节点的样本 "+data.incomplete_searches+" 件。"));
    if (data.adjustments) analysisTable(["所选调节量","工件数"],
      data.adjustments.values.map((v,i)=>[v.toPrecision(6),data.adjustments.counts[i]]));
    if (data.compensator_summary?.length) analysisTable(
      ["补偿器","适用结构","行程","分辨率","最小","中位","最大","标准差"],
      data.compensator_summary.map(c=>[
        `S${c.surface}.${c.parameter}`, c.configuration??"共享", `[${c.bounds[0]}, ${c.bounds[1]}]`,
        c.resolution??"连续", fmt(c.min,6), fmt(c.median,6), fmt(c.max,6), fmt(c.std,6),
      ]),
    );
  }
  if (data.histogram) chart("累计频率 / 评价函数分组上界",data.histogram.edges.slice(1),
    [{name:"有数值的样本",y:data.histogram.cdf}]);
  if(data.error_statistics) errorStatisticsReport(data.error_statistics,entry.lens.name,panel);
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
  const fields=r=>[r.sample,r.raw_state,r.state,r.shifts?.length?r.shifts.map(v=>+v.toPrecision(5)).join(" / "):r.shift,r.raw_merit,r.merit,r.rms_um,r.missing_positions,...r.errors,r.reason||r.error];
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


function errorStatisticsReport(stats,name,panel) {
  const box=document.createElement("details");
  box.open=stats.mode==="covariance";
  const title=document.createElement("summary");
  title.textContent="制造误差抽样统计 · "+stats.count+" 件（含无效工件）";
  box.append(title);
  const labels=stats.parameters.map((p,i)=>(i+1)+" · S"+p.surface+"."+p.parameter);
  const mode={covariance:"协方差联合正态",groups:"分组相关误差",independent:"独立误差"};
  box.append(bar(mode[stats.mode],"样本协方差使用 n−1 分母；不足两件或零方差的相关系数不可定义。"));
  const f=v=>v==null?"—":+v.toPrecision(7);
  const rows=labels.map((label,i)=>[
    label,stats.target_mean[i],stats.sample_mean[i],
    stats.target_std[i],stats.sample_std?.[i]??null
  ]);
  const headers=["误差项","目标均值","样本均值","目标 σ","样本 σ"];
  analysisTable(headers,rows.map(r=>[r[0],...r.slice(1).map(f)]),box);
  const matrix=(heading,data)=>{
    const h=document.createElement("h4");h.textContent=heading;box.append(h);
    if(data) analysisTable(["误差项",...labels],labels.map((label,i)=>[label,...data[i].map(f)]),box);
    else box.append("不足两件，无法统计。");
  };
  matrix("目标协方差（参数单位乘积）",stats.target_covariance);
  matrix("样本协方差（参数单位乘积）",stats.sample_covariance);
  matrix("目标相关系数",stats.target_correlation);
  matrix("样本相关系数",stats.sample_correlation);
  box.append(bar(control("导出抽样统计 CSV",()=>saveTableCsv(name+"-抽样统计",["统计量","误差项","对应项","目标","样本"],[
    ...rows.flatMap(r=>[["均值",r[0],"",r[1],r[2]],["标准差",r[0],"",r[3],r[4]]]),
    ...labels.flatMap((a,i)=>labels.flatMap((b,j)=>[
      ["协方差",a,b,stats.target_covariance[i][j],stats.sample_covariance?.[i]?.[j]],
      ["相关系数",a,b,stats.target_correlation[i][j],stats.sample_correlation?.[i]?.[j]]
    ]))
  ]))));
  panel.append(box);
}

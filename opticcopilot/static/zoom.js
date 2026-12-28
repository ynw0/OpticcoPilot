"use strict";

const motionNames={linear:"线性",pchip:"保形三次",smoothstep:"平滑启停"};
const detectorNames={off:"固定",manual:"手动位移",rms:"实光线最小 RMS"};

function assemblyNumber(parent,title,value,step="any") {
  const input=document.createElement("input");
  input.type="number"; input.step=step; input.required=true; input.value=value??"";
  input.setAttribute("aria-label",title);
  parent.append(input);
  return input;
}

function assemblyInputs(form,saved,changed=()=>{}) {
  function assemblyTable(key,title,columns) {
    const div=form.querySelector("[data-"+key+"]");
    div.replaceChildren();
    const table=document.createElement("table"), header=table.createTHead().insertRow(), rows=table.createTBody();
    for(const [,name] of columns) header.insertCell().textContent=name;
    header.insertCell();
    function add(data={}) {
      const row=rows.insertRow();
      row.addEventListener("invalid",()=>{row.closest("details").open=true;},true);
      const inputs=columns.map(([field,name])=>[field,assemblyNumber(row.insertCell(),name,
        data[field]??(field==="radial_reserve_mm"?0:null),field==="surface"?"1":"any")]);
      row.insertCell().append(control("移除",()=>{row.remove();changed();}));
      row.values=()=>Object.fromEntries(inputs.map(([k,input])=>[k,input.valueAsNumber]));
    }
    div.append(control("＋ "+title,()=>{add();changed();}),table);
    for(const item of saved[key]??[]) add(item);
    return ()=>Array.from(rows.rows,row=>row.values());
  }
  const blanks=assemblyTable("blanks","镜片",[["surface","前表面号"],["diameter_mm","外径 mm"]]);
  const bores=assemblyTable("bores","镜筒段",[["start_mm","起点 Z mm"],["end_mm","终点 Z mm"],
    ["inner_diameter_mm","内径 mm"],["radial_reserve_mm","径向预留 mm"]]);
  return {blanks,bores};
}

function zoomDialog() {
  const limits=handLimits(), configs=limits.configurations??[];
  if(!configs.length) {
    openPlan("optimize","configurations");
    $("planError").textContent="请先添加机械位置，保留参数后再打开变焦行程。";
    return;
  }
  const saved=JSON.parse(savedPlans.get("zoom")??"{}");
  const panel=info("变焦行程 · 凸轮与像面补偿");
  const form=document.createElement("form");
  form.className="zoomSetup";
  panel.append(form);
  form.innerHTML=`<div class="bar">
    <label>运动曲线 <select name="motion"></select></label>
    <label>像面补偿 <select name="detector"></select></label>
    <label><input type="checkbox" name="useAngle"> 按凸轮转角</label>
  </div>
  <p>按结构表顺序扫描。正位移朝像方，节点用结构限值，段内用共用限值。</p>
  <table><thead><tr><th>扫描</th><th>位置</th><th>凸轮转角 °</th><th>像面补偿 mm</th></tr></thead><tbody></tbody></table>
  <div class="bar" data-auto><label>像面行程 ±mm <input name="stroke" type="number" step="any" required></label>只在节点求共同最佳像面，段内按所选曲线运动。</div>
  <div class="controls">
    <label>每段等分数<input type="number" name="intervals" min="2" max="100" required></label>
    <label>光瞳环数<input type="number" name="rings" min="2" max="64" required></label>
    <label>MTF 观测频率 lp/mm<input type="number" name="frequency" min="0" step="any" required></label>
    <label>最小空气间隙 mm<input type="number" name="clearance" min="0" step="any" required></label>
    <label>近轴焦面偏差上限 ±mm<input type="number" name="focusError" min="0" step="any" placeholder="不限"></label>
  </div>
  <label><input type="checkbox" name="adaptive"> 自适应加密</label>
  <section data-adaptive><p>中点偏离端点线性预测超过下列阈值，或判定状态变化时继续平分。</p><div class="controls"></div></section>
  <details><summary>镜片外径与固定镜筒</summary>
    <p>首面顶点 Z = 0 mm。通光口径外按等高平台计算。只检查表中填入的镜片及筒段。</p>
    <div data-blanks></div><div data-bores></div>
  </details>
  <p class="error" role="alert"></p>
  <div class="bar"><button value="save">保留设置</button><button value="run" class="primary">扫描行程</button></div>`;
  const f=form.elements, error=form.querySelector(".error");
  for(const [key,title] of Object.entries(motionNames)) f.motion.add(new Option(title,key));
  for(const [key,title] of Object.entries(detectorNames)) f.detector.add(new Option(title,key));
  f.motion.value=saved.interpolation??"linear";
  f.detector.value=saved.compensation??"off";
  f.useAngle.checked=!!saved.angles_deg;
  f.stroke.value=saved.stroke_mm??"";
  f.intervals.value=saved.intervals??8;
  f.rings.value=saved.rings??$("rings").value;
  f.frequency.value=saved.frequency_lp_mm??$("frequency").value;
  f.clearance.value=saved.min_clearance_mm??0;
  f.focusError.value=saved.max_focus_error_mm??"";
  f.adaptive.checked=!!saved.adaptive;
  const positions=["基准",...configs.map(c=>c.name.trim())], body=form.querySelector("tbody");
  const stations=positions.map(name=>{
    const i=saved.positions?.indexOf(name)??-1, tr=body.insertRow();
    const on=document.createElement("input");
    on.type="checkbox"; on.checked=!saved.positions || i>=0; on.setAttribute("aria-label",name);
    tr.insertCell().append(on);
    tr.insertCell().textContent=name;
    const angle=assemblyNumber(tr.insertCell(),name+" 转角",saved.angles_deg?.[i]);
    const shift=assemblyNumber(tr.insertCell(),name+" 像面补偿",saved.shifts_mm?.[i]??0);
    return {name,on,angle,shift};
  });
  if(saved.positions?.some(name=>!positions.includes(name)))
    error.textContent="原扫描位置有更名或删除，请核对选中位置和节点数值。";
  const refine=form.querySelector("[data-adaptive]");
  const adaptiveFields=[
    ["depth","最大层数",3],["extra_samples","加点预算",128],["focus_mm","焦面 mm",0.01],
    ["clearance_mm","间隙 mm",0.01],["rms_um","RMS μm",1],["mtf","MTF",0.02],["ray_fraction","通光比例",0.02]
  ].map(([key,title,value],i)=>{
    const label=document.createElement("label");
    label.textContent=title;
    refine.querySelector(".controls").append(label);
    return [key,assemblyNumber(label,title,saved.adaptive?.[key]??value,i<2?"1":"any")];
  });
  function update() {
    for(const {on,angle,shift} of stations){
      angle.disabled=!on.checked || !f.useAngle.checked;
      shift.disabled=!on.checked || f.detector.value!=="manual";
    }
    form.querySelector("[data-auto]").hidden=f.stroke.disabled=f.detector.value!=="rms";
    refine.hidden=!f.adaptive.checked;
    for(const [,input] of adaptiveFields) input.disabled=refine.hidden;
  }
  form.onchange=update;
  update();
  const {blanks,bores}=assemblyInputs(form,saved);
  form.querySelector("details").open=!!(saved.blanks?.length||saved.bores?.length);
  form.onsubmit=async event=>{
    event.preventDefault();
    const chosen=stations.filter(s=>s.on.checked);
    const args={limits,positions:chosen.map(s=>s.name),intervals:+f.intervals.value,rings:+f.rings.value,
      frequency_lp_mm:+f.frequency.value,min_clearance_mm:+f.clearance.value,
      max_focus_error_mm:f.focusError.value===""?null:+f.focusError.value,
      interpolation:f.motion.value,compensation:f.detector.value,
      angles_deg:f.useAngle.checked?chosen.map(s=>s.angle.valueAsNumber):null,
      shifts_mm:f.detector.value==="manual"?chosen.map(s=>s.shift.valueAsNumber):null,
      stroke_mm:f.detector.value==="rms"?f.stroke.valueAsNumber:null,
      adaptive:f.adaptive.checked?Object.fromEntries(adaptiveFields.map(([k,el])=>[k,el.valueAsNumber])):null,
      blanks:blanks(),bores:bores()};
    form.inert=true;
    try{
      await request("plan/zoom_sweep",{lens:read(),args});
      if(!form.isConnected || !$("workspaceInfo").open) return;
      const {limits:_,...settings}=args;
      savedPlans.set("zoom",JSON.stringify(settings));
      $("workspaceInfo").close();
      if(event.submitter?.value==="run") guard(()=>run("zoom_sweep",args));
      else status("已保留变焦设置，可随工程保存。");
    }catch(e){error.textContent=e.message;}
    finally{form.inert=false;}
  };
}

function zoomReport(data,entry) {
  const panel=$("diagnostic"), rows=data.samples, counts=data.counts;
  const label={pass:"通过",fail:"超限",unknown:"未确定",invalid:"几何无效"};
  const source={node:"节点",uniform:"等分",adaptive:"加密",critical:"运动临界点"};
  const state=r=>[label[r.state],r.error,...r.violations].filter(Boolean).join(" · ");
  const unit=data.drive_unit==="deg"?"转角 °":"位置序号", x=rows.map(r=>r.drive);
  const rounded=row=>row.map(v=>typeof v==="number"?+v.toPrecision(7):v??"—");
  const axisTitle=title=>title+"　·　横轴 "+unit;
  panel.append(bar(data.positions.join(" → ")),
    bar(motionNames[data.interpolation],detectorNames[data.compensation],data.rings+" 环",
      Object.keys(label).map(k=>label[k]+" "+counts[k]).join("　")));
  const unresolved=data.unresolved;
  if(unresolved.length){
    const block=document.createElement("details"), summary=document.createElement("summary");
    summary.textContent="尚有 "+unresolved.length+" 个区间未满足加密条件";
    block.append(summary);
    block.open=true;
    analysisTable(["起点 "+unit,"终点 "+unit,"原因"],
      unresolved.map(u=>rounded([u.start,u.end,u.reasons.join("、")])),block);
    panel.append(block);
  }
  const coverage=data.assembly_surfaces.length?
    "已检查外径的镜片前表面 "+data.assembly_surfaces.map(n=>"S"+n).join("、")+" · 固定筒段 "+data.bore_count:
    "行程表未单独登记镜片外径。";
  panel.append(bar(coverage),"结论仅覆盖实际采样位置。");
  const boreRows=rows.flatMap(r=>(r.bore_fits??[]).map(f=>[r.drive,f.number,f.scope,f.height_mm,f.z_mm,
    f.value,f.target,f.applicable?f.value-f.target:null,boreState(f),f.source_scope]));
  if(boreRows.length){
    const boreHeader=[unit,"行","镜片及筒段","控制半径 mm","控制 Z mm","单边间隙 mm","下限 mm","余量 mm","判定","位置"];
    panel.append(bar("评价表 · 镜筒配合",control("径向间隙 CSV",()=>saveTableCsv("变焦镜筒间隙",boreHeader,boreRows))));
  }
  if(data.radial_fits.length){
    const fit=document.createElement("details"), title=document.createElement("summary");
    title.textContent="径向配合 · 实际干涉还取决于轴向位置";
    fit.append(title);
    analysisTable(["镜片前面","筒段号","半径差 mm","预留 mm"],data.radial_fits.map(r=>
      rounded(["S"+r.surface,r.bore,r.gap_mm,r.reserve_mm])),fit);
    panel.append(fit);
  }
  const columns=[unit,"来源","补偿 mm","最小空气间隙 mm","面号","径向高度 mm","外径内片间隙 mm","筒段禁区轴向余量 mm",
    "最大焦面偏差绝对值 mm","最大 RMS μm","最低通光比例","最低 MTF","判定"];
  const values=rows.map(r=>[r.drive,source[r.source],r.shift_mm,r.clearance?.mm,r.clearance?.surface,r.clearance?.height_mm,
    r.assembly?.closest_pair?.mm,r.assembly?.barrel?.axial_margin_mm,
    r.worst_focus_mm,r.worst_rms_um,r.min_ray_fraction,r.min_mtf,state(r)]);
  const fields=r=>(r.fields??[]).map(f=>[r.drive,f.wavelength_nm,f.field_deg,f.efl_mm,
    r.focus_error_mm[data.wavelengths_nm.indexOf(f.wavelength_nm)],f.rms_um,f.arrived,f.launched,
    data.frequency_lp_mm,f.mtf_t,f.mtf_s]);
  const header=[unit,"波长 nm","视场 °","EFL mm","近轴焦面偏差 mm","RMS μm","到达","发射","lp/mm","MTF T","MTF S"];
  const faces=entry.lens.surfaces.map((_,i)=>"S"+(i+1)+" Z mm").concat("像面 Z mm");
  const motion=[unit,"补偿 mm",data.drive_unit==="deg"?"补偿斜率 mm/°":"补偿斜率 mm/序号",...faces,"判定"];
  const coordinates=rows.map(r=>[r.drive,r.shift_mm,r.shift_slope,...faces.map((_,i)=>r.vertices_mm?.[i]),state(r)]);
  panel.append(bar(control("行程 CSV",()=>saveTableCsv("变焦行程",columns,values)),
    control("逐色逐场 CSV",()=>saveTableCsv("变焦像质",header,rows.flatMap(fields))),
    control("运动坐标 CSV",()=>saveTableCsv("运动坐标",motion,coordinates)),
    control("完整数据",()=>download(entry,"变焦行程"))));
  if(data.compensation!=="off"){
    if(data.compensation==="rms"){
      analysisTable(["位置",unit,"自由解 mm","执行量 mm","限位","原 RMS μm","复算 RMS μm"],
        data.nodes.map(n=>rounded([n.name,n.drive,n.optimum_mm,n.shift_mm,n.clipped?"受限":"否",n.initial_rms_um,
          rows.find(r=>r.drive===n.drive)?.weighted_rms_um])));
    }
    chart(axisTitle("像面补偿 / mm"),x,[{name:"补偿位移",y:rows.map(r=>r.shift_mm)}]);
  }
  const picker=document.createElement("select"),detail=document.createElement("div");
  rows.forEach((r,i)=>picker.add(new Option(+r.drive.toPrecision(7)+" · "+source[r.source]+" · "+label[r.state],i)));
  picker.onchange=()=>{
    const r=rows[+picker.value];
    detail.replaceChildren(bar(state(r)));
    if(r.reasons?.length) detail.append(bar("加密依据",r.reasons.join("、")));
    if(r.gaps_mm) detail.append(bar("面后间隔 mm",r.gaps_mm.map((g,i)=>"S"+(i+1)+" "+(+g.toPrecision(7))).join("　")));
    const pair=r.assembly?.closest_pair, barrel=r.assembly?.barrel;
    if(pair) detail.append(bar("最小片间隙 · S"+pair.first+" 与 S"+pair.second,
      fmt(pair.mm,6)+" mm · 半径 "+fmt(pair.height_mm,4)+" mm"));
    if(barrel) detail.append(bar("S"+barrel.surface+" · 镜筒段 "+barrel.bore,
      "轴向禁区余量 "+fmt(barrel.axial_margin_mm,5)+" mm · 筒孔与镜片外圆半径差 "+fmt(barrel.radial_gap_mm,5)+" mm"));
    if(r.bore_fits?.length)analysisTable(["行","镜片及筒段","单边间隙 mm","下限 mm","判定","位置"],
      r.bore_fits.map(f=>rounded([f.number,f.scope,f.value,f.target,boreState(f),f.source_scope])),detail);
    if(r.fields) analysisTable(header,fields(r).map(rounded),detail);
  };
  const jump=bar("定位极值");
  const titles={worst_focus_mm:"最大焦差",worst_rms_um:"最大 RMS",min_ray_fraction:"最低通光",
    min_mtf:"最低 MTF",min_clearance_mm:"最小气隙",bore_margin_mm:"最小径向余量"};
  for(const [key,point] of Object.entries(data.extrema)) {
    jump.append(control(titles[key]+" "+(+point.value.toPrecision(5)),()=>{
      picker.value=rows.findIndex(r=>r.drive===point.drive);
      picker.onchange();
    }));
  }
  panel.append(jump,bar("采样位置",picker),detail);
  picker.onchange();
  const moving=faces.flatMap((name,i)=>{
    const y=rows.map(r=>r.vertices_mm?.[i]??null), origin=y.find(Number.isFinite);
    return y.some(v=>v!=null && Math.abs(v-origin)>1e-10)?
      [{name,y:y.map(v=>v==null?null:v-origin)}]:[];
  });
  if(moving.length) chart(axisTitle("相对首个有效位置的轴向位移 / mm"),x,moving);
  chart(axisTitle("近轴焦面相对像面位置 / mm"),x,data.wavelengths_nm.map((w,i)=>({
    name:w+" nm",y:rows.map(r=>r.focus_error_mm?.[i]??null)})));
  chart(axisTitle("全视场最大 RMS / μm"),x,[{name:"最大值",y:rows.map(r=>r.worst_rms_um??null)}]);
  chart(axisTitle("通光与像质"),x,[{name:"最低通光比例",y:rows.map(r=>r.min_ray_fraction??null)},
    {name:"最低 T/S MTF · "+data.frequency_lp_mm+" lp/mm",y:rows.map(r=>r.min_mtf??null)}]);
  const gaps=[{name:"通光口径内，含像面",y:rows.map(r=>r.clearance?.mm??null)}];
  if(rows.some(r=>r.assembly?.closest_pair)) gaps.push({name:"外径内片间隙",y:rows.map(r=>r.assembly?.closest_pair?.mm??null)});
  chart(axisTitle("最小间隙 / mm"),x,gaps);
  if(rows.some(r=>r.assembly?.barrel)) chart(axisTitle("镜筒禁区轴向余量 / mm"),x,
    [{name:"非正值表示接触、干涉或预留不足",y:rows.map(r=>r.assembly?.barrel?.axial_margin_mm??null)}]);
  if(rows.some(r=>r.bore_margin_mm!=null))chart(axisTitle("镜筒配合 / mm"),x,
    [{name:"径向硬约束最小余量",y:rows.map(r=>r.bore_margin_mm??null)}]);
  analysisTable(columns,values.map(rounded));
}

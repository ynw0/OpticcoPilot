"use strict";

function ruleFor(model,surface,parameter) {
  return model.solves?.find(r=>r.surface===surface && r.parameter===parameter);
}
const opticalMethods=["marginal_slope","power","paraxial_focus","ray_height","ray_angle"];
function ruleTitle(r) {
  if(r.kind==="material") return "材料拾取 S"+r.source;
  if(r.kind==="marginal_slope") return (r.mode==="slope"?"近轴边缘斜率 ":"近轴 F/# ")+r.target+" · "+r.wavelength_nm+" nm";
  if(r.kind==="power") return (r.scope==="element"?"双面":"单面")+"光焦度 "+r.target_dpt+" D · "+r.wavelength_nm+" nm";
  if(r.kind==="paraxial_focus") return "近轴焦点 · "+r.wavelength_nm+" nm";
  if(r.kind==="ray_height" || r.kind==="ray_angle") return (r.kind==="ray_height"?"像高 "+r.target_mm+" mm":"出射角 "+r.target_deg+"°")+
    " · "+r.wavelength_nm+" nm · "+r.field_deg+"° · P("+r.px+", "+r.py+")";
  if(r.kind==="pickup") return "拾取 S"+r.source+"."+(r.source_parameter??r.parameter)+" × "+r.factor+" + "+r.offset;
  if(r.kind==="length") return "S"+r.start+" 至 S"+r.end+" 总长 "+r.target_mm+" mm";
  return "边厚 "+r.target_mm+" mm · "+(r.height_mm==null?"公共通光半径":"高度 "+r.height_mm+" mm");
}

function solutionText(row) {
  const value=row.value==null?"∞":row.value;
  const residual=row.residual==null?"":" · 残差 "+row.residual.toExponential(3)+" "+row.metric_unit;
  return "S"+row.rule.surface+"."+row.rule.parameter+" = "+value+" "+row.unit+residual;
}

async function showSolveReport() {
  const data=await request("tool/solve_report",{lens:read(),args:{}});
  updateSolvedCells(data.lens);
  highlight();
  const panel=info("求解报告 · "+data.lens.name);
  if(!data.rows.length) {
    panel.append("当前镜头未设置求解。可在镜头数据表右键选择参数。");
    return;
  }
  const labels=["参数","求解方式","参考","波长 nm","解","单位","曲率 mm⁻¹","目标","实算","残差","指标单位"];
  const rows=data.rows.map(r=>["S"+r.rule.surface+"."+r.rule.parameter,ruleTitle(r.rule),r.reference,
    r.rule.wavelength_nm??"—",r.value??"∞",r.unit,r.curvature_per_mm??"—",r.target,r.actual,r.residual??"—",r.metric_unit]);
  panel.append(bar(control("导出 CSV",()=>saveTableCsv("求解报告",labels,rows)),
    control("完整数据 JSON",()=>download(data,"求解报告")),"残差 = 实算 − 目标"));
  analysisTable(labels,rows.map(row=>row.map(v=>typeof v==="number"?+v.toPrecision(9):v)),panel);
  for(const r of data.rows){
    const detail=bar(control("编辑 S"+r.rule.surface+"."+r.rule.parameter,()=>solveDialog(r.rule.surface-1,r.rule.parameter)));
    if(r.ray) detail.append("交点 mm ("+r.ray.xyz_mm.join(", ")+") · 方向余弦 ("+r.ray.lmn.join(", ")+")");
    if(r.indices) detail.append(r.indices.map(([w,n])=>w+" nm · n = "+n).join("　"));
    if(r.exit_slope!=null) detail.append("末面高度 "+r.last_height_mm+" mm · 出射斜率 "+r.exit_slope);
    panel.append(detail);
  }
}

let refreshTimer, solveRevision=0;
function updateSolvedCells(model) {
  for (const r of model.solves??[]) {
    const row=$("rows").rows[r.surface-1];
    const s=model.surfaces[r.surface-1],kind=row.querySelector(".kind");
    kind.textContent=surfaceKindLabel(s);
    const input=row.querySelector('[data-param="'+r.parameter+'"]');
    if(!input){
      // X 旋转半径、A2、A12、A14 在面属性中编辑，read() 从行数据取值。
      row.film[r.parameter]=s[r.parameter];
      kind.classList.add("solved");
      kind.classList.remove("pending");
      kind.title=model.solves.filter(rule=>rule.surface===r.surface)
        .map(rule=>rule.parameter+" · "+ruleTitle(rule)).join("\n");
      if(r.parameter==="radius_x"&&!ruleFor(model,r.surface,"radius"))
        row.querySelector('[data-param="radius"]').title="Y 基圆半径 · X 旋转半径 "+(s.radius_x??"∞")+" mm（面属性）";
      continue;
    }
    input.readOnly=true;
    input.value=s[r.parameter];
    input.classList.add("solved");
    input.classList.remove("pending");
    input.title=ruleTitle(r)+" · 右键编辑";
  }
}
function refreshSolves() {
  clearTimeout(refreshTimer);
  const revision=++solveRevision;
  if (!$("rows").solves?.length) return;
  const inputs=$("rows").querySelectorAll(".solved");
  for (const input of inputs) input.classList.add("pending");
  refreshTimer=setTimeout(async()=>{
    try {
      const result=await request("validate",read());
      if(revision!==solveRevision) return;
      updateSolvedCells(result);
      highlight();
      refreshProjectState();
    } catch(e) {
      if(revision!==solveRevision) return;
      for(const input of inputs) input.title="保留上次有效值 · "+e.message;
      status(e.message,true);
    }
  },180);
}

function solveDialog(index,initial="gap",initialMode=null) {
  const original=read(), surface=index+1;
  const saved=JSON.parse(savedPlans.get("optimize")??"{}");
  saved.variables??=[];
  const panel=info("S"+surface+" · 参数拾取与光学求解");
  const form=document.createElement("form");
  form.innerHTML=`<div class="bar"><label>目标参数 <select name="param"></select></label>
    <label>方式 <select name="methodType">
      <option value="fixed">固定当前值</option><option value="variable">优化变量</option><option value="pickup">参数拾取</option>
      <option value="material">材料拾取</option>
      <option value="paraxial_focus">近轴焦点</option><option value="ray_height">实光线像高</option>
      <option value="power">光焦度</option><option value="marginal_slope">近轴边缘斜率 / F 数</option><option value="ray_angle">实光线出射角</option>
      <option value="edge">边厚</option><option value="length">面间总长</option>
    </select></label></div>
    <fieldset class="bar" data-rule="variable">
      <label>下限 <input type="number" step="any" required name="lowerBound"></label>
      <label>上限 <input type="number" step="any" required name="upperBound"></label>
    </fieldset>
    <fieldset class="bar" data-rule="pickup material">
      <label>源面 <select name="source" required></select></label>
    </fieldset>
    <fieldset class="bar" data-rule="pickup">
      <label>源参数 <select name="sourceParam"></select></label>
      <label>倍率 <input type="number" step="any" required name="factor"></label>
      <label>偏移 <input type="number" step="any" required name="offset"></label>
    </fieldset>
    <fieldset class="bar" data-rule="power marginal_slope paraxial_focus ray_angle ray_height">
      <label>参考波长 nm <select name="waveRef" required></select></label>
    </fieldset>
    <fieldset class="bar" data-rule="marginal_slope">
      <label>目标量 <select name="marginalMode"><option value="slope">近轴出射斜率</option><option value="f_number">近轴 F 数</option></select></label>
      <label>目标值 <input type="number" step="any" required name="marginalTarget"></label>
    </fieldset>
    <fieldset class="bar" data-rule="power">
      <label>范围 <select name="scope"><option value="surface">本面</option><option value="element">前一面与本面</option></select></label>
      <label>光焦度 D <input type="number" step="any" required name="powerValue"></label>
    </fieldset>
    <fieldset class="bar" data-rule="ray_angle ray_height">
      <label>视场 ° <select name="fieldRef" required></select></label>
      <label>Px <input type="number" min="-1" max="1" step="any" required name="pupilX"></label>
      <label>Py <input type="number" min="-1" max="1" step="any" required name="pupilY"></label>
    </fieldset>
    <fieldset class="bar" data-rule="ray_angle">
      <label>出射角 ° <input type="number" step="any" required name="angleValue"></label>
      <label>曲率下限 mm⁻¹ <input type="number" step="any" required name="lowerC"></label>
      <label>曲率上限 mm⁻¹ <input type="number" step="any" required name="upperC"></label>
    </fieldset>
    <fieldset class="bar" data-rule="ray_height">
      <label>像面 Y mm <input type="number" step="any" required name="imageY"></label>
    </fieldset>
    <fieldset class="bar" data-rule="length">
      <label>起始面 <select name="startFace"></select></label><label>终止面 <select name="endFace"></select></label>
    </fieldset>
    <fieldset class="bar" data-rule="edge">
      <label>径向高度 mm <input type="number" step="any" name="heightValue" placeholder="公共通光半径"></label>
    </fieldset>
    <fieldset class="bar" data-rule="edge length">
      <label>目标距离 mm <input type="number" step="any" required name="distance"></label>
    </fieldset>
    <p class="hint"></p><p role="alert" class="error"></p><div class="bar"><button class="primary">应用</button></div>`;
  panel.append(form);
  const f=form.elements, error=form.querySelector(".error"), hint=form.querySelector(".hint");
  const params=linkedParams(original.surfaces[index]);
  const pickupOnly=original.surfaces.some(s=>s.surface_type==="toroidal"||isFreeformSurface(s));
  for(const [key,title] of params) f.param.add(new Option(title,key));
  f.param.add(new Option("面后材料","n"));
  for(const w of original.wavelengths) f.waveRef.add(new Option(w,w));
  for(const a of original.fields) f.fieldRef.add(new Option(a,a));
  f.scope.options[1].disabled=surface===1;
  for(let i=1;i<=original.surfaces.length;i++){
    f.source.add(new Option("S"+i,i));
    if(i<=surface) f.startFace.add(new Option("S"+i,i));
    else f.endFace.add(new Option("S"+i,i));
  }
  f.endFace.add(new Option("像面",original.surfaces.length+1));
  f.param.value=initial;
  function changed(){
    error.textContent="";
    for(const box of form.querySelectorAll("fieldset"))
      box.disabled=box.hidden=!box.dataset.rule.split(" ").includes(f.methodType.value);
    const sourceKey=f.methodType.value==="material"?"n":f.sourceParam.value;
    for(const option of f.source.options){
      const s=original.surfaces[+option.value-1];
      option.disabled=(+option.value===surface && sourceKey===f.param.value) ||
        s.surface_type==="coordinate_break" || (sourceKey!=="n"&&!linkedParams(s).some(([k])=>k===sourceKey));
    }
    if(!f.source.selectedOptions.length||f.source.selectedOptions[0].disabled)
      f.source.value=[...f.source.options].find(o=>!o.disabled)?.value??"";
    hint.textContent={
      fixed:"解除当前求解或移除变量，保留表中最近一次有效值。",
      variable:"当前值须在上下限之间，半径区间不得跨零。与优化表共用变量及评价函数。",
      pickup:f.param.value==="radius_x"?"X 旋转半径 = 源面 X 旋转半径 × 倍率 + 偏移（mm）。X 平直按 0 计算。":
        "目标 = 源参数 × 倍率 + 偏移。偏移与目标同单位。",
      material:"联动源面的牌号或折射率数据。温度、压力与波长变化时按当前系统重新计算目录玻璃。",
      marginal_slope:"近轴边缘光线（F 数对应 −1/(2F)）；有限物距/浮动孔径须在光阑面或其后。",
      paraxial_focus:"按轴上近轴光线求像距。使用当前物距，首面参考高度归一为 1 mm。",
      ray_height:"追迹实际光线，沿像方光线移动像面至指定 Y 高度。光瞳坐标取单位圆内的点。",
      power:"正值会聚，负值发散。双面范围计入前面到本面的厚度。单面光焦度为零时顶点曲率为零。",
      ray_angle:"出射方向从 +Z 向 +Y 为正。曲率为 1/R，平面填 0。区间两端须可追迹，角度夹住目标。",
      edge:"由两面在指定高度的实际矢高反求轴向间隔。留空取公共通光半径。",
      length:"保持起止面顶点之间的轴向总长，调整当前面后的间隔。"
    }[f.methodType.value];
  }
  function load(){
    const rule=ruleFor(original,surface,f.param.value);
    const key=f.param.value, lengths=["radius","gap","clear"];
    f.sourceParam.replaceChildren();
    for(const [k,title] of params) if(k===key || (lengths.includes(k) && lengths.includes(key)))
      f.sourceParam.add(new Option(title,k));
    f.sourceParam.value=rule?.source_parameter??key;
    const allowed=["fixed",key==="n"?"material":"pickup"];
    const current=original.surfaces[index][key];
    const variable=saved.variables.find(v=>v.surface===surface && v.parameter===key);
    if(key!=="n" && current!=null) allowed.push("variable");
    const span=!variable && typeof current==="number"?Math.abs(current)*0.2:0;
    f.lowerBound.value=variable?.lower??(span?current-span:"");
    f.upperBound.value=variable?.upper??(span?current+span:"");
    if(!pickupOnly && key==="gap") {
      allowed.push("length","edge");
      if(surface===original.surfaces.length) allowed.push("paraxial_focus","ray_height");
    }
    if(!pickupOnly && key==="radius") allowed.push("power","marginal_slope","ray_angle");
    for(const op of f.methodType.options) op.disabled=!allowed.includes(op.value);
    f.methodType.value=rule?.kind??(variable?"variable":"fixed");
    f.scope.value=rule?.scope??"surface";
    f.waveRef.value=rule?.wavelength_nm??original.wavelengths[0];
    f.fieldRef.value=rule?.field_deg??0;
    f.pupilX.value=rule?.px??0;
    f.pupilY.value=rule?.py??0.7;
    f.marginalMode.value=rule?.mode??"slope";
    f.marginalTarget.value=rule?.target??"";
    f.powerValue.value=rule?.target_dpt??"";
    f.imageY.value=rule?.kind==="ray_height"?rule.target_mm:0;
    f.angleValue.value=rule?.target_deg??"";
    f.lowerC.value=rule?.lower_curvature??"";
    f.upperC.value=rule?.upper_curvature??"";
    f.source.value=rule?.source??(surface===1?2:surface-1);
    f.factor.value=rule?.factor??1;
    f.offset.value=rule?.offset??0;
    f.startFace.value=rule?.start??1;
    f.endFace.value=rule?.end??original.surfaces.length+1;
    f.heightValue.value=rule?.height_mm??"";
    f.distance.value=rule?.target_mm??"";
    changed();
  }
  f.param.onchange=load;
  f.methodType.onchange=f.sourceParam.onchange=changed;
  load();
  if(initialMode&&[...f.methodType.options].some(o=>o.value===initialMode&&!o.disabled)){
    f.methodType.value=initialMode;changed();
  }
  const preview=document.createElement("output");
  form.lastElementChild.prepend(control("预览",notice(error,()=>resolve(false))),preview);
  form.oninput=()=>{preview.textContent="";};
  form.onsubmit=e=>{e.preventDefault();notice(error,()=>resolve(true))();};
  async function resolve(apply) {
    if(!form.reportValidity()) return;
    const kind=f.methodType.value, parameter=f.param.value;
    const same=r=>r.surface===surface && r.parameter===parameter;
    const draft=structuredClone(original);
    draft.solves=draft.solves.filter(r=>!same(r));
    const next=structuredClone(saved);
    const idx=next.variables.findIndex(same);
    if(kind==="variable"){
      const variable={surface,parameter,lower:+f.lowerBound.value,upper:+f.upperBound.value};
      if(idx<0) next.variables.push(variable);
      else next.variables[idx]=variable;
    } else if(idx>=0) next.variables.splice(idx,1);
    if(kind!=="fixed" && kind!=="variable"){
      for(const raw of savedPlans.values()){
        const plan=JSON.parse(raw);
        const protectedItems=opticalMethods.includes(kind)?[]:[...(plan.deviations??[]),plan.compensator];
        const affected=[...protectedItems,
          ...(plan.limits?.configurations??[]).flatMap(c=>(c.offsets??[]).flatMap(o=>o.group_end?
            [{surface:o.surface-1,parameter:"gap"},{surface:o.group_end,parameter:"gap"}]:[o]))];
        if(affected.some(r=>r && same(r))) throw Error("该参数已设为结构增量、误差或补偿器，请先移除对应设置。");
      }
      const rule={kind,surface,parameter};
      if(kind==="pickup") Object.assign(rule,{source:+f.source.value,source_parameter:f.sourceParam.value,factor:+f.factor.value,offset:+f.offset.value});
      else if(kind==="material") rule.source=+f.source.value;
      else if(opticalMethods.includes(kind)) {
        rule.wavelength_nm=+f.waveRef.value;
        if(kind==="marginal_slope") Object.assign(rule,{mode:f.marginalMode.value,target:+f.marginalTarget.value});
        if(kind==="power") Object.assign(rule,{scope:f.scope.value,target_dpt:+f.powerValue.value});
        if(kind==="ray_height" || kind==="ray_angle")
          Object.assign(rule,{field_deg:+f.fieldRef.value,px:+f.pupilX.value,py:+f.pupilY.value});
        if(kind==="ray_height") rule.target_mm=+f.imageY.value;
        if(kind==="ray_angle") Object.assign(rule,{target_deg:+f.angleValue.value,
          lower_curvature:+f.lowerC.value,upper_curvature:+f.upperC.value});
      } else {
        rule.target_mm=+f.distance.value;
        if(kind==="length") Object.assign(rule,{start:+f.startFace.value,end:+f.endFace.value});
        else rule.height_mm=f.heightValue.value===""?null:+f.heightValue.value;
      }
      draft.solves.push(rule);
    }
    form.inert=true;
    try {
      const {lens:result,rows}=await request("tool/solve_report",{lens:draft,args:{}});
      const changePlan=idx>=0 || kind==="variable";
      if(changePlan && hasDesignVariables(next)) await request("plan/optimize",{lens:result,args:next});
      if(!form.isConnected || !$("workspaceInfo").open) return;
      const solved=rows.find(row=>same(row.rule));
      preview.textContent=solved?solutionText(solved):"S"+surface+" · "+parameter+" = "+(result.surfaces[index][parameter]??"∞");
      if(kind==="variable") preview.textContent+=" · 变量 ["+f.lowerBound.value+", "+f.upperBound.value+"]";
      if(idx>=0 && !hasDesignVariables(next)) preview.textContent+=" · 移除最后一个变量，保留评价函数";
      if(!apply) return;
      remember(original);
      if(changePlan) {
        savedPlans.set("optimize",JSON.stringify(next,null,2));
        if(!hasDesignVariables(next)) $("lockPlan").checked=false;
      }
      lens=result;
      selected=index;
      $("workspaceInfo").close();
      resetResults(); editor(); updateMode();
      status(preview.textContent);
    } finally {form.inert=false;}
  }
  for(const r of original.solves) panel.append(bar("S"+r.surface+"."+r.parameter+"　"+ruleTitle(r),
    control("编辑",()=>solveDialog(r.surface-1,r.parameter))));
}

// order[newIndex] 是原面号，0 表示新插入的面。像面只作为总长求解的终点。
function inverseSurfaceOrder(order, oldCount) {
  return Array.from({length:oldCount},(_,i)=>order.indexOf(i+1)+1);
}

function mappedSurface(numbers, number, owner) {
  const target=numbers[number-1];
  if(target===undefined) throw Error(owner+"引用的 S"+number+" 超出了原镜头的面号范围。");
  if(!target) throw Error("S"+number+" 仍被"+owner+"引用，请先调整该引用。");
  return target;
}

function mappedRequirements(numbers) {
  if(!requirementsRecord) return null;
  const {draft}=requirementsRecord;
  const change=(row,label)=>{
    if(row.surface==null || row.surface>numbers.length) return row;
    return {...row,surface:mappedSurface(numbers,row.surface,label)};
  };
  const updated={...requirementsRecord,draft:{...draft,
    requirements:draft.requirements.map((r,i)=>change(r,"需求第 "+(i+1)+" 行")),
    variables:draft.variables.map((r,i)=>change(r,"需求变量第 "+(i+1)+" 行")),
  }};
  const pictures=requirementPictures.get(requirementsRecord);
  if(pictures) requirementPictures.set(updated,pictures);
  return updated;
}

const surfacePlanNames={optimize:"优化",tolerance:"公差",zoom:"变焦"};
function mappedPlans(numbers) {
  const plans={};
  for(const [name,raw] of savedPlans){
    const title=surfacePlanNames[name];
    let plan;
    try { plan=JSON.parse(raw); }
    catch { throw Error(title+"方案的 JSON 尚未填写完整，请先修正后再编辑面序。"); }
    const move=(item,owner)=>{
      if(item?.surface!=null) item.surface=mappedSurface(numbers,item.surface,title+owner);
    };
    plan.variables?.forEach((v,i)=>move(v,"变量第 "+(i+1)+" 行"));
    plan.deviations?.forEach((v,i)=>move(v,"偏差第 "+(i+1)+" 行"));
    move(plan.compensator,"补偿器");
    plan.blanks?.forEach((v,i)=>move(v,"毛坯第 "+(i+1)+" 行"));
    // 只改面号，保留评价行间的引用、偏差与协方差矩阵的顺序。
    plan.limits?.operands?.forEach((op,i)=>move(op,"评价第 "+(i+1)+" 行 "+op.metric));
    for(const config of plan.limits?.configurations??[]){
      for(const offset of config.offsets??[]){
        const first=offset.surface, label="结构「"+config.name+"」";
        move(offset,label+"的增量");
        if(offset.group_end==null) continue;
        const group=numbers.slice(first-1,offset.group_end);
        if(group.some((n,i)=>n!==offset.surface+i))
          throw Error(title+label+"的刚性镜组 S"+first+"–S"+offset.group_end+" 会改变成员或顺序，请先调整镜组。");
        offset.group_end=mappedSurface(numbers,offset.group_end,title+label+"的镜组末面");
      }
    }
    plans[name]=plan;
  }
  return plans;
}

async function prepareSurfaceEdit(original,order,surfaces,validate=true) {
  const numbers=inverseSurfaceOrder(order,original.surfaces.length);
  const solves=structuredClone(original.solves);
  for(const rule of solves){
    const owner="S"+rule.surface+"."+rule.parameter+" 的求解";
    rule.surface=mappedSurface(numbers,rule.surface,owner);
    if(rule.source!=null) rule.source=mappedSurface(numbers,rule.source,owner);
    if(rule.kind==="length"){
      rule.start=mappedSurface(numbers,rule.start,owner);
      rule.end=rule.end===numbers.length+1 ? order.length+1 : mappedSurface(numbers,rule.end,owner);
    }
  }
  surfaces.forEach((s,i)=>{
    if(s.return_surface>0) s.return_surface=mappedSurface(numbers,s.return_surface,"S"+order[i]+" 的坐标返回");
  });
  const plans=mappedPlans(numbers),requirements=mappedRequirements(numbers);
  const draft={...original,surfaces,solves};
  const design=validate || solves.length || savedPlans.size || surfaces.some(s=>s.return_surface!=null)
    ? await request("validate",draft) : draft;
  await validateSurfacePlans(design,plans);
  return {design,plans,requirements,order};
}

async function validateSurfacePlans(design,plans) {
  for(const [name,plan] of Object.entries(plans)){
    const zoom=name==="zoom";
    const args=zoom ? {...plan,limits:plans.optimize?.limits??{}} : plan;
    try { await request("plan/"+(zoom?"zoom_sweep":name),{lens:design,args}); }
    catch(e){ throw Error(surfacePlanNames[name]+"方案无法沿用。"+e.message); }
  }
}

function applySurfaceEdit(original,edit,index,message) {
  remember(original,edit.order);
  for(const [key,plan] of Object.entries(edit.plans)) savedPlans.set(key,JSON.stringify(plan,null,2));
  requirementsRecord=edit.requirements;
  lens=edit.design;
  selected=index;
  switchSheet("surfaces");
  resetResults(); editor(); updateMode(); refreshRequirementsState();
  locateSurface(index+1);
  status(message+(savedPlans.size?" 已同步已有方案的面号。":""));
}

async function editSurfaceOrder(action) {
  const original=read(), rows=structuredClone(original.surfaces);
  const order=rows.map((_,i)=>i+1);
  let to=selected;
  if(action==="add" || action==="insertBefore"){
    if(action==="add") to++;
    order.splice(to,0,0);
  }else if(action==="remove"){
    const remaining=rows.filter((_,i)=>i!==selected);
    if(!remaining.length || (remaining.length<2 && !remaining.some(isMirrorSurface)))
      throw Error("透射系统至少保留两个光学面，反射系统至少保留一个反射面。");
    order.splice(selected,1);
    to=Math.max(0,selected-1);
    if(rows[selected].stop){
      if(remaining[to].surface_type==="coordinate_break") throw Error("请先把光阑移至其他光学面。");
      remaining[to].stop=true;
    }
  }else{
    to+=action==="moveUp"?-1:1;
    if(to<0 || to>=order.length) throw Error("已到镜头表边界。");
    [order[selected],order[to]]=[order[to],order[selected]];
  }
  const surfaces=order.map(i=>i?rows[i-1]:{radius:null,gap:1,n:1,clear:rows[selected].clear??5,conic:0,stop:false});
  const edit=await prepareSurfaceEdit(original,order,surfaces,action.startsWith("move"));
  const message=!order[to]?"已插入 S"+(to+1)+" 平面，面后为空气，间隔 1 mm，参与追迹。":
    action==="remove"&&rows[selected].stop?"已删除原光阑面，光阑移至 S"+(to+1)+"。":"面序已更新。";
  applySurfaceEdit(original,edit,to,message);
}

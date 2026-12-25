"use strict";

function ruleFor(model,surface,parameter) {
  return model.solves?.find(r=>r.surface===surface && r.parameter===parameter);
}
function ruleTitle(r) {
  if(r.kind==="pickup") return "拾取 S"+r.source+"."+r.parameter+" × "+r.factor+" + "+r.offset;
  if(r.kind==="length") return "S"+r.start+" 至 S"+r.end+" 总长 "+r.target_mm+" mm";
  return "边厚 "+r.target_mm+" mm · "+(r.height_mm==null?"公共通光半径":"高度 "+r.height_mm+" mm");
}

let refreshTimer, solveRevision=0;
function updateSolvedCells(model) {
  for (const r of model.solves??[]) {
    const row=$("rows").rows[r.surface-1];
    const input=row.querySelector('[data-param="'+r.parameter+'"]');
    input.readOnly=true;
    input.value=model.surfaces[r.surface-1][r.parameter];
    input.classList.add("solved");
    input.classList.remove("pending");
    input.title=ruleTitle(r)+" · 右键编辑";
    row.querySelector(".kind").textContent=asphericKeys.some(k=>Number(row.querySelector('[data-param="'+k+'"]').value))?"非球面":"标准";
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
    } catch(e) {
      if(revision!==solveRevision) return;
      for(const input of inputs) input.title="保留上次有效值 · "+e.message;
      status(e.message,true);
    }
  },180);
}

function solveDialog(index,initial="gap") {
  const original=read(), surface=index+1;
  const panel=info("S"+surface+" · 参数拾取与厚度求解");
  const form=document.createElement("form");
  form.innerHTML=`<div class="bar"><label>目标参数 <select name="param"></select></label>
    <label>方式 <select name="methodType">
      <option value="fixed">固定当前值</option><option value="pickup">拾取同名参数</option>
      <option value="edge">边厚</option><option value="length">面间总长</option>
    </select></label></div>
    <fieldset class="bar" data-rule="pickup">
      <label>源面 <select name="source"></select></label>
      <label>倍率 <input type="number" step="any" required name="factor"></label>
      <label>偏移 <input type="number" step="any" required name="offset"></label>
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
  for(const [key,title] of surfaceParams) f.param.add(new Option(title,key));
  for(let i=1;i<=original.surfaces.length;i++){
    if(i!==surface) f.source.add(new Option("S"+i,i));
    if(i<=surface) f.startFace.add(new Option("S"+i,i));
    else f.endFace.add(new Option("S"+i,i));
  }
  f.endFace.add(new Option("像面",original.surfaces.length+1));
  f.param.value=initial;
  function changed(){
    error.textContent="";
    for(const box of form.querySelectorAll("fieldset"))
      box.disabled=box.hidden=!box.dataset.rule.split(" ").includes(f.methodType.value);
    hint.textContent={
      fixed:"解除当前求解并保留表中最近一次有效数值。独立变量在优化表中设置。",
      pickup:"目标 = 源面同名参数 × 倍率 + 偏移。负倍率可反转半径符号，偏移与目标同单位。",
      edge:"由两面在指定高度的实际矢高反求轴向间隔。留空取公共通光半径。",
      length:"保持起止面顶点之间的轴向总长，调整当前面后的间隔。"
    }[f.methodType.value];
  }
  function load(){
    const rule=ruleFor(original,surface,f.param.value);
    for(const op of f.methodType.options)
      op.disabled=["length","edge"].includes(op.value) && f.param.value!=="gap";
    f.methodType.value=rule?.kind??"pickup";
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
  f.methodType.onchange=changed;
  load();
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
    if(kind!=="fixed"){
      for(const raw of savedPlans.values()){
        const plan=JSON.parse(raw);
        const affected=[...(plan.variables??[]),...(plan.deviations??[]),plan.compensator,
          ...(plan.limits?.configurations??[]).flatMap(c=>c.offsets??[])];
        if(affected.some(r=>r && same(r))) throw Error("该参数已设为变量、结构增量、误差或补偿器，请先移除对应设置。");
      }
      const rule={kind,surface,parameter};
      if(kind==="pickup") Object.assign(rule,{source:+f.source.value,factor:+f.factor.value,offset:+f.offset.value});
      else {
        rule.target_mm=+f.distance.value;
        if(kind==="length") Object.assign(rule,{start:+f.startFace.value,end:+f.endFace.value});
        else rule.height_mm=f.heightValue.value===""?null:+f.heightValue.value;
      }
      draft.solves.push(rule);
    }
    form.inert=true;
    try {
      const result=await request("validate",draft);
      if(!form.isConnected || !$("workspaceInfo").open) return;
      preview.textContent="S"+surface+" · "+parameter+" = "+(result.surfaces[index][parameter]??"∞");
      if(!apply) return;
      remember(original);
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

async function editSurfaceOrder(action) {
  const original=read(), next=structuredClone(original);
  const order=original.surfaces.map((_,i)=>i+1);
  let to=selected;
  if(action==="add"){
    to++;
    order.splice(to,0,0);
  }else if(action==="remove"){
    if(order.length<=2) throw Error("至少保留两个光学面。");
    order.splice(selected,1);
    to=Math.max(0,selected-1);
    next.solves=next.solves.filter(r=>r.surface!==selected+1);
  }else{
    to+=action==="moveUp"?-1:1;
    if(to<0 || to>=order.length) throw Error("已到镜头表边界。");
    [order[selected],order[to]]=[order[to],order[selected]];
  }
  next.surfaces=order.map(i=>i?next.surfaces[i-1]:{radius:null,gap:1,n:1,clear:5,conic:0,stop:false});
  if(action==="remove" && original.surfaces[selected].stop) next.surfaces[to].stop=true;
  function remap(i){
    if(i===original.surfaces.length+1) return order.length+1;
    const pos=order.indexOf(i);
    if(pos<0) throw Error("S"+i+" 仍被其他求解引用，请先解除对应求解。");
    return pos+1;
  }
  for(const rule of next.solves) {
    rule.surface=remap(rule.surface);
    if(rule.kind==="pickup") rule.source=remap(rule.source);
    if(rule.kind==="length"){rule.start=remap(rule.start);rule.end=remap(rule.end);}
  }
  const result=next.solves.length || action.startsWith("move") ? await request("validate",next) : next;
  remember(original);
  clearPlans();
  lens=result;
  selected=to;
  resetResults(); editor(); updateMode();
  status("面序已更新，已清除原面号对应的优化和公差方案。");
}

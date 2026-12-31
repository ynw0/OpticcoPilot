"use strict";

let activeAnalysis;
let reportPages = [];
const handLimits = () => JSON.parse(savedPlans.get("optimize") || "{}").limits ?? {};

function quickFocusDialog(){
  const current=read(), n=current.surfaces.length, gap=current.surfaces.at(-1).gap;
  if(!isLensCoaxial(current)||current.surfaces.some(isMirrorSurface))throw Error("快速聚焦仅适用于同轴透射系统。");
  if(ruleFor(current,n,"gap"))throw Error("像距由求解控制，请先解除求解或改用源参数优化。");
  const plan=JSON.parse(savedPlans.get("optimize")??"{}");
  const panel=info("快速聚焦 · S"+n+" 至像面");
  const form=document.createElement("form");
  form.innerHTML=`<div class="bar">
    <label>目标 <select name="objective">
      <option value="plan">联合调焦 · 当前评价方案</option><option value="radial">径向 RMS</option>
      <option value="x">仅 X · 竖直线焦</option><option value="y">仅 Y · 水平线焦</option>
    </select></label><span>当前像距 ${gap} mm</span></div>
    <p></p><div class="bar">
    <label>下限 mm <input name="lower" type="number" required step="any"></label>
    <label>上限 mm <input name="upper" type="number" required step="any"></label>
    <label>通光比例下限 <input name="fraction" type="number" step="any" required max="1"></label>
    <button class="primary">计算候选</button></div>`;
  panel.append(form);
  const {objective,lower,upper,fraction}=form.elements;
  const limits=plan.limits??{};
  // 快速聚焦只动共享像距。保留各结构的当前增量和拾取，冻结局部变量。
  for(const config of limits.configurations??[])for(const offset of config.offsets??[]){
    delete offset.lower;
    delete offset.upper;
  }
  fraction.value=limits.min_ray_fraction??1;
  objective.value=plan.limits?"plan":"radial";
  objective.onchange=()=>{
    const joint=objective.value==="plan";
    fraction.parentElement.hidden=fraction.disabled=joint;
    form.querySelector("p").textContent=joint?
      "沿用当前评价表和约束，固定各结构增量，仅调整共享像距。":
      "仅计算基准结构，按视场和波长权重最小化相对质心的 RMS。独立于评价表，保留原方案。";
    const focus=lines[+$("line").value || 0]?.paraxial_axes?.[objective.value]?.image_distance_mm;
    const center=focus>0?focus:gap;
    lower.value=Math.max(Math.min(gap,center)*0.5,Math.min(gap,center)-1);
    upper.value=Math.max(gap,center)+1;
  };
  objective.onchange();
  form.onsubmit=event=>{
    event.preventDefault();
    guard(()=>{
      const lo=lower.valueAsNumber, hi=upper.valueAsNumber;
      if(!(0<lo && lo<=gap && gap<=hi && lo<hi))throw Error("像距区间须为正、递增且包含当前值。");
      const joint=objective.value==="plan";
      if(!joint && !(fraction.valueAsNumber>0))throw Error("通光比例下限须大于 0。");
      $("workspaceInfo").close();
      return run("optimize",{
        variables:[{surface:n,parameter:"gap",lower:lo,upper:hi}],search_rings:plan.search_rings,
        limits:joint?limits:{rms_axis:objective.value,min_ray_fraction:fraction.valueAsNumber,
          verification_rings:limits.verification_rings}
      });
    });
  };
}

function tuneSurface() {
  const original = read();
  const surface = original.surfaces[selected];
  const limits = handLimits();
  const panel = info("手动调整 · 第 " + (selected+1) + " 面");
  panel.innerHTML = `<p>松开滑块或输入数值后按当前评价函数复算。应用前保持原设计。</p>
    <div class="bar"><select id="tuneKey"></select>
    <label>最小 <input type="number" id="tuneMin" step="any"></label>
    <label>最大 <input type="number" id="tuneMax" step="any"></label></div>
    <div class="bar"><input type="range" id="tuneRange" step="any">
    <input id="tuneValue" type="number" step="any"></div><pre id="tuneScores"></pre>
    <button id="applyTune" class="primary" disabled>应用此值并追迹</button>`;
  const key = $("tuneKey"), slider = $("tuneRange"), val = $("tuneValue");
  const message = $("tuneScores"), apply = $("applyTune");
  for (const [k,label] of designParams(surface))
    if (surface[k] != null && !ruleFor(original,selected+1,k)) key.add(new Option(label,k));
  if(!key.length) { panel.replaceChildren("此面没有可独立调整的参数。"); return; }
  let serial = 0;
  const merit = lens => request("tool/merit",{lens,args:limits});
  const base = merit(original);
  const recalc = async () => {
    const my = ++serial;
    apply.disabled = true;
    message.textContent = "正在复算…";
    try {
      const current = structuredClone(original);
      const v = val.valueAsNumber;
      if (!Number.isFinite(v) || v < +slider.min || v > +slider.max)
        throw Error("请将数值设在滑块区间内。");
      if(["radius","radius_x"].includes(key.value)&&surface[key.value]*v<=0)
        throw Error("半径调整不可跨零。");
      current.surfaces[selected][key.value] = v;
      const [before,after] = await Promise.all([base,merit(current)]);
      if (my !== serial) return;
      const text = ["原值 " + surface[key.value] + " → " + v,
        "评价函数 " + fmt(before.merit,6) + " → " + fmt(after.merit,6)];
      (after.configurations ?? [after]).forEach((state,k)=>{
        const old=(before.configurations ?? [before])[k];
        if (state.name) text.push(state.name+" · "+fmt(old.merit,6)+" → "+fmt(state.merit,6));
        state.lines.forEach((line,i)=>line.fields.forEach((f,j)=>{
          const prior=old.lines[i].fields[j];
          text.push(line.wavelength_nm+" nm · "+opticalFieldLabel(f)+"  RMS "+
            fmt(prior.rms_um)+" → "+fmt(f.rms_um)+" μm"+
            (line.paraxial_axes?"   X "+fmt(prior.rms_x_um)+" → "+fmt(f.rms_x_um)+
              "   Y "+fmt(prior.rms_y_um)+" → "+fmt(f.rms_y_um)+" μm":""));
        }));
      });
      message.textContent = [...text,...after.violations].join("\n");
      apply.disabled = false;
      apply.onclick = () => {
        $("workspaceInfo").close();
        guard(async () => {
          const result=await request("validate",current);
          remember(original);
          lens = result;
          resetResults();
          editor();
          await run();
          openWindow("optics",$("layoutType").selectedOptions[0].text);
        });
      };
    } catch (err) {
      if (my === serial) message.textContent = err.message;
    }
  };
  const invalidate = () => { serial++; apply.disabled = true; message.textContent = "待复算"; };
  function setRange() {
    invalidate();
    slider.min = $("tuneMin").value;
    slider.max = $("tuneMax").value;
    if (!slider.min || !slider.max || +slider.min >= +slider.max) {
      message.textContent = "调整区间无效。";
      slider.disabled = val.disabled = true;
      return;
    }
    slider.disabled = val.disabled = false;
    slider.value = val.value;
    val.value = slider.value;
    recalc();
  }
  key.onchange = () => {
    const v = surface[key.value];
    const delta = Math.abs(v)*0.1 || (key.value === "conic" ? 1 : 0.01/surface.clear**Number(key.value.slice(1)));
    $("tuneMin").value = v-delta;
    $("tuneMax").value = v+delta;
    val.value = v;
    setRange();
  };
  slider.oninput = () => { val.value = slider.value; invalidate(); };
  val.oninput = () => { slider.value = val.value; invalidate(); };
  slider.onchange = val.onchange = recalc;
  $("tuneMin").oninput = $("tuneMax").oninput = invalidate;
  $("tuneMin").onchange = $("tuneMax").onchange = setRange;
  key.onchange();
}

function renderGlassMatches(container, data, onSelect) {
  const {rows, wavelengths_nm:waves, weights, reference_indices:reference}=data;
  container.replaceChildren(reportElement("p",
    "可比较 "+data.matches+" 项，列出 "+rows.length+" 项。AGF 标记不参与替换 "+data.excluded+
    " 项，无法计算 "+data.unavailable+" 项。"));
  if (data.failure_examples.length || Object.keys(data.conflicts).length) {
    const reasons=document.createElement("details");
    reasons.append(reportElement("summary","查看目录冲突和不可用原因（最多 10 条示例）"));
    for (const message of Object.values(data.conflicts)) reasons.append(reportElement("p",message));
    for (const item of data.failure_examples) reasons.append(reportElement("p",item.code+" · "+item.reason));
    container.append(reasons);
  }
  if (!rows.length) return;
  const mono=waves.length===1;
  const list=reportTable(mono ? ["复核","完整牌号","Δn","折射率"] :
    ["复核","完整牌号","加权 Δn RMS","最大 |Δn|","逐色差值"],
    rows.map(r=>mono ? ["",r.code,r.delta_n[0].toExponential(4),fmt(r.indices[0],8)] :
      ["",r.code,r.delta_n_rms.toExponential(4),r.max_abs_delta_n.toExponential(4),""]));
  const lines=document.createElement("div");
  function inspect(row) {
    lines.replaceChildren(reportElement("strong",row.code+" · 相对原介质"),
      reportTable(["波长 nm","权重","原折射率","候选折射率","Δn"],
        waves.map((w,i)=>[w,weights[i],fmt(reference[i],8),fmt(row.indices[i],8),row.delta_n[i].toExponential(5)])));
  }
  rows.forEach((row,i)=>{
    const tr=list.tBodies[0].rows[i], check=document.createElement("input");
    check.type="checkbox";
    check.value=row.code;
    check.setAttribute("aria-label","复核 "+row.code);
    check.onchange=()=>onSelect(row.code,check.checked);
    tr.cells[0].append(check);
    tr.cells[1].onclick=()=>check.click();
    if (!mono) tr.cells[4].append(control("查看",()=>inspect(row)));
  });
  list.className="glassMatchList";
  const scroll=document.createElement("div");
  scroll.className="glassMatchScroll";
  scroll.append(list);
  container.append(reportElement("small",mono ?
    "原折射率 "+fmt(reference[0],8)+"，按 |Δn| 从小到大排列。单谱线无法判断色散。" : data.note),scroll,lines);
  if (!mono) inspect(rows[0]);
}

function replaceGlass({code="",catalog="",find=false}={}) {
  const current=read(), surface=selected+1;
  if (ruleFor(current,surface,"n")) throw Error("材料由拾取控制，请替换源面的玻璃。");
  if (surface >= current.surfaces.length) throw Error("请选择镜片的入射面。");
  if (!supportsAxialAnalysis(current) || current.surfaces.some(isMirrorSurface))
    throw Error("整镜玻璃替换复核当前仅支持旋转对称的同轴纯透射镜头。");
  const saved=savedPlans.get("optimize"), optimization=saved ? JSON.parse(saved) : null;
  const limits=handLimits(), original=current.surfaces[surface-1].n;
  const panel=info("第 "+surface+" 面 · 玻璃替换复核");
  panel.classList.add("glassReview");
  panel.append($("glassReviewTemplate").content.cloneNode(true));
  const input=$("trialCodes"), execute=$("runTrial"), count=$("trialCount"), error=$("trialError");
  const source=$("matchCatalog"), limit=$("matchLimit"), search=$("findSimilarGlass"), results=$("matchResults");
  const env=current.environment;
  $("glassBaseline").textContent="原介质 "+(typeof original==="string" ? original : "n = "+original)+
    "　·　"+current.wavelengths.join(" / ")+" nm　·　"+
    (env ? env.temperature_c+" °C，"+env.pressure_atm+" atm" : "目录参考温度");
  $("cancelTrial").onclick=()=>$("workspaceInfo").close();
  input.value=code;
  // AGF catalog filenames may contain spaces.
  const materials=()=>[...new Set(input.value.match(/agf:[^:,，\r\n]+:[^\s,，]+|[^\s,，]+/g) ?? [])];
  function syncSelection() {
    const codes=materials();
    for (const el of results.querySelectorAll("input[type=checkbox]")) el.checked=codes.includes(el.value);
    count.textContent="待复核 "+codes.length+" 项 · 原处方保留至采用候选";
    execute.disabled=!codes.length || codes.length>50;
    error.textContent=codes.length>50 ? "每次最多复核 50 种玻璃。" : "";
  }
  function selectMatch(code,checked) {
    const codes=new Set(materials());
    if (checked) codes.add(code);
    else codes.delete(code);
    input.value=[...codes].join("\n");
    syncSelection();
    syncOffers();
  }
  input.oninput=syncSelection;
  source.onchange=limit.oninput=()=>results.replaceChildren();
  search.onclick=async()=>{
    if (!limit.reportValidity()) return;
    const args={surface,catalog:source.value||null,limit:limit.valueAsNumber};
    source.disabled=limit.disabled=search.disabled=true;
    results.replaceChildren("正在按当前工作谱线计算目录折射率…");
    try {
      const data=await request("tool/match_glasses",{lens:current,args});
      if (!results.isConnected || !$("workspaceInfo").open) return;
      archive({name:"match_glasses",lens:current,args,result:data});
      renderGlassMatches(results,data,selectMatch);
      syncSelection();
    } catch (e) {
      results.replaceChildren(reportElement("p",e.message));
    } finally {
      source.disabled=limit.disabled=search.disabled=false;
    }
  };
  limit.required=true;
  const air=isAirMedium(original);
  $("matchFilters").hidden=air;
  if (air) {
    input.placeholder="当前为空气间隔，可粘贴待试换的完整牌号，每行一个";
  } else {
    source.disabled=search.disabled=true;
    request("tool/glass_catalog",{args:{operation:"catalogs"}}).then(data=>{
      glassCatalogOptions(source,data.catalogs);
      source.value=catalog;
      source.disabled=search.disabled=false;
      if (find && search.isConnected && $("workspaceInfo").open) search.click();
    }).catch(e=>{results.textContent=e.message;});
  }
  const reopt = document.createElement("input");
  reopt.type = "checkbox";
  reopt.checked = hasDesignVariables(optimization);
  reopt.disabled = !reopt.checked;
  const reoptLabel = document.createElement("label");
  reoptLabel.append(reopt, " 对原材料及所有替换候选按已保存的优化变量、边界、预算和硬约束重新优化");
  const guidance = document.createElement("div");
  guidance.className = "hint";
  const power=document.createElement("select");
  power.setAttribute("aria-label","替换时的曲率调整");
  power.add(new Option("沿用原面型和求解",""));
  for(const wave of current.wavelengths)power.add(new Option("保持单片光焦度 · "+wave+" nm",wave));
  power.disabled=$("lockPlan").checked;
  function updateModeHint(){
    if(power.disabled)guidance.textContent="方案锁定期间不调整换玻璃时的曲率。";
    else if(power.value)guidance.textContent="按基准结构选定波长调整。空气单片的两面曲率等比例变化，胶合件只调空气侧。整镜焦距仍可能变化。"+
      (reopt.checked?"后续重优化可改变该片光焦度。":"");
    else guidance.textContent=reopt.disabled?"保存带变量的优化方案后可启用重优化。":"不勾选重优化时，仅替换材料并重算已有求解。";
  }
  power.onchange=reopt.onchange=updateModeHint;
  updateModeHint();
  const controls = document.createElement("div");
  controls.className = "bar";
  const field = (title, type="number") => {
    const label = document.createElement("label"), el = document.createElement("input");
    el.type=type; if(type==="number") el.step="any";
    label.append(title+" ", el); controls.append(label); return el;
  };
  const catalogInput=field("允许目录（空白不限）","text");
  catalogInput.placeholder="builtin-SCHOTT, schott";
  const ndMin=field("nd 下限"),ndMax=field("nd 上限"),
        vdMin=field("Vd 下限"),vdMax=field("Vd 上限"),
        tempMin=field("温区起点 °C"),tempMax=field("温区终点 °C"),
        thermal=field("平均 |Δn/ΔT| 上限 K⁻¹"), maxCost=field("报价上限"),
        basis=field("统一计价单位","text");
  basis.placeholder="CNY/件";
  const stock=field("必须有供货记录","checkbox");
  const table=document.createElement("table");
  table.innerHTML="<thead><tr><th>牌号</th><th>供货</th><th>单件报价</th><th>采购记录来源</th></tr></thead><tbody></tbody>";
  const quotes=new Map();
  function syncOffers() {
    table.querySelectorAll("tbody tr").forEach(row=>quotes.set(row.code,row.values()));
    const codes=[...new Set([...(typeof original==="string"?[original]:[]),...materials()])];
    const body=table.tBodies[0]; body.replaceChildren();
    for(const code of codes) {
      const row=body.insertRow(), old=quotes.get(code)??{};
      row.code=code; row.insertCell().textContent=code;
      const supply=document.createElement("select");
      for (const [value,label] of [["","未知"],["true","可供货"],["false","不可供货"]])
        supply.add(new Option(label,value));
      supply.value=old.available??"";
      row.insertCell().append(supply);
      const price=document.createElement("input"); price.type="number"; price.min="0"; price.step="any";
      price.value=old.cost??""; row.insertCell().append(price);
      const source=document.createElement("input");source.placeholder="实际报价单、厂商回复等";
      source.value=old.source??"";row.insertCell().append(source);
      row.values=()=>({available:supply.value,cost:price.value,source:source.value});
    }
  }
  input.addEventListener("change",syncOffers);
  $("trialMode").append(bar("换玻璃时",power),reoptLabel,guidance);
  $("trialConstraints").append(controls,table);
  syncOffers();
  syncSelection();
  function trialArgs() {
    syncOffers();
    const codes=materials();
    const optional=el=>{
      if(el.value==="") return undefined;
      if(!Number.isFinite(el.valueAsNumber)) throw Error("材料约束中存在无效数值。");
      return el.valueAsNumber;
    };
    if((tempMin.value==="") !== (tempMax.value==="")) throw Error("请填写完整温区。");
    const offers=[];
    for(const row of table.tBodies[0].rows) {
      const data=row.values();
      if(!data.available && data.cost==="") continue;
      if(!data.source.trim()) throw Error(row.code+" · 请注明采购记录来源。");
      offers.push({glass:row.code,available:data.available===""?null:data.available==="true",
        unit_cost:data.cost===""?null:Number(data.cost),source:data.source.trim()});
    }
    const material_constraints={
      catalogs:catalogInput.value.trim().split(/[\s,，]+/).filter(Boolean),
      require_available:stock.checked, max_unit_cost:optional(maxCost),
      cost_basis:basis.value.trim()||undefined, offers,
      nd_min:optional(ndMin),nd_max:optional(ndMax),vd_min:optional(vdMin),vd_max:optional(vdMax),
      temperature_range_c:tempMin.value===""?undefined:[optional(tempMin),optional(tempMax)],
      max_abs_mean_dn_dt_per_k:optional(thermal)
    };
    return {materials:codes,surface,material_constraints,preserve_power_nm:power.value?+power.value:undefined,
      ...(reopt.checked?{optimization}:{limits})};
  }
  execute.onclick=()=>guard(async()=>{
    let args;
    try { args=trialArgs(); }
    catch (e) { error.textContent=e.message; return; }
    $("workspaceInfo").close();
    await run("substitute",args);
  });
}

function pinReport() {
  if (!activeAnalysis || !$("diagnostic").hidden && !$("diagnostic").querySelector("table,figure,canvas,img"))
    throw Error("请先完成一次图表分析。");
  const view = $("view").value;
  const source = $(view === "quality" ? "standard" : "diagnostic");
  const title=activeAnalysis.lens.name+" · "+$("view").selectedOptions[0].text+" · "+
    (view === "spot_matrix" ? "全波长" : (view === "standard_spot" || view === "axial_color" || energyViews.has(view)) ? (activeAnalysis.result.wavelengths_nm??[activeAnalysis.result.wavelength_nm]).join(" / ")+" nm" : view === "study" ? "" : $("line").selectedOptions[0]?.text ?? "");
  return pinAnalysisReport(source,activeAnalysis,title,view);
}
function pinAnalysisReport(source,entry,heading,view) {
  if(!entry||!source.querySelector("table,figure,canvas,img"))throw Error("没有可固定的实际图表结果。");
  if (reportPages.length === 9) throw Error("已加入九项，请打开多图报告移除旧项。");
  const copy = source.cloneNode(true);
  const originals = source.querySelectorAll("canvas");
  copy.querySelectorAll("canvas").forEach((el,i) => {
    const img = document.createElement("img");
    img.src = originals[i].toDataURL();
    el.replaceWith(img);
  });
  if(view==="quality"){
    const plot=entry.analysis_window?.plot??$("analysis").dataset.plot;
    const plots=copy.querySelector(".plots"), tiles=[...(plots?.children??[])];
    // Fixed report must contain exactly the graph(s) actually displayed;
    // the detached clone no longer has the original window's data-plot ancestor.
    if(plot==="spots")tiles[1]?.remove();
    if(plot==="mtf")tiles[0]?.remove();
    if(plots&&plot!=="both")plots.style.gridTemplateColumns="1fr";
  }
  copy.querySelectorAll("[id]").forEach(el => el.removeAttribute("id"));
  copy.querySelectorAll("button").forEach(el=>el.remove());
  if(waveViews.has(view)){
    const original=source.querySelectorAll("select,input");
    copy.querySelectorAll("select,input").forEach((field,i)=>{
      const input=original[i];
      field.replaceWith(input.selectedOptions?.[0]?.text??input.value);
    });
  }
  copy.removeAttribute("id");
  const block = document.createElement("article");
  const title = document.createElement("h3");
  title.textContent = heading;
  const detail = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "采样、参数和镜头数据";
  const pre = document.createElement("pre");
  pre.textContent = JSON.stringify({args:entry.args,lens:entry.lens,analysis_window:entry.analysis_window??null},null,2);
  detail.append(summary,pre);
  block.append(title,copy,detail);
  block.reportRecord=structuredClone(entry);
  block.reportGraphs=analysisGraphImages(source,view,heading);
  block.reportText=source.innerText;
  block.reportVisualsRecorded=true;
  reportPages.push(block);
  status("已固定第 " + reportPages.length + " 项 · 文件菜单可导出多图报告");
}

// 所有显示数字来自报告计算工具；原始报告输入、逐结构追迹及附件一并保存。
const reportMetrics = {
  efl_mm:"有效焦距 mm", bfl_mm:"后焦距 mm", epd_mm:"入瞳 mm",
  rms_um:"RMS μm", r80_um:"R80 μm", geo_um:"最大半径 μm",
  distortion_pct:"畸变 %", ray_fraction:"通光比例", mean_intensity:"相对通量",
  mtf_t:"MTF T", mtf_s:"MTF S"
};
const reportStatus = {satisfied:"满足已声明硬约束",violated:"存在超限",not_declared:"未声明验收要求",not_evaluated:"存在未能复算的工况"};
function reportElement(tag, text) {
  const el=document.createElement(tag);
  el.textContent=text;
  return el;
}
function reportTable(headers, rows) {
  const table=document.createElement("table");
  const header=table.createTHead().insertRow();
  for (const label of headers) header.append(reportElement("th",label));
  const body=table.createTBody();
  for (const values of rows) {
    const row=body.insertRow();
    for(const value of values) row.insertCell().textContent=value == null ? "—" :
      typeof value==="number" ? String(Number(value.toPrecision(9))) :
      typeof value==="object" ? JSON.stringify(value) : String(value);
  }
  return table;
}

function reportArgs(project, version, source="optimize") {
  return {version,rings:project.analysis.rings,grid:project.analysis.grid,
    frequency_lp_mm:project.analysis.frequency,limits:project[source]?.limits ?? null,
    project_requirements:project.requirements ?? null};
}
function renderEngineeringReport(data) {
  const article=document.createElement("article"), input=data.input.lens, args=data.input.args;
  const version=args.version;
  article.append(reportElement("h2","OpticcoPilot · " + input.name),
    reportElement("p","生成时间："+data.generated_at+"　镜头版本："+(version.id ?? "未保存")+
      "　分支："+(version.branch ?? "—")+"　状态："+({saved:"保存版本",dirty:"未保存修改",unsaved:"独立输入"}[version.state])),
    reportElement("p","修改原因："+(version.reason ?? "—")+"　SHA-256："+data.lens_sha256),
    reportElement("p","计算引擎："+Object.entries(data.engines).map(([k,v])=>k+" "+v).join(" · ")),
    reportElement("h3","系统与采样"),
    reportTable(["项目","数值"], [
      ["物距 mm",input.object_distance_mm ?? "无穷远"],["孔径",input.aperture_type+" / "+(input.epd ?? input.aperture_value ?? "随光阑")],
      ...(["imageFNO","workingFNO"].includes(input.aperture_type)?[
        ["F/# 参考波长 nm",input.wavelengths[input.working_fno_line??0]],
        ...(input.surfaces.some(s=>s.surface_type==="toroidal")?[["F/# 方向",(input.fno_axis??"y").toUpperCase()+"Z"]]:[])]:[]),
      ["视场",input.fields.map((_,i)=>systemFieldLabel(input,i)).join(" / ")],["波长 nm",input.wavelengths],["视场权重",input.field_weights ?? "等权"],
      ["波长权重",input.wavelength_weights ?? "等权"],["环境",input.environment ?? "未声明温压"],
      ["偏振 / 瞄准",input.polarization+" / "+input.aiming],["几何采样","六角环 "+data.sampling.rings+
        (input.aperture_type==="objectCone"&&input.cone_sampling?" · "+coneSamplingLabel(input.cone_sampling)+" · 立体角加权":"")],
      ["FFT 网格",data.sampling.fft_grid+" × "+data.sampling.fft_grid],
      ["MTF 观察频率 lp/mm",data.sampling.frequency_lp_mm],["畸变 / 点列参考",data.sampling.distortion_reference?"f-tan / 质心":"— / 质心"],
    ]),
    reportElement("h3","最差工况（仅有效实测结果）"),
    reportTable(["指标","结构","波长 nm","视场","数值"],Object.entries(data.worst).map(([key,r])=>
      [reportMetrics[key] ?? key,r?.configuration,r?.wavelength_nm,r?opticalFieldLabel(r):null,r?.[key]])),
    reportElement("h3","逐结构逐色逐场结果"),
    reportTable(["结构","波长 nm","视场",...Object.values(reportMetrics),"到达/发射"],data.conditions.map(r=>
      [r.configuration,r.wavelength_nm,opticalFieldLabel(r),...Object.keys(reportMetrics).map(k=>r[k]),r.arrived+"/"+r.launched])),
    reportElement("h3","硬约束判定 · "+reportStatus[data.constraints_status]),
    reportElement("p",data.complete ? "已完成各声明工况复算。" : "未完成全部工况；不可据局部结果宣称通过。"));
  if(data.mtf_coverage) {
    const {measured,expected,missing}=data.mtf_coverage;
    article.append(reportElement("p",(data.execution_complete?"结构计算结束":"部分结构计算失败")+
      " · MTF 有效观测 "+measured+" / "+expected+"（逐色、逐场、T/S）"));
    if(missing.length)article.append(reportTable(["结构","波长 nm","视场","方向","频段 lp/mm","缺测原因"],
      missing.map(r=>[r.configuration,r.wavelength_nm,opticalFieldLabel(r),r.axis,r.range_lp_mm?.join(" – "),r.reason])));
  }
  if(args.project_requirements) {
    const requirement=document.createElement("details");
    requirement.append(reportElement("summary","项目需求原始记录（验收以所选方案约束为准）"),
      reportElement("pre",JSON.stringify(args.project_requirements,null,2)));
    article.append(requirement);
  }
  for(const state of data.states) {
    article.append(reportElement("h4",state.name+" · "+reportStatus[state.constraints_status]));
    if(state.error) {
      article.append(reportElement("p","无法复算："+state.error));
      continue;
    }
    const result=state.evaluation;
    article.append(reportTable(["评价函数","综合 RMS μm","加权 RMS μm","结构权重"],[
      [result.merit,result.rms_um,result.weighted_rms_um,state.weight]]));
    if(args.limits != null) {
      const requirements=Object.entries(result.requirements).map(([key,value])=>[key,value]);
      if(requirements.length) article.append(reportTable(["约束设置","值"],requirements));
      article.append(reportElement("p",result.violations.join("；") || "未发现硬约束超限。"));
      if(result.soft_residual_count)article.append(reportElement("p","软目标非零残差 "+result.soft_residual_count+" 项，详见逐行复算。"));
    }
    if(result.operands.length) article.append(reportTable(["行","指标","工况","实算","关系","目标","归一残差","贡献","硬约束","超限"],
      result.operands.map(r=>[r.number,r.metric,r.scope+(r.source_scope?" · "+r.source_scope:""),r.value,r.relation,r.target,r.residual,r.contribution,r.hard,r.violated])));
    const detail=document.createElement("details");
    detail.append(reportElement("summary","已求解镜头与逐面处方"),
      reportTable(["面号","曲率半径 mm","厚度 mm","材料","通光半径 mm","圆锥系数","面型系数","镀膜","光阑"],
        state.lens.surfaces.map((s,i)=>[i+1,s.radius ?? "平面",s.gap,s.n,s.clear,s.conic,
          Object.fromEntries(asphericKeys.map(k=>[k,s[k]])),s.coating,s.stop ? "是":""])));
    article.append(detail);
  }
  return article;
}

function reportAttachment(page) {
  return {
    title:page.querySelector("h3")?.textContent ?? "固定分析",
    description:page.querySelector(".reportDescription")?.textContent ?? "",
    calculation:page.reportRecord ?? null,
    data_available:!!page.reportRecord,
    graphs:page.reportGraphs??[],
    visible_text:page.reportText??null,
    visuals_recorded:page.reportVisualsRecorded??false,
    imported_from:page.reportImportedFrom
  };
}
function previewReportAttachment(page) {
  const attachment=reportAttachment(page), dialog=document.createElement("dialog");
  const header=reportElement("h2","固定附件预览");
  const close=control("返回多图报告",()=>dialog.close());
  header.append(close);
  const panel=document.createElement("div");
  panel.className="panel";
  const copy=page.cloneNode(true);
  copy.querySelectorAll("[id]").forEach(el=>el.removeAttribute("id"));
  copy.querySelectorAll("button,input,select,textarea").forEach(el=>el.remove());
  copy.querySelectorAll("img").forEach(img=>{img.style.maxWidth="100%";img.style.height="auto";});
  panel.append("只读预览固定图文及计算条件，不使用当前镜头重新计算。",copy);
  const calculation=attachment.calculation;
  if(calculation) {
    const last=copy.lastElementChild;
    if(last?.tagName==="DETAILS" && last.querySelector("summary")?.textContent==="采样、参数和镜头数据")
      last.remove();
    const details=document.createElement("details");
    details.open=true;
    const summary=reportElement("summary","原始计算条件 · "+calculation.name);
    const pre=reportElement("pre",JSON.stringify({
      tool:calculation.name,args:calculation.args??null,lens:calculation.lens??null
    },null,2));
    details.append(summary,pre);
    panel.append(details);
    if(!attachment.visuals_recorded){
      const heading=reportElement("h3","原始计算数据");panel.append(heading);
      archivedResultBrowser(calculation,panel);
    }
  } else panel.append("此附件未记录原始计算条件。");
  panel.append(control("导出本附件 JSON",()=>download(attachment,"OpticcoPilot-固定分析附件")));
  dialog.append(header,panel);
  dialog.addEventListener("close",()=>dialog.remove(),{once:true});
  document.body.append(dialog);
  setupResize(dialog);
  dialog.showModal();
}

// 新附件同时保留固定像素图、可见文字和原始计算对象；旧版 JSON 只有计算对象。
function reportAttachmentPackage() {
  return {format:"opticcopilot.analysis-attachments/1",attachments:reportPages.map(reportAttachment)};
}
async function readReportAttachmentFile(file) {
  const data=JSON.parse(await file.text());
  const entries=["opticcopilot.engineering-report/1","opticcopilot.analysis-attachments/1"].includes(data?.format)?
    data.attachments:[data];
  if(!Array.isArray(entries)||!entries.length)throw Error("文件没有可复用的固定分析附件。");
  return validateReportAttachments(entries,file.name);
}
async function validateReportAttachments(entries,filename) {
  if(!Array.isArray(entries))throw Error("报告附件列表格式无效。");
  const imported=[];
  for(const [i,entry] of entries.entries()){
    const label="附件 "+(i+1);
    if(!entry||typeof entry.title!=="string"||!entry.title.trim()||typeof entry.description!=="string"||
      !Object.hasOwn(entry,"calculation")||
      (entry.calculation!==null&&!validArchivedCalculation(entry.calculation))||
      (entry.visible_text!=null&&typeof entry.visible_text!=="string")||
      (entry.visuals_recorded!=null&&typeof entry.visuals_recorded!=="boolean")||
      (entry.imported_from!=null&&typeof entry.imported_from!=="string"))
      throw Error(label+"：不是工作台固定分析附件。");
    const visualsRecorded=entry.visuals_recorded??(Array.isArray(entry.graphs)&&typeof entry.visible_text==="string");
    const graphs=entry.graphs??[];
    await validateArchivedGraphs(graphs,label);
    // 旧 JSON 未保存画布像素。若后端结果自身带原生 PNG，只取这份真实图形；
    // 不把缺失的显示内容当作已保存，也不调用引擎补齐。
    if(!visualsRecorded&&!graphs.length&&typeof entry.calculation?.result?.png==="string"){
      const png="data:image/png;base64,"+entry.calculation.result.png;
      if(archivedPng(png)){
        const graph={label:"原计算记录内 PNG",caption:"旧版文件未记录固定窗图文，此图来自计算结果本身。",legend:[],png};
        await validateArchivedGraphs([graph],label);
        graphs.push(graph);
      }
    }
    imported.push({...entry,graphs,visible_text:entry.visible_text??null,
      visuals_recorded:visualsRecorded,imported_from:entry.imported_from??filename,file_name:filename});
  }
  return imported;
}
function restoreImportedReportAttachment(entry) {
  const page=document.createElement("article"), title=reportElement("h3",entry.title);
  page.append(title);
  if(entry.description){
    const note=reportElement("p",entry.description);note.className="reportDescription";page.append(note);
  }
  page.append(reportElement("p","离线导入 · "+entry.file_name+
    (entry.imported_from!==entry.file_name?" · 记录来源 "+entry.imported_from:"")));
  if(!entry.visuals_recorded)page.append(reportElement("p","旧版报告没有保存完整固定窗图文；仅恢复文件中实际存在的图像及原始计算数据。"));
  renderArchivedGraphs(entry.graphs,page);
  if(entry.visible_text!==null){
    const visible=reportElement("pre",entry.visible_text);
    visible.style.whiteSpace="pre-wrap";visible.style.wordBreak="break-word";
    page.append(visible);
  }
  if(entry.calculation){
    const details=document.createElement("details"), pre=reportElement("pre",JSON.stringify({
      args:entry.calculation.args??null,lens:entry.calculation.lens??null
    },null,2));
    details.append(reportElement("summary","采样、参数和镜头数据"),pre);page.append(details);
  }else page.append(reportElement("p","文件未记录原始计算对象。"));
  page.reportRecord=entry.calculation;
  page.reportGraphs=entry.graphs;
  page.reportText=entry.visible_text;
  page.reportVisualsRecorded=entry.visuals_recorded;
  page.reportImportedFrom=entry.imported_from;
  return page;
}
function reportImportControl(refresh) {
  const root=document.createElement("div"),file=document.createElement("input"),message=document.createElement("p"),list=document.createElement("div");
  file.type="file";file.accept=".json,application/json";
  message.setAttribute("role","status");
  let entries=[],revision=0;
  const add=control("加入选中附件",()=>guard(()=>{
    const picked=[...list.querySelectorAll("input:checked")].map(input=>entries[+input.value]);
    if(!picked.length)throw Error("请至少选择一项附件。");
    if(reportPages.length+picked.length>9)throw Error("最多保留九项固定附件；当前剩余 "+(9-reportPages.length)+" 个位置。");
    reportPages.push(...picked.map(restoreImportedReportAttachment));
    entries=[];list.replaceChildren();add.disabled=true;file.value="";
    message.textContent="已添加 "+picked.length+" 项，原有附件顺序不变。";
    refresh();
  }));
  add.disabled=true;
  file.onchange=async()=>{
    const current=++revision,source=file.files[0];
    entries=[];list.replaceChildren();add.disabled=true;
    if(!source){message.textContent="";return;}
    message.textContent="正在读取 "+source.name+"…";
    try{
      const result=await readReportAttachmentFile(source);
      if(current!==revision||!root.isConnected)return;
      entries=result;
      result.forEach((entry,i)=>{
        const label=document.createElement("label"),check=document.createElement("input");
        check.type="checkbox";check.value=i;check.checked=i<Math.max(0,9-reportPages.length);
        label.append(check," "+entry.title+" · "+entry.graphs.length+" 张图"+(entry.visuals_recorded?"":" · 缺少原固定窗完整图文"));
        list.append(label,document.createElement("br"));
      });
      message.textContent="已读取 "+result.length+" 项，按文件顺序添加所选附件。";
      add.disabled=false;
    }catch(error){if(current===revision)message.textContent=error.message;}
  };
  root.append(bar("导入附件 JSON",file,add),message,list);
  return root;
}
function reportData(data) {
  return {...data,attachments:reportPages.map(reportAttachment)};
}

function reportCsv(data) {
  saveTableCsv(data.input.lens.name+"-engineering",
    ["结构","波长 nm","视场",...Object.values(reportMetrics),"到达","发射","观察频率 lp/mm","MTF 有效方向数","MTF 应测方向数","报告完整"],
    data.conditions.map(r=>[r.configuration,r.wavelength_nm,opticalFieldLabel(r),
      ...Object.keys(reportMetrics).map(k=>r[k]),r.arrived,r.launched,data.sampling.frequency_lp_mm,
      data.mtf_coverage?.measured,data.mtf_coverage?.expected,data.complete?"是":"否"]));
}

function reportLayout(data=null) {
  const panel = info("多图报告 · 专业工程报告");
  const size = document.createElement("select"), source=document.createElement("select");
  for (const [value,name] of [[4,"2 × 2"],[6,"2 × 3"],[9,"3 × 3"]])
    size.add(new Option(name,value));
  for(const [value,name] of [["optimize","已保存优化约束"],["tolerance","已保存公差约束"],["none","不声明验收要求"]])
    source.add(new Option(name,value));
  source.value=savedPlans.has("optimize")?"optimize":savedPlans.has("tolerance")?"tolerance":"none";
  const generate=control("按当前镜头生成专业报告",()=>guard(async()=>{
    const project=await captureProject();
    if(source.value!=="none" && !project[source.value]?.limits)
      throw Error("所选方案没有保存约束，请先保留方案或选择不声明验收要求。");
    const body={lens:project.lens,args:reportArgs(project,versionContext(project),source.value)};
    $("workspaceInfo").close();
    return queueCalculation("professional_report",body,r=>{
      record={name:"professional_report",...body,result:r};
      $("download").disabled=false;
      status((r.complete?"专业工程报告已完成":"专业工程报告有缺测")+" · "+reportStatus[r.constraints_status],!r.complete);
      reportLayout(r);
    });
  }));
  generate.className="primary";
  const downloadReport = control("导出独立 HTML 报告",()=>{});
  const exportAttachments=control("导出附件 JSON",()=>download(reportAttachmentPackage(),"OpticcoPilot-固定分析附件包"));
  const list = document.createElement("div");
  function refresh() {
    list.replaceChildren();
    reportPages.forEach((item,i) => {
      const row = document.createElement("div");
      row.className = "bar";
      const remove = document.createElement("button");
      remove.textContent = "移除";
      remove.onclick = () => { reportPages.splice(i,1); refresh(); };
      const move=to=>{
        if(to===i||to<0||to>=reportPages.length)return;
        const [page]=reportPages.splice(i,1);
        reportPages.splice(to,0,page);
        refresh();
      };
      const up=control("上移",()=>move(i-1)),down=control("下移",()=>move(i+1)),first=control("移至首位",()=>move(0));
      up.disabled=first.disabled=i===0;down.disabled=i===reportPages.length-1;
      const heading=item.querySelector("h3"), title=document.createElement("input"), note=document.createElement("textarea");
      title.value=heading.textContent;title.setAttribute("aria-label","附件 "+(i+1)+" 标题");
      note.value=item.querySelector(".reportDescription")?.textContent??"";
      note.rows=2;note.placeholder="附件说明（可选）";note.setAttribute("aria-label","附件 "+(i+1)+" 说明");
      title.oninput=()=>{if(title.value.trim())heading.textContent=title.value.trim();};
      title.onblur=()=>{title.value=heading.textContent;};
      note.oninput=()=>{
        let description=item.querySelector(".reportDescription");
        if(!description&&note.value){
          description=document.createElement("p");description.className="reportDescription";heading.after(description);
        }
        if(description){description.textContent=note.value;description.hidden=!note.value;}
      };
      row.append(String(i+1),title,note,control("预览",()=>previewReportAttachment(item)),up,down,first,remove);
      list.append(row);
    });
    downloadReport.disabled = !data && !reportPages.length;
    exportAttachments.disabled=!reportPages.length;
  }
  refresh();
  downloadReport.onclick = () => {
    const count = +size.value;
    const pages = [];
    const payload=data ? reportData(data) : reportAttachmentPackage();
    if(data) pages.push('<div class="mainReport">'+renderEngineeringReport(data).outerHTML+'</div>');
    for (let i = 0; i < reportPages.length; i+=count)
      pages.push("<section>" + reportPages.slice(i,i+count).map(block => block.outerHTML).join("") + "</section>");
    // JSON 内的 '<' 作 unicode 转义，镜头名称或说明不会被解析成 HTML。
    const raw=JSON.stringify(payload,exportValue).replace(/</g,"\\u003c");
    const html = `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>OpticcoPilot · 光学分析报告</title>
    <style>body{background:white;color:#20384c;font:14px system-ui;margin:2%}
    section{display:grid;gap:15px;grid-template-columns:repeat(${count===9?3:2},minmax(0,1fr));margin-bottom:15px}
    article{border:1px solid #456;padding:12px;overflow:auto}img,table{max-width:100%}figure{margin:8px 0}
    table{font-size:12px;border-collapse:collapse;margin:8px 0}td,th{padding:5px;border:1px solid #456;text-align:left}
    .mainReport{margin-bottom:20px}h2,h3,h4{break-after:avoid}tr{break-inside:avoid}
    pre,.reportDescription{white-space:pre-wrap;word-break:break-word}summary{cursor:pointer}span{margin-right:10px}
    @media print{section{break-after:page}article{break-inside:avoid}details,button{display:none}body{print-color-adjust:exact}}
    </style><body><h1>OpticcoPilot · 光学分析报告</h1><button id="json">下载完整 JSON 数据附件</button>` +
    pages.join("")+'<script type="application/json" id="report-data">'+raw+'</script>'+
    '<script>document.getElementById("json").onclick=()=>{const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([document.getElementById("report-data").textContent],{type:"application/json"}));a.download="OpticcoPilot-report-data.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};</script></body></html>';
    saveBlob(new Blob([html],{type:"text/html;charset=utf-8"}),"OpticcoPilot-report.html");
  };
  panel.append("按当前采样复算所选结构，可附带已固定分析快照。",
    bar(source,generate),reportImportControl(refresh),list,bar(size,downloadReport,exportAttachments));
  if(data) {
    panel.append(bar(control("导出完整 JSON",()=>download(reportData(data),data.input.lens.name+"-engineering")),
      control("导出工况 CSV",()=>reportCsv(data))),renderEngineeringReport(data));
  }
}
function setupManual() {
  $("tune").onclick = () => guard(tuneSurface);
  $("replaceGlass").onclick = () => guard(replaceGlass);
  $("pinReport").onclick = () => guard(pinReport);
  $("reportLayout").onclick = () => reportLayout();
}

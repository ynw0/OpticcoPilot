"use strict";

const rowMetrics = {
  ADD:"行相加 A + B", SUB:"行相减 A − B", MUL:"行相乘 A × B", DIV:"行相除 A ÷ B",
  MIN:"行最小值", MAX:"行最大值", IF:"条件选择 A 或 B",
};
const metrics = {
  REAR:"光线径向坐标 mm",REAX:"光线 X mm",REAY:"光线 Y mm",REAZ:"光线 Z mm",
  REAA:"方向余弦 L",REAB:"方向余弦 M",REAC:"方向余弦 N",
  YNIP:"近轴 YNI mm", CHRD:"主光线离轴距离 mm", AIMERR:"光阑中心瞄准残差 μm",
  VCX:"X 渐晕压缩", VCY:"Y 渐晕压缩", VDX:"X 渐晕偏移", VDY:"Y 渐晕偏移", VIGN:"瞳遮挡面积比例",
  PUPX:"X 光瞳像差峰值 %", PUPY:"Y 光瞳像差峰值 %",
  ZERN:"Zernike 系数 λ", OPL:"累计光程 mm", AOI:"入射角 °", TCOB:"物方远心偏差 °", TCIM:"像方远心偏差 °",
  RMS: "RMS 半径 μm", R80: "R80 μm", GEO: "最大半径 μm", PASS: "通光比例",
  RMSX:"X 方向 RMS μm", RMSY:"Y 方向 RMS μm",
  FLUX: "透过通量比例", POLYT:"多色 T MTF", POLYS:"多色 S MTF",
  MECS:"MECS X 剪切 MTF", MECT:"MECT Y 剪切 MTF", MECA:"MECA 平均剪切 MTF", FOUC:"FOUC 阴影 RMS 差",
  MTFT: "T / Y MTF", MTFS: "S / X MTF", DIST: "绝对畸变 %", CHIEF: "主光线 Y 像高 mm",
  CRA: "主光线 Y 角 °", WFE: "波前 RMS λ", STREHL: "Strehl 比",
  EPD: "入瞳直径 mm", EFL: "有效焦距 mm", BFL: "末面至无穷远物近轴焦点 mm", IMGDIST:"指定面顶点至像面 mm",
  EFLX:"X 有效焦距 mm", EFLY:"Y 有效焦距 mm", BFLX:"X 后焦距 mm", BFLY:"Y 后焦距 mm",
  FOCUS_OFFSET:"近轴像面偏差 mm（正值在像面后）", FNO: "像方 F/#",
  WFNO:"工作 F/# · 四边缘", SFNO:"弧矢工作 F/# · X", TFNO:"子午工作 F/# · Y",
  MAXSLOPE:"最大绝对斜率", INFLECT:"拐点数", SLOPEREV:"斜率反向变化量", BFSDEV:"最佳拟合球最大偏离 μm", BFSRMS:"最佳拟合球 RMS μm",
  CURV:"曲率 mm⁻¹", CONIC:"圆锥系数", TTL: "首面至像面 mm", GAP: "轴向间距 mm", EDGE: "公共半径处边厚 mm", MINGAP: "最小轴向间隙 mm",
  BOREGAP:"镜筒单边间隙 mm", SPACER:"平隔圈可用厚度 mm", MINTH:"全径最小片厚 mm", MINEDGE:"环带最小边厚 mm", AXSPAN:"镜组轴向包络 mm",
  ...rowMetrics,
};

// 有效入瞳分析与渐晕操作数共用输入范围。径向环数由分析或优化方案提供。
const pupilControls={
  pupil_spokes:["初始方位数",48,8,144,4],
  pupil_tolerance:["半径容差",0.00001,1e-8,0.001,"any"],
  pupil_refinements:["加密级数（0 关闭）",0,0,5,1],
  pupil_area_tolerance:["面积比容差",0.0001,1e-8,0.1,"any"],
};
function operandEditor(current, operands, number, select) {
  const isRay = key => key.startsWith("REA") || key === "OPL" || key === "AOI";
  const options = values => [["", "全部"], ...values.map(v => [v, v])];
  const body = $("operands");
  body.replaceChildren();
  function add(op) {
    const tr = body.insertRow();
    const choice = (pairs, value, title) =>
      select(tr.insertCell(), pairs, value ?? "", title);
    const metric = choice(Object.entries(metrics), op.metric, "评价指标");
    const index = document.createElement("strong");
    const config = select(tr.cells[0], [], "", "适用结构");
    config.required = false;
    tr.cells[0].insertBefore(index, config);
    tr.referencesConfig = section => config.selectedOptions[0]?.section === section;
    tr.refreshConfigs = () => {
      const selected = config.selectedOptions[0];
      config.replaceChildren(new Option("全部结构", ""), new Option("仅基准", "基准"));
      for (const c of $("configs").children) {
        const option = new Option(c.label(), c.label());
        option.section = c;
        config.add(option);
        if (c === selected?.section) option.selected = true;
      }
      if (!selected?.section) config.value = selected?.value ?? op.configuration ?? "";
    };
    tr.refreshConfigs();
    const angle = choice([["","全部"],...current.fields.map((_,i)=>[i+1,systemFieldLabel(current,i)])],
      planFieldNumber(current,op), "视场");
    const wave = choice(options(current.wavelengths), op.wavelength_nm, "波长");
    for (const el of [angle, wave]) {
      if (el.selectedIndex === -1) throw Error("操作数指定的视场或波长已变更，请核对参数框。");
      el.required = false;
    }
    const surface = choice([["image","像面"],["all","全部"],...current.surfaces.map((_,i)=>[i+1,i+1])],
      op.surface ?? (op.metric === "CHRD" ? "all" : isRay(op.metric) ? "image" : 1),"面号");
    const px = number(tr.insertCell(),"",op.px ?? 0,true);
    const py = number(tr.insertCell(),"",op.py ?? 0,true);
    const barrelInputs = [
      [1,"diameter_mm","镜片外径 mm"],[2,"inner_diameter_mm","筒内径 mm"],
      [4,"start_mm","起点 Z mm"],[5,"end_mm","终点 Z mm"]
    ].map(([column,key,title])=>{
      const td=tr.cells[column], read=number(td,title,op[key],true);
      const label=td.lastElementChild;
      return {key,read,label,input:label.querySelector("input")};
    });
    const cell = tr.insertCell();
    const frequency = number(cell, "", op.frequency_lp_mm ?? $("frequency").value, true);
    const freqInput = cell.querySelector("input");
    const innerRadius = number(cell, "", op.inner_radius_mm);
    const rimInput = cell.lastElementChild.querySelector("input");
    rimInput.setAttribute("aria-label","环带内半径 mm");
    rimInput.min="0";
    const outerRadius = number(cell, "", op.outer_radius_mm);
    const outerInput = cell.lastElementChild.querySelector("input");
    outerInput.setAttribute("aria-label","隔圈外半径 mm");
    outerInput.placeholder="外半径";
    outerInput.min="0";
    let zernike,waveForm;
    const formula = document.createElement("div");
    formula.className = "operandFormula";
    tr.cells[1].append(formula);
    function reference(title, value) {
      const label = document.createElement("label");
      label.textContent = title;
      formula.append(label);
      const field = select(label, [], "", title);
      field.ref = value == null ? null : body.rows[value - 1];
      field.onchange = () => { field.ref = body.rows[+field.value - 1]; };
      return field;
    }
    const condition = reference("条件行", op.condition_row);
    const pupilBox=document.createElement("div");
    pupilBox.className="operandFormula";
    tr.cells[3].append(pupilBox);
    const pupilInputs=Object.entries(pupilControls).map(([key,[title,value,min,max,step]])=>{
      const read=number(pupilBox,title,op.pupil_sampling?.[key]??value,true);
      const input=pupilBox.lastElementChild.querySelector("input");
      Object.assign(input,{min,max,step});
      return {key,read,input,value};
    });
    const a = reference("来源行 A", op.row_a), b = reference("来源行 B", op.row_b);
    const refs = [condition, a, b];
    tr.refreshRefs = () => {
      index.textContent = "#" + (tr.sectionRowIndex + 1);
      for (const field of refs) {
        if (field.disabled) continue;
        field.replaceChildren(new Option("选择行", ""));
        for (let i = 0; i < tr.sectionRowIndex; i++) {
          const row = body.rows[i];
          field.add(new Option("#" + (i + 1) + " · " + row.cells[0].querySelector("select").value, i + 1));
          if (field.ref === row) field.value = String(i + 1);
        }
      }
    };
    const relation = choice([["=", "="], ["<=", "≤"], [">=", "≥"]], op.relation ?? "=", "关系");
    const target = number(tr.insertCell(), "", op.target ?? 0, true);
    const scale = number(tr.insertCell(), "", op.scale ?? 1, true);
    const weightCell=tr.insertCell();
    const weight = number(weightCell, "", op.weight ?? 1, true);
    const weightInput=weightCell.querySelector("input");
    weightInput.min="0";
    weightInput.title="权重为 0 时仅监视，不计入评价值";
    const hard = document.createElement("input");
    hard.type = "checkbox";
    hard.checked = op.hard ?? false;
    hard.setAttribute("aria-label", "硬约束");
    tr.insertCell().append(hard);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "删除";
    tr.references = row => refs.some(field => !field.disabled && field.ref === row);
    remove.onclick = () => {
      const dependent = Array.from(body.rows).find(other => other.references(tr));
      if (dependent) {
        $("planError").textContent = "第 " + (dependent.sectionRowIndex + 1) + " 行正在引用本行，请先修改引用。";
        return;
      }
      tr.remove();
      $("planError").textContent = "";
      for (const row of body.rows) row.refreshRefs();
    };
    tr.insertCell().append(remove);
    const refresh = () => {
      const key = metric.value;
      const ray = isRay(key);
      const chief = key === "CHRD";
      const combined = Object.hasOwn(rowMetrics, key);
      formula.hidden = !combined;
      const barrel = key==="BOREGAP";
      angle.hidden = combined || barrel;
      wave.hidden = barrel;
      for (const field of barrelInputs) field.input.disabled=field.label.hidden=!barrel;
      if(barrel)relation.value=">=";
      relation.disabled=barrel;
      tr.cells[1].colSpan = combined ? 6 : 1;
      const pupil=["VIGN","VCX","VCY","VDX","VDY"].includes(key);
      if(key==="ZERN"&&!zernike)zernike=zernikeOperand(tr.cells[3],op,number);
      zernike?.show(key==="ZERN");
      pupilBox.hidden=!pupil;
      const contrast=["MECS","MECT","MECA"].includes(key),waveMetric=contrast||key==="FOUC";
      if(waveMetric&&!waveForm)waveForm=waveOperand(tr.cells[3],op);
      waveForm?.show(waveMetric,key==="FOUC");
      surface.hidden=pupil||key==="ZERN"||waveMetric;
      tr.cells[3].colSpan=contrast?3:surface.hidden?4:1;
      for(const field of pupilInputs)field.input.disabled=!pupil;
      for (let i = 2; i <= 6; i++) tr.cells[i].hidden = combined || (surface.hidden && i>3 && !(contrast&&i===6));
      for (const field of refs) {
        field.parentElement.hidden = field.disabled = !combined || (field === condition && key !== "IF")
          || (field === b && ["MIN","MAX"].includes(key));
      }
      const wasDisabled = surface.disabled;
      surface.disabled = !ray && !chief && !["IMGDIST","CURV","CONIC","MAXSLOPE","INFLECT","SLOPEREV","BFSDEV","BFSRMS","EDGE","GAP","MINGAP","BOREGAP","SPACER","MINTH","MINEDGE","YNIP"].includes(key);
      surface.options[0].hidden = surface.options[0].disabled = !ray;
      surface.options[1].hidden = surface.options[1].disabled = !chief;
      if (chief && (wasDisabled || surface.value === "image")) surface.value = "all";
      if (!chief && surface.value === "all") surface.value = ray ? "image" : "1";
      if (!ray && surface.value === "image") surface.value = "1";
      if (key === "AIMERR") surface.value = String(current.surfaces.findIndex(s => s.stop) + 1);
      for (const cell of [tr.cells[4], tr.cells[5]]) {
        const input = cell.querySelector("input");
        input.disabled = !ray;
        input.parentElement.hidden=barrel;
        if (chief || key === "AIMERR") input.value = "0";
      }
      wave.disabled = combined || ["IMGDIST","CURV","CONIC","MAXSLOPE","INFLECT","SLOPEREV","BFSDEV","BFSRMS","EDGE","GAP","MINGAP","BOREGAP","SPACER","MINTH","MINEDGE","AXSPAN","TTL"].includes(key);
      angle.disabled = wave.disabled || ["EPD", "EFL", "BFL", "EFLX", "EFLY", "BFLX", "BFLY", "FOCUS_OFFSET", "FNO", "YNIP"].includes(key);
      wave.disabled ||= ["POLYT","POLYS"].includes(key);
      freqInput.disabled = !contrast && !["MTFT", "MTFS", "POLYT", "POLYS"].includes(key);
      const spacer=key==="SPACER";
      rimInput.disabled = rimInput.parentElement.hidden = !spacer && key !== "MINEDGE";
      rimInput.required = outerInput.required = spacer;
      rimInput.placeholder=spacer?"内半径":"公共半径";
      outerInput.disabled = outerInput.parentElement.hidden = !spacer;
      freqInput.parentElement.hidden = !rimInput.disabled;
      hard.disabled = relation.value === "=" || weight() === 0;
    };
    weightInput.oninput = relation.onchange = refresh;
    metric.onchange = () => {
      refresh();
      for (let row = tr; row; row = row.nextElementSibling) row.refreshRefs();
    };
    refresh();
    tr.refreshRefs();
    tr.operand = () => ({
      metric: metric.value, relation: relation.value, target: target(),
      configuration: config.value || null,
      row_a: a.disabled ? null : +a.value, row_b: b.disabled ? null : +b.value,
      condition_row: condition.disabled ? null : +condition.value,
      scale: scale(), weight: weight(), hard: !hard.disabled && hard.checked,
      field_number: !angle.disabled && angle.value !== "" ? +angle.value : null,
      wavelength_nm: !wave.disabled && wave.value ? +wave.value : null,
      surface: surface.disabled || ["image","all"].includes(surface.value) ? null : +surface.value,
      px:isRay(metric.value) ? px() : 0, py:isRay(metric.value) ? py() : 0,
      frequency_lp_mm: freqInput.disabled ? null : frequency(),
      ...(metric.value==="ZERN"?zernike.read():{zernike_j:null}),
      ...(waveForm?.read()??{}),
      inner_radius_mm: rimInput.disabled ? null : innerRadius(),
      outer_radius_mm: outerInput.disabled ? null : outerRadius(),
      ...(metric.value==="BOREGAP"?Object.fromEntries(barrelInputs.map(f=>[f.key,f.read()])):{}),
      ...(!pupilBox.hidden && pupilInputs.some(f=>f.read()!==f.value)
        ?{pupil_sampling:Object.fromEntries(pupilInputs.map(f=>[f.key,f.read()]))}:{}),
    });
  }
  for (const op of operands) add(op);
  $("addOperand").onclick = () => add({metric: "RMS", scale: 10});
  const values=()=>Array.from(body.rows,tr=>tr.operand());
  values.append=items=>items.forEach(add);
  values.replace=items=>{body.replaceChildren();values.append(items);};
  return values;
}

function glassTrialSource(entry,row,time=entry.time??null) {
  const {surface,reference,reference_material,reoptimized,selected_glass,power_target}=entry.result;
  // The archive already stores the actual lens and plan beside its read-only evidence.
  const {alternative,...sample}=row;
  return {tool:"substitute",time,input_revision:entry.input_revision??null,
    input_lens:entry.lens??entry.result.input_lens??null,arguments:entry.args??entry.arguments,
    result:{surface,reference,reference_material,reoptimized,selected_glass,power_target,samples:[sample]}};
}

function glassPowerTable(panel,data,rows){
  const target=data.power_target;
  if(!target)return;
  const title="S"+data.surface+"–S"+(data.surface+1)+" 单片光焦度 · "+target.wavelength_nm+" nm";
  panel.append(reportElement("p","基准结构 · 调整 "+target.adjustable.map(n=>"S"+n).join("、")+
    " · Optiland 复核容差 "+target.tolerance_dpt+" D。"+(data.reoptimized?"重优化可继续改变曲率和厚度。":"")));
  const values=(stage,glass,r)=>[stage,glass,r.front_radius_mm??"∞",r.back_radius_mm??"∞",
    r.power_dpt,r===target?null:r.power_dpt-target.power_dpt];
  const readings=[values("原处方",data.reference_material.glass,target)];
  for(const row of rows){
    if(row.power_adjustment)readings.push(values("替换后",row.glass,row.power_adjustment));
    if(row.optimized_element)readings.push(values("重优化后",row.glass,row.optimized_element));
  }
  opticalTable(panel,title,["阶段","材料","前 R mm","后 R mm","光焦度 D","相对原处方 ΔD"],readings);
}

function exportGlassConditions(data) {
  const ref=data.reference, states=ref.configurations??[ref];
  const headers=[
    "面号","原介质","完整牌号","状态","原因","同条件重优化","复核环数","结构","波长 nm","视场",
    "原材料焦距 mm","替换后焦距 mm","原材料 RMS μm","替换后 RMS μm","ΔRMS μm",
    "原材料到达数","原材料发射数","替换后到达数","替换后发射数","原材料相对通量","替换后相对通量"
  ];
  const rows=[];
  for(const row of data.samples) {
    const common=[data.surface,data.reference_material.glass,row.glass,row.state,
      row.error||row.violations?.join("，"),data.reoptimized,ref.rings];
    if(!row.field_comparison) {
      rows.push([...common,...Array(headers.length-common.length).fill(null)]);
      continue;
    }
    row.field_comparison.configurations.forEach((state,i)=>state.lines.forEach((line,j)=>{
      const base=states[i].lines[j];
      line.fields.forEach((field,k)=>{
        const old=base.fields[k];
        rows.push([...common,state.name,line.wavelength_nm,opticalFieldLabel(field),base.efl_mm,line.efl_mm,
          old.rms_um,field.rms_um,field.delta_rms_um,old.arrived,old.launched,field.arrived,field.launched,
          old.mean_intensity,field.mean_intensity]);
      });
    }));
  }
  saveTableCsv("第"+data.surface+"面-玻璃逐工况复核",headers,rows);
}

function glassTrialPanel(entry,code=entry.result.selected_glass) {
  const data=entry.result, ref=data.reference;
  const panel=info("第 "+data.surface+" 面 · 玻璃逐工况复核");
  panel.classList.add("candidateStudy","glassTrials");
  const pick=document.createElement("select"), detail=document.createElement("section");
  pick.setAttribute("aria-label","复核玻璃牌号");
  const states={pass:"通过",optical_fail:"光学超限",material_fail:"材料不符",error:"计算失败"};
  for(const row of data.samples) {
    const label=row.glass===data.selected_glass ? "系统推荐" : states[row.state];
    pick.add(new Option(row.glass+" · "+label,row.glass));
  }
  const initial=data.samples.find(r=>r.glass===code)??data.samples.find(r=>r.alternative)??
    data.samples.find(r=>r.field_comparison)??data.samples[0];
  pick.value=initial.glass;
  const baseLabel=data.reoptimized ? "原材料同条件重优化" : "原处方";
  panel.append(bar(pick,control("导出逐工况 CSV",()=>exportGlassConditions(data))),
    reportElement("p","基准为"+baseLabel+"　·　"+data.reference_material.glass+"　·　"+ref.rings+" 环复核"),detail);
  const location=p=>p.configuration+" · "+p.wavelength_nm+" nm · "+opticalFieldLabel(p);
  function draw(){
    const row=data.samples[pick.selectedIndex], comparison=row.field_comparison, alt=row.alternative;
    detail.replaceChildren();
    if(row.error) detail.append(reportElement("p",row.error));
    for(const message of row.violations??[]) detail.append(reportElement("p",message));
    glassPowerTable(detail,data,[row]);
    if(!comparison) return;
    const worst=comparison.worst_rms, increase=comparison.largest_rms_increase;
    const score=reportElement("strong","加权 RMS "+fmt(ref.weighted_rms_um,5)+" → "+fmt(row.rms_um,5)+
      " μm　·　评价函数 "+fmt(ref.merit,6)+" → "+fmt(row.merit,6));
    const local=reportElement("p",increase ?
      "RMS 增大 "+comparison.increased_count+" / "+comparison.condition_count+" 个工况，最大增幅出现在 "+
        location(increase)+"　"+fmt(increase.reference_rms_um,5)+" → "+fmt(increase.rms_um,5)+" μm" :
      "已复核 "+comparison.condition_count+" 个工况，各工况 RMS 均未增大。");
    if(increase) local.className="rmsIncrease";
    detail.append(score,local,reportElement("p","替换后最大 RMS "+fmt(worst.rms_um,5)+" μm　·　"+location(worst)));
    if(alt) {
      const name="第 "+data.surface+" 面 · "+row.glass;
      const source=glassTrialSource(entry,row);
      const message=reportElement("span","");
      const save=control("收藏到候选档案",()=>{
        if(candidateArchive.length>=30) {
          message.textContent="候选档案已达 30 项，请先整理档案。";
          return;
        }
        storeCandidate(name.slice(0,120),baseLabel+" · "+ref.rings+" 环复核 · "+row.glass+
          " · 加权 RMS "+row.rms_um+" μm",{lens:alt.lens,plan:alt.candidate_plan,source});
        save.disabled=true;
        message.textContent="已收藏，随工程保存。";
        refreshProjectState();
      });
      const review=control("送入候选区",()=>guard(()=>{
        if(reviewStoredCandidate(name,alt.lens,alt.candidate_plan,source)) expandCandidate(true);
      }));
      review.className="primary";
      detail.append(bar(review,save,control("导出镜头",()=>download(alt.lens,"玻璃复核-"+row.glass.split(":").at(-1))),message));
    }
    studyCurves(detail,[{label:baseLabel,report:ref},{label:row.glass,report:comparison}],increase??worst);
  }
  pick.onchange=draw;
  draw();
}

function studyResult(name, data, entry=null) {
  const historical = entry !== null;
  entry ??= record;
  openWindow("analysis","评价与公差结果");
  const panel = $("diagnostic");
  $("analysis").scrollIntoView({block: "nearest"});
  $("view").value = "study";
  analysisOptions();
  markLiveAnalysisCurrent(entry,historical);
  panel.replaceChildren();
  const title = document.createElement("h3");
  title.textContent = {zoom_sweep:"变焦行程",tolerance_replay:"公差样本复算",merit:"评价函数", optimize:"优化复核", scan:"参数扫描", sensitivity:"灵敏度与 RSS 误差预算", inverse_sensitivity:"逆灵敏度分析"}[name];
  if (name === "tolerance") title.textContent = "蒙特卡洛良率与评价函数分布";
  if(historical) {
    title.textContent="历史结果 · "+entry.lens.name+" · "+title.textContent;
    panel.append(bar("按当时的镜头和参数计算",control("导出此记录",()=>download(entry,entry.name))));
  }
  panel.append(title);
  if(name==="zoom_sweep") return zoomReport(data,entry);
  if (name === "tolerance_replay") return replayReport(data,entry);
  if (name === "tolerance") {
    panel.append("合格 " + data.passed + " · 不合格 " + data.failed + "（含几何无效 " +
      data.invalid + "）· 未确定 " + data.unknown + " · 良率可能范围 " +
      data.possible_range.map(n => fmt(n*100,2) + "%").join(" – "));
    if (data.histogram) {
      const {counts,edges,percentiles} = data.histogram;
      const plot = document.createElement("div");
      plot.className = "histogram";
      counts.forEach((count,i) => {
        const bar = document.createElement("div");
        bar.style.height = (count/Math.max(...counts)*100) + "%";
        bar.title = edges[i].toPrecision(5)+" 至 "+edges[i+1].toPrecision(5)+" · "+count+" 次";
        plot.append(bar);
      });
      panel.append(plot,"仅统计有数值结果的试次 · P5 / 中位 / P95 " +
        percentiles.map(n => n.toPrecision(5)).join(" / "));
      analysisTable(["评价函数下界","上界","频数"],counts.map((n,i)=>
        [edges[i].toPrecision(6),edges[i+1].toPrecision(6),n]));
    }
    if (data.errors.length) analysisTable(["未确定样本","原因"], data.errors.map(r=>[r.sample,r.error]));
    toleranceReport(data,entry);
    return;
  }
  if (name === "substitute") {
    const rows=data.samples, ref=data.reference, original=data.reference_material;
    const medium=typeof original.glass==="string" ? original.glass : "n = "+original.glass;
    title.textContent=(historical ? "历史结果 · "+entry.lens.name+" · " : "")+
      "第 "+data.surface+" 面 · 玻璃替换"+(data.reoptimized ? "重优化" : "复核");
    panel.append(reportElement("p","本地 Optiland　·　原介质 "+medium+"　·　"+ref.rings+" 环复算　·　"+
      (data.reoptimized ? "相对原材料同条件重优化结果" : "相对当前处方")));
    const change=(value,base,digits)=>{
      if (value==null) return "—";
      const delta=value-base;
      return (delta>0 ? "+" : "")+fmt(delta,digits);
    };
    const referenceIssues=[...original.violations,...ref.violations];
    analysisTable(["材料","加权 RMS μm","ΔRMS μm","评价函数","Δ评价函数","RMS 增大","复核结果"],[
      ["原材料基准",fmt(ref.weighted_rms_um,4),"—",fmt(ref.merit,6),"—","—",
        referenceIssues.join("，")||"满足已设约束"],
      ...rows.map(r=>[r.glass,fmt(r.rms_um,4),change(r.rms_um,ref.weighted_rms_um,4),
        fmt(r.merit,6),change(r.merit,ref.merit,6),r.field_comparison ?
          r.field_comparison.increased_count+" / "+r.field_comparison.condition_count : "—",
        r.error||r.violations?.join("，")||(r.glass===data.selected_glass ? "系统推荐" : "满足已设约束")])
    ]);
    const table=panel.lastElementChild;
    rows.forEach((row,i)=>{
      if(!row.field_comparison) return;
      const cells=table.tBodies[0].rows[i+1].cells;
      if(row.field_comparison.increased_count) cells[5].className="rmsIncrease";
      cells[6].append(document.createElement("br"),control("逐场对照",()=>glassTrialPanel(entry,row.glass)));
    });
    panel.append(bar(control("全部牌号逐工况 CSV",()=>exportGlassConditions(data))));
    glassPowerTable(panel,data,rows);
    const focus=reportElement("details","");
    focus.append(reportElement("summary",(ref.configurations ? "基准结构 · " : "")+
      "逐色焦距 mm"+(data.reoptimized ? "与重优化前后对照" : "")));
    const extra=data.reoptimized ? ["优化前评价","评价次数"] : [];
    analysisTable(["材料",...ref.lines.map(line=>line.wavelength_nm+" nm"),...extra],[
      ["原材料基准",...ref.lines.map(line=>fmt(line.efl_mm,4)),
        ...(data.reoptimized ? [fmt(data.before.merit,6),data.reference_optimization.evaluations] : [])],
      ...rows.map(r=>[r.glass,...ref.lines.map((_,i)=>fmt(r.efl_mm?.[i],4)),
        ...(data.reoptimized ? [fmt(r.fixed_merit,6),r.optimization?.evaluations??"—"] : [])])
    ],focus);
    panel.append(focus);
    const sources=[["原材料",data.reference_material],...rows.filter(r=>r.material).map(r=>[r.glass,r.material])];
    analysisTable(["材料","目录","nd","Vd","各谱线 Δn/ΔT K⁻¹","供货","报价","采购来源","缺失或超限"],
      sources.filter(([,m])=>m).map(([label,m])=>[label,m.catalog??"—",fmt(m.nd,6),fmt(m.vd,3),
        m.mean_dn_dt_per_k?.map(n=>n.toExponential(4)).join(" / ")??"—",
        m.available==null?"未知":m.available?"可供货":"不可供货",
        m.unit_cost==null?"未知":m.unit_cost+" "+m.cost_basis,m.procurement_source??"—",
        [...m.violations,...m.missing].join("；")||"—"]));
    if(data.improved) panel.append("最优合格候选："+data.selected_glass+" · "+
      (data.improvement_reason==="material_constraints"?"满足原材料不能确认或超出的材料限制":"相对原材料评价改善"));
    else panel.append("未找到相对同条件原材料改善且满足所有已设限制的替换候选。");
    return;
  }
  if (name === "scan") {
    const rows = data.samples;
    const v = data.variable;
    chart("评价函数 / 面 " + v.surface + " · " + v.parameter, rows.map(r => r.value),
      [{name:data.rings+" 环复算", y:rows.map(r => r.merit ?? null)}]);
    analysisTable(["参数", "评价函数", "RMS μm", "状态"],
      rows.map(r => [r.value.toPrecision(6), fmt(r.merit, 6), fmt(r.rms_um), sampleState(r)]));
    return;
  }
  if (name === "sensitivity") {
    const rss = data.rss;
    const faceLabel = r => r.end_surface ? `S${r.surface}–S${r.end_surface}` : r.zernike_j ? `S${r.surface} Z${r.zernike_j}` : `S${r.surface}`;
    panel.append("单项扰动 · 名义评价值 "+fmt(data.nominal.merit,6)+" · 名义调节量 "+fmt(data.nominal_shift,6));
    if (rss) {
      const p = document.createElement("p");
      p.textContent = `RSS 误差预算：合成恶化量 +${fmt(rss.rss_degradation,5)} · 预计评价值 ${fmt(rss.predicted_merit,5)}`
        + (rss.predicted_rms_um != null ? ` · 预计 RMS ${fmt(rss.predicted_rms_um,4)} μm（+${fmt(rss.rss_rms_change_um,4)} μm）` : "");
      panel.append(p);
      if (rss.top_contributors?.length) {
        const h = document.createElement("h4");
        h.textContent = "主导误差源排序（RSS 方差贡献）";
        panel.append(h);
        analysisTable(["排名", "面 / 元件", "参数", "σ", "恶化量", "RMS 变化 μm", "方差占比 %", "累计 %"],
          rss.top_contributors.map(c => [c.rank, faceLabel(c), c.parameter, c.sigma,
            fmt(c.degradation, 5), fmt(c.rms_change_um, 4), fmt(c.contribution_pct, 1) + "%", fmt(c.cumulative_pct, 1) + "%"]));
      }
    }
    analysisTable(["面 / 元件", "参数", "σ", "−σ", "调节量", "+σ", "调节量", "斜率", "最大变化", "占比 %"],
      data.rows.map(r => [faceLabel(r), r.parameter, r.sigma,
        fmt(r.minus.merit, 5) + " " + sampleState(r.minus),fmt(r.minus.shift,6),
        fmt(r.plus.merit, 5) + " " + sampleState(r.plus),fmt(r.plus.shift,6),
        fmt(r.slope, 5), fmt(r.max_abs_change, 5), r.contribution_pct == null ? "—" : fmt(r.contribution_pct, 1) + "%"]));
    return;
  }
  if (name === "inverse_sensitivity") {
    const faceLabel = r => r.end_surface ? `S${r.surface}–S${r.end_surface}` : r.zernike_j ? `S${r.surface} Z${r.zernike_j}` : `S${r.surface}`;
    const stMap = {solved:"精确求解", at_max_bound:"达放宽上限", at_min_bound:"达收紧下限"};
    panel.append(`逆灵敏度（${data.mode==="increment"?"增量":"上限"}）· 名义评价值 ${fmt(data.nominal.merit,6)} · 目标上限 ${fmt(data.target_merit,6)} · 收紧 ${data.tightened_count} 项 / 放宽 ${data.loosened_count} 项`);
    if (data.recommended_deviations?.length) {
      panel.append(bar(control("将建议公差写入当前公差草稿", () => {
        try {
          if ($("mode").value !== "tolerance") { $("mode").value = "tolerance"; updateMode(); }
          const cur = JSON.parse($("args").value);
          cur.deviations = data.recommended_deviations;
          $("args").value = JSON.stringify(cur, null, 2);
          savePlanDraft();
          setStatus("已将逆灵敏度建议公差写入当前公差草稿。");
        } catch (e) { setStatus("写入公差草稿失败：" + e.message); }
      })));
    }
    analysisTable(["面 / 元件", "参数", "原 σ", "− 允许极限", "+ 允许极限", "建议 σ", "缩放比", "状态"],
      data.rows.map(r => [faceLabel(r), r.parameter, r.sigma,
        fmt(r.minus_limit, 5), fmt(r.plus_limit, 5), fmt(r.recommended_sigma, 5),
        fmt(r.scale_ratio, 3) + "×",
        `${stMap[r.minus_status] || r.minus_status} / ${stMap[r.plus_status] || r.plus_status}`]));
    return;
  }
  const a = data.before ?? data, b = data.after ?? data;
  panel.append(b.rings+" 环 · 评价函数 " + (data.before ? fmt(a.merit, 6) + " → " : "") +
    fmt(b.merit, 6) + " · " + (b.violations.join("；") || "满足已设硬约束"));
  if(data.stages){
    analysisTable(["阶段","变量数","评价次数","阶段初值","阶段末值","采用","求解状态"],data.stages.map(s=>[
      s.stage,s.variables?.length??"—",s.evaluations,fmt(s.before,7),fmt(s.after,7),s.accepted?"是":"否",s.status??""
    ]),panel);
    for(const stage of data.stages){
      if(stage.model_glass)analysisTable(["模型玻璃面","nd","Vd"],stage.model_glass.map(g=>
        [g.surface,fmt(g.nd,7),fmt(g.vd,5)]),panel);
      if(stage.trials)analysisTable(["实材组合","评价值","约束与追迹"],stage.trials.map(t=>[
        Object.entries(t.materials).map(([n,v])=>"S"+n+" "+v).join(" · "),t.error?"—":fmt(t.merit,7),
        t.error??(t.violations.join("、")||"通过")]),panel);
    }
  }
  if (data.trajectory) panel.append(bar(control(data.stages?"回放最终阶段":"回放优化轨迹",()=>optimizationTrajectory(data)),
    data.evaluations+" 次搜索 · "+data.invalid+" 次无效搜索 · "+data.verification_evaluations+" 次加密复核"));
  if (data.runs?.length && ["orthogonal", "dls", "hammer"].includes(data.method)) solverReport(data, panel, entry, historical);
  if (data.hammer) panel.append(bar(data.selected_start
    ? "以下为搜索入选方案的复核数据 · 起点 "+data.selected_start
    : "以下为原设计的复核数据"));
  if (b.configurations) configurationReport(a,b);
  else if (b.operands.length) operandReport(a,b);
  else {
    const axis=b.requirements?.rms_axis??"radial";
    const label=axis==="radial"?"径向":axis.toUpperCase()+" 方向";
    panel.append(bar(label+"加权 RMS · "+(data.before?fmt(Math.sqrt(a.merit),5)+" → ":"")+
      fmt(Math.sqrt(b.merit),5)+" μm · 评价值单位 μm²"));
    if(axis!=="radial"||b.lines[0].paraxial_axes)showLines(b,panel);
  }
}

function sampleState(row) {
  return row.error || row.violations?.join("；") || {pass:"合格",fail:"超限",invalid:"无效",unknown:"未确定"}[row.state];
}

function solverReport(data, panel, entry, historical) {
  const hammer = data.method === "hammer";
  const orthogonal = data.method === "orthogonal";
  const title = orthogonal ? "正交下降" : hammer ? "本地 Hammer" : "阻尼最小二乘";
  const display = n => n == null ? "—" : Number(n.toPrecision(6));
  const select = document.createElement("select");
  select.setAttribute("aria-label", "查看"+title+"起点");
  data.runs.forEach((run,i) => select.add(new Option(
    `起点 ${i+1}${i+1 === data.selected_start ? " · 入选" : ""} · ${run.solver_status}`, i)));
  select.selectedIndex = (data.selected_start ?? 1) - 1;
  const details = document.createElement("div");
  const labels = data.variable_order.map((v,i) =>
    `${i+1} · ${v.configuration} S${v.surface}${v.group_end ? "–S"+v.group_end : ""} ${v.parameter}`);
  const hits = step => step.bounds.map(b => b.index+(b.side==="lower" ? " 下限" : " 上限")).join("、");
  function exportSteps() {
    if (orthogonal) {
      const rows = data.runs.flatMap((run,i) => run.orthogonal.steps.map(s => [
        i+1,run.solver_status,s.sweep,s.axis,...s.interval,s.evaluations,s.cost,s.next_cost,
        s.t,JSON.stringify(s.samples),...s.direction,...s.delta
      ]));
      return saveTableCsv(title,["起点","停止原因","轮","方向","下界","上界","累计评价","步前平方和",
        "步后平方和","接受步","试探记录",...labels.map(k=>"方向 "+k),...labels.map(k=>"Δ "+k)],rows);
    }
    const rows = data.runs.flatMap((run,i) => run.dls.steps.map((s,j) => [
      i+1,run.solver_status,j+1,s.evaluations,s.damping,s.cost,s.trial_cost,s.predicted_decrease,
      s.gain_ratio,s.step_norm,hits(s),s.accepted ? "接受" : "拒绝",s.error,...s.delta
    ]));
    saveTableCsv("DLS",["起点","停止原因","试步","累计评价","阻尼","步前残差平方和","试步残差平方和",
      "预测下降","增益比","归一化步长","触界","状态","异常",...labels.map(label=>"Δ "+label)],rows);
  }
  const showChecks = hammer ? hammerReport(data, panel, entry, labels, display, historical) : null;
  select.onchange = () => {
    const run = data.runs[select.selectedIndex], d = orthogonal ? run.orthogonal : run.dls;
    details.replaceChildren();
    details.append(`搜索 ${run.evaluations} 次 · 无效 ${run.invalid} 次 · 复核 ${run.verification_evaluations} 次 · ` +
      `接受 ${d.accepted_steps} / ${d.steps.length} 步`);
    if (!orthogonal) details.append(` · λ ${display(d.initial_damping)} → ${display(d.final_damping)}`);
    if (d.last_error) details.append(bar("最近一次无效评价 · "+d.last_error));
    analysisTable(["变量（原单位）","下限","初值","求解器末点","上限"],
      data.variable_order.map((v,i)=>[labels[i],v.lower,display(run.initial[i]),display(d.final[i]),v.upper]),details);
    if (hammer) showChecks(run, select.selectedIndex+1, details);
    if (!d.steps.length) return;
    if (orthogonal) {
      chart((data.search_rings??6)+" 环搜索 · 残差平方和 / 累计评价次数", [1,...d.steps.map(s=>s.evaluations)],
        [{name:"当前解",y:[d.initial_cost,...d.steps.map(s=>s.next_cost)]}],details);
      analysisTable(["轮","方向","单位方向向量","搜索区间","试探步 → 平方和","接受步","步后平方和","累计评价"],
        d.steps.map(s=>[s.sweep,s.axis,s.direction.map(display).join(" / "),s.interval.map(display).join(" 至 "),
          s.samples.map(p=>display(p.t)+" → "+(p.error || display(p.cost))).join("，") || "无可行试步",
          s.accepted ? display(s.t) : "—",display(s.next_cost),s.evaluations]),details);
      return;
    }
    chart((data.search_rings??6)+" 环搜索 · 残差平方和 / 累计评价次数", [1,...d.steps.map(s=>s.evaluations)],
      [{name:"当前解",y:[d.initial_cost,...d.steps.map(s=>s.accepted ? s.trial_cost : s.cost)]},
       {name:"试步",y:[d.initial_cost,...d.steps.map(s=>s.trial_cost)]}],details);
    analysisTable(["步","累计评价","λ","归一化步长","步前平方和","试步平方和","增益比","触界变量","状态"],
      d.steps.map((s,i)=>[i+1,s.evaluations,display(s.damping),display(s.step_norm),display(s.cost),
        display(s.trial_cost),display(s.gain_ratio),hits(s)||"—",s.error|| (s.accepted ? "接受" : "拒绝")]),details);
  };
  panel.append(bar(title,select,control("导出全部试步 CSV",exportSteps)),details);
  select.onchange();
}

function hammerReport(data, panel, entry, labels, display, historical) {
  const h = data.hammer;
  const source = {original:"原设计", local:"局部扰动", latin_hypercube:"全区间分层"};
  const stage = {terminal:"求解末点", shortlist:"搜索优选", backtrack:"回退"};
  const state = {pass:"合格",fail:"超限",invalid:"无法复核"};
  const origin = r => r.origin.extrapolated_from ? "跨区外推 · 起点 "+r.origin.extrapolated_from : r.origin.kind === "local"
    ? (r.origin.parent ? "起点 "+r.origin.parent : "原设计")+" ±"+display(100*r.origin.radius)+"%"
    : source[r.origin.kind];
  const exportChecks = () => {
    const rows = data.runs.flatMap((r,i)=>r.verification.map((v,j)=>[
      i+1,origin(r),r.origin.parent,r.origin.radius,r.evaluations,j+1,stage[v.source],
      state[v.state],v.merit,v.rms_um,v.error||v.violations?.join("，"),...v.point
    ]));
    saveTableCsv("Hammer-复核",["起点","来源","父起点","归一半径","搜索次数","复核序号","复核来源",
      "状态","评价函数","RMS μm","原因",...labels],rows);
  };
  panel.append(bar(`本地 Hammer · 种子 ${data.seed} · 搜索 ${data.evaluations} / ${h.search_budget} · `+
    `基准 ${h.baseline_evaluations} 次 · 复核 ${data.verification_evaluations} 次`,
    control("导出复核 CSV",exportChecks)));
  analysisTable(["起点","搜索中心与范围","搜索","无效","复核","合格方案评价","RMS μm","累计最优","状态"],
    data.runs.map((r,i)=>[i+1,origin(r),r.evaluations,r.invalid,r.verification_evaluations,
      display(r.alternative?.merit),display(r.alternative?.rms_um),display(r.incumbent_merit),
      i+1===data.selected_start ? "入选" : r.improved ? "改善" : r.alternative ? "合格未改善" : "无合格方案"]),panel);
  const live = !historical && record === entry;
  const inputs = () => JSON.stringify([read(),savedPlans.get("optimize"),$("lockPlan").checked]);
  const initial = live ? inputs() : null;
  return (run,number,details) => {
    const alt = run.alternative;
    analysisTable([h.verification_rings+" 环复核","来源","评价函数","RMS μm","结果"],
      run.verification.map((v,i)=>[i+1,stage[v.source],display(v.merit),display(v.rms_um),
        v.error || v.violations?.join("，") || state[v.state]]),details);
    if (!alt) return;
    const actions = bar(`本起点最优合格点 · 复核 ${alt.index}`,
      control("导出镜头",()=>download(alt.lens,"Hammer-"+number)),
      control("导出优化方案",()=>download(alt.candidate_plan ?? entry.args,"Hammer-"+number+"-plan")));
    if (run.improved && live) actions.append(control("送入候选区",()=>guard(()=>{
      if (record !== entry || inputs() !== initial) throw Error("镜头或优化方案已变化，请重新优化。");
      setCandidate(alt.lens,alt.candidate_plan,entry);
      $("changes").prepend(bar("本地 Hammer · 起点 "+number+" · "+h.verification_rings+" 环评价 "+display(alt.merit)+
        " · RMS "+display(alt.rms_um)+" μm"));
      showSide(true);
      status("起点 "+number+" 的合格方案已送入候选区，原设计未改变。");
    })));
    details.append(actions);
    analysisTable(["变量","复核合格值（原单位）"],labels.map((label,i)=>[label,alt.point[i]]),details);
    if (alt.configurations.length) analysisTable(["结构","评价函数","RMS μm"],
      alt.configurations.map(c=>[c.name,display(c.merit),display(c.rms_um)]),details);
  };
}

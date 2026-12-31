"use strict";

function planFieldNumber(lens,item){
  if(item.field_number!=null&&item.field_deg!=null)throw Error("场号和旧版 Y 视场不能同时填写。");
  const n=item.field_number??legacyFieldNumber(item.field_deg,lens.fields);
  if(n!==""&&(!Number.isInteger(n)||n<1||n>lens.fields.length))
    throw Error("原视场不存在或对应多个场点，请在方案中指定当前场号。");
  return n;
}

// 仅复制真实编辑器参数，允许电子表格完整精度的 TSV 往返。
// 导入先按表的固定字段解析，再通过完整方案校验，不修改其他草稿字段。
const planTableFields={
  variables:[["surface","number"],["parameter","text"],["lower","number"],["upper","number"]],
  deviations:[["surface","number"],["parameter","text"],["sigma","number"],["bias","number"],["distribution","text"],["group","number"],["end_surface","optional"],["zernike_j","optional"]],
  operands:[["metric","text"],["field_deg","optional"],["wavelength_nm","optional"],["surface","surface"],["px","pupil"],["py","pupil"],
    ["frequency_lp_mm","optional"],["zernike_j","optional"],["relation","text"],["target","number"],["scale","number"],["weight","number"],["hard","boolean"],
    ["configuration","configuration"],["row_a","optional"],["row_b","optional"],["condition_row","optional"],["inner_radius_mm","optional"],["outer_radius_mm","optional"],
    ["diameter_mm","optional"],["start_mm","optional"],["end_mm","optional"],["inner_diameter_mm","optional"],
    ...Object.keys(pupilControls).map(key=>[key,"optional"]),
    ["basis","basis"],["terms","optional"],["obscuration","optional"],["wave_settings","json"],["field_number","optional"]]
};
function planRowsText(kind,rows) {
  const fields=planTableFields[kind];
  return [fields.map(([key])=>key).join("\t"),...rows.map(row=>fields.map(([key,type])=>{
    const value=row[key]??row.pupil_sampling?.[key]??row.zernike_settings?.[key];
    return value==null?"":type==="json"?JSON.stringify(value):value;
  }).join("\t"))].join("\n");
}
function parsePlanRows(kind,text) {
  const fields=planTableFields[kind], keys=fields.map(([key])=>key);
  const lines=text.replace(/^\uFEFF/,"").split(/\r?\n/).filter(line=>line.trim());
  if(!lines.length)throw Error("请粘贴数据行。");
  const split=line=>line.split("\t").map(s=>s.trim());
  const header=split(lines[0]).join("\t");
  const widths=kind==="operands"?[13,17,18,19,23,27,30,31,keys.length]:kind==="deviations"?[6,keys.length]:[keys.length];
  if(widths.some(n=>header===keys.slice(0,n).join("\t")))lines.shift();
  if(!lines.length)throw Error("只有表头，未导入任何行。");
  return lines.map((line,i)=>{
    const cells=split(line);
    if(!widths.includes(cells.length))throw Error("第 "+(i+1)+" 行应有 "+fields.length+" 列："+keys.join(" / "));
    while(cells.length<fields.length)cells.push("");
    const row=Object.fromEntries(fields.map(([key,type],j)=>{
      const value=cells[j];
      if(type==="configuration"||type==="basis")return [key,value || null];
      const fail=()=>{throw Error("第 "+(i+1)+" 行 · "+key+" 无效："+value);};
      if(type==="json"){
        if(!value)return [key,null];
        try{return [key,JSON.parse(value)];}catch{throw Error("第 "+(i+1)+" 行的波前设置不是有效 JSON。");}
      }
      const ray=kind==="operands"&&(cells[0].startsWith("REA")||["OPL","AOI"].includes(cells[0]));
      if(kind==="variables" && (key==="lower" || key==="upper") && !value)return [key,undefined];
      if((type==="optional"||type==="surface")&&value==="")return [key,null];
      // 原操作数 API 使用 null 表示像面；编辑器显示为 image / 像面。
      if(type==="surface"&&["image","像面"].includes(value))return ray?[key,null]:fail();
      // 非实光线的 Px/Py 不启用，API 的默认值为 0。
      if(type==="pupil"&&!ray&&value==="")return [key,0];
      if(type==="boolean"){
        if(!["true","false","1","0"].includes(value))return fail();
        return [key,value==="true"||value==="1"];
      }
      if(type==="text"){
        if(!value)return fail();
        return [key,value];
      }
      const numeric=Number(value);
      if(!value||!Number.isFinite(numeric))return fail();
      return [key,numeric];
    }));
    if(kind==="operands"){
      for(const [section,names] of [["pupil_sampling",Object.keys(pupilControls)],["zernike_settings",["basis","terms","obscuration"]]]){
        for(const key of names){
          if(row[key]!=null)(row[section]??={})[key]=row[key];
          delete row[key];
        }
      }
    }
    return row;
  });
}
function planTableTransfer(table,kind,getRows,applyRows) {
  if(table.previousElementSibling?.classList.contains("planTableTransfer"))table.previousElementSibling.remove();
  const details=document.createElement("details");
  details.className="planTableTransfer";
  const summary=document.createElement("summary");
  summary.textContent="表格复制 / 批量粘贴";
  const help=document.createElement("p");
  help.textContent="TSV 格式（制表符分隔，空白表示不限）；整批校验通过后写入草稿。";
  const schema=document.createElement("code");
  schema.textContent=planTableFields[kind].map(([key])=>key).join(" · ");
  const input=document.createElement("textarea");
  input.rows=5;input.style.width="100%";input.setAttribute("aria-label","参数表 TSV");
  const message=document.createElement("p");
  message.setAttribute("role","status");
  const copy=control("复制当前表",async()=>{
    input.value=planRowsText(kind,getRows());
    input.focus();input.select();
    try{await navigator.clipboard.writeText(input.value);message.textContent="已复制当前参数表。";}
    catch{message.textContent="请手动复制已选中的 TSV。";}
  });
  const paste=append=>notice(message,async()=>{
    const rows=parsePlanRows(kind,input.value);
    const form=$("planForm");
    form.inert=true;
    try{
      await applyRows(rows,append,()=>details.isConnected&&$("planDialog").open);
      if(details.isConnected)message.textContent="方案校验通过，已更新草稿；尚未保留参数。";
    }finally{form.inert=false;}
  });
  details.append(summary,help,schema,input,bar(copy,control("追加数据行",paste(true)),control("替换整表",paste(false))),message);
  table.before(details);
}

// 表格与高级参数框编辑同一个任务，光学判定仍由数值工具完成。
function openPlan(mode, action = mode, proposal = null, manual = false, appendOperand = null) {
  const globalSearch = action === "global";
  const current = read();
  if ($("mode").value !== mode) {
    lens = current;
    $("mode").value = mode;
    updateMode();
  }
  const plan = proposal ?? JSON.parse($("args").value);
  const optimizing = mode === "optimize";
  const controlled=(surface,param)=>{
    const rule=ruleFor(current,surface,param);
    return rule && (optimizing || !opticalMethods.includes(rule.kind));
  };
  const key = optimizing ? "variables" : "deviations";
  const limits = plan.limits ?? {};
  const fields = current.fields;
  const rmsByNumber = new Map();
  for (const item of limits.field_rms ?? []) {
    const n=planFieldNumber(current,item);
    if(!n||rmsByNumber.has(n))throw Error("逐场 RMS 限值缺少场号或场号重复。");
    rmsByNumber.set(n,item.max_rms_um);
  }
  const controls = $("solver");
  controls.replaceChildren();
  $("planError").textContent = "";
  $("planTitle").textContent = optimizing
    ? (proposal && !manual ? "澄光方案 · 请核对面号和边界，保留后替换手工方案" : "变量与评价函数")
    : "蒙特卡洛公差分析";
  $("variableTitle").textContent = optimizing ? "共享变量" : "制造误差";
  if(optimizing && plan.variables.some(v=>v.lower==null||v.upper==null))
    $("variableTitle").append(" · 优化前补齐上下限，分阶段时 Q 系数可留空");
  if (!optimizing && current.solves.some(r=>opticalMethods.includes(r.kind)))
    $("variableTitle").append(" · 光学求解按名义值固定，仅显式补偿器可调节");
  const number = (
    container,
    title,
    value,
    required = false,
    integer = false,
  ) => {
    const label = document.createElement("label");
    label.textContent = title;
    const input = document.createElement("input");
    input.type = "number";
    input.step = integer ? "1" : "any";
    input.required = required;
    input.value = value ?? "";
    input.placeholder = required?"必填":"不限";
    label.append(input);
    container.append(label);
    return () => (input.value === "" ? undefined : input.valueAsNumber);
  };
  const select = (container, options, value, title) => {
    const el = document.createElement("select");
    el.setAttribute("aria-label", title);
    for (const [k, label] of options) el.add(new Option(label, k));
    el.value = String(value);
    el.required = true;
    container.append(el);
    return el;
  };
  let method, starts, budget, scale, trials, damping, difference, step, tolerance, radius, readStages;
  if (optimizing) {
    const label = document.createElement("label");
    label.textContent = "优化方法";
    controls.append(label);
    method = select(
      label,
      [
        ["least_squares", "有界最小二乘"],
        ["orthogonal", "正交下降"],
        ["hammer", "本地 Hammer"],
        ["dls", "阻尼最小二乘 DLS"],
        ["differential_evolution", "差分进化"],
      ],
      globalSearch
        ? "differential_evolution"
        : ["orthogonal","hammer"].includes(action) ? action : (plan.method ?? "least_squares"),
      "优化方法",
    );
    starts = number(controls, "起点数", plan.starts ?? 1, true, true);
    const startInput = controls.lastElementChild.querySelector("input");
    budget = number(
      controls,
      "每起点计算预算",
      plan.max_evaluations ?? (globalSearch ? 150 : 40),
      true,
      true,
    );
    scale = number(controls, "RMS 归一尺度 μm", plan.rms_scale_um ?? 10, true);
    const options = document.createElement("div");
    options.style.gridColumn = "1 / -1";
    const fields = document.createElement("div");
    fields.className = "controls";
    damping = number(fields, "初始阻尼 λ", plan.initial_damping ?? 0.01, true);
    difference = number(fields, "差分步长 / 变量区间", plan.difference_step ?? 1e-5, true);
    options.append(fields, "每起点预算包含初值、差分和所有试步，至少为变量总数加 2。复核单独计数。");
    const hammer = document.createElement("div");
    hammer.className = "controls";
    radius = number(hammer,"初始扰动半径 / 区间",plan.hammer_radius ?? 0.15,true);
    hammer.append("围绕复核最优解扰动，每第三个起点在全区间分层取样。起点数包含当前设计。");
    options.append(hammer);
    const directions = document.createElement("div");
    directions.style.gridColumn = "1 / -1";
    const inputs = document.createElement("div");
    inputs.className = "controls";
    step = number(inputs,"初始步长 / 区间",plan.direction_step ?? 0.2,true);
    tolerance = number(inputs,"停止步长 / 区间",plan.direction_tolerance ?? 1e-5,true);
    directions.append(inputs,"沿正交方向追迹，预算含初值、边界试探和插值复算。较多变量时请增加预算。");
    controls.append(options,directions);
    method.onchange = () => {
      directions.hidden = method.value !== "orthogonal";
      for (const input of inputs.querySelectorAll("input")) input.disabled = directions.hidden;
      const localHammer = method.value === "hammer";
      hammer.hidden = hammer.querySelector("input").disabled = !localHammer;
      startInput.min = localHammer ? 2 : 1;
      if (localHammer && starts() === 1) startInput.value = 6;
      options.hidden = !localHammer && method.value !== "dls";
      for (const input of fields.querySelectorAll("input")) input.disabled = options.hidden;
    };
    method.onchange();
    const stage = plan.stages ?? {};
    const toggle = document.createElement("input"), caption=document.createElement("label");
    toggle.type="checkbox";toggle.checked=!!plan.stages;
    caption.append(toggle,"分阶段优化");
    const group=document.createElement("fieldset");
    group.className="controls";group.style.gridColumn="1 / -1";
    const legend=document.createElement("legend");
    legend.textContent="曲率与焦面 → 间隔与玻璃 → 非球面升阶 → 完整评价";
    group.append(legend);
    const textField=(title,value,hint)=>{
      const label=document.createElement("label"), input=document.createElement("input");
      label.append(title,input);group.append(label);
      input.value=value;input.placeholder=hint;
      return input;
    };
    const glass=textField("模型玻璃面号",(stage.glass_surfaces??[]).join(", "),"如 1, 3");
    const catalog=textField("吸附目录",stage.catalog??"","全部目录");
    const neighbors=number(group,"每片候选数",stage.neighbors??3,true,true);
    const nd=(stage.nd_range??[1.4,2.1]).map((n,i)=>number(group,i?"nd 上限":"nd 下限",n,true));
    const vd=(stage.vd_range??[15,100]).map((n,i)=>number(group,i?"Vd 上限":"Vd 下限",n,true));
    const aspheres=textField("升阶面号",(stage.asphere_surfaces??[]).join(", "),"如 2, 4, 6");
    const basis=select(group,[["keep","保留面型"],["qcon","Qcon · 圆锥或偶次面"],["qbfs","Qbfs · 圆锥面"]],stage.basis??"keep","升阶基函数");
    const order=select(group,qKeys.map((key,i)=>[4+2*i,(i<4?"A"+(4+2*i)+" / ":"")+key.toUpperCase()]),stage.max_order??8,"非球面最高阶");
    const edge=number(group,"单项峰值变化 ±μm",stage.edge_um??10,true);
    controls.append(caption,group);
    toggle.onchange=()=>group.disabled=group.hidden=!toggle.checked;
    toggle.onchange();
    const numbers=input=>input.value.trim()?input.value.trim().split(/[,，\s]+/).map(Number):[];
    readStages=()=>toggle.checked?{glass_surfaces:numbers(glass),catalog:catalog.value.trim()||null,
      neighbors:neighbors(),nd_range:nd.map(get=>get()),vd_range:vd.map(get=>get()),
      asphere_surfaces:numbers(aspheres),basis:basis.value,max_order:+order.value,edge_um:edge()}:null;
  } else {
    trials = number(controls, "抽样次数", plan.trials, true, true);
  }
  const seed = number(controls, "随机种子", plan.seed ?? 42, true, true);
  function ringInput(title,value) {
    number(controls,title,value,true,true);
    const input=controls.lastElementChild.querySelector("input");
    input.min=2;
    input.max=64;
    return input;
  }
  const searchRings = optimizing && ringInput("搜索环数",plan.search_rings ?? 6);
  const verificationRings = ringInput(optimizing ? "复核环数" : "评价与灵敏度环数",limits.verification_rings ?? 12);
  const getConfigs = editConfigurations(current,limits.configurations ?? [],number,select,action);
  $("compensation").hidden = optimizing;
  $("compensation").replaceChildren();
  const getCompensation = optimizing ? null : editCompensation(current,plan,number,select,action);
  $("variableHeader").innerHTML = optimizing
    ? "<tr><th>面号</th><th>参数</th><th>当前值</th><th>下限</th><th>上限</th><th></th></tr>"
    : "<tr><th>面号</th><th>参数</th><th>当前值</th><th>标准差 σ</th><th>偏置</th><th>分布</th><th>组号</th><th>末面 / Zj</th><th></th></tr>";
  $("variables").replaceChildren();
  let refreshCovariance = () => {}, removeCovariance = () => {};
  function addRow(item) {
    const row = $("variables").insertRow();
    const surface = select(
      row.insertCell(),
      current.surfaces.map((_, i) => [i + 1, i + 1]),
      item.surface,
      "面号",
    );
    const parameter = optimizing ? designParameter(row.insertCell(),current,surface,item.parameter,select) : toleranceParameter(row.insertCell(),current,surface,item.parameter,select,false);
    const value = row.insertCell();
    const keys = optimizing ? ["lower","upper"] : ["sigma","bias"];
    const inputs = keys.map(k => number(row.insertCell(),"",item[k] ?? (k==="bias"?0:undefined),!optimizing));
    if(optimizing) for(const input of row.querySelectorAll("input")) input.placeholder="优化前填写";
    let distribution, group, extraInput;
    if (!optimizing) {
      distribution = select(row.insertCell(),[["normal","正态"],["uniform","均匀"],["triangular","三角"]],
        item.distribution ?? "normal","分布");
      group = number(row.insertCell(),"",item.group ?? 0,true,true);
      const extraCell = row.insertCell();
      extraInput = document.createElement("input");
      extraInput.type = "number";
      extraInput.step = "1";
      extraInput.style.width = "5.2em";
      extraInput.setAttribute("aria-label", "末面或 Zernike 项号");
      if (item.parameter?.startsWith("element_") && item.end_surface != null) extraInput.value = item.end_surface;
      else if (item.parameter === "zernike_mm") extraInput.value = item.zernike_j ?? 5;
      extraCell.append(extraInput);
    }
    const refresh = () => {
      const p = parameter.value;
      if (extraInput) {
        if (p.startsWith("element_")) {
          extraInput.disabled = false; extraInput.min = "1"; extraInput.max = String(current.surfaces.length);
          extraInput.placeholder = "自动"; extraInput.title = "元件/镜组末面号（留空自动识别所属透镜）";
        } else if (p === "zernike_mm") {
          extraInput.disabled = false; extraInput.min = "1"; extraInput.max = "37";
          extraInput.placeholder = "j=1..37"; extraInput.title = "Fringe Zernike 项号 j（1–37，5=像散，9=球差）";
          if (!extraInput.value) extraInput.value = "5";
        } else {
          extraInput.disabled = true; extraInput.value = ""; extraInput.placeholder = "—"; extraInput.title = "";
        }
      }
      if (["wedge_x_mm","wedge_y_mm","index_nd","abbe_vd_pct","element_decenter_x_mm","element_decenter_y_mm","element_tilt_x_deg","element_tilt_y_deg","irregularity_fringes","zernike_mm"].includes(p)) {
        value.textContent = "0"; return;
      }
      const n = current.surfaces[Number(surface.value) - 1]?.[p];
      value.textContent = n == null ? "平面" : String(n);
    };
    refresh();
    surface.onchange = parameter.onchange = () => {
      refresh();
      row.querySelectorAll("input").forEach((el,i) => {
        if (el === extraInput) return;
        el.value = !optimizing && i>0 ? "0" : "";
      });
      removeCovariance(row);
      refreshCovariance();
    };
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "移除";
    remove.onclick = () => {removeCovariance(row); row.remove(); refreshCovariance();};
    row.insertCell().append(remove);
    row.parameters = () => {
      const p = parameter.value;
      const extraVal = extraInput && !extraInput.disabled && extraInput.value !== "" ? extraInput.valueAsNumber : null;
      return {
        surface: Number(surface.value),
        parameter: p,
        ...(!optimizing ? {
          distribution: distribution.value,
          group: group(),
          ...(p.startsWith("element_") && extraVal != null ? {end_surface: extraVal} : {}),
          ...(p === "zernike_mm" ? {zernike_j: extraVal ?? 5} : {}),
        } : {}),
        ...Object.fromEntries(keys.map((k, i) => [k, inputs[i]()])),
      };
    };
    if(!optimizing)row.updateCorrelated=next=>{
      const fields=row.querySelectorAll("input");
      fields[0].value=next.sigma;fields[1].value=next.bias;fields[2].value=next.group;
      distribution.value=next.distribution;
    };
    refreshCovariance();
  }
  if(!proposal && !savedPlans.has(mode) && plan[key].length===1 &&
      controlled(plan[key][0].surface,plan[key][0].parameter)) {
    const idx=current.surfaces.findLastIndex((s,i)=>!controlled(i+1,"gap"));
    if(idx<0) plan[key]=[];
    else {
      const gap=current.surfaces[idx].gap;
      plan[key]=[{surface:idx+1,parameter:"gap",...(optimizing?{lower:gap*.9,upper:gap*1.1}:{sigma:0.02})}];
    }
  }
  plan[key].forEach(addRow);
  let getCovariance = () => null;
  if (!optimizing) {
    const editor = editErrorCovariance(plan);
    refreshCovariance = editor.refresh;
    removeCovariance = editor.remove;
    getCovariance = editor.value;
  }
  $("clearVariables").textContent=optimizing?"清空共享变量":"清空误差";
  $("clearVariables").onclick = () => {$("variables").replaceChildren(); refreshCovariance();};
  for (const [id, parameter] of [["allRadii","radius"], ["allGaps","gap"]]) {
    $(id).onclick = () => {
      const existing = Array.from($("variables").rows, row => row.parameters());
      current.surfaces.forEach((s,i) => {
        if(parameter==="radius" && s.radius_x!=null && !controlled(i+1,"radius_x") &&
           !existing.some(x=>x.surface===i+1 && x.parameter==="radius_x")){
          const delta=Math.abs(s.radius_x)*0.1;
          addRow({surface:i+1,parameter:"radius_x",lower:s.radius_x-delta,upper:s.radius_x+delta});
        }
        const v = s[parameter];
        if (v == null || controlled(i+1,parameter) || existing.some(x => x.surface === i+1 && x.parameter === parameter)) return;
        const delta = Math.abs(v)*0.1;
        addRow({surface:i+1, parameter, lower:v-delta, upper:v+delta});
      });
    };
    $(id).title = optimizing ? "按当前数值 ±10% 添加缺少的变量，执行前可改边界" : "批量添加误差项，需填写标准差";
  }
  $("addVariable").onclick = () =>
    addRow({ surface: selected + 1, parameter: "gap" });
  $("limits").replaceChildren();
  const axisLabel=document.createElement("label");
  axisLabel.textContent="无评价行时的加权 RMS";
  $("limits").append(axisLabel);
  const rmsAxis=select(axisLabel,[["radial","径向"],["x","仅 X"],["y","仅 Y"]],limits.rms_axis??"radial","默认 RMS 目标");
  const toroidal=current.surfaces.some(s=>s.surface_type==="toroidal");
  if(toroidal)$("limits").append("方向焦距与线宽约束请在评价表选择 EFLX/Y、BFLX/Y、RMSX/Y。");
  const rules = [
    ["efl_mm", "目标焦距 mm"],
    ["efl_tolerance_mm", "焦距公差 ±mm"],
    ["max_rms_um", "径向 RMS 上限 μm"],
    ["min_ray_fraction", "通光比例下限 0–1"],
    ["min_mtf", "T/S MTF 下限"],
    ["frequency_lp_mm", "MTF 频率 lp/mm"],
    ["max_distortion_pct", "绝对畸变上限 %"],
  ];
  const getLimits = rules.filter(([key])=>!toroidal||limits[key]!=null||["max_rms_um","min_ray_fraction","min_mtf","frequency_lp_mm"].includes(key)).map(([key, title]) => [
    key,
    number(
      $("limits"),
      title,
      limits[key] ?? (key === "min_ray_fraction" ? 1 : undefined),
      key === "min_ray_fraction",
    ),
  ]);
  $("fieldLimits").replaceChildren();
  const fieldInputs = fields.map((_,i) =>
    number(
      $("fieldLimits"),
      systemFieldLabel(current,i),
      rmsByNumber.get(i+1),
    ),
  );
  const getOperands = operandEditor(current, limits.operands ?? [], number, select);
  const oldTolWiz = $("tolWizardBox");
  if (oldTolWiz) oldTolWiz.remove();
  if (!optimizing) {
    const wizBox = document.createElement("details");
    wizBox.id = "tolWizardBox";
    wizBox.open = action === "tol_wizard";
    const wizSum = document.createElement("summary");
    wizSum.textContent = "公差向导（按制造等级一键生成可编辑公差表）";
    const wizCtrl = document.createElement("div");
    wizCtrl.className = "controls";
    const gradeLbl = document.createElement("label");
    gradeLbl.textContent = "制造等级";
    const gradeSel = select(gradeLbl, [
      ["commercial", "商业级 Commercial"],
      ["precision", "精密级 Precision"],
      ["high_precision", "高精度 High Precision"],
    ], "precision", "制造等级");
    wizCtrl.append(gradeLbl);
    const chk = (text, checked) => {
      const l = document.createElement("label");
      const i = document.createElement("input");
      i.type = "checkbox"; i.checked = checked;
      l.append(i, " ", text);
      wizCtrl.append(l);
      return () => i.checked;
    };
    const incR = chk("半径", true), incT = chk("厚度/间隔", true), incM = chk("玻璃熔炼", true);
    const incED = chk("元件偏心 TEDX/Y", true), incET = chk("元件倾斜 TETX/Y", true), incIrr = chk("面形不规则度 TIRR", false);
    const wizStatus = document.createElement("p");
    wizStatus.className = "hint";
    const wizBtn = control("按等级生成公差表", async () => {
      wizStatus.textContent = "正在生成公差表…";
      try {
        const res = await request("tool/tolerance_wizard", {
          lens: current,
          args: {
            grade: gradeSel.value,
            include_radius: incR(),
            include_thickness: incT(),
            include_melt: incM(),
            include_element_decenter: incED(),
            include_element_tilt: incET(),
            include_irregularity: incIrr(),
            add_compensator: true,
          },
        });
        $("variables").replaceChildren();
        res.deviations.forEach(addRow);
        if (res.compensators?.length && getCompensation?.replace) getCompensation.replace(res.compensators);
        refreshCovariance();
        if (res.uses_non_coaxial) {
          for (const [k, _] of getLimits) {
            if (["efl_mm","efl_tolerance_mm","max_distortion_pct","min_mtf","frequency_lp_mm"].includes(k)) {
              const inp = Array.from($("limits").querySelectorAll("label")).find(l => l.textContent.includes(
                {efl_mm:"目标焦距",efl_tolerance_mm:"焦距公差",max_distortion_pct:"绝对畸变",min_mtf:"MTF 下限",frequency_lp_mm:"MTF 频率"}[k]
              ))?.querySelector("input");
              if (inp) inp.value = "";
            }
          }
        }
        wizStatus.textContent = `${res.grade_label}：已生成 ${res.deviations.length} 项公差（识别 ${res.elements.length} 个透镜元件）${res.notes.length ? " · " + res.notes.join(" ") : ""}`;
      } catch (e) {
        wizStatus.textContent = "生成失败：" + e.message;
      }
    });
    wizBox.append(wizSum, wizCtrl, bar(wizBtn), wizStatus);
    $("variables").closest("table").before(wizBox);
  }
  const box = $("scanSettings");
  box.replaceChildren();
  box.hidden = false;
  let variable, points, invMode, invTarget;
  if (optimizing) {
    variable = number(box, "扫描变量行号", 1, false, true);
    points = number(box, "扫描点数", 21, false, true);
  } else {
    const modeLbl = document.createElement("label");
    modeLbl.textContent = "逆灵敏度模式";
    invMode = select(modeLbl, [["increment", "允许恶化增量"], ["limit", "目标评价上限"]], "increment", "逆灵敏度模式");
    box.append(modeLbl);
    invTarget = number(box, "允许增量 / 上限", 1.0, false);
    const invBtn = document.createElement("button");
    invBtn.type = "submit";
    invBtn.value = "inverse";
    invBtn.textContent = "反推公差（逆灵敏度）";
    if (action === "inverse") invBtn.classList.add("primary");
    box.append(invBtn);
  }
  $("study").textContent = optimizing ? "扫描变量" : "计算 ±σ 灵敏度 / RSS";
  $("planForm").querySelectorAll("button[value]").forEach(b => {
    const study = action === "scan" || action === "sensitivity";
    const targetVal = action === "inverse" ? "inverse" : study ? "study" : action === "merit" ? "merit" : "run";
    b.classList.toggle("primary", b.value === targetVal);
  });
  const getParameters=()=>Array.from($("variables").rows,row=>row.parameters());
  function buildDraft(parameters=getParameters(),operands=getOperands()) {
    const next = {
      ...plan,
      [key]: parameters,
      seed: seed(),
      limits: {
        ...limits,
        rms_axis: operands.length?"radial":rmsAxis.value,
        verification_rings: verificationRings.valueAsNumber,
        configurations: getConfigs(),
        operands,
        ...Object.fromEntries(getLimits.map(([k, get]) => [k, get()])),
        field_rms: fields.flatMap((_, i) => {
          const max_rms_um = fieldInputs[i]();
          return max_rms_um === undefined ? [] : [{ field_number:i+1, max_rms_um }];
        }),
      },
    };
    if (optimizing)
      Object.assign(next, {
        method: method.value,
        stages: readStages(),
        search_rings: searchRings.valueAsNumber,
        ...(method.value === "orthogonal" ? {direction_step:step(), direction_tolerance:tolerance()} : {}),
        ...(method.value === "hammer" ? {hammer_radius:radius()} : {}),
        ...(["dls","hammer"].includes(method.value) ? {initial_damping:damping(), difference_step:difference()} : {}),
        starts: starts(),
        max_evaluations: budget(),
        rms_scale_um: scale(),
      });
    else Object.assign(next,{trials:trials(),covariance:getCovariance(parameters)},getCompensation());
    return next;
  }
  async function updateTable(kind,rows,append,currentDialog) {
    const previous=getParameters(), priorOperands=getOperands();
    const isOperand=kind==="operands";
    const parameters=isOperand?previous:(append?[...previous,...rows]:rows);
    const operands=isOperand?(append?[...priorOperands,...rows]:rows):priorOperands;
    const correlated=!optimizing&&getCovariance(previous)!==null;
    if(correlated&&!isOperand&&(parameters.length!==previous.length||parameters.some((p,i)=>
      p.surface!==previous[i].surface||p.parameter!==previous[i].parameter
      ||(p.end_surface??null)!==(previous[i].end_surface??null)||(p.zernike_j??null)!==(previous[i].zernike_j??null))))
      throw Error("已启用协方差矩阵，增删或重排误差项前请先关闭相关矩阵。");
    if(isOperand)operands.forEach((op,i)=>{
      planFieldNumber(current,op);
      if((op.wavelength_nm!=null&&!current.wavelengths.includes(op.wavelength_nm))||
        (op.surface!=null&&(!Number.isInteger(op.surface)||op.surface<1||op.surface>current.surfaces.length)))
        throw Error("第 "+(i+1)+" 行操作数条件与当前镜头不匹配。");
    });
    const next=buildDraft(parameters,operands);
    const validated=await request("plan/"+mode,{lens:current,args:next});
    if(!currentDialog())return;
    if(isOperand){
      getOperands.replace(validated.limits.operands);
    }else if(correlated){
      Array.from($("variables").rows).forEach((row,i)=>row.updateCorrelated(validated[key][i]));
      refreshCovariance();
    }else{
      $("variables").replaceChildren();
      validated[key].forEach(addRow);
      refreshCovariance();
    }
  }
  planTableTransfer($("variables").closest("table"),key,getParameters,(rows,append,isCurrent)=>updateTable(key,rows,append,isCurrent));
  planTableTransfer($("operandTable"),"operands",getOperands,(rows,append,isCurrent)=>updateTable("operands",rows,append,isCurrent));
  $("openWizard").hidden=!optimizing;
  $("openWizard").onclick=()=>{
    if (!$("planForm").reportValidity()) return;
    openOptimizationWizard(current,buildDraft(),(plan,first)=>{
      searchRings.value=plan.search_rings;
      verificationRings.value=plan.limits.verification_rings;
      getOperands.append(plan.limits.operands.slice(first));
      $("planError").textContent="";
      $("operands").rows[first].scrollIntoView({block:"center"});
    });
  };
  $("cancelPlan").onclick = () => $("planDialog").close();
  $("planForm").onsubmit = async (event) => {
    event.preventDefault();
    const parameters = Array.from($("variables").rows, (row) =>
      row.parameters(),
    );
    if (!optimizing && !parameters.length) {
      $("planError").textContent = "请至少选择一个参数。";
      return;
    }
    const next = buildDraft(parameters);
    const submit = event.submitter?.value;
    if(optimizing) {
      const missing=parameters.findIndex((v,i)=>{
        const autoQ=next.stages && qKeys.includes(v.parameter);
        const needed=(submit==="run" && !autoQ) || (submit==="study" && variable()===i+1);
        return (v.lower==null)!==(v.upper==null) || (needed && v.lower==null);
      });
      if(missing>=0){
        $("planError").textContent="共享变量第 "+(missing+1)+" 行请补齐上下限。";
        $("variables").rows[missing].querySelector("input").focus();
        return;
      }
    }
    if (optimizing && submit==="run" && !hasDesignVariables(next)) {
      $("planError").textContent="请添加共享变量或结构独立变量。";
      return;
    }
    if (submit === "study" && optimizing && !parameters[variable()-1]) {
      $("planError").textContent = "单参数扫描使用共享变量表的行号。";
      return;
    }
    const form = event.currentTarget;
    form.inert = true;
    try {
      await request("plan/"+mode,{lens:current,args:next});
    } catch (e) {
      $("planError").textContent = e.message;
      $("planError").scrollIntoView({block:"nearest"});
      return;
    } finally {
      form.inert = false;
    }
    if (!$("planDialog").open) return;
    $("args").value = JSON.stringify(next, null, 2);
    savePlanDraft();
    $("planDialog").close();
    if (submit === "run") guard(() => run(mode, next));
    if (submit === "merit") guard(() => run("merit", next.limits));
    if (submit === "study") {
      if (optimizing)
        guard(() => run("scan", {variable: parameters[variable()-1], points: points(), limits: next.limits}));
      else guard(() => run("sensitivity", {
        deviations: parameters,
        limits: next.limits,
        ...(next.compensators?.length ? {compensators: next.compensators} : {compensator: next.compensator}),
      }));
    }
    if (submit === "inverse" && !optimizing) {
      const val = invTarget();
      if (!(val > 0)) {
        $("planError").textContent = "逆灵敏度请填写大于 0 的允许增量或目标评价上限。";
        return;
      }
      const modeVal = invMode.value;
      guard(() => run("inverse_sensitivity", {
        deviations: parameters,
        limits: next.limits,
        ...(next.compensators?.length ? {compensators: next.compensators} : {compensator: next.compensator}),
        mode: modeVal,
        ...(modeVal === "increment" ? {max_change: val} : {target_merit: val}),
      }));
    }
  };
  $("planDialog").showModal();
  if(appendOperand){
    getOperands.append([appendOperand]);
    $("planTitle").textContent+=" · 已追加 "+appendOperand.metric+" 草稿";
    $("operands").lastElementChild.scrollIntoView({block:"nearest"});
  }
  if (action==="wizard") $("openWizard").click();
  if (action==="configurations") $("configSection").scrollIntoView({block:"start"});
  if (action==="compensator") $("compensation").scrollIntoView({block:"center"});
  if (action==="tol_wizard") $("tolWizardBox")?.scrollIntoView({block:"start"});
  if (action==="inverse") $("scanSettings")?.scrollIntoView({block:"center"});
}

function boreState(r) {
  if(!r.applicable)return "轴向分离";
  if(!r.hard)return "非硬约束";
  if(r.value<0)return "干涉";
  if(r.value===0)return r.violated?"接触 · 超限":"接触";
  return r.violated?"预留不足":"满足";
}

function boreLabel(r) {
  return ["外径 "+r.diameter_mm,"Z "+r.start_mm+"–"+r.end_mm,"筒内径 "+r.inner_diameter_mm].join(" · ")+" mm";
}

function savedDimensions(action) {
  const label="制造尺寸 · v"+action.input_revision;
  return control(label,()=>{
    const panel=info(label+" · 调用时的镜头");
    panel.classList.add("wizardReview");
    dimensionPreview(panel,action.result.dimensions);
  });
}

function dimensionPreview(panel,rows) {
  const failed=rows.filter(r=>r.violated).length;
  const separated=rows.filter(r=>r.applicable===false).length;
  const checked=rows.length-separated;
  panel.append(reportElement("p",checked
    ?"尺寸约束超限 "+failed+" / "+checked+" 项。"+(separated?"另有 "+separated+" 项轴向分离，未计入。":"")+
      "负余量表示超限，像质需单独评价。"
    :"全部 "+separated+" 项镜片与筒段均轴向分离，无需判定径向间隙。"));
  const columns=["结构","评价行","尺寸","范围","计算值 mm","约束 mm","余量 mm","判定","极值位置"];
  const cells=rows.map(r=>[r.configuration,r.number,metrics[r.metric],r.scope,r.value,r.relation+" "+r.target,
    r.margin_mm,r.metric==="BOREGAP"?boreState(r):r.violated?"超限":"满足",r.source_scope??""]);
  const table=reportTable(columns,cells);
  Array.from(table.tBodies[0].rows).forEach((tr,i)=>tr.classList.toggle("dimensionFail",rows[i].violated));
  const bores=rows.filter(r=>r.metric==="BOREGAP"&&r.section_mm);
  if(bores.length)borePreview(panel,bores);
  const spacers=rows.filter(r=>r.metric==="SPACER"&&r.section_mm);
  if(spacers.length)spacerPreview(panel,spacers);
  panel.append(bar(reportElement("strong","制造尺寸 · 逐结构"),control("导出 CSV",()=>saveTableCsv("制造尺寸",columns,cells))),table);
}

function borePreview(panel,rows) {
  const select=document.createElement("select"), plot=document.createElement("div");
  select.setAttribute("aria-label","镜筒剖面");
  rows.forEach((r,i)=>select.add(new Option(r.configuration+" · #"+r.number+" · "+r.scope,i)));
  const first=rows.find(r=>r.violated)??rows.find(r=>r.applicable)??rows[0];
  select.selectedIndex=rows.indexOf(first);
  plot.className="borePlot";
  const csv=()=>{
    const r=rows[+select.value];
    saveTableCsv("镜筒剖面-"+r.configuration+"-"+r.number,
      ["半径 mm","前面 Z mm","后面 Z mm","筒段起点 mm","筒段终点 mm","筒内径 mm","单边要求 mm","控制半径 mm","控制 Z mm","单边间隙 mm","轴向分离 mm"],
      r.section_mm.map(p=>[...p,r.start_mm,r.end_mm,r.inner_diameter_mm,r.target,r.height_mm,r.z_mm,r.value,r.axial_gap_mm]));
  };
  panel.append(bar(reportElement("strong","镜筒配合"),select,control("镜筒剖面 CSV",csv)),plot);
  select.onchange=()=>{
    const r=rows[+select.value], samples=r.section_mm;
    const text=reportElement("p",r.applicable?"单边间隙 "+fmt(r.value,7)+" mm　下限 "+r.target+
      " mm　余量 "+fmt(r.margin_mm,7)+" mm　"+r.source_scope:r.source_scope);
    if(r.violated)text.className="error";
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 760 244");
    svg.setAttribute("role","img");
    svg.setAttribute("aria-label",r.scope+" · "+text.textContent);
    function draw(tag,attrs,label=""){
      const el=document.createElementNS(svg.namespaceURI,tag);
      for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
      el.textContent=label;
      svg.append(el);
    }
    const lo=Math.min(r.start_mm,...samples.map(p=>p[1])), hi=Math.max(r.end_mm,...samples.map(p=>p[2]));
    const wall=r.inner_diameter_mm/2, top=Math.max(wall,r.diameter_mm/2);
    const x=z=>70+650*(z-lo)/(hi-lo), y=h=>208-170*h/top;
    for(let i=0;i<=4;i++){
      const z=lo+(hi-lo)*i/4, h=top*i/4;
      draw("path",{d:"M"+x(z)+" 14V208 M70 "+y(h)+"H720",stroke:"#dce5eb",fill:"none"});
      draw("text",{x:x(z),y:227,"text-anchor":"middle"},fmt(z,4));
      draw("text",{x:61,y:y(h)+4,"text-anchor":"end"},fmt(h,4));
    }
    draw("text",{x:12,y:18},"r / mm");
    draw("text",{x:747,y:242,"text-anchor":"end"},"Z / mm");
    const a=x(r.start_mm), b=x(r.end_mm);
    draw("rect",{x:a,y:12,width:b-a,height:y(wall)-12,fill:"#8499ac","fill-opacity":0.55,stroke:"#425d75"});
    const section=[...samples.map(([h,f])=>[x(f),y(h)]),...samples.map(([h,,z])=>[x(z),y(h)]).reverse()];
    draw("polygon",{points:section.join(" "),fill:"#62bde5","fill-opacity":0.42,stroke:"#176996","stroke-width":1.5});
    draw("line",{x1:a,x2:b,y1:y(wall-r.target),y2:y(wall-r.target),stroke:"#b86a12","stroke-width":2,"stroke-dasharray":"5 3"});
    if(r.applicable){
      const color=r.violated?"#c1372e":"#08755c";
      draw("line",{x1:x(r.z_mm),x2:x(r.z_mm),y1:y(r.height_mm),y2:y(wall),stroke:color,"stroke-width":3});
      draw("circle",{cx:x(r.z_mm),cy:y(r.height_mm),r:4,fill:color,stroke:"white"});
    }
    plot.replaceChildren(text,svg,reportElement("small","上半剖面 · 蓝色为镜片，灰色为筒壁，虚线为预留边界。横纵坐标独立缩放。"));
  };
  select.onchange();
}

function spacerPreview(panel,rows) {
  const select=document.createElement("select"), plot=document.createElement("div");
  select.setAttribute("aria-label","隔圈剖面");
  rows.forEach((r,i)=>select.add(new Option(r.configuration+" · #"+r.number+" · "+r.scope,i)));
  plot.className="spacerPlot";
  const columns=["半径 mm","前片后面矢高 mm","后片前面矢高 mm","物侧余量 mm","像侧余量 mm"];
  panel.append(bar(reportElement("strong","隔圈两侧余量"),select,
    control("剖面 CSV",()=>saveTableCsv("隔圈剖面",columns,rows[+select.value].section_mm))),plot);
  select.onchange=()=>{
    const r=rows[+select.value], data=r.section_mm;
    const text=reportElement("p","可用 "+fmt(r.value,6)+" mm　要求 "+r.target+" mm　总余量 "+
      fmt(r.margin_mm,6)+" mm　"+(r.violated?"超限":"满足轴向要求"));
    if(r.violated)text.className="error";
    plot.replaceChildren(text,reportElement("p",r.source_scope));
    chart("两侧各分一半轴向余量 · 横轴半径 mm，纵轴余量 mm",data.map(p=>p[0]),[
      {name:"物侧",y:data.map(p=>p[3])},{name:"像侧",y:data.map(p=>p[4])}],plot);
    plot.append(reportElement("p","负值表示示意放置时与镜面重叠。图中未检查毛坯外径、遮光或镜筒配合。"));
  };
  select.onchange();
}

function openOptimizationWizard(current, draft, append) {
  const dialog=$("wizardDialog"), form=$("wizardForm"), fields=form.elements;
  const preview=$("wizardPreview"), error=$("wizardError"), apply=$("wizardAppend");
  form.reset();
  fields.search.value=draft.search_rings;
  fields.verify.value=draft.limits.verification_rings;
  fields.scale_um.value=draft.rms_scale_um;
  $("wizardLens").textContent=current.name+" · "+current.wavelengths.length+" 条谱线 × "+
    current.fields.length+" 个视场 · 已有 "+draft.limits.operands.length+" 行。新增行排在原表后，不改变已有引用。";
  let result;
  function invalidate(event) {
    if(event && preview.contains(event.target))return;
    result=null;
    preview.replaceChildren();
    error.textContent="";
    apply.disabled=true;
    fields.weight.disabled=fields.objective.value==="none";
  }
  invalidate();
  const setup=$("boreSetup"), load=$("loadZoomBores"), note=$("boreNote");
  const zoom=JSON.parse(savedPlans.get("zoom")??"{}");
  setup.open=false;
  let assembly=assemblyInputs(setup,{},assemblyChanged);
  function assemblyChanged(){
    invalidate();
    const count=assembly.blanks().length, stages=assembly.bores().length;
    load.disabled=!!(count||stages)||!zoom.blanks?.length;
    note.textContent=count||stages ? count+" 片 × "+stages+" 段 · "+count*stages+" 行" :
      load.disabled?"未保存变焦装配尺寸":"读取后可编辑，不改动变焦行程。";
  }
  load.onclick=()=>{
    assembly=assemblyInputs(setup,zoom,assemblyChanged);
    assemblyChanged();
  };
  assemblyChanged();
  const spacers=$("spacerRows");
  spacers.replaceChildren();
  $("addSpacer").onclick=()=>{
    const row=document.createElement("div");
    row.className="controls";
    for(const [name,title] of [["surface","空气间隔起始面"],["inner_radius_mm","隔圈内半径 mm"],
      ["outer_radius_mm","隔圈外半径 mm"],["thickness_mm","隔圈厚度 mm"]]){
      const label=reportElement("label",title), input=document.createElement("input");
      Object.assign(input,{name,type:"number",step:name==="surface"?"1":"any",min:name==="surface"?"2":"0",required:true});
      label.append(input);
      row.append(label);
    }
    row.append(control("移除隔圈",()=>{row.remove();invalidate();}));
    spacers.append(row);
    invalidate();
    row.querySelector("input").focus();
  };
  form.oninput=invalidate;
  $("wizardCancel").onclick=()=>dialog.close();
  form.onsubmit=async event=>{
    event.preventDefault();
    invalidate();
    const inspect=event.submitter===$("wizardInspect");
    const args={plan:draft,objective:"inspect"};
    if (!inspect) {
      args.plan={...draft,search_rings:fields.search.valueAsNumber,
        limits:{...draft.limits,verification_rings:fields.verify.valueAsNumber}};
      args.objective=fields.objective.value;
      for (const input of form.querySelectorAll(".plan-content > .controls input[type=number]:not(:disabled)")) {
        if (!["search","verify"].includes(input.name) && input.value!=="") args[input.name]=input.valueAsNumber;
      }
      args.blanks=assembly.blanks();
      args.bores=assembly.bores();
      args.spacers=Array.from(spacers.children,row=>Object.fromEntries(
        Array.from(row.querySelectorAll("input"),input=>[input.name,input.valueAsNumber])));
    }
    form.inert=true;
    try {
      const data=await request("tool/optimization_targets",{lens:current,args});
      if (!dialog.open || form.oninput!==invalidate) return;
      if (inspect) {
        preview.append(reportElement("strong","仅复核评价表中的直接尺寸硬约束，不包含本页待追加项。"));
        for(const message of data.notices) preview.append(reportElement("p",message));
        if(data.dimensions.length)dimensionPreview(preview,data.dimensions);
        else preview.append(reportElement("p","当前表中没有直接尺寸硬约束。"));
        preview.scrollIntoView({block:"nearest"});
        return;
      }
      result=data;
      const rows=data.plan.limits.operands.slice(data.existing_count);
      preview.append(reportElement("strong","将追加 "+data.added_count+" 行 · 采用后仍可逐行编辑"));
      for (const message of data.notices) preview.append(reportElement("p",message));
      analysisTable(["行","指标","范围 / 来源","关系","目标","尺度","权重","硬约束"],
        rows.map((r,i)=>[data.existing_count+i+1,metrics[r.metric],
          r.metric==="BOREGAP" ? "S"+r.surface+" · "+boreLabel(r) :
          r.surface ? "S"+r.surface+(r.inner_radius_mm==null?"":r.outer_radius_mm!=null? " · r "+r.inner_radius_mm+"–"+r.outer_radius_mm+" mm":" · r ≥ "+r.inner_radius_mm+" mm") : r.row_a ? "#"+r.row_a :
          [r.wavelength_nm && r.wavelength_nm+" nm",r.field_number!=null?systemFieldLabel(current,r.field_number-1):r.field_deg!=null && r.field_deg+"°"].filter(Boolean).join(" / ") || "全部适用条件",
          r.relation,r.target,r.scale,+r.weight.toPrecision(8),r.hard?"是":"否"]),preview);
      if(data.dimensions.length)dimensionPreview(preview,data.dimensions);
      apply.disabled=false;
      preview.scrollIntoView({block:"nearest"});
    } catch (e) {
      if (form.oninput===invalidate) error.textContent=e.message;
    } finally {
      form.inert=false;
    }
  };
  apply.onclick=()=>{
    if (!result) return;
    dialog.close();
    append(result.plan,result.existing_count);
  };
  dialog.showModal();
}


function editErrorCovariance(plan) {
  const enable=document.createElement("input");
  enable.type="checkbox";
  enable.checked=plan.covariance!=null;
  const label=document.createElement("label");
  label.append(enable,"使用一般协方差矩阵");
  const section=document.createElement("div");
  const description=document.createElement("p");
  description.textContent="仅限组号 0 正态误差；填 ρ∈[-1,1] 自动对称（协方差 ρσᵢσⱼ，服务端校半正定）。";
  const table=document.createElement("table");
  table.style.minWidth="max-content";
  const overflow=document.createElement("div");
  overflow.style.overflowX="auto";
  overflow.append(table);
  const details=document.createElement("details");
  details.open=enable.checked;
  const summary=document.createElement("summary");
  summary.textContent="误差相关矩阵";
  section.append(description,overflow);
  details.append(summary,label,section);
  $("compensation").append(details);
  const rows=()=>Array.from($("variables").rows);
  let serial=0;
  const ids=new WeakMap(), values=new Map();
  function id(row) {
    if(!ids.has(row)) ids.set(row,++serial);
    return ids.get(row);
  }
  function pair(a,b){return [id(a),id(b)].sort((i,j)=>i-j).join(":");}
  function rho(a,b){return a===b?1:(values.get(pair(a,b))??0);}
  function remove(row) {
    const target=String(id(row));
    for(const key of values.keys()) if(key.split(":").includes(target)) values.delete(key);
  }
  if (plan.covariance!=null) {
    const existing=rows();
    if(!Array.isArray(plan.covariance) || plan.covariance.length!==existing.length ||
       plan.covariance.some(r=>!Array.isArray(r) || r.length!==existing.length))
      throw Error("现有协方差矩阵维度与误差项不一致，请在参数框中修正。");
    const normalized=plan.covariance.map((row,i)=>row.map((c,j)=>c / plan.deviations[i].sigma / plan.deviations[j].sigma));
    if(normalized.some((row,i)=>row.some((c,j)=>!Number.isFinite(c) ||
      (i===j ? Math.abs(c-1)>1e-9 : Math.abs(c-normalized[j][i])>1e-9))))
      throw Error("现有协方差矩阵须对称且对角线等于 σ²，请在参数框中修正。");
    existing.forEach((a,i)=>existing.slice(0,i).forEach((b,j)=>{
      values.set(pair(a,b),normalized[i][j]);
    }));
  }
  function refresh() {
    table.replaceChildren();
    section.hidden=!enable.checked;
    if(!enable.checked) return;
    const current=rows();
    const names=current.map((r,i)=>{
      const p=r.parameters();
      return (i+1)+" · S"+p.surface+"."+p.parameter;
    });
    const head=table.createTHead().insertRow();
    for(const name of ["误差项",...names]) {
      const cell=document.createElement("th");
      cell.textContent=name;
      head.append(cell);
    }
    const body=table.createTBody(), mirrors=new Map();
    current.forEach((a,i)=>{
      const row=body.insertRow();
      const heading=document.createElement("th");
      heading.textContent=names[i];
      row.append(heading);
      current.forEach((b,j)=>{
        const cell=row.insertCell();
        if(i===j){cell.textContent="1";return;}
        const key=pair(a,b);
        if(i<j){
          mirrors.set(key,cell);
          cell.textContent=rho(a,b);
          return;
        }
        const input=document.createElement("input");
        input.type="number";input.step="any";input.min="-1";input.max="1";input.required=true;
        input.style.width="6em";
        input.value=rho(a,b);
        input.setAttribute("aria-label",names[i]+" 与 "+names[j]+" 的相关系数");
        input.oninput=()=>{
          if(input.value==="") values.set(key,NaN);
          else values.set(key,input.valueAsNumber);
          mirrors.get(key).textContent=input.value;
        };
        cell.append(input);
      });
    });
  }
  enable.onchange=refresh;
  refresh();
  return {refresh,remove,value(parameters){
    if(!enable.checked) return null;
    return rows().map((a,i)=>rows().map((b,j)=>rho(a,b)*parameters[i].sigma*parameters[j].sigma));
  }};
}

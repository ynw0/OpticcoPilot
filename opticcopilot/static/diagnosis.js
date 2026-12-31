"use strict";

function opticalTable(panel,title,columns,rows) {
  const wrap=document.createElement("div");
  wrap.className="opticalResults";
  wrap.append(reportTable(columns,rows));
  panel.append(bar(reportElement("strong",title),control("导出 CSV",()=>saveTableCsv(title,columns,rows))),wrap);
}

function showSeidelTable(panel,terms,wave) {
  const keys=["SI","SII","SIII","SIV","SV"], names=["球差","彗差","像散","Petzval","畸变"];
  const labels=keys.map((key,i)=>key+" "+names[i]);
  const caption=wave+" nm · "+terms.field_deg+"°";
  opticalTable(panel,"三级像差贡献 · "+caption,
    ["项","正贡献 mm","负贡献 mm","合计 mm","绝对值最大面","该面贡献 mm"],
    keys.map((key,i)=>{
      const row=terms.totals[key];
      return [labels[i],row.positive_mm,row.negative_mm,row.sum_mm,row.peak_surface,row.peak_mm];
    }));
  opticalTable(panel,"逐面系数 mm · "+caption,["面号",...labels],
    terms.surfaces.map(row=>[row.surface,...keys.map(k=>row[k])]));
}

function showYniTable(panel,values,wave) {
  opticalTable(panel,"近轴边缘光线 · "+wave+" nm",["面号","高度 mm","入射侧 n","入射角 rad","YNI mm"],
    values.map(r=>[r.surface,r.y_mm,r.n_in,r.i_rad,r.yni_mm]));
}

function drawAxialColor(panel,data) {
  const caption="参考 "+data.reference_nm+" nm";
  const lines=[...data.lines].sort((a,b)=>a.wavelength_nm-b.wavelength_nm);
  chart("实光线色焦移 μm / 归一化瞳高 · "+caption,data.zones,
    lines.map(r=>({name:r.wavelength_nm+" nm",y:r.shifts_um})),panel);
  opticalTable(panel,"近轴色焦移 · "+caption,["波长 nm","入瞳直径 mm","相对像面 mm","相对参考色 μm"],
    lines.map(r=>[r.wavelength_nm,r.epd_mm,r.paraxial_mm,r.paraxial_shift_um]));
  opticalTable(panel,"实光线交轴 · "+caption,["波长 nm","归一化瞳高","相对像面 mm","相对参考色 μm"],
    lines.flatMap(r=>data.zones.map((py,i)=>[r.wavelength_nm,py,r.crossings_mm[i],r.shifts_um[i]])));
}

function diagnosisDialog(fromMtf=null) {
  const lens=read(), plan=JSON.parse(savedPlans.get("optimize")??"{}");
  const panel=info("像质诊断 · Optiland · "+lens.name), metric=document.createElement("select");
  const frequency=document.createElement("input"), step=document.createElement("input");
  const rings=fromMtf?.rings??plan.limits?.verification_rings??$("rings").valueAsNumber,
    grid=fromMtf?.grid??+$("grid").value;
  metric.setAttribute("aria-label","诊断指标");
  metric.add(new Option("最大 RMS 半径","radial"));
  metric.add(new Option("最大 X 向 RMS","x"));
  metric.add(new Option("最大 Y 向 RMS","y"));
  if(lens.wavelengths.length>1)metric.add(new Option("最低复色 FFT MTF · T / S","poly"));
  metric.add(new Option("最低单色 FFT MTF · T / S","mtf"));
  metric.value=fromMtf?"poly":plan.limits?.rms_axis??"radial";
  Object.assign(frequency,{type:"number",min:0,step:"any",value:fromMtf?.frequency??plan.limits?.frequency_lp_mm??$("frequency").value});
  Object.assign(step,{type:"number",min:0,max:100,step:"any",value:hasDesignVariables(plan)?1:0,
    required:true,disabled:!hasDesignVariables(plan)});
  const freqEntry=document.createElement("label");
  freqEntry.append("频率 ",frequency," lp/mm");
  metric.onchange=()=>{freqEntry.hidden=!["mtf","poly"].includes(metric.value);};
  metric.onchange();
  const run=control("开始诊断",()=>guard(async()=>{
    if(!step.reportValidity())return;
    const args={plan,rings,grid,probe_fraction:+step.value/100};
    if(!freqEntry.hidden){
      if(!(frequency.valueAsNumber>0))throw Error("请输入正的空间频率。");
      args.frequency_lp_mm=frequency.valueAsNumber;
      args.polychromatic=metric.value==="poly";
    }else args.rms_axis=metric.value;
    const body={lens,args};
    $("workspaceInfo").close();
    await queueCalculation("diagnose",body,result=>{
      record={name:"diagnose",...body,result};
      $("download").disabled=false;
      if(!$("workspaceInfo").open)diagnosisPanel(result);
      status("像质诊断完成 · 已保存至计算记录");
    });
  }));
  run.className="primary";
  panel.append(bar(metric,freqEntry),reportElement("p",
    (1+(plan.limits?.configurations?.length??0))+" 个结构　"+lens.fields.length+" 个视场　"+
    lens.wavelengths.length+" 条谱线　瞳面 "+rings+" 环　瞳面网格 "+grid+"　FFT "+2*grid),
    bar("单侧试步",step,"% 变量区间",control("编辑变量及约束",()=>guard(()=>{
      $("workspaceInfo").close();openPlan("optimize");
    }))),
    reportElement("p",hasDesignVariables(plan)?"仅试调有上下限的变量，填 0 可跳过。每次复算所有工况，保留原镜头。":
      "未设变量，仅定位最差工况并追迹实光线。"),
    reportElement("p","未设评价行默认按加权 RMS² 评价；最低通光默认 100%。"),
    expandable("当前方案与约束",()=>JSON.stringify(plan,null,2)),bar(run));
}

function spectralDiagnosis(panel,evidence) {
  const {sources,mtf,condition}=evidence;
  const scope=condition.configuration+" · "+opticalFieldLabel(condition)+" · "+condition.frequency_lp_mm+" lp/mm";
  panel.append(reportElement("strong",scope+" · 参考主光线 "+textWave(evidence.reference_wavelength_nm)+" nm"));
  for(const axis of ["T","S"]){
    const r=mtf[axis],row=document.createElement("div"),track=document.createElement("div");
    row.className="spectralMtf";track.className="spectralMtfTrack";
    const limit=document.createElement("span"),actual=document.createElement("span");
    limit.style.width=r.aligned_limit*100+"%";actual.style.width=r.value*100+"%";
    track.append(limit,actual);
    row.append(reportElement("strong",(axis==="T"?"T (Y)":"S (X)")+" · "+textNum(r.value)),track,
      reportElement("span","同相上限 "+textNum(r.aligned_limit)));
    panel.append(row);
  }
  panel.append(reportElement("p","深色为复色 MTF，浅色为各色完全同相时的上限。差值来自相位抵消。"));
  opticalTable(panel,"逐色追迹 · "+scope,
    ["波长 nm","谱权重","相对通量","合成权重 %","到达","发射","质心 RMS μm","主光线 ΔX μm","ΔY μm","MTF T","MTF S"],
    sources.map(s=>[s.wavelength_nm,s.spectral_weight,s.flux,100*s.fraction,s.arrived,s.launched,
      s.rms_um,s.dx_um,s.dy_um,s.T.mtf,s.S.mtf]));
  opticalTable(panel,"复 OTF · "+scope,["方向","波长 nm","相位 °","加权实部","加权虚部"],
    ["T","S"].flatMap(axis=>[
      ...sources.map(s=>[axis,s.wavelength_nm,s[axis].phase_deg,s[axis].weighted_real,s[axis].weighted_imag]),
      [axis,"合成",mtf[axis].phase_deg,mtf[axis].otf_real,mtf[axis].otf_imag]
    ]));
}

function diagnosisPanel(data) {
  const panel=info("像质诊断 · Optiland · "+data.lens_name), sampling=data.sampling, worst=data.worst;
  panel.classList.add("opticalDiagnosis");
  const poly=data.metric==="polychromatic_mtf",mtf=poly||data.metric==="mtf",
    metric=mtf?(poly?"复色":"单色")+" MTF · "+sampling.frequency_lp_mm+" lp/mm":
      (worst.axis?worst.axis+" 向 RMS":"质心 RMS 半径")+" μm";
  const condition=r=>[r.configuration,r.wavelength_nm!=null?textWave(r.wavelength_nm)+" nm":null,
    opticalFieldLabel(r),r.axis].filter(Boolean).join(" · ");
  const num=n=>String(+n.toPrecision(7)),evidence=data.evidence;
  function parameter(t) {
    const surface=t.group_end?"S"+t.surface+"–S"+t.group_end+" 镜组位移 mm":
      "S"+t.surface+" "+parameterLabel(t.parameter);
    return (t.configuration?t.configuration+" 增量 · ":"共享 · ")+surface;
  }
  const trial=data.recommended==null?null:data.trials[data.recommended];
  panel.append(bar(reportElement("strong","最差 "+metric+"　"+num(worst.value)),condition(worst),
    poly?"T "+num(worst.T)+"　S "+num(worst.S):"通光 "+worst.arrived+"/"+worst.launched,
    control("导出诊断 JSON",()=>download(data,"像质诊断-"+data.lens_name))),
    reportElement("p","瞳面 "+sampling.rings+" 环"+(mtf?"　瞳面网格 "+sampling.grid+"　FFT "+(2*sampling.grid):"")+
      (data.min_ray_fraction!=null?"　该结构最低通光比例 "+num(100*data.min_ray_fraction)+"%":"")+"　初始评价 "+num(data.merit)+
      "　硬约束超限 "+data.violations.length+" 项　复算试步 "+data.trials.length+" 次"));
  if(data.violations.length)panel.append(expandable("查看原设计超限项",()=>data.violations.join("\n")));
  if(trial)panel.append(reportElement("p","建议复核 "+parameter(trial)+"　"+num(trial.original)+" → "+num(trial.value)+
    "。试调后最差值 "+num(trial.worst.value)+"，位于 "+condition(trial.worst)+"。原设计未改动。"));
  else panel.append(reportElement("p",data.trials.length?"本次没有同时改善最差值、满足硬约束且评价不升的试步。":
    "本次未试调变量。可在优化表中设置变量上下限后重新诊断。"));
  if(trial){
    const review=()=>reviewStoredCandidate("诊断试步 · "+parameter(trial),data.suggestion.lens,data.suggestion.plan,
      {tool:"diagnose",input_lens:data.source.lens,arguments:{...sampling,plan:data.source.plan},
        result:{worst,merit:data.merit,trial}});
    panel.append(bar(control("送入候选区",()=>guard(review)),control("与澄光继续设计",()=>guard(()=>{
      if(!review())return;
      selectMode("continue");$("args").focus();
    }))));
  }
  const nav=bar(), body=document.createElement("section"), tabs=[];
  panel.append(nav,body);
  const wavelength=document.createElement("select");
  if(poly){
    wavelength.setAttribute("aria-label","逐色证据谱线");
    evidence.sources.forEach((s,i)=>wavelength.add(new Option(textWave(s.wavelength_nm)+" nm",i)));
  }
  function tab(title,render,perLine=false){
    const button=control(title,()=>{
      for(const b of tabs)b.setAttribute("aria-pressed",String(b===button));
      body.replaceChildren();
      if(poly&&perLine){
        wavelength.onchange=()=>button.click();
        body.append(bar("逐色证据",wavelength));
        render(evidence.by_wavelength[+wavelength.value]);
      }else render(evidence);
    });
    tabs.push(button);nav.append(button);
  }
  if(poly)tab("光谱贡献",()=>spectralDiagnosis(body,evidence));
  const first=poly?evidence.by_wavelength[0]:evidence;
  tab(first.spot?"双轴像质":"逐面贡献",line=>{
    const at=line.condition??worst;
    body.append(reportElement("strong",condition(at)));
    if(line.spot){
      const spot=line.spot;
      opticalTable(body,"质心 RMS · μm",["径向","X","Y"],[[spot.rms_um,spot.rms_x_um,spot.rms_y_um]]);
      if(line.paraxial_axes)opticalTable(body,"方向近轴数据 · "+textWave(at.wavelength_nm)+" nm",
        ["截面","焦距 mm","后焦距 mm","入瞳直径 mm","像距 mm","像方 F/#","工作 F/#"],
        ["x","y"].map(axis=>{
          const p=line.paraxial_axes[axis];
          return [axis.toUpperCase()+"Z",p.efl_mm,p.bfl_mm,p.epd_mm,p.image_distance_mm,p.image_fno,p.paraxial_working_fno];
        }));
      else body.append(reportElement("p",line.paraxial_note));
      if(mtf)body.append(reportElement("p","T 沿像面 Y，S 沿像面 X。"));
      return;
    }
    if(line.seidel){
      body.append(reportElement("p",line.seidel.note));
      showSeidelTable(body,line.seidel,textWave(at.wavelength_nm));
    }else body.append(reportElement("p",line.seidel_error));
    body.append(reportElement("p","YNI 是近轴冷反射指标，按入射侧折射率计算。"));
    showYniTable(body,line.yni,textWave(at.wavelength_nm));
  },true);
  tab("实光线",line=>{
    body.append(reportElement("strong",condition(line.condition??worst)));
    for(const r of line.rays) {
      const title="Px "+r.px+" · Py "+r.py+
        (r.first_failed_surface==null?"":" · 首次失效 "+(r.first_failed_surface==="image"?"像面":"S"+r.first_failed_surface));
      if(r.error){body.append(reportElement("p",title+"　"+r.error));continue;}
      opticalTable(body,title,["面号","X mm","Y mm","Z mm","入射角 °","状态"],
        r.path.map(p=>[p.surface==="image"?"像面":p.surface,...(p.xyz_mm??[null,null,null]),
          p.incidence_deg,p.passed?"通过":p.error??"未通过"]));
    }
  },true);
  if(data.trials.length||data.skipped.length)tab("变量试调",()=>{
    body.append(reportElement("p","单侧步长为变量区间的 "+num(sampling.probe_fraction*100)+
      "%，遇边界缩短。斜率按原最差工况的指标变化除以实际步长计算。全局收益为正表示新的最差值改善。"));
    for(const skip of data.skipped)body.append(reportElement("p",parameter(skip)+"　"+skip.reason));
    if(data.trials.length)opticalTable(body,"试调 · "+metric,
      ["建议","变量","原值","试调值","实际步长","原工况新值",...(poly?["原场新 T","原场新 S"]:[]),
       "单侧斜率","新最差值","全局收益","新最差工况","评价值","约束或失败原因"],
      data.trials.map(t=>[t===trial?"复核":"",parameter(t),t.original,t.value,t.delta,t.original_case_value,
        ...(poly?[t.original_field?.T,t.original_field?.S]:[]),t.slope,
        t.worst?.value,t.gain,t.worst?condition(t.worst):null,t.merit,t.error||t.violations.join(" / ")||"满足"]));
  });
  tab("全部工况",()=>{
    if(poly){
      opticalTable(body,"全部工况 · "+metric,["结构","视场","MTF T","MTF S"],
        data.readings.filter(r=>r.axis==="T").map(r=>[r.configuration,opticalFieldLabel(r),r.T,r.S]));
      return;
    }
    opticalTable(body,"全部工况 · "+metric,["结构","波长 nm","视场","方向","到达","发射",metric],
      data.readings.map(r=>[r.configuration,r.wavelength_nm,opticalFieldLabel(r),r.axis,r.arrived,r.launched,r.value]));
  });
  tabs[0].click();
}

"use strict";

function reviewZmxMerit(report, adopt) {
  const {rows,active,mapped,limit}=report.merit_conversion;
  const group=document.createElement("details"), title=document.createElement("summary");
  title.textContent="评价函数 · "+mapped+" / "+rows.length+" 行可转换 · "+(active?"已加入工程":"未自动采用");
  group.open=!active;
  const lens=report.candidate;
  const columns=["行号","原始操作数","本地指标","面","波长 nm","视场","Px","Py","关系","目标","尺度","权重","说明"];
  const records=rows.map(({line,record,operand:o,reason})=>{
    const ray=o&&(o.metric.startsWith("REA")||o.metric==="AOI");
    const number=o&&planFieldNumber(lens,o);
    return [line,record,o?.metric??"",o?.surface??(ray?"像面":""),o?.wavelength_nm??"",number?systemFieldLabel(lens,number-1):"",
      ray?o.px:"",ray?o.py:"",o?.relation??"",o?.target??"",o?.scale??"",o?.weight??"",
      reason??(o?.weight===0?"仅监视":"")];
  });
  const tools=bar(control("导出评价行 CSV",()=>saveTableCsv(lens.name+"-评价转换",columns,records)));
  const result=document.createElement("div");
  if(mapped && mapped<=limit) {
    const included=rows.filter(r=>r.operand);
    const operands=included.map(r=>r.operand);
    const compute=control("复算可转换行",async()=>{
      compute.disabled=true;
      result.textContent="复算中…";
      try {
        const data=await request("tool/merit",{lens,args:{operands}});
        const labels=["原行号","指标","条件","关系","目标","实算","加权残差","贡献"];
        const values=data.operands.map(r=>[included[r.number-1].line,r.metric,r.scope,r.relation,
          r.target,r.value,r.residual,r.contribution]);
        result.replaceChildren(bar("本地残差平方和 "+data.merit+" · "+(active?"完整评价表":"仅可转换行"),
          control("导出复算 CSV",()=>saveTableCsv(lens.name+"-评价复算",labels,values))));
        analysisTable(labels,values,result);
      } catch(e) {result.textContent=e.message;}
      finally {compute.disabled=false;}
    });
    tools.append(compute);
    if(!active) tools.append(control("仅以这 "+mapped+" 行创建候选",()=>guard(async()=>{
      const base=report.candidate_plan;
      const args={...base,limits:{...base?.limits,operands}};
      const plan=await request("plan/optimize",{lens,args});
      adopt({...report,candidate_plan:plan,project:report.project&&{...report.project,optimize:plan},
        notes:[...report.notes,"手动采用 "+mapped+" 行，其余行未参与评价。"]});
    })));
  }
  group.append(title,tools,result);
  analysisTable(columns,records,group);
  return group;
}

function reviewZmx(report, name) {
  const panel = info((report.archive?"存档导入核对 · ":"ZMX 导入核对 · ") + name);
  const next = report.candidate;
  const notes = document.createElement("p");
  notes.textContent = report.notes.join("\n") + "\n主波长 " + next.wavelengths[report.primary_line] +
    " nm · " + FIELD_TYPE_META[next.field_type??"angle"].label + " " + next.fields.map((_,i)=>systemFieldLabel(next,i)).join(" / ") +
    (report.catalog_sources?.length ? "\nGCAT: " + report.catalog_sources.map(c=>c.catalog+" ("+({unavailable:"未提供","archive-no-match":"存档内无对应牌号"}[c.source]??(c.origin==="builtin"?"内置 AGF":c.source))+")").join(" → ") : "");
  const env=next.environment;
  const conditions=bar("原单位 "+report.source_unit+" · 工作台 mm · "+
    (env?env.temperature_c+" °C · "+env.pressure_atm+" atm · 已修正折射率":"环境修正关闭"));
  const table = document.createElement("table");
  table.innerHTML = "<thead><tr><th>面</th><th>面型</th><th>基圆半径 mm</th><th>X 旋转半径 mm</th><th>间隔 mm</th><th>原始玻璃</th><th>解析后的介质</th><th>材料来源</th><th>膜系</th><th>半口径 mm</th></tr></thead>";
  const body = table.createTBody();
  const hasQ=next.surfaces.some(s=>["qcon","qbfs"].includes(s.surface_type));
  if(hasQ)table.tHead.rows[0].append(reportElement("th","Q 型参数 mm"));
  next.surfaces.forEach((s,i) => {
    const row = body.insertRow();
    for (const value of [String(i+1)+(s.stop?" 光阑":""),surfaceKindLabel(s),s.radius == null?"∞":fmt(s.radius,5),
      s.surface_type==="toroidal"?s.radius_x??"∞":"—",
      fmt(s.gap,5),report.glass_sources?.[i]?.requested??"—",s.n,report.glass_sources?.[i]?.origin==="builtin"?"内置 AGF":report.glass_sources?.[i]?.source??"—",report.source_coatings[i] || s.coating,fmt(s.clear,5)])
      row.insertCell().textContent = value;
    if(hasQ)row.insertCell().textContent=["qcon","qbfs"].includes(s.surface_type)?
      ["归一化半径 "+s.norm_radius,...qKeys.filter(k=>s[k]).map(k=>k.toUpperCase()+" "+s[k])].join(" · "):"—";
  });
  const indices=document.createElement("details"), indexTitle=document.createElement("summary");
  indexTitle.textContent="逐面折射率 · "+next.wavelengths.length+" 条谱线";
  const indexColumns=["波长 nm","权重","主波长",...next.surfaces.map((_,i)=>"S"+(i+1))];
  const indexRows=next.wavelengths.map((w,j)=>[w,next.wavelength_weights?.[j]??1,
    j===report.primary_line?"主":"",...report.glass_sources.map(g=>g.indices?.[j])]);
  indices.hidden=!report.glass_sources.some(g=>g.indices);
  indices.append(indexTitle,bar(control("导出折射率 CSV",()=>saveTableCsv(next.name+"-逐面折射率",indexColumns,indexRows))));
  analysisTable(indexColumns,indexRows.map(row=>row.map((v,i)=>i<3?v:fmt(v,9))),indices);
  const rays = document.createElement("details");
  const heading = document.createElement("summary");
  heading.textContent = "Optiland 实光线 · 六角采样 " + report.rings + " 环";
  const axes=report.lines.some(line=>line.paraxial_axes);
  const rayColumns=["λ nm","视场",...(axes?["入瞳 X mm","入瞳 Y mm"]:["入瞳 mm","焦距 mm"]),"Y 像高 mm","RMS μm","到达","发射","平均透过强度","RMS X μm","RMS Y μm",
    ...(axes?["EFL X mm","EFL Y mm","BFL X mm","BFL Y mm"]:[])];
  const rayRows=report.lines.flatMap(line=>line.fields.map(field=>[
    line.wavelength_nm,opticalFieldLabel(field),...(axes?[line.paraxial_axes?.x.epd_mm,line.epd_mm]:[line.epd_mm,line.efl_mm]),field.image_height_mm,
    field.rms_um,field.arrived,field.launched,field.mean_intensity,field.rms_x_um,field.rms_y_um,
    ...(axes?["efl_mm","bfl_mm"].flatMap(k=>[line.paraxial_axes?.x[k],line.paraxial_axes?.y[k]]):[])
  ]));
  rays.append(heading,bar(control("导出实光线 CSV",()=>saveTableCsv(next.name+"-实光线",rayColumns,rayRows))));
  analysisTable(rayColumns,rayRows.map(row=>row.map((v,i)=>i===1||i===6||i===7?v:fmt(v,i===8?6:4))),rays);
  rays.hidden = !report.lines.length;
  rays.open = true;
  const skipped = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "未映射的原生记录";
  const omitted=report.unmapped_lines??report.omitted_records??[], search=document.createElement("input"),
    matches=document.createElement("output"), omittedList=document.createElement("div");
  search.placeholder="检索未映射记录";
  const recordText=v=>typeof v==="string"?v:"第 "+v.line+" 行　"+v.text;
  const filtered=()=>omitted.filter(v=>recordText(v).toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()));
  const copyMatches=control("复制命中记录",()=>copyWorkbenchText(filtered().map(recordText).join("\n"),"复制未映射记录"));
  const copyAll=control("复制全部记录",()=>copyWorkbenchText(omitted.map(recordText).join("\n"),"复制全部未映射记录"));
  function drawOmitted(){
    const rows=filtered();
    matches.textContent="匹配 "+rows.length+" / "+omitted.length+" 条";
    omittedList.replaceChildren();copyMatches.disabled=!rows.length;copyAll.disabled=!omitted.length;
    if(rows.length)analysisTable(["原始未映射记录"],rows.map(v=>[recordText(v)]),omittedList);
    else omittedList.append("没有匹配的未映射记录。");
  }
  search.oninput=drawOmitted;
  skipped.append(summary,bar(search,control("清除",()=>{search.value="";drawOmitted();}),matches,copyMatches,copyAll),omittedList);
  drawOmitted();
  const accept = document.createElement("button");
  accept.className = "primary";
  accept.textContent = "保留为候选";
  function adopt(conversion) {
    lens=read();
    $("workspaceInfo").close();
    record = {name:"zemax_import",lens,source:name,result:conversion};
    setCandidate(next,conversion.candidate_plan,record);
    showSide(true);
    $("candidate").scrollIntoView({block:"nearest"});
    $("download").disabled = false;
    $("log").textContent = conversion.notes.join("\n");
    status("已创建候选。采用后会重新追迹，也可交由澄光继续分析。");
  }
  accept.onclick=()=>guard(()=>adopt(report));
  const save = document.createElement("button");
  save.textContent = "下载转换记录";
  save.onclick = () => download(report,next.name + ".conversion");
  panel.append(conditions,notes);
  if(report.archive) panel.append(archiveInventory(report.archive));
  if(report.merit_conversion) panel.append(reviewZmxMerit(report,adopt));
  if(report.controls?.length) {
    const box=document.createElement("details"), label=document.createElement("summary");
    label.textContent="求解、拾取与变量 · "+report.controls.length+" 项";
    const columns=["行号","原始记录","参数","转换方式","文件值（本地单位）","当前解","说明"];
    const rows=report.controls.map(c=>{
      const rule=ruleFor(next,c.surface,c.parameter);
      const method=c.kind==="variable"?"共享变量":c.kind==="fixed"?"固定值":ruleTitle(rule);
      return [c.line,c.record,"S"+c.surface+"."+c.parameter,method,c.before??"∞",c.after??"∞",
        c.kind==="variable"?"待填上下限":c.reason];
    });
    box.append(label,bar(control("导出参数关系 CSV",()=>saveTableCsv(next.name+"-参数关系",columns,rows))));
    analysisTable(columns,rows,box);
    box.open=report.controls.some(c=>c.kind==="fixed");
    panel.append(box);
  }
  if(report.candidate_plan?.limits.configurations.length) {
    const limits=report.candidate_plan.limits;
    const group=document.createElement("details"), caption=document.createElement("summary");
    caption.textContent="多重结构 · "+(limits.configurations.length+1)+" 个位置 · 基准 ZMX "+report.active_configuration;
    group.append(caption);
    analysisTable(["结构","孔径","相对基准的参数增量"],limits.configurations.map(c=>[
      c.name,c.aperture??"沿用",c.offsets.map(o=>"S"+o.surface+"."+o.parameter+" "+o.delta).join("，")||"无"
    ]),group);
    const result=document.createElement("div");
    const compute=control("逐结构复算 · 12 环",()=>guard(async()=>{
      result.textContent="正在追迹所有结构…";
      try {
        const data=await request("tool/merit",{lens:next,args:limits});
        const columns=["结构","加权 RMS μm","评价值","约束"];
        const values=data.configurations.map(c=>[c.name,c.weighted_rms_um,c.merit,c.violations.join("，")||"通过"]);
        result.replaceChildren();
        analysisTable(columns,values,result);
        result.append(bar(control("导出结构 CSV",()=>saveTableCsv(next.name+"-结构",columns,values)),
          control("下载复算明细",()=>download(data,next.name+"-结构复算"))));
      } catch(e) { result.textContent=e.message; }
    }));
    group.append(bar(compute),result);
    group.open=true;
    panel.append(group);
  }
  const surfaceCsv=control("导出导入逐面 CSV",()=>saveTableCsv(next.name+"-转换逐面",
    ["面号","光阑","原始玻璃","解析后的介质","目录","材料来源",
     "转换后曲率半径 mm","转换后间隔 mm","转换后半口径 mm","原始膜系记录","实际界面模型","实际膜层 JSON",
     "面型","X 旋转半径 mm","圆锥系数","A2","A3","A4","A5","A6","A7","A8","A9","A10","A12","A14",
     ...(hasQ?["归一化半径 mm",...qKeys.map(k=>k.toUpperCase()+" mm")]:[])],
    next.surfaces.map((s,i)=>{
      const origin=report.glass_sources?.[i],code=origin?.resolved??s.n;
      const catalog=typeof code==="string"&&code.includes(":")?code.split(":").slice(0,-1).join(":"):"";
      return [i+1,s.stop,origin?.requested,s.n,catalog,origin?.origin==="builtin"?"内置 AGF":origin?.source,
        s.radius==null?"∞":s.radius,s.gap,s.clear,report.source_coatings?.[i],s.coating,
        s.layers==null?null:JSON.stringify(s.layers),surfaceKindLabel(s),
        s.surface_type==="toroidal"?s.radius_x??"∞":null,s.conic,s.a2,...asphericKeys.map(k=>s[k]),s.a12,s.a14,
        ...(hasQ?[s.norm_radius,...qKeys.map(k=>s[k])]:[])];
    })));
  const project=async()=>report.project??await request("project",{
    format:"opticcopilot.project/1",lens:next,candidate:null,history:[],optimize:report.candidate_plan??null,tolerance:null,
    line:report.primary_line,analysis:{frequency:50,with_distortion:true}
  });
  const open=control("新标签打开工程",()=>guard(async()=>openProjectInTab(await project(),true)));
  panel.append(table,surfaceCsv,indices,rays,skipped,bar(open,
    control("保存 .optic.zip",()=>guard(async()=>exportProjectPackage(false,await project()))),
    control("保存 .optic.json",()=>guard(async()=>download(await project(),next.name+".optic"))),accept,save));
}

function showZemaxLibrary() {
  const panel = info("本机 Zemax 样例库");
  const search = document.createElement("form");
  search.className = "bar";
  const input = document.createElement("input");
  input.placeholder = "按文件夹或镜头数据名检索";
  const submit = document.createElement("button");
  submit.textContent = "搜索";
  search.append(input,submit);
  const message = document.createElement("p");
  const list = document.createElement("div");
  const more = document.createElement("button");
  more.textContent = "加载更多";
  more.hidden = true;
  panel.append(search,message,list,more);
  let query = "";
  async function load(offset) {
    search.inert = list.inert = more.disabled = true;
    try {
      const data = await request("tool/zemax_library", {args:{query,offset}});
      message.textContent = data.total ? "本机 ZMX " + data.total + " · 匹配 " + data.matches +
        " · AGF 目录 " + data.catalogs.length +
        "。包含非序列等原生文件，选择后检查转换条件。" :
        "请在服务端设置 OPTICCOPILOT_ZEMAX_DATA，指向 ZemaxData 目录或 Zemax OpticStudio.zip。";
      for (const key of data.items) {
        const item = document.createElement("button");
        item.className = "glass";
        item.textContent = key.slice(8);
        item.onclick = async () => {
          search.inert = list.inert = more.disabled = true;
          message.textContent = "转换并追迹 " + key;
          try {
            const report = await request("tool/zemax_sample",{args:{key}});
            if (!panel.contains(search) || !$("workspaceInfo").open) return;
            $("workspaceInfo").close();
            reviewZmx(report,key);
          } catch (error) {
            message.textContent = error.message;
            message.scrollIntoView({block:"nearest"});
          } finally {
            search.inert = list.inert = more.disabled = false;
          }
        };
        list.append(item);
      }
      more.hidden = list.children.length >= data.matches;
    } catch (error) {
      message.textContent = error.message;
    } finally {
      search.inert = list.inert = more.disabled = false;
    }
  }
  more.onclick = () => load(list.children.length);
  search.onsubmit = e => {
    e.preventDefault();
    query = input.value;
    list.replaceChildren();
    load(0);
  };
  load(0);
}

function archiveInventory(data) {
  const details=document.createElement("details"), title=document.createElement("summary");
  title.textContent="存档内容与附件来源 · "+data.files.length+" 项 · SHA-256 "+data.sha256;
  details.append(title);
  if(data.selected)details.append("实际导入处方："+data.selected);
  if(data.glass_attachments?.length)analysisTable(["原始 AGF","原目录","实际目录","状态","SHA-256"],
    data.glass_attachments.map(a=>[a.file,a.catalog,a.resolved??"不用于当前玻璃",
      ({imported:"已保存",already_present:"已存在",not_used:"未引用"})[a.status]??a.status,a.sha256]),details);
  if(data.coating_attachment)details.append("原始膜系："+data.coating_attachment.file+" · "+data.coating_attachment.sha256);
  analysisTable(["存档文件","大小（字节）"],data.files.map(f=>[f.name,f.bytes]),details);
  return details;
}

async function importArchive(file, extension, entry=null) {
  const query=new URLSearchParams({extension});
  if(entry)query.set("entry",entry);
  const report=await request("zar?"+query,file);
  if(report.status==="converted") {
    reviewZmx(report,file.name+" / "+report.archive.selected);
    return;
  }
  const panel=info("工程存档 · "+file.name);
  panel.append(archiveInventory(report.archive));
  if(report.status==="unsupported"){
    panel.append(report.message);
    panel.append(control("下载存档核对记录",()=>download(report,file.name+".archive")));
    return;
  }
  panel.append("检测到多个镜头，请选择需要导入的文本 ZMX。");
  for(const item of report.archive.designs) {
    const button=control(item.name+(item.supported?"":"（二进制 ZOS，需原生转换）"),
      ()=>guard(()=>importArchive(file,extension,item.name)));
    button.disabled=!item.supported; panel.append(button);
  }
}

function zmxDownloads(report,name) {
  const save=(key,ext)=>control("下载 "+ext,()=>{
    const bytes=Uint8Array.from(atob(report[key]),c=>c.charCodeAt(0));
    saveBlob(new Blob([bytes],{type:"application/octet-stream"}),name+ext);
  });
  const buttons=bar(save("zmx",".zmx"));
  if (report.zip) buttons.prepend(save("zip",".zip"));
  return buttons;
}

async function exportReview(current,line,plan) {
  const configurations=plan.limits?.configurations??[];
  const panel=info("导出 ZMX · "+current.name);
  const unit=document.createElement("select"), scope=document.createElement("select");
  unit.setAttribute("aria-label","ZMX 镜头长度单位");
  for(const [code,label] of [["MM","毫米"],["CM","厘米"],["IN","英寸"],["METER","米"]])
    unit.add(new Option(label+" · "+code,code));
  scope.setAttribute("aria-label","导出结构");
  if(configurations.length) scope.add(new Option("全部 "+(configurations.length+1)+" 个结构","all"));
  scope.add(new Option("仅基准镜头","base"));
  const output=document.createElement("div");
  panel.append(bar("镜头单位",unit,scope,"主波长 "+current.wavelengths[line]+" nm · UTF-16 LE"),output);
  async function generate() {
    unit.disabled=scope.disabled=true;
    output.textContent="生成文件中…";
    try {
      const args={line,unit:unit.value,variables:plan.variables??[],operands:plan.limits?.operands??[],configurations:scope.value==="all"?configurations:[]};
      const report=await request("tool/zmx_export",{lens:current,args});
      const notes=document.createElement("p");
      notes.textContent=report.notes.join("\n");
      output.replaceChildren(bar(report.surfaces+" 面 · "+report.configuration_count+" 个结构 · GCAT　"+(report.catalogs.join(" / ")||"无")),notes);
      const controls=Object.entries(report.controls).flatMap(([i,items])=>
        Object.entries(items).map(([key,code])=>["S"+i,key,code]));
      if(controls.length)analysisTable(["面号","保留关系的参数","ZMX 控制记录或字段"],controls,output);
      if(report.merit_rows.length){
        const group=document.createElement("details"), label=document.createElement("summary");
        label.textContent="评价表 · 写出 "+report.merit_count+" 行";
        group.open=!report.merit_count;
        group.append(label);
        analysisTable(["原行","本地指标","ZMX 记录或未写出原因"],report.merit_rows.map(row=>[
          row.number,row.metric,row.reason??(report.merit_count?row.records.join(" / "):"整表未写出")]),group);
        output.append(group);
      }
      if(report.attachments.length)output.append("ZIP 附件　"+report.attachments.join(" / "));
      output.append(zmxDownloads(report,current.name));
    } catch(e) {output.textContent=e.message;}
    finally {unit.disabled=scope.disabled=false;}
  }
  unit.onchange=scope.onchange=generate;
  await generate();
}

function attachmentBase64(file) {
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(",")[1]);
    reader.onerror=()=>reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function zmxSelection(files) {
  const designs=files.filter(f=>/\.zmx$/i.test(f.name));
  if(designs.length!==1 || files.some(f=>!/\.(zmx|agf|dat)$/i.test(f.name)))
    throw Error("请选择一份 ZMX 及可选的 AGF、DAT 文件。");
  const attached=new Map();
  for(const file of files){
    const key=file.name.toLowerCase();
    if(attached.has(key)) throw Error("存在重名附件 "+file.name);
    attached.set(key,file);
  }
  return {design:designs[0],attached};
}

async function readZmxFiles(design,attached) {
  if(attached.size===1) return request("zmx?filename="+encodeURIComponent(design.name),design);
  const files=[...attached.values()];
  if(files.reduce((sum,f)=>sum+f.size,0)>64*1024*1024) throw Error("附件合计不能超过 64 MiB。");
  const pairs=await Promise.all(files.map(async f=>[f.name,await attachmentBase64(f)]));
  return request("zmx/files",Object.fromEntries(pairs));
}

async function importFiles(design,attached) {
  let report;
  try {
    report=await readZmxFiles(design,attached);
  } catch(error) {
    const panel=info("ZMX 转换未完成 · "+design.name);
    const message=document.createElement("pre"), picker=document.createElement("input");
    message.textContent=error.message;
    picker.type="file";picker.multiple=true;picker.accept=".agf,.dat";picker.hidden=true;
    const list=document.createElement("div");
    function draw() {
      list.replaceChildren();
      for (const [key,file] of attached) if(file!==design)
        list.append(bar(file.name,control("移除",()=>{attached.delete(key);draw();})));
    }
    picker.onchange=()=>{
      for(const f of picker.files) if(/\.(agf|dat)$/i.test(f.name)) attached.set(f.name.toLowerCase(),f);
      picker.value="";draw();
    };
    panel.append(message,"如缺少依赖，可分次选择原工程引用的 AGF 和 DAT。同名附件以最新选择为准。",picker,list,
      bar(control("补充附件",()=>picker.click()),control("重新转换",()=>guard(async()=>{
        $("workspaceInfo").close();
        await importFiles(design,attached);
      }))));
    draw();
    return;
  }
  reviewZmx(report,design.name);
}

function setupZemaxLibrary() {
  if($("zosCompare"))$("zosCompare").onclick=()=>guard(openZosCompare);
  $("writeZmx").onclick=()=>guard(async()=>{
    const current=read(), line=["imageFNO","workingFNO"].includes(current.aperture_type)?current.working_fno_line:+$("line").value;
    await exportReview(current,line,JSON.parse(savedPlans.get("optimize")||"{}"));
  });
  $("zemaxLibrary").onclick = () => guard(showZemaxLibrary);
  $("readZmx").onclick = () => $("zmxFile").click();
  $("zmxFile").onchange = () => guard(async () => {
    const files = [...$("zmxFile").files], file=files[0];
    $("zmxFile").value = "";
    if (!file) return;
    const extension=file.name.split(".").at(-1).toLowerCase();
    if(files.length===1 && ["zar","zip"].includes(extension)) return importArchive(file,extension);
    const {design,attached}=zmxSelection(files);
    await importFiles(design,attached);
  });
}

function drawNativeTrace(filename, options, {spot, detector}) {
  openWindow("analysis","OpticStudio · 原生结果");
  showSide(false);
  activeAnalysis = null;
  $("view").value = "study";
  analysisOptions();
  const panel = $("diagnostic");
  if (detector) {
    const d = detector;
    panel.replaceChildren(filename + " · 非序列矩形探测器 " + d.number +
      " · " + d.columns + " × " + d.rows + " 像素 · 总通量 " + d.total.toPrecision(7) +
      " · 峰值 " + d.peak.toPrecision(7) + "（工程通量单位）");
    densityMap("非相干通量 / 像素 · 对数色阶 · 从 0 开始的像素坐标", d.flux, true, d.peak || 1);
    return;
  }
  panel.replaceChildren(filename + " · OpticStudio 实光线 · Hx " + options.hx +
    " / Hy " + options.hy + " · " + spot.wavelength_um + " μm · 到达 " +
    spot.arrived + " / " + spot.launched);
  if (spot.arrived) {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 700;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    ctx.translate(350,350);
    const scale = 315/(spot.maximum || 1);
    ctx.strokeStyle = "#496676";
    ctx.beginPath();
    ctx.moveTo(-345,0); ctx.lineTo(345,0);
    ctx.moveTo(0,-345); ctx.lineTo(0,345);
    ctx.stroke();
    ctx.fillStyle = colors[0];
    for (const r of spot.rays) if (r.xy)
      ctx.fillRect((r.xy[0]-spot.centroid[0])*scale-1, (spot.centroid[1]-r.xy[1])*scale-1, 3,3);
    panel.append(canvas,"以质心为原点 · RMS " + spot.rms.toPrecision(6) +
      " · 最大半径 " + spot.maximum.toPrecision(6) + " · 单位 " + spot.unit);
  }
  analysisTable(["序号","Px","Py","X","Y","错误码","渐晕面"],
    spot.rays.map(r => [r.number,...r.pupil.map(v => fmt(v,5)),fmt(r.xy?.[0],7),
      fmt(r.xy?.[1],7),r.error,r.vignette]));
  $("analysis").scrollIntoView({block:"nearest"});
}

function zosConnectionText(c) {
  return [c.platform,"ZOSPy "+(c.zospy||"未安装"),c.connected
    ? "已连接并断开 · OpticStudio "+c.opticstudio+" · "+c.license+" · "+c.system_mode
    : "未连接 OpticStudio"].join(" · ");
}

function zosParameterLabel(key) {
  const names={gap:"面后间隔",conic:"圆锥系数",radius:"曲率半径",radius_x:"X 旋转半径",clear:"通光半径"};
  const unit=key==="conic"?"":key.startsWith("a")?" mm^"+(1-Number(key.slice(1))):" mm";
  return (names[key]||key.toUpperCase())+unit;
}

function zosMeritTable(panel,report) {
  const {optimization,dls}=report;
  if("max_rms_increase_um" in optimization)panel.append(reportElement("p","各场各色 RMS 允许增量　"+
    (optimization.max_rms_increase_um==null?"不限制":optimization.max_rms_increase_um+" μm")));
  const header=["MFE 行","原行","操作数","工况","单位","目标","权重","本地初值"];
  if(dls)header.push("原生初值","原生终值");
  if(report.after)header.push("本地终值","终值差（原生−本地）");
  const rows=optimization.rows.map((op,i)=>{
    const cells=[i+1,op.number,op.code,op.scope,op.unit,op.target,op.weight,op.local];
    if(dls)cells.push(dls.before.values[i],dls.after.values[i]);
    if(report.after)cells.push(report.after.values[i],dls.after.values[i]-report.after.values[i]);
    return cells;
  });
  panel.append(bar("MFE 评价表 · "+rows.length+" 行",control(report.after?"MFE 复核 CSV":"MFE 明细 CSV",()=>saveTableCsv("ZOS-API MFE",header,rows))));
  if(dls)panel.append(reportElement("p","原生 DLS 评价值 "+fmt(dls.before.merit,8)+" → "+fmt(dls.after.merit,8)));
  analysisTable(header,rows.map(row=>row.map(x=>typeof x==="number"?Number(x.toPrecision(8)):x)),panel);
  panel.append(reportElement("p","回读时检查变量范围　"+optimization.variables.map(v=>
    "S"+v.surface+" "+zosParameterLabel(v.parameter)+" ["+v.lower+", "+v.upper+"]").join("　")));
}

const zosFieldColumns=["场号","视场类型","视场 X","视场 Y","单位"];
function zosFieldValues(r) {
  return [r.field_number,FIELD_TYPE_META[r.field_type??"angle"].label,r.field_x,r.field_deg,r.field_unit];
}

function zosSpotTable(panel,check,reviewed) {
  const {rows,rings,max_rms_increase_um:limit}=check;
  const header=[...zosFieldColumns,"波长 nm","发射","共同到达","原生前到达","原生后到达","原生错误数",
    "原生前 RMS μm","原生后 RMS μm","原生增量 μm","RMS 上限 μm","允许增量 μm","优化前最大落点差 μm"];
  if(reviewed)header.push("本地前到达","本地后到达","本地前 RMS μm","本地后 RMS μm","本地增量 μm","优化后最大落点差 μm");
  const data=rows.map(r=>{
    const row=[...zosFieldValues(r),r.wavelength_nm,r.launched,r.common,r.arrived.native_before,r.arrived.native_after,r.native_errors,
      r.native_before_um,r.native_after_um,r.native_delta_um,r.rms_limit_um,limit,r.max_distance_before_um];
    if(reviewed)row.push(r.arrived.local_before,r.arrived.local_after,r.local_before_um,r.local_after_um,r.local_delta_um,r.max_distance_after_um);
    return row;
  });
  const name=reviewed?"双引擎光斑":"原生光斑";
  const section=document.createElement("section");
  section.className="zosSpots";
  const columns=["视场","波长 nm","共同 / 发射","原生 RMS 前 → 后","原生增量"];
  if(reviewed)columns.push("本地 RMS 前 → 后","本地增量","最大落点差（后）");
  columns.push("RMS 上限");
  const num=x=>x==null?"—":String(Number(x.toPrecision(6)));
  const pair=(a,b)=>a==null?"—":num(a)+" → "+num(b);
  const table=reportTable(columns,rows.map(r=>[
    opticalFieldLabel(r),r.wavelength_nm,r.common+" / "+r.launched,pair(r.native_before_um,r.native_after_um),num(r.native_delta_um),
    ...(reviewed?[pair(r.local_before_um,r.local_after_um),num(r.local_delta_um),num(r.max_distance_after_um)]:[]),
    num(r.rms_limit_um)
  ]));
  const increased=rows.filter(r=>r.increased.length).length;
  const filter=document.createElement("input"),label=document.createElement("label");
  filter.type="checkbox";
  filter.disabled=!increased;
  label.append(filter,"仅看 RMS 增大（"+increased+"）");
  filter.onchange=()=>rows.forEach((r,i)=>table.tBodies[0].rows[i].hidden=filter.checked&&!r.increased.length);
  rows.forEach((r,i)=>{
    const cells=table.tBodies[0].rows[i].cells;
    if(r.increased.includes("native"))cells[4].className="error";
    if(reviewed&&r.increased.includes("local"))cells[6].className="error";
  });
  const holder=document.createElement("div");
  holder.append(table);
  section.append(reportElement("h3",name+" · 同瞳点 "+rings+" 环 · "+rows.length+" 个工况"),
    bar(control(name+" CSV",()=>saveTableCsv(name,header,data)),label),
    reportElement("p","RMS 半径与落点差均为 μm。"+(limit==null?"未限制增量。":"逐工况允许增量 "+limit+" μm。")+
      " 到达集合不同或追迹报错时不计算差值，CSV 保留全部工况。"),holder);
  panel.append(section);
}

function zosComparisonTable(panel,report) {
  const labels={
    prepared:"仅本地参考，尚未在 OpticStudio 复算。",
    mismatch:"原生回读不符，已停止对照。以下为差异项。",
    incomplete:"共同光线不足、存在追迹错误或两端到达的光线不同。请检查逐光线记录。",
    optimized:"原生评价值已降低。请按原优化方案复核完整处方。",
    unimproved:"原生评价值未降低。可查看明细和复算结果。",
    compared:"已逐光线对照。请依据实际偏差判断，未设光斑验收阈值。"
  };
  panel.append(reportElement("p",zosConnectionText(report.connection)),reportElement("strong",labels[report.state]));
  const diff=report.checks.flatMap(step=>step.items.filter(x=>!x.match).map(x=>[step.stage,x.key,x.expected,x.actual]));
  if(diff.length) analysisTable(["阶段","参数","预期","回读"],diff,panel);
  if(report.native_issues?.length)panel.append(reportElement("strong","未输出优化副本。"+report.native_issues.join(" ")));
  if(report.spot_check)zosSpotTable(panel,report.spot_check,false);
  if(report.optimization)zosMeritTable(panel,report);
  if(!report.comparisons.length)return;
  const header=["波长 nm","本地到达","原生到达","共同","错误","渐晕","本地 RMS μm","原生 RMS μm","最大偏差 μm"];
  const data=report.comparisons.map(r=>[r.wavelength_nm,r.local_arrived,r.native_arrived,r.common,
    r.native_errors,r.native_vignetted,r.local_common_rms_um,r.native_common_rms_um,r.max_distance_um]);
  const csvHeader=[...zosFieldColumns,"本地 Hx","本地 Hy","原生 Hx","原生 Hy",...header];
  const csvRows=report.comparisons.map((r,i)=>[...zosFieldValues(r),r.local_hx,r.local_hy,r.native_hx,r.native_hy,...data[i]]);
  panel.append(bar("两端 RMS 仅取共同到达的光线",control("对照 CSV",()=>saveTableCsv("ZOS-API 对照",csvHeader,csvRows))));
  analysisTable(["视场",...header],data.map((row,i)=>[opticalFieldLabel(report.comparisons[i]),
    ...row.map(n=>n==null?"—":Number(n.toPrecision(7)))]),panel);
}

function zosReport(report,panel=info("ZOS-API 对照记录 · "+report.name)) {
  panel.replaceChildren();
  const save=control("下载复核包",()=>{
    const bytes=Uint8Array.from(atob(report.zip),c=>c.charCodeAt(0));
    saveBlob(new Blob([bytes],{type:"application/zip"}),"OpticcoPilot-ZOS.zip");
  });
  const file=document.createElement("input"), returned=document.createElement("div");
  file.type="file";file.accept=".json";file.hidden=true;
  file.onchange=async()=>{
    const selected=file.files[0];
    if(!selected)return;
    file.value="";
    returned.replaceChildren();
    try {
      const result=JSON.parse(await selected.text());
      if(!report.reference_sha256||result.reference_sha256!==report.reference_sha256||
         result.zmx_sha256!==report.zmx_sha256||result.rings!==report.rings)
        throw Error("处方或参考光线与本复核包不一致，请核对生成时的记录。");
      const optimized=["optimized","unimproved"].includes(result.state);
      if(optimized){
        if(!report.optimization||result.checks?.[0]?.stage!=="optimization"||
           ![result.dls?.before,result.dls?.after].every(x=>Number.isFinite(x?.merit)&&
             x.values?.length===report.optimization.rows.length&&x.values.every(Number.isFinite)))
          throw Error("原生 MFE 结果与优化任务不一致。");
        if(!result.native_trace?.cases?.length)
          throw Error("缺少原生逐光线数据，请用当前版本重新生成优化包。");
        result.optimization=report.optimization;
        // 外部文件的汇总值不作为双引擎复核依据。
        delete result.spot_check;
      }
      if(!result.connection?.connected||!["compared","incomplete","mismatch","optimized","unimproved"].includes(result.state)||
         !result.checks?.length||!Array.isArray(result.comparisons)||
         (!optimized&&result.state!=="mismatch"&&result.comparisons.length!==report.local.length))
        throw Error("请选择 Windows 复算输出的 result/report.json。");
      returned.append(reportElement("h3","外部报告 · "+selected.name+" · 仅核对输入标识，未验证文件来源"));
      zosComparisonTable(returned,result);
      offerLdeReview(returned,{...result,line:report.line});
    }catch(e){returned.replaceChildren(reportElement("p","无法读取对照结果。"+e.message));}
  };
  panel.append(bar(save,control("查看 Windows 返回报告",()=>file.click()),file,
    report.rings+" 环 · "+report.local.length+" 个工况 · 主谱线 #"+(report.line+1)));
  panel.append(reportElement("p","GCAT　"+(report.catalogs.join(" / ")||"无")+"　　随附材料　"+(report.attachments.join(" / ")||"无")));
  if(report.mode==="prepare")panel.append(reportElement("small",report.optimization?
    "在授权 Windows 主机运行 py -3.12 run_zos.py --optimize，将 result/report.json 回传复核。":
    "在授权 Windows 主机运行 py -3.12 run_zos.py（已有工程可加 --file edited.zos），回传 result/report.json 审阅。"));
  panel.append(returned);
  zosComparisonTable(panel,report);
  offerLdeReview(panel,report);
  panel.append(reportElement("h3","Optiland · 本地参考"));
  analysisTable(["视场","波长 nm","发射","到达","RMS 半径 μm"],report.local.map(r=>[
    opticalFieldLabel(r),r.wavelength_nm,r.launched,r.arrived,fmt(r.rms_um,6)]),panel);
  for(const note of report.notes)panel.append(reportElement("p",note));
}

async function openZosCompare() {
  const panel=info("ZOS-API · 当前镜头对照");
  const mode=document.createElement("select"),instance=document.createElement("input"),rings=document.createElement("input");
  mode.setAttribute("aria-label","ZOS-API 运行方式");
  for(const [key,label] of [["prepare","生成离线复核包"],["standalone","独立实例 · 保存并回读 ZOS"],["extension","交互扩展 · 只读对照"],
    ["prepare_dls","生成 MFE 优化包"],["standalone_dls","独立实例 · 原生 DLS 优化"]])
    mode.add(new Option(label,key));
  for(const [input,min,value,title] of [[instance,0,0,"交互扩展实例编号"],[rings,1,8,"对照瞳面环数"]]){
    Object.assign(input,{type:"number",value,min,step:1,required:true});
    input.setAttribute("aria-label",title);
    input.style.width="6em";
  }
  rings.max=32;
  const message=reportElement("p",""), result=document.createElement("div"),hint=reportElement("p","");
  const optimize=()=>mode.value.endsWith("_dls");
  const prepare=()=>mode.value.startsWith("prepare");
  const connection=()=>mode.value==="extension"?{mode:"extension",instance:instance.valueAsNumber}:
    {mode:prepare()?"environment":"standalone"};
  const probe=control("检查连接",()=>run(false)),go=control("生成复核包",()=>run(true));
  go.className="primary";
  const growth=document.createElement("input"),growthLabel=document.createElement("label");
  Object.assign(growth,{type:"number",min:"0",step:"any",placeholder:"不限制"});
  growth.style.width="7em";
  growthLabel.append("各场各色 RMS 允许增量 μm ",growth);
  const controls=bar(mode,"瞳环",rings,"实例",instance,growthLabel,probe,go);
  panel.append(controls,hint,message,result);
  function reset(){
    instance.disabled=mode.value!=="extension";
    growthLabel.hidden=growth.disabled=!optimize();
    probe.textContent=prepare()?"检查环境":"检查连接";
    go.textContent=optimize()?(prepare()?"生成优化包":"运行原生 DLS"):(prepare()?"生成复核包":"运行原生对照");
    message.textContent="";
    result.replaceChildren();
    hint.textContent=optimize()?
      "需已保存单结构优化表与正权重 MFE 评价行。限 EPD、近轴瞄准。增量填 0 禁止任一场点 RMS 增大。":({
      prepare:"生成离线 ZMX 与 Windows 复算脚本，不启动 OpticStudio。",
      standalone:"调用本机授权 OpticStudio 独立实例并回读 .zos 复核。",
      extension:"只读连接已启用 Interactive Extension 的实例（0 = 默认），不修改原处方。"
    })[mode.value];
  }
  async function run(compare){
    if((compare&&(!rings.reportValidity()||!growth.reportValidity()))||!instance.reportValidity())return;
    controls.inert=true;
    message.textContent="正在检查…";
    result.replaceChildren();
    try {
      if(!compare){
        const response=await request("tool/zos_connection",{args:connection()});
        message.textContent=zosConnectionText(response);
        return;
      }
      await guard(async()=>{
        try{
          const current=read(),args={...connection(),mode:mode.value.replace("_dls",""),line:+$("line").value,rings:rings.valueAsNumber};
          const name=optimize()?"zos_optimize":"zos_compare";
          if(optimize()){
            const text=savedPlans.get("optimize");
            if(!text)throw Error("尚未保存优化表，请先在优化窗口设置变量和评价行。");
            args.plan=JSON.parse(text);
            if(growth.value!=="")args.max_rms_increase_um=growth.valueAsNumber;
          }
          const response=await request("tool/"+name,{lens:current,args});
          record={name,lens:current,args,result:response};
          message.textContent=current.name+" · "+current.surfaces.length+" 面";
          zosReport(response,result);
        }catch(e){message.textContent=e.message;}
      });
    }catch(e){message.textContent=e.message;}
    finally{controls.inert=false;}
  }
  controls.oninput=reset;
  reset();
}

// 交互扩展或指定文件的快照只提供几何输入。是否产生候选由服务端按当前工作方案复算。
function offerLdeReview(panel,report,selection=[]) {
  if(report.checks?.length!==1)return;
  const optimized=report.checks[0].stage==="optimization"&&!!report.dls;
  if(!optimized&&(report.state!=="mismatch"||!["extension","file"].includes(report.checks[0].stage)))return;
  const view=document.createElement("div"),message=reportElement("p","");
  const review=control(optimized?"复核原生优化结果":"审阅 LDE 差异",()=>evaluate([]));
  const origin=optimized?"独立实例 · DLS":report.source_file?.name??("交互扩展实例 "+(report.connection.instance??0));
  const source={connection:report.connection,checks:report.checks,line:report.line,rings:report.rings,
    reference_sha256:report.reference_sha256,zmx_sha256:report.zmx_sha256,source_file:report.source_file,dls:report.dls,native_trace:report.native_trace};
  panel.append(bar(review,origin),message,view);
  let seq=0;
  function evaluate(cells){
    const requestId=++seq;
    return guard(async()=>{
      review.disabled=true;
      view.inert=true;
      message.textContent="正在核对当前处方和读回条件…";
      try{
        const current=read(), planText=savedPlans.get("optimize");
        const args={report:source,selected:cells,plan:planText?JSON.parse(planText):null};
        const result=await request("tool/zos_lde",{lens:current,args});
        if(requestId!==seq||!panel.isConnected||!$("workspaceInfo").open)return;
        view.replaceChildren();
        message.textContent=optimized?"已核对当前优化方案，整组复核 "+result.changes.length+" 处变化。":
          result.changes.length+" 个可识别的几何差异 · 仅修改选中项。材料和光阑保持原值。";
        const output=document.createElement("div");
        const rows=result.changes.map(x=>["S"+x.surface,zosParameterLabel(x.parameter),x.before??"∞",x.after??"∞"]);
        const columns=["面号","参数","当前值","回读值"];
        if(optimized)analysisTable(columns,rows,view);
        else {
          const choice=new Set(cells.length?cells:selection);
          const table=reportTable(["采用项",...columns],rows.map(row=>["",...row]));
          const options=[];
          const run=control("复算选中项",()=>evaluate(options.filter(el=>el.checked).map(el=>el.value)));
          run.className="primary";
          const invalidate=()=>{
            output.replaceChildren();
            message.textContent="选择已变更，请重新复算。";
            run.disabled=!options.some(el=>el.checked);
          };
          result.changes.forEach((change,i)=>{
            const el=document.createElement("input");
            Object.assign(el,{type:"checkbox",value:change.cell,checked:choice.has(change.cell),onchange:invalidate});
            el.setAttribute("aria-label",change.cell);
            table.tBodies[0].rows[i].cells[0].append(el);
            options.push(el);
          });
          if(rows.length)view.append(table);
          if(!cells.length&&result.blockers.length){
            view.append(reportElement("strong","系统条件不一致，不能生成候选。"));
            options.forEach(el=>el.disabled=true);
          }else if(options.length){
            run.disabled=!options.some(el=>el.checked);
            view.append(bar(run,control("全选",()=>{options.forEach(el=>el.checked=true);invalidate();}),
              control("清空",()=>{options.forEach(el=>el.checked=false);invalidate();})));
          }
        }
        view.append(output);
        if(result.after)ldeEvaluation(output,result);
        for(const text of result.blockers){
          const error=reportElement("p",text);
          error.className="error";
          output.append(error);
        }
        if(!optimized&&!cells.length)return;
        const action={name:"zos_lde",lens:current,args,result,source:origin};
        record=action;
        if(!result.candidate)return;
        const keep=control("保留为候选",()=>guard(async()=>{
          if($("lockPlan").checked)throw Error("当前方案已锁定，不能替换候选。");
          if(JSON.stringify(read())!==JSON.stringify(current)||savedPlans.get("optimize")!==planText)
            throw Error("处方或工作方案已变化，请重新对照。");
          if(candidate&&!confirm("替换当前待审阅候选？工作镜头保持不变。"))return;
          lens=current;
          setCandidate(result.candidate,result.candidate_plan,action);
          $("workspaceInfo").close();
          showSide(true);
          $("candidate").scrollIntoView({block:"nearest"});
          $("download").disabled=false;
          status("LDE 候选已保留，当前处方未变。点击采用后重新追迹，可撤销。");
        }));
        keep.disabled=$("lockPlan").checked;
        output.append(bar(keep,keep.disabled?"当前方案已锁定。":"已通过本地约束复核，请核对像质变化。"));
      }catch(e){
        view.replaceChildren();
        message.textContent=e.message;
      }finally{review.disabled=false;view.inert=false;}
    });
  }
}

function ldeEvaluation(panel,result) {
  const {before,after}=result;
  if(result.spot_check)zosSpotTable(panel,result.spot_check,true);
  if(result.optimization)zosMeritTable(panel,result);
  const axes="rms_x_um" in before.conditions[0];
  const focus=axes?["原 EFL X mm","新 EFL X mm","原 EFL Y mm","新 EFL Y mm",
    "原 RMS X μm","新 RMS X μm","原 RMS Y μm","新 RMS Y μm"]:["原焦距 mm","新焦距 mm"];
  const cols=["结构","波长 nm",...zosFieldColumns,...focus,"原 RMS μm","新 RMS μm","变化 μm","原到达","新到达","发射"];
  const rows=before.conditions.map((a,i)=>{
    const b=after.conditions[i];
    const values=axes?[a.efl_x_mm,b.efl_x_mm,a.efl_y_mm,b.efl_y_mm,
      a.rms_x_um,b.rms_x_um,a.rms_y_um,b.rms_y_um]:[a.efl_mm,b.efl_mm];
    return [a.configuration,a.wavelength_nm,...zosFieldValues(a),...values,a.rms_um,b.rms_um,b.rms_um-a.rms_um,a.arrived,b.arrived,b.launched];
  });
  panel.append(reportElement("h3","本地复核 · "+result.rings+" 环 · "+rows.length+" 个工况"),
    reportElement("p","最差 RMS 半径 "+fmt(before.worst_rms_um,4)+" → "+fmt(after.worst_rms_um,4)+" μm　评价值 "+
      fmt(before.merit,6)+" → "+fmt(after.merit,6)),
    bar(control("逐工况 CSV",()=>saveTableCsv("LDE 本地复核",cols,rows)),"变化量为新值减原值。"));
  if(result.worst_rms_increased)panel.append(reportElement("strong","最差工况的 RMS 半径增大，请核对逐视场变化后再决定是否采用。"));
  if(before.violations.length)panel.append(reportElement("p","原处方超限项　"+before.violations.join("、")));
  analysisTable(cols,rows.map(row=>row.map(x=>typeof x==="number"?Number(x.toPrecision(7)):x)),panel);
}

"use strict";

function reviewZmxMerit(report, adopt) {
  const {rows,active,mapped,limit}=report.merit_conversion;
  const group=document.createElement("details"), title=document.createElement("summary");
  title.textContent="评价函数 · "+mapped+" / "+rows.length+" 行可转换 · "+(active?"已加入工程":"未自动采用");
  group.open=!active;
  const columns=["行号","原始操作数","本地指标","面","波长 nm","视场 °","Px","Py","关系","目标","尺度","权重","说明"];
  const records=rows.map(({line,record,operand:o,reason})=>{
    const ray=o&&(o.metric.startsWith("REA")||o.metric==="AOI");
    return [line,record,o?.metric??"",o?.surface??(ray?"像面":""),o?.wavelength_nm??"",o?.field_deg??"",
      ray?o.px:"",ray?o.py:"",o?.relation??"",o?.target??"",o?.scale??"",o?.weight??"",
      reason??(o?.weight===0?"仅监视":"")];
  });
  const lens=report.candidate;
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
    " nm · 半视场 " + next.fields.join(" / ") + "°" +
    (report.catalog_sources?.length ? "\nGCAT: " + report.catalog_sources.map(c=>c.catalog+" ("+({unavailable:"未提供","archive-no-match":"存档内无对应牌号"}[c.source]??(c.origin==="builtin"?"内置 AGF":c.source))+")").join(" → ") : "");
  const env=next.environment;
  const conditions=bar("原单位 "+report.source_unit+" · 工作台 mm · "+
    (env?env.temperature_c+" °C · "+env.pressure_atm+" atm · 已修正折射率":"环境修正关闭"));
  const table = document.createElement("table");
  table.innerHTML = "<thead><tr><th>面</th><th>半径 mm</th><th>间隔 mm</th><th>原始玻璃</th><th>解析后的介质</th><th>材料来源</th><th>膜系</th><th>半口径 mm</th></tr></thead>";
  const body = table.createTBody();
  next.surfaces.forEach((s,i) => {
    const row = body.insertRow();
    for (const value of [String(i+1)+(s.stop?" 光阑":""),s.radius == null?"∞":fmt(s.radius,5),
      fmt(s.gap,5),report.glass_sources?.[i]?.requested??"—",s.n,report.glass_sources?.[i]?.origin==="builtin"?"内置 AGF":report.glass_sources?.[i]?.source??"—",report.source_coatings[i] || s.coating,fmt(s.clear,5)])
      row.insertCell().textContent = value;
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
  const rayColumns=["λ nm","视场 °","入瞳 mm","焦距 mm","像高 mm","RMS μm","到达","发射","平均透过强度"];
  const rayRows=report.lines.flatMap(line=>line.fields.map(field=>[
    line.wavelength_nm,field.field_deg,line.epd_mm,line.efl_mm,field.image_height_mm,
    field.rms_um,field.arrived,field.launched,field.mean_intensity
  ]));
  rays.append(heading,bar(control("导出实光线 CSV",()=>saveTableCsv(next.name+"-实光线",rayColumns,rayRows))));
  analysisTable(rayColumns,rayRows.map(row=>row.map((v,i)=>i===6||i===7?v:fmt(v,i===8?6:4))),rays);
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
     "转换后曲率半径 mm","转换后间隔 mm","转换后半口径 mm","原始膜系记录","实际界面模型","实际膜层 JSON"],
    next.surfaces.map((s,i)=>{
      const origin=report.glass_sources?.[i],code=origin?.resolved??s.n;
      const catalog=typeof code==="string"&&code.includes(":")?code.split(":").slice(0,-1).join(":"):"";
      return [i+1,s.stop,origin?.requested,s.n,catalog,origin?.origin==="builtin"?"内置 AGF":origin?.source,
        s.radius==null?"∞":s.radius,s.gap,s.clear,report.source_coatings?.[i],s.coating,
        s.layers==null?null:JSON.stringify(s.layers)];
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

async function importFiles(design,attached) {
  let report;
  try {
    if(attached.size===1) report=await request("zmx?filename="+encodeURIComponent(design.name),design);
    else {
      const files=[...attached.values()];
      if(files.reduce((sum,f)=>sum+f.size,0)>64*1024*1024) throw Error("附件合计不能超过 64 MiB。");
      const pairs=await Promise.all(files.map(async f=>[f.name,await attachmentBase64(f)]));
      report=await request("zmx/files",Object.fromEntries(pairs));
    }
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
  $("writeZmx").onclick=()=>guard(async()=>{
    const current=read(), line=current.aperture_type==="workingFNO"?current.working_fno_line:+$("line").value;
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
    const designs=files.filter(f=>/\.zmx$/i.test(f.name));
    if(designs.length!==1 || files.some(f=>!/\.(zmx|agf|dat)$/i.test(f.name)))
      throw Error("请选择一份 ZMX 及可选的 AGF、DAT 文件，或单独打开一个 ZAR/ZIP。");
    const design=designs[0], attached=new Map();
    for (const f of files) {
      const key=f.name.toLowerCase();
      if (attached.has(key)) throw Error("存在重名附件 "+f.name);
      attached.set(key,f);
    }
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

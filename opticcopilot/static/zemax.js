"use strict";

function reviewZmx(report, name) {
  lens = read();
  const panel = info("ZMX 导入核对 · " + name);
  const next = report.candidate;
  const notes = document.createElement("p");
  notes.textContent = report.notes.join("\n") + "\n主波长 " + next.wavelengths[report.primary_line] +
    " nm · 半视场 " + next.fields.join(" / ") + "°" +
    (report.catalog_sources?.length ? "\nGCAT: " + report.catalog_sources.map(c=>c.catalog+" ("+(c.source==="unavailable"?"未提供":c.source)+")").join(" → ") : "");
  const table = document.createElement("table");
  table.innerHTML = "<thead><tr><th>面</th><th>半径</th><th>间隔</th><th>原始玻璃</th><th>解析后的介质</th><th>材料来源</th><th>膜系</th><th>半口径</th></tr></thead>";
  const body = table.createTBody();
  next.surfaces.forEach((s,i) => {
    const row = body.insertRow();
    for (const value of [String(i+1)+(s.stop?" 光阑":""),s.radius == null?"∞":fmt(s.radius,5),
      fmt(s.gap,5),report.glass_sources?.[i]?.requested??"—",s.n,report.glass_sources?.[i]?.source??"—",report.source_coatings[i] || s.coating,fmt(s.clear,5)])
      row.insertCell().textContent = value;
  });
  const rays = document.createElement("details");
  const heading = document.createElement("summary");
  heading.textContent = "Optiland 实光线 · 六角采样 " + report.rings + " 环";
  const results = document.createElement("table");
  results.innerHTML = "<thead><tr><th>λ nm</th><th>视场 °</th><th>入瞳 mm</th><th>焦距 mm</th><th>RMS μm</th><th>到达 / 发射</th><th>平均透过强度</th></tr></thead>";
  const samples = results.createTBody();
  for (const line of report.lines) for (const field of line.fields) {
    const row = samples.insertRow();
    for (const value of [fmt(line.wavelength_nm,4),fmt(field.field_deg),fmt(line.epd_mm),
      fmt(line.efl_mm),fmt(field.rms_um,4),field.arrived + " / " + field.launched,
      fmt(field.mean_intensity,6)]) row.insertCell().textContent = value;
  }
  rays.append(heading,results);
  rays.open = true;
  const skipped = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "未映射的原生记录";
  skipped.append(summary,report.omitted_records.join(" · "));
  const accept = document.createElement("button");
  accept.className = "primary";
  accept.textContent = "保留为候选";
  accept.onclick = () => {
    $("workspaceInfo").close();
    setCandidate(next);
    showSide(true);
    $("candidate").scrollIntoView({block:"nearest"});
    record = {name:"zemax_import",lens,source:name,result:report};
    archive(record);
    $("download").disabled = false;
    $("log").textContent = report.notes.join("\n");
    status("已创建候选。采用后会重新追迹，也可交由澄光继续分析。");
  };
  const save = document.createElement("button");
  save.textContent = "下载转换记录";
  save.onclick = () => download(report,next.name + ".conversion");
  panel.append(notes,table,rays,skipped,accept,save);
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

function setupZemaxLibrary() {
  $("zemaxLibrary").onclick = () => guard(showZemaxLibrary);
  $("readZmx").onclick = () => $("zmxFile").click();
  $("zmxFile").onchange = () => guard(async () => {
    const file = $("zmxFile").files[0];
    $("zmxFile").value = "";
    if (!file) return;
    if (!/\.zmx$/i.test(file.name)) throw Error("请选择顺序 .zmx 文件。");
    reviewZmx(await request("zmx", file),file.name);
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

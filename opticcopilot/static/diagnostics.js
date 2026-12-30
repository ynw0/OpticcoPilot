"use strict";

// 横坐标取自引擎的采样点。缺光线的位置断开曲线。
function chart(title, x, series, target = $("diagnostic"), cursor = null) {
  const box = document.createElement("figure");
  const heading = document.createElement("figcaption");
  heading.textContent = title;
  const canvas = document.createElement("canvas");
  canvas.width = 900;
  canvas.height = 365;
  box.append(heading, canvas);
  target.append(box);
  const ctx = canvas.getContext("2d");
  const values = series.flatMap((s) => s.y).filter(Number.isFinite);
  if (!values.length) {
    box.replaceChildren(heading, "没有有效采样点");
    return;
  }
  // Step-by-step inspection needs the actual range even for tiny parameter changes.
  const anchor = cursor == null ? 0 : values[0];
  let lo = values.reduce((a,b)=>Math.min(a,b),anchor),
    hi = values.reduce((a,b)=>Math.max(a,b),anchor);
  if (cursor != null && lo === hi) {
    const margin = Math.abs(lo) * .05 || 1;
    lo -= margin;
    hi += margin;
  }
  const left = x.reduce((a,b)=>Math.min(a,b)),
    right = x.reduce((a,b)=>Math.max(a,b));
  const X = (n) => 132 + (725 * (n - left)) / (right - left || 1);
  const Y = (n) => 305 - (275 * (n - lo)) / (hi - lo || 1);
  ctx.font = "21px Segoe UI, sans-serif";
  for (let i = 0; i <= 4; i++) {
    const value = lo + ((hi - lo) * i) / 4;
    const sample = left + ((right - left) * i) / 4;
    ctx.strokeStyle = "#d3e1eb";
    ctx.beginPath();
    ctx.moveTo(132, Y(value));
    ctx.lineTo(857, Y(value));
    ctx.moveTo(X(sample), 30);
    ctx.lineTo(X(sample), 305);
    ctx.stroke();
    ctx.fillStyle = "#466275";
    ctx.textAlign = "right";
    ctx.fillText(Number(value.toPrecision(cursor == null ? 4 : 8)), 120, Y(value) + 7, 117);
    ctx.textAlign = "center";
    ctx.fillText(Number(sample.toPrecision(4)), X(sample), 341);
  }
  const legend = document.createElement("div");
  legend.className = "legend";
  series.forEach(({ y, name, x: samples = x }, i) => {
    const label = document.createElement("span");
    label.style.color = palette(i);
    const missing = y.filter((v) => v == null).length;
    label.textContent =
      "● " + name + (missing ? " · 缺 " + missing + " 点" : "");
    legend.append(label);
    ctx.strokeStyle = palette(i);
    ctx.lineWidth = 3;
    ctx.beginPath();
    y.forEach((v, j) => {
      if (v == null) return;
      if (j && y[j - 1] != null) ctx.lineTo(X(samples[j]), Y(v));
      else {
        ctx.moveTo(X(samples[j]), Y(v));
        ctx.fillStyle = palette(i);
        ctx.fillRect(X(samples[j]) - 2, Y(v) - 2, 4, 4);
      }
    });
    ctx.stroke();
  });
  if (cursor != null) {
    const px = X(x[cursor]), v = series[0].y[cursor];
    ctx.strokeStyle = "#b45309";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(px, 24);
    ctx.lineTo(px, 311);
    ctx.stroke();
    if (Number.isFinite(v)) {
      ctx.fillStyle = ctx.strokeStyle;
      ctx.beginPath();
      ctx.arc(px, Y(v), 6, 0, 2*Math.PI);
      ctx.fill();
    }
  }
  box.append(legend);
  registerCurve(canvas,x,series,132/900,857/900,left,right);
}

function analysisTable(columns, rows, target=$("diagnostic")) {
  const table = document.createElement("table");
  const header = table.createTHead().insertRow();
  for (const column of columns) {
    const th = document.createElement("th");
    th.textContent = column;
    header.append(th);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row) tr.insertCell().textContent = value;
  }
  target.append(table);
}

// 原始结果独立查看器：仅访问本次返回的 JSON，不重绘或调整光学数据。
function showResultDataInspector(entry=activeAnalysis) {
  if(!entry||entry.result==null)throw Error("请先计算或选择一个实际计算结果。");
  const panel=info("原始分析数据 · "+entry.name);
  const root=entry.result;
  let path=[],rows=[],columns=[],page=0,order=null,descending=false;
  const selected=new Set(),pageSize=100;
  const query=document.createElement("input");query.type="search";query.placeholder="检索当前表";
  query.setAttribute("aria-label","原始分析数据检索");
  const breadcrumb=document.createElement("span"),counts=document.createElement("span"),content=document.createElement("div");
  content.style.overflowX="auto";
  const up=control("上一级",()=>enter(path.slice(0,-1)));
  const prev=control("上一页",()=>{page--;draw();});
  const next=control("下一页",()=>{page++;draw();});
  const label=v=>v===undefined?"":v===null?"null":typeof v==="object"?JSON.stringify(v):String(v);
  const preview=v=>v!==null&&typeof v==="object"?
    (Array.isArray(v)?"数组 · "+v.length+" 项":"对象 · "+Object.keys(v).length+" 字段"):label(v);
  const fields=v=>v!==null&&typeof v==="object"?Object.keys(v):["value"];
  const field=(v,key)=>v!==null&&typeof v==="object"?Object.hasOwn(v,key)?v[key]:undefined:key==="value"?v:undefined;
  const position=()=>path.reduce((node,key)=>node[key],root);
  const quote=v=>/[\t\r\n"]/.test(v)?'"'+v.replaceAll('"','""')+'"':v;
  function enter(nextPath) {
    path=nextPath;
    const node=position();
    const values=Array.isArray(node)?node:[node];
    rows=values.map((value,index)=>({value,index}));
    const keys=new Set();
    for(const value of values)for(const key of fields(value))keys.add(key);
    columns=[...keys];
    selected.clear();query.value="";page=0;order=null;
    breadcrumb.textContent="result"+path.map(key=>typeof key==="number"?"["+key+"]":"["+JSON.stringify(key)+"]").join("");
    up.disabled=!path.length;
    draw();
  }
  function compare(a,b) {
    if(a==null)return b==null?0:1;
    if(b==null)return -1;
    const diff=typeof a==="number"&&typeof b==="number"?a-b:preview(a).localeCompare(preview(b),undefined,{numeric:true});
    return descending?-diff:diff;
  }
  function ordered(input) {
    return order==null?input:input.slice().sort((a,b)=>compare(field(a.value,order),field(b.value,order))||a.index-b.index);
  }
  function matching() {
    const needle=query.value.trim().toLocaleLowerCase();
    return ordered(needle?rows.filter(({value})=>columns.some(key=>
      key.toLocaleLowerCase().includes(needle)||preview(field(value,key)).toLocaleLowerCase().includes(needle))):rows);
  }
  function copyRows(asJson) {
    const chosen=ordered(rows.filter(row=>selected.has(row.index)));
    if(!chosen.length)throw Error("请先勾选需要复制的数据行。");
    const text=asJson?JSON.stringify({tool:entry.name,lens_name:entry.lens?.name??null,path,
      rows:chosen.map(row=>({source_row:row.index+1,value:row.value}))},null,2):
      [["源序号",...columns],...chosen.map(row=>[String(row.index+1),...columns.map(key=>label(field(row.value,key)))])].
        map(values=>values.map(quote).join("\t")).join("\n");
    return copyWorkbenchText(text,asJson?"复制原始数据 JSON":"复制原始数据 TSV");
  }
  const copyJson=control("复制所选 JSON",()=>guard(()=>copyRows(true)));
  const copyTsv=control("复制所选 TSV",()=>guard(()=>copyRows(false)));
  const all=control("选中检索结果",()=>{matching().forEach(row=>selected.add(row.index));draw();});
  const clear=control("清空选择",()=>{selected.clear();draw();});
  function draw() {
    const matches=matching(),totalPages=Math.max(1,Math.ceil(matches.length/pageSize));
    page=Math.max(0,Math.min(page,totalPages-1));
    prev.disabled=page===0;next.disabled=page===totalPages-1;
    copyJson.disabled=copyTsv.disabled=selected.size===0;
    counts.textContent="匹配 "+matches.length+" / "+rows.length+" 行 · 第 "+(page+1)+" / "+totalPages+
      " 页 · 已选 "+selected.size+" 行（含其他页或未匹配行）";
    const table=document.createElement("table");
    const head=table.createTHead().insertRow();
    for(const heading of ["选择","源序号"]){
      const th=document.createElement("th");th.textContent=heading;head.append(th);
    }
    for(const key of columns){
      const th=document.createElement("th");
      const sort=control(key+(order===key?(descending?" ▼":" ▲"):""),()=>{
        if(order===key)descending=!descending;else {order=key;descending=false;}
        page=0;draw();
      });
      th.append(sort);head.append(th);
    }
    const body=table.createTBody();
    const node=position();
    for(const {value,index} of matches.slice(page*pageSize,(page+1)*pageSize)){
      const tr=body.insertRow(),check=document.createElement("input");check.type="checkbox";
      check.checked=selected.has(index);check.setAttribute("aria-label","选择源数据行 "+(index+1));
      check.onchange=()=>{if(check.checked)selected.add(index);else selected.delete(index);draw();};
      tr.insertCell().append(check);tr.insertCell().textContent=index+1;
      for(const key of columns){
        const data=field(value,key),cell=tr.insertCell();
        const text=preview(data);
        cell.textContent=text.length>180?text.slice(0,180)+"…":text;
        if(data!==null&&typeof data==="object"){
          const prefix=Array.isArray(node)?[...path,index]:path;
          cell.append(" ",control("展开",()=>enter([...prefix,key])));
        }
      }
    }
    content.replaceChildren(table);
    if(!matches.length)content.append("当前路径没有匹配数据。");
  }
  query.oninput=()=>{page=0;draw();};
  panel.append(reportElement("small","只读原始数据 · 支持层级展开、筛选与完整复制"),
    bar(up,breadcrumb),bar(query,all,clear,copyTsv,copyJson),
    bar(prev,next,counts),content);
  enter([]);
}

function drawDiagnostic(view, data, args={}, display=null) {
  const panel = display?.target ?? $("diagnostic");
  renderDiagnostic(view,data,args,display,panel);
  if(["through_focus","fans","field","field_survey","opd"].includes(view)){
    const figures=panel.querySelectorAll(":scope > figure");
    if(figures.length>1){
      const grid=document.createElement("div");
      grid.className="analysisCharts";
      figures[0].before(grid);
      grid.append(...figures);
    }
  }
  const highlights=resultHighlights(view,data,display?.field??+$("angle").value);
  if(highlights.childElementCount)panel.prepend(highlights);
}
function renderDiagnostic(view,data,args,display,panel){
  const currentLens=display?.lens ?? lens;
  const fieldAngle=display?.field ?? +$("angle").value;
  const drawChart=(title,x,series,target=panel)=>chart(title,x,series,target);
  const drawTable=(columns,rows,target=panel)=>analysisTable(columns,rows,target);
  panel.replaceChildren();
  if (view === "standard_spot") return drawStandardSpot(data, panel);
  if (view === "spot_matrix") return drawSpotMatrix(data, panel);
  if (engineeringViews.has(view)) return drawEngineering(data,panel,display?.title);
  if(waveViews.has(view))return drawWaveOptics(panel,data,args);
  if(view==="zernike")return drawZernike(panel,data);
  if(view==="full_field")return drawFullField(panel,data);
  surveyPlots(view, data, args, panel);
  if (view === "energy") {
    const field = data.fields.find(f => f.field_deg === fieldAngle);
    drawChart("几何包围能量比例 / 质心半径 μm", field.energy.radius_um,
      [{name:field.field_deg + "°", y:field.energy.fraction}]);
    panel.append("R80 " + fmt(field.ee80_um) + " μm · 最大半径 " + fmt(field.geo_um) +
      " μm · 通光 " + field.arrived + " / " + field.launched);
    drawTable(["面", "面后介质", "折射率"],
      data.indices.map((n,i) => [i+1, currentLens.surfaces[i].n, fmt(n, 7)]));
  } else if (view === "fans") {
    for (const [axis, title] of [
      ["tangential_um", "子午 ΔY / Py"],
      ["sagittal_um", "弧矢 ΔX / Px"],
    ]) {
      drawChart(
        title + " · 相对主光线 / μm",
        data.pupil,
        data.fans.map((f) => ({ name: f.field_deg + "°", y: f[axis] })),
      );
    }
  } else if (view === "longitudinal") {
    drawChart("纵向像差 · 相对像面的轴向偏移 mm / 归一化瞳高", data.zones, [
      { name: data.wavelength_nm + " nm", y: data.longitudinal_mm },
    ]);
  } else if (view === "field") {
    const c = data.curvature;
    drawChart("场曲 · 焦面偏移 mm / 半视场 °", c.field_deg, [
      { name: "子午", y: c.tangential_mm },
      { name: "弧矢", y: c.sagittal_mm },
    ]);
    const d = data.distortion;
    if (d.length) {
      drawChart(
        "畸变 · % / 半视场 °",
        d.map((v) => v.field_deg),
        [{ name: data.projection, y: d.map((v) => v.percent) }],
      );
      drawTable(
        ["半视场 °", "主光线像高 mm", "参考像高 mm", "畸变 %"],
        d
          .filter((v) => currentLens.fields.includes(v.field_deg))
          .map((v) => [
            v.field_deg,
            fmt(v.chief_mm, 5),
            fmt(v.ideal_mm, 5),
            fmt(v.percent, 5),
          ]),
      );
    } else panel.append("畸变百分比需要离轴视场。");
  } else if (view === "ray") {
    const origin = data.opl_reference === "object_point" ? "物点" : "过全局原点且垂直入射光的波前";
    const triple = (arr, digits) => (Array.isArray(arr) ? arr.map((n) => fmt(n, digits)) : ["—", "—", "—"]);
    const surfLabel = (v) =>
      v.surface === "image"
        ? "像面"
        : v.surface_type === "coordinate_break"
          ? v.surface + " (坐标断点)"
          : v.surface_type === "mirror"
            ? v.surface + " (反射面)"
            : v.surface;
    const signLabel = (v) => (v.propagation_sign == null ? "—" : v.propagation_sign > 0 ? "+1" : "-1");
    panel.append(bar(`${data.wavelength_nm} nm · ${data.field_deg}° · P(${data.px}, ${data.py}) · 光程起点为${origin}`));
    panel.append("含全局/局部交点、法线与方向余弦；入射角相对法线，轴夹角相对 +Z 轴，光程带符号。");
    panel.append(bar(control("导出逐面光线 CSV",()=>{
      const stopped=data.path.find(v=>v.passed===false)?.surface;
      saveTableCsv("逐面光线",[
        "波长 nm","视场 °","Px","Py","光程参考","中止面","面","面型",
        "全局 X mm","全局 Y mm","全局 Z mm","局部 X mm","局部 Y mm","局部 Z mm",
        "全局法线 Nx","全局法线 Ny","全局法线 Nz","局部法线 Nx","局部法线 Ny","局部法线 Nz",
        "全局入射 L","全局入射 M","全局入射 N","局部入射 L","局部入射 M","局部入射 N",
        "全局出射 L","全局出射 M","全局出射 N","局部出射 L","局部出射 M","局部出射 N",
        "入射角 °","入射轴夹角 °","面前 n","面后 n","传播方向",
        "分段光程 mm","累计光程 mm","相对强度","状态","错误原因","环曲面矢高残差 mm",
      ],data.path.map(v=>[
        data.wavelength_nm,data.field_deg,data.px,data.py,data.opl_reference,stopped,v.surface,v.surface_type??"standard",
        ...[0,1,2].map(k=>v.xyz_mm?.[k]),...[0,1,2].map(k=>v.local_xyz_mm?.[k]),
        ...[0,1,2].map(k=>v.normal?.[k]),...[0,1,2].map(k=>v.local_normal?.[k]),
        ...[0,1,2].map(k=>v.incoming_lmn?.[k]),...[0,1,2].map(k=>v.local_incoming_lmn?.[k]),
        ...[0,1,2].map(k=>v.lmn?.[k]),...[0,1,2].map(k=>v.local_lmn?.[k]),
        v.incidence_deg,v.axis_angle_deg,v.index_before,v.index_after,v.propagation_sign,
        v.segment_opl_mm,v.opl_mm,v.intensity,v.passed===true?"通过":v.passed===false?"中止":"",
        v.error??(v.passed===false?"未提供中止原因":""),v.sag_residual_mm,
      ]));
    })));
    drawTable(
      ["面", "全局 X/Y/Z mm", "局部 X/Y/Z mm", "全局法线", "局部法线", "全局 L/M/N", "局部 L/M/N",
       "入射角 °", "面前 n", "面后 n", "传播", "分段光程 mm", "累计光程 mm", "状态"],
      data.path.map((v) => [
        surfLabel(v),
        triple(v.xyz_mm, 5).join(", "),
        triple(v.local_xyz_mm, 5).join(", "),
        triple(v.normal, 6).join(", "),
        triple(v.local_normal, 6).join(", "),
        triple(v.lmn, 6).join(", "),
        triple(v.local_lmn, 6).join(", "),
        fmt(v.incidence_deg, 6),
        fmt(v.index_before, 7),
        fmt(v.index_after, 7),
        signLabel(v),
        fmt(v.segment_opl_mm, 7),
        fmt(v.opl_mm, 7),
        v.passed ? "通过" : v.error??"中止",
      ]),
    );
    const residuals=data.path.filter(v=>Number.isFinite(v.sag_residual_mm));
    if(residuals.length)panel.append(bar("环曲面矢高残差（矢高 − 局部 Z）",
      ...residuals.map(v=>"S"+v.surface+"  "+v.sag_residual_mm.toExponential(3)+" mm")));
    if (Array.isArray(data.frames) && (data.coaxial === false || data.has_mirrors)) {
      drawTable(
        ["面", "类型", "全局原点 X/Y/Z mm", "局部 X 轴", "局部 Y 轴", "局部 Z 轴"],
        data.frames.map((fr) => {
          const isMir = typeof fr.surface === "number" && isMirrorSurface(currentLens.surfaces[fr.surface - 1]);
          return [
            fr.surface === "image" ? "像面" : fr.surface,
            fr.surface_type === "coordinate_break" ? "坐标断点" : fr.surface_type === "image" ? "像面" : isMir ? "反射面" : "标准",
            triple(fr.origin_mm, 5).join(", "),
            triple(fr.axes?.x, 6).join(", "),
            triple(fr.axes?.y, 6).join(", "),
            triple(fr.axes?.z, 6).join(", "),
          ];
        }),
      );
    }
  } else if (view === "opd") {
    const canvas = document.createElement("canvas");
    canvas.width = 520;canvas.height = 570;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const amplitude = Math.max(...data.samples.map((pt) => Math.abs(pt[2])));
    const radius = 115 / data.rings;
    const color=ratio=>`hsl(${125 - 115 * ratio} 78% 41%)`;
    for (const [px, py, waves] of data.samples) {
      const ratio = amplitude === 0 ? 0 : waves / amplitude;
      ctx.fillStyle = color(ratio);
      ctx.beginPath();
      ctx.arc(260 + 200 * px, 260 - 200 * py, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    const scale=ctx.createLinearGradient(60,0,460,0);
    for(let i=0;i<=40;i++)scale.addColorStop(i/40,color(amplitude?i/20-1:0));
    ctx.fillStyle=scale;ctx.fillRect(60,526,400,10);
    ctx.font="17px sans-serif";ctx.fillStyle="#254762";ctx.textAlign="center";
    for(const sign of [-1,0,1])ctx.fillText(Number((sign*amplitude).toPrecision(4))+" λ",260+sign*200,559,114);
    const pupil=document.createElement("figure");
    pupil.append(reportElement("figcaption","全瞳 OPD · "+data.wavelength_nm+" nm · "+data.field_deg+"°"),canvas);
    panel.append(
      pupil,
      "主光线参考球 · " + (data.remove_tilt ? "已去除倾斜和活塞" : "保留倾斜和活塞") +
        " · 光程差蓝至红 ±" +
        fmt(amplitude, 5) +
        " λ · RMS " +
        fmt(data.rms_waves, 5) +
        " λ · 峰谷值 " +
        fmt(data.pv_waves, 5) +
        " λ · 通光 " +
        data.arrived +
        "/" +
        data.launched,
    );
    const sections = [
      ["子午 Py（Px=0）", data.sections.tangential],
      ["弧矢 Px（Py=0）", data.sections.sagittal],
    ];
    drawChart("光瞳 OPD 截面 · λ / 归一化瞳坐标", [-1, 1],
      sections.map(([label, part]) => ({
        name: label + " · 到达/发射 " + part.arrived + "/" + part.launched,
        x: part.pupil, y: part.opd_waves,
      })));
    const note = document.createElement("p");
    note.textContent = "全瞳 "+data.rings+" 环 · 两轴各独立追迹 "+data.section_points+
      " 点 · 主光线共用，遮挡处断线。";
    panel.append(note);
    const detail = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "截面采样数据";
    detail.append(summary);
    drawTable(["方向", "归一化瞳坐标", "OPD λ", "状态"],
      sections.flatMap(([label, part]) => part.pupil.map((p, i) => [
        label, fmt(p, 6), fmt(part.opd_waves[i], 6),
        part.opd_waves[i] == null ? "未通光" : "通过",
      ])), detail);
    panel.append(bar(control("导出 OPD 双轴截面 CSV",()=>saveTableCsv("OPD-双轴截面",
      ["波长 nm","视场 °","环数","截面点数设置","参考基准","去除倾斜与活塞",
       "方向","归一化瞳坐标","OPD λ","状态","本轴到达","本轴发射"],
      sections.flatMap(([label,part])=>part.pupil.map((p,i)=>[
        data.wavelength_nm,data.field_deg,data.rings,data.section_points,data.reference,data.remove_tilt,
        label,p,part.opd_waves[i],part.opd_waves[i]==null?"未通光":"通过",part.arrived,part.launched,
      ]))))));
    panel.append(detail);
  } else if (view === "psf") {
    const canvas = document.createElement("canvas");
    [canvas.height, canvas.width] = data.shape;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(canvas.width, canvas.height);
    // 以峰值归一，用对数色阶显示低强度旁瓣。
    data.intensity.forEach((row, y) =>
      row.forEach((value, x) => {
        const t = Math.log10(1 + 9999 * value) / 4;
        image.data.set(
          [255 * t, 230 * t ** 2, 28 + 195 * Math.sqrt(t), 255],
          4 * ((canvas.height - y - 1) * canvas.width + x),
        );
      }),
    );
    ctx.putImageData(image, 0, 0);
    canvas.className = "psf";
    canvas.style.aspectRatio =
      (canvas.width * data.pixel_um[0]) / (canvas.height * data.pixel_um[1]);
    canvas.setAttribute("aria-label","PSF · 对数显示 0–1 · 像素间距 "+data.pixel_um.map(n=>fmt(n,4)).join(" × ")+" μm");
    panel.append(
      canvas,
      "Strehl 比 " +
        fmt(data.strehl, 5) +
        " · 像素间距 " +
        data.pixel_um.map((n) => fmt(n, 4)).join(" × ") +
        " μm · 对数显示 0–1",
    );
  }
}

// Each live analysis type can override only the common sampling settings it
// actually passes to the existing engine. Normal tracing and optimization
// continue to read the system controls.
let staleLiveAnalysis=null, liveAnalysisSequence=0;
const analysisPoliciesKey="optic.analysisPolicies";
function setupAnalysisPolicies() {
  try {
    const saved=JSON.parse(localStorage.getItem(analysisPoliciesKey)??"{}");
    if(["retain","clear"].includes(saved.retention))$("analysisRetention").value=saved.retention;
    if(["manual","existing"].includes(saved.update))$("analysisUpdatePolicy").value=saved.update;
  }catch{status("分析更新偏好无法读取。",true);}
  const save=()=>{
    try{localStorage.setItem(analysisPoliciesKey,JSON.stringify({
      retention:$("analysisRetention").value,update:$("analysisUpdatePolicy").value
    }));}catch(e){status("保存分析更新偏好失败："+e.message,true);}
    if($("analysisRetention").value==="clear"&&staleLiveAnalysis){
      discardLiveAnalysisState();
      $("diagnostic").hidden=false;$("standard").hidden=true;
      $("diagnostic").textContent="旧结果已清除，请更新计算。";
    }
  };
  $("analysisRetention").onchange=$("analysisUpdatePolicy").onchange=save;
}
function discardLiveAnalysisState() {
  liveAnalysisSequence++;
  staleLiveAnalysis=null;activeAnalysis=null;
  $("staleAnalysis").replaceChildren();$("staleAnalysis").hidden=true;
  $("analysisValidity").textContent="尚未计算";
  refreshPrimaryAnalysisText?.();
}
function showStaleAnalysis(reason) {
  if(!staleLiveAnalysis)return false;
  $("analysisValidity").textContent="过期 · "+reason;
  $("staleAnalysisReason").textContent="过期结果（只读） · "+reason;
  $("staleAnalysis").hidden=false;$("standard").hidden=true;$("diagnostic").hidden=true;
  $("analysis")?.setAnalysisMode?.("plot");
  refreshPrimaryAnalysisText?.();
  return true;
}
function invalidateLiveAnalysis(reason,retain=true) {
  refreshIndependentAnalyses();
  liveAnalysisSequence++;
  const connected=$("analysis").tab?.isConnected;
  if(!retain||$("analysisRetention").value!=="retain"||!connected){
    discardLiveAnalysisState();
    return false;
  }
  if(activeAnalysis) {
    const source=$("standard").hidden?$("diagnostic"):$("standard");
    const copy=source.cloneNode(true);
    const originals=source.querySelectorAll("canvas");
    copy.querySelectorAll("canvas").forEach((canvas,i)=>{
      const img=document.createElement("img");img.src=originals[i].toDataURL();
      img.alt=originals[i].getAttribute("aria-label")??"原分析图";
      canvas.replaceWith(img);
    });
    const plot=$("analysis").dataset.plot;
    if(source.id==="standard"){
      const oldPlots=[...copy.querySelectorAll(".plots > div")];
      if(plot==="spots")oldPlots[1]?.remove();
      if(plot==="mtf")oldPlots[0]?.remove();
      // Freeze the actually visible chart selection, independent of later view changes.
      copy.querySelector(".plots")?.classList.remove("plots");
    }
    copy.removeAttribute("id");copy.hidden=false;
    copy.querySelectorAll("[id]").forEach(el=>el.removeAttribute("id"));
    copy.querySelectorAll("button,input,select,textarea").forEach(el=>el.remove());
    copy.querySelectorAll("a").forEach(a=>a.replaceWith(...a.childNodes));
    const src=structuredClone(activeAnalysis),title=$("analysis").tab.textContent;
    const area=$("staleAnalysis"), heading=document.createElement("h3");
    heading.id="staleAnalysisReason";
    staleLiveAnalysis={record:src,title};
    area.replaceChildren(heading,snapshotConditions(src,title),
      control("导出当时计算记录 JSON",()=>download(src,src.name+"-旧结果")),copy);
  }
  activeAnalysis=null;
  $("download").disabled=true;
  return showStaleAnalysis(reason);
}
function markLiveAnalysisCurrent(entry,historical=false) {
  staleLiveAnalysis=null;activeAnalysis=entry;
  $("analysis").querySelector(".windowBody").scrollTop=0;
  $("staleAnalysis").replaceChildren();$("staleAnalysis").hidden=true;
  $("standard").hidden=$("view").value!=="quality";
  $("diagnostic").hidden=$("view").value==="quality";
  $("analysisValidity").textContent=historical?"历史结果 · 原镜头与参数":"已计算 · "+(entry.lens?.name??entry.name);
  refreshPrimaryAnalysisText?.();
}
function analysisConditionChanged(reason,automatic=false) {
  const preserved=invalidateLiveAnalysis(reason);
  if(!preserved){
    $("standard").hidden=true;$("diagnostic").hidden=false;
    $("diagnostic").textContent="设置已改变，请点击更新计算。";
    $("analysisValidity").textContent="待更新";
  }
  if(automatic&&$("analysisUpdatePolicy").value==="existing")return guard(showAnalysis);
}

const windowSampling=new Map();
const commonSamplingIds=["rings","grid","frequency"];
function windowSamplingKeys(view) {
  if(view==="cardinal_points"||view==="working_fno")return [];
  if(waveViews.has(view))return view==="contrast_loss"?["grid","frequency"]:["grid"];
  if(engineeringViews.has(view)){
    const args=engineeringParams(view);
    return commonSamplingIds.filter(id=>Object.hasOwn(args,id));
  }
  return ({
    quality:commonSamplingIds,spot_matrix:["rings"],energy:["rings"],through_focus:commonSamplingIds,
    footprint:["rings"],psf:["grid"],opd:["rings"],zernike:["rings"],full_field:["rings"],
  })[view]??[];
}
function windowSamplingValue(view,id) {return windowSampling.get(view)?.[id]??$(id).value;}
function applyWindowSampling(view,args) {
  const local=windowSampling.get(view)??{};
  return {...args,...Object.fromEntries(Object.entries(local)
    .filter(([key])=>Object.hasOwn(args,key)).map(([key,value])=>[key,Number(value)]))};
}
function setWindowSampling(view,values) {
  const local=Object.fromEntries(windowSamplingKeys(view).filter(id=>Object.hasOwn(values,id)).map(id=>[id,String(values[id])]));
  if(Object.keys(local).length)windowSampling.set(view,local);else windowSampling.delete(view);
}
function updateWindowSamplingStatus(actual=null,pending=false) {
  const view=$("view").value, keys=windowSamplingKeys(view);
  $("windowSampling").hidden=!keys.length;
  const state=$("windowSamplingState");
  const local=windowSampling.get(view), describe=(args)=>keys.filter(id=>args[id]!=null)
    .map(id=>analysisPresetLabel(id)+" "+args[id]).join(" · ");
  state.textContent=!keys.length?"":(local?"本分析独立："+describe(local):"跟随系统采样")+
    (pending?" · 设置已改变，尚未更新":actual?" · 已显示："+describe(actual):"");
}
function windowSamplingDialog() {
  const view=$("view").value,keys=windowSamplingKeys(view);
  if(!keys.length)throw Error("本分析无可独立覆盖的公共采样参数。");
  const panel=info("本分析采样设置"),fields={};
  for(const id of keys) {
    const field=$(id).cloneNode(true), label=document.createElement("label");
    field.removeAttribute("id");field.value=windowSamplingValue(view,id);
    if(view==="contrast_loss"&&id==="frequency")field.step="any";
    label.append(analysisPresetLabel(id)+" ",field);fields[id]=field;panel.append(bar(label));
  }
  const apply=values=>{
    setWindowSampling(view,values);
    analysisConditionChanged("独立采样已改变");
    updateWindowSamplingStatus(null,true);$("workspaceInfo").close();
  };
  panel.prepend("仅影响当前分析类型的下一次更新，不改变系统采样、其他分析、优化或固定快照。");
  panel.append(bar(control("跟随系统",()=>guard(()=>apply({}))),
    control("保存独立采样",()=>guard(()=>{
      const values={};
      for(const [id,field] of Object.entries(fields)){
        const value=Number(field.value);
        if(!field.value||!field.checkValidity()||!Number.isFinite(value)||(id==="frequency"&&view!=="contrast_loss"&&value<=0))
          throw Error("请检查 "+analysisPresetLabel(id));
        values[id]=field.value;
      }
      apply(values);
    }))));
}
function analysisOptions() {
  const view = $("view").value;
  $("standard").hidden = view !== "quality";
  $("diagnostic").hidden = view === "quality";
  $("angle").hidden = !["ray", "psf", "opd", "through_focus", "energy", "zernike", "full_field"].includes(view);
  $("cutLabel").hidden = view!=="opd";
  showZernikeOptions(view);
  for(const id of fullFieldControls)$(id).parentElement.hidden=view!=="full_field";
  $("fullFieldHint").hidden=view!=="full_field";
  for(const label of ["spotWaveLabel","spotFieldLabel","spotColorLabel","spotSymbolsLabel","spotReferenceLabel","spotDistributionLabel","spotSamplingLabel","spotRefWaveLabel","spotScaleLabel","spotAiryLabel","spotCompareLabel"])
    $(label).hidden=view!=="standard_spot";
  if(view==="standard_spot") $("spotRefWave").disabled=$("spotWave").value!=="";
  $("matrixLabel").hidden=$("defocusLabel").hidden=$("configLabel").hidden=view!=="spot_matrix";
  if (view==="spot_matrix") {
    const picker=$("matrixConfig"), old=picker.value;
    const configs=handLimits().configurations ?? [];
    picker.replaceChildren(new Option("基准",""));
    if (configs.length) picker.add(new Option("基准和全部结构","*"));
    for(const c of configs) picker.add(new Option("基准 + "+c.name,"cfg/"+c.name));
    if([...picker.options].some(o=>o.value===old)) picker.value=old;
  }
  $("tiltLabel").hidden = !["opd","zernike","full_field"].includes(view);
  showWaveOptions(view);
  $("footLabel").hidden = view !== "footprint";
  $("stepLabel").hidden = $("spanLabel").hidden = view !== "through_focus";
  $("recalculate").hidden = view === "study";
  $("projection").hidden = view !== "field";
  $("rayX").hidden = $("rayY").hidden = view !== "ray";
  engineeringOptions(view);
  updateWindowSamplingStatus();
  if(staleLiveAnalysis){$("standard").hidden=true;$("diagnostic").hidden=true;}
}

// Shared by the primary analysis and independently updated live windows.
function analysisToolName(view) {
  if(![...$("view").options].some(option=>option.value===view&&!option.hidden)||view==="study")
    throw Error("该入口不是当前版本可恢复的实时分析类型。");
  if(waveViews.has(view))return "wave_optics";
  if(engineeringViews.has(view))return "engineering";
  if(view==="quality"||view==="energy")return "analyze";
  if(["standard_spot","spot_matrix","through_focus","field_survey","footprint","zernike","full_field"].includes(view))return view;
  if(view==="ray")return "single_ray";
  if(view==="psf")return "diffraction";
  if(view==="opd")return "wavefront";
  if(["fans","field","longitudinal"].includes(view))return "aberrations";
  throw Error("该分析类型缺少真实工具入口："+view);
}
function qualityArgs(design, useWindowSampling=true) {
  const args=currentAnalysis(), sampled=useWindowSampling?applyWindowSampling("quality",args):args;
  return supportsAxialAnalysis(design)?sampled:{rings:sampled.rings};
}
function analysisRequest(view) {
  const name=analysisToolName(view);
  if(view==="quality")return {name,args:qualityArgs(read()),line:+$("line").value};
  const line = Number($("line").value);
  const angle = Number($("angle").value);
  let args = { line };
  if(waveViews.has(view)){
    Object.assign(args,waveParameters(view,angle));
  }else if (engineeringViews.has(view)) {
    Object.assign(args, engineeringParams(view));
  } else if (view==="standard_spot") {
    Object.assign(args,{line:$("spotWave").value===""?null:+$("spotWave").value,
      field_deg:$("spotField").value===""?null:+$("spotField").value,
      reference_line:+$("spotRefWave").value,reference:$("spotReference").value,
      distribution:$("spotDistribution").value,sampling:$("spotSampling").valueAsNumber,
      color_by:$("spotColor").value,symbols:$("spotSymbols").checked,plot_scale_um:$("spotScale").valueAsNumber,
      airy_disk:$("spotAiry").checked,compare_os:$("spotCompare").checked});
  } else if (view==="spot_matrix") {
    const cfg=$("matrixConfig").value;
    const dz=list($("matrixDz").value);
    if(!dz.every(Number.isFinite)) throw Error("请输入用逗号分隔的离焦位置，单位 mm。");
    Object.assign(args,{rings:$("rings").valueAsNumber,reference:$("matrixReference").value,
      defocus_mm:dz,configurations:cfg?(handLimits().configurations??[]):[],
      selected_configuration:cfg.startsWith("cfg/")?cfg.slice(4):null});
  } else if (view === "energy") {
    delete args.line;
    args.rings = $("rings").valueAsNumber;
  } else if (view === "through_focus") {
    Object.assign(args, {field_deg: angle, frequency: $("frequency").valueAsNumber,
      grid: +$("grid").value, rings: $("rings").valueAsNumber,
      steps: $("steps").valueAsNumber, half_span_mm: $("span").valueAsNumber});
  } else if (view === "footprint") {
    Object.assign(args, {surface: +$("footSurface").value, rings: $("rings").valueAsNumber});
  } else if (view === "ray") {
    Object.assign(args, {
      field_deg: angle,
      px: $("px").valueAsNumber,
      py: $("py").valueAsNumber,
    });
  } else if (view === "psf") {
    Object.assign(args, { field_deg: angle, grid: Number($("grid").value) });
  } else if (view === "opd" || view === "zernike" || view === "full_field") {
    if (view==="opd") {
      if (!$("cutPoints").value || !$("cutPoints").checkValidity()) throw Error("截面点数须为 3 至 513 的奇数。");
      args.section_points=$("cutPoints").valueAsNumber;
    }
    Object.assign(args, {
      field_deg: angle,
      rings: $("rings").valueAsNumber,
      remove_tilt: $("removeTilt").checked,
    });
    if(view==="zernike")Object.assign(args,zernikeParameters());
    if(view==="full_field")Object.assign(args,fullFieldParameters());
  } else if(view!=="field_survey")args.projection = $("projection").value;
  args=applyWindowSampling(view,args);
  return {name,args,line,angle};
}
async function showAnalysis() {
  invalidateLiveAnalysis("正在更新，请等待新结果");
  analysisOptions();
  const view = $("view").value;
  if (view === "quality") return run("analyze",{},true);
  if (view === "study") return;
  activeAnalysis = null;
  $("diagnostic").replaceChildren();
  const current = read();
  if (!lines.length) updateSelectors(current);
  const {name,args,line,angle}=analysisRequest(view),sequence=liveAnalysisSequence;
  if(!staleLiveAnalysis)$("analysisValidity").textContent="正在计算";
  status("正在追迹…");
  $("download").disabled = true;
  $("log").replaceChildren();
  const engine = activeComputeEngine($("analysis"));
  if (backgroundAnalysisTools.has(name))
    return queueCalculation(name, {lens:current, args, engine}, result =>
      finishAnalysis(current,name,args,view,result,line,sequence,angle));
  finishAnalysis(current,name,args,view,await request("tool/"+name,{lens:current,args,engine}),line,sequence,angle);
}
function finishAnalysis(current,name,args,view,result,submittedLine,sequence,submittedField) {
  if(sequence!==liveAnalysisSequence){
    archive({name,lens:current,args,result,display_line:view==="energy"?submittedLine:null,display_field:view==="energy"?submittedField:null});
    status("计算完成，但输入或目标已变化，结果仅保留在计算记录。");return;
  }
  const line=submittedLine;
  const data = view === "energy" ? result.lines[line] : result;
  lens = current;
  drawDiagnostic(view,data,args,{target:$("diagnostic"),lens:current,field:submittedField,title:$("view").selectedOptions[0].text});
  if (result?.engine_comparison && typeof renderEngineComparison === "function") {
    const cmpNode = renderEngineComparison(result.engine_comparison);
    if (cmpNode) $("diagnostic").prepend(cmpNode);
  }
  record = { name, lens, args, result, display_line:view==="energy"?line:null, display_field:view==="energy"?submittedField:null };
  markLiveAnalysisCurrent(record);
  updateWindowSamplingStatus(args);
  $("download").disabled = false;
  const engTag = result?.engine_comparison?.status === "ok" ? "本地 + Zemax · " : "本地 · ";
  status(
    engTag +
      ((view === "spot_matrix" || data.wavelengths_nm?.length > 1) ? "多波长 · " : data.wavelength_nm + " nm · ") +
      $("view").selectedOptions[0].text,
  );
}

function updateSelectors(current) {
  for (const [id, values, unit] of [
    ["line", current.wavelengths, " nm"],
    ["angle", current.fields, "°"],
    ["footSurface", current.surfaces.flatMap((s, i) => s.surface_type==="coordinate_break"?[]:[i+1]), ""],
    ["spotWave", current.wavelengths, " nm"],
    ["spotRefWave", current.wavelengths, " nm"],
    ["spotField", current.fields, "°"],
  ]) {
    const previous = $(id).value;
    $(id).replaceChildren(
      ...(["spotWave","spotField"].includes(id)?[new Option("所有","")]:[]),
      ...values.map((v, i) => new Option(v + unit, ["line","spotWave","spotRefWave"].includes(id) ? i : v)),
    );
    if ([...$(id).options].some((o) => o.value === previous))
      $(id).value = previous;
  }
}

function surveyPlots(view, data, args={}, panel=$("diagnostic")) {
  const drawChart=(title,x,series,target=panel)=>chart(title,x,series,target);
  const drawTable=(columns,rows,target=panel)=>analysisTable(columns,rows,target);
  if (view === "field_survey") {
    for (const [key, label] of [
      ["illumination_pct", "相对照度 % · 各谱线以全场峰值归一"],
      ["cra_deg", "像面主光线角 °"],
      ["lateral_um", "横向色差 μm · 参考 " + data.wavelength_nm + " nm"],
    ])
      drawChart(label + " / 半视场 °", data.field_deg,
        data.lines.map(line => ({name:line.wavelength_nm + " nm", y:line[key]})));
    if (data.lines.some(line => line.illumination_pct.includes(null)))
      panel.append("存在方向映射折叠或无有效照度的谱线，其归一化照度不可用。");
  }
  if (view === "through_focus") {
    const axis = data.samples.map(v => v.dz_mm);
    panel.append(bar(control("导出离焦扫描 CSV",()=>saveTableCsv("离焦扫描",
      ["波长 nm","视场 °","频率 lp/mm","环数","FFT 网格","单侧步数","单侧范围 mm",
       "离焦 mm","首面至像面 mm","RMS μm","MTF T","MTF S","到达数","发射数","错误原因"],
      data.samples.map(v=>[data.wavelength_nm,data.field_deg,data.frequency,args.rings,args.grid,args.steps,args.half_span_mm,
        v.dz_mm,v.ttl_mm,v.rms_um,v.T,v.S,v.arrived,v.launched,v.error??""])))));
    drawChart("FFT MTF · " + data.frequency + " lp/mm / 离焦 mm", axis,
      ["T","S"].map(key => ({name:key, y:data.samples.map(v => v[key] ?? null)})));
    drawChart("RMS μm / 离焦 mm", axis,
      [{name:data.field_deg + "°", y:data.samples.map(v => v.rms_um ?? null)}]);
    drawTable(["离焦 mm", "首面至像面 mm", "通过 / 发射", "RMS μm", "MTF T", "MTF S"],
      data.samples.map(v => [fmt(v.dz_mm, 5), fmt(v.ttl_mm??null, 6), v.error || v.arrived + " / " + v.launched,
        fmt(v.rms_um), fmt(v.T, 5), fmt(v.S, 5)]));
  }
  if (view === "footprint") {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 720;
    canvas.className = "psf";
    const ctx = canvas.getContext("2d");
    const rejected=data.fields.flatMap(f=>(f.lost_points??[]).map(p=>({...p,field_deg:f.field_deg})));
    const extent=rejected.reduce((max,p)=>p.xy_mm?Math.max(max,...p.xy_mm.map(Math.abs)):max,data.clear_mm);
    const scale=320/extent, rim=scale*data.clear_mm;
    ctx.translate(360, 360);
    if(data.mask)ctx.drawImage(apertureCanvas(data.mask),-rim,-rim,2*rim,2*rim);
    ctx.strokeStyle = "#acbfce";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(0, 0, rim, 0, 2 * Math.PI);
    ctx.moveTo(-330, 0); ctx.lineTo(330, 0);
    ctx.moveTo(0, -330); ctx.lineTo(0, 330);
    ctx.stroke();
    ctx.strokeStyle="#bd5a29";
    ctx.beginPath();
    for(const point of rejected)if(point.xy_mm){
      const x=point.xy_mm[0]*scale,y=-point.xy_mm[1]*scale;
      ctx.moveTo(x-3,y-3);ctx.lineTo(x+3,y+3);ctx.moveTo(x-3,y+3);ctx.lineTo(x+3,y-3);
    }
    ctx.stroke();
    data.fields.forEach((f, i) => {
      ctx.fillStyle = palette(i) + "ab";
      for (const [x,y] of f.xy_mm??[])
        ctx.fillRect(scale*x - 2, -scale*y - 2, 4, 4);
    });
    panel.append(canvas,"第 "+data.surface+" 面 · 局部 X/Y · 净半口径 "+data.clear_mm+" mm · 彩点为通过光线"+
      (data.mask?"，灰色为遮挡区":"")+(rejected.some(p=>p.xy_mm)?"，橙叉为本面首次失效的有效交点":""));
    const header=["面号","波长 nm","半视场 °","环数","净半口径 mm","通过数","发射数","最大半径 mm","外圆余量 mm","本面入射","到达像面","备注"];
    const row=f=>[data.surface,data.wavelength_nm,f.field_deg,data.rings??args.rings,data.clear_mm,
      f.passed,f.launched,f.radius_mm,f.margin_mm,f.incident,f.arrived,f.error??(f.passed===0?"无通光":"")];
    const points=control("导出逐点足迹 CSV",()=>saveTableCsv("光线足迹-逐点",
      [...header,"落点序号（返回顺序）","X mm","Y mm"],
      data.fields.flatMap(f=>(f.xy_mm??[]).map((xy,i)=>[...row(f),i+1,xy[0],xy[1]]))));
    points.disabled=!data.fields.some(f=>Array.isArray(f.xy_mm));
    panel.append(bar(control("导出逐视场足迹 CSV",()=>saveTableCsv("光线足迹-逐视场",header,data.fields.map(row))),points));
    if(data.fields.some(f=>!Array.isArray(f.xy_mm)))panel.append("部分视场未返回逐点明细，未补造落点。");
    drawTable(["半视场 °","通过 / 发射","本面入射","到达像面","最大半径 mm","外圆余量 mm"],
      data.fields.map(f=>[f.field_deg,f.passed+" / "+f.launched,f.incident??"—",f.arrived??"—",fmt(f.radius_mm,5),fmt(f.margin_mm,5)]));
    panel.querySelectorAll("tbody tr").forEach((row, i) => row.style.color = palette(i));
    if(rejected.length)panel.append(bar(control("导出本面失效光线 CSV",()=>saveTableCsv("本面失效光线",
      ["面号","波长 nm","半视场 °","发射序号","局部 X mm","局部 Y mm","原因"],
      rejected.map(p=>[data.surface,data.wavelength_nm,p.field_deg,p.ray,p.xy_mm?.[0],p.xy_mm?.[1],p.reason])))));
    const losses=data.fields.flatMap(f=>(f.losses??[]).map(p=>[data.wavelength_nm,f.field_deg,
      p.surface==="image"?"像面":p.surface,p.reason,p.count]));
    if(losses.length)opticalTable(panel,"逐面首次失效统计",["波长 nm","半视场 °","面","原因","光线数"],losses);
  }
}

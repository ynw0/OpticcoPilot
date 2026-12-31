"use strict";

// Zemax 风格等宽文本报告生成器：只读当前计算结果，不重新追迹或修改处方。
function textDisplayWidth(str) {
  let w = 0;
  for (const ch of String(str ?? "")) {
    w += ch.codePointAt(0) > 0x7f ? 2 : 1;
  }
  return w;
}
function textPadLeft(val, width) {
  const s = String(val ?? "");
  return " ".repeat(Math.max(0, width - textDisplayWidth(s))) + s;
}
function textPadRight(val, width) {
  const s = String(val ?? "");
  return s + " ".repeat(Math.max(0, width - textDisplayWidth(s)));
}
function textNum(val, digits = 6) {
  return Number.isFinite(val) ? val.toFixed(digits) : "—";
}
function textWave(val) {
  return Number.isFinite(val) ? String(Number(val.toPrecision(12))) : "—";
}
function textTable(headers, rows, alignRight = null) {
  const widths = headers.map((h, i) => {
    let w = textDisplayWidth(h);
    for (const row of rows) w = Math.max(w, textDisplayWidth(row[i] ?? ""));
    return w;
  });
  const pad = (v, i) => (alignRight ? alignRight[i] : i > 0)
    ? textPadLeft(v, widths[i])
    : textPadRight(v, widths[i]);
  const lines = [
    headers.map((h, i) => pad(h, i)).join("   "),
    widths.map(w => "-".repeat(Math.max(2, w))).join("   "),
  ];
  for (const row of rows) lines.push(row.map((v, i) => pad(v ?? "—", i)).join("   "));
  return lines.join("\n");
}
function textPolLabel(code) {
  return ({ ignore: "忽略偏振", unpolarized: "无偏振", x: "X 线偏振", y: "Y 线偏振",L45:"L+45",custom:"自定义 Jones" })[code] ?? (code || "—");
}
function textAimLabel(code) {
  return ({ paraxial: "近轴瞄准", iterative: "实光线迭代", robust: "稳健瞄准" })[code] ?? (code || "—");
}
function textDate(iso) {
  const d = iso ? new Date(iso) : new Date();
  if (Number.isNaN(d.getTime())) return new Date().toISOString().slice(0, 10);
  return d.toISOString().slice(0, 10);
}

function focusOptimaRows(data){
  const labels={rms_um:"RMS 最小",T:"T 最大",S:"S 最大"};
  return Object.entries(data.sampled_optima??{}).map(([k,r])=>[
    labels[k],textNum(r.dz_mm,5),textNum(r.rms_um,5),textNum(r.T),textNum(r.S)
  ]);
}
function formatAnalyzeText(entry, options = {}) {
  const res = entry.result ?? {};
  const linesData = res.lines ?? [];
  const lensData = entry.lens ?? {};
  const lineIdx = Math.max(0, Math.min(linesData.length - 1, options.line ?? entry.display_line ?? 0));
  const display=entry.analysis_window?.display;
  const L = selectMtfFields(linesData[lineIdx],display);
  if (!L) return "无有效追迹结果。";
  const poly = selectMtfFields(res.polychromatic_mtf,display);
  const hasPoly = Boolean(poly?.fields?.length);
  const mode = hasPoly && options.mtfMode !== "mono" ? "poly" : "mono";
  const mtfFields = mode === "poly" ? poly.fields : L.fields;
  const hasMtf = Boolean(mtfFields?.[0]?.mtf);
  const rings = res.rings ?? entry.args?.rings ?? "—";
  const pGrid = (mode === "poly" ? poly.pupil_grid : L.pupil_grid) ?? entry.args?.grid ?? "—";
  const fGrid = (mode === "poly" ? poly.fft_grid : L.fft_grid) ?? (Number.isFinite(pGrid) ? pGrid * 2 : "—");
  const out = [];

  if (options.view === "energy") {
    out.push("几何包围能量");
  } else if (!hasMtf) {
    out.push("几何追迹与像质汇总");
  } else {
    out.push(mode === "poly" ? "复色光衍射 MTF" : "单色光衍射 MTF");
  }
  out.push("");
  out.push(`镜头 : ${lensData.name || "未命名"}`);
  out.push(`日期 : ${textDate(entry.analysis_window?.created)}`);
  if (mode === "poly" && poly) {
    out.push("几何与近轴数据取自 "+textWave(L.wavelength_nm)+" nm，仅 MTF 和 OTF 为复色。");
    const wsUm = poly.wavelengths_nm.map(w => w / 1000);
    const wMin = Math.min(...wsUm).toFixed(4), wMax = Math.max(...wsUm).toFixed(4);
    out.push(`波长 : ${wMin} 到 ${wMax} μm (${poly.wavelengths_nm.map(textWave).join(" / ")} nm，权重 ${poly.wavelength_weights.join(" / ")})`);
  } else {
    out.push(`波长 : ${(L.wavelength_nm / 1000).toFixed(4)} μm (${textWave(L.wavelength_nm)} nm)`);
  }
  out.push(`采样 : 几何追迹 ${rings} 环` + (hasMtf ? `，瞳面 ${pGrid}×${pGrid}，FFT ${fGrid}×${fGrid}` : ""));
  if (L.fields?.[0]?.cone_sampling) out.push("物方光锥   "+coneSamplingLabel(L.fields[0].cone_sampling)+"   立体角加权");
  out.push(`偏振 : ${textPolLabel(res.polarization ?? poly?.polarization ?? lensData.polarization)}   光线瞄准 : ${textAimLabel(res.aiming ?? poly?.aiming ?? lensData.aiming)}`);
  out.push("面   : 像面");
  if (L.coaxial !== false && Number.isFinite(L.efl_mm)) {
    out.push(`近轴 : EFL = ${textNum(L.efl_mm, 6)} mm   BFL = ${textNum(L.bfl_mm, 6)} mm   EPD = ${textNum(L.epd_mm, 6)} mm`);
  } else if (Number.isFinite(L.epd_mm)) {
    out.push(`EPD = ${textNum(L.epd_mm, 6)} mm　${L.paraxial_note??""}`);
  }
  for(const [axis,p] of Object.entries(L.paraxial_axes??{})){
    out.push(axis.toUpperCase()+" 方向 · EFL "+(p.efl_mm==null?"无焦":textNum(p.efl_mm,6)+" mm")+
      "   BFL "+textNum(p.bfl_mm,6)+" mm   当前物距近轴像距 "+textNum(p.image_distance_mm,6)+" mm",
      "ABCD (mm)   "+p.abcd.flat().map(v=>v.toPrecision(10)).join("   "));
    if(p.epd_mm!=null)out.push("EPD "+textNum(p.epd_mm)+" mm   EPL "+textNum(p.epl_mm)+" mm   像方 F/# "+
      textNum(p.image_fno)+"   近轴工作 F/# "+textNum(p.paraxial_working_fno));
  }
  if (hasMtf) {
    out.push("MTF 读数频率 "+textWave(mtfFields[0].mtf.T.at_lp_mm)+" lp/mm");
  }

  out.push("");
  const summaryRows = L.fields.map((f, j) => {
    const mf = mtfFields[j];
    const row = [
      opticalFieldLabel(f),
      `${f.arrived}/${f.launched}`,
      `${textNum(f.mean_intensity * 100, 2)}%`,
      textNum(f.rms_um, 4),
      textNum(f.ee80_um, 4),
      textNum(f.distortion_pct, 4),
    ];
    if (hasMtf) row.push(textNum(mf?.mtf?.T?.value, 6), textNum(mf?.mtf?.S?.value, 6));
    if (Number.isFinite(f.rms_x_um)) row.push(textNum(f.rms_x_um,4),textNum(f.rms_y_um,4));
    return row;
  });
  const summaryHeaders = ["视场", "通过/发射", "相对通量", "RMS μm", "R80 μm", "畸变 %"];
  if (hasMtf) summaryHeaders.push(mode === "poly" ? "复色MTF T" : "MTF T", mode === "poly" ? "复色MTF S" : "MTF S");
  if (Number.isFinite(L.fields[0]?.rms_x_um)) summaryHeaders.push("RMS X μm","RMS Y μm");
  out.push(textTable(summaryHeaders, summaryRows, summaryHeaders.map((_, i) => i > 0)));

  if (options.view === "energy") {
    const field = options.field ?? L.fields[0]?.field_deg;
    const target = L.fields.find(f => f.field_deg === field) ?? L.fields[0];
    if (target?.energy?.radius_um?.length) {
      out.push("", `视场: ${Number(target.field_deg).toFixed(2)} (度)  包围能量采样 (${target.energy.radius_um.length} 点)`);
      const step = Math.max(1, Math.floor(target.energy.radius_um.length / 100));
      const erows = [];
      for (let i = 0; i < target.energy.radius_um.length; i += step) {
        erows.push([textNum(target.energy.radius_um[i], 4), textNum(target.energy.fraction[i] * 100, 3)]);
      }
      out.push(textTable(["半径 μm", "累积能量 %"], erows, [true, true]));
    }
    return out.join("\n");
  }

  if (hasMtf && options.plot !== "spots") {
    if(mtfFields.some(f=>f.mtf?.T?.otf_real!=null)){
      out.push("", "复 OTF · "+(mode==="poly"?"以 "+textWave(poly.wavelengths_nm[0])+" nm 主光线为原点":"单色 PSF 坐标"),
        textTable(["视场","方向","频率 lp/mm","实部","虚部","相位 °"],
          mtfFields.flatMap(f=>["T","S"].flatMap(axis=>{
            const c=f.mtf?.[axis];
            return [...(c.adjacent_otf??[]),c].sort((a,b)=>a.at_lp_mm-b.at_lp_mm).map(p=>[
              opticalFieldLabel(f),axis,textWave(p.at_lp_mm),textNum(p.otf_real,8),
              textNum(p.otf_imag,8),textNum(p.phase_deg,4)]);
          }))));
    }
    for (const mf of mtfFields) {
      out.push("", "视场 "+opticalFieldLabel(mf));
      if (mf.error) {
        out.push(`  错误: ${mf.error}`);
        continue;
      }
      const cT = mf.mtf?.T, cS = mf.mtf?.S;
      if(cT?.range_lp_mm){
        out.push("有效截止频率 lp/mm   Y (T) "+textNum(cT.range_lp_mm[1],2)+"   X (S) "+textNum(cS?.range_lp_mm?.[1],2));
      }
      const t=cT?.frequency??[], s=cS?.frequency??[];
      if(!t.length&&!s.length){
        out.push((cT?.at_lp_mm??"—")+" lp/mm   Y (T) "+textNum(cT?.value)+"   X (S) "+textNum(cS?.value));
        continue;
      }
      // 两轴的频率网格可能不同，按各自的原始采样点列出。
      out.push(textTable(["Y 频率 lp/mm","MTF T","X 频率 lp/mm","MTF S"],
        Array.from({length:Math.max(t.length,s.length)},(_,i)=>[
          textNum(t[i]),textNum(cT?.modulation?.[i]),textNum(s[i]),textNum(cS?.modulation?.[i])
        ])));
    }
  }
  return out.join("\n");
}

function formatStandardSpotText(entry) {
  const d = entry.result ?? {};
  const waves = d.wavelengths_nm ?? (d.wavelength_nm != null ? [d.wavelength_nm] : []);
  const out = [
    "标准点列图",
    "",
    `镜头 : ${entry.lens?.name || "未命名"}`,
    `引擎 : ${d.engine || "Optiland"}`,
    spotPupilLabel(d),
    `波长 : ${waves.map(textWave).join(" / ")} nm`,
    `参考 : ${d.reference === "chief_ray" ? "主光线 " + textWave(d.reference_nm ?? d.wavelength_nm) + " nm" : "加权质心"}`,
    `采样 : ${d.distribution || "—"} (${d.sampling ?? "—"})，每视场发射 ${d.launched_per_field ?? "—"} 条`,
    ...(d.cone_sampling?["物方光锥   "+coneSamplingLabel(d.cone_sampling)+"   立体角加权"]:[]),
    "",
    textTable(
      ["视场", "综合RMS μm", "GEO μm", "到达/发射", "参考X mm", "参考Y mm", "备注"],
      (d.fields ?? []).map(f => [
        opticalFieldLabel(f), textNum(f.rms_um, 6), textNum(f.geo_um, 6),
        `${f.arrived}/${f.launched}`, textNum(f.center_mm?.[0], 6), textNum(f.center_mm?.[1], 6), f.error ?? "",
      ]),
      [true, true, true, true, true, true, false],
    ),
    "",
    "逐波长指标：",
    textTable(
      ["视场", "波长 nm", "权重", "逐色质心 RMS μm", "所选参考 RMS μm", "GEO μm", "到达/发射"],
      (d.fields ?? []).flatMap(f => (f.wavelengths ?? []).map(w => [
        opticalFieldLabel(f), textNum(w.wavelength_nm, 3), textNum(w.weight ?? 1, 3),
        textNum(w.centroid_rms_um, 6), textNum(w.rms_um, 6), textNum(w.geo_um, 6), `${w.arrived}/${w.launched}`,
      ])),
      [true, true, true, true, true, true, true],
    ),
  ];
  return out.join("\n");
}

function formatSingleRayText(entry) {
  const d = entry.result ?? {};
  const origin = d.opl_reference === "object_point" ? "物点" : "过全局原点垂直入射波前";
  const out = [
    "逐面实光线追迹数据",
    "",
    `镜头 : ${entry.lens?.name || "未命名"}`,
    `波长 : ${textWave(d.wavelength_nm)} nm   视场 : ${opticalFieldLabel(d)}   光瞳 : (${d.px}, ${d.py})`,
    `光程基准 : ${origin}`,
    "",
    textTable(
      ["面", "局部X mm", "局部Y mm", "局部Z mm", "全局X mm", "全局Y mm", "全局Z mm", "入射角°", "面前n", "面后n", "分段OPL", "累计OPL", "状态"],
      (d.path ?? []).map(v => [
        v.surface === "image" ? "像面" : String(v.surface),
        textNum(v.local_xyz_mm?.[0], 5), textNum(v.local_xyz_mm?.[1], 5), textNum(v.local_xyz_mm?.[2], 5),
        textNum(v.xyz_mm?.[0], 5), textNum(v.xyz_mm?.[1], 5), textNum(v.xyz_mm?.[2], 5),
        textNum(v.incidence_deg, 4), textNum(v.index_before, 6), textNum(v.index_after, 6),
        textNum(v.segment_opl_mm, 6), textNum(v.opl_mm, 6), v.passed ? "通过" : v.error??"中止",
      ]),
      Array(13).fill(true).map((v, i) => i !== 0 && i !== 12),
    ),
  ];
  return out.join("\n");
}

function formatPolarizationRayText(entry){
  const d=entry.result,s=d.summary;
  const lines=["逐面偏振追迹 · "+entry.lens.name,rayConditions(d),"",
    textTable(["面","膜系","入射角 °","Ts","Tp","延迟 °","S0","S1","S2","S3","DOP","累计透射率"],
      d.path.map(v=>[v.surface==="image"?"像面":v.surface,v.coating,textNum(v.incidence_deg,4),
        textNum(v.Ts),textNum(v.Tp),textNum(v.retardance_deg,4),
        ...[0,1,2,3].map(i=>textNum(v.stokes?.[i])),textNum(v.dop),v.passed?textNum(v.transmittance):v.error??"中止"]))];
  if(s){
    lines.push("","无偏振透射率 "+textNum(s.unpolarized_transmittance)+"   总二向衰减 "+textNum(s.total_diattenuation)+
      "   总相位延迟 "+textNum(s.total_retardance_deg)+"°","","累计 Mueller 矩阵",
      ...s.mueller_4x4.map(row=>row.map(v=>textPadLeft(textNum(v,8),12)).join("  ")));
  }
  return lines.join("\n");
}

function formatAberrationsText(entry, view) {
  const d = entry.result ?? {};
  const out = [
    view === "fans" ? "光线像差扇形图" : view === "field" ? "场曲与畸变" : "纵向像差",
    "",
    `镜头 : ${entry.lens?.name || "未命名"}`,
    `波长 : ${textWave(d.wavelength_nm)} nm`,
    "",
  ];
  if (view === "field") {
    const c = d.curvature ?? {};
    out.push("场曲 (mm)：");
    out.push(textTable(
      ["半视场 °", "子午焦移 mm", "弧矢焦移 mm"],
      (c.field_deg ?? []).map((a, i) => [textNum(a, 3), textNum(c.tangential_mm?.[i], 6), textNum(c.sagittal_mm?.[i], 6)]),
      [true, true, true],
    ));
    if (d.distortion?.length) {
      out.push("", `畸变 (${d.projection || "f-tan"})：`);
      out.push(textTable(
        ["半视场 °", "主光线像高 mm", "参考像高 mm", "畸变 %"],
        d.distortion.map(v => [textNum(v.field_deg, 3), textNum(v.chief_mm, 6), textNum(v.ideal_mm, 6), textNum(v.percent, 6)]),
        [true, true, true, true],
      ));
    }
  } else if (view === "longitudinal") {
    out.push(textTable(
      ["归一化瞳带", "纵向球差 mm"],
      (d.zones ?? []).map((z, i) => [textNum(z, 5), textNum(d.longitudinal_mm?.[i], 6)]),
      [true, true],
    ));
  } else {
    for (const fan of d.fans ?? []) {
      out.push(`视场: ${Number(fan.field_deg).toFixed(2)} (度)`);
      out.push(textTable(
        ["归一化瞳坐标", "子午 ΔY μm", "弧矢 ΔX μm"],
        (d.pupil ?? []).map((p, i) => [textNum(p, 5), textNum(fan.tangential_um?.[i], 5), textNum(fan.sagittal_um?.[i], 5)]),
        [true, true, true],
      ));
      out.push("");
    }
  }
  return out.join("\n");
}

function formatGenericText(obj, indent = 0) {
  const pad = "  ".repeat(indent);
  if (obj == null) return pad + "—";
  if (typeof obj === "number") return pad + (Number.isInteger(obj) ? String(obj) : String(Number(obj.toPrecision(8))));
  if (typeof obj !== "object") return pad + String(obj);
  if (Array.isArray(obj)) {
    if (!obj.length) return pad + "（空）";
    if (obj.every(v => v == null || typeof v !== "object")) {
      return pad + obj.map(v => typeof v === "number" && !Number.isInteger(v) ? Number(v.toPrecision(7)) : String(v ?? "—")).join(", ");
    }
    if (obj.every(v => v && typeof v === "object" && !Array.isArray(v))) {
      const cols = [...new Set(obj.flatMap(Object.keys))].filter(k =>
        obj.every(r => r[k] == null || typeof r[k] !== "object")
      );
      if (cols.length) {
        return textTable(cols, obj.map(r => cols.map(k => {
          const val = r[k];
          return typeof val === "number" && !Number.isInteger(val) ? textNum(val, 6) : String(val ?? "—");
        })));
      }
    }
    if (obj.length > 25) {
      return pad + `（数组，共 ${obj.length} 项；前 10 项）\n` + obj.slice(0, 10).map((v, i) => `${pad}[${i}] ${formatGenericText(v, 0)}`).join("\n");
    }
    return obj.map((v, i) => `${pad}[${i}] ${formatGenericText(v, 0)}`).join("\n");
  }
  const lines = [];
  for (const [k, v] of Object.entries(obj)) {
    if (v != null && typeof v === "object" && !Array.isArray(v)) {
      lines.push(`${pad}${k}:`);
      lines.push(formatGenericText(v, indent + 1));
    } else if (Array.isArray(v) && v.some(x => x != null && typeof x === "object")) {
      lines.push(`${pad}${k} (${v.length} 项):`);
      lines.push(formatGenericText(v, indent + 1));
    } else {
      lines.push(`${pad}${k} : ${formatGenericText(v, 0)}`);
    }
  }
  return lines.join("\n");
}

function formatAnalysisText(entry, options = {}) {
  const comp=entry?.result?.engine_comparison;
  if(!comp)return formatOptilandText(entry,options);
  const lines=["Zemax · "+(comp.opticstudio??"OpticStudio")+" · "+(entry.lens?.name??"")];
  if(comp.message)lines.push(comp.message);
  if(comp.readback_note)lines.push(comp.readback_note);
  if(comp.mtf_comparison){
    const table=fftComparisonTable(comp);
    lines.push(...table.notes);
    if(table.rows.length)lines.push(textTable(table.headers,table.rows));
  }
  if(comp.single_ray||comp.polarization_ray)lines.push(...zemaxRayLines(comp.single_ray??comp.polarization_ray));
  if(comp.rows?.length)lines.push(textTable(["视场","波长 nm","通过","发射","RMS μm","GEO μm","ΔRMS μm"],
    comp.rows.map((r,i)=>[opticalFieldLabel(r),textWave(r.wavelength_nm),r.arrived,r.launched,textNum(r.rms_um),
      textNum(r.geo_um),comp.comparison_rows?.[i]?.reason??textNum(comp.comparison_rows?.[i]?.delta_rms_um)])));
  const tables=zemaxTables(comp);
  if(comp.native_analysis?.huygens_mtf)lines.push(zemaxHuygensConditions(comp));
  else if(zemaxFieldLabel(comp))lines.push("视场 "+zemaxFieldLabel(comp));
  if(comp.native_analysis&&["wavefront","zernike"].includes(comp.tool)){
    lines.push("波长 "+textWave(comp.wavelength_nm)+" nm · 瞳面采样 "+comp.options.grid+" × "+comp.options.grid);
    const scan=comp.native_analysis.zernike_vs_field;
    if(scan)lines.push("场密度 "+scan.settings.field_density+(comp.args.basis==="annular"?" · ε "+comp.args.obscuration:""));
    for(const r of comp.native_analysis.zernike_fields?.data??[])if(r.error)lines.push(opticalFieldLabel(r)+" · "+r.error);
  }
  for(const {title,labels,x,values,grid,axis} of tables){
    lines.push("",title,textTable([axis??(grid?"Y / X":comp.native_analysis?.huygens_mtf?"频率 lp/mm":"坐标"),...labels],
      values.map((row,i)=>[x[i],...row.map(v=>v==null?"—":v.toPrecision(8))])));
  }
  if(!tables.length&&comp.native_analysis)lines.push(formatGenericText(comp.native_analysis));
  if(entry.result.source!=="zemax")lines.push("","Optiland 原生引擎",formatOptilandText({...entry,
    result:{...entry.result,engine_comparison:undefined}},options));
  return lines.join("\n");
}
function formatOptilandText(entry, options = {}) {
  if (!entry || !entry.result) return "尚无计算结果，请先点击更新计算。";
  const name = entry.name, view = options.view;
  if (name === "analyze" || view === "quality" || view === "energy") {
    return formatAnalyzeText(entry, options);
  }
  if (name === "standard_spot" || view === "standard_spot") return formatStandardSpotText(entry);
  if (name === "single_ray" || view === "ray") return formatSingleRayText(entry);
  if (name === "polarization_ray" || view === "polarization_ray") return formatPolarizationRayText(entry);
  if (name === "aberrations" || ["fans", "field", "longitudinal"].includes(view)) return formatAberrationsText(entry, view);
  if (name === "through_focus" || view === "through_focus") {
    const d = entry.result;
    return [
      "离焦 MTF 与 RMS",
      "",
      `镜头 : ${entry.lens?.name || "未命名"}`,
      `波长 : ${textWave(d.wavelength_nm)} nm   视场 : ${opticalFieldLabel(d)}   频率 : ${d.frequency} lp/mm`,
      "",
      ...(d.fft_grid?["几何追迹 "+d.rings+" 环，瞳面网格 "+d.pupil_grid+"，FFT "+d.fft_grid]:[]),
      ...(focusOptimaRows(d).length?[textTable(["采样极值","离焦 mm","RMS μm","MTF T","MTF S"],focusOptimaRows(d)),""]:[]),
      textTable(
        ["离焦 mm", "总长 mm", "通过/发射", "RMS μm", "MTF T", "MTF S", "备注"],
        (d.samples ?? []).map(s => [
          textNum(s.dz_mm, 5), textNum(s.ttl_mm, 6), `${s.arrived ?? "—"}/${s.launched ?? "—"}`,
          textNum(s.rms_um, 4), textNum(s.T, 6), textNum(s.S, 6), s.error ?? "",
        ]),
        [true, true, true, true, true, true, false],
      ),
    ].join("\n");
  }
  if (name === "footprint" || view === "footprint") {
    const d = entry.result;
    const losses=d.fields.flatMap(f=>(f.losses??[]).map(v=>[textNum(f.field_deg,3),
      v.surface==="image"?"像面":v.surface,v.reason,v.count]));
    return [
      `镜面足迹 · 第 ${d.surface} 面`,
      "",
      `镜头 : ${entry.lens?.name || "未命名"}`,
      `波长 : ${textWave(d.wavelength_nm)} nm   净半口径 : ${textNum(d.clear_mm, 4)} mm`,
      "",
      textTable(
        ["半视场 °", "通过/发射", "最大半径 mm", "外圆余量 mm", "备注"],
        (d.fields ?? []).map(f => [
          textNum(f.field_deg, 2), `${f.passed}/${f.launched}`, textNum(f.radius_mm, 5), textNum(f.margin_mm, 5), f.error ?? "",
        ]),
        [true, true, true, true, false],
      ),
      ...(losses.length?["","全系统逐面首次失效",textTable(["视场 °","面","原因","光线数"],losses)]:[]),
    ].join("\n");
  }
  if (name === "zernike" || view === "zernike") {
    const d=entry.result,axis=zernikeAxis(d.scan);
    const out=["Zernike · "+d.convention+" · "+textWave(d.wavelength_nm)+" nm · "+(entry.lens?.name??""),
      [d.terms+" 项",d.normalization,d.basis==="annular"?"ε "+d.obscuration:null,
        d.sampling==="gaussian_quad"?"高斯求积":"六角环",d.rings+" 环",
        d.cone_sampling?coneSamplingLabel(d.cone_sampling)+" · "+d.half_angle_deg+"° · 立体角加权":null,
        d.remove_tilt?"已去倾斜和活塞":"保留倾斜和活塞",
        d.field_sampling].filter(Boolean).join(" · ")];
    for(const r of d.fields??[d]){
      out.push("",(axis?d.scan+" 物方幅值 ":"")+opticalFieldLabel(r)+" · Hx "+textNum(r.hx)+" · Hy "+textNum(r.hy));
      if(r.error){out.push(r.error);continue;}
      out.push("通光 "+r.arrived+"/"+r.launched+" · OPD RMS "+textNum(r.rms_waves)+" λ · 残差 RMS "+
        textNum(r.residual_waves)+" λ · 条件数 "+textNum(r.condition,3),
        textTable(["j","n","m","系数 λ","系数 nm"],r.coefficients.map(t=>
          [t.j,t.n,t.m,textNum(t.waves,9),textNum(t.nm??t.waves*d.wavelength_nm,6)])));
    }
    return out.join("\n");
  }
  if (name === "wavefront" || view === "opd") {
    const d = entry.result;
    const out = [
      "波前光程差 (OPD)",
      "",
      `镜头 : ${entry.lens?.name || "未命名"}`,
      `波长 : ${textWave(d.wavelength_nm)} nm   视场 : ${opticalFieldLabel(d)}   去倾斜/活塞 : ${d.remove_tilt ? "是" : "否"}`,
      `RMS : ${textNum(d.rms_waves, 6)} λ   PV : ${textNum(d.pv_waves, 6)} λ   通光 : ${d.arrived}/${d.launched}`,
    ];
    if(d.reference_radius_mm!=null)out.push("主光线参考球 · "+(d.pupil_reference==="YZ"?"YZ 出瞳 · ":"")+
      "采样半径 "+textNum(d.reference_radius_mm)+" mm");
    if(d.hx!=null)out.push("Hx "+textNum(d.hx)+" · Hy "+textNum(d.hy));
    if(d.cone_sampling)out.push("半锥角 "+d.half_angle_deg+"° · "+coneSamplingLabel(d.cone_sampling)+
      " · RMS 按立体角加权 · 通光占比 "+textNum(d.passed_weight,6)+" · 通量 "+textNum(d.flux,6));
    for (const [label, part] of opdAxes(d)) {
      if (!part?.pupil?.length) continue;
      out.push("", `${label} (到达/发射 ${part.arrived}/${part.launched}):`);
      out.push(textTable(
        ["归一化瞳坐标", ...(part.angle_deg?["发射角 °"]:[]), "OPD λ"],
        part.pupil.map((p, i) => [textNum(p, 5), ...(part.angle_deg?[textNum(part.angle_deg[i],6)]:[]), textNum(part.opd_waves?.[i], 6)]),
        part.angle_deg?[true,true,true]:[true,true],
      ));
    }
    return out.join("\n");
  }
  if (name === "spot_matrix" || view === "spot_matrix") {
    const d = entry.result;
    return [
      "全视场、多波长点列图矩阵",
      "",
      `镜头 : ${entry.lens?.name || "未命名"}   参考 : ${d.reference}   环数 : ${d.rings}`,
      ...(d.cone_sampling?["物方光锥   "+coneSamplingLabel(d.cone_sampling)+"   立体角加权"]:[]),
      "",
      textTable(
        ["结构", "离焦 mm", "波长 nm", "视场 °", "质心RMS μm", "参考RMS μm", "ΔY μm", "到达/发射", "说明"],
        (d.lines ?? []).flatMap(l => (l.fields ?? []).map(f => [
          l.configuration ?? "基准", textNum(l.dz_mm, 4), textNum(l.wavelength_nm, 2), textNum(f.field_deg, 2),
          textNum(f.rms_um, 4), textNum(f.reference_rms_um, 4), textNum(f.centroid_offset_um?.[1], 4),
          `${f.arrived ?? "—"}/${f.launched ?? "—"}`, f.error ?? "",
        ])),
        [false, true, true, true, true, true, true, true, false],
      ),
    ].join("\n");
  }
  if (name === "diffraction" || view === "psf") {
    const d = entry.result;
    return [
      "FFT PSF",
      "",
      `镜头 : ${entry.lens?.name || "未命名"}`,
      `波长 : ${textWave(d.wavelength_nm)} nm   视场 : ${opticalFieldLabel(d)}`,
      `采样 : 瞳面 ${d.pupil_grid}×${d.pupil_grid}，FFT ${d.fft_grid}×${d.fft_grid}`,
      `通光 : ${d.pupil_arrived}/${d.pupil_launched}`,
      `Strehl 比 : ${textNum(d.strehl, 6)}`,
      `像素间距 : ${d.pixel_um?.map(v => textNum(v, 5)).join(" × ")} μm`,
      `阵列尺寸 : ${d.shape?.join(" × ")}`,
    ].join("\n");
  }
  if (entry.result.kind === "working_fno") {
    return ["入瞳与工作 F/#   "+(entry.lens?.name || "未命名"),entry.result.note,
      ...workingFnoTables(entry.result).map(([title,header,rows])=>
        title+"\n"+textTable(header,rows.map(row=>row.map(v=>typeof v==="string"?v:textNum(v,8)))))]
      .join("\n\n");
  }
  if (entry.result.kind === "object_cone") {
    const d = entry.result;
    const vector = values => values.map(v => textNum(v, 8)).join("  ");
    return [
      "物方光锥   "+(entry.lens?.name || "未命名"),
      textWave(d.wavelength_nm)+" nm   视场 "+opticalFieldLabel(d)+"   半锥角 "+d.half_angle_deg+"°   "+coneSamplingLabel(d.cone_sampling),
      "物点 mm   "+vector(d.origin_mm),
      "主光线    "+vector(d.axis)+"   "+textAimLabel(d.aiming),
      "立体角 "+d.solid_angle_sr.toPrecision(9)+" sr   到达 "+d.arrived+"/"+d.launched+
        "   通过立体角 "+textNum(100*d.passed_weight)+"%   相对通量 "+textNum(100*d.flux)+"%",
      d.centroid_mm ? "像面质心 mm   "+vector(d.centroid_mm)+"   RMS "+textNum(d.rms_um)+" μm" : d.missing_reason,
      "",
      textTable(["环","发射角 °","立体角 sr","权重","到达/发射","透射率 %"],
        d.bands.map(b=>[b.ring,textNum(b.angle_deg),b.solid_angle_sr.toPrecision(9),
          b.weight.toPrecision(9),b.arrived+"/"+b.launched,textNum(100*b.transmission)])),
      "",
      d.note,
    ].join("\n");
  }
  if(name==="engineering"&&entry.result.kind==="huygens_mtf"){
    const d=entry.result;
    const lines=["惠更斯 MTF · "+entry.lens.name,
      d.wavelengths_nm.map(textWave).join(" / ")+" nm · "+textPolLabel(d.polarization)+" · 通量采样 "+d.rings+" 环",
      "瞳面 "+d.pupil_grid+" × "+d.pupil_grid+" · 像面 "+d.image_grid+" × "+d.image_grid,d.note];
    for(const row of d.samples){
      lines.push("","视场 "+opticalFieldLabel(row));
      if(row.error){lines.push(row.error);continue;}
      if(row.sources.some(s=>s.cutoff_x_lp_mm!=null))
        lines.push(textTable(["波长 nm","采样半径 mm","X 带宽 lp/mm","Y 带宽 lp/mm","最大相邻 OPD 差 λ"],row.sources.map(s=>[
          s.wavelength_nm,textNum(s.reference_radius_mm),textNum(s.cutoff_x_lp_mm),textNum(s.cutoff_y_lp_mm),textNum(s.max_step_waves)])));
      if(row.sources.some(s=>s.cone_sampling))
        lines.push(textTable(["波长 nm","光锥采样","半锥角 °","通光立体角占比","参考球面积估计 mm²"],row.sources.map(s=>[
          s.wavelength_nm,coneSamplingLabel(s.cone_sampling),textNum(s.half_angle_deg),textNum(s.passed_weight),textNum(s.reference_area_mm2)])));
      lines.push("共同采样上限 "+textNum(row.nyquist_lp_mm)+" lp/mm"+(row.undersampled?" · 存在混叠风险":""),
        textTable(["波长 nm","像面间距 μm","归一权重","异常原因"],row.sources.map(s=>[
          textWave(s.wavelength_nm),textNum(s.pixel_x_um),textNum(s.normalized_weight),s.error??""])),
        textTable(["频率 lp/mm","像面 Y (T)","像面 X (S)"],d.frequencies_lp_mm.map((f,i)=>[
          Number(f.toPrecision(9)),textNum(row.mtf.T[i],8),textNum(row.mtf.S[i],8)])));
    }
    return lines.join("\n");
  }
  if(name==="engineering"&&entry.result.columns&&entry.result.rows){
    const d=entry.result;
    return [options.title,entry.lens?.name,d.field_number?opticalFieldLabel(d):"",d.note,textTable(d.columns,d.rows.map(row=>
      row.map(v=>Number.isFinite(v)?Number(v.toPrecision(9)):v??"—")))].filter(Boolean).join("\n");
  }
  if (name === "engineering" && entry.result?.kind === "seidel") {
    const d = entry.result;
    return [
      "逐面赛德尔三级像差系数",
      "",
      `镜头 : ${entry.lens?.name || "未命名"}   波长 : ${textWave(d.wavelength_nm)} nm   参考场 : ${d.field_deg}°`,
      "",
      textTable(
        ["面", "S1", "S2", "S3", "S4", "S5"],
        (d.surfaces ?? []).map(r => [String(r.surface), textNum(r.S1, 6), textNum(r.S2, 6), textNum(r.S3, 6), textNum(r.S4, 6), textNum(r.S5, 6)]),
        [false, true, true, true, true, true],
      ),
    ].join("\n");
  }
  const header = [
    `分析报告 · ${options.title || name || "结果"}`,
    `镜头 : ${entry.lens?.name || "未命名"}`,
    `日期 : ${textDate(entry.analysis_window?.created)}`,
    "",
  ];
  return header.join("\n") + formatGenericText(entry.result);
}

function copyPlainTextReport(text) {
  if (navigator.clipboard?.writeText) {
    return navigator.clipboard.writeText(text).then(() => status("已复制文本报告。"));
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  document.body.append(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
  status("已复制文本报告。");
}

function exportPlainTextReport(text, name) {
  const filename = String(name || "分析报告").replace(/[\\/:*?"<>|]/g, "_") + ".txt";
  saveBlob(new Blob(["\uFEFF" + text.replace(/\n/g, "\r\n")], { type: "text/plain;charset=utf-8" }), filename);
}

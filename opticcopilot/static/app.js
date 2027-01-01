"use strict";
const $ = (id) => document.getElementById(id),
  colors = ["#116cb5", "#00866f", "#d26b1d", "#7451ac", "#bc376b", "#957016", "#4459aa"];
const palette = (i) => colors[i % colors.length],
  fmt = (n, d = 3) => (n == null ? "—" : n.toFixed(d));
let lens,
  lines = [],
  polyMtf = null,
  selected = 0,
  candidate,
  record,
  previous = [],
  future = [],
  busy = false;
buildRibbon();
const list = (s) => s.split(/[,，]/).map((x) => (x.trim() ? Number(x) : NaN));
function status(s, error = false) {
  $("activity").textContent = s;
  $("activity").title = s;
  if(error&&staleLiveAnalysis&&!$("analysis").hidden) showStaleAnalysis("操作失败："+s);
  else if (error && !$("analysis").hidden && !activeAnalysis && $("view").value !== "study") {
    $("standard").hidden = true;
    $("diagnostic").hidden = false;
    $("diagnostic").textContent = s;
    $("analysisValidity").textContent="未得到有效结果";
  }
  $("activity").classList.toggle("error", error);
  $("status").textContent = s;
  document.body.classList.toggle("failed",error);
  $("status").className = error ? "error" : "";
}
function exportValue(key,value) {
  if(key!=="job_owner"||!value?.task_id)return value;
  const {task_id,...owner}=value;
  return owner;
}
function download(obj, name) {
  saveBlob(
    new Blob([JSON.stringify(obj, exportValue, 2)], { type: "application/json" }),
    name + ".json",
  );
}
function saveTableCsv(name, header, rows) {
  const quote = value => {
    const text=String(value??"");
    const prefix=typeof value==="string" && /^[=+@-]/.test(text) ? "'" : "";
    return '"'+prefix+text.replaceAll('"','""')+'"';
  };
  const lines=[header.map(quote).join(",")];
  for (const row of rows) lines.push(row.map(quote).join(","));
  saveBlob(new Blob(["\uFEFF"+lines.join("\r\n")],{type:"text/csv;charset=utf-8"}),name+".csv");
}
function saveBlob(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
async function request(path, body, extraHeaders={}) {
  const upload = body instanceof File;
  const res = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: {
            ...extraHeaders,
            ...((["jobs/agent","jobs/requirements","requirements/extract","agent/memory"].includes(path) || /^checkpoints\/[\w-]+\/resume$/.test(path)) && modelKey && preferences.endpoint ? {"X-Model-Key":modelKey} : {}),
            ...((path==="jobs/agent" || /^checkpoints\/[\w-]+\/resume$/.test(path)) && typeof subagentKey==="string" && subagentKey && preferences.subagent_endpoint ? {"X-Subagent-Key":subagentKey} : {}),
            "Content-Type": upload
              ? "application/octet-stream"
              : "application/json",
          },
          body: upload ? body : JSON.stringify(body),
        }
      : {},
  );
  const text = await res.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw Error("计算失败，请检查服务端日志。");
  }
  if (!res.ok)
    throw Error(
      Array.isArray(data.detail)
        ? data.detail.map((d) => d.loc.join(".") + " " + d.msg).join("\n")
        : data.detail || text,
    );
  return data;
}
const FIELD_TYPE_META = {
  angle: { label: "视场角", unit: "°" },
  object_height: { label: "物高", unit: "mm" },
  paraxial_image_height: { label: "近轴像高", unit: "mm" },
  real_image_height: { label: "实像高", unit: "mm" },
};
function fieldUnit(type = $("fieldType")?.value || "angle") {
  return (FIELD_TYPE_META[type] || FIELD_TYPE_META.angle).unit;
}
function opticalFieldLabel(field) {
  const unit=field.field_unit??"°";
  if(field.field_number!=null)return "F"+field.field_number+" ("+field.field_x+", "+field.field_deg+")"+unit;
  return (field.field_x?"("+field.field_x+", "+field.field_deg+")":field.field_deg)+unit;
}
function systemFieldLabel(lens,i){
  return opticalFieldLabel({field_number:i+1,field_deg:lens.fields[i],field_x:lens.fields_x?.[i]??0,
    field_unit:fieldUnit(lens.field_type??"angle")});
}
function selectMtfFields(data,display) {
  if(!data)return data;
  if(display?.mtfFieldNumber!=null)
    return {...data,fields:data.fields.filter((f,i)=>(f.field_number??i+1)===display.mtfFieldNumber)};
  if(display?.mtfField!=null)return {...data,fields:data.fields.filter(f=>f.field_deg===display.mtfField)};
  return data;
}
function syncFieldTypeLabels() {
  const u = fieldUnit();
  $("fieldReferenceLabel").hidden=!$("fieldType").value.endsWith("_image_height");
  if ($("fieldYLabel")) $("fieldYLabel").textContent = "Y 视场 " + u;
  if ($("fieldXLabel")) $("fieldXLabel").textContent = "X 视场 " + u;
}
function resetResults() {
  const retained=invalidateLiveAnalysis("镜头或系统参数已更改");
  lines = [];
  polyMtf = null;
  if ($("analysis").tab) { if(!retained)closeWindow($("analysis")); closeWindow($("optics")); }
  activeAnalysis = null;
  hiddenFields.clear();
  resetViewport();
  setCandidate(null);
  $("diagnostic").replaceChildren();
  $("space").getContext("2d").clearRect(0, 0, 1440, 680);
  $("angle").replaceChildren();
  $("footSurface").replaceChildren();
  record = null;
  $("candidate").hidden = true;
  $("download").disabled = true;
  for (const id of [
    "stats",
    "layout",
    "legend",
    "quality",
    "qualityHighlights",
    "standardEngineCompare",
    "mtfLegend",
    "mtftitle",
    "mtfCondition",
    "log",
  ])
    $(id).replaceChildren();
  if ($("analysisTextPre")) $("analysisTextPre").textContent = "";
  for (const id of ["spots", "mtf"])
    $(id).getContext("2d").clearRect(0, 0, 560, 300);
  refreshSystem();
  status("数据已更改");
}
function refreshSystem() {
  edgeRows();
  $("apertureUnit").textContent = $("apertureType").selectedOptions[0].text;
  const reference=$("workingFnoLine");
  const usesFno=["imageFNO","workingFNO"].includes($("apertureType").value);
  $("workingFnoLabel").hidden=!usesFno;
  $("fnoAxisLabel").hidden=!usesFno || !Array.from($("rows").rows).some(tr=>tr.film.surface_type==="toroidal");
  $("coneLabel").hidden=$("apertureType").value!=="objectCone";
  for(const select of [reference,$("fieldReferenceLine"),$("line"),$("spotRefWave")]){
    const prior=select.value;
    select.replaceChildren(...list($("waves").value).map((v,i)=>new Option(Number.isFinite(v)?v+" nm":"—",i)));
    if(prior && +prior<select.length)select.value=prior;
  }
  if (!$("sheetBody").hidden && !$("sheetBody").contains(document.activeElement))
    switchSheet($("sheetTabs").querySelector(".active").dataset.sheet);
}
const keys = ["radius", "gap", "n", "clear", "mech", "conic"];
const asphericKeys = ["a3","a4","a5","a6","a7","a8","a9","a10"];
const qKeys = Array.from({length:8}, (_,i)=>"q"+i);
function editorLensElements(surfs) {
  const elements=[];
  const isGlass = s => {
    if (!s || s.surface_type === "coordinate_break" || isMirrorSurface(s)) return false;
    if (typeof s.n === "number") return s.n > 1;
    if (Array.isArray(s.n)) return s.n.some(v => v > 1);
    return typeof s.n === "string" && s.n.includes(":");
  };
  let i = 0;
  while (i < surfs.length) {
    if (isGlass(surfs[i]) && i + 1 < surfs.length && surfs[i + 1].surface_type !== "coordinate_break") {
      const idx = [i, i + 1];
      let j = i + 1;
      while (j < surfs.length && isGlass(surfs[j]) && j + 1 < surfs.length && surfs[j + 1].surface_type !== "coordinate_break") {
        idx.push(j + 1); j++;
      }
      elements.push(idx);
      i = j + 1;
    } else i++;
  }
  return elements;
}
function derivedElementMech(design) {
  const surfs = design?.surfaces ?? [];
  const out = surfs.map(s => s.surface_type === "coordinate_break" ? null : (s.mech ?? s.clear));
  for(const idx of editorLensElements(surfs)){
    const maxC = Math.max(...idx.map(k => surfs[k].clear ?? 0));
    const maxM = Math.max(maxC, ...idx.map(k => surfs[k].mech ?? 0));
    for (const k of idx) out[k] = maxM;
  }
  return out;
}
$("advanced").onchange = () => {
  $("editor").classList.toggle("aspheric", $("advanced").checked);
  clearSurfaceRange();
};
function surfaceCoordFields(s = {}) {
  return {
    surface_type: s.surface_type ?? "standard",
    radius_x: s.radius_x ?? null,
    a2:s.a2??0, a12:s.a12??0, a14:s.a14??0,
    ...Object.fromEntries(qKeys.map(k=>[k,s[k]??0])),
    q_count:s.q_count??null,
    norm_radius: s.norm_radius ?? null,
    poly_coeffs: s.poly_coeffs ?? {},
    zernike_type: s.zernike_type ?? "noll",
    zernike_coeffs: s.zernike_coeffs ?? [],
    decenter_x_mm: s.decenter_x_mm ?? 0,
    decenter_y_mm: s.decenter_y_mm ?? 0,
    tilt_x_deg: s.tilt_x_deg ?? 0,
    tilt_y_deg: s.tilt_y_deg ?? 0,
    tilt_z_deg: s.tilt_z_deg ?? 0,
    tilt_order: s.tilt_order ?? "decenter_then_tilt",
    coord_return: s.coord_return ?? "none",
    return_surface: s.return_surface ?? null,
    clear_mode: s.clear_mode ?? "fixed",
    apertures: s.apertures ?? [],
  };
}
function isMirrorSurface(s) {
  return typeof s?.n === "string" && s.n.trim().toLowerCase() === "mirror";
}
function isLensCoaxial(design) {
  return !(design?.surfaces ?? []).some(
    (s) =>
      s.surface_type === "coordinate_break" ||
      s.decenter_x_mm ||
      s.decenter_y_mm ||
      s.tilt_x_deg ||
      s.tilt_y_deg ||
      s.tilt_z_deg,
  );
}
function isFreeformSurface(s) {
  return s?.surface_type === "polynomial" || s?.surface_type === "zernike";
}
function supportsAxialAnalysis(design) {
  return isLensCoaxial(design) && !design.surfaces.some(s=>s.surface_type==="toroidal" || isFreeformSurface(s));
}
function supportsMerit(design) {
  return isLensCoaxial(design) && !design.surfaces.some(s=>isFreeformSurface(s)||isMirrorSurface(s));
}
function surfaceKindLabel(s) {
  if (s.surface_type === "qbfs") return "Qbfs";
  if (s.surface_type === "qcon") return "Qcon";
  if (s.surface_type === "coordinate_break")
    return s.coord_return && s.coord_return !== "none" ? "坐标返回" : "坐标断点";
  if (s.surface_type === "toroidal") {
    const flatY=s.radius==null && !["a2","a4","a6","a8","a10","a12","a14"].some(k=>s[k]);
    const name=s.radius_x==null ? (flatY?"环曲·平面":"柱面·Y") : flatY ? "柱面·X" : "环曲面";
    return isMirrorSurface(s)?name+"镜":name;
  }
  if (s.surface_type === "polynomial") {
    const base = isMirrorSurface(s) ? "XY多项式镜" : "XY多项式";
    const tilted = s.decenter_x_mm || s.decenter_y_mm || s.tilt_x_deg || s.tilt_y_deg || s.tilt_z_deg;
    return tilted ? base + "·偏倾" : base;
  }
  if (s.surface_type === "zernike") {
    const base = isMirrorSurface(s) ? "Zernike镜" : "Zernike";
    const tilted = s.decenter_x_mm || s.decenter_y_mm || s.tilt_x_deg || s.tilt_y_deg || s.tilt_z_deg;
    return tilted ? base + "·偏倾" : base;
  }
  const aspheric = asphericKeys.some((k) => s[k]);
  const base = isMirrorSurface(s) ? (aspheric ? "非球面镜" : "反射镜") : (aspheric ? "非球面" : "标准");
  const tilted = s.decenter_x_mm || s.decenter_y_mm || s.tilt_x_deg || s.tilt_y_deg || s.tilt_z_deg;
  return tilted ? base + "·偏倾" : base;
}
function editor() {
  $("name").value = lens.name;
  $("apertureType").value = lens.aperture_type ?? "EPD";
  $("coneSampling").value = lens.cone_sampling ?? "solid_angle";
  $("epd").disabled = $("apertureType").value === "float_by_stop_size";
  $("epd").value = ($("apertureType").value === "EPD" ? lens.epd : lens.aperture_value) ?? "";
  $("agfAbsorption").checked = !!lens.agf_absorption;
  $("polarization").value = lens.polarization ?? "ignore";
  $("temperature").value = lens.environment?.temperature_c ?? "";
  $("pressure").value = lens.environment?.pressure_atm ?? 1;
  $("fieldWeights").value = lens.field_weights ?? "";
  $("waveWeights").value = lens.wavelength_weights ?? "";
  $("objectDistance").value = lens.object_distance_mm ?? "";
  $("aiming").value = lens.aiming ?? "paraxial";
  if (lens.surfaces.some(s => asphericKeys.some(k => s[k])) ||
      lens.solves?.some(r=>asphericKeys.includes(r.parameter))) {
    $("advanced").checked = true;
    $("advanced").onchange();
  }
  $("waves").value = lens.wavelengths;
  $("fieldType").value = lens.field_type ?? "angle";
  $("fields").value = lens.fields;
  $("fieldsX").value = lens.fields_x ? lens.fields_x.join(",") : "";
  syncFieldTypeLabels();
  $("count").textContent = lens.surfaces.length + " 个面";
  ++solveRevision;
  clearTimeout(refreshTimer);
  $("rows").solves=structuredClone(lens.solves??[]);
  clearSurfaceRange();
  $("rows").replaceChildren();
  const autoMech = derivedElementMech(lens);
  lens.surfaces.forEach((s, i) => {
    const tr = $("rows").insertRow();
    const isCB = s.surface_type === "coordinate_break";
    const isMirror = !isCB && isMirrorSurface(s);
    tr.insertCell().textContent = i + 1;
    const kind = document.createElement("button");
    kind.className = "kind";
    kind.textContent = surfaceKindLabel(s);
    kind.onclick = () => {selected=i; $("properties").click();};
    tr.insertCell().append(kind);
    const note = document.createElement("input");
    note.maxLength = 160;
    note.size = 1;
    note.setAttribute("aria-label","第"+(i+1)+"面备注");
    note.value = s.comment || "";
    note.className = "comment";
    tr.insertCell().append(note);
    tr.film = {coating:s.coating ?? "ideal", layers:s.layers ?? [], ...surfaceCoordFields(s)};
    for (const key of [...keys, "stop", ...asphericKeys]) {
      const el = document.createElement("input");
      el.dataset.param = key;
      el.oncontextmenu=e=>{
        e.preventDefault();
        guard(()=>parameterContextMenu(el,i));
      };
      el.size = 1;
      if (key === "radius") el.placeholder = isCB ? "—" : "∞";
      if (s.surface_type==="toroidal" && key==="radius")
        el.title="Y 基圆半径 · X 旋转半径 "+(s.radius_x??"∞")+" mm（面属性）";
      if (key === "n" && isCB) el.placeholder = "继承";
      if (key === "mech") el.placeholder = isCB ? "—" : (Number.isFinite(autoMech[i]) ? "自动 " + fmt(autoMech[i], 3) : "自动");
      if (key === "clear" && !isCB && (s.clear_mode ?? "fixed") === "auto") {
        el.classList.add("autoClear");
        el.title = "自动口径 · 可在「自动口径」或「面属性」切换";
      }
      if(key==="clear" && s.apertures?.length){
        el.classList.add("hasRegions");
        el.title += " 面属性 · 孔径与遮光 "+s.apertures.length+" 个区域";
      }
      el.setAttribute(
        "aria-label",
        "第" +
          (i + 1) +
          "面 " +
          ({
            radius: "半径",
            gap: "厚度",
            n: "折射率",
            clear: "净半口径",
            mech: "机械半直径",
            conic: "圆锥系数",
            stop: "光阑",
          }[key] ?? key.toUpperCase()),
      );
      if (key === "stop") {
        el.type = "radio";
        el.name = "stop";
        el.checked = !isCB && s.stop;
        el.disabled = isCB;
      } else {
        el.value = s[key] ?? "";
        if (isCB && key !== "gap" && key !== "n") el.disabled = true;
        if (s.surface_type==="toroidal" && /^a[3579]$/.test(key)) el.disabled=true;
        if ((isFreeformSurface(s) || ["qbfs","qcon"].includes(s.surface_type)) && asphericKeys.includes(key)) el.disabled=true;
      }
      const cell = tr.insertCell();
      cell.append(el);
      if (key === "n") {
        const pick = control("", () => {
          selected = i;
          highlight();
          $("chooseGlass").click();
        });
        pick.className = "pickGlass";
        pick.innerHTML = icon("search");
        pick.title = "为第 " + (i+1) + " 面选择玻璃";
        pick.setAttribute("aria-label", pick.title);
        cell.append(pick);
      }
      if (key === "stop") {
        const coat = document.createElement("button");
        coat.textContent = isCB ? "—" : isMirror ? "反射" : {ideal:"理想",fresnel:"裸面",film:"薄膜"}[tr.film.coating];
        coat.onclick = kind.onclick;
        tr.insertCell().append(coat);
        const variable = document.createElement("button");
        variable.className = "variable";
        variable.disabled = isCB;
        variable.onclick = () => variableDialog(i);
        tr.insertCell().append(variable);
      }
    }
    tr.onfocusin = tr.onclick = () => {
      selected = i;
      highlight();
    };
  });
  updateSolvedCells(lens);
  refreshSystem();
  $("workingFnoLine").value=lens.working_fno_line??0;
  $("fnoAxis").value=lens.fno_axis??"y";
  $("fieldReferenceLine").value=lens.field_reference_line??0;
  variableLabels();
  highlight();
  $("undo").disabled = !previous.length;
  $("redo").disabled = !future.length;
}
function highlight() {
  const row = $("rows").rows[selected];
  if (row) {
    const [r, gap, medium] = row.querySelectorAll("[data-param]");
    const isMirror = medium.value.trim().toLowerCase() === "mirror";
    $("selection").textContent = row.film.surface_type === "coordinate_break"
      ? "S" + (selected+1) + "　" + surfaceKindLabel(row.film) + "　厚度 " + gap.value + " mm"
      : isMirror
        ? "S" + (selected+1) + "　R " + (r.value || "∞") + "　厚度 " + gap.value + " mm　反射镜"
        : "S" + (selected+1) + "　R " + (r.value || "∞") +
          "　厚度 " + gap.value + " mm　介质 " + medium.value + "　" + row.film.coating;
  }
  $("layout").querySelectorAll("[data-surface]").forEach(el =>
    el.classList.toggle("picked", +el.dataset.surface === selected));
  Array.from($("rows").rows).forEach((tr, i) => {
    tr.classList.toggle("selected", i === selected);
    // Keep the complete catalog code in the editable value and clipboard.
    const medium=tr.querySelector('[data-param="n"]'), cell=medium.parentElement;
    const code=medium.value.includes(":") ? medium.value.trim() : "";
    if (cell.title===code) return;
    cell.title=code;
    if (code) cell.dataset.glass=code.split(":").at(-1);
    else delete cell.dataset.glass;
  });
}
function read() {
  if([...$("system").querySelectorAll('input[type="number"]')].some(input=>input.validity.badInput))
    throw Error("镜头或采样数值尚未填写完整。");
  const surfaces = Array.from($("rows").rows, (tr) => {
    const byParam = Object.fromEntries(Array.from(tr.querySelectorAll("[data-param]"), (el) => [el.dataset.param, el]));
    const isCB = tr.film.surface_type === "coordinate_break";
    const material = byParam.n.value.trim();
    const n = material === "" && isCB ? null :
      material.toLowerCase() === "mirror" ? "mirror" :
      material.includes(":") ? material : (() => {
        const parsed = list(material);
        return parsed.length === 1 ? parsed[0] : parsed;
      })();
    if (isCB) {
      return {
        ...tr.film,
        coating: "ideal",
        layers: [],
        comment: tr.querySelector(".comment").value,
        radius: null,
        gap: Number(byParam.gap.value),
        n,
        ...Object.fromEntries(asphericKeys.map((key) => [key, 0])),
        clear: null,
        mech: null,
        clear_mode: "fixed",
        conic: 0,
        stop: false,
      };
    }
    const mechText = byParam.mech?.value.trim() ?? "";
    return {
      ...tr.film,
      comment: tr.querySelector(".comment").value,
      radius: byParam.radius.value.trim() === "" ? null : Number(byParam.radius.value),
      gap: Number(byParam.gap.value),
      n,
      ...Object.fromEntries(asphericKeys.map((key) => [key, Number(byParam[key].value)])),
      clear: Number(byParam.clear.value),
      mech: mechText === "" ? null : Number(mechText),
      clear_mode: tr.film.clear_mode ?? "fixed",
      conic: Number(byParam.conic.value),
      stop: byParam.stop.checked,
    };
  });
  const result = {
    name: $("name").value,
    aperture_type: $("apertureType").value,
    cone_sampling: $("apertureType").value==="objectCone"?$("coneSampling").value:"solid_angle",
    working_fno_line: ["imageFNO","workingFNO"].includes($("apertureType").value)?+$("workingFnoLine").value:0,
    fno_axis: $("fnoAxisLabel").hidden?"y":$("fnoAxis").value,
    aperture_value: ["EPD","float_by_stop_size"].includes($("apertureType").value) ? null : $("epd").valueAsNumber,
    epd: $("apertureType").value === "EPD" ? $("epd").valueAsNumber : null,
    environment: $("temperature").value === "" ? null : {
      temperature_c:$("temperature").valueAsNumber, pressure_atm:$("pressure").valueAsNumber},
    agf_absorption: $("agfAbsorption").checked,
    polarization: $("polarization").value,
    field_weights: $("fieldWeights").value.trim() ? list($("fieldWeights").value) : null,
    wavelength_weights: $("waveWeights").value.trim() ? list($("waveWeights").value) : null,
    aiming: $("aiming").value,
    object_distance_mm: $("objectDistance").value === "" ? null : $("objectDistance").valueAsNumber,
    wavelengths: list($("waves").value),
    field_type: $("fieldType").value || "angle",
    field_reference_line: $("fieldType").value.endsWith("_image_height") ? +$("fieldReferenceLine").value : 0,
    fields: list($("fields").value),
    fields_x: (() => {
      const raw = $("fieldsX").value.trim();
      if (!raw) return null;
      const arr = list(raw);
      return arr.some(v => v !== 0) ? arr : null;
    })(),
    surfaces,
    solves:structuredClone($("rows").solves??[]),
  };
  JSON.stringify(result, (k, v) => {
    if (typeof v === "number" && !Number.isFinite(v))
      throw Error("请检查镜头数据中的数值。");
    return v;
  });
  return result;
}
function historyEntry(snapshot,surfaceOrder) {
  return {design:structuredClone(snapshot),plans:new Map(savedPlans),lock:$("lockPlan").checked,surfaceOrder,
    requirements:surfaceOrder?requirementsRecord:undefined,
    line:+$("line").value,spotRefWave:+$("spotRefWave").value};
}
function remember(snapshot = lens,surfaceOrder) {
  future = [];
  $("redo").disabled = true;
  previous.push(historyEntry(snapshot,surfaceOrder));
  if (previous.length > 50) previous.shift();
  $("undo").disabled = false;
}
function undoChanges(before, after) {
  const rows=[];
  const value=v=>v===undefined?"未记录":v===null?"null":typeof v==="object"?JSON.stringify(v):String(v);
  function compare(path,a,b) {
    if(a===b)return;
    if(a!==null&&b!==null&&typeof a==="object"&&typeof b==="object"&&!Array.isArray(a)&&!Array.isArray(b)){
      for(const key of new Set([...Object.keys(a),...Object.keys(b)]))
        compare(path+" · "+key,a[key],b[key]);
      return;
    }
    if(JSON.stringify(a)!==JSON.stringify(b))rows.push([path,value(a),value(b)]);
  }
  const {surfaces:a,...systemA}=before.design, {surfaces:b,...systemB}=after.design;
  compare("系统",systemA,systemB);
  for(const [key,title] of [["line","工作谱线"],["spotRefWave","点列图参考谱线"]]){
    const label=entry=>"第 "+(entry[key]+1)+" 条 · "+entry.design.wavelengths[entry[key]]+" nm";
    compare(title,label(before),label(after));
  }
  for(let i=0;i<Math.max(a.length,b.length);i++){
    if(i>=a.length)rows.push(["第 "+(i+1)+" 面 · 新增","未存在",value(b[i])]);
    else if(i>=b.length)rows.push(["第 "+(i+1)+" 面 · 删除",value(a[i]),"未存在"]);
    else compare("第 "+(i+1)+" 面",a[i],b[i]);
  }
  const parsePlans=entry=>Object.fromEntries([...entry.plans].map(([key,raw])=>{
    try{return [key,JSON.parse(raw)];}catch{return [key,raw];}
  }));
  compare("方案",parsePlans(before),parsePlans(after));
  compare("锁定方案",before.lock,after.lock);
  return rows;
}
function showUndoHistory() {
  const panel=info("撤销历史 · "+previous.length+" / 50 步");
  panel.append("按时间倒序只读查看每步修改前后的镜头与方案。");
  if(!previous.length){panel.append("暂无可撤销的操作。");return;}
  let current=null;
  try{current=historyEntry(read());}catch{panel.append("当前输入不完整，最近一步仅能查看修改前的记录。");}
  previous.slice().reverse().forEach((entry,index)=>{
    const after=index===0?current:previous[previous.length-index];
    const detail=document.createElement("details"),summary=document.createElement("summary");
    const changes=after?undoChanges(entry,after):null;
    summary.textContent="撤销 "+(index+1)+" 步 · "+entry.design.name+" · "+(changes?changes.length+" 项差异":"当前值未完成");
    detail.append(summary);
    if(changes?.length)analysisTable(["参数 / 面号","修改前","修改后"],changes,detail);
    else if(changes)detail.append("已记录的镜头、方案和锁定状态无差异。");
    else {
      const pre=document.createElement("pre");
      pre.textContent=JSON.stringify({lens:entry.design,plans:Object.fromEntries(entry.plans),lock:entry.lock,
        line:entry.line,spotRefWave:entry.spotRefWave},null,2);
      detail.append(pre);
    }
    panel.append(detail);
  });
}
$("undoHistory").onclick=showUndoHistory;

function updateMode() {
  const last = lens.surfaces.length,
    gap = lens.surfaces.at(-1).gap;
  const cfg = {
    continue: ["继续讨论或优化尚未采用的候选设计。", ""],
    design: ["从设计需求开始。请说明用途、工作波段、目标指标和尺寸限制。", ""],
    agent: [
      "随任务发送当前设计。可指定允许调整的参数、范围和各视场的像质要求。",
      "",
    ],
    optimize: [
      "面号从 1 起；radius 曲率半径、gap 间隔、conic 圆锥系数；starts 起点数、seed 随机种子。",
      {
        starts: 1,
        seed: 42,
        variables: [
          {
            surface: last,
            parameter: "gap",
            lower: Math.max(gap * 0.5, gap - 1),
            upper: gap + 1,
          },
        ],
      },
    ],
    tolerance: [
      "按误差表进行制造抽样。可设置分布、偏差组和装调补偿。",
      {
        deviations: [{ surface: last, parameter: "gap", sigma: 0.02 }],
        limits: { min_ray_fraction: 1 },
        trials: 50,
        seed: 42,
      },
    ],
    illuminate: [
      "独立照明场景。光源与探测器同轴，圆形遮挡位于二者中间。",
      {
        power_w: 1,
        radius_mm: 10,
        distance_mm: 10,
        blocker_radius_mm: 1,
        rays: 65536,
      },
    ],
    ghosts: [
      "裸表面、无体吸收。轴上高斯光束的束腰位于首面前 25 mm，谱线从 0 开始编号。",
      { line: +$("line").value || 0, waist_mm: 2, power_w: 1, order: 2 },
    ],
    search: [
      "从本地镜头库检索初始结构。选择结果可下载 OS Optics 原生项目。",
      { efl_mm: 50, limit: 5 },
    ],
    reference: [
      "对独立案例或镜头库记录计算功率、鬼像或成像。首先计算 power 获取观测面名称。",
      { key: $("source").value, analysis: "power" },
    ],
  };
  const mode = $("mode").value,
    [desc, data] = cfg[mode];
  if (mode==="tolerance" && !savedPlans.has(mode) && savedPlans.has("optimize"))
    data.limits=handLimits();
  $("desc").textContent = desc;
  const isChat = chatModes.includes(mode);
  $("chatBlock").hidden = !isChat;
  if (!$("assistant").hidden) showSide(true);
  variableLabels();
  $("editPlan").hidden = !["optimize", "tolerance"].includes(mode);
  $("launch").textContent = isChat ? ($("guideForm").hidden?"发送":"另发") : "执行任务";
  $("mentionSurface").hidden=mode!=="agent";
  $("agentSource").hidden=mode==="agent";
  $("agentSource").textContent=mode==="continue"?"基于候选 ×":"未附镜头 ×";
  $("agentSource").title="切回当前镜头";
  if (mode === "optimize" || mode === "tolerance")
    $("desc").textContent +=
      ' 可在 limits 中添加 "field_rms": [{"field_number": 1, "max_rms_um": 20}]，限制指定视场的 RMS 半径。';
  $("sourceBlock").hidden = mode !== "reference";
  $("args").placeholder =
    mode === "continue" ? "继续讨论候选设计…" : "描述需求、提问或直接说想改什么…";
  $("args").value = isChat
    ? $("chat").dataset.draft || ""
    : (savedPlans.get(mode) ?? JSON.stringify(data, null, 2));
}
async function guard(fn) {
  if (busy) return;
  busy = true;
  document.querySelector("main").inert = true;
  document.querySelector("header").inert = true;
  $("commands").inert = true;
  $("projectTabsBar").inert=true;
  const prior = record,owner=currentProjectTabId;
  try {
    await fn();
    if (record && record !== prior && owner===currentProjectTabId) {
      archive(record);
    }
  } catch (e) {
    status(e.message, true);
  } finally {
    busy = false;
    document.querySelector("main").inert = false;
    document.querySelector("header").inert = false;
    $("commands").inert = false;
    $("projectTabsBar").inert=false;
    refreshProjectState();
  }
}
async function run(name = "analyze", args = {}, useWindowSampling=false) {
  lens = read();
  if (lens.solves.length) {
    lens=await request("validate",lens);
    updateSolvedCells(lens);
    highlight();
  }
  status("正在计算…");
  $("log").replaceChildren();
  $("download").disabled = true;
  if (name === "analyze") {
    invalidateLiveAnalysis("正在重新追迹");
    if ($("view").value !== "quality" && $("analysis").tab.isConnected) closeWindow($("analysis"));
    $("view").value = "quality";
    analysisOptions();
    if(!staleLiveAnalysis){
      $("standard").hidden=true;$("diagnostic").hidden=false;
      $("diagnostic").textContent="正在追迹，请等待新结果。";
      $("analysisValidity").textContent="正在计算";
    }
    args = qualityArgs(lens,useWindowSampling);
  }
  const engine = "native"; // 编辑器和布局依赖 Optiland 的逐谱线光线数据
  const body = { lens, args, engine },sequence=liveAnalysisSequence;
  if (["merit","optimize","scan","zoom_sweep","sensitivity","inverse_sensitivity","tolerance","substitute"].includes(name))
    return queueCalculation(name, body, r => finishRun(name, body, r));
  const result=await request("tool/"+name,body);
  if(name==="analyze"&&sequence!==liveAnalysisSequence){
    archive({name,...body,result});status("追迹结果对应已变化的输入，仅保留在计算记录。");return false;
  }
  finishRun(name,body,result);
}
function finishRun(name, body, r) {
  if (name === "analyze") {
    lines = r.lines;
    polyMtf = r.polychromatic_mtf ?? null;
    if (!$("sheetBody").hidden && $("sheetTabs").querySelector(".active").dataset.sheet === "summary") switchSheet("summary");
    updateSelectors(lens);
    render();
    if (typeof renderEngineComparison === "function") renderEngineComparison(r.engine_comparison, $("standardEngineCompare"));
  }
  record = { name, ...body, result: r };
  $("download").disabled = false;
  status("计算完成");
  if (!["analyze","merit","scan","zoom_sweep","sensitivity","inverse_sensitivity","tolerance"].includes(name)) showSide(true);

  result(name, r);
  if (name === "analyze") {record.display_line=Number($("line").value);markLiveAnalysisCurrent(record);updateWindowSamplingStatus(body.args);}
}
$("mode").onchange = $("source").onchange = updateMode;
$("fieldReferenceLine").onchange=()=>{resetResults();refreshSolves();};
if ($("fieldType")) {
  $("fieldType").onchange = () => {
    syncFieldTypeLabels();
    resetResults();
    refreshSolves();
    if (!$("sheetBody").hidden && $("sheetTabs").querySelector(".active")?.dataset.sheet === "fields") switchSheet("fields");
  };
}
if ($("fieldsX")) {
  $("fieldsX").oninput = () => { resetResults(); refreshSolves(); };
}
if ($("computeEngine")) {
  $("computeEngine").onchange = () => {
    const val = $("computeEngine").value;
    storePreferences({ compute_engine: val });
    syncComputeEngineUI(val);
    request("engine/settings", { default_engine: val }).catch(() => {});
  };
}
$("args").oninput = () => {
  if (chatModes.includes($("mode").value))
    $("chat").dataset.draft = $("args").value;
  savePlanDraft();
};
$("mtfSpectrum").onchange = () => {
  const L = lines[+$("line").value || 0];
  if (!L) return;
  drawQualityAnalysis(L);
  refreshPrimaryAnalysisText();
};
$("line").onchange = () =>
  guard(async () => {
    render();
    if(activeAnalysis?.name==="analyze"&&$("view").value==="quality"){
      activeAnalysis.display_line=Number($("line").value);
      refreshPrimaryAnalysisText();
    }
  });

for (const id of ["matrixReference","matrixConfig","matrixDz","cutPoints","spotReference","spotPupil","spotDistribution","spotSampling","spotAiry","spotCompare","spotWave","spotField","spotColor","spotSymbols","spotRefWave","spotScale"]) {
  $(id).oninput=()=>{
    if(id==="spotDistribution"){
      const distribution=$("spotDistribution").value, input=$("spotSampling");
      $("spotSamplingLabel").firstChild.textContent={uniform:"每轴点数 ",hexapolar:"环数 ",random:"等效环数 "}[distribution];
      input.min=distribution==="uniform"?3:2;input.max=64;input.step=1;
      if(+input.value<+input.min) input.value=input.min;
    }
    if(id==="spotWave") $("spotRefWave").disabled=$("spotWave").value!=="";
    analysisConditionChanged("分析设置已改变");
  };
}
for (const id of ["angle", "projection", "removeTilt", "px", "py", "footSurface", "span", "steps"])
  $(id).onchange = () => analysisConditionChanged("视场或分析条件已改变",true);

$("editPlan").onclick = () => guard(() => openPlan($("mode").value));
$("clearChat").onclick = () => {
  if ($("chat").childElementCount && confirm("清空当前会话？已保存的其他会话和记忆将保留。")) {
    clearChat();refreshProjectState();
  }
};
$("discard").onclick = () => setCandidate(null);
$("reviewCandidate").onclick = () => guard(reviewCandidate);
$("discuss").onclick = () => selectMode("continue");
$("run").onclick = () => activeComputeEngine() !== "native" ? openAnalysis("quality") : guard(async () => {
  if(await run()!==false)openWindow("optics",$("layoutType").selectedOptions[0].text);
});
$("compare").onclick = () => guard(() => run("compare"));
$("focus").onclick = () => guard(quickFocusDialog);
$("launch").onclick = () =>
  guard(() => {
    const mode = $("mode").value,
      input = $("args").value;
    if (chatModes.includes(mode)) return chat(mode, input);
    return run(mode, JSON.parse(input));
  });
$("save").onclick = () =>
  guard(async () => {
    const l = await request("validate", read());
    download(l, l.name);
  });
$("download").onclick = () => download(record, record.name);
$("apply").onclick = () =>
  guard(async () => {
    if(candidateContext&&$("lockPlan").checked)throw Error("方案已锁定，不能采用结构变更。");
    lens = read();
    remember(lens,!!candidateContext);
    const importing = record?.name === "zemax_import" && record.result.candidate === candidate;
    const primary = candidateLine;
    if (importing || candidateContext || candidatePlanIssue || lens.surfaces.length !== candidate.surfaces.length) clearPlans();
    if(candidateContext){
      for(const key of ["zoom","tolerance"])if(candidateContext[key])savedPlans.set(key,JSON.stringify(candidateContext[key],null,2));
      requirementsRecord=withRequirementPictures(candidateContext.requirements??null);
      refreshRequirementsState();
    }
    if(candidatePlan) savedPlans.set("optimize",JSON.stringify(candidatePlan,null,2));
    lens = candidate;
    selected = 0;
    resetResults();
    editor();
    updateSelectors(lens);
    $("line").value = $("spotRefWave").value = primary;
    updateMode();
    await run();
    if (importing) $("spotWave").value = $("spotField").value = "";
    openWindow("optics",$("layoutType").selectedOptions[0].text);
  });
for (const id of ["undo", "redo"])
  $(id).onclick = () =>
    guard(async () => {
      const [from, to] =
        id === "undo" ? [previous, future] : [future, previous];
      const entry=from.at(-1);
      const order=entry.surfaceOrder;
      const requirements=order ? entry.requirements : requirementsRecord;
      try {
        to.push(historyEntry(read(),order));
      } catch {
        status("当前输入未完成，撤销后无法重做该次输入。");
      }
      from.pop();
      requirementsRecord=requirements;
      refreshRequirementsState();
      lens=entry.design;
      clearPlans();
      for(const [key,value] of entry.plans) savedPlans.set(key,value);
      $("lockPlan").checked=entry.lock;
      selected = 0;
      resetResults();
      editor();
      updateSelectors(lens);
      $("line").value=entry.line;
      $("spotRefWave").value=entry.spotRefWave;
      updateMode();
    });
$("new").onclick = () => guard(()=>openProjectInTab(initialTabData()));
$("open").onclick = () => $("file").click();
$("file").onchange = () => guard(async () => {
  const f=$("file").files[0];
  if(!f)return;
  $("file").value="";
  ensureProjectSwitchAllowed();
  const l=await request("validate", JSON.parse(await f.text()));
  await openProjectInTab(initialTabData(l));
});
for (const id of ["add", "remove","moveUp","moveDown"])
  $(id).onclick=()=>guard(()=>editSurfaceOrder(id));
$("solveReport").onclick=()=>guard(showSolveReport);
$("solve").onclick=()=>guard(()=>solveDialog(selected));
for (const el of [$("rows"),$("name"),$("system")])
  el.addEventListener("input", event => {
    if(event.target.id==="line")return;
    future = [];
    $("redo").disabled = true;
    resetResults();
    refreshSolves();
    const row=event.target.closest("#rows tr");
    if(row){
      const cell=k=>row.querySelector('[data-param="'+k+'"]').value;
      row.querySelector(".kind").textContent=surfaceKindLabel({...row.film,n:cell("n"),
        radius:cell("radius").trim()||null,...Object.fromEntries(asphericKeys.map(k=>[k,Number(cell(k))]))});
    }
    highlight();
  });
$("transferLimits").onclick = () => guard(() => {
  if (!savedPlans.has("optimize")) throw Error("请先在优化表中保留参数。");
  const limits = JSON.parse(savedPlans.get("optimize")).limits ?? {};
  selectMode("tolerance");
  const plan = JSON.parse($("args").value);
  $("args").value = JSON.stringify({...plan, limits}, null, 2);
  savePlanDraft();
  openPlan("tolerance");
});
$("apertureType").onchange = () => {
  $("epd").disabled = $("apertureType").value === "float_by_stop_size";
  $("epd").value = "";
  refreshSystem();
  if (!$("epd").disabled) $("epd").focus();
};
$("properties").onclick = () => guard(surfaceProperties);
$("autoAperture").onclick = () => guard(autoApertureDialog);
projectFiles();
setupRequirementsReview();
setupAgentGuidance();
setupAgentPanel();
setupSpace();
setupWorkspace();
setupEngineering();
setupZernike();
for(const id of fullFieldControls)$(id).oninput=()=>analysisConditionChanged("全视场采样条件已改变");
setupWaveOptics();
setupManual();
setupZemaxLibrary();
setupDesktop();
setupRibbon();
let blankDesign;
guard(async () => {
  const data = await request("start");
  blankDesign = data.lens;
  lens = structuredClone(blankDesign);
  applyPreferences(data.model);
  if (typeof syncEngineSettingsFromServer === 'function') syncEngineSettingsFromServer();
  $("source").replaceChildren(...data.cases.map((key) => new Option(key, key)));
  editor();
  updateMode();
  markProjectSaved(undefined,true);
  initializeProjectTabs();
  status("就绪");
});

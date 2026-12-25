"use strict";

const viewport = {x: 0, y: 0, zoom: 1};
const hiddenFields = new Set();
const records = [];

function showSide(open) {
  if (open) openWindow("assistant",chatModes.includes($("mode").value) ? "澄光 · 设计助手" : "计算工具");
  else closeWindow($("assistant"));
}

function resetViewport() {
  Object.assign(viewport, {x:0, y:0, zoom:1});
  $("layout").setAttribute("viewBox", "0 0 720 340");
  $("position").textContent = "Z / Y · mm";
}

function setupViewport() {
  const svg = $("layout"), v = viewport;
  const point = e => new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  const apply = () => svg.setAttribute("viewBox", [v.x, v.y, 720/v.zoom, 340/v.zoom].join(" "));
  let start;
  svg.onwheel = e => {
    e.preventDefault();
    const cursor = point(e);
    const zoom = Math.min(48, Math.max(0.4, v.zoom * Math.exp(-0.0015 * e.deltaY)));
    v.x = cursor.x - (cursor.x-v.x)*v.zoom/zoom;
    v.y = cursor.y - (cursor.y-v.y)*v.zoom/zoom;
    v.zoom = zoom;
    apply();
  };
  svg.onpointerdown = e => {
    if (e.target.hasAttribute("data-surface")) {
      selected = +e.target.dataset.surface;
      highlight();
      $("rows").rows[selected].scrollIntoView({block:"nearest"});
      return;
    }
    start = point(e);
    svg.setPointerCapture(e.pointerId);
  };
  svg.onpointermove = e => {
    if (!lines.length) return;
    const p = point(e);
    if (svg.hasPointerCapture(e.pointerId)) {
      v.x += start.x-p.x;
      v.y += start.y-p.y;
      apply();
    }
    $("position").textContent = "Z " + fmt((p.x-v.originZ)/v.sc) +
      "　Y " + fmt((v.originY-p.y)/v.sc) + " mm";
  };
  svg.ondblclick = resetViewport;
  $("fit").onclick = () => {
    resetViewport();
    if (!$("space").hidden) $("space").ondblclick();
  };
}

function info(title) {
  $("infoTitle").textContent = title;
  $("infoContent").className="panel";
  $("infoContent").replaceChildren();
  if (!$("workspaceInfo").open) $("workspaceInfo").showModal();
  return $("infoContent");
}

function showRecords() {
  const panel = info("本次会话 · 最近 12 次计算");
  if (!records.length) panel.append("本次会话还没有计算结果。");
  for (const {time, item} of records) {
    const row = document.createElement("div");
    row.className = "bar";
    const save = document.createElement("button");
    save.textContent = "导出 JSON";
    save.onclick = () => download(item, item.name);
    row.append(time + " · " + item.name + " · " + (item.lens?.name || "独立任务"), save);
    if (["merit","optimize","tolerance","tolerance_replay","sensitivity","scan","zoom_sweep"].includes(item.name))
      row.append(control("查看结果",()=>{
        $("workspaceInfo").close();
        studyResult(item.name,item.result,item);
      }));
    if (item.name==="spot_matrix") row.append(control("查看点列矩阵",()=>{
      const matrix=info("历史点列矩阵 · "+item.lens.name+" · "+time);
      matrix.append(control("返回记录",showRecords));
      drawSpotMatrix(item.result,matrix);
    }));
    if (item.name==="engineering" && item.result.kind==="field_map")
      row.append(control("查看视场图",()=>{
        const map=info("历史视场图 · "+item.lens.name+" · "+time);
        map.append(bar(control("返回记录",showRecords),item.result.note));
        drawFieldMap(map,item.result);
      }));
    if (item.result?.candidate && item.result.improved !== false) {
      const review = document.createElement("button");
      review.textContent = "查看计算候选";
      review.onclick = () => {
        $("workspaceInfo").close();
        guard(() => {
          lens = read();
          setCandidate(item.result.candidate,item.result.candidate_plan);
          showSide(true);
        });
      };
      row.append(review);
    }
    if (item.lens) {
      const load = document.createElement("button");
      load.textContent = "复核输入镜头数据";
      load.onclick = () => {
        $("workspaceInfo").close();
        guard(() => {
          lens = read();
          setCandidate(item.lens);
          showSide(true);
          status("已将历史输入作为候选，请检查差异。");
        });
      };
      row.append(load);
    }
    panel.append(row);
  }
}

function setupWorkspace() {
  setupViewport();
  $("chooseGlass").onclick = () => guard(chooseGlass);
  $("quickSave").onclick = () => $("saveProject").click();
  $("closeInfo").onclick = () => $("workspaceInfo").close();
  const splitter = $("split");
  const setWidth = width => {
    const max = Math.max(210, Math.min(520, $("editor").clientWidth - 350));
    const px = Math.max(210, Math.min(width, max));
    document.body.style.setProperty("--editor-width", px + "px");
    splitter.setAttribute("aria-valuenow", Math.round(px));
  };
  splitter.onpointerdown = e => splitter.setPointerCapture(e.pointerId);
  splitter.onpointermove = e => {
    if (splitter.hasPointerCapture(e.pointerId))
      setWidth(e.clientX - $("editor").getBoundingClientRect().left);
  };
  splitter.onkeydown = e => {
    if (!["ArrowLeft","ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    setWidth($("system").offsetWidth + (e.key === "ArrowRight" ? 24 : -24));
  };
  // 在单元格第一次变更前记下整份镜头数据，避免把每个按键都作为撤销步骤。
  let origin;
  const capture = e => {
    if (!e.target.matches("input,select")) return;
    try { origin = read(); } catch { origin = null; }
  };
  for (const container of [$("editor"), $("name")]) {
    container.addEventListener("focusin", capture);
    container.addEventListener("pointerdown", capture);
    container.addEventListener("input", e => {
      if (!origin || ["advanced","frequency","grid","rings","line"].includes(e.target.id)) return;
      remember(origin);
      origin = null;
    }, true);
  }
}

function chooseGlass() {
  const input = $("rows").rows[selected].querySelector('[data-param="n"]');
  if(input.readOnly) throw Error("材料由拾取控制，请修改源面或解除联动。");
  const panel = info("第 " + (selected+1) + " 面 · 面后玻璃");
  const form = document.createElement("form");
  form.className = "bar";
  const search = document.createElement("input");
  search.required = true;
  search.placeholder = "牌号或厂商，如 agf:SCHOTT 或 N-BK7";
  search.value = input.value.includes(":") ? input.value : "";
  const submit = document.createElement("button");
  submit.textContent = "查询";
  form.append(search, submit);
  const matches = document.createElement("div");
  panel.append(form, matches);
  search.focus();
  form.onsubmit = async e => {
    e.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    matches.textContent = "正在读取光学材料目录…";
    const wavelengths = list($("waves").value);
    try {
      const data = await request("tool/glasses", {args:{query:search.value, wavelengths, environment:read().environment}});
      matches.textContent = "匹配 " + data.matches + " 项，显示 " + data.items.length +
        " 项 · 折射率顺序 " + wavelengths.join(" / ") + " nm";
      for (const item of data.items) {
        const button = document.createElement("button");
        button.className = "glass";
        button.disabled = !!item.error;
        button.textContent = item.code + "　" +
          (item.error || item.indices.map(v => fmt(v, 7)).join(" / "));
        button.onclick = () => {
          try {
            remember(read());
            input.value = item.code;
            refreshSolves();
            $("workspaceInfo").close();
            resetResults();
            highlight();
            input.focus();
          } catch (error) {
            matches.textContent = error.message;
          }
        };
        matches.append(button);
      }
    } catch (error) {
      matches.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  };
}

let activeJob;
function archive(item) {
  records.unshift({time:new Date().toLocaleTimeString(), item});
  if (records.length > 12) records.pop();
}

function jobContext() {
  const state = Array.from($("editor").querySelectorAll("#system input,#system select,#rows input:not(.solved)"),el=>[el.value,el.checked]);
  return JSON.stringify([state,$("rows").solves,$("name").value,Array.from($("rows").rows,tr=>tr.film),candidate,candidatePlan, conversation.length, [...savedPlans],
    $("lockPlan").checked, $("args").value, $("view").value,
    ...["matrixReference","matrixConfig","matrixDz","cutPoints","frequency","grid","rings","line","angle","span","steps","footSurface",...Object.keys(engineeringInputs)].map(id => $(id).value)]);
}

async function queueCalculation(name, body, apply) {
  if (activeJob) throw Error("已有后台任务，请先等待完成或取消。");
  const context = jobContext();
  const prior = record;
  const job = await request("jobs/" + name, name === "agent" ? {...body, settings:assistantOptions()} : body);
  if (name === "agent") agentBusy(true);
  activeJob = job.id;
  $("jobBar").hidden = false;
  $("jobName").textContent = {spot_matrix:"点列图矩阵",optimize:"优化", tolerance:"公差", agent:"设计对话", tolerance_replay:"公差复算",
    zoom_sweep:"变焦行程", sensitivity:"灵敏度", scan:"变量扫描", merit:"评价函数", through_focus:"离焦扫描", engineering:"工程分析", substitute:"玻璃替换"}[name];
  $("jobProgress").removeAttribute("value");
  $("jobStatus").textContent = "排队中";
  $("cancelJob").disabled = false;
  $("cancelJob").onclick = async () => {
    $("cancelJob").disabled = true;
    try {
      const res = await fetch("/api/jobs/" + job.id, {method:"DELETE"});
      if (!res.ok) throw Error("取消请求失败");
    } catch (err) {
      $("cancelJob").disabled = false;
      status(err.message, true);
    }
  };
  async function poll() {
    try {
      const state = await request("jobs/" + job.id);
      const p = state.progress;
      if (p) {
        $("jobStatus").textContent = p.stage + " " + p.count + (p.total ? " / " + p.total : "");
        if (p.total) {
          $("jobProgress").max = p.total;
          $("jobProgress").value = p.count;
        } else $("jobProgress").removeAttribute("value");
      }
      if (state.state === "cancelling") $("jobStatus").textContent = "等待当前计算步结束…";
      if (["running","queued","cancelling"].includes(state.state)) {
        setTimeout(poll, 850);
        return;
      }
      if (state.state === "cancelled") status("任务已取消");
      else if (state.state === "failed") status(state.error, true);
      else {
        let unchanged = false;
        try { unchanged = !busy && record === prior && context === jobContext(); }
        catch { /* 正在输入不完整的参数时，结果仅归档。 */ }
        if (unchanged) {
          apply(state.result);
          archive(record);
        } else {
          archive({name,...body,result:state.result});
          status("工作区已变化，计算完成。可在「记录」下载数据或查看候选。");
        }
      }
    } catch (err) {
      status(err.message + " · 后台任务 " + job.id, true);
    }
    if (name === "agent") agentBusy(false);
    activeJob = null;
    $("jobBar").hidden = true;
  }
  setTimeout(poll, 350);
}

function surfaceProperties() {
  const current = read();
  const s = current.surfaces[selected];
  const panel = info("第 " + (selected+1) + " 面 · 曲率与膜系");
  const form = document.createElement("form");
  form.innerHTML = `<div class="bar">
    <label>面型 <select name="kind"><option value="standard">标准二次曲面</option><option value="even">偶次非球面</option><option value="odd">一般径向非球面</option></select></label>
    <label>顶点曲率 1/mm <input name="curvature" type="number" step="any" required></label>
    <label>圆锥系数 <input name="conic" type="number" step="any" required></label>
  </div><div class="bar" id="coefficients"></div>
  <div class="bar"><label>界面模型 <select name="coating"><option value="ideal">理想透射</option>
    <option value="fresnel">裸面 Fresnel</option><option value="film">多层薄膜</option></select></label></div>
  <div id="layersPanel">按入射侧到基底的顺序输入。输入常数 n、k 或 COATING.DAT 膜材名。膜材名按波长查表，k 留为 0。
  <table><thead><tr><th>n 或膜材</th><th>厚度 nm</th><th>k</th><th></th></tr></thead><tbody></tbody></table>
  <button type="button" id="addLayer">添加膜层</button></div>
  <p class="hint">切换面型并应用将清除隐藏的系数。改为裸面或理想透射会清除膜层。启用膜系时如偏振为忽略，将切换至无偏振。</p>
  <p role="alert" class="error"></p><button class="primary">应用到镜头数据</button>`;
  panel.append(form);
  const f = form.elements;
  f.kind.value = asphericKeys.some(k => s[k] && +k.slice(1)%2) ? "odd" :
    asphericKeys.some(k => s[k]) ? "even" : "standard";
  if(asphericKeys.some(key=>ruleFor(current,selected+1,key))) f.kind.value="odd";
  f.curvature.value = s.radius == null ? 0 : 1/s.radius;
  f.conic.value = s.conic;
  f.coating.value = s.coating;
  f.curvature.readOnly=!!ruleFor(current,selected+1,"radius");
  f.conic.readOnly=!!ruleFor(current,selected+1,"conic");
  for (const key of asphericKeys) {
    const label = document.createElement("label");
    label.innerHTML = key.toUpperCase() + ' <input type="number" step="any" name="' + key + '" required>';
    $("coefficients").append(label);
    f[key].value = s[key];
    f[key].readOnly=!!ruleFor(current,selected+1,key);
  }
  function addLayer(layer = {}) {
    const row = form.querySelector("tbody").insertRow();
    for (const key of ["n","thickness_nm","k"]) {
      const input = document.createElement("input");
      Object.assign(input, {type:key === "n" ? "text" : "number", step:"any", min:"0",
        required:true, value:key === "n" ? layer.material ?? layer.n ?? "" : layer[key] ?? 0});
      row.insertCell().append(input);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "移除";
    remove.onclick = () => row.remove();
    row.insertCell().append(remove);
    update();
  }
  function update() {
    for (const key of asphericKeys) {
      f[key].disabled = f[key].parentNode.hidden = f.kind.value === "standard" ||
        (f.kind.value === "even" && +key.slice(1)%2 === 1);
    }
    $("layersPanel").hidden = f.coating.value !== "film";
    for (const input of form.querySelectorAll("tbody input")) input.disabled = $("layersPanel").hidden;
  }
  $("addLayer").onclick = () => addLayer();
  s.layers.forEach(addLayer);
  f.kind.onchange = f.coating.onchange = update;
  update();
  form.onsubmit = async e => {
    e.preventDefault();
    const layers = f.coating.value === "film" ? Array.from(form.querySelectorAll("tbody tr"), tr => {
      const [index, thickness, loss] = tr.querySelectorAll("input");
      const text = index.value.trim();
      const source = Number.isFinite(+text) ? {n:+text} : {material:text};
      return {...source, thickness_nm:thickness.valueAsNumber, k:loss.valueAsNumber};
    }) : [];
    if (f.coating.value === "film" && (!layers.length || layers.some(l => !(l.n > 0 || (l.material && !l.k)) || !l.thickness_nm))) {
      form.querySelector("[role=alert]").textContent = "请输入至少一层正折射率、正厚度的膜层。";
      return;
    }
    const error=form.querySelector("[role=alert]");
    if(asphericKeys.some(key=>f[key].readOnly && f[key].disabled)){
      error.textContent="此面有求解控制的非球面项，请选择可显示该项的面型。";
      return;
    }
    if (f.curvature.valueAsNumber !== (s.radius == null ? 0 : 1/s.radius))
      s.radius = f.curvature.valueAsNumber === 0 ? null : 1/f.curvature.valueAsNumber;
    s.conic = f.conic.valueAsNumber;
    for (const key of asphericKeys) s[key] = f[key].disabled ? 0 : f[key].valueAsNumber;
    s.coating = f.coating.value;
    s.layers = layers;
    if (s.coating !== "ideal" && current.polarization === "ignore") current.polarization = "unpolarized";
    form.inert=true;
    try {
      const result=current.solves.length ? await request("validate",current) : current;
      if(!form.isConnected || !$("workspaceInfo").open) return;
      remember(read());
      lens=result;
    } catch (e) {
      error.textContent=e.message;
      return;
    } finally {form.inert=false;}
    $("workspaceInfo").close();
    editor();
    resetResults();
  };
}

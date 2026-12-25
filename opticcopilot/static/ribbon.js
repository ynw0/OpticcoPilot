"use strict";

// 功能区的短命令直接转到编辑器、分析窗口或既有计算表。
const glyphs = {
  lens:'M12 2Q5 16 12 30Q19 16 12 2 M2 16H30 M2 7H11L29 22 M2 25H11L29 10',
  cube:'M16 2L29 9V23L16 30L3 23V9Z M3 9L16 16L29 9 M16 16V30',
  spot:'M16 16h.1 M16 10h.1 M11 13h.1 M21 13h.1 M11 19h.1 M21 19h.1 M16 22h.1 M16 4h.1 M10 6h.1 M5 11h.1 M4 17h.1 M7 23h.1 M13 27h.1 M20 27h.1 M26 23h.1 M28 17h.1 M27 11h.1 M22 6h.1',
  graph:'M4 3V28H30 M5 5Q14 21 29 24 M5 5L29 21',
  psf:'M4 3V28H30 M17 6a9 9 0 1 0 .1 0 M17 10a5 5 0 1 0 .1 0 M17 14v2',
  fan:'M3 16H29M16 3V29M4 27Q15 1 28 7 M4 6Q15 30 28 26',
  wave:'M5 26Q0 18 7 10T22 4Q32 8 27 19T13 29Z M9 22Q5 16 13 10T23 15Q21 26 9 22Z M14 18L18 14',
  grid:'M3 5H29V27H3Z M3 12H29 M3 20H29 M11 5V27 M21 5V27',
  page:'M7 3H20L26 9V29H7Z M19 3V10H26 M12 16H21 M12 21H20',
  save:'M4 4H23L28 9V28H4Z M10 4V13H22V4 M10 28V19H22V28',
  open:'M3 26V6H13L16 10H27V15M3 26L8 15H30L25 26Z',
  export:'M16 3V21 M9 14L16 21L23 14 M4 20V28H28V20',
  focus:'M3 11V4H11 M21 4H29V11 M29 21V28H21 M11 28H3V21 M16 9a7 7 0 1 0 .1 0 M16 15v2',
  tune:'M3 8H13M19 8H29M13 5H19V11H13Z M3 23H8M14 23H29M8 20H14V26H8Z M3 16H21M27 16H29M21 13H27V19H21Z',
  run:'M5 16a11 11 0 1 1 3 8 M5 16l-3-6 M5 16l6-3 M14 11L21 16L14 21Z',
  glass:'M4 9L16 3L28 9L16 15Z M4 15L16 21L28 15 M4 21L16 27L28 21',
  hist:'M4 4V28H29 M9 24V17H12V24 M16 24V7H19V24 M23 24V13H26V24',
  window:'M3 4H29V26H3Z M3 10H29 M15 10V26 M6 7H7',
  clock:'M4 16a12 12 0 1 0 3-8 M7 3V9H1 M16 9V17L22 20',
  add:'M16 3V29M3 16H29',
  search:'M13 4a10 10 0 1 0 .1 0 M20 21L28 29',
  person:'M16 3a6 6 0 1 0 .1 0M5 28Q5 18 16 18T27 28Z',
  plugin:'M10 3V10 M22 3V10 M6 10H26V13Q26 23 16 23T6 13Z M16 23V30',
  model:'M4 7L14 16L4 25M15 16L26 6M15 16L26 25M4 5a2 2 0 1 0 .1 0M4 23a2 2 0 1 0 .1 0M26 4a2 2 0 1 0 .1 0M26 23a2 2 0 1 0 .1 0M15 13a3 3 0 1 0 .1 0',
};
function icon(key) {
  return '<svg viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="' +
    (key === "spot" ? 3.6 : 1.65) + '" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    glyphs[key] + '"/></svg>';
}

const ribbonPages = {
  文件: {
    工程:"新建设计:add:@new 打开工程:open:@loadProject 保存工程:save:saveProject 恢复草稿:clock:projectRecovery 版本管理:clock:@history",
    镜头数据:"打开镜头:open:open 保存镜头:save:save 导入ZMX/ZAR/ZIP:page:readZmx OS导入:glass:importOs",
    输出:"像质CSV:export:exportCsv 多图报告:grid:reportLayout 导出结果:export:@download"
  },
  系统设置:{
    光学系统:"系统参数:tune:systemPanel 多重结构:glass:+configurations 拾取求解:tune:@solve 求解报告:page:solveReport 面属性:lens:@properties 视场数据:grid:$fields 波长数据:wave:$waves 计算采样:spot:sampling",
    澄光:"模型配置:model:!model 个性化:person:!personal 工具权限:tune:!tools 插件管理:plugin:!plugins 全局记忆:clock:!memory 项目记忆:clock:!projectMemory",
    工程:"版本管理:clock:@history 系统摘要:page:$summary"
  },
  分析:{
    光路:"二维布局:lens:layout2 三维布局:cube:layout3 有效入瞳:spot:/vignetting",
    像质:"点列图:spot:spotsView 点列图矩阵:grid:/spot_matrix FFT·MTF:graph:mtfView FFT·PSF:psf:/psf 圈入能量:graph:/diffraction_energy 几何线扩散:graph:/geometric_energy 二维视场:grid:/field_map",
    像差:"光线像差:fan:/fans 场曲畸变:graph:/field 纵向像差:fan:/longitudinal 波前图:wave:/opd 逐面光线:grid:/ray",
    更多:"分析目录:search:analysisList 常用分析:spot:favoriteAnalysisList 近轴核对:focus:compare",
    计算:"更新:run:@run 导出结果:export:@download"
  },
  优化:{
    手动调整:"联合调焦:focus:focus 滑块调整:tune:tune 玻璃替换:glass:replaceGlass",
    自动优化:"多重结构:glass:+configurations 评价函数:grid:+merit 变量编辑:tune:+optimize 执行优化:run:doOptimize 正交下降:tune:+orthogonal 参数扫描:graph:+scan 变焦行程:graph:zoomSweep 全局搜索:search:+global 本地·Hammer:run:+hammer",
    OpticStudio:"局部优化:focus:^optimize Hammer:run:^hammer 全局优化:model:^global"
  },
  公差:{公差分析:"公差编辑:grid:+tolerance 装调补偿:tune:+compensator 复制约束:page:@transferLimits 灵敏度:graph:+sensitivity 蒙特卡洛:hist:doTolerance",数据:"计算记录:clock:recordsBtn 多图报告:grid:@reportLayout"},
  照明:{照明:"光源探测:psf:~illuminate 鬼像路径:lens:~ghosts 前向散射:spot:/scatter 偏振光瞳:wave:/jones",原生追迹:"矩形探测器:grid:^detector 实光线:spot:^spot"},
  设计库:{镜头:"双高斯样例:lens:example Zemax样例:open:zemaxLibrary 搜索结构:search:~search OS项目:page:~reference",材料与膜系:"玻璃目录:glass:@chooseGlass 色散:graph:/glass_dispersion 内透射率:graph:/internal_transmission 镀膜光谱:wave:/coating_spectrum 镀膜角度:fan:/coating_angle"},
  工具:{扩展:"OpticStudio:lens:nativeSettings 原生目录:grid:^catalog 插件管理:plugin:!plugins 运行插件:run:pluginRun 工具权限:tune:!tools",计算:"计算记录:clock:@recordsBtn 后台任务详情:clock:jobDetailsMenu 多图报告:page:@reportLayout"},
  窗口:{布局:"平铺:window:@arrange 层叠:glass:cascade 全部收起:export:hideAll 全部还原:window:restoreAll 左右对照:grid:compareWindows 快照导出:export:exportSnapshots 保存布局:save:saveWindowLayout 恢复布局:open:restoreWindowLayout 关闭全部:window:closeAll",显示:"系统参数:tune:systemPanel2 设计助手:model:@toggleAgent 全屏:focus:@fullScreen"},
  帮助:{工作台:"使用指南:page:guide 接口文档:open:docs 快捷键:grid:keysHelp"}
};
function buildRibbon() {
  for (const [name,groups] of Object.entries(ribbonPages)) {
    const tab = document.createElement("button");
    tab.textContent = name;
    $("tabs").insertBefore(tab,$("tabs").querySelector(".grow"));
    const page = document.createElement("div");
    page.className = "ribbonPage";
    $("ribbon").append(page);
    for (const [title,items] of Object.entries(groups)) {
      const group = document.createElement("section");
      page.append(group);
      for (const token of items.split(" ")) {
        const [label, glyph, cmd] = token.split(":");
        const button = document.createElement("button");
        button.innerHTML = icon(glyph);
        button.append(label.replace("·"," "));
        if ("@!$/+~^".includes(cmd[0])) {
          const value = cmd.slice(1);
          button.onclick = () => {
            switch(cmd[0]) {
              case "@":
                if ($(value).disabled) return status("请先执行计算。");
                return $(value).click();
              case "!": return settingsDialog(value);
              case "$": return switchSheet(value);
              case "/": return openAnalysis(value);
              case "+": return guard(() => openPlan(["tolerance","sensitivity","compensator"].includes(value) ? "tolerance":"optimize",value));
              case "~": return selectMode(value);
              case "^": $("nativeOp").value = value; $("nativeOp").onchange(); $("nativeSettings").click();
            }
          };
        } else button.id = cmd;
        group.append(button);
      }
      const caption = document.createElement("small");
      caption.textContent = title;
      group.append(caption);
    }
    tab.onclick = () => {
      for (const t of $("tabs").querySelectorAll("button")) t.classList.toggle("active", t === tab);
      for (const p of $("ribbon").children) p.hidden = p !== page;
      $("ribbon").scrollLeft = 0;
    };
    page.hidden = true;
    if (name === "分析") tab.click();
  }
}
// 常用分析与参数预设共用同一组实际输入控件，不保存镜头、面号或谱线索引。
const analysisPresetLabels={
  rings:"瞳面环数",grid:"FFT 采样",frequency:"空间频率 lp/mm",
  spotDistribution:"点列瞳采样",spotSampling:"点列采样密度",spotColor:"点列颜色",
  spotSymbols:"区分符号",spotReference:"点列参考",spotScale:"图格宽 μm",
  spotAiry:"Airy 圆",spotCompare:"OS Optics 同瞳复算",
  matrixReference:"矩阵参考",matrixDz:"离焦 mm",span:"离焦 ±mm",steps:"单侧步数",
  cutPoints:"截面点数",removeTilt:"去除倾斜与活塞",projection:"畸变参考",
  px:"Px",py:"Py",energy_reference:"共同像面参考",
};
function analysisPresetLabel(id) {
  return analysisPresetLabels[id]??engineeringInputs[id]?.[1]??id;
}
function analysisPresetControls(view) {
  const ids=["rings","grid","frequency",...({
    standard_spot:["spotDistribution","spotSampling","spotColor","spotSymbols","spotReference","spotScale","spotAiry","spotCompare"],
    spot_matrix:["matrixReference","matrixDz"], through_focus:["span","steps"],
    opd:["cutPoints","removeTilt"],zernike:["removeTilt"],field:["projection"],ray:["px","py"],
  }[view]??[])];
  if(energyViews.has(view)) ids.push("energy_reference");
  if(view.startsWith("wave_rms_")) ids.push("removeTilt");
  if(["wave_rms_focus","poly_focus_mtf","geometric_focus_mtf","focus_spots"].includes(view)) ids.push("span");
  if(["wave_rms_focus","poly_focus_mtf","geometric_focus_mtf"].includes(view)) ids.push("steps");
  for(const [id,[kind]] of Object.entries(engineeringInputs))
    if(Array.isArray(kind)?kind.includes(view):kind===view) ids.push(id);
  return ids;
}
function analysisPresetTitle(entry) {
  const option=[...$("view").options].find(o=>o.value===entry.view&&!o.hidden);
  return entry.view==="quality"&&entry.plot==="mtf"?"FFT MTF":
    entry.view==="quality"&&entry.plot==="spots"?"快速点列图预览":option?.text??entry.view;
}
function validateAnalysisPreset(entry) {
  const {view,plot,sampling}=entry;
  if(![...$("view").options].some(o=>o.value===view&&!o.hidden)||
    !["both","spots","mtf"].includes(plot)||view!=="quality"&&plot!=="both")
    throw Error("该分析入口在当前版本中不可用。");
  const ids=analysisPresetControls(view),values={};
  for(const id of ids) {
    if(!Object.hasOwn(sampling,id)) throw Error("缺少 "+analysisPresetLabel(id));
    const original=$(id), field=original.cloneNode(true), value=sampling[id];
    if(original.type==="checkbox") {
      if(typeof value!=="boolean") throw Error(analysisPresetLabel(id)+" 须为勾选状态。");
      values[id]=value;continue;
    }
    if(id==="spotSampling") field.min=values.spotDistribution==="uniform"?3:2;
    field.value=String(value);
    if(field.value!==String(value)||!field.value.trim()||!field.checkValidity()||
      field.type==="number"&&!Number.isFinite(field.valueAsNumber)||
      id==="frequency"&&!(field.valueAsNumber>0)||
      id==="matrixDz"&&!list(field.value).every(Number.isFinite))
      throw Error("请检查 "+analysisPresetLabel(id)+" 的值。");
    values[id]=field.value;
  }
  return {view,plot,sampling:values};
}
function captureAnalysisPreset() {
  const view=$("view").value,plot=view==="quality"?$("analysis").dataset.plot??"both":"both";
  const sampling=Object.fromEntries(analysisPresetControls(view).map(id=>[
    id,commonSamplingIds.includes(id)?windowSamplingValue(view,id):$(id).type==="checkbox"?$(id).checked:$(id).value
  ]));
  return validateAnalysisPreset({view,plot,sampling});
}
function applyAnalysisPreset(entry) {
  if(activeJob) throw Error("请先等待当前计算完成或取消任务。");
  const preset=validateAnalysisPreset(entry), current=read();
  const picks=["line","angle","footSurface","spotWave","spotField","spotRefWave","matrixConfig"];
  const selectedValues=Object.fromEntries(picks.map(id=>[id,$(id).value]));
  setWindowSampling(preset.view,preset.sampling);
  for(const [id,value] of Object.entries(preset.sampling)) {
    if(commonSamplingIds.includes(id))continue;
    if($(id).type==="checkbox") $(id).checked=value;
    else $(id).value=value;
  }
  updateSelectors(current);
  for(const id of picks)
    if([...$(id).options].some(o=>o.value===selectedValues[id])) $(id).value=selectedValues[id];
  $("view").value=preset.view;
  $("analysis").dataset.plot=preset.plot;
  if(Object.hasOwn(preset.sampling,"spotDistribution")) $("spotDistribution").oninput();
  analysisOptions();
  updateWindowSamplingStatus(null,true);
  if([...$("matrixConfig").options].some(o=>o.value===selectedValues.matrixConfig))
    $("matrixConfig").value=selectedValues.matrixConfig;
  activeAnalysis=null;
  $("standard").hidden=true;
  $("diagnostic").hidden=false;
  $("diagnostic").replaceChildren("常用分析参数已载入。核对当前镜头、谱线和视场后点击更新计算。");
  $("download").disabled=true;
  openWindow("analysis",analysisPresetTitle(preset));
  status("已载入 "+analysisPresetTitle(preset)+" 的参数，尚未计算。");
}

const analysisFavoritesKey="optic.analysisFavorites";
function readAnalysisFavorites() {
  return JSON.parse(localStorage.getItem(analysisFavoritesKey)||"[]");
}
function saveAnalysisFavorite() {
  const entry=captureAnalysisPreset(), favorites=readAnalysisFavorites();
  const index=favorites.findIndex(f=>f.view===entry.view&&f.plot===entry.plot);
  if(index<0) favorites.push(entry); else favorites[index]=entry;
  localStorage.setItem(analysisFavoritesKey,JSON.stringify(favorites));
  status((index<0?"已收藏 ":"已更新收藏参数 ")+analysisPresetTitle(entry));
}
function showAnalysisDirectory(favoritesOnly=false) {
  const panel=info(favoritesOnly?"常用分析":"分析目录"), favoriteList=document.createElement("div");
  const error=document.createElement("p");error.className="error";
  function drawFavorites() {
    const favorites=readAnalysisFavorites();
    favoriteList.replaceChildren();
    const heading=document.createElement("h3");
    heading.textContent="常用分析 · "+favorites.length+" 项";
    favoriteList.append(heading);
    if(!favorites.length) favoriteList.append("尚无收藏。可在分析窗口点击收藏 / 更新参数。");
    favorites.forEach((entry,i)=>{
      const summary=document.createElement("small");
      summary.textContent=Object.entries(entry.sampling).map(([id,value])=>
        analysisPresetLabel(id)+" "+(typeof value==="boolean"?(value?"是":"否"):value)).join(" · ");
      favoriteList.append(bar(analysisPresetTitle(entry),
        control("载入参数",notice(error,()=>{
          applyAnalysisPreset(entry);
          $("workspaceInfo").close();
        })),
        control("移除",notice(error,()=>{
          const remaining=readAnalysisFavorites();remaining.splice(i,1);
          localStorage.setItem(analysisFavoritesKey,JSON.stringify(remaining));
          drawFavorites();
        }))),summary);
    });
  }
  panel.append(favoriteList,error);
  drawFavorites();
  if(favoritesOnly)return;
  const query=document.createElement("input");
  query.placeholder="搜索名称或关键词";
  const list=document.createElement("div");
  list.className="catalog";
  panel.append(query,list);
  for(const option of $("view").options) {
    if(option.hidden)continue;
    const btn=control(option.text,()=>{$("workspaceInfo").close();openAnalysis(option.value);});
    list.append(btn);
  }
  query.oninput=()=>{
    for(const b of list.children)b.hidden=!b.textContent.toLowerCase().includes(query.value.trim().toLowerCase());
  };
  query.focus();
}

function setupRibbon() {
  $("layout2").onclick = () => openLayout(false);
  $("layout3").onclick = () => openLayout(true);
  $("spotsView").onclick = () => openAnalysis("standard_spot");
  $("mtfView").onclick = () => openAnalysis("quality","mtf");
  $("analysisList").onclick=()=>showAnalysisDirectory();
  $("favoriteAnalysisList").onclick=()=>showAnalysisDirectory(true);
  $("favoriteAnalysis").onclick=()=>guard(saveAnalysisFavorite);
  $("history").onclick = versionDialog;
  $("agentSettings").onclick = $("preferences").onclick = () => settingsDialog("model");
  $("zoomSweep").onclick=()=>guard(zoomDialog);
  $("recordsBtn").onclick = showRecords;
  $("jobDetailsMenu").onclick=showJobDetails;
  $("pluginRun").onclick = () => settingsDialog("plugins");
  $("systemPanel").onclick = $("systemPanel2").onclick = $("expandTable").onclick = () => {
    $("editor").classList.remove("collapsed");
    $("epd").closest("details").open=true;
    $("apertureType").focus();
  };
  $("collapse").onclick = () => $("editor").classList.add("collapsed");
  $("sampling").onclick = () => { $("editor").classList.remove("collapsed"); $("rings").closest("details").open=true; $("rings").focus(); };
  $("toggleAgent").onclick = () => {
    if (!$("assistant").hidden && chatModes.includes($("mode").value)) return showSide(false);
    selectMode(candidate ? "continue" : $("mode").value === "design" ? "design" : "agent");
    $("args").focus();
  };
  for (const mode of ["optimize","tolerance"]) {
    $(mode === "optimize" ? "doOptimize":"doTolerance").onclick = () => guard(() => {
      if (!savedPlans.has(mode)) return openPlan(mode);
      const plan=JSON.parse(savedPlans.get(mode));
      if(mode==="optimize" && !hasDesignVariables(plan)) return openPlan(mode);
      return run(mode,plan);
    });
  }
  $("example").onclick = () => guard(async () => {
    const sample = await request("examples/double-gauss");
    if (!confirmProjectReplacement("载入双高斯样例")) return;
    rememberBeforeProjectReplacement();
    clearPlans(); clearChat(true);
    lens = sample;
    selected = 0;
    resetResults(); editor(); updateMode();
    status("已载入双高斯样例");
    markProjectSaved(undefined,true);
  });
  $("docs").onclick = () => window.open("/docs","_blank","noopener");
  $("guide").onclick = () => info("顺序光学设计").append(
    "填写镜面的曲率半径、轴向间隔和面后介质。平面半径留空，最后一个间隔为像距。介质支持数值、各谱线折射率列表或目录牌号。\n\n视场从 0° 递增，波长以 nm 输入，列表用逗号分隔。\n\n点击追迹查看光路。分析目录包含全部像差、衍射和偏振工具。保留副窗可对照当前结果。\n\n在优化中指定变量和评价函数。澄光可按锁定方案优化，采用后才会更改设计。");
  $("keysHelp").onclick = () => settingsDialog("shortcuts");
  $("fullScreen").onclick = () => guard(() => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());
}

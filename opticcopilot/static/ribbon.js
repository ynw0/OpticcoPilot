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
    工程:"新建设计:add:@new 打开工程:open:@loadProject 保存工程:save:saveProject 打开工程包:open:projectPackageOpen 导出工程包:export:projectPackageExport 会话归档:save:projectWorkspaceExport 恢复草稿:clock:projectRecovery 版本管理:clock:@history",
    镜头数据:"打开镜头:open:open 保存镜头:save:save 导入ZMX/ZAR/ZIP:page:readZmx 导出ZMX:export:writeZmx OS导入:glass:importOs",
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
    惠更斯:"PSF·/MTF:psf:/huygens 离焦·MTF:graph:/huygens_focus_mtf 视场·MTF:graph:/huygens_field_mtf",
    像差:"像质诊断:search:diagnoseDesign 逐面贡献:grid:/seidel 色焦移:graph:/axial_color 光线像差:fan:/fans 场曲畸变:graph:/field 纵向像差:fan:/longitudinal 波前图:wave:/opd Zernike:wave:/zernike 逐面光线:grid:/ray",
    波前:"全视场像差:grid:/full_field 干涉图:wave:/interferogram 傅科分析:psf:/foucault 对比度损失:graph:/contrast_loss",
    更多:"分析目录:search:analysisList 分析预设:save:analysisPresets 常用分析:spot:favoriteAnalysisList 近轴核对:focus:compare",
    计算:"更新:run:@run 导出结果:export:@download"
  },
  优化:{
    手动调整:"联合调焦:focus:focus 滑块调整:tune:tune 玻璃替换:glass:replaceGlass 候选档案:page:candidateArchive",
    自动优化:"优化向导:tune:meritWizard 像质与制造:tune:+wizard 多重结构:glass:+configurations 评价函数:grid:+merit 变量编辑:tune:+optimize 执行优化:run:doOptimize 多方案比较:grid:candidateStudy 正交下降:tune:+orthogonal 参数扫描:graph:+scan 变焦行程:graph:zoomSweep 全局搜索:search:+global 本地·Hammer:run:+hammer",
    OpticStudio:"局部优化:focus:^optimize Hammer:run:^hammer 全局优化:model:^global"
  },
  公差:{公差分析:"公差编辑:grid:+tolerance 装调补偿:tune:+compensator 复制约束:page:@transferLimits 灵敏度:graph:+sensitivity 蒙特卡洛:hist:doTolerance",数据:"计算记录:clock:recordsBtn 多图报告:grid:@reportLayout"},
  照明:{照明:"光源探测:psf:~illuminate 鬼像路径:lens:~ghosts 前向散射:spot:/scatter 偏振光瞳:wave:/jones",原生追迹:"矩形探测器:grid:^detector 实光线:spot:^spot"},
  设计库:{镜头:"双高斯样例:lens:example Zemax样例:open:zemaxLibrary 搜索结构:search:~search OS项目:page:~reference",材料与膜系:"玻璃目录:glass:glassCatalog 色散:graph:/glass_dispersion 内透射率:graph:/internal_transmission 镀膜光谱:wave:/coating_spectrum 镀膜角度:fan:/coating_angle"},
  工具:{扩展:"ZOS-API对照:trace:zosCompare OpticStudio:lens:nativeSettings 原生目录:grid:^catalog 插件管理:plugin:!plugins 运行插件:run:pluginRun 工具权限:tune:!tools",计算:"计算记录:clock:@recordsBtn 后台任务详情:clock:jobDetailsMenu 离线记录:open:offlineRecordsMenu 多图报告:page:@reportLayout"},
  窗口:{布局:"平铺:window:@arrange 层叠:glass:cascade 全部收起:export:hideAll 全部还原:window:restoreAll 左右对照:grid:compareWindows 快照导出:export:exportSnapshots 快照导入:open:importSnapshots 保存布局:save:saveWindowLayout 恢复布局:open:restoreWindowLayout 关闭全部:window:closeAll",显示:"系统参数:tune:systemPanel2 设计助手:model:@toggleAgent 全屏:focus:@fullScreen"},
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
  zernBasis:"Zernike 制式",zernTerms:"拟合项数",zernMask:"遮拦比 ε",zernScan:"视场方向",zernPoints:"扫描点数（0 原场点）",
  field_shape:"场形",x_points:"X 场点数",y_points:"Y 场点数",half_x:"X 半宽（° 或物高 mm，0 最大场）",
  half_y:"Y 半宽（° 或物高 mm，0 最大场）",fit_terms:"Standard 拟合项数",term:"指定 Z 项",
  cutPoints:"截面点数",removeTilt:"去除倾斜与活塞",projection:"畸变参考",
  px:"Px",py:"Py",energy_reference:"共同像面参考",
};
function analysisPresetLabel(id) {
  return analysisPresetLabels[id]??engineeringInputs[id]?.[1]??waveInputs[id]?.[1]??id;
}
function analysisPresetControls(view) {
  if(waveViews.has(view))return [...windowSamplingKeys(view),"removeTilt",...waveParameterKeys(view)];
  const sampling=huygensViews.includes(view)?windowSamplingKeys(view):commonSamplingIds;
  const ids=[...sampling,...({
    standard_spot:["spotDistribution","spotSampling","spotColor","spotSymbols","spotReference","spotScale","spotAiry","spotCompare"],
    spot_matrix:["matrixReference","matrixDz"], through_focus:["span","steps"],
    opd:["cutPoints","removeTilt"],zernike:["removeTilt",...Object.values(zernControls)],field:["projection"],ray:["px","py"],
    full_field:["removeTilt",...fullFieldControls],
  }[view]??[])];
  if(energyViews.has(view)) ids.push("energy_reference");
  if(view.startsWith("wave_rms_")) ids.push("removeTilt");
  if(["wave_rms_focus","poly_focus_mtf","geometric_focus_mtf","huygens_focus_mtf","focus_spots"].includes(view)) ids.push("span");
  if(["wave_rms_focus","poly_focus_mtf","geometric_focus_mtf","huygens_focus_mtf"].includes(view)) ids.push("steps");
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
  const {view,plot}=entry;
  let sampling=entry.sampling;
  if(![...$("view").options].some(o=>o.value===view&&!o.hidden)||
    !["both","spots","mtf"].includes(plot)||view!=="quality"&&plot!=="both")
    throw Error("该分析入口在当前版本中不可用。");
  const ids=analysisPresetControls(view),values={};
  if(view==="interferogram")sampling={...pupilDefaults,...sampling};
  if(view==="zernike" && !Object.hasOwn(sampling,"zernBasis"))
    sampling={zernBasis:"osa",zernTerms:"28",zernMask:"0",zernScan:"single",zernPoints:"0",...sampling};
  for(const id of ids) {
    if(!Object.hasOwn(sampling,id) && ((view==="huygens" && id.startsWith("huygens_")) ||
        (view==="vignetting" && ["pupil_refinements","pupil_area_tolerance"].includes(id)))){
      values[id]=String(engineeringInputs[id][2]);continue;
    }
    if(!Object.hasOwn(sampling,id)) throw Error("缺少 "+analysisPresetLabel(id));
    const original=$(id), field=original.cloneNode(true), value=sampling[id];
    if(original.type==="checkbox") {
      if(typeof value!=="boolean") throw Error(analysisPresetLabel(id)+" 须为勾选状态。");
      values[id]=value;continue;
    }
    if(view==="contrast_loss"&&id==="frequency")field.step="any";
    if(id==="spotSampling") field.min=values.spotDistribution==="uniform"?3:2;
    field.value=String(value);
    if(field.value!==String(value)||!field.value.trim()||!field.checkValidity()||
      field.type==="number"&&!Number.isFinite(field.valueAsNumber)||
      id==="frequency"&&view!=="contrast_loss"&&!(field.valueAsNumber>0)||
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
  const preset=validateAnalysisPreset(entry), current=read();
  invalidateLiveAnalysis("常用分析参数已载入");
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
  if(!staleLiveAnalysis){
    $("standard").hidden=true;
    $("diagnostic").hidden=false;
    $("diagnostic").replaceChildren("常用分析参数已载入。核对当前镜头、谱线和视场后点击更新计算。");
    $("analysisValidity").textContent="待更新";
  }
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

function analysisPresetLibrary() {
  const panel=info("分析参数预设库"), query=document.createElement("input"),
    list=document.createElement("div"), editorPanel=document.createElement("div"),
    count=document.createElement("output"), error=document.createElement("p");
  error.className="error";query.placeholder="搜索预设或分析名称";
  const library=()=>preferences.analysisPresets;
  function save(items) {storePreferences({analysisPresets:items});}
  const parameters=entry=>({view:entry.view,plot:entry.plot,sampling:entry.sampling});
  function titleOf(entry) {return analysisPresetTitle(parameters(entry));}
  function draw() {
    list.replaceChildren();
    const q=query.value.trim().toLocaleLowerCase();
    const matches=library().map((entry,index)=>({entry,index})).filter(({entry})=>
      (entry.name+" "+titleOf(entry)).toLocaleLowerCase().includes(q));
    count.textContent="匹配 "+matches.length+" / "+library().length+" 条";
    if(!matches.length) list.append("没有匹配的预设。");
    for(const {entry,index} of matches) {
      list.append(bar(reportElement("strong",entry.name),titleOf(entry),
        control("应用",notice(error,()=>{
          applyAnalysisPreset(parameters(entry));
          $("workspaceInfo").close();
        })),
        control("编辑参数",notice(error,()=>edit(entry,index))),
        control("另存副本",notice(error,()=>edit(entry,-1,entry.name+" 副本"))),
        control("删除",notice(error,()=>{
          if(!confirm("删除分析预设「"+entry.name+"」？")) return;
          save(library().filter((_,i)=>i!==index));
          editorPanel.replaceChildren();draw();
        }))));
    }
  }
  function exportPresets() {
    const presets=library().map(entry=>({name:entry.name,...parameters(entry)}));
    download({format:"opticcopilot.analysis-presets/1",presets},"分析参数预设库");
  }
  const importPanel=document.createElement("div"), importFile=document.createElement("input");
  importFile.type="file";importFile.accept=".json,application/json";importFile.hidden=true;
  let importSerial=0;
  importFile.onchange=notice(error,async()=>{
    const file=importFile.files[0],version=++importSerial;
    importFile.value="";importPanel.replaceChildren();
    if(!file)return;
    const data=JSON.parse(await file.text());
    if(version!==importSerial||!panel.isConnected)return;
    if(data?.format!=="opticcopilot.analysis-presets/1"||!Array.isArray(data.presets))
      throw Error("不是本工作台导出的分析参数预设库。");
    const baseline=JSON.stringify(library()),existing=new Map(library().map((entry,i)=>[entry.name.toLocaleLowerCase(),i]));
    const inputNames=data.presets.map(entry=>typeof entry?.name==="string"?entry.name.trim().toLocaleLowerCase():"");
    const counts=new Map();
    for(const key of inputNames)counts.set(key,(counts.get(key)||0)+1);
    const choices=[];
    const describe=entry=>Object.entries(entry.sampling).map(([id,value])=>
      analysisPresetLabel(id)+"："+(typeof value==="boolean"?(value?"是":"否"):value)).join("；");
    importPanel.append(reportElement("h3","导入预览 · "+file.name),
      reportElement("p","只写入预设库，不装入当前分析或执行计算。冲突条目默认跳过；可逐条选择替换同名预设，或另存为不重复的名称。"));
    for(const [i,raw] of data.presets.entries()){
      const box=document.createElement("fieldset");
      try{
        const name=typeof raw?.name==="string"?raw.name.trim():"";
        if(!name||name.length>80)throw Error("预设名称须为 1 至 80 字。");
        if(!raw.sampling||typeof raw.sampling!=="object"||Array.isArray(raw.sampling))
          throw Error("缺少采样参数。");
        const entry={name,...validateAnalysisPreset(parameters(raw))},key=inputNames[i],match=existing.get(key);
        const conflict=match!==undefined,duplicate=counts.get(key)>1;
        const choice=document.createElement("select"),rename=document.createElement("input");
        choice.add(new Option("跳过（保留当前库）","skip"));
        choice.add(new Option(conflict?"替换同名预设":"以原名新增",conflict?"replace":"add"));
        choice.add(new Option("另存为新名称","rename"));
        choice.value=conflict||duplicate?"skip":"add";
        rename.placeholder="请输入新的预设名称";rename.maxLength=80;rename.hidden=true;
        choice.onchange=()=>{rename.hidden=choice.value!=="rename";if(!rename.hidden)rename.focus();};
        box.append(reportElement("legend",String(i+1)+" · "+name),
          reportElement("p",titleOf(entry)+" · "+describe(entry)),
          reportElement("p",(conflict?"本机已有同名预设。":"本机无同名预设。")+
            (duplicate?" 本文件中也有多条同名记录，须明确选择目标名称。":"")));
        if(conflict) {
          const original=library()[match];
          box.append(reportElement("p","当前同名预设："+titleOf(original)+" · "+describe(original)));
        }
        box.append(bar(choice,rename));
        choices.push({entry,key,choice,rename});
      }catch(e){
        box.append(reportElement("legend","第 "+(i+1)+" 条 · 未通过校验"),
          reportElement("p",e.message+"；此条不会导入。"));
      }
      importPanel.append(box);
    }
    if(!choices.length){importPanel.append("没有可导入的有效预设。");return;}
    importPanel.append(control("导入已选预设",notice(error,()=>{
      if(editorPanel.childElementCount)throw Error("请先保存或取消当前编辑中的预设。");
      if(JSON.stringify(library())!==baseline)throw Error("预设库已变化，请重新导入预览。");
      const next=[...library()],used=new Set(),selected=choices.filter(row=>row.choice.value!=="skip");
      if(!selected.length)throw Error("请先选择至少一条导入方式。");
      for(const {entry,key,choice,rename} of selected){
        const name=choice.value==="rename"?rename.value.trim():entry.name;
        if(!name||name.length>80)throw Error("预设名称须为 1 至 80 字："+entry.name);
        const target=name.toLocaleLowerCase();
        if(used.has(target))throw Error("多条导入记录的目标名称相同："+name);
        used.add(target);
        if(choice.value==="replace")next[existing.get(key)]={...entry,name};
        else{
          if(existing.has(target))throw Error("目标名称已存在，请另选名称或明确替换："+name);
          next.push({...entry,name});
        }
      }
      save(next);
      importPanel.replaceChildren(reportElement("p","已导入 "+selected.length+" 条预设，其余条目保留原状。"));
      draw();status("分析预设已导入，当前分析未改变");
    })),control("取消导入",()=>importPanel.replaceChildren()));
  });
  function edit(source,index=-1,name=source.name??"") {
    const entry=validateAnalysisPreset(parameters(source)), fields=new Map();
    editorPanel.replaceChildren();
    const nameInput=document.createElement("input"), title=document.createElement("label");
    nameInput.value=name;nameInput.maxLength=80;nameInput.placeholder="例如 高精度点列";
    title.append("预设名称",nameInput);
    editorPanel.append(reportElement("h3",index<0?"新建预设":"编辑预设"),title,
      reportElement("p","分析类型："+titleOf(entry)+"；处方、谱线、场点、面号及多重结构由当前工程选择。"));
    const plot=document.createElement("select");
    for(const [value,text] of [["both","追迹概览与 FFT MTF"],["spots","快速点列预览"],["mtf","FFT MTF"]])
      plot.add(new Option(text,value));
    plot.value=entry.plot;
    if(entry.view==="quality"){
      const label=document.createElement("label");label.append("显示内容",plot);editorPanel.append(label);
    }
    const controls=document.createElement("div");controls.className="controls";
    for(const id of analysisPresetControls(entry.view)){
      const original=$(id), input=original.cloneNode(true), label=document.createElement("label");
      input.removeAttribute("id");input.removeAttribute("hidden");input.disabled=false;
      if(input.type==="checkbox") input.checked=entry.sampling[id];
      else input.value=entry.sampling[id];
      const text=analysisPresetLabel(id);
      if(input.type==="checkbox") label.className="inline";
      label.append(text,input);controls.append(label);fields.set(id,input);
    }
    if(fields.has("spotSampling") && fields.has("spotDistribution")){
      const distribution=fields.get("spotDistribution"), sampling=fields.get("spotSampling");
      function range(){sampling.min=distribution.value==="uniform"?"3":"2";}
      distribution.onchange=range;range();
    }
    editorPanel.append(controls,bar(control("替换为当前分析设置",notice(error,()=>{
      edit(captureAnalysisPreset(),index,nameInput.value);
    })),control("取消编辑",()=>editorPanel.replaceChildren()),
      control("保存预设",notice(error,()=>{
        const name=nameInput.value.trim();
        if(!name || name.length>80) throw Error("请输入 1 至 80 字的预设名称。");
        if(library().some((item,i)=>i!==index && item.name.toLocaleLowerCase()===name.toLocaleLowerCase()))
          throw Error("已存在同名预设。");
        const sampling=Object.fromEntries([...fields].map(([id,input])=>
          [id,input.type==="checkbox"?input.checked:input.value]));
        const next={name,...validateAnalysisPreset({view:entry.view,plot:entry.view==="quality"?plot.value:entry.plot,sampling})};
        const items=[...library()];
        if(index<0) items.push(next);else items[index]=next;
        save(items);editorPanel.replaceChildren();query.value="";draw();
      }))));
    nameInput.focus();
  }
  query.oninput=draw;
  panel.append("预设保存在本浏览器，可为同一种分析建立多套命名参数。保存不改变当前设置；应用仅装入参数并打开分析窗，需手动点击更新计算。不会覆盖镜头、谱线、视场、面号及结构选择。",
    bar(query,count,control("清除筛选",()=>{query.value="";draw();}),
      control("从当前分析新建",notice(error,()=>edit(captureAnalysisPreset()))),
      control("导出预设库 JSON",notice(error,exportPresets)),
      control("导入预设库 JSON",()=>importFile.click())),
    list,error,editorPanel,importFile,importPanel);
  draw();
}

function setupRibbon() {
  $("projectPackageOpen").onclick=openProjectPackage;
  $("projectPackageExport").onclick=()=>guard(()=>exportProjectPackage());
  $("projectWorkspaceExport").onclick=()=>guard(()=>exportProjectPackage(true));
  $("importSnapshots").onclick = importSnapshotDialog;
  $("layout2").onclick = () => openLayout(false);
  $("layout3").onclick = () => openLayout(true);
  $("spotsView").onclick = () => openAnalysis("standard_spot");
  $("mtfView").onclick = () => openAnalysis("quality","mtf");
  $("analysisList").onclick=()=>showAnalysisDirectory();
  $("favoriteAnalysisList").onclick=()=>showAnalysisDirectory(true);
  $("favoriteAnalysis").onclick=()=>guard(saveAnalysisFavorite);
  $("analysisPresets").onclick = analysisPresetLibrary;
  $("history").onclick = versionDialog;
  $("candidateArchive").onclick=()=>candidateArchiveDialog();
  $("candidateStudy").onclick=()=>guard(candidateStudyDialog);
  $("diagnoseDesign").onclick=()=>guard(diagnosisDialog);
  $("meritWizard").onclick=()=>guard(startMeritWizard);
  $("archiveCandidate").onclick=()=>candidateArchiveDialog(true);
  $("agentSettings").onclick = $("preferences").onclick = () => settingsDialog("model");
  $("zoomSweep").onclick=()=>guard(zoomDialog);
  $("recordsBtn").onclick = showRecords;
  $("jobDetailsMenu").onclick=showJobDetails;
  $("offlineRecordsMenu").onclick=showOfflineCalculations;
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
      if(mode==="optimize" && (!hasDesignVariables(plan)||plan.variables?.some(v=>v.lower==null||v.upper==null))) return openPlan(mode);
      return run(mode,plan);
    });
  }
  $("example").onclick = () => guard(async () => {
    ensureProjectSwitchAllowed();
    const sample=await request("examples/double-gauss");
    await openProjectInTab(initialTabData(sample));
  });
  $("docs").onclick = () => window.open("/docs","_blank","noopener");
  $("guide").onclick = () => info("顺序光学设计").append(
    "填写镜面的曲率半径、轴向间隔和面后介质。平面半径留空，最后一个间隔为像距。介质支持数值、各谱线折射率列表或目录牌号。\n\n视场从 0° 递增，波长以 nm 输入，列表用逗号分隔。\n\n点击追迹查看光路。分析目录包含全部像差、衍射和偏振工具。保留副窗可对照当前结果。\n\n在优化中指定变量和评价函数。澄光可按锁定方案优化，采用后才会更改设计。");
  $("keysHelp").onclick = () => settingsDialog("shortcuts");
  $("fullScreen").onclick = () => guard(() => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());
}

"use strict";

// 多彩光学图标（参考 Zemax OpticStudio 功能区视觉语义）
const multicolorIcons = {
  lens: '<path d="M12 3Q5.5 16 12 29Q18.5 16 12 3Z" fill="#bae6fd" stroke="#0369a1" stroke-width="1.6"/>'
    + '<path d="M2 16H30" stroke="#94a3b8" stroke-dasharray="2.5 2.5" stroke-width="1.3"/>'
    + '<path d="M2 7H11L29 22" stroke="#f59e0b" stroke-width="1.8" stroke-linecap="round"/>'
    + '<path d="M2 25H11L29 10" stroke="#0284c7" stroke-width="1.8" stroke-linecap="round"/>',
  cube: '<path d="M16 3L28 9.5V22.5L16 29L4 22.5V9.5Z" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.6" stroke-linejoin="round"/>'
    + '<path d="M4 9.5L16 16L28 9.5M16 16V29" stroke="#0369a1" stroke-width="1.5"/>'
    + '<path d="M16 3L28 9.5L16 16L4 9.5Z" fill="#7dd3fc" fill-opacity=".45"/>',
  spot: '<rect x="3" y="3" width="26" height="26" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.4"/>'
    + '<circle cx="9.5" cy="9.5" r="2.2" fill="#2563eb"/><circle cx="16" cy="9.5" r="2.2" fill="#2563eb"/><circle cx="22.5" cy="9.5" r="2.2" fill="#2563eb"/>'
    + '<circle cx="9.5" cy="16" r="2.2" fill="#16a34a"/><circle cx="16" cy="16" r="2.4" fill="#16a34a"/><circle cx="22.5" cy="16" r="2.2" fill="#16a34a"/>'
    + '<circle cx="9.5" cy="22.5" r="2.2" fill="#dc2626"/><circle cx="16" cy="22.5" r="2.2" fill="#dc2626"/><circle cx="22.5" cy="22.5" r="2.2" fill="#dc2626"/>',
  graph: '<path d="M4 4V27H29" stroke="#475569" stroke-width="1.7" stroke-linecap="round"/>'
    + '<path d="M6 7Q14 20 28 24" stroke="#0d9488" stroke-width="2" fill="none" stroke-linecap="round"/>'
    + '<path d="M6 7Q16 13 28 19" stroke="#f59e0b" stroke-width="1.7" stroke-dasharray="3 2" fill="none" stroke-linecap="round"/>',
  psf: '<circle cx="16" cy="16" r="11" fill="#ede9fe" stroke="#7c3aed" stroke-width="1.5"/>'
    + '<circle cx="16" cy="16" r="7" fill="#ddd6fe" stroke="#6d28d9" stroke-width="1.5"/>'
    + '<circle cx="16" cy="16" r="3.2" fill="#4f46e5"/>',
  fan: '<path d="M3 16H29M16 3V29" stroke="#94a3b8" stroke-width="1.3"/>'
    + '<path d="M4 26Q15 4 28 8" stroke="#0d9488" stroke-width="1.9" fill="none" stroke-linecap="round"/>'
    + '<path d="M4 7Q15 28 28 24" stroke="#e11d48" stroke-width="1.7" fill="none" stroke-linecap="round"/>',
  wave: '<circle cx="16" cy="16" r="11.5" fill="url(#wGrad)" stroke="#4f46e5" stroke-width="1.5"/>'
    + '<path d="M7 18Q12 10 17 15T26 13" stroke="#fff" stroke-width="1.7" fill="none" stroke-linecap="round"/>'
    + '<path d="M8 22Q14 15 19 19T25 18" stroke="#a5f3fc" stroke-width="1.4" fill="none" stroke-linecap="round"/>'
    + '<defs><linearGradient id="wGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#818cf8"/><stop offset="50%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#34d399"/></linearGradient></defs>',
  grid: '<rect x="3" y="5" width="26" height="22" rx="2" fill="#f8fafc" stroke="#3b82f6" stroke-width="1.6"/>'
    + '<rect x="3" y="5" width="26" height="6" fill="#dbeafe" stroke="#3b82f6" stroke-width="1.3"/>'
    + '<path d="M3 19H29M11 11V27M21 11V27" stroke="#93c5fd" stroke-width="1.3"/>',
  page: '<path d="M7 3H20L26 9V29H7Z" fill="#f8fafc" stroke="#2563eb" stroke-width="1.6" stroke-linejoin="round"/>'
    + '<path d="M19 3V10H26" fill="#dbeafe" stroke="#2563eb" stroke-width="1.4" stroke-linejoin="round"/>'
    + '<path d="M11 15H22M11 20H20M11 24H17" stroke="#0d9488" stroke-width="1.6" stroke-linecap="round"/>',
  save: '<path d="M4 4H23L28 9V28H4Z" fill="#dbeafe" stroke="#1d4ed8" stroke-width="1.6" stroke-linejoin="round"/>'
    + '<rect x="9" y="4" width="12" height="9" fill="#fff" stroke="#1d4ed8" stroke-width="1.4"/>'
    + '<rect x="9" y="18" width="14" height="10" fill="#fff" stroke="#2563eb" stroke-width="1.4"/>',
  open: '<path d="M3 25V7H12L15 11H27V16" fill="#fef3c7" stroke="#d97706" stroke-width="1.6" stroke-linejoin="round"/>'
    + '<path d="M3 25L8 15H29L24 25Z" fill="#fde68a" stroke="#b45309" stroke-width="1.6" stroke-linejoin="round"/>',
  export: '<path d="M16 4V20M10 14L16 20L22 14" stroke="#0284c7" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    + '<path d="M5 20V27H27V20" stroke="#0f766e" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
  focus: '<path d="M4 11V4H11M21 4H28V11M28 21V28H21M11 28H4V21" stroke="#0284c7" stroke-width="1.8" stroke-linecap="round"/>'
    + '<circle cx="16" cy="16" r="5" fill="#fef3c7" stroke="#d97706" stroke-width="1.6"/>'
    + '<circle cx="16" cy="16" r="1.8" fill="#b45309"/>',
  tune: '<path d="M4 8H28M4 16H28M4 24H28" stroke="#94a3b8" stroke-width="1.6" stroke-linecap="round"/>'
    + '<rect x="11" y="5" width="6" height="6" rx="1.5" fill="#f59e0b" stroke="#b45309" stroke-width="1.3"/>'
    + '<rect x="19" y="13" width="6" height="6" rx="1.5" fill="#0d9488" stroke="#0f766e" stroke-width="1.3"/>'
    + '<rect x="7" y="21" width="6" height="6" rx="1.5" fill="#2563eb" stroke="#1d4ed8" stroke-width="1.3"/>',
  run: '<circle cx="16" cy="16" r="12" fill="#dcfce7" stroke="#16a34a" stroke-width="1.7"/>'
    + '<path d="M13 10.5L22.5 16L13 21.5Z" fill="#15803d"/>',
  glass: '<path d="M4 10L16 4L28 10L16 16Z" fill="#bae6fd" stroke="#0284c7" stroke-width="1.5" stroke-linejoin="round"/>'
    + '<path d="M4 16L16 22L28 16" stroke="#0d9488" stroke-width="1.7" stroke-linejoin="round" fill="none"/>'
    + '<path d="M4 22L16 28L28 22" stroke="#7c3aed" stroke-width="1.7" stroke-linejoin="round" fill="none"/>',
  hist: '<path d="M4 4V28H29" stroke="#475569" stroke-width="1.6" stroke-linecap="round"/>'
    + '<rect x="7" y="17" width="4.5" height="10" rx="1" fill="#38bdf8"/>'
    + '<rect x="14" y="8" width="4.5" height="19" rx="1" fill="#f43f5e"/>'
    + '<rect x="21" y="13" width="4.5" height="14" rx="1" fill="#f59e0b"/>',
  window: '<rect x="3" y="4" width="26" height="23" rx="2.5" fill="#f8fafc" stroke="#334155" stroke-width="1.6"/>'
    + '<rect x="3" y="4" width="26" height="6" rx="1.5" fill="#3b82f6"/>'
    + '<path d="M15 10V27" stroke="#94a3b8" stroke-width="1.4"/>',
  clock: '<circle cx="16" cy="16" r="11.5" fill="#f0f9ff" stroke="#0284c7" stroke-width="1.6"/>'
    + '<path d="M16 9V16.5L21.5 19.5" stroke="#d97706" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  add: '<circle cx="16" cy="16" r="12" fill="#dbeafe" stroke="#2563eb" stroke-width="1.6"/>'
    + '<path d="M16 9V23M9 16H23" stroke="#1d4ed8" stroke-width="2.2" stroke-linecap="round"/>',
  search: '<circle cx="14" cy="14" r="8.5" fill="#ecfeff" stroke="#0891b2" stroke-width="1.8"/>'
    + '<path d="M20.5 20.5L28 28" stroke="#0e7490" stroke-width="2.4" stroke-linecap="round"/>',
  person: '<circle cx="16" cy="10" r="5" fill="#e0e7ff" stroke="#4f46e5" stroke-width="1.6"/>'
    + '<path d="M6 27Q6 18 16 18T26 27Z" fill="#c7d2fe" stroke="#4f46e5" stroke-width="1.6"/>',
  plugin: '<path d="M11 4V10M21 4V10" stroke="#7c3aed" stroke-width="2" stroke-linecap="round"/>'
    + '<path d="M7 10H25V14Q25 22 16 22T7 14Z" fill="#ede9fe" stroke="#6d28d9" stroke-width="1.6"/>'
    + '<path d="M16 22V29" stroke="#6d28d9" stroke-width="2" stroke-linecap="round"/>',
  model: '<path d="M6 8L16 16L6 24M16 16L26 7M16 16L26 25" stroke="#818cf8" stroke-width="1.7"/>'
    + '<circle cx="6" cy="8" r="2.6" fill="#06b6d4"/><circle cx="6" cy="24" r="2.6" fill="#10b981"/>'
    + '<circle cx="26" cy="7" r="2.6" fill="#f59e0b"/><circle cx="26" cy="25" r="2.6" fill="#ec4899"/>'
    + '<circle cx="16" cy="16" r="3.6" fill="#4f46e5"/>',
  trace: '<path d="M3 10H13L29 22M3 22H13L29 10" stroke="#0ea5e9" stroke-width="1.8" stroke-linecap="round"/>'
    + '<path d="M13 4V28" stroke="#f59e0b" stroke-width="2" stroke-dasharray="3 2"/>'
    + '<circle cx="21" cy="16" r="3" fill="#10b981"/>',
  rms: '<path d="M4 22H8Q11 22 13 11Q16 2 19 11Q21 22 24 22H28" stroke="#2563eb" stroke-width="1.9" fill="none" stroke-linecap="round"/>'
    + '<path d="M10 26H22M10 26L13 24M10 26L13 28M22 26L19 24M22 26L19 28" stroke="#0f766e" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
  energy: '<path d="M4 4V27H29" stroke="#475569" stroke-width="1.7" stroke-linecap="round"/>'
    + '<path d="M6 26Q8 10 13 8.5T28 7" stroke="#2563eb" stroke-width="2" fill="none" stroke-linecap="round"/>'
    + '<path d="M6 26Q10 15 16 12T28 10.5" stroke="#10b981" stroke-width="1.6" stroke-dasharray="2.5 2" fill="none" stroke-linecap="round"/>',
  image: '<rect x="3" y="5" width="26" height="22" rx="2.5" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.6"/>'
    + '<circle cx="11" cy="12" r="2.6" fill="#f59e0b"/>'
    + '<path d="M4 24L11 16L17 21L22 14L28 24Z" fill="#0d9488" fill-opacity=".75" stroke="#0f766e" stroke-width="1.2" stroke-linejoin="round"/>',
  fiber: '<path d="M3 7L15 16M3 16H15M3 25L15 16" stroke="#2563eb" stroke-width="1.8" stroke-linecap="round"/>'
    + '<rect x="15" y="11" width="13" height="10" rx="1.5" fill="#e0f2fe" stroke="#1e3a8a" stroke-width="1.7"/>'
    + '<path d="M18 16H25" stroke="#06b6d4" stroke-width="2" stroke-linecap="round"/>',
  polar: '<rect x="3" y="3" width="26" height="26" rx="3" fill="#f8fafc" stroke="#64748b" stroke-width="1.4"/>'
    + '<path d="M16 5V27M5 16H27" stroke="#94a3b8" stroke-width="1.3"/>'
    + '<path d="M23.5 16A7.5 7.5 0 1 1 20.5 10" stroke="#2563eb" stroke-width="1.9" fill="none" stroke-linecap="round"/>'
    + '<path d="M19.5 6.5L22.5 11L17.5 11.5Z" fill="#2563eb"/>',
  surface: '<rect x="3" y="3" width="26" height="26" rx="3" fill="#f8fafc" stroke="#64748b" stroke-width="1.4"/>'
    + '<path d="M12 6Q6.5 16 12 26" stroke="#0369a1" stroke-width="2.1" fill="none" stroke-linecap="round"/>'
    + '<path d="M23 6V26" stroke="#64748b" stroke-width="1.5" stroke-dasharray="3 2.5"/>'
    + '<path d="M11 11H21M10 16H21M11 21H21" stroke="#3b82f6" stroke-width="1.4" stroke-linecap="round"/>',
  coating: '<path d="M5 24Q16 17 27 24" stroke="#0284c7" stroke-width="2.4" fill="none" stroke-linecap="round"/>'
    + '<path d="M5 18Q16 11 27 18" stroke="#10b981" stroke-width="2.2" fill="none" stroke-linecap="round"/>'
    + '<path d="M5 12Q16 5 27 12" stroke="#f59e0b" stroke-width="2.1" fill="none" stroke-linecap="round"/>',
  stray: '<rect x="3" y="3" width="26" height="26" rx="3" fill="#eff6ff" stroke="#3b82f6" stroke-width="1.4"/>'
    + '<path d="M6 26L26 6M16 5V27M5 16H27" stroke="#60a5fa" stroke-width="1.5" stroke-linecap="round"/>'
    + '<circle cx="16" cy="16" r="4" fill="#f59e0b" stroke="#fff" stroke-width="1.5"/>'
    + '<circle cx="22" cy="10" r="2.2" fill="#38bdf8"/>',
  drawing: '<path d="M12 5Q7 16 12 27Q17 16 12 5Z" fill="#dbeafe" stroke="#1d4ed8" stroke-width="1.6"/>'
    + '<path d="M20 6H27V26H20" stroke="#475569" stroke-width="1.5" fill="none"/>'
    + '<path d="M6 16H26" stroke="#94a3b8" stroke-width="1.2" stroke-dasharray="2.5 2"/>'
    + '<path d="M20 11H24M20 21H24" stroke="#0d9488" stroke-width="1.6" stroke-linecap="round"/>',
};

function icon(key) {
  const body = multicolorIcons[key] || multicolorIcons.page;
  return '<svg viewBox="0 0 32 32" aria-hidden="true" fill="none">' + body + '</svg>';
}

// Zemax OpticStudio 风格功能区：按文件、设置、分析、优化、公差、数据库、工具与帮助归类，所有入口均接入真实功能。
const ribbonTabs = [
  {
    name: "文件", tone: "setup",
    groups: {
      工程: [
        "新建设计:add:@new", "打开工程:open:@loadProject", "保存工程:save:saveProject",
        { label: "工程包与归档", glyph: "open", items: [
          "打开工程包:open:projectPackageOpen", "导出工程包:export:projectPackageExport",
          "会话归档:save:projectWorkspaceExport",
          "---",
          "恢复草稿:clock:projectRecovery", "版本管理:clock:@history"
        ]}
      ],
      镜头数据: [
        "打开镜头:open:open", "保存镜头:save:save", "插入镜头:add:insertLens",
        "导入 ZMX/ZAR:page:readZmx", "导出 ZMX:export:writeZmx", "OS 导入:glass:importOs"
      ],
      导出与报告: [
        "像质 CSV:export:exportCsv", "多图报告:grid:reportLayout", "导出结果:export:@download"
      ]
    }
  },
  {
    name: "设置", tone: "setup",
    groups: {
      系统: [
        "系统选项:tune:systemPanel", "计算采样:spot:sampling",
        "分析引擎:tune:!engine", "系统设置:tune:!model"
      ],
      编辑器: [
        "面属性:lens:@properties", "视场数据:grid:$fields", "波长数据:wave:$waves",
        "拾取求解:tune:@solve", "求解报告:page:solveReport", "结构编辑:lens:structureEdit", "翻转镜组:lens:reverseElements", "镜头缩放:lens:scaleLens"
      ],
      视图: [
        "二维布局:lens:layout2", "三维布局:cube:layout3"
      ],
      诊断: [
        "系统摘要:page:$summary", "像质诊断:search:diagnoseDesign", "近轴核对:focus:compare"
      ],
      窗口: [
        "平铺窗口:window:@arrange", "左右对照:grid:compareWindows",
        { label: "窗口布局", glyph: "window", items: [
          "层叠窗口:glass:cascade", "全部收起:export:hideAll", "全部还原:window:restoreAll",
          "---",
          "保存布局:save:saveWindowLayout", "恢复布局:open:restoreWindowLayout", "关闭全部:window:closeAll"
        ]},
        { label: "快照管理", glyph: "save", items: [
          "导出快照:export:exportSnapshots", "导入快照:open:importSnapshots"
        ]}
      ],
      结构: [
        "多重结构:glass:+configurations", "变焦行程:graph:zoomSweep"
      ]
    }
  },
  {
    name: "分析", tone: "analysis",
    groups: {
      成像质量: [
        { label: "光线迹点", glyph: "spot", items: [
          "逐面光线数据:grid:/ray", "光线像差扇形图:fan:/fans",
          "---",
          "标准点列图:spot:spotsView", "离焦点列图:spot:/focus_spots",
          "点列图矩阵:grid:/spot_matrix", "镜面足迹:spot:/footprint",
          "---",
          "光学基点:focus:/cardinal_points", "入瞳与工作 F/#:focus:/working_fno",
          "---",
          "有效入瞳与渐晕:spot:/vignetting", "物方光锥:fan:/object_cone",
          "入射角与瞳高:graph:/angle_height", "光瞳像差:fan:/pupil", "Y–Ybar 近轴图:graph:/yybar"
        ]},
        { label: "像差分析", glyph: "fan", items: [
          "光线像差扇形图:fan:/fans", "光程差图 (OPD):wave:/opd", "全视场像差:grid:/full_field",
          "---",
          "场曲与畸变:graph:/field", "网格畸变:grid:/grid_distortion",
          "纵向像差:fan:/longitudinal", "色焦移:graph:/axial_color",
          "相对照度 / 垂轴色差:graph:/field_survey",
          "---",
          "赛德尔逐面贡献:grid:/seidel"
        ]},
        { label: "波前", glyph: "wave", items: [
          "光程差图 (OPD):wave:/opd", "干涉图:wave:/interferogram",
          "傅科刀口阴影图:psf:/foucault", "对比度损失图:graph:/contrast_loss",
          "---",
          "全视场像差:grid:/full_field", "Zernike 系数与视场:wave:/zernike"
        ]},
        { label: "点扩散函数", glyph: "psf", items: [
          "FFT PSF:psf:/psf", "FFT 截面 / LSF / ESF:graph:/fft_sections",
          "---",
          "惠更斯 PSF:psf:/huygens"
        ]},
        { label: "MTF 曲线", glyph: "graph", items: [
          "对比度损失图:graph:/contrast_loss",
          "---",
          "FFT MTF:graph:mtfView", "多色衍射 MTF:graph:/poly_mtf",
          "离焦 MTF / RMS:graph:/through_focus", "多色衍射离焦 MTF:graph:/poly_focus_mtf",
          "三维空间频率 MTF:cube:/mtf3d", "MTF 随视场:graph:/mtf_field",
          "二维视场图:grid:/field_map",
          "---",
          "惠更斯 MTF:graph:/huygens_mtf", "惠更斯离焦 MTF:graph:/huygens_focus_mtf",
          "惠更斯 MTF 随视场:graph:/huygens_field_mtf",
          "---",
          "几何 MTF:graph:/geometric_mtf", "几何离焦 MTF:graph:/geometric_focus_mtf"
        ]},
        { label: "RMS", glyph: "rms", items: [
          "RMS 随视场:rms:/rms_field", "波前 RMS 随视场:rms:/wave_field",
          "波前 RMS 随波长:rms:/wave_rms_spectrum", "波前 RMS 离焦:rms:/wave_rms_focus",
          "波前 RMS 二维场图:grid:/wave_rms_map",
          "---",
          "光谱像质随波长:graph:/spectrum"
        ]},
        { label: "圈入能量", glyph: "energy", items: [
          "多色衍射圈入能量:energy:/diffraction_energy",
          "多色几何圈入能量:energy:/geometric_energy",
          "几何包围能量:energy:/energy"
        ]},
        { label: "扩展图像分析", glyph: "image", items: [
          "像面模拟:image:/image_simulation", "3D 仿真:layout:/stage_3d", "相对照度 / 主光线角:graph:/field_survey"
        ]}
      ],
      激光与光纤: [
        "高斯光束:rms:/gaussian", "光纤耦合:fiber:/fiber_coupling"
      ],
      偏振与表面物理: [
        { label: "偏振", glyph: "polar", items: [
          "逐面偏振追迹:polar:/polarization_ray", "偏振光瞳图:polar:/polarization_pupil_map",
          "偏振光瞳 (Jones):wave:/jones", "偏振透过率曲线:graph:/polarization_transmission"
        ]},
        { label: "表面", glyph: "surface", items: [
          "矢高表:surface:/sag_table", "矢高与曲率截面:graph:/surface"
        ]},
        { label: "膜层", glyph: "coating", items: [
          "膜系随入射角:coating:/coating_angle", "膜系随波长:coating:/coating_spectrum"
        ]}
      ],
      报告: [
        { label: "报告与目录", glyph: "page", items: [
          "多图报告:grid:@reportLayout", "系统摘要:page:$summary",
          "光学基点:focus:/cardinal_points", "近轴核对:focus:@compare",
          "---",
          "全部分析目录:search:analysisList", "常用分析收藏:spot:favoriteAnalysisList",
          "参数预设库:save:analysisPresets"
        ]}
      ],
      应用分析: [
        { label: "杂散光与照明", glyph: "stray", items: [
          "鬼像路径:stray:~ghosts", "YNI 冷反射贡献:grid:/yni",
          "前向散射:spot:/scatter",
          "---",
          "独立照明探测:psf:~illuminate"
        ]}
      ],
      计算: [
        "更新追迹:run:@run", "导出结果:export:@download"
      ]
    }
  },
  {
    name: "优化", tone: "optim",
    groups: {
      手动调整: [
        "快速聚焦:focus:focus", "滑块调整:tune:tune"
      ],
      自动优化: [
        "评价函数编辑器:grid:+merit", "优化向导:tune:meritWizard",
        "执行优化:run:doOptimize", "变量编辑:tune:+optimize",
        "像质与制造约束:tune:+wizard"
      ],
      全局优化: [
        "全局搜索:search:+global", "本地 Hammer:run:+hammer",
        "正交下降:tune:+orthogonal", "玻璃替换:glass:replaceGlass",
        { label: "多方案与扫描", glyph: "model", items: [
          "多方案比较:grid:candidateStudy", "参数扫描:graph:+scan",
          "候选档案:page:candidateArchive"
        ]}
      ],
      优化工具: [
        "寻找最佳非球面:graph:asphereStudy", "多重结构优化:glass:+configurations",
        "变焦行程:graph:@zoomSweep",
        { label: "OpticStudio 原生", glyph: "focus", items: [
          "原生局部优化:focus:^optimize", "原生 Hammer:run:^hammer", "原生全局优化:model:^global"
        ]}
      ]
    }
  },
  {
    name: "公差", tone: "tol",
    groups: {
      公差分析: [
        "公差数据编辑器:grid:+tolerance", "公差分析向导:tune:+tol_wizard",
        "装调补偿:tune:+compensator", "复制约束:page:@transferLimits",
        "蒙特卡洛分析:hist:doTolerance", "公差与多图报告:grid:@reportLayout"
      ],
      快速公差: [
        "灵敏度 / RSS:graph:+sensitivity", "逆灵敏度:graph:+inverse",
        "计算记录:clock:recordsBtn"
      ],
      加工图纸与数据: [
        "ISO 元件制图:drawing:/element_drawing", "矢高表:surface:/sag_table",
        "2D DXF 轮廓:export:/export_dxf"
      ]
    }
  },
  {
    name: "数据库", tone: "lib",
    groups: {
      光学材料: [
        "玻璃目录:glass:glassCatalog",
        { label: "材料分析", glyph: "graph", items: [
          "玻璃色散曲线:graph:/glass_dispersion", "内部透射率曲线:graph:/internal_transmission"
        ]},
        "玻璃替换:glass:@replaceGlass"
      ],
      样例与镜头库: [
        "双高斯样例:lens:example", "Zemax 样例:open:zemaxLibrary",
        "搜索结构:search:~search", "OS 项目:page:~reference"
      ],
      膜层: [
        "膜系随波长:coating:/coating_spectrum", "膜系随入射角:coating:/coating_angle"
      ]
    }
  },
  {
    name: "工具与帮助", tone: "window",
    groups: {
      引擎与扩展: [
        "分析引擎设置:tune:!engine", "运行插件:plugin:pluginRun", "系统参数:tune:systemPanel2"
      ],
      任务与记录: [
        "计算记录:clock:@recordsBtn", "后台任务详情:clock:jobDetailsMenu",
        "离线记录:open:offlineRecordsMenu"
      ],
      帮助: [
        "使用指南:page:guide", "快捷键:grid:keysHelp", "接口文档:open:docs"
      ]
    }
  }
];

function bindRibbonCommand(button, cmd, onAfter) {
  if ("@!$/+~^".includes(cmd[0])) {
    const value = cmd.slice(1);
    button.onclick = () => {
      onAfter?.();
      switch (cmd[0]) {
        case "@":
          if ($(value).disabled) return status("请先执行计算。");
          return $(value).click();
        case "!": return settingsDialog(value);
        case "$": return switchSheet(value);
        case "/": return openAnalysis(value);
        case "+": return guard(() => openPlan(["tolerance", "sensitivity", "compensator", "tol_wizard", "inverse"].includes(value) ? "tolerance" : "optimize", value));
        case "~": return selectMode(value);
        case "^": $("nativeOp").value = value; $("nativeOp").onchange(); $("nativeSettings").click();
      }
    };
  } else {
    button.id = cmd;
    if (onAfter) button.addEventListener("click", () => onAfter());
  }
}

function makeRibbonTokenButton(token, isMenuItem = false, closeMenu = null) {
  const [label, glyph, cmd] = token.split(":");
  const button = document.createElement("button");
  button.type = "button";
  if (isMenuItem) button.className = "ribbonSubItem";
  button.innerHTML = icon(glyph) + "<span>" + label.replace("·", " ") + "</span>";
  bindRibbonCommand(button, cmd, closeMenu);
  return button;
}

function makeRibbonDropdown(spec) {
  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "ribbonDropBtn";
  trigger.innerHTML = icon(spec.glyph) + '<span class="ribbonDropLabel">' + spec.label + ' ▾</span>';

  const menu = document.createElement("div");
  menu.className = "ribbonSubmenu";
  menu.setAttribute("popover", "auto");
  const close = () => { if (menu.matches(":popover-open")) menu.hidePopover(); };
  for (const token of spec.items) {
    if (token === "---") {
      const sep = document.createElement("hr");
      sep.className = "ribbonSubSep";
      menu.append(sep);
      continue;
    }
    menu.append(makeRibbonTokenButton(token, true, close));
  }
  document.body.append(menu);
  trigger.popoverTargetElement = menu;

  menu.addEventListener("toggle", (e) => {
    trigger.classList.toggle("open", e.newState === "open");
    if (e.newState !== "open") return;
    const r = trigger.getBoundingClientRect();
    const m = menu.getBoundingClientRect();
    const left = Math.max(6, Math.min(r.left, window.innerWidth - m.width - 8));
    const top = r.bottom + 3 + m.height <= window.innerHeight ? r.bottom + 3 : Math.max(6, r.top - m.height - 3);
    menu.style.left = left + "px";
    menu.style.top = top + "px";
  });
  return trigger;
}

function buildRibbon() {
  for (const spec of ribbonTabs) {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.textContent = spec.name;
    tab.dataset.tone = spec.tone;
    $("tabs").insertBefore(tab, $("tabs").querySelector(".grow"));
    const page = document.createElement("div");
    page.className = "ribbonPage";
    page.dataset.tone = spec.tone;
    $("ribbon").append(page);

    for (const [title, items] of Object.entries(spec.groups)) {
      const group = document.createElement("section");
      page.append(group);
      for (const entry of items) {
        if (typeof entry === "string") group.append(makeRibbonTokenButton(entry));
        else group.append(makeRibbonDropdown(entry));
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
    if (spec.name === "分析") tab.click();
  }
}

// 常用分析与参数预设共用同一组实际输入控件，不保存镜头、面号或谱线索引。
const analysisPresetLabels={
  rings:"瞳面环数",grid:"FFT 采样",frequency:"空间频率 lp/mm",
  spotDistribution:"点列瞳采样",spotSampling:"点列采样密度",spotColor:"点列颜色",
  spotSymbols:"区分符号",spotReference:"点列参考",spotPupil:"入瞳瞄准",spotScale:"图格宽 μm",
  spotAiry:"Airy 圆",spotCompare:"OS Optics 同瞳复算",
  matrixReference:"矩阵参考",matrixDz:"离焦 mm",span:"离焦 ±mm",steps:"单侧步数",
  zernBasis:"Zernike 制式",zernTerms:"拟合项数",zernMask:"遮拦比 ε",zernScan:"视场方向",zernPoints:"扫描点数",
  field_shape:"场形",x_points:"X 场点数",y_points:"Y 场点数",half_x:"X 半宽",
  half_y:"Y 半宽",fit_terms:"拟合项数",term:"指定 Z 项",
  cutPoints:"截面点数",removeTilt:"去除倾斜与活塞",projection:"畸变参考",
  px:"Px",py:"Py",energy_reference:"共同像面参考",
};
function analysisPresetLabel(id) {
  return analysisPresetLabels[id]??engineeringInputs[id]?.[1]??waveInputs[id]?.[1]??id;
}
function analysisPresetControls(view) {
  if(waveViews.has(view))return [...windowSamplingKeys(view),"removeTilt",...waveParameterKeys(view)];
  const sampling=huygensViews.includes(view)||["object_cone","cardinal_points","working_fno"].includes(view)?windowSamplingKeys(view):commonSamplingIds;
  const ids=[...sampling,...({
    standard_spot:["spotDistribution","spotSampling","spotColor","spotSymbols","spotReference","spotPupil","spotScale","spotAiry","spotCompare"],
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
function captureAnalysisPreset(state=$("desktop").querySelector(".front")?.independentAnalysis) {
  const view=state?.view??$("view").value,plot=view==="quality"?state?.win.dataset.plot??$("analysis").dataset.plot??"both":"both";
  const sampling=Object.fromEntries(analysisPresetControls(view).map(id=>[
    id,commonSamplingIds.includes(id)?windowSamplingValue(view,id):$(id).type==="checkbox"?$(id).checked:$(id).value
  ]));
  if(state){
    for(const [key,input] of Object.entries(state.fields)){
      const id=key==="reference"?(view==="standard_spot"?"spotReference":"matrixReference"):
        key==="defocus_mm"?"matrixDz":(view==="zernike"?zernControls[key]:null)??independentParameterControls[key]??key;
      if(Object.hasOwn(sampling,id))sampling[id]=input.type==="checkbox"?input.checked:input.value;
    }
  }
  return validateAnalysisPreset({view,plot,sampling});
}
function applyAnalysisPreset(entry) {
  const preset=validateAnalysisPreset(entry), current=read();

  // updateSelectors 已按序号保留场点，再写 Y 值会跳到同 Y 的第一行。
  const picks=["line","footSurface","spotWave","spotField","spotRefWave","matrixConfig"];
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
  launchAnalysisWindow(preset.view,preset.plot);
  status("已载入 "+analysisPresetTitle(preset)+" 预设");
}

const analysisFavoritesKey="optic.analysisFavorites";
function readAnalysisFavorites() {
  return JSON.parse(localStorage.getItem(analysisFavoritesKey)||"[]");
}
function saveAnalysisFavorite(state) {
  const entry=captureAnalysisPreset(state), favorites=readAnalysisFavorites();
  const index=favorites.findIndex(f=>f.view===entry.view&&f.plot===entry.plot);
  if(index<0) favorites.push(entry); else favorites[index]=entry;
  localStorage.setItem(analysisFavoritesKey,JSON.stringify(favorites));
  status((index<0?"已收藏 ":"已更新收藏 ")+analysisPresetTitle(entry));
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
    if(!favorites.length) favoriteList.append("暂无收藏，可在分析设置中点击「收藏」。");
    favorites.forEach((entry,i)=>{
      const summary=document.createElement("small");
      summary.textContent=Object.entries(entry.sampling).map(([id,value])=>
        analysisPresetLabel(id)+" "+(typeof value==="boolean"?(value?"是":"否"):value)).join(" · ");
      favoriteList.append(bar(analysisPresetTitle(entry),
        control("载入",notice(error,()=>{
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
  query.placeholder="搜索分析名称";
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
  error.className="error";query.placeholder="搜索预设名称";
  const library=()=>preferences.analysisPresets;
  function save(items) {storePreferences({analysisPresets:items});}
  const parameters=entry=>({view:entry.view,plot:entry.plot,sampling:entry.sampling});
  function titleOf(entry) {return analysisPresetTitle(parameters(entry));}
  function draw() {
    list.replaceChildren();
    const q=query.value.trim().toLocaleLowerCase();
    const matches=library().map((entry,index)=>({entry,index})).filter(({entry})=>
      (entry.name+" "+titleOf(entry)).toLocaleLowerCase().includes(q));
    count.textContent=matches.length+" / "+library().length;
    if(!matches.length) list.append("无匹配预设。");
    for(const {entry,index} of matches) {
      list.append(bar(reportElement("strong",entry.name),titleOf(entry),
        control("应用",notice(error,()=>{
          applyAnalysisPreset(parameters(entry));
          $("workspaceInfo").close();
        })),
        control("编辑",notice(error,()=>edit(entry,index))),
        control("复制",notice(error,()=>edit(entry,-1,entry.name+" 副本"))),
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
    importPanel.append(reportElement("h3","导入预览 · "+file.name));
    for(const [i,raw] of data.presets.entries()){
      const box=document.createElement("fieldset");
      try{
        const name=typeof raw?.name==="string"?raw.name.trim():"";
        if(!name||name.length>80)throw Error("名称须为 1–80 字。");
        if(!raw.sampling||typeof raw.sampling!=="object"||Array.isArray(raw.sampling))
          throw Error("缺少采样参数。");
        const entry={name,...validateAnalysisPreset(parameters(raw))},key=inputNames[i],match=existing.get(key);
        const conflict=match!==undefined,duplicate=counts.get(key)>1;
        const choice=document.createElement("select"),rename=document.createElement("input");
        choice.add(new Option("跳过","skip"));
        choice.add(new Option(conflict?"替换同名":"新增",conflict?"replace":"add"));
        choice.add(new Option("重命名","rename"));
        choice.value=conflict||duplicate?"skip":"add";
        rename.placeholder="新预设名称";rename.maxLength=80;rename.hidden=true;
        choice.onchange=()=>{rename.hidden=choice.value!=="rename";if(!rename.hidden)rename.focus();};
        box.append(reportElement("legend",String(i+1)+" · "+name),
          reportElement("p",titleOf(entry)+" · "+describe(entry)));
        if(conflict) {
          const original=library()[match];
          box.append(reportElement("p","现有同名："+titleOf(original)+" · "+describe(original)));
        }
        box.append(bar(choice,rename));
        choices.push({entry,key,choice,rename});
      }catch(e){
        box.append(reportElement("legend","第 "+(i+1)+" 条 · 校验失败"),
          reportElement("p",e.message));
      }
      importPanel.append(box);
    }
    if(!choices.length){importPanel.append("无有效预设。");return;}
    importPanel.append(control("导入已选",notice(error,()=>{
      if(editorPanel.childElementCount)throw Error("请先结束当前编辑。");
      if(JSON.stringify(library())!==baseline)throw Error("预设库已变化，请重新预览。");
      const next=[...library()],used=new Set(),selected=choices.filter(row=>row.choice.value!=="skip");
      if(!selected.length)throw Error("请至少选择一条。");
      for(const {entry,key,choice,rename} of selected){
        const name=choice.value==="rename"?rename.value.trim():entry.name;
        if(!name||name.length>80)throw Error("名称须为 1–80 字："+entry.name);
        const target=name.toLocaleLowerCase();
        if(used.has(target))throw Error("目标名称重复："+name);
        used.add(target);
        if(choice.value==="replace")next[existing.get(key)]={...entry,name};
        else{
          if(existing.has(target))throw Error("目标名称已存在："+name);
          next.push({...entry,name});
        }
      }
      save(next);
      importPanel.replaceChildren(reportElement("p","已导入 "+selected.length+" 条预设。"));
      draw();status("预设已导入");
    })),control("取消",()=>importPanel.replaceChildren()));
  });
  function edit(source,index=-1,name=source.name??"") {
    const entry=validateAnalysisPreset(parameters(source)), fields=new Map();
    editorPanel.replaceChildren();
    const nameInput=document.createElement("input"), title=document.createElement("label");
    nameInput.value=name;nameInput.maxLength=80;nameInput.placeholder="例如 高精度点列";
    title.append("预设名称",nameInput);
    editorPanel.append(reportElement("h3",index<0?"新建预设":"编辑预设"),title,
      reportElement("small","分析类型："+titleOf(entry)));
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
    editorPanel.append(controls,bar(control("读取当前设置",notice(error,()=>{
      edit(captureAnalysisPreset(),index,nameInput.value);
    })),control("取消",()=>editorPanel.replaceChildren()),
      control("保存",notice(error,()=>{
        const name=nameInput.value.trim();
        if(!name || name.length>80) throw Error("请输入 1–80 字的名称。");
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
  panel.append(
    bar(query,count,control("清除",()=>{query.value="";draw();}),
      control("从当前新建",notice(error,()=>edit(captureAnalysisPreset()))),
      control("导出 JSON",notice(error,exportPresets)),
      control("导入 JSON",()=>importFile.click())),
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
  $("insertLens").onclick=()=>guard(insertLensDialog);
  $("structureEdit").onclick=()=>guard(()=>structureDialog());
  $("reverseElements").onclick=()=>guard(()=>reverseDialog());
  $("scaleLens").onclick=()=>guard(scaleLensDialog);
  $("asphereStudy").onclick=()=>guard(asphereStudyDialog);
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
  $("guide").onclick = () => {
    const p = info("快速上手");
    const hero = document.createElement("img");
    hero.src = "/assets/brand-hero.jpg";
    hero.alt = "OpticcoPilot 光学系统";
    hero.className = "guideHero";
    p.append(hero,
      "1. 镜头数据编辑器：填写曲率半径、轴向间隔与面后介质（平面留空，末间隔为像距）。\n" +
      "2. 系统参数：在左侧设置孔径、视场 (°) 与波长 (nm)，点击「追迹」查看光路。\n" +
      "3. 分析窗口：工具栏点击「▾ 设置」调整参数，「− / ＋ / ⊡ 适应」自由缩放全图。\n" +
      "4. 优化与澄光：在优化中设置变量与评价函数，或直接让澄光并行探索多方案。");
  };
  $("keysHelp").onclick = () => settingsDialog("shortcuts");
  $("fullScreen").onclick = () => guard(() => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());
}

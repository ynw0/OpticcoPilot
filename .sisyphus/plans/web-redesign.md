# OpticCopilot WebUI 重新设计 + 离线包构建 + 部署

## TL;DR

> **目标**: 根据 frontend-design 技能规范，将 OpticCopilot WebUI 重新设计为"精密光学仪器"风格（深色主题、毛玻璃面板、光学镀膜背景、氖绿激光强调），构建离线包并部署到 C:\test 启动验证。
>
> **交付物**: 6 个 Jinja2 模板 + 1 个 CSS 设计系统 + 字体文件 + 离线包 + 验证报告
>
> **预估**: Medium（5-8 个文件变更，需下载字体资源）
> **并行**: YES — 3 波次
> **关键路径**: CSS设计系统 → 模板 → 字体下载 → 离线包构建 → 部署验证

---

## 上下文

### 原始需求
用户要求根据 frontend-design 和 frontend-ui-ux 技能规范重新设计 WebUI，然后重建离线包，部署到 C:\test 并启动。

### 关键决策
- **美学方向**: "精密光学仪器" — 深空蓝黑底、氖绿激光强调、光学镀膜背景、毛玻璃面板
- **字体**: 标题 Audiowide + 正文 Fira Code（等宽工程师风格）+ 中文 fallback
- **主题**: 默认暗色，支持亮色切换（保留现有 toggle 机制）
- **离线优先**: 所有字体和资源本地自托管，零 CDN 依赖
- **保留框架**: Jinja2 + Alpine.js + htmx + Chart.js（不改技术栈）

### 现有文件
- `web/templates/base.html` — 布局框架（已本地化 vendor JS）
- `web/templates/index.html` — 首页
- `web/templates/chat.html` — 对话页
- `web/templates/design.html` — 设计页
- `web/templates/viewer.html` — 分析查看器
- `web/templates/projects.html` — 项目管理
- `web/templates/report.html` — 报告页
- `web/static/style.css` — 当前样式表
- `web/static/vendor/` — htmx, alpinejs, chart.js

---

## 工作目标

### 核心目标
将 WebUI 从当前通用 AI 风格重新设计为独特的光学仪器专业界面，并确保离线可运行。

### 具体交付物
- `web/static/style.css` — 全新设计系统（CSS 变量 + 组件样式）
- `web/static/fonts/` — 自托管字体文件
- `web/templates/base.html` — 新布局框架（侧边栏 + 工作区）
- `web/templates/index.html` — 重新设计首页
- `web/templates/chat.html` — 重新设计对话页
- `web/templates/design.html` — 重新设计设计页
- `web/templates/viewer.html` — 重新设计分析页
- `web/templates/report.html` — 重新设计报告页
- `web/templates/projects.html` — 重新设计项目页

### 完成标准
- [ ] Web 服务器启动，所有页面 200 OK
- [ ] 暗色主题视觉效果符合"精密光学仪器"方向
- [ ] 所有资源本地加载（零 CDN 请求）
- [ ] 离线包构建成功，可在离线电脑安装运行
- [ ] C:\test 部署并启动验证通过

### Must Have
- 独特的光学仪器视觉风格（非通用 AI slop）
- 毛玻璃面板（glassmorphism）效果
- 光学镀膜干涉纹动态背景
- 暗色默认主题 + 亮色切换
- 离线自托管字体
- 中文界面文本
- 侧边栏导航布局

### Must NOT Have
- Inter/Roboto/Arial/系统字体
- 紫色渐变白底配色
- 通用 AI 生成风格
- CDN 外部依赖
- 英文文本残留（导航、提示等）

---

## 验证策略

### 测试决策
- **框架**: FastAPI TestClient（无头验证）
- **Agent QA**: Playwright 浏览器验证 + tmux 服务验证

### Agent QA 策略
每个任务包含 Playwright 执行的视觉验证场景：
- 截图对比（暗色/亮色模式）
- DOM 断言（字体应用、颜色变量生效）
- 零 CDN 请求断言

---

## 执行策略

### 并行执行波次

```
Wave 1 (立即开始 — 基础设施):
├── Task 1: 下载自托管字体文件 [quick]
├── Task 2: 重构 CSS 设计系统 [visual-engineering]
└── Task 3: 更新 base.html 布局框架 [visual-engineering]

Wave 2 (Wave 1 完成后 — 页面模板，最大并行):
├── Task 4: 重新设计 index.html 首页 [visual-engineering]
├── Task 5: 重新设计 chat.html 对话页 [visual-engineering]
├── Task 6: 重新设计 design.html 设计页 [visual-engineering]
├── Task 7: 重新设计 viewer.html 分析页 [visual-engineering]
├── Task 8: 重新设计 projects.html 项目页 [visual-engineering]
└── Task 9: 重新设计 report.html 报告页 [visual-engineering]

Wave 3 (Wave 2 完成后 — 构建 + 部署):
├── Task 10: 更新 build_offline.py 包含 fonts [quick]
├── Task 11: 构建离线包 [quick]
├── Task 12: 复制到 C:\test 并安装 [quick]
└── Task 13: 启动服务器 + Playwright 全页面验证 [visual-engineering]

Wave FINAL:
├── Task F1: Oracle 计划合规审计
├── Task F2: 代码质量审查
├── Task F3: QA 实机验证
└── Task F4: 范围忠度检查

关键路径: Task 2 → Task 4-9 → Task 13 → F1-F4
最大并发: 6 (Wave 2)
```

---

## TODOs

- [x] 1. 下载自托管字体文件

  **What to do**:
  - 从 Google Fonts 下载 Audiowide (display) 和 Fira Code (body) 的 woff2 文件
  - 保存到 `web/static/fonts/audiowide.woff2` 和 `web/static/fonts/fira-code.woff2`
  - 创建 `web/static/fonts/fonts.css` 包含 @font-face 声明
  - 添加 Noto Sans SC 作为中文字体 fallback（或使用系统雅黑）

  **Must NOT do**:
  - 不使用 Google Fonts CDN 链接
  - 不下载整个字体家族（仅 woff2 格式，仅 regular + bold 字重）

  **Recommended Agent Profile**: `quick`
  - Reason: 简单的资源下载任务

  **Parallelization**: Wave 1, 与 Task 2 并行

  **QA Scenarios**:
  ```
  Scenario: 字体文件存在且有效
    Tool: Bash
    Steps:
      1. ls web/static/fonts/audiowide.woff2 → 文件存在
      2. ls web/static/fonts/fira-code.woff2 → 文件存在
      3. python -c "open('web/static/fonts/fonts.css'); print('OK')"
    Expected: 所有文件存在且可读
    Evidence: .sisyphus/evidence/task-1-fonts-files.txt

  Scenario: @font-face 声明正确
    Tool: Bash (grep)
    Steps:
      1. grep "@font-face" web/static/fonts/fonts.css → 至少 2 条
      2. grep "font-family.*Audiowide" web/static/fonts/fonts.css → 存在
      3. grep "font-family.*Fira Code" web/static/fonts/fonts.css → 存在
    Expected: 正确的 @font-face 声明
    Evidence: .sisyphus/evidence/task-1-fontface.txt
  ```

  **Commit**: NO (bundled with next task)

- [x] 2. 重构 CSS 设计系统

  **What to do**:
  - 重写 `web/static/style.css`，包含完整设计系统：
    ```css
    /* ===== 设计令牌 ===== */
    --bg-deep: #060b1a;
    --surface-glass: rgba(15, 23, 50, 0.85);
    --accent-laser: #00e5a0;
    --accent-coating: #7c8aff;
    --highlight-amber: #ffb347;
    --text-primary: #e0e6f0;
    --text-secondary: #8892b0;
    --border-glass: rgba(100, 140, 255, 0.15);
    --shadow-glow: 0 0 20px rgba(0, 229, 160, 0.15);
    ```
  - 定义亮色主题变量（`.light-theme` 类）
  - 实现毛玻璃面板 (`.glass-panel`) — backdrop-filter blur + 半透明 bg + 细边框
  - 实现光学镀膜背景动画 (`.coating-bg`) — CSS 伪元素 + 径向渐变动画
  - 实现侧边栏布局 (`.app-layout`, `.sidebar`, `.workspace`)
  - 实现精密网格背景 (`.grid-bg`)
  - 按钮、输入框、表格、卡片、状态面板组件样式
  - 响应式断点

  **Must NOT do**:
  - 不保留旧 CSS（完全重写）
  - 不使用 px 硬编码（用 rem 或 CSS 变量）

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 前端视觉设计，需要 CSS 专业知识
  - Skills: `frontend-design`

  **Parallelization**: Wave 1, 与 Task 1/3 并行
  **Blocks**: Task 4-9

  **QA Scenarios**:
  ```
  Scenario: 暗色主题变量加载正确
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/
      2. 获取 body 的 background-color 计算值
      3. assert 等于 #060b1a (或 rgb(6, 11, 26))
    Expected: 深空蓝黑背景
    Evidence: .sisyphus/evidence/task-2-dark-theme.png

  Scenario: 亮色主题切换
    Tool: Playwright
    Steps:
      1. 点击主题切换按钮 (太阳/月亮图标)
      2. 断言 body 有 .light-theme 类
      3. 截图对比
    Expected: 亮色主题激活
    Evidence: .sisyphus/evidence/task-2-light-theme.png
  ```

  **Commit**: YES
  - Message: `feat(web): new optical instrument design system`
  - Files: `src/opticcopilot/web/static/style.css`

- [x] 3. 更新 base.html 布局框架

  **What to do**:
  - 重构为侧边栏 + 工作区布局
  - 引入字体 CSS: `<link rel="stylesheet" href="/static/fonts/fonts.css">`
  - 添加光学镀膜背景层（CSS 动画）
  - 添加精密网格覆盖层
  - 侧边栏导航项：光学设计、AI对话、分析查看、项目管理、报告导出
  - 底部状态栏：Zemax 连接状态指示器
  - 保留暗/亮主题切换按钮
  - 保留 Alpine.js x-data 主题状态管理

  **Must NOT do**:
  - 不保留旧的水平导航栏
  - 不保留英文导航文本

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 前端布局重构，需要 HTML + Alpine.js
  - Skills: `frontend-design`

  **Parallelization**: Wave 1, 与 Task 2 并行
  **Blocks**: Task 4-9

  **QA Scenarios**:
  ```
  Scenario: 侧边栏导航渲染
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/
      2. 断言侧边栏 class .sidebar 存在
      3. 断言导航链接包含 "光学设计"、"对话"、"分析"、"项目"、"报告"
    Expected: 中文化侧边栏导航
    Evidence: .sisyphus/evidence/task-3-sidebar.png

  Scenario: 字体应用验证
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/
      2. JS: getComputedStyle(document.querySelector('h1')).fontFamily
      3. 断言包含 "Audiowide"
    Expected: 标题字体为 Audiowide
    Evidence: .sisyphus/evidence/task-3-fonts.png
  ```

  **Commit**: YES
  - Message: `feat(web): sidebar layout + optical coating background`
  - Files: `src/opticcopilot/web/templates/base.html`

- [x] 4. 重新设计 index.html 首页

  **What to do**:
  - 大型 Hero 区域，展示"精密光学AI助手"标题
  - 动态光学镀膜背景动画（CSS keyframes）
  - CTA 按钮：开始设计 / 分析系统
  - 功能卡片：光学设计 / AI分析 / 报告导出（毛玻璃卡片 + hover 发光效果）
  - 光学参数指标展示区（模拟数据：MTF > 0.5, RMS < λ/14, etc.）

  **Must NOT do**:
  - 不使用 lorem ipsum（使用真实光学参数）
  - 不保留英文标题

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 首页视觉设计
  - Skills: `frontend-design`

  **Parallelization**: Wave 2, 可与 Task 5-9 并行
  **Blocked By**: Task 2, 3

  **QA Scenarios**:
  ```
  Scenario: 首页 Hero 渲染
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/
      2. 断言 h1 包含 "OpticCopilot" 或 "精密光学"
      3. 断言 .coating-bg 背景动画元素存在
      4. 截图 (.sisyphus/evidence/task-4-index.png)
    Expected: 完整的 Hero + 功能卡片 + 指标展示
    Evidence: .sisyphus/evidence/task-4-index.png
  ```

  **Commit**: YES
  - Message: `feat(web): redesigned landing page with optical theme`
  - Files: `src/opticcopilot/web/templates/index.html`

- [x] 5. 重新设计 chat.html 对话页

  **What to do**:
  - 对话气泡设计（用户：半透明右对齐，AI：玻璃面板左对齐）
  - SSE 流式文字渲染 + 闪烁光标动画
  - 计划步骤可视化（timeline 样式）
  - 输入框：毛玻璃底部固定栏
  - 发送按钮：氖绿发光效果
  - 状态指示器：连接中 (spinner) / 搜索中 / 回答中

  **Must NOT do**:
  - 不保留旧的消息样式

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 对话界面交互设计
  - Skills: `frontend-design`

  **Parallelization**: Wave 2, 可与 Task 4,6,7,8,9 并行
  **Blocked By**: Task 2, 3

  **QA Scenarios**:
  ```
  Scenario: 发送消息
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/chat
      2. 在输入框填写 "优化双高斯物镜"
      3. 点击发送按钮
      4. 断言用户消息气泡出现（class .message.user）
      5. 等待 SSE 响应中...
    Expected: 消息发送 + 气泡渲染
    Evidence: .sisyphus/evidence/task-5-chat.png
  ```

  **Commit**: YES
  - Message: `feat(web): redesigned chat with glass bubble design`
  - Files: `src/opticcopilot/web/templates/chat.html`

- [x] 6. 重新设计 design.html 设计页

  **What to do**:
  - 镜头参数输入表单（毛玻璃面板）
  - 参数组：焦距、F数、视场角、波长
  - 表面数据表格（精密网格边框）
  - 操作按钮：新建 / 打开 / 保存 / 优化
  - 状态面板：当前系统信息

  **Must NOT do**:
  - 不保留英文标签

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 表单和表格设计
  - Skills: `frontend-design`

  **Parallelization**: Wave 2, 可与 Task 4,5,7,8,9 并行
  **Blocked By**: Task 2, 3

  **QA Scenarios**:
  ```
  Scenario: 设计表单渲染
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/design
      2. 断言表单字段存在（焦距、F数等）
    Expected: 完整的设计表单
    Evidence: .sisyphus/evidence/task-6-design.png
  ```

  **Commit**: YES
  - Message: `feat(web): redesigned lens design form`
  - Files: `src/opticcopilot/web/templates/design.html`

- [x] 7. 重新设计 viewer.html 分析页

  **What to do**:
  - Chart.js 图表容器（毛玻璃卡片）
  - MTF 曲线图 / 点列图 / 场曲图 标签切换
  - 光学参数侧边摘要面板
  - 暗色图表主题（配合 Chart.js 暗色配置）

  **Must NOT do**:
  - 不保留旧图表配色

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 数据可视化 + Chart.js 配置
  - Skills: `frontend-design`

  **Parallelization**: Wave 2, 可与 Task 4,5,6,8,9 并行
  **Blocked By**: Task 2, 3

  **QA Scenarios**:
  ```
  Scenario: 分析页渲染
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/viewer
      2. 断言 canvas 元素存在
      3. 断言标签切换按钮存在
    Expected: 图表容器渲染
    Evidence: .sisyphus/evidence/task-7-viewer.png
  ```

  **Commit**: YES
  - Message: `feat(web): redesigned analysis viewer with chart cards`
  - Files: `src/opticcopilot/web/templates/viewer.html`

- [x] 8. 重新设计 projects.html 项目页

  **What to do**:
  - 项目卡片网格布局（毛玻璃卡片）
  - 每个卡片：项目名、创建日期、镜头数、最近修改
  - 新建项目按钮（氖绿发光 CTA）
  - 搜索/过滤栏

  **Must NOT do**:
  - 不保留英文文本

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 卡片布局设计
  - Skills: `frontend-design`

  **Parallelization**: Wave 2, 可与 Task 4-7,9 并行
  **Blocked By**: Task 2, 3

  **QA Scenarios**:
  ```
  Scenario: 项目列表渲染
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/projects
      2. 断言项目卡片容器存在
    Expected: 项目管理页面
    Evidence: .sisyphus/evidence/task-8-projects.png
  ```

  **Commit**: YES
  - Message: `feat(web): redesigned project cards with glass effect`
  - Files: `src/opticcopilot/web/templates/projects.html`

- [x] 9. 重新设计 report.html 报告页

  **What to do**:
  - 报告预览面板（Markdown 渲染区）
  - 导出按钮：HTML / PDF / Markdown
  - 历史报告列表（时间线样式）

  **Must NOT do**:
  - 不保留英文标签

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 报告页面设计
  - Skills: `frontend-design`

  **Parallelization**: Wave 2, 可与 Task 4-8 并行
  **Blocked By**: Task 2, 3

  **QA Scenarios**:
  ```
  Scenario: 报告页渲染
    Tool: Playwright
    Steps:
      1. 导航到 http://127.0.0.1:8000/report
      2. 断言导出按钮存在（HTML/PDF/Markdown）
    Expected: 报告页可用
    Evidence: .sisyphus/evidence/task-9-report.png
  ```

  **Commit**: YES
  - Message: `feat(web): redesigned report page`
  - Files: `src/opticcopilot/web/templates/report.html`

- [x] 10. 更新 build_offline.py 包含 fonts 和 vendor

  **What to do**:
  - 确认 `ARCHIVE_ITEMS` 已包含 `src` 目录（fonts 和 vendor 在 static/ 子目录中）
  - 更新 `scripts/download_vendor.py` 路径（已在之前修复）
  - 添加 fonts 下载步骤到构建流程或文档

  **Must NOT do**:
  - 不需要特殊处理 — src/ 目录已包含在 ARCHIVE_ITEMS 中

  **Recommended Agent Profile**: `quick`

  **Parallelization**: Wave 3

- [x] 11. 构建离线包

  **What to do**:
  - 运行 `python build_offline.py --platform win_amd64 --python-version 3.12 --clean-incompatible`
  - 验证 .zip 大小和内容
  - 确认 fonts/ 和 vendor/ 在包内

  **Must NOT do**:
  - 不跳过验证步骤

  **Recommended Agent Profile**: `quick`

  **Parallelization**: Wave 3, 可与 Task 10 并行

  **QA Scenarios**:
  ```
  Scenario: 离线包内容验证
    Tool: Bash
    Steps:
      1. unzip -l output.zip | grep -E "fonts|vendor"
      2. 断言 audiowide.woff2 在包内
      3. 断言 style.css 在包内
    Expected: 字体和静态资源包含在包内
    Evidence: .sisyphus/evidence/task-11-archive.txt
  ```

  **Commit**: NO

- [x] 12. 部署到 C:\test 并安装

  **What to do**:
  - 清空 C:\test
  - 解压离线包到 C:\test
  - 运行 `python install.py --no-venv`（已有 .venv 则跳过创建）

  **Must NOT do**:
  - 不覆盖已有的 .env（保留 LLM 和 Zemax 配置）

  **Recommended Agent Profile**: `quick`

  **Parallelization**: Wave 3

- [x] 13. 启动服务器 + Playwright 全页面验证

  **What to do**:
  - 启动 uvicorn 服务器（后台运行）
  - Playwright 打开每个页面，截图验证：
    - / (首页) — 暗色截图
    - /chat — 暗色截图
    - /design — 暗色截图
    - /viewer — 暗色截图
    - /projects — 暗色截图
    - /report — 暗色截图
  - 切换亮色主题，重新截图首页
  - 验证所有资源请求来自本地（无外部 URL）
  - 关闭服务器

  **Must NOT do**:
  - 不跳过任何页面

  **Recommended Agent Profile**: `visual-engineering`
  - Reason: 需要 Playwright 浏览器自动化
  - Skills: `playwright`

  **Parallelization**: Wave 3 (依赖 Task 12)

  **QA Scenarios**:
  ```
  Scenario: 全页面暗色截图验证
    Tool: Playwright
    Steps:
      1. 逐一打开 6 个页面
      2. 每个页面等待渲染完成
      3. 截图保存到 .sisyphus/evidence/
      4. 验证无 404 错误（监听网络请求）
    Expected: 6 张截图全部生成，无 404
    Evidence: .sisyphus/evidence/task-13-all-pages/

  Scenario: 零 CDN 依赖验证
    Tool: Playwright
    Steps:
      1. 启用网络请求拦截
      2. 导航到所有页面
      3. 断言无 https://unpkg.com 或 https://cdn.jsdelivr.net 请求
    Expected: 所有资源本地加载
    Evidence: .sisyphus/evidence/task-13-no-cdn.txt
  ```

  **Commit**: NO

---

## 最终验证波次

- [ ] F1. Oracle 计划合规审计
- [ ] F2. 代码质量审查
- [ ] F3. QA 实机验证
- [ ] F4. 范围忠度检查

---

## 提交策略

- **Wave 1**: 3 个独立提交（fonts, CSS, base.html）
- **Wave 2**: 6 个独立提交（每个页面模板一个）
- **Wave 3**: 无提交（构建和部署操作）

---

## 成功标准

### 验证命令
```bash
cd C:\test
python -c "from opticcopilot.api.server import create_app; from fastapi.testclient import TestClient; app=create_app(); c=TestClient(app); [print(p,c.get(p).status_code) for p in ['/','/chat','/design','/viewer','/projects','/report']]"
# 期望: 全部 200

python -c "
from fastapi.testclient import TestClient
from opticcopilot.api.server import create_app
c = TestClient(create_app())
for p in ['/static/style.css','/static/fonts/fonts.css','/static/vendor/htmx.min.js','/static/vendor/chart.js','/static/vendor/alpinejs.min.js']:
    r = c.get(p)
    print(p, r.status_code)
"
# 期望: 全部 200
```

### 最终检查清单
- [ ] 所有 6 个页面返回 200
- [ ] 所有静态资源本地加载（无 CDN）
- [ ] 暗色主题视觉效果正确
- [ ] 亮色主题切换正常
- [ ] 中文化界面文本
- [ ] 离线包包含字体和 vendor 文件
- [ ] C:\test 部署成功

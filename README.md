# OpticCopilot

OpticCopilot 是面向 ANSYS Zemax OpticStudio / ZOS-API 的 AI 主导光学设计副驾驶。

核心思想：**LLM 是光学设计大脑，系统只是它的手和眼睛。** 系统提供 ZOS-API 执行、
真实 Zemax 结果回读、知识检索、用户交互通道——绝不替 AI 做光学判断。

## 架构（claude-dev 分支，2026-06 重构）

以官方 [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk/overview)
（`claude-agent-sdk`，即 Claude Code 同款 agent harness）为核心，TUI 为主交互界面，
WebUI 仅作为只读镜像渲染：

```text
┌──────────────────────────────────────────────────────────┐
│ 终端 TUI（主交互）                                        │
│   用户输入 / AI 流式输出 / ask_user 交互提问在终端作答    │
├──────────────────────────────────────────────────────────┤
│ WebUI（随应用自动启动，与 TUI 实时双向同步）              │
│   侧边栏：会话历史（点击切换，TUI 同步）/ Zemax 状态 /    │
│   当前镜头文件；主区实时渲染对话；底部输入框可对话与答题  │
├──────────────────────────────────────────────────────────┤
│ Agent 核心：claude-agent-sdk (Python)                     │
│   系统提示 = 光学设计方法论（自然语言，零硬编码规则）     │
│   AI 自主决定：初始结构、评价函数、变量、局部/全局/锤形   │
├──────────────────────────────────────────────────────────┤
│ 进程内 MCP 工具层（src/opticcopilot/tools → mcp_bridge）  │
│   建系统 / 开存 .zmx / 全分析页读取 / 评价函数 / 优化     │
│   通用 zosapi_get/set/call 直通 ZOS-API / 知识检索        │
│   ask_user 交互提问 / ZEBASE 起始点检索                   │
├──────────────────────────────────────────────────────────┤
│ ZOS-API 封装（src/opticcopilot/zemax，~30 模块）          │
│   pythonnet + ZOSAPI.dll，全部真实调用，无模拟无假数据    │
└──────────────────────────────────────────────────────────┘
```

## 启动

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[zemax]"
.\.venv\Scripts\python.exe -m opticcopilot.app
```

启动后：

- **首次启动会进入模型提供方配置向导**（之后可用 `--reconfigure` 重新配置）：
  1. **Claude 官方**（默认，开发/验证推荐）— 官方 Anthropic API，向导填 API key
     （留空则用环境变量 `ANTHROPIC_API_KEY`）；
  2. **自定义 Anthropic 兼容端点** — 填 base_url / token / 模型名；
  3. **OpenAI / ChatGPT 官方** — 官方 `api.openai.com`，填 API key 与模型（如 gpt-4o）；
  4. **本地模型（OpenAI 兼容直连）** — 接 vLLM / SGLang / LM Studio 等推理服务。
     LangGraph 引擎用 ChatOpenAI 直连后端端点（无需 proxy），只要服务已在运行即可。
     注意：本地模型必须支持工具调用（function calling），且智能程度直接决定
     设计质量——复杂光学流程建议先用 Claude 官方模型开发验证。
- 终端进入 TUI 会话，直接用自然语言提出设计或分析需求。
- TUI 命令：`/help` 帮助、`/model <名称>` 热切换模型（不丢对话）、
  `/provider` 重配模型提供方、`/new` 新会话、`/sessions` 历史会话列表与切换、
  `/mcp` MCP 服务器状态、`/zemax` Zemax 连接状态、`/status` 上下文用量与花费。
- WebUI 自动起在 `http://localhost:8765`，与 TUI **双向同步**：浏览器里可以发消息、
  回答 AI 提问、点侧边栏切换历史会话（TUI 同步切过去）；会话历史持久化在
  `data/sessions/`，跨重启可恢复（LangGraph checkpointer 按 thread_id 续接上下文）。
- AI 通过 `ask_user` 工具发起交互提问（选起始结构、确认评价函数、选优化类型、
  确认变量……），在终端作答，WebUI 同步显示。
- 用户可随时插话引导 AI 改变方向。

前置条件：

- Windows + Python 3.11+。官方 Claude 模式需 Anthropic API key；本地模型模式无需。
- ANSYS Zemax OpticStudio + 有效 ZOS-API 许可证。若安装在非默认目录，在 `.env`
  中设置 `OPTICCOPILOT_ZEMAX__INSTALLATION_PATH`，值必须是直接包含 `ZOSAPI.dll`
  的 OpticStudio 程序目录。

## 离线部署

可以装到离线电脑，但**官方 Claude 模式必须联网**，离线机只能用本地模型
（vLLM/SGLang 等 OpenAI 兼容服务，或局域网内的 Anthropic 兼容端点）：

```powershell
# 联网机器：打离线包（含全部依赖 wheel + 源码）
.\scripts\package_offline.ps1

# 拷贝 offline_package 到离线机后，在离线机运行
.\OpticCopilot\scripts\install_offline.ps1
```

说明：LangGraph 引擎用 langchain（ChatOpenAI / ChatAnthropic）直连后端，离线机
**不再需要 claude CLI 或 LiteLLM proxy**。首次进入配置向导选「OpenAI 兼容后端
(直连)」，填本机或局域网推理服务地址即可。Zemax 和 ZOS-API 许可证需在离线机
单独安装。

## 设计流程（方法论，写在系统提示里，不是状态机）

1. 用户提出设计需求，AI 用自身光学知识计算一阶初始结构。
2. AI 检索 ZEBASE/样例库，交互提问：用计算结构 / 用推荐的初始 .zmx（缩放）/ 自定义。
3. AI 经 MCP 写入初始系统，读取**全部**分析页真实数据。
4. AI 给出系统分析报告 + 优化建议，提问下一步优化方向。
5. AI 提出评价函数编辑器内容并解释，提问：用推荐 / 自定义。
6. AI 判断适合局部 / 全局 / 锤形优化，提问确认。
7. AI 判断哪些参数设为变量，提问确认。
8. AI 调用 ZOS-API 优化并关注进度；结束后展示系统分析，提问是否继续。
9. 循环，直到用户满意。用户全程可随时发言引导。

## 红线（继承自 AI-first 原则）

- 禁止硬编码光学设计规则（如 `FOV > 80 → 鱼眼`）。
- 禁止固定评价函数权重表、固定像差→动作映射、固定质量阈值充当光学判断。
- 禁止编造任何 MTF / 点列 / 像差 / 评价函数数据——一切结果必须从真实 Zemax 回读。
- LLM 或 Zemax 失败时明确报错停下，禁止隐藏回退。
- 代码中的常量仅允许：API 名称/枚举/单位换算、数值健全性保护、喂给 AI 的参考数据。

知识库（`data/knowledge/`、`ZEBASE/`）是证据不是裁判：供 AI 检索参考，
不得强制 AI 遵循规则表。

## 目录

```text
src/opticcopilot/
  app/          # 新应用：TUI 主程序、WebUI 镜像、agent 会话、MCP 桥接、系统提示
  zemax/        # ZOS-API 封装（资产核心，全部真实调用）
  tools/        # 工具层：pydantic schema + 实现，经 mcp_bridge 暴露给 agent
  knowledge/    # 知识库注入与检索
  reports/      # 报告生成
data/knowledge/ # 光学知识 markdown
ZEBASE/         # 起始结构库
Claude-Code-main/ # （仅参考，勿作为代码基础）
```

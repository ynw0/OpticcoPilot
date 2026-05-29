# OpticCopilot Chat 流水线 + Viewer 修复

## TL;DR
> **目标**: 修复 viewer 上传报错 + 重写 AI 对话为真正的总光学设计师流水线（需求分析→知识库→推荐结构→Zemax 设计→优化→分析→综合报告）。
> **文件**: `viewer.html` (1行), `server.py` (110行替换)
> **预估**: Short | **并行**: NO | **关键路径**: viewer.html → server.py → 重启验证

---

## Context

### 当前问题
1. **Viewer 上传报错** "Missing required field: system_id" — `viewer.html` 发送了 `filename:` 但 `analyze.py` 要求 `system_id:`
2. **Chat 只是裸 LLM 调用** — 绕过了整个 Agent/Tool/Knowledge 系统，不符合 TODO.md 设计初衷

### TODO.md 设计初衷
```
用户说 "设计 50mm F4 库克三片式物镜"
  ↓
1. 理解需求 → 提取光学参数
2. 搜索知识库 → 找类似设计
3. 推荐镜头形式 → 选择初始结构
4. 创建 Zemax 系统 → 设置表面/玻璃/孔径
5. 构建评价函数 + 优化
6. 运行分析 → MTF + 点列图
7. 生成报告 → 带知识库引用的综合解释
```

---

## TODOs

- [ ] 1. Fix viewer.html field name

  **文件**: `C:\OpticCopilot\src\opticcopilot\web\templates\viewer.html`
  **修改**: 第 ~712 行，`filename: filename,` → `system_id: filename,`
  **同步**: `C:\test\src\opticcopilot\web\templates\viewer.html`

- [ ] 2. Rewrite `_chat_stream` → Chief Designer Pipeline

  **文件**: `C:\OpticCopilot\src\opticcopilot\api\server.py`
  **位置**: 替换 `_chat_stream` 函数（~line 164-270）

  **7 阶段流水线**:
  ```
  Stage 1: LLM 解析需求 → 提取 efl, f_number, fov, sensor, 类型
  Stage 2: KnowledgeAgent 搜索知识库 (273条, RAG)
  Stage 3: recommend_lens_form 推荐初始结构
  Stage 4: create_lens_system 在 Zemax 创建系统
  Stage 5: build_merit_function + optimize_lens
  Stage 6: analyze_lens (MTF + spot)
  Stage 7: LLM 综合生成设计报告 (带知识库引用)
  ```

  **SSE 事件**:
  ```
  _event("stage", "reasoning", "正在分析需求...")
  _event("stage", "searching", "正在搜索光学知识库...")  
  _event("stage", "designing", "正在推荐初始结构...")
  _event("stage", "creating", "正在连接Zemax创建系统...")
  _event("stage", "optimizing", "正在构建评价函数并优化...")
  _event("stage", "analyzing", "正在运行光学分析...")
  _event("stage", "synthesizing", "正在生成设计报告...")
  _event("content", "token", "...")  # 流式输出文本
  _event("complete", "complete", "")  # 完成信号
  ```

  **错误处理**: 每阶段独立 try/except，失败不阻断后续阶段
  **Zemax 不可用**: 优雅降级，显示提示信息，LLM 仍可基于知识库生成设计建议

- [ ] 3. 同步 C:\test 并重启验证

  ```powershell
  Copy-Item C:\OpticCopilot\src\opticcopilot\api\server.py C:\test\src\opticcopilot\api\server.py -Force
  Copy-Item C:\OpticCopilot\src\opticcopilot\web\templates\viewer.html C:\test\src\opticcopilot\web\templates\viewer.html -Force
  Get-Process -Name python -ErrorAction SilentlyContinue | Stop-Process -Force
  cd C:\test; python -m uvicorn opticcopilot.api.server:create_app --factory --host 127.0.0.1 --port 8000
  ```

- [ ] 4. 验证

  ```bash
  # Viewer 上传不再报 system_id 错误
  # Chat 输入 "设计一个50mm F4的库克三片式物镜" → 显示7阶段进度 + 设计报告
  ```

---

## 成功标准
- [ ] viewer 上传 .zmx 文件 → POST /api/analyze 不再报 "Missing required field: system_id"
- [ ] Chat 输入光学设计需求 → SSE 流显示 7 阶段进度
- [ ] 每阶段产出可见文本（需求解析、知识库检索、结构推荐、系统创建、优化、分析、报告）
- [ ] Zemax 不可用时优雅降级（不崩溃）
- [ ] KnowledgeAgent 被调用（搜索 273 条知识库）

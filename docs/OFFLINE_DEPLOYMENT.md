# OpticCopilot 离线部署指南

> 版本：v1.0 | 日期：2026-05-26
>
> 本文档说明如何在无网络环境的 Windows 电脑上部署 OpticCopilot 完整系统（含知识库、Agent、Zemax 集成）。

---

## 目录

1. [前置要求](#前置要求)
2. [离线包内容](#离线包内容)
3. [安装步骤](#安装步骤)
4. [本地 LLM 配置（离线 AI 问答）](#本地-llm-配置离线-ai-问答)
5. [OCR 模型配置](#ocr-模型配置)
6. [验证安装](#验证安装)
7. [故障排查](#故障排查)

---

## 前置要求

### 目标电脑（离线环境）

| 项目 | 要求 |
|------|------|
| **操作系统** | Windows 10/11 64位 |
| **Python** | 3.12.x（64位） |
| **内存** | ≥ 16GB（知识库向量搜索 + LLM 推理） |
| **磁盘空间** | ≥ 2GB（解压后占用） |
| **Zemax** | ANSYS Zemax OpticStudio + 有效 ZOS-API 许可证（可选，仅光学设计功能需要） |
| **LLM** | Ollama 或兼容 OpenAI API 的本地模型（可选，仅 AI 问答需要） |

### 准备电脑（有网络环境，用于生成离线包）

在同一台或另一台联网 Windows 电脑上执行：

```powershell
# 1. 克隆/准备 OpticCopilot 源码
# 2. 构建离线安装包
python build_offline.py --platform win_amd64 --python-version 3.12 --clean-incompatible

# 输出：opticcopilot_offline_py312_YYYYMMDD.zip（约 450MB）
```

---

## 离线包内容

解压 `opticcopilot_offline_py312_YYYYMMDD.zip` 后得到：

```
opticcopilot_offline_py312_YYYYMMDD/
├── src/                    # OpticCopilot 源码
├── pyproject.toml          # 项目配置
├── install.py              # 离线安装脚本
├── wheelhouse/             # Python wheel 依赖包（~202个）
├── data/                   # 数据目录
│   ├── vector_store/       # ChromaDB 向量知识库（已构建，273条）
│   └── pdfs/
│       └── markdown/       # 光学设计书籍 OCR 文本
├── configs/                # 配置文件
├── models/                 # OCR 模型文件（RapidOCR .onnx）
├── .env.example            # 环境变量示例
├── scripts/                # 辅助脚本
└── README.md
```

### 包含的核心依赖

| 功能 | 包 |
|------|-----|
| Zemax 连接 | `pythonnet`, `clr` |
| 知识库 | `chromadb`, `onnxruntime`, `sentence-transformers` |
| OCR | `docling`, `rapidocr`, `pillow` |
| LLM | `litellm`, `openai`（支持本地 Ollama/vLLM） |
| Web API | `fastapi`, `uvicorn`, `jinja2` |
| 报告生成 | `markdown`, `weasyprint` |
| 开发工具 | `pytest`, `mypy`, `ruff` |

---

## 安装步骤

### 1. 安装 Python 3.12

在离线电脑上安装 Python 3.12（64位）：
- 从 [python.org](https://www.python.org/downloads/release/python-3126/) 下载 `python-3.12.x-amd64.exe`
- 安装时勾选 **"Add Python to PATH"**
- 验证：`python --version` 应显示 `Python 3.12.x`

### 2. 解压离线包

```powershell
# 将 zip 复制到离线电脑，解压到任意目录，例如 C:\OpticCopilot\
Expand-Archive -Path "opticcopilot_offline_py312_20260526.zip" -DestinationPath "C:\OpticCopilot"
```

### 3. 运行离线安装

```powershell
cd C:\OpticCopilot
python install.py
```

`install.py` 会自动：
1. 从 `wheelhouse/` 安装所有依赖
2. 以可编辑模式安装 OpticCopilot
3. 验证核心功能

### 4. 配置环境变量

复制示例配置并编辑：

```powershell
copy .env.example .env
notepad .env
```

根据你的环境修改以下关键配置：

**Zemax 路径**（如果安装了 Zemax）：
```env
OPTICCOPILOT_ZEMAX__INSTALLATION_PATH=C:\Program Files\Ansys Zemax OpticStudio 2026 R1
```

这里必须填写直接包含 `ZOSAPI.dll` 的 OpticStudio 程序安装目录；不要填写
`Documents\Zemax` 这类用户数据目录。

**知识库路径**（默认已配置，一般无需修改）：
```env
OPTICCOPILOT_KNOWLEDGE__STORE_PATH=C:\OpticCopilot\data\vector_store
```

---

## 本地 LLM 配置（离线 AI 问答）

OpticCopilot 的 KnowledgeAgent 需要 LLM 来生成搜索查询和综合回答。离线环境下，推荐使用 **Ollama** 运行本地模型。

### 方案 A：Ollama（推荐）

#### 在有网络电脑上下载 Ollama 和模型

1. 从 [ollama.com](https://ollama.com) 下载 Ollama Windows 安装包
2. 安装后下载模型：
   ```powershell
   # 推荐中文支持好的模型（7B-14B 参数，适合 16GB 内存）
   ollama pull qwen2.5:7b
   
   # 或 llama3.1（英文为主，推理能力强）
   ollama pull llama3.1:8b
   ```
3. 将 Ollama 安装目录（含模型文件）复制到离线电脑
   - 模型默认位于 `C:\Users\<用户名>\.ollama\models\`

#### 在离线电脑上配置

1. 安装 Ollama
2. 将模型文件复制到对应目录
3. 启动 Ollama 服务：
   ```powershell
   ollama serve
   ```
4. 配置 `.env`：
   ```env
   OPTICCOPILOT_LLM__PROVIDER=ollama
   OPTICCOPILOT_LLM__MODEL=qwen2.5:7b
   OPTICCOPILOT_LLM__API_BASE=http://localhost:11434
   OPTICCOPILOT_LLM__API_KEY=
   OPTICCOPILOT_LLM__TEMPERATURE=0.1
   OPTICCOPILOT_LLM__MAX_TOKENS=4096
   OPTICCOPILOT_LLM__TIMEOUT=120
   ```

### 方案 B：vLLM（GPU 可用时）

如果有 NVIDIA GPU，可使用 vLLM 获得更高性能：

```powershell
# 在有网络电脑上
pip install vllm
python -m vllm.entrypoints.openai.api_server --model Qwen/Qwen2.5-7B-Instruct --port 8000

# 离线部署类似 Ollama，复制模型权重和 vLLM 环境
```

`.env` 配置：
```env
OPTICCOPILOT_LLM__PROVIDER=openai
OPTICCOPILOT_LLM__MODEL=Qwen/Qwen2.5-7B-Instruct
OPTICCOPILOT_LLM__API_BASE=http://localhost:8000/v1
OPTICCOPILOT_LLM__API_KEY=not-needed
```

### 方案 C：llama.cpp（低资源）

如果内存有限（8GB），可使用量化模型：

```env
OPTICCOPILOT_LLM__PROVIDER=openai
OPTICCOPILOT_LLM__MODEL=llama3.1:8b
OPTICCOPILOT_LLM__API_BASE=http://localhost:8080/v1
```

---

## OCR 模型配置

离线包已包含 RapidOCR 所需的 ONNX 模型文件（位于 `models/` 目录）。安装脚本会自动将它们复制到正确的位置。

如果手动安装或模型缺失，执行：

```powershell
python -c "
import shutil
from pathlib import Path
import rapidocr

src = Path('models')
dst = Path(rapidocr.__file__).parent / 'models'
if src.exists():
    shutil.copytree(src, dst, dirs_exist_ok=True)
    print(f'OCR models copied to {dst}')
else:
    print('models/ directory not found in offline package')
"
```

### OCR 模型文件清单

| 文件 | 大小 | 用途 |
|------|------|------|
| `ch_PP-OCRv4_det_infer.onnx` | 4.5MB | 文本检测（标准版） |
| `ch_PP-OCRv4_det_mobile.onnx` | 4.5MB | 文本检测（轻量版） |
| `ch_PP-OCRv4_rec_infer.onnx` | 10.4MB | 文本识别（标准版） |
| `ch_PP-OCRv4_rec_mobile.onnx` | 10.4MB | 文本识别（轻量版） |
| `ch_ppocr_mobile_v2.0_cls_infer.onnx` | 0.6MB | 方向分类（标准版） |
| `ch_ppocr_mobile_v2.0_cls_mobile.onnx` | 0.6MB | 方向分类（轻量版） |

> 总计约 31MB。标准版精度更高，轻量版速度更快。默认使用标准版。

---

## 验证安装

### 1. 基础功能测试

```powershell
# 测试 Python 导入
python -c "import opticcopilot; print('OK')"

# 测试知识库搜索
python -c "
from opticcopilot.tools.registry import ToolRegistry, register_all
registry = ToolRegistry()
register_all(registry)
result = registry.call('search_optical_knowledge', query='阻尼最小二乘法', n_results=3)
print(f'Search OK: {result.success}, results: {result.data.get(\"count\", 0)}')
"

# 测试 Zemax 连接（如果安装了 Zemax）
python -c "
from opticcopilot.zemax.connection import ZemaxConnection
conn = ZemaxConnection()
conn.connect(mode='standalone')
print(f'Zemax version: {conn.get_version()}')
conn.disconnect()
"
```

### 2. LLM 测试（如果配置了本地 LLM）

```powershell
python -c "
from opticcopilot.core.llm import LLMClient
client = LLMClient()
result = client.complete(messages=[{'role': 'user', 'content': 'Hello'}])
print(f'LLM OK: {result[\"content\"][:50]}...')
"
```

### 3. Agent RAG 测试

```powershell
python test_knowledge_integration.py
```

预期输出：
```
=== Test 1: Tool Registry ===
Total tools: 19
search_optical_knowledge registered: True
=== Test 2: Direct Tool Call ===
Success: True
Results count: 3
=== Test 3: ToolRouter Call ===
Success: True
=== Test 4: KnowledgeAgent Rule-Based ===
Success: False
Message: I cannot answer this question without searching...
=== All Tests Passed ===
```

---

## 故障排查

### "No module named 'rapidocr'"

**原因**：wheelhouse 中缺少 rapidocr 包，或 OCR 模型未复制。

**解决**：
```powershell
# 手动安装
pip install --no-index --find-links=wheelhouse rapidocr-onnxruntime

# 复制模型
python -c "
import shutil; import rapidocr; from pathlib import Path
shutil.copytree('models', Path(rapidocr.__file__).parent / 'models', dirs_exist_ok=True)
"
```

### "Cannot connect to LLM" / "Connection refused"

**原因**：本地 LLM 服务未启动，或 `.env` 配置错误。

**解决**：
1. 确认 Ollama 服务运行：`ollama serve`
2. 确认模型已下载：`ollama list`
3. 检查 `.env` 中的 `API_BASE` 和 `MODEL`
4. 测试直接连接：`curl http://localhost:11434/api/tags`

### "sqlite3 version too old" / ChromaDB 错误

**原因**：Python 内置 sqlite3 版本低于 3.35.0。

**解决**：
```powershell
pip install --no-index --find-links=wheelhouse pysqlite3-binary
```

### "std::bad_alloc" / 内存溢出（OCR 时）

**原因**：扫描版 PDF 页数过多，docling 内存不足。

**解决**：将 PDF 拆分为 10 页以下的小 chunk 再 OCR：
```python
from opticcopilot.knowledge.ingest import ingest_pdf
# 使用小 chunk_size 参数
```

### 向量搜索结果为空

**原因**：向量库路径错误或数据损坏。

**解决**：
```powershell
# 检查向量库存在
ls data\vector_store\

# 重新构建（如果需要）
python -c "
from opticcopilot.knowledge.store import ChromaKnowledgeStore
from opticcopilot.knowledge.ingest import ingest_markdown

store = ChromaKnowledgeStore()
ingest_markdown(store, 'data/pdfs/markdown/STRUCTURED_KNOWLEDGE.md', category='structured')
ingest_markdown(store, 'data/pdfs/markdown/FULL_BOOK.md', category='book')
"
```

### ONNX Runtime 错误

**原因**：onnxruntime 未正确安装或缺少 Visual C++ Redistributable。

**解决**：
1. 安装 [Visual C++ Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe)
2. 重新安装 onnxruntime：
   ```powershell
   pip install --no-index --find-links=wheelhouse onnxruntime
   ```

---

## 附录：离线包构建（供维护者参考）

```powershell
# 完整构建命令（含清理不兼容 wheel）
python build_offline.py `
  --platform win_amd64 `
  --python-version 3.12 `
  --extras zemax,knowledge,web,llm,report,dev `
  --clean-incompatible

# 仅更新 OCR 模型（不重新下载 wheels）
python build_offline.py --skip-download --skip-archive
# 然后手动将 models/ 复制到离线包
```

---

*本文档由 OpticCopilot 系统自动生成。*

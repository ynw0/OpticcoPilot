param(
    [string]$Python = "python"
)

# 在离线电脑上运行。
# 前置：离线机已安装与打包机相同小版本的 Python，以及 Zemax OpticStudio。

$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$package = Split-Path -Parent $repo   # 离线包根目录（含 wheelhouse）
$wheelhouse = Join-Path $package "wheelhouse"
$versionFile = Join-Path $package "python-version.txt"

function Stop-Install([string]$Message) {
    Write-Error $Message
    exit 1
}

function Invoke-Step([scriptblock]$Step, [string]$ErrorMessage) {
    & $Step
    if ($LASTEXITCODE -ne 0) { Stop-Install $ErrorMessage }
}

if (-not (Test-Path $wheelhouse)) { Stop-Install "未找到 $wheelhouse" }

$pythonVersion = & $Python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or -not $pythonVersion) {
    Stop-Install "无法运行 Python：$Python。请先安装 Python，并确认 python 在 PATH 中。"
}
$pythonVersion = $pythonVersion.Trim()
if (Test-Path $versionFile) {
    $packagedVersion = (Get-Content -Raw -Path $versionFile).Trim()
    if ($packagedVersion -and $packagedVersion -ne $pythonVersion) {
        Stop-Install "Python 小版本不匹配：离线包为 $packagedVersion，当前机器为 $pythonVersion。请用相同 Python 小版本重新打包或安装。"
    }
}

# 1. 建 venv 并离线安装依赖
Write-Host "==> 创建虚拟环境并离线安装依赖"
Invoke-Step { & $Python -m venv (Join-Path $repo ".venv") } "创建虚拟环境失败"
$python = Join-Path $repo ".venv\Scripts\python.exe"
Invoke-Step { & $python -m pip install --no-index --find-links $wheelhouse --upgrade pip setuptools wheel } "pip/setuptools/wheel 离线安装失败"
Invoke-Step { & $python -m pip install --no-index --find-links $wheelhouse -e "$repo[zemax]" } "OpticCopilot 基础依赖安装失败"

# 搜索工具运行时依赖。不能用 .[knowledge]，因为 PDF 摄入的 docling 不是必需运行依赖，
# 且通常不会随轻量离线包一起分发。
$knowledgeRuntimeDeps = @("chromadb", "onnxruntime", "langchain-text-splitters")
Invoke-Step { & $python -m pip install --no-index --find-links $wheelhouse @knowledgeRuntimeDeps } "知识库运行依赖安装失败"

# LangGraph 引擎用 ChatOpenAI 直连后端：不再需要 claude CLI，也不再需要 LiteLLM proxy。

Write-Host "==> 验证关键模块"
Invoke-Step { & $python -c "import opticcopilot, langgraph, langchain_openai, chromadb, onnxruntime; print('runtime imports ok')" } "关键模块导入验证失败"

Write-Host @"

安装完成。离线机使用说明：
1. 启动: .\.venv\Scripts\python.exe -m opticcopilot
2. 首次进入配置向导选「OpenAI 兼容后端 (直连)」，填本机 LM Studio 或
   服务器 vLLM/SGLang 的地址（如 http://192.168.1.50:8000/v1）。
   应用通过 ChatOpenAI 直连该后端，无需任何 proxy。
"@
exit 0

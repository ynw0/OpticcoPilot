param(
    [string]$Python = "python",
    [switch]$NoLiteLLM
)

# 在离线电脑上运行。
# 前置：离线机已安装与打包机相同小版本的 Python，以及 Zemax OpticStudio。

$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$package = Split-Path -Parent $repo   # 离线包根目录（含 wheelhouse / claude.exe）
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

# litellm（如果打包时带了 -IncludeLiteLLM）
if (-not $NoLiteLLM) {
    $hasLiteLLM = Get-ChildItem -Path $wheelhouse -Filter "litellm-*.whl" -ErrorAction SilentlyContinue
    if ($hasLiteLLM) {
        Invoke-Step { & $python -m pip install --no-index --find-links $wheelhouse "litellm[proxy]" } "LiteLLM 离线安装失败"
    } else {
        Write-Warning "wheelhouse 中没有 litellm wheel；如需本地 LiteLLM Proxy，请在联网机打包时加 -IncludeLiteLLM。"
    }
}

# 2. 安装 claude CLI（agent 运行时，单文件，无需登录）
$claudeSrc = Join-Path $package "claude.exe"
$claudeDst = "$env:USERPROFILE\.local\bin"
if (Test-Path $claudeSrc) {
    New-Item -ItemType Directory -Force $claudeDst | Out-Null
    Copy-Item $claudeSrc (Join-Path $claudeDst "claude.exe") -Force
    Write-Host "==> claude CLI 已安装到 $claudeDst"
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $pathParts = @($userPath -split ";" | Where-Object { $_ })
    if (-not ($pathParts | Where-Object { $_.TrimEnd("\") -ieq $claudeDst.TrimEnd("\") })) {
        [Environment]::SetEnvironmentVariable("Path", (($pathParts + $claudeDst) -join ";"), "User")
        $env:Path = (($env:Path -split ";" | Where-Object { $_ }) + $claudeDst) -join ";"
        Write-Host "==> 已把 claude CLI 目录加入用户 PATH；新终端会自动生效"
    }
} else {
    Write-Warning "未找到 $claudeSrc；如需 Claude Agent SDK CLI，请确认打包机存在 claude.exe。"
}

Write-Host "==> 验证关键模块"
Invoke-Step { & $python -c "import opticcopilot, claude_agent_sdk, chromadb, onnxruntime; print('runtime imports ok')" } "关键模块导入验证失败"
if (-not $NoLiteLLM -and (Get-ChildItem -Path $wheelhouse -Filter "litellm-*.whl" -ErrorAction SilentlyContinue)) {
    Invoke-Step { & $python -c "import litellm; print('litellm import ok')" } "LiteLLM 导入验证失败"
}

Write-Host @"

安装完成。离线机使用说明：
1. 离线环境无法访问 Claude 官方模型，启动后在配置向导选择
   「本地模型 (LiteLLM Proxy)」或「自定义 Anthropic 兼容端点」（局域网推理服务）。
2. 先启动本地推理服务（vLLM/SGLang）和 LiteLLM Proxy: .\scripts\start_litellm.ps1
3. 启动: .\.venv\Scripts\python.exe -m opticcopilot
"@
exit 0

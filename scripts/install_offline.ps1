# 在离线电脑上运行（位于离线包的 OpticCopilot 目录内）。
# 前置：离线机已安装 Python 3.11+ 和 Zemax OpticStudio。
$repo = Split-Path -Parent $PSScriptRoot
$package = Split-Path -Parent $repo   # 离线包根目录（含 wheelhouse / claude.exe）
$wheelhouse = Join-Path $package "wheelhouse"

if (-not (Test-Path $wheelhouse)) { Write-Error "未找到 $wheelhouse"; exit 1 }

# 1. 建 venv 并离线安装依赖
Write-Host "==> 创建虚拟环境并离线安装依赖"
python -m venv (Join-Path $repo ".venv")
$python = Join-Path $repo ".venv\Scripts\python.exe"
& $python -m pip install --no-index --find-links $wheelhouse --upgrade pip
& $python -m pip install --no-index --find-links $wheelhouse -e "$repo[zemax]"
if ($LASTEXITCODE -ne 0) { Write-Error "依赖安装失败"; exit 1 }

# litellm（如果打包时带了 -IncludeLiteLLM）
& $python -m pip install --no-index --find-links $wheelhouse "litellm[proxy]" 2>$null

# 2. 安装 claude CLI（agent 运行时，单文件，无需登录）
$claudeSrc = Join-Path $package "claude.exe"
$claudeDst = "$env:USERPROFILE\.local\bin"
if (Test-Path $claudeSrc) {
    New-Item -ItemType Directory -Force $claudeDst | Out-Null
    Copy-Item $claudeSrc (Join-Path $claudeDst "claude.exe") -Force
    Write-Host "==> claude CLI 已安装到 $claudeDst"
}

Write-Host @"

安装完成。离线机使用说明：
1. 离线环境无法访问 Claude 官方模型，启动后在配置向导选择
   「本地模型 (LiteLLM Proxy)」或「自定义 Anthropic 兼容端点」（局域网推理服务）。
2. 先启动本地推理服务（vLLM/SGLang）和 LiteLLM Proxy: .\scripts\start_litellm.ps1
3. 启动: .\.venv\Scripts\python.exe -m opticcopilot
"@

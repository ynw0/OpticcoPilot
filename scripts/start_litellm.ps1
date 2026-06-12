param(
    [int]$Port = 4000
)

# 启动本地 LiteLLM Proxy（把 vLLM/SGLang 等 OpenAI 兼容后端转成 Anthropic 格式）
# 配置文件由首次配置向导生成: configs\litellm_config.yaml

$repo = Split-Path -Parent $PSScriptRoot
# wheelhouse 可能在仓库内（开发机）或离线包根目录（部署机）
$wheelhouse = @((Join-Path $repo "wheelhouse"), (Join-Path (Split-Path -Parent $repo) "wheelhouse")) |
    Where-Object { Test-Path $_ } | Select-Object -First 1
$python = Join-Path $repo ".venv\Scripts\python.exe"
$config = Join-Path $repo "configs\litellm_config.yaml"

if (-not (Test-Path $config)) {
    Write-Error "未找到 $config —— 先运行 OpticCopilot 的首次配置向导（python -m opticcopilot --reconfigure）"
    exit 1
}

& $python -c "import litellm" 2>$null
if ($LASTEXITCODE -ne 0) {
    if ($wheelhouse) {
        Write-Host "从离线 wheelhouse 安装 litellm[proxy]..."
        & $python -m pip install --no-index --find-links $wheelhouse "litellm[proxy]"
    } else {
        Write-Error "litellm 未安装，且未找到离线 wheelhouse。请在联网机打包时加 -IncludeLiteLLM。"
        exit 1
    }
    if ($LASTEXITCODE -ne 0) { Write-Error "LiteLLM 离线安装失败"; exit 1 }
}

Write-Host "LiteLLM Proxy 启动中: http://127.0.0.1:$Port  (config: $config)"
# litellm 包没有 __main__，须经 console script 启动；强制 UTF-8 防 GBK 读配置炸
$env:PYTHONUTF8 = "1"
& (Join-Path $repo ".venv\Scripts\litellm.exe") --config $config --port $Port --host 127.0.0.1

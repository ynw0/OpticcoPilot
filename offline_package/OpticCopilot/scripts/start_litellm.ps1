# 启动本地 LiteLLM Proxy（把 vLLM/SGLang 等 OpenAI 兼容后端转成 Anthropic 格式）
# 配置文件由首次配置向导生成: configs\litellm_config.yaml
param(
    [int]$Port = 4000
)

$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
$config = Join-Path $repo "configs\litellm_config.yaml"

if (-not (Test-Path $config)) {
    Write-Error "未找到 $config —— 先运行 OpticCopilot 的首次配置向导（python -m opticcopilot --reconfigure）"
    exit 1
}

& $python -c "import litellm" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "安装 litellm[proxy]..."
    & $python -m pip install "litellm[proxy]"
}

Write-Host "LiteLLM Proxy 启动中: http://127.0.0.1:$Port  (config: $config)"
& $python -m litellm --config $config --port $Port --host 127.0.0.1

param(
    [string]$OutDir = "",
    [switch]$IncludeLiteLLM
)

# 在联网机器上运行：打一个可拷到离线电脑的完整安装包。
# 用法: .\scripts\package_offline.ps1 [-OutDir D:\opticcopilot_offline] [-IncludeLiteLLM]

$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not $OutDir) { $OutDir = Join-Path $repo "offline_package" }

Write-Host "==> 输出目录: $OutDir"
New-Item -ItemType Directory -Force "$OutDir\wheelhouse" | Out-Null
$pythonVersion = & $python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or -not $pythonVersion) { Write-Error "无法获取打包 Python 版本"; exit 1 }
$pythonVersion = $pythonVersion.Trim()
Set-Content -Path (Join-Path $OutDir "python-version.txt") -Value $pythonVersion -Encoding UTF8

# 1. 下载全部 Python 依赖 wheel（与 pyproject 保持一致）
# agent 核心是 LangGraph（ChatOpenAI 直连本地后端，不再需要 LiteLLM proxy）
$deps = @(
    "langgraph>=1.2.0", "langchain-core>=1.4.0",
    "langchain-openai>=1.3.0", "langchain-anthropic>=1.4.0",
    "rich>=13.0.0", "prompt-toolkit>=3.0.50",
    "jinja2>=3.1.0", "matplotlib>=3.9.0",
    "chromadb", "onnxruntime", "langchain-text-splitters>=0.3",
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.34.0", "websockets>=13.0",
    "pydantic>=2.10.0", "pydantic-settings>=2.7.0", "structlog>=24.4.0",
    "lark>=1.2.0", "pythonnet>=3.0.0",
    "pip", "setuptools", "wheel"
)
& $python -m pip download -d "$OutDir\wheelhouse" @deps
if ($LASTEXITCODE -ne 0) { Write-Error "依赖下载失败"; exit 1 }

# 2. 拷贝项目源码（排除环境与缓存）
Write-Host "==> 拷贝项目源码"
$outDirFull = [System.IO.Path]::GetFullPath($OutDir)
$src = Join-Path $outDirFull "OpticCopilot"
if (Test-Path -LiteralPath $src) {
    $srcFull = (Resolve-Path -LiteralPath $src).Path
    if (-not $srcFull.StartsWith($outDirFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Error "拒绝清理异常目标目录: $srcFull"
        exit 1
    }
    Remove-Item -LiteralPath $srcFull -Recurse -Force
}
# robocopy /XD 只认目录名或绝对路径——data 下的运行时目录（会话/向量库/诊断等
# 测试环境数据）必须用绝对路径排除，相对路径会被静默忽略导致数据泄漏进离线包
$excludeNames = @(
    ".venv", ".git", ".claude", "node_modules", "offline_package", "Claude-Code-main",
    "OpticPlugin", ".mypy_cache", ".pytest_cache", ".ruff_cache", "logs", "build",
    "wheelhouse", ".tmp_smoke", ".omo", ".sisyphus", "__pycache__"
)
$excludeDataDirs = @(
    "vector_store", "processed", "diagnostics", "logs", "outputs",
    "versions", "conversations", "sessions"
) | ForEach-Object { Join-Path $repo "data\$_" }
robocopy $repo $src /E /XD @excludeNames @excludeDataDirs /XF *.pyc .env model_provider.json litellm_config.yaml /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { Write-Error "源码拷贝失败"; exit 1 }

# 3. claude CLI（自包含单文件二进制，离线机不需要登录，
#    用本地模型时凭 ANTHROPIC_AUTH_TOKEN 即可工作）
Write-Host "==> 拷贝 claude CLI"
$claude = "$env:USERPROFILE\.local\bin\claude.exe"
if (-not (Test-Path $claude)) { Write-Error "未找到 $claude"; exit 1 }
Copy-Item $claude (Join-Path $OutDir "claude.exe") -Force

Write-Host @"

打包完成: $OutDir
拷贝整个目录到离线电脑后，在该目录运行: .\OpticCopilot\scripts\install_offline.ps1
"@
exit 0  # robocopy 成功时返回 1，避免它泄漏为脚本退出码

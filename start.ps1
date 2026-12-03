param([switch]$SemanticSearch, [switch]$LocalPlanner, [switch]$LocalGeneration, [switch]$BuildFrontend)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($BuildFrontend) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw '前端构建需要 Node.js 22.12+ 或 24 LTS。' }
    Push-Location -LiteralPath (Join-Path $PSScriptRoot 'frontend')
    try {
        npm ci
        if ($LASTEXITCODE -ne 0) { throw 'Vue 前端依赖安装失败' }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Vue 前端构建失败' }
    } finally { Pop-Location }
}
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'static/index.html'))) {
    throw '缺少前端构建文件，请运行 ./start.ps1 -BuildFrontend。'
}
$projectVenv = Join-Path $PSScriptRoot '.paperdesk-venv'
$projectPython = Join-Path $projectVenv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $projectPython)) {
    python -m venv $projectVenv
    if ($LASTEXITCODE -ne 0) { throw '无法创建 Python 虚拟环境' }
}
$requirementsHash = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot 'requirements.txt') -Algorithm SHA256).Hash
$requirementsStamp = Join-Path $projectVenv 'requirements.sha256'
$installedHash = if (Test-Path -LiteralPath $requirementsStamp) { (Get-Content -LiteralPath $requirementsStamp -Raw).Trim() } else { '' }
if ($installedHash -ne $requirementsHash) {
    & $projectPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw '依赖安装失败，请检查网络后重试' }
    Set-Content -LiteralPath $requirementsStamp -Value $requirementsHash
}
if ($SemanticSearch) {
    $searchHash = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot 'requirements-search.txt') -Algorithm SHA256).Hash
    $searchStamp = Join-Path $projectVenv 'requirements-search.sha256'
    $installedSearch = if (Test-Path -LiteralPath $searchStamp) { (Get-Content -LiteralPath $searchStamp -Raw).Trim() } else { '' }
    if ($installedSearch -ne "$requirementsHash/$searchHash") {
        & $projectPython -m pip install -r requirements.txt -r requirements-search.txt
        if ($LASTEXITCODE -ne 0) { throw '语义检索依赖安装失败，请检查网络后重试' }
        Set-Content -LiteralPath $searchStamp -Value "$requirementsHash/$searchHash"
    }
}
if ($LocalGeneration) { $env:PAPERDESK_LOCAL_GENERATION = '1' }
if ($LocalPlanner -or $LocalGeneration) {
    if (-not $env:PAPERDESK_QWEN_MODEL) {
        $env:PAPERDESK_QWEN_MODEL = Join-Path $PSScriptRoot 'data/models/qwen3-1.7b-base'
    }
    if (-not $env:PAPERDESK_QWEN_ADAPTER) {
        $env:PAPERDESK_QWEN_ADAPTER = Join-Path $PSScriptRoot 'data/models/qwen3-1.7b-search-pilot/adapter'
    }
    if (-not (Test-Path -LiteralPath $env:PAPERDESK_QWEN_MODEL -PathType Container) -or
        -not (Test-Path -LiteralPath $env:PAPERDESK_QWEN_ADAPTER -PathType Container)) {
        throw '找不到本地 Qwen 模型或微调权重目录'
    }
    & $projectPython -c "import torch, peft, bitsandbytes; raise SystemExit(0 if torch.cuda.is_available() else 1)"
    if ($LASTEXITCODE -ne 0) { throw '本地 Qwen 需要支持 CUDA 的 PyTorch、PEFT 和 bitsandbytes' }
}
& $projectPython -m uvicorn paperdesk.api:app --host 127.0.0.1 --port 8060

#requires -Version 5.1
# 一键安装依赖：创建 .venv + Python 包 + 两个前端的 npm 依赖
# 用法：.\install.ps1             （推荐，约 1-2 分钟）
#       .\install.ps1 -WithElectron  （额外下载桌面端运行时，约 100MB，可能较慢）
[CmdletBinding()]
param([switch]$WithElectron)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

function Step($message) { Write-Host "[install] $message" -ForegroundColor Cyan }
function Warn($message) { Write-Host "[install] $message" -ForegroundColor Yellow }
function Fail($message) { Write-Host "[install] $message" -ForegroundColor Red; exit 1 }

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { Fail '找不到 python，请先安装 Python 3.12+ 并加入 PATH' }

$venvDir = Join-Path $Root '.venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'

if (-not (Test-Path $venvPython)) {
    Step '创建虚拟环境 .venv'
    & $python.Source -m venv $venvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        Fail '创建 .venv 失败（可尝试：python -m venv .venv）'
    }
}

Step '升级 venv 里的 pip'
& $venvPython -m pip install --upgrade pip --quiet

$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npm) { $npm = Get-Command npm -ErrorAction SilentlyContinue }
if (-not $npm) { Fail '找不到 npm，请先安装 Node.js 18+ 并加入 PATH' }

Step '安装 Python 依赖（server）'
& $venvPython -m pip install -r (Join-Path $Root 'server\requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'server 依赖安装失败' }

Step '安装 Python 依赖（win_py）'
& $venvPython -m pip install -r (Join-Path $Root 'win_py\requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'win_py 依赖安装失败' }

Step '安装 admin_web 依赖'
& $npm.Source --prefix (Join-Path $Root 'admin_web') install
if ($LASTEXITCODE -ne 0) { Fail 'admin_web 依赖安装失败' }

Step '安装 win_app 依赖'
& $npm.Source --prefix (Join-Path $Root 'win_app') install
if ($LASTEXITCODE -ne 0) { Fail 'win_app 依赖安装失败' }

$electron = Join-Path $Root 'win_app\node_modules\electron\dist\electron.exe'
if (-not (Test-Path $electron)) {
    if ($WithElectron) {
        Step '安装 Electron 运行时'
        $installer = Join-Path $Root 'win_app\node_modules\electron\install.js'
        if (-not (Test-Path $installer)) { Fail '缺少 electron/install.js，请先删除 win_app\node_modules 再重试' }
        Push-Location (Join-Path $Root 'win_app')
        try { & node $installer } finally { Pop-Location }
        if (-not (Test-Path $electron)) { Fail 'Electron 运行时安装失败（检查网络或代理）' }
    } else {
        Warn '跳过桌面端运行时（约 100MB）。需要时执行：.\install.ps1 -WithElectron'
        Warn '本机若已有 electron 缓存（%LOCALAPPDATA%\electron\Cache），这一步通常几秒完成'
    }
}

Write-Host ''
Write-Host '安装完成。启动开发环境：.\start_dev.ps1' -ForegroundColor Green
Write-Host '跑测试请用 venv：.\.venv\Scripts\python scripts\run_all_tests.py' -ForegroundColor Green

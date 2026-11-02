#requires -Version 5.1
# 一键安装依赖：Python 包 + 两个前端的 npm 依赖 + Electron 运行时
# 用法：右键"使用 PowerShell 运行"，或在 pw 中执行 .\install.ps1

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

function Step($message) { Write-Host "[install] $message" -ForegroundColor Cyan }
function Fail($message) { Write-Host "[install] $message" -ForegroundColor Red; exit 1 }

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { Fail '找不到 python，请先安装 Python 3.12+ 并加入 PATH' }

$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npm) { $npm = Get-Command npm -ErrorAction SilentlyContinue }
if (-not $npm) { Fail '找不到 npm，请先安装 Node.js 18+ 并加入 PATH' }

Step '安装 Python 依赖（server）'
& $python.Source -m pip install -r (Join-Path $Root 'server\requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'server 依赖安装失败' }

Step '安装 Python 依赖（win_py）'
& $python.Source -m pip install -r (Join-Path $Root 'win_py\requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'win_py 依赖安装失败' }

Step '安装 admin_web 依赖'
& $npm.Source --prefix (Join-Path $Root 'admin_web') install
if ($LASTEXITCODE -ne 0) { Fail 'admin_web 依赖安装失败' }

Step '安装 win_app 依赖'
& $npm.Source --prefix (Join-Path $Root 'win_app') install
if ($LASTEXITCODE -ne 0) { Fail 'win_app 依赖安装失败' }

$electron = Join-Path $Root 'win_app\node_modules\electron\dist\electron.exe'
if (-not (Test-Path $electron)) {
    Step '下载 Electron 运行时（约 100MB，只需一次）'
    $installer = Join-Path $Root 'win_app\node_modules\electron\install.js'
    if (Test-Path $installer) {
        Push-Location (Join-Path $Root 'win_app')
        try { & node $installer } finally { Pop-Location }
    } else {
        Write-Host '[install] 未找到 electron/install.js，桌面端可能无法启动' -ForegroundColor Yellow
    }
}

Write-Host ''
Write-Host '安装完成。启动开发环境：.\start_dev.ps1' -ForegroundColor Green

#requires -Version 5.1
# 由 start_dev.ps1 在独立窗口里调用，显示本地后端的实时日志
param([int]$Port = 8765, [int]$ServerPort = 18080, [switch]$NoReload)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Host.UI.RawUI.WindowTitle = "[win_py] 点读书 本地后端  :$Port"

$env:WINPY_PORT = "$Port"
$env:WINPY_DATA_DIR = Join-Path $Root 'win_py\data'
$env:WINPY_TEMPLATES = Join-Path $Root 'templates'
$env:WINPY_CLOUD_URL = "http://127.0.0.1:$ServerPort/api/v1"
$env:PYTHONUNBUFFERED = '1'

$venvPython = Join-Path $Root '.venv\Scripts\python.exe'
$appDir = Join-Path $Root 'win_py'
Set-Location $appDir

Write-Host "[win_py] http://127.0.0.1:$Port   （token: win_py\data\local_token）" -ForegroundColor Cyan
Write-Host "[win_py] Ctrl+C 停止；关闭窗口即结束服务" -ForegroundColor DarkGray

$uvicornArgs = @(
    '-u', '-m', 'uvicorn', 'app.main:app',
    '--host', '127.0.0.1', '--port', "$Port"
)
if (-not $NoReload) {
    # 只监听 app 包：data/、templates/ 的写入不应触发重启
    $uvicornArgs += @(
        '--reload',
        '--reload-dir', (Join-Path $appDir 'app'),
        '--reload-delay', '0.5'
    )
    Write-Host "[win_py] 热更新已开启（监听 win_py\app）" -ForegroundColor DarkGray
}

& $venvPython @uvicornArgs

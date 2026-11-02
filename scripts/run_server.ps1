#requires -Version 5.1
# 由 start_dev.ps1 在独立窗口里调用，显示云端 API 的实时日志
param([int]$Port = 18080)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Host.UI.RawUI.WindowTitle = "[server] 点读书 云端 API  :$Port"

$env:MOCK_PROVIDERS = '1'
$env:DATABASE_URL = 'sqlite:///' + ((Join-Path $Root 'server\data\app.db') -replace '\\', '/')
$env:JWT_SECRET = 'dev-jwt-secret-change-me'
$env:MACHINE_SALT = 'dev-machine-salt'
$env:PYTHONUNBUFFERED = '1'

$venvPython = Join-Path $Root '.venv\Scripts\python.exe'
Set-Location (Join-Path $Root 'server')

Write-Host "[server] http://127.0.0.1:$Port/docs" -ForegroundColor Cyan
Write-Host "[server] Ctrl+C 停止；关闭窗口即结束服务" -ForegroundColor DarkGray

& $venvPython -u -m uvicorn app.main:app --host 127.0.0.1 --port $Port

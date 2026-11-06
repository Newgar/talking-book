#requires -Version 5.1
# 由 start_dev.ps1 在独立窗口里调用，显示云端 API 的实时日志
param([int]$Port = 18080, [switch]$NoReload)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Host.UI.RawUI.WindowTitle = "[server] 点读书 云端 API  :$Port"

# 读取 server\.env（存在则覆盖同名环境变量）；没有配置时保持离线 mock 模式
$envFile = Join-Path $Root 'server\.env'
if (Test-Path $envFile) {
    Get-Content $envFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith('#')) { return }
        $index = $line.IndexOf('=')
        if ($index -lt 1) { return }
        $name = $line.Substring(0, $index).Trim()
        $value = $line.Substring($index + 1).Trim().Trim('"')
        if ($name) { Set-Item -Path "env:$name" -Value $value }
    }
    Write-Host "[server] 已加载 server\.env" -ForegroundColor DarkGray
}

$env:MOCK_PROVIDERS = if ($env:MOCK_PROVIDERS) { $env:MOCK_PROVIDERS } else { '1' }
$env:DATABASE_URL = if ($env:DATABASE_URL) { $env:DATABASE_URL } else { 'sqlite:///' + ((Join-Path $Root 'server\data\app.db') -replace '\\', '/') }
$env:JWT_SECRET = if ($env:JWT_SECRET) { $env:JWT_SECRET } else { 'dev-jwt-secret-change-me' }
$env:MACHINE_SALT = if ($env:MACHINE_SALT) { $env:MACHINE_SALT } else { 'dev-machine-salt' }
$env:PYTHONUNBUFFERED = '1'

$venvPython = Join-Path $Root '.venv\Scripts\python.exe'
$appDir = Join-Path $Root 'server'
Set-Location $appDir

Write-Host "[server] http://127.0.0.1:$Port/docs" -ForegroundColor Cyan
Write-Host "[server] Ctrl+C 停止；关闭窗口即结束服务" -ForegroundColor DarkGray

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
    Write-Host "[server] 热更新已开启（监听 server\app）" -ForegroundColor DarkGray
}

& $venvPython @uvicornArgs

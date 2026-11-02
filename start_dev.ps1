#requires -Version 5.1
# 一键启动全部开发服务：云端 + 本地后端 + 运营后台 + 桌面端
# 用法：.\start_dev.ps1      （重复运行会先停掉上一次）
# 停止：.\stop_dev.ps1 或 scripts\dev-stop.ps1

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) } catch { }
$Root = $PSScriptRoot
$RunDir = Join-Path $Root '.run'
$LogDir = Join-Path $RunDir 'logs'
$PidFile = Join-Path $RunDir 'pids.json'

$ServerPort = 18080
$WinPyPort = 8765
$AdminPort = 5173

New-Item -ItemType Directory -Force -Path $LogDir, (Join-Path $Root 'win_py\data'), (Join-Path $Root 'server\data') | Out-Null

function Step($message) { Write-Host "[dev] $message" -ForegroundColor Cyan }
function Warn($message) { Write-Host "[dev] $message" -ForegroundColor Yellow }
function Fail($message) { Write-Host "[dev] $message" -ForegroundColor Red; exit 1 }

function Test-PortFree([int]$Port) {
    try {
        $client = New-Object Net.Sockets.TcpClient
        $client.Connect('127.0.0.1', $Port)
        $client.Close()
        return $false
    } catch {
        return $true
    }
}

function Wait-Health([string]$Url, [int]$Seconds = 60) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) { return $true }
        } catch { }
        Start-Sleep -Milliseconds 400
    }
    return $false
}

function Start-Service($Name, $WorkingDirectory, $EnvPairs, $CommandLine) {
    $log = Join-Path $LogDir "$Name.out.log"
    Remove-Item $log -ErrorAction SilentlyContinue

    $prefix = ''
    foreach ($pair in $EnvPairs) { $prefix += "set `"$pair`" && " }
    # 重定向放在 cmd 内部：用 Start-Process -RedirectStandardOutput 会让脚本挂在管道上不返回
    $full = "$prefix$CommandLine >> `"$log`" 2>&1"

    $process = Start-Process -FilePath $env:ComSpec `
        -ArgumentList '/d', '/s', '/c', "`"$full`"" `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden -PassThru

    Step "启动 $Name（pid $($process.Id)）→ .run\logs\$Name.out.log"
    return $process
}

# 先停掉上一次
if (Test-Path $PidFile) {
    Warn '检测到上一次启动的服务，先停止它们'
    & powershell -ExecutionPolicy Bypass -File (Join-Path $Root 'scripts\dev-stop.ps1') -Quiet
    Start-Sleep -Seconds 2
}

foreach ($port in @($ServerPort, $WinPyPort, $AdminPort)) {
    if (-not (Test-PortFree $port)) { Fail "端口 $port 已被占用，请先关闭占用它的程序" }
}

$venvPython = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Fail '未找到 .venv，请先运行 .\install.ps1'
}
$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npm) { $npm = Get-Command npm -ErrorAction SilentlyContinue }
if (-not $npm) { Fail '找不到 npm，请先运行 .\install.ps1' }

$databaseUrl = 'sqlite:///' + ((Join-Path $Root 'server\data\app.db') -replace '\\', '/')

$services = @{}
$services.server = Start-Service 'server' (Join-Path $Root 'server') @(
    'MOCK_PROVIDERS=1',
    "DATABASE_URL=$databaseUrl",
    'JWT_SECRET=dev-jwt-secret-change-me',
    'MACHINE_SALT=dev-machine-salt'
) "`"$venvPython`" -m uvicorn app.main:app --host 127.0.0.1 --port $ServerPort"

$services.winpy = Start-Service 'winpy' (Join-Path $Root 'win_py') @(
    "WINPY_PORT=$WinPyPort",
    "WINPY_DATA_DIR=$(Join-Path $Root 'win_py\data')",
    "WINPY_TEMPLATES=$(Join-Path $Root 'templates')",
    "WINPY_CLOUD_URL=http://127.0.0.1:$ServerPort/api/v1"
) "`"$venvPython`" -m uvicorn app.main:app --host 127.0.0.1 --port $WinPyPort"

$services.admin = Start-Service 'admin' (Join-Path $Root 'admin_web') @(
    "VITE_API_BASE=http://127.0.0.1:$ServerPort/api/v1"
) "npm run dev -- --host 127.0.0.1 --port $AdminPort --strictPort"

$electron = Join-Path $Root 'win_app\node_modules\electron\dist\electron.exe'
if (Test-Path $electron) {
    $services.app = Start-Service 'app' (Join-Path $Root 'win_app') @(
        "WINPY_URL=http://127.0.0.1:$WinPyPort"
    ) 'npm run dev'
} else {
    Warn '没找到 Electron 运行时，桌面端跳过（先运行 .\install.ps1）'
}

$pids = @{}
foreach ($key in $services.Keys) { $pids[$key] = $services[$key].Id }
$pids | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

$ok = $true
if (-not (Wait-Health "http://127.0.0.1:$ServerPort/api/v1/health")) {
    Fail "云端 60 秒内未就绪，查看 .run\logs\server.out.log"
}
Step "云端就绪   http://127.0.0.1:$ServerPort/docs"

if (-not (Wait-Health "http://127.0.0.1:$WinPyPort/health")) {
    Fail "本地后端 60 秒内未就绪，查看 .run\logs\winpy.out.log"
}
$tokenFile = Join-Path $Root 'win_py\data\local_token'
$token = if (Test-Path $tokenFile) { (Get-Content $tokenFile -Raw).Trim() } else { '(未生成)' }
Step "本地后端   http://127.0.0.1:$WinPyPort   token=$token"
Step "运营后台   http://127.0.0.1:$AdminPort    （首个注册账号自动成为管理员）"
if ($services.ContainsKey('app')) { Step '桌面端窗口正在启动…' }

Write-Host ''
Write-Host ' 停止：.\stop_dev.ps1' -ForegroundColor Green
Write-Host ' 日志：Get-Content .run\logs\server.out.log -Wait' -ForegroundColor Green

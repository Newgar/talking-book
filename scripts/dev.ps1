#requires -Version 5.1
<#
.SYNOPSIS
    一键启动本地开发环境：云端 API、本地后端、运营后台、桌面端。

.DESCRIPTION
    - 自动创建 .run\logs 与 pids.json，便于 scripts\dev-stop.ps1 一键停止
    - 默认云端使用 SQLite + mock 模型（不联网、不花钱）
    - 默认只启动后端（server + win_py）；加 -WithAdmin / -WithApp 启动前端

.PARAMETER Only
    只启动指定服务：server, winpy, admin, app

.PARAMETER Install
    先安装 Python / Node 依赖（首次运行时用）

.PARAMETER WithAdmin
    同时启动运营后台（http://127.0.0.1:5173）

.PARAMETER WithApp
    同时启动 Electron 桌面端（需要 electron 二进制）

.PARAMETER Open
    启动完成后用浏览器打开运营后台

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Install -WithAdmin

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Only server,winpy
#>
[CmdletBinding()]
param(
    [string[]]$Only = @(),
    [switch]$Install,
    [switch]$WithAdmin,
    [switch]$WithApp,
    [switch]$Open,
    [int]$ServerPort = 18080,
    [int]$WinPyPort = 8765,
    [int]$AdminPort = 5173
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$RunDir = Join-Path $Root '.run'
$LogDir = Join-Path $RunDir 'logs'
$PidFile = Join-Path $RunDir 'pids.json'
$WinPyData = Join-Path $Root 'win_py\data'
$ServerData = Join-Path $Root 'server\data'

New-Item -ItemType Directory -Force -Path $LogDir, $WinPyData, $ServerData | Out-Null

function Write-Step($message) { Write-Host "[dev] $message" -ForegroundColor Cyan }
function Write-Warn($message) { Write-Host "[warn] $message" -ForegroundColor Yellow }
function Write-Fail($message) { Write-Host "[fail] $message" -ForegroundColor Red }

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

function Wait-Health([string]$Url, [int]$TimeoutSeconds = 60) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) { return $true }
        } catch {
            # 还没起来
        }
        Start-Sleep -Milliseconds 400
    }
    return $false
}

function Start-Service-Process {
    param(
        [string]$Name,
        [string]$WorkingDirectory,
        [string[]]$Environment,
        [string]$CommandLine
    )

    $outLog = Join-Path $LogDir "$Name.out.log"
    $errLog = Join-Path $LogDir "$Name.err.log"
    Remove-Item $outLog, $errLog -ErrorAction SilentlyContinue

    $prefix = ''
    foreach ($pair in $Environment) {
        $prefix += "set `"$pair`" && "
    }
    # 重定向放在 cmd 内部做：用 Start-Process 的 -RedirectStandardOutput 会持有管道，
    # 导致脚本在服务持续运行时无法退出。
    $full = "$prefix$CommandLine >> `"$outLog`" 2>&1"

    $process = Start-Process -FilePath $env:ComSpec `
        -ArgumentList '/d', '/s', '/c', "`"$full`"" `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden `
        -PassThru

    Write-Step ("启动 {0}（pid {1}），日志 .run\logs\{0}.out.log" -f $Name, $process.Id)
    return $process
}

# ------------------------------------------------------------------ 前置检查

$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { Write-Fail '找不到 python，请先安装 Python 3.12+'; exit 1 }

$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue)
if (-not $npm) { $npm = (Get-Command npm -ErrorAction SilentlyContinue) }

$selected = @()
foreach ($item in $Only) {
    $selected += ($item -split ',')
}
if ($selected.Count -eq 0) {
    $selected = @('server', 'winpy')
    if ($WithAdmin) { $selected += 'admin' }
    if ($WithApp) { $selected += 'app' }
}
$selected = $selected | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ } | Select-Object -Unique

$known = @('server', 'winpy', 'admin', 'app')
$unknown = $selected | Where-Object { $known -notcontains $_ }
if ($unknown) {
    Write-Fail ("未知服务：{0}，可选：server,winpy,admin,app" -f ($unknown -join ','))
    exit 1
}

# ------------------------------------------------------------------ 依赖安装

if ($Install) {
    Write-Step '安装 Python 依赖'
    & $python.Source -m pip install -q -r (Join-Path $Root 'server\requirements.txt')
    & $python.Source -m pip install -q -r (Join-Path $Root 'win_py\requirements.txt')

    if ($selected -contains 'admin' -or $selected -contains 'app') {
        if (-not $npm) { Write-Fail '找不到 npm，无法安装前端依赖'; exit 1 }
        if ($selected -contains 'admin') {
            Write-Step '安装 admin_web 依赖'
            & $npm.Source --prefix (Join-Path $Root 'admin_web') install
        }
        if ($selected -contains 'app') {
            Write-Step '安装 win_app 依赖'
            & $npm.Source --prefix (Join-Path $Root 'win_app') install
        }
    }
}

# ------------------------------------------------------------------ 端口检查

$ports = @{ server = $ServerPort }
if ($selected -contains 'winpy') { $ports.winpy = $WinPyPort }
if ($selected -contains 'admin') { $ports.admin = $AdminPort }

foreach ($name in $ports.Keys) {
    if (-not (Test-PortFree $ports[$name])) {
        Write-Fail ("端口 {0} 已被占用（{1}）。先运行 scripts\dev-stop.ps1，或换端口参数。" -f $ports[$name], $name)
        exit 1
    }
}

# ------------------------------------------------------------------ 启动服务

$started = @{}

if ($selected -contains 'server') {
    $databaseUrl = 'sqlite:///' + ((Join-Path $ServerData 'app.db') -replace '\\', '/')
    $started.server = Start-Service-Process `
        -Name 'server' `
        -WorkingDirectory (Join-Path $Root 'server') `
        -Environment @(
            'MOCK_PROVIDERS=1',
            "DATABASE_URL=$databaseUrl",
            'JWT_SECRET=dev-jwt-secret-change-me',
            'MACHINE_SALT=dev-machine-salt'
        ) `
        -CommandLine "python -m uvicorn app.main:app --host 127.0.0.1 --port $ServerPort"
}

if ($selected -contains 'winpy') {
    $cloudUrl = "http://127.0.0.1:$ServerPort/api/v1"
    $started.winpy = Start-Service-Process `
        -Name 'winpy' `
        -WorkingDirectory (Join-Path $Root 'win_py') `
        -Environment @(
            "WINPY_PORT=$WinPyPort",
            "WINPY_DATA_DIR=$WinPyData",
            "WINPY_TEMPLATES=$(Join-Path $Root 'templates')",
            "WINPY_CLOUD_URL=$cloudUrl"
        ) `
        -CommandLine "python -m uvicorn app.main:app --host 127.0.0.1 --port $WinPyPort"
}

if ($selected -contains 'admin') {
    if (-not $npm) { Write-Fail '找不到 npm，无法启动 admin_web'; exit 1 }
    $started.admin = Start-Service-Process `
        -Name 'admin' `
        -WorkingDirectory (Join-Path $Root 'admin_web') `
        -Environment @("VITE_API_BASE=http://127.0.0.1:$ServerPort/api/v1") `
        -CommandLine "npm run dev -- --host 127.0.0.1 --port $AdminPort --strictPort"
}

if ($selected -contains 'app') {
    if (-not $npm) { Write-Fail '找不到 npm，无法启动 win_app'; exit 1 }
    $electronBinary = Join-Path $Root 'win_app\node_modules\electron\dist\electron.exe'
    if (-not (Test-Path $electronBinary)) {
        Write-Warn '未找到 electron 二进制，桌面端无法启动。'
        Write-Warn '先执行：node win_app\node_modules\electron\install.js'
    } else {
        $started.app = Start-Service-Process `
            -Name 'app' `
            -WorkingDirectory (Join-Path $Root 'win_app') `
            -Environment @("WINPY_URL=http://127.0.0.1:$WinPyPort") `
            -CommandLine 'npm run dev'
    }
}

# ------------------------------------------------------------------ 记录 PID

$pids = @{}
foreach ($key in $started.Keys) { $pids[$key] = $started[$key].Id }
$pids | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

# ------------------------------------------------------------------ 健康检查

$ok = $true
if ($selected -contains 'server') {
    $healthy = Wait-Health "http://127.0.0.1:$ServerPort/api/v1/health"
    if ($healthy) { Write-Step "云端就绪 http://127.0.0.1:$ServerPort/docs" }
    else { Write-Fail '云端 60 秒内未就绪，查看 .run\logs\server.out.log'; $ok = $false }
}

if ($selected -contains 'winpy') {
    $localTokenFile = Join-Path $WinPyData 'local_token'
    $healthy = Wait-Health "http://127.0.0.1:$WinPyPort/health"
    if ($healthy) {
        Write-Step "本地后端就绪 http://127.0.0.1:$WinPyPort"
        if (Test-Path $localTokenFile) {
            $token = (Get-Content $localTokenFile -Raw).Trim()
            Write-Step "本地 token（X-Local-Token）：$token"
        }
    } else {
        Write-Fail '本地后端 60 秒内未就绪，查看 .run\logs\winpy.out.log'; $ok = $false
    }
}

if ($selected -contains 'admin') {
    Write-Step "运营后台 http://127.0.0.1:$AdminPort（首个注册账号自动成为管理员）"
    if ($Open) { Start-Process "http://127.0.0.1:$AdminPort" }
}

# ------------------------------------------------------------------ 汇总

Write-Host ''
Write-Host ' 服务状态' -ForegroundColor Green
foreach ($key in $started.Keys) {
    Write-Host ("  - {0,-8} pid {1}" -f $key, $started[$key].Id)
}
Write-Host ''
Write-Host ' 常用命令' -ForegroundColor Green
Write-Host '  scripts\dev-stop.ps1          停止全部服务'
Write-Host '  Get-Content .run\logs\server.out.log -Wait   跟踪云端日志'
Write-Host '  python scripts\run_all_tests.py              跑全部模块测试'
Write-Host '  python scripts\integration_test.py           跑端到端集成测试'
Write-Host ''

if (-not $ok) { exit 1 }
Write-Host '开发环境已启动。' -ForegroundColor Green

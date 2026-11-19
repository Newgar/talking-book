#requires -Version 5.1
<#
.SYNOPSIS
  启动「点读书」单用户模式：standalone 本地服务 + win_app 开发界面。

.DESCRIPTION
  默认数据目录与云端模式共用 program/win_py/data，因此两种模式看到同一批绘本。
  脚本会先启动 standalone（默认 127.0.0.1:8766），等待 /health 就绪，
  再以 DANDUSHU_BACKEND=local 启动 win_app 的 npm run dev。
  Ctrl+C 或关闭 win_app 后会停止本次启动的 standalone。

.PARAMETER Port
  standalone 监听端口，默认 8766。

.PARAMETER DataDir
  覆盖 standalone 数据目录；默认 program/win_py/data。
  注意：win_app 开发模式固定读取 win_py/data 的 local_token 与资源，
  只有确实同步了资源时才建议修改。

.PARAMETER BackendOnly
  只启动 standalone，不启动 win_app。按 Ctrl+C 停止。

.PARAMETER VerifyOnly
  启动 standalone、检查 /health 后立即停止，用于自检。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File program\scripts\start-single-user.ps1

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File program\scripts\start-single-user.ps1 -BackendOnly
#>
[CmdletBinding()]
param(
    [int]$Port = 8766,
    [string]$DataDir = "",
    [switch]$BackendOnly,
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProgramRoot = Split-Path -Parent $ScriptDir
$Python = Join-Path $ProgramRoot ".venv\Scripts\python.exe"
$StandaloneDir = Join-Path $ProgramRoot "standalone"
$WinAppDir = Join-Path $ProgramRoot "win_app"

if (-not (Test-Path $Python)) {
    throw "找不到虚拟环境 Python：$Python`n请先在 program 目录创建 .venv 并安装依赖。"
}
if (-not (Test-Path (Join-Path $StandaloneDir "standalone"))) {
    throw "找不到 standalone 项目：$StandaloneDir"
}

if (-not $DataDir) {
    # 与 win_app 开发模式、云端 win_py 保持一致，避免图片/音频路径错位。
    $DataDir = Join-Path $ProgramRoot "win_py\data"
}
$DataDir = [System.IO.Path]::GetFullPath($DataDir)
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

$LogDir = Join-Path $StandaloneDir "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$LogFile = Join-Path $LogDir "standalone-$Stamp.log"

function Test-Health {
    param([int]$TargetPort)
    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:$TargetPort/health" `
            -Method Get -TimeoutSec 2 -ErrorAction Stop
        return $response.status -eq "ok"
    } catch {
        return $false
    }
}

function Test-PortOpen {
    param([int]$TargetPort)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect("127.0.0.1", $TargetPort, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne(500)) { return $false }
        $client.EndConnect($async)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

$backend = $null
$startedHere = $false
$reuse = $false

if (Test-Health -TargetPort $Port) {
    Write-Host "[standalone] 检测到端口 $Port 已在运行，直接复用。" -ForegroundColor Yellow
    $reuse = $true
} elseif (Test-PortOpen -TargetPort $Port) {
    throw "端口 $Port 已被其它程序占用，请关闭后重试，或用 -Port 换一个端口。"
} else {
    Write-Host "[standalone] 启动单用户服务：http://127.0.0.1:$Port" -ForegroundColor Cyan
    Write-Host "[standalone] 数据目录：$DataDir"
    Write-Host "[standalone] 日志：$LogFile"

    $startArgs = @(
        "-m", "standalone",
        "--host", "127.0.0.1",
        "--port", "$Port",
        "--data-dir", $DataDir,
        "--templates", (Join-Path $ProgramRoot "templates")
    )
    $backend = Start-Process -FilePath $Python `
        -ArgumentList $startArgs `
        -WorkingDirectory $StandaloneDir `
        -RedirectStandardOutput $LogFile `
        -RedirectStandardError "$LogFile.err" `
        -PassThru `
        -WindowStyle Hidden
    $startedHere = $true

    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline) {
        if ($backend.HasExited) {
            $tail = ""
            if (Test-Path "$LogFile.err") {
                $tail = (Get-Content "$LogFile.err" -Tail 20 -ErrorAction SilentlyContinue) -join "`n"
            }
            throw "standalone 启动失败（退出码 $($backend.ExitCode)）。`n$tail"
        }
        if (Test-Health -TargetPort $Port) { break }
        Start-Sleep -Milliseconds 300
    }
    if (-not (Test-Health -TargetPort $Port)) {
        throw "standalone 在 30 秒内没有就绪，请查看日志：$LogFile"
    }
    Write-Host "[standalone] 已就绪。" -ForegroundColor Green
}

try {
    if ($VerifyOnly) {
        Write-Host "[verify] /health OK，准备退出。" -ForegroundColor Green
        return
    }

    if ($BackendOnly) {
        Write-Host "[standalone] 仅后端模式，按 Ctrl+C 停止。" -ForegroundColor Cyan
        if ($startedHere) {
            Wait-Process -Id $backend.Id
        } else {
            while ($true) { Start-Sleep -Seconds 5 }
        }
        return
    }

    if (-not (Test-Path (Join-Path $WinAppDir "package.json"))) {
        throw "找不到 win_app：$WinAppDir"
    }
    if (-not (Test-Path (Join-Path $WinAppDir "node_modules"))) {
        throw "win_app 尚未安装依赖，请先在 win_app 目录执行 npm install。"
    }

    $env:DANDUSHU_BACKEND = "local"
    $env:WINPY_URL = "http://127.0.0.1:$Port"

    Write-Host "[win_app] 以单用户模式启动（DANDUSHU_BACKEND=local, WINPY_URL=$($env:WINPY_URL)）。" -ForegroundColor Cyan
    Push-Location $WinAppDir
    try {
        & npm run dev
        if ($LASTEXITCODE -ne 0) {
            throw "win_app 退出码：$LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
} finally {
    if ($startedHere -and $backend -and -not $backend.HasExited) {
        Write-Host "[standalone] 停止本次启动的后端..." -ForegroundColor Yellow
        try {
            Stop-Process -Id $backend.Id -Force -ErrorAction Stop
        } catch {
            Write-Warning "停止 standalone 失败，请手动结束 PID $($backend.Id)"
        }
    }
}

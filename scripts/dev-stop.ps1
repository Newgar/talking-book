#requires -Version 5.1
<#
.SYNOPSIS
    停止 scripts\dev.ps1 启动的所有服务。

.DESCRIPTION
    读取 .run\pids.json，按进程树强杀（npm 会派生子进程，必须整树结束）。
    同时清理 pids.json。
#>
[CmdletBinding()]
param(
    [switch]$Quiet
)

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$RunDir = Join-Path $Root '.run'
$PidFile = Join-Path $RunDir 'pids.json'

function Write-Step($message) { if (-not $Quiet) { Write-Host "[stop] $message" -ForegroundColor Cyan } }

if (-not (Test-Path $PidFile)) {
    Write-Step '没有找到 .run\pids.json，可能没有正在运行的服务。'
    exit 0
}

$pids = Get-Content $PidFile -Raw | ConvertFrom-Json
$names = $pids.PSObject.Properties.Name

foreach ($name in $names) {
    $processId = [int]$pids.$name
    $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
    if (-not $process) {
        Write-Step "$name（pid $processId）已退出"
        continue
    }
    & taskkill /PID $processId /T /F 2>&1 | Out-Null
    Write-Step "$name（pid $processId）已停止"
}

Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
Write-Step '完成。'

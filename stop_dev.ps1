#requires -Version 5.1
# 停止 .\start_dev.ps1 启动的全部服务
& (Join-Path $PSScriptRoot 'scripts\dev-stop.ps1')

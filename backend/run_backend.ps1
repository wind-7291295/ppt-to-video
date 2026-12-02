# 本地启动后端（UTF-8 环境 + 日志落 .runtime）
# 用法：在 backend 目录下执行  powershell -File .\run_backend.ps1

# 注意：不要设 $ErrorActionPreference="Stop" —— uvicorn 把 INFO/访问日志写到 stderr，
# 否则 PowerShell 会把原生 stderr 输出当成 NativeCommandError 直接中止进程。

# 启动前注入 UTF-8 模式（解释器级 stdio 编码，--env-file 注入时机太晚，必须在进程启动前设置）
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONLEGACYWINDOWSSTDIO = "0"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
$logDir = Join-Path $root ".runtime"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$outLog = Join-Path $logDir "uvicorn.out.log"
$errLog = Join-Path $logDir "uvicorn.err.log"
Clear-Content $outLog, $errLog -ErrorAction SilentlyContinue

Write-Host "启动后端: http://127.0.0.1:8000  (日志: $logDir)"
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file .env 1>> $outLog 2>> $errLog

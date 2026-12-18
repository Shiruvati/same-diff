# Start both Same Diff backend (FastAPI on 127.0.0.1:8000) and frontend (Next.js on 127.0.0.1:3000)
# Usage: .\scripts\start-local.ps1 [-Production]
param(
    [switch]$Production
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $Root "backend"

Write-Host "Starting Same Diff FastAPI backend on http://127.0.0.1:8000 ..."
$backendProc = Start-Process -FilePath "uv" `
    -ArgumentList "run", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $BackendDir `
    -PassThru `
    -NoNewWindow

try {
    $env:BACKEND_URL = "http://127.0.0.1:8000"
    if ($Production) {
        Write-Host "Starting Same Diff Next.js production server on http://127.0.0.1:3000 ..."
        npm run start
    } else {
        Write-Host "Starting Same Diff Next.js dev server on http://127.0.0.1:3000 ..."
        npm run dev
    }
} finally {
    if ($backendProc -and !$backendProc.HasExited) {
        Write-Host "Stopping FastAPI backend (PID $($backendProc.Id))..."
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}

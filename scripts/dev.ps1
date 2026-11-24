param([ValidateSet('frontend','backend')][string]$Target)
$projectRoot = Split-Path -Parent $PSScriptRoot
if ($Target -eq 'frontend') {
    Set-Location -LiteralPath (Join-Path $projectRoot 'frontend')
    npm.cmd run dev
} else {
    Set-Location -LiteralPath (Join-Path $projectRoot 'backend')
    & (Join-Path $projectRoot '.venv\Scripts\python.exe') -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
}

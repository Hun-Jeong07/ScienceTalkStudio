param([ValidateSet('frontend','backend')][string]$Target, [ValidateSet('configured','emulator')][string]$Mode='configured')
$projectRoot = Split-Path -Parent $PSScriptRoot
if ($Mode -eq 'emulator') {
    $env:AUTH_MODE='emulator'
    $env:FIREBASE_PROJECT_ID='demo-sciencetalk'
    $env:FIREBASE_AUTH_EMULATOR_HOST='127.0.0.1:9099'
    $env:FIRESTORE_EMULATOR_HOST='127.0.0.1:8080'
    $env:VITE_AUTH_MODE='emulator'
    $env:VITE_FIREBASE_PROJECT_ID='demo-sciencetalk'
    $env:VITE_FIREBASE_AUTH_EMULATOR_URL='http://127.0.0.1:9099'
}
if ($Target -eq 'frontend') {
    Set-Location -LiteralPath (Join-Path $projectRoot 'frontend')
    npm.cmd run dev
} else {
    Set-Location -LiteralPath (Join-Path $projectRoot 'backend')
    & (Join-Path $projectRoot '.venv\Scripts\python.exe') -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
}

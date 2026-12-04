param([switch]$Prepare)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $projectRoot 'backend'
$python = Join-Path $projectRoot '.venv/Scripts/python.exe'
$model = Join-Path $backend '.local/models/faster-whisper-small'
$web = Join-Path $backend '.local/pc-asr-web'
$data = Join-Path $backend '.local/pc-asr-jobs'

function Check-Exit { if ($LASTEXITCODE -ne 0) { throw 'ScienceTalk preparation failed. See the preceding error.' } }
if ($Prepare) {
    if (!(Test-Path -LiteralPath $python)) { & py -3.12 -m venv (Join-Path $projectRoot '.venv'); Check-Exit }
    & $python -m pip install -r (Join-Path $backend 'requirements.lock'); Check-Exit
    & $python -m pip install -e "${backend}[local-asr]"; Check-Exit
    & $python (Join-Path $PSScriptRoot 'prepare-pc-model.py') --model $model; Check-Exit
    $previousMode = $env:VITE_LOCAL_ASR
    Push-Location (Join-Path $projectRoot 'frontend')
    try {
        & npm.cmd ci; Check-Exit
        $env:VITE_LOCAL_ASR = 'true'
        & npm.cmd run build -- --outDir $web; Check-Exit
    } finally { $env:VITE_LOCAL_ASR = $previousMode; Pop-Location }
}
if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath "$web/index.html")) {
    throw 'Run this script with -Prepare first (initial installation requires internet).'
}
foreach ($tool in @('ffmpeg','ffprobe')) {
    if (!(Get-Command $tool -ErrorAction SilentlyContinue)) { throw "Install FFmpeg and add $tool to PATH first." }
}
& $python -c "import importlib.metadata as m; assert m.version('faster-whisper') == '1.2.1' and m.version('av') == '18.1.1', 'Run with -Prepare to install compatible local ASR dependencies'"; Check-Exit
Write-Host 'ScienceTalk PC: http://localhost:5180 (keep this window open; Ctrl+C stops the server)'
Push-Location $backend
try { & $python -m app.pc_asr --model $model --web $web --data $data; Check-Exit }
finally { Pop-Location }

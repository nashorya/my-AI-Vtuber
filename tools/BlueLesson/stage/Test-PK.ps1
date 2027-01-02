# Private fixture only. No broadcast options or station registration here.
[CmdletBinding()]
param([switch]$Incoming, [switch]$Camera, [switch]$OriginalAudio, [switch]$Obs, [switch]$Check, [string]$PeerFile = "")

$ErrorActionPreference = "Stop"
$old = @{}
$keys = @('PYTHONPATH','PYTHONUTF8','HER_STAGE_LAYOUTS','HER_AIR_ARMED','HER_PK_ARMED','HER_PK_HEAR','BILIBILIVE_API_TOKEN',
          'HER_OPENBLIVE_TOKEN','HER_BILI_ROOM_FILE','HER_PK_UID','HER_STATION_TOKEN','HER_STATION_OPERATOR_TOKEN')
foreach ($k in $keys) { $old[$k] = [Environment]::GetEnvironmentVariable($k, 'Process') }
Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($k in $keys) { [Environment]::SetEnvironmentVariable($k, $null, 'Process') }
    $stage = Join-Path $PSScriptRoot 'renderer\stage'
    $env:PYTHONPATH = $stage + ';' + (Join-Path $PSScriptRoot 'renderer') + ';' + $PSScriptRoot
    $env:PYTHONUTF8 = '1'
    $python = $env:HER_STAGE_PYTHON
    if (-not $python) { $python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
    & $python -c 'import aiortc, av, numpy, PIL'
    if ($LASTEXITCODE) { throw 'Install pk-requirements.txt in the stage Python environment.' }
    if ($Camera -and $OriginalAudio) { throw 'Select either -Camera or -OriginalAudio.' }
    $env:HER_PK_HEAR = if ($Camera) { 'video' } elseif ($OriginalAudio) { 'original' } else { 'auto' }
    if ($env:HER_PK_HEAR -eq 'auto') {
        & $python -c 'from pk_speech import load_asr; load_asr()'
        if ($LASTEXITCODE) { throw 'Check pk-asr files and sherpa-onnx, or use -OriginalAudio.' }
    }
    if ($Check) {
        & $python -m unittest test_pk
        if ($LASTEXITCODE) { throw 'Offline RTC check failed.' }
        return
    }
    if (-not $env:BLUE_SSH) { throw 'Set BLUE_SSH for the private model worker. Use -Check for offline testing.' }
    $null = Get-Command ffmpeg -CommandType Application -ErrorAction Stop
    if (-not $PeerFile) {
        $PeerFile = if ($Incoming -and -not $Camera) { 'pk-goodbye.m4a' } elseif ($Incoming) { 'pk-goodbye.mp4' } else { 'pk-demo.mp4' }
    }
    $clip = (Resolve-Path -LiteralPath $PeerFile -ErrorAction Stop).Path
    $take = 'Private-PK-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
    $items = @('--model','--attention','attention.json','--pk-sim',$clip,'--out',$take)
    if (-not $Camera) { $items += '--pk-voice-only' }
    if ($Incoming) { $items += @('--pk-incoming','--seconds','150','--calls','5') }
    else { $items += @('--seconds','205','--calls','8') }
    if ($Obs) {
        if (-not $env:HER_OBS_PASSWORD) { throw 'Enable authenticated local OBS WebSocket and set HER_OBS_PASSWORD.' }
        $env:HER_STAGE_LAYOUTS = $old['HER_STAGE_LAYOUTS']
        if (-not $env:HER_STAGE_LAYOUTS) { $env:HER_STAGE_LAYOUTS = Join-Path $PSScriptRoot 'obs-layouts.json' }
        $items += @('--obs',(Resolve-Path -LiteralPath '.\win-x64\Rehearsal.exe').Path)
    }
    & $python (Join-Path $stage 'studio.py') @items
    if ($LASTEXITCODE) { throw "Private session failed. See $take." }
    $report = Get-Content -Raw -LiteralPath (Join-Path $take 'report.json') -Encoding UTF8 | ConvertFrom-Json
    if ($report.public_broadcast -ne $false -or -not $report.pk) { throw 'Missing private call report.' }
    $report.pk.trace | Format-Table at,kind,phase,action,error
    Write-Host "Private rehearsal report: $take\report.json"
} finally {
    foreach ($k in $keys) { [Environment]::SetEnvironmentVariable($k, $old[$k], 'Process') }
    Pop-Location
}

# Starts a single local OBS recording station. Never launches a public broadcast.
[CmdletBinding()]
param([switch]$InitLayouts, [switch]$Events)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$oldLayouts = $env:HER_STAGE_LAYOUTS
$oldPython = $env:HER_STAGE_PYTHON
try {
    $exe = Join-Path $PSScriptRoot 'win-x64\Rehearsal.exe'
    if (-not $env:HER_STAGE_LAYOUTS) {
        $env:HER_STAGE_LAYOUTS = Join-Path $PSScriptRoot 'obs-layouts.json'
    }
    foreach ($path in @($exe, $env:HER_STAGE_LAYOUTS, 'renderer\stage\studio.py', 'params.json', 'attention.json')) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Missing file $path. Extract the complete kit first."
        }
    }
    if (-not $env:HER_OBS_PASSWORD) {
        throw 'Set HER_OBS_PASSWORD and enable authenticated OBS WebSocket. See WINDOWS.md.'
    }
    if ($InitLayouts) {
        & $exe init-layouts $env:HER_STAGE_LAYOUTS
        if ($LASTEXITCODE -ne 0) { throw 'OBS layout setup failed. See AUTONOMY.md.' }
        return
    }
    if (-not $env:HER_STAGE_PYTHON) {
        $env:HER_STAGE_PYTHON = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    }
    $required = @('HER_STATION_URL', 'HER_STATION_TOKEN', 'BLUE_SSH')
    $stationArgs = @('station-host', '--obs')
    if ($Events) {
        $stationArgs += '--events'
        $required += @('HER_OPENBLIVE_TOKEN', 'HER_ROOM')
    }
    foreach ($name in $required) {
        if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($name))) {
            throw "Missing $name. See WINDOWS.md and STATION.md."
        }
    }
    Write-Host 'Local recording only. Keep OBS and this window open. One session per launch.'
    & $exe @stationArgs
    if ($LASTEXITCODE -ne 0) { throw 'Station exited with an error. See WINDOWS.md.' }
} finally {
    $env:HER_STAGE_LAYOUTS = $oldLayouts
    $env:HER_STAGE_PYTHON = $oldPython
    Pop-Location
}

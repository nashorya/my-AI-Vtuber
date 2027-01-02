param([ValidateSet('Check','Show','Endurance')][string]$Mode = 'Check')
$ErrorActionPreference = 'Stop'
$oldPythonPath = $env:PYTHONPATH
$temporary = -not $env:HER_OBS_PASSWORD
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $null = Get-Command ffmpeg -CommandType Application -ErrorAction Stop
    $stage = Join-Path $PSScriptRoot 'renderer\stage'
    $exe = (Resolve-Path -LiteralPath '.\win-x64\Rehearsal.exe').Path
    $env:PYTHONPATH = $stage + ';' + (Join-Path $PSScriptRoot 'renderer') + ';' + $PSScriptRoot
    if ($temporary) {
        $secure = Read-Host -Prompt 'Local OBS WebSocket password' -AsSecureString
        try {
            $env:HER_OBS_PASSWORD = [System.Net.NetworkCredential]::new('', $secure).Password
        } finally {
            $secure.Dispose()
        }
    }
    if (-not $env:HER_OBS_PASSWORD) { throw 'Empty OBS password' }
    $take = 'OBS-' + $Mode + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
    $items = @('--obs', $exe, '--out', $take)
    if ($Mode -eq 'Check') {
        & $python (Join-Path $stage 'obs_check.py') @items
    } else {
        if ($Mode -eq 'Endurance') { $items += '--endurance' }
        & $python (Join-Path $stage 'studio.py') --demo demo --attention attention.json @items
    }
    if ($LASTEXITCODE) { throw "Local OBS test failed. See $take and OBS." }
    $short = Get-Content -Raw -LiteralPath (Join-Path $take 'obs-check.json') -Encoding UTF8 | ConvertFrom-Json
    if ($short.passed -ne $true) { throw 'Signal not verified' }
    if ($Mode -ne 'Check') {
        $audit = Get-Content -Raw -LiteralPath (Join-Path $take 'obs-audit.json') -Encoding UTF8 | ConvertFrom-Json
        if ($audit.passed -ne $true) { throw 'Incomplete recording' }
        Write-Host "Verified voice segments: $($audit.voices.Count)"
    }
    Write-Host "PASS $Mode - local files in $take and the configured OBS recording folder"
} finally {
    if ($temporary) { Remove-Item -LiteralPath Env:HER_OBS_PASSWORD -ErrorAction SilentlyContinue }
    $env:PYTHONPATH = $oldPythonPath
    Pop-Location
}

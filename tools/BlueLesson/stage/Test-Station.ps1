param([switch]$Full)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $take = 'Test-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
    $items = @('renderer\stage\station_check.py', '--out', $take)
    if ($Full) { $items += '--full' }
    & python @items
    if ($LASTEXITCODE) { throw 'Station test failed. Check Python, FFmpeg and Cubism Core.' }
} finally {
    Pop-Location
}

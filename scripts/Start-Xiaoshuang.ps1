param([string]$Server='my-ai-wife', [switch]$Rehearse, [switch]$NoGuess, [switch]$Vts, [switch]$TestVts, [ValidateRange(1,65535)][int]$VtsPort=8001)
$ErrorActionPreference = 'Stop'
if ($TestVts) {
    $tool = Join-Path $PSScriptRoot 'rehearsal\Rehearsal.exe'
    $oldPort = $env:HER_VTS_PORT
    try {
        $env:HER_VTS_PORT = [string]$VtsPort
        & $tool vts-test
        if ($LASTEXITCODE) { throw 'Blue-R15 test failed. Check the model and VTS parameter mapping.' }
    } finally {
        $env:HER_VTS_PORT = $oldPort
    }
    return
}
if ($Server -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_@.-]*$') { throw 'Invalid SSH destination' }
$exe = Join-Path $PSScriptRoot 'AIVTuber.exe'
if ($Rehearse) {
    $exe = Join-Path $PSScriptRoot 'rehearsal\Rehearsal.exe'
    if (!(Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) { throw 'Install ffmpeg.exe on PATH before the rehearsal.' }
    if (!$env:HER_OBS_PASSWORD) {
        $secret = Read-Host 'Local OBS WebSocket password' -AsSecureString
    }
    # Real-time drawing never generates or opens an offline master file.
}
if (!(Test-Path $exe)) { throw 'Place this script beside AIVTuber.exe' }
$ssh = New-Object System.Diagnostics.Process
$ssh.StartInfo.FileName = 'ssh.exe'
$ssh.StartInfo.Arguments = "-T -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:18706:127.0.0.1:18706 $Server /usr/local/bin/her-live-stage"
$ssh.StartInfo.UseShellExecute = $false
foreach ($key in 'HER_OPENBLIVE_TOKEN','HER_OBS_PASSWORD','HER_LIVE_TOKEN') {
    $ssh.StartInfo.EnvironmentVariables.Remove($key)
}
$ssh.StartInfo.RedirectStandardInput = $true
$ssh.StartInfo.RedirectStandardOutput = $true
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$rng.Dispose()
$token = [BitConverter]::ToString($bytes).Replace('-', '')
if (!$ssh.Start()) { throw 'Cannot start SSH' }
try {
    $ssh.StandardInput.WriteLine($token)
    $ssh.StandardInput.Flush()
    Write-Host 'Waiting for SSH and live stage...'
    $ready = $ssh.StandardOutput.ReadLineAsync()
    if (!$ready.Wait(60000) -or $ready.Result -ne 'HER_STAGE_READY' -or $ssh.HasExited) {
        throw 'Live stage startup failed. Check SSH and the server logs.'
    }
    $drain = $ssh.StandardOutput.ReadToEndAsync()
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = $exe
    $start.WorkingDirectory = $PSScriptRoot
    $start.UseShellExecute = $false
    if ($Rehearse) {
        $start.Arguments = "live local assets\avatar"
        if ($secret) {
            $start.EnvironmentVariables['HER_OBS_PASSWORD'] = [System.Net.NetworkCredential]::new('', $secret).Password
        }
    } else {
        $start.Arguments = '--xiaoshuang'
        $start.EnvironmentVariables.Remove('HER_OBS_PASSWORD')
    }
    if ($Vts) {
        $start.EnvironmentVariables['HER_BLUE_VTS'] = '1'
        $start.EnvironmentVariables['HER_VTS_PORT'] = [string]$VtsPort
    } else {
        $start.EnvironmentVariables.Remove('HER_BLUE_VTS')
    }
    $start.EnvironmentVariables['HER_LIVE_TOKEN'] = $token
    $start.EnvironmentVariables['HER_LIVE_URL'] = 'ws://127.0.0.1:18706/ws/live-stage'
    $app = [Diagnostics.Process]::Start($start)
    $start.EnvironmentVariables.Clear()
    while (!$app.WaitForExit(1000)) {
        if ($ssh.HasExited) {
            if ($Rehearse) { continue } # WebSocket failure triggers StopRecord and source cleanup.
            $null = $app.CloseMainWindow()
            throw 'SSH disconnected. Restart the stage.'
        }
    }
    if ($app.ExitCode -ne 0) { throw "Stage exited with code $($app.ExitCode)" }
} finally {
    if ($secret) { $secret.Dispose() }
    $ssh.StandardInput.Close()
    if (!$ssh.WaitForExit(6000)) { $ssh.Kill() }
    $ssh.Dispose()
}

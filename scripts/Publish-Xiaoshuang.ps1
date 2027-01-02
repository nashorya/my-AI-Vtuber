param([Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference = 'Stop'
$target = [System.IO.Path]::GetFullPath($Destination)
if (Test-Path $target) { throw 'Choose a new directory.' }
Push-Location (Join-Path $PSScriptRoot '..')
try {
    dotnet publish App/App.csproj -c Release -r win-x64 --self-contained true -o $target
    if ($LASTEXITCODE -or !(Test-Path "$target\danmaku_bridge.exe")) { throw 'Build the Windows application and Go bridge first.' }
    dotnet publish tools/Rehearsal/Rehearsal.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o "$target\rehearsal"
    if ($LASTEXITCODE) { throw 'Rehearsal publish failed.' }
    Copy-Item 'assets\avatar\layered' "$target\assets\avatar" -Recurse -Force
    Copy-Item 'scripts\Start-Xiaoshuang.ps1' $target
    Copy-Item 'scripts\*-Blue.cmd' $target
    Copy-Item 'docs\xiaoshuang-stage.md' "$target\START.md"
} finally { Pop-Location }

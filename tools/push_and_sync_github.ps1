<#
.SYNOPSIS
    Pushes main to GitHub (KennyG1990/kotor-unscripted) and syncs all atomic spec sheets to GitHub Issues + Projects v2.
.EXAMPLE
    .\tools\push_and_sync_github.ps1 -DryRun
    .\tools\push_and_sync_github.ps1
#>
[CmdletBinding()]
param(
    [string]$Owner = 'KennyG1990',
    [string]$Repo = 'KennyG1990/kotor-unscripted',
    [int]$ProjectNumber = 0,
    [string]$ProjectTitle = 'KotOR: Unscripted',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$kotorCoopDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$syncScript = Join-Path $PSScriptRoot 'sync_github_projects.ps1'

if ($DryRun) {
    Write-Host "[DRY-RUN] Would push '$kotorCoopDir' (main) to origin ($Repo)."
    & $syncScript -Owner $Owner -Repo $Repo -ProjectNumber $ProjectNumber -ProjectTitle $ProjectTitle -DryRun
    exit $LASTEXITCODE
}

Write-Host "Pushing main to $Repo..."
& git -C $kotorCoopDir -c http.sslBackend=openssl push origin main
if ($LASTEXITCODE -ne 0) {
    throw "git push failed for $kotorCoopDir (main)."
}

& $syncScript -Owner $Owner -Repo $Repo -ProjectNumber $ProjectNumber -ProjectTitle $ProjectTitle
exit $LASTEXITCODE

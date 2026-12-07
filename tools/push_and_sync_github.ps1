<#
.SYNOPSIS
    Pushes kotor-coop-player2 and kotor-coop branches to GitHub and syncs all atomic spec sheets to GitHub Issues + Projects v2.
.EXAMPLE
    .\tools\push_and_sync_github.ps1 -DryRun
    .\tools\push_and_sync_github.ps1
#>
[CmdletBinding()]
param(
    [string]$Owner = 'KennyG1990',
    [string]$Repo = 'KennyG1990/kotor-coop-lab',
    [int]$ProjectNumber = 0,
    [string]$ProjectTitle = 'KotOR: Unscripted',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$kotorCoopDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$workspaceRoot = (Resolve-Path (Join-Path $kotorCoopDir '..')).Path
$engineRepoDir = Join-Path $workspaceRoot 'kotor-coop-player2'
$syncScript = Join-Path $PSScriptRoot 'sync_github_projects.ps1'

if ($DryRun) {
    Write-Host "[DRY-RUN] Would push '$engineRepoDir' (self-directed-levelup) and '$kotorCoopDir' (self-directed-build) to origin."
    & $syncScript -Owner $Owner -Repo $Repo -ProjectNumber $ProjectNumber -ProjectTitle $ProjectTitle -DryRun
    exit $LASTEXITCODE
}

& gh auth status 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Error "GitHub CLI auth is missing or invalid. Run: gh auth login -h github.com -s project,repo"
    exit 1
}

$authText = (& gh auth status 2>&1) -join "`n"
if ($authText -notmatch 'project') {
    Write-Error "GitHub token appears to be missing 'project' scope. Run: gh auth refresh -h github.com -s project,repo"
    exit 1
}

if (Test-Path -LiteralPath $engineRepoDir) {
    Write-Host "Pushing kotor-coop-player2 (self-directed-levelup)..."
    & git -C $engineRepoDir -c http.sslBackend=openssl push origin self-directed-levelup
    if ($LASTEXITCODE -ne 0) {
        throw "git push failed for kotor-coop-player2."
    }
}

Write-Host "Pushing kotor-coop (self-directed-build)..."
& git -C $kotorCoopDir -c http.sslBackend=openssl push origin self-directed-build
if ($LASTEXITCODE -ne 0) {
    throw "git push failed for kotor-coop."
}

& $syncScript -Owner $Owner -Repo $Repo -ProjectNumber $ProjectNumber -ProjectTitle $ProjectTitle
exit $LASTEXITCODE

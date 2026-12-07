<#
.SYNOPSIS
    Builds the packaged installer + ZIP + LGPL sources, pushes main + release tag, publishes via Python REST API, and syncs specs.
.EXAMPLE
    .\tools\publish_release.ps1 -Tag v0.7.0 -DryRun
    .\tools\publish_release.ps1 -Tag v0.7.0 -Title "KotOR: Unscripted v0.7.0"
    .\tools\publish_release.ps1 -Tag v0.8.0-rc1 -Prerelease
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Tag,
    [string]$Title = '',
    [string]$Notes = '',
    [string]$Repo = 'KennyG1990/kotor-unscripted',
    [switch]$Prerelease,
    [switch]$SkipPackage,
    [switch]$SkipPush,
    [switch]$SkipProjectSync,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$kotorCoopDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pubPy = Join-Path $PSScriptRoot 'publish_release.py'
$syncScript = Join-Path $PSScriptRoot 'sync_github_projects.ps1'

$pyExe = Join-Path $kotorCoopDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pyExe)) {
    $pyExe = 'python'
}

$pyArgs = New-Object System.Collections.Generic.List[string]
$pyArgs.Add($pubPy)
$pyArgs.Add('--tag'); $pyArgs.Add($Tag)
$pyArgs.Add('--repo'); $pyArgs.Add($Repo)
if ($Title) { $pyArgs.Add('--title'); $pyArgs.Add($Title) }
if ($Notes) { $pyArgs.Add('--notes'); $pyArgs.Add($Notes) }
if ($Prerelease) { $pyArgs.Add('--prerelease') }
if ($SkipPackage) { $pyArgs.Add('--skip-package') }
if ($SkipPush) { $pyArgs.Add('--skip-push') }
if ($DryRun) { $pyArgs.Add('--dry-run') }

& $pyExe @pyArgs
if ($LASTEXITCODE -ne 0) {
    throw "tools/publish_release.py failed with exit code $LASTEXITCODE"
}

if (-not $SkipProjectSync -and (Test-Path -LiteralPath $syncScript)) {
    if ($DryRun) {
        & $syncScript -Repo $Repo -DryRun
    } else {
        & $syncScript -Repo $Repo
    }
    if ($LASTEXITCODE -ne 0) {
        throw "sync_github_projects.ps1 failed with exit code $LASTEXITCODE"
    }
}

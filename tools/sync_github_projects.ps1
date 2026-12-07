<#
.SYNOPSIS
    Idempotently syncs standalone atomic spec sheets (docs/specs/*.md) into GitHub Issues and GitHub Projects v2 via Python REST/GraphQL.
.EXAMPLE
    .\tools\sync_github_projects.ps1 -DryRun
    .\tools\sync_github_projects.ps1 -Owner KennyG1990 -Repo KennyG1990/kotor-unscripted -ProjectNumber 9
#>
[CmdletBinding()]
param(
    [string]$Owner = 'KennyG1990',
    [string]$Repo = 'KennyG1990/kotor-unscripted',
    [int]$ProjectNumber = 0,
    [string]$ProjectTitle = 'KotOR: Unscripted',
    [string]$SpecsDir = '',
    [switch]$SkipProject,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$kotorCoopDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$syncPy = Join-Path $PSScriptRoot 'sync_github_projects.py'

$pyExe = Join-Path $kotorCoopDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pyExe)) {
    $pyExe = 'python'
}

if ([string]::IsNullOrWhiteSpace($SpecsDir)) {
    $SpecsDir = Join-Path $PSScriptRoot '..\docs\specs'
}

$pyArgs = New-Object System.Collections.Generic.List[string]
$pyArgs.Add($syncPy)
$pyArgs.Add('--owner'); $pyArgs.Add($Owner)
$pyArgs.Add('--repo'); $pyArgs.Add($Repo)
$pyArgs.Add('--project-number'); $pyArgs.Add([string]$ProjectNumber)
$pyArgs.Add('--project-title'); $pyArgs.Add($ProjectTitle)
$pyArgs.Add('--specs-dir'); $pyArgs.Add($SpecsDir)
if ($SkipProject) { $pyArgs.Add('--skip-project') }
if ($DryRun) { $pyArgs.Add('--dry-run') }

& $pyExe @pyArgs
exit $LASTEXITCODE

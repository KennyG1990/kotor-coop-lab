<#
.SYNOPSIS
    Sync minimal retail KotOR I (+ optional KotOR II) data folders over SSH/SCP to a Hetzner VPS or second test PC.
    Copies ONLY engine-required game archives (never local saves, logs, or API credentials).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetHost,

    [string]$RemoteBase = '/srv/kotor-data',

    [ValidateSet('combined', 'k1')]
    [string]$Mode = 'combined',

    [ValidateSet('linux', 'windows')]
    [string]$RemoteOs = 'linux',

    [string]$K1Dir = '',

    [string]$K2Dir = '',

    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $K1Dir) {
    $K1Dir = Join-Path $RepoRoot 'test-install'
}
if (-not $K2Dir) {
    $K2Dir = Join-Path $RepoRoot 'games\k2'
}

if ($TargetHost -match '\s') {
    Write-Error "TargetHost must not contain whitespace: '$TargetHost'"
    exit 2
}

function Assert-GameDir {
    param(
        [string]$Label,
        [string]$DirPath,
        [string]$RequiredExe
    )
    if (-not (Test-Path -LiteralPath $DirPath -PathType Container)) {
        Write-Error "$Label folder not found: $DirPath"
        exit 1
    }
    foreach ($fileName in @('chitin.key', 'dialog.tlk', $RequiredExe)) {
        $full = Join-Path $DirPath $fileName
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
            Write-Error "$Label required file missing: $full"
            exit 1
        }
    }
    foreach ($subName in @('data', 'modules')) {
        $full = Join-Path $DirPath $subName
        if (-not (Test-Path -LiteralPath $full -PathType Container)) {
            Write-Error "$Label required folder missing: $full"
            exit 1
        }
    }
}

Assert-GameDir -Label 'KotOR I' -DirPath $K1Dir -RequiredExe 'swkotor.exe'
$Games = @(
    @{ Label = 'KotOR I'; Local = (Resolve-Path $K1Dir).Path; Sub = 'k1'; Exe = 'swkotor.exe' }
)
if ($Mode -eq 'combined') {
    Assert-GameDir -Label 'KotOR II' -DirPath $K2Dir -RequiredExe 'swkotor2.exe'
    $Games += @(
        @{ Label = 'KotOR II'; Local = (Resolve-Path $K2Dir).Path; Sub = 'k2'; Exe = 'swkotor2.exe' }
    )
}

function Join-RemotePath {
    param([string]$Base, [string]$Child)
    $b = $Base.TrimEnd('/', '\')
    if ($RemoteOs -eq 'windows') {
        return "$b\$Child"
    }
    return "$b/$Child"
}

$Planned = New-Object System.Collections.Generic.List[object]
foreach ($g in $Games) {
    $remoteRoot = Join-RemotePath $RemoteBase $g.Sub
    if ($RemoteOs -eq 'windows') {
        $mkdirCmd = "New-Item -ItemType Directory -Force -Path '$remoteRoot' | Out-Null"
    } else {
        $mkdirCmd = "mkdir -p '$remoteRoot'"
    }
    $Planned.Add(@{ Tool = 'ssh'; Args = @($TargetHost, $mkdirCmd); Desc = "Ensure $($g.Label) dir $remoteRoot" })

    $items = @('chitin.key', 'dialog.tlk', $g.Exe, 'data', 'modules')
    foreach ($opt in @('lips', 'override', 'rims', 'streammusic', 'streamsounds', 'streamwaves', 'streamvoice', 'texturepacks', 'movies')) {
        $cand = Join-Path $g.Local $opt
        if (Test-Path -LiteralPath $cand) {
            $items += $opt
        }
    }
    $localSources = @($items | ForEach-Object { Join-Path $g.Local $_ })
    $scpArgs = @('-r') + $localSources + @("${TargetHost}:$remoteRoot/")
    $Planned.Add(@{ Tool = 'scp'; Args = $scpArgs; Desc = "Upload $($g.Label) retail assets -> ${TargetHost}:$remoteRoot/" })
}

if ($DryRun) {
    Write-Output "[DRY-RUN] Mode=$Mode RemoteOs=$RemoteOs TargetHost=$TargetHost RemoteBase=$RemoteBase"
    foreach ($step in $Planned) {
        Write-Output ("  # " + $step.Desc)
        Write-Output ("  " + $step.Tool + " " + ($step.Args -join ' '))
    }
    exit 0
}

foreach ($exe in @('ssh', 'scp')) {
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) {
        Write-Error "Required OpenSSH client executable '$exe' was not found on PATH."
        exit 1
    }
}

foreach ($step in $Planned) {
    Write-Output "[SYNC] $($step.Desc)"
    & $step.Tool @($step.Args)
    if ($LASTEXITCODE -ne 0) {
        Write-Error "$($step.Tool) failed with exit code $LASTEXITCODE during: $($step.Desc)"
        exit $LASTEXITCODE
    }
}

Write-Output "[OK] Retail game data sync complete ($Mode)."

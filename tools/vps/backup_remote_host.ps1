<#
.SYNOPSIS
    Back up an existing folder from a remote Hetzner VPS or secondary PC onto a local Windows storage drive.
    Streams a compressed `.tar.gz` over OpenSSH without installing agents or mutating remote files.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetHost,

    [Parameter(Mandatory = $true)]
    [string]$RemotePath,

    [Parameter(Mandatory = $true)]
    [string]$LocalDest,

    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

if ($TargetHost -match '\s') {
    Write-Error "TargetHost must not contain whitespace: '$TargetHost'"
    exit 2
}

$trimmedRemote = $RemotePath.Trim().TrimEnd('/')
if (-not $trimmedRemote -or $trimmedRemote -eq '/' -or $trimmedRemote -match '^[A-Za-z]:\\?$') {
    Write-Error "Refusing unsafe root or empty RemotePath: '$RemotePath'"
    exit 2
}
if ($trimmedRemote -match "['`";|&<>]") {
    Write-Error "RemotePath contains unsafe shell characters: '$RemotePath'"
    exit 2
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$leaf = ($trimmedRemote -split '/')[-1]
$parent = $trimmedRemote.Substring(0, $trimmedRemote.Length - $leaf.Length).TrimEnd('/')
if (-not $parent) {
    $parent = '/'
}
$archiveName = "$leaf-$stamp.tar.gz"
$destDir = $LocalDest
$outArchive = Join-Path $destDir $archiveName
$remoteCmd = "tar -czf - -C '$parent' '$leaf'"

if ($DryRun) {
    Write-Output "[DRY-RUN] Backup Plan:"
    Write-Output "  TargetHost : $TargetHost"
    Write-Output "  RemotePath : $trimmedRemote"
    Write-Output "  OutArchive : $outArchive"
    Write-Output "  Command    : ssh $TargetHost `"$remoteCmd`" > `"$outArchive`""
    exit 0
}

if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
    Write-Error "OpenSSH client 'ssh' was not found on PATH."
    exit 1
}

New-Item -ItemType Directory -Force -Path $destDir | Out-Null
Write-Output "[BACKUP] Streaming ${TargetHost}:$trimmedRemote -> $outArchive ..."
$proc = Start-Process -FilePath 'ssh.exe' `
    -ArgumentList @($TargetHost, $remoteCmd) `
    -RedirectStandardOutput $outArchive `
    -NoNewWindow -Wait -PassThru

if ($proc.ExitCode -ne 0) {
    Write-Error "Remote backup tar stream failed with exit code $($proc.ExitCode)"
    exit $proc.ExitCode
}

$sizeMb = [Math]::Round(((Get-Item -LiteralPath $outArchive).Length / 1MB), 2)
Write-Output "[OK] Saved remote backup: $outArchive ($sizeMb MB)"

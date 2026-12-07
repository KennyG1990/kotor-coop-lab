<#
.SYNOPSIS
    Builds the packaged installer + ZIP + LGPL sources, pushes both repos + release tag to GitHub, publishes the GitHub Release, and syncs atomic specs.
.EXAMPLE
    .\tools\publish_release.ps1 -Tag v0.8.0 -DryRun
    .\tools\publish_release.ps1 -Tag v0.8.0 -Title "v0.8.0 MMO Pillars"
    .\tools\publish_release.ps1 -Tag v0.8.0-rc1 -Prerelease
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Tag,
    [string]$Title = '',
    [string]$Notes = '',
    [string]$Repo = 'KennyG1990/kotor-coop-lab',
    [string]$EngineRepoUrl = 'https://github.com/KennyG1990/kotor-coop-player2.git',
    [switch]$Prerelease,
    [switch]$SkipPackage,
    [switch]$SkipPush,
    [switch]$SkipProjectSync,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

if ($Tag -notmatch '^v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.]+)?$') {
    throw "Invalid release tag '$Tag'. Expected format like v0.8.0 or v0.8.0-rc1."
}

$kotorCoopDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$workspaceRoot = (Resolve-Path (Join-Path $kotorCoopDir '..')).Path
$engineRepoDir = Join-Path $workspaceRoot 'kotor-coop-player2'
$distDir = Join-Path $kotorCoopDir 'dist'
$syncScript = Join-Path $PSScriptRoot 'sync_github_projects.ps1'

if (-not $Title) {
    $Title = "KotOR: Unscripted $Tag"
}
if (-not $Notes) {
    $Notes = "Automated release $Tag with self-updating Windows installer (KotOR-Unscripted-Setup-$Tag.exe), portable ZIP, and LGPL sources."
}

$pyExe = Join-Path $kotorCoopDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pyExe)) {
    $pyExe = 'python'
}

$setupExe = Join-Path $distDir "KotOR-Unscripted-Setup-$Tag.exe"
$zipFile = Join-Path $distDir "KotOR-Unscripted-$Tag.zip"
$sourcesDir = Join-Path $distDir "KotOR-Unscripted-$Tag-sources"

if ($DryRun) {
    Write-Host "[DRY-RUN] Release pipeline for $Repo tag $Tag ($Title):"
    if (-not $SkipPackage) {
        Write-Host "  1. Package: $pyExe tools/package.py --version $Tag --release-tag $Tag"
    } else {
        Write-Host "  1. Package: skipped (-SkipPackage)"
    }
    if (-not $SkipPush) {
        if (Test-Path -LiteralPath $engineRepoDir) {
            Write-Host "  2. Engine Git: git -C `"$engineRepoDir`" -c http.sslBackend=openssl push origin main self-directed-levelup"
        }
        Write-Host "  3. Companion Git: check divergence vs origin/main, tag $Tag, git -C `"$kotorCoopDir`" -c http.sslBackend=openssl push origin main self-directed-build refs/tags/$Tag"
    } else {
        Write-Host "  2-3. Git Push: skipped (-SkipPush)"
    }
    $relFlag = if ($Prerelease) { '--prerelease' } else { '--latest' }
    Write-Host "  4. Release: gh release create $Tag `"$setupExe`" `"$zipFile`" `"$sourcesDir/*.tar.gz`" --repo $Repo --title `"$Title`" $relFlag"
    if (-not $SkipProjectSync -and (Test-Path -LiteralPath $syncScript)) {
        & $syncScript -Repo $Repo -DryRun
    }
    exit 0
}

& gh auth status 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "GitHub CLI auth is missing or invalid. Run: gh auth login -h github.com -s project,repo"
}

if (-not $SkipPush) {
    $dirtyEng = if (Test-Path -LiteralPath $engineRepoDir) { & git -C $engineRepoDir status --porcelain --untracked-files=no } else { @() }
    if ($dirtyEng) {
        throw "kotor-coop-player2 has uncommitted tracked changes. Commit cleanly before publishing a release."
    }
    $remoteMainLine = & git -C $kotorCoopDir -c http.sslBackend=openssl ls-remote origin refs/heads/main 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to query origin/main over OpenSSL TLS: $remoteMainLine"
    }
    $remoteSha = (($remoteMainLine | Select-Object -First 1) -split '\s+')[0]
    if ($remoteSha -match '^[0-9a-fA-F]{40}$') {
        & git -C $kotorCoopDir -c http.sslBackend=openssl fetch origin main 2>&1 | Out-Null
        & git -C $kotorCoopDir merge-base --is-ancestor $remoteSha main
        if ($LASTEXITCODE -ne 0) {
            throw "Remote origin/main ($remoteSha) has commits not yet merged into local main. Run: git -C kotor-coop -c http.sslBackend=openssl pull --rebase origin main (or merge origin/main) before publishing."
        }
    }
}

$headSha = (& git -C $kotorCoopDir rev-parse HEAD).Trim()

if (-not $SkipPackage) {
    Write-Host "[1/4] Building package & Setup EXE for $Tag (commit $($headSha.Substring(0, 7)))..."
    Push-Location $kotorCoopDir
    try {
        & $pyExe tools/package.py --version $Tag --release-tag $Tag --lab-commit $headSha
        if ($LASTEXITCODE -ne 0) {
            throw "tools/package.py failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
}

$assets = New-Object System.Collections.Generic.List[string]
foreach ($reqFile in @($setupExe, $zipFile)) {
    if (-not (Test-Path -LiteralPath $reqFile)) {
        throw "Expected release artifact missing: $reqFile"
    }
    $assets.Add($reqFile)
}
if (Test-Path -LiteralPath $sourcesDir) {
    Get-ChildItem -LiteralPath $sourcesDir -File | ForEach-Object { $assets.Add($_.FullName) }
}

if (-not $SkipPush) {
    if (Test-Path -LiteralPath $engineRepoDir) {
        Write-Host "[2/4] Pushing kotor-coop-player2 (main, self-directed-levelup)..."
        & git -C $engineRepoDir -c http.sslBackend=openssl push origin main self-directed-levelup
        if ($LASTEXITCODE -ne 0) {
            throw "git push failed for kotor-coop-player2."
        }
    }
    Write-Host "[3/4] Tagging $Tag and pushing kotor-coop (main, self-directed-build)..."
    & git -C $kotorCoopDir tag -f $Tag main
    if ($LASTEXITCODE -ne 0) {
        throw "git tag $Tag failed."
    }
    & git -C $kotorCoopDir -c http.sslBackend=openssl push origin main self-directed-build "refs/tags/$Tag" --force-with-lease
    if ($LASTEXITCODE -ne 0) {
        throw "git push failed for kotor-coop."
    }
}

Write-Host "[4/4] Publishing GitHub Release $Tag to $Repo..."
& gh release view $Tag --repo $Repo 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    & gh release upload $Tag @assets --clobber --repo $Repo
    if ($LASTEXITCODE -ne 0) {
        throw "gh release upload failed for $Tag."
    }
    $editArgs = @('release', 'edit', $Tag, '--repo', $Repo, '--title', $Title, '--notes', $Notes)
    if ($Prerelease) { $editArgs += '--prerelease' } else { $editArgs += '--latest' }
    & gh @editArgs
    if ($LASTEXITCODE -ne 0) {
        throw "gh release edit failed for $Tag."
    }
} else {
    $createArgs = @('release', 'create', $Tag) + $assets + @('--repo', $Repo, '--title', $Title, '--notes', $Notes)
    if ($Prerelease) { $createArgs += '--prerelease' } else { $createArgs += '--latest' }
    & gh @createArgs
    if ($LASTEXITCODE -ne 0) {
        throw "gh release create failed for $Tag."
    }
}

if (-not $SkipProjectSync -and (Test-Path -LiteralPath $syncScript)) {
    & $syncScript -Repo $Repo
    if ($LASTEXITCODE -ne 0) {
        throw "sync_github_projects.ps1 failed."
    }
}

Write-Host "DONE: Published release $Tag to https://github.com/$Repo/releases/tag/$Tag"

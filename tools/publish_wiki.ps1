# Sync docs/wiki/*.md directly to KennyG1990/kotor-unscripted.wiki.git
param(
    [string]$RepoUrl = 'https://github.com/KennyG1990/kotor-unscripted.wiki.git',
    [string]$WikiSrc = (Join-Path (Split-Path -Parent $PSScriptRoot) 'docs\wiki')
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path $WikiSrc)) {
    throw "Wiki source folder missing: $WikiSrc"
}

$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("kotor-wiki-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
try {
    Write-Host "Cloning $RepoUrl -> $tmp ..."
    git clone $RepoUrl $tmp
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to clone $RepoUrl. Make sure you clicked 'Create the first page' once in the GitHub Wiki tab!"
    }

    Get-ChildItem -Path $WikiSrc -Filter '*.md' | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination (Join-Path $tmp $_.Name) -Force
    }

    Push-Location $tmp
    try {
        git add '*.md'
        $changes = git status --porcelain
        if (-not $changes) {
            Write-Host 'GitHub Wiki is already up to date.'
            return
        }
        git commit -m 'docs(wiki): sync KotOR Unscripted MMO & Dual Revan Raid Guides'
        git push origin HEAD
        Write-Host 'Successfully published all guides to GitHub Wiki!'
    }
    finally {
        Pop-Location
    }
}
finally {
    if (Test-Path $tmp) {
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    }
}

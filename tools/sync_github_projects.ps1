<#
.SYNOPSIS
    Idempotently syncs KotOR: Unscripted roadmap items into GitHub Issues and an optional GitHub Project.
.EXAMPLE
    .\tools\sync_github_projects.ps1 -DryRun
    .\tools\sync_github_projects.ps1 -Owner KennyG1990 -Repo KennyG1990/kotor-coop-lab -ProjectNumber 1
#>
[CmdletBinding()]
param(
    [string]$Owner = 'KennyG1990',
    [string]$Repo = 'KennyG1990/kotor-coop-lab',
    [int]$ProjectNumber = 0,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$RoadmapItems = @(
    @{
        Title = '[v0.6.0-rc10] 2-Person Mini PC + WAN Playtest (COOP-001 / COOP-003)'
        Labels = @('qa', 'playtest')
        State = 'open'
        Body = "Deploy v0.6.0-rc10 on Mini PC, test packaged auto-update & Single-Port Mux over WAN with 2 real players, and record UX friction points."
    },
    @{
        Title = '[v0.7.0] Tiered Gear, Crystal & Mod Vendors (Credit Sink)'
        Labels = @('enhancement')
        State = 'open'
        Body = "Add Lv 10/20/30/40/50 gear, crystal, and upgrade mod vendors so credits drive real RPG progression."
    },
    @{
        Title = '[v0.7.0] Player-to-Player !trade & Persistent !bank Stash'
        Labels = @('enhancement')
        State = 'open'
        Body = "Two-player confirmed item/credit trade workflow plus per-account cross-zone vault stash."
    },
    @{
        Title = '[v0.7.0] Credit-Funded Character !respec Terminal'
        Labels = @('enhancement')
        State = 'open'
        Body = "Allow resetting feats, Force powers, skills, and Level 8/15 class promotion at hub terminals."
    },
    @{
        Title = '[v0.7.0] Unified Galactic Comlink In-Game MMO Menu'
        Labels = @('enhancement')
        State = 'open'
        Body = "Surface Party, Factions, Job Board, Travel, PvP/Alignment, and Respec via interactive UI instead of 23 ! chat commands."
    },
    @{
        Title = '[v0.8.0] Tank Threat/Aggro, !taunt, Party Buff HUD & Death Recap'
        Labels = @('enhancement')
        State = 'open'
        Body = "Role-defining threat management, cast/buff frames, and combat breakdown on death."
    },
    @{
        Title = '[v0.8.0] Guilds/Clans, Whispers & Refactor sandbox_server.py Monolith'
        Labels = @('enhancement')
        State = 'open'
        Body = "Persistent Guilds + whispers and split 6800+ line sandbox_server.py into focused modules."
    }
)

if ($DryRun) {
    Write-Host "[DRY-RUN] Target Repo: $Repo (Project #$ProjectNumber)"
    foreach ($item in $RoadmapItems) {
        Write-Host " - Would ensure issue: $($item.Title)"
    }
    exit 0
}

$existingRaw = & gh issue list --repo $Repo --state all --limit 200 --json number,title,url
if ($LASTEXITCODE -ne 0) {
    throw "Failed to list issues from $Repo. Run 'gh auth login -h github.com' first."
}
$existing = @()
if ($existingRaw) {
    $existing = $existingRaw | ConvertFrom-Json
}
$byTitle = @{}
foreach ($ex in $existing) {
    $byTitle[$ex.title] = $ex.url
}

foreach ($item in $RoadmapItems) {
    $url = $byTitle[$item.Title]
    if (-not $url) {
        Write-Host "Creating issue: $($item.Title)"
        $argsList = @('issue', 'create', '--repo', $Repo, '--title', $item.Title, '--body', $item.Body)
        $created = & gh @argsList
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create issue: $($item.Title)"
        }
        $url = ($created | Select-Object -Last 1).Trim()
    } else {
        Write-Host "Already exists: $($item.Title) -> $url"
    }
    if ($ProjectNumber -gt 0 -and $url) {
        & gh project item-add $ProjectNumber --owner $Owner --url $url | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Could not add $url to Project #$ProjectNumber (ensure 'project' scope on gh token)."
        }
    }
}
Write-Host "GitHub Projects roadmap sync complete."

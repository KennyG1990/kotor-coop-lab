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
        State = 'closed'
        Body = "Implemented verified 5-tier K1 & K2 vendor catalogs (!shop, !buy, !sell) with equipped-item protection and atomic credit rollback (v0.7.0 Wave 1)."
    },
    @{
        Title = '[v0.7.0] Player-to-Player !trade & Persistent !bank Stash'
        Labels = @('enhancement')
        State = 'closed'
        Body = "Implemented atomic 2-player !trade with confirm invalidation & rollback plus persistent K1<->K2 !bank vault stash (v0.7.0 Wave 1)."
    },
    @{
        Title = '[v0.7.0] Credit-Funded Character !respec Terminal'
        Labels = @('enhancement')
        State = 'closed'
        Body = "Implemented coopsandbox respec + !respec confirm resetting feats/powers/skills to Lv1 while preserving XP & gear (v0.7.0 Wave 1)."
    },
    @{
        Title = '[v0.7.0] Unified Galactic Comlink In-Game MMO Menu'
        Labels = @('enhancement')
        State = 'closed'
        Body = "Implemented paginated Galactic Comlink ModMenuScreen on ops_board and !menu/!comlink (v0.7.0 Wave 1)."
    },
    @{
        Title = '[v0.8.0] Tank Threat/Aggro, !taunt, Party Buff HUD & Death Recap'
        Labels = @('enhancement')
        State = 'closed'
        Body = "Implemented !taunt C++ threat pull, Boss -> Target aggro indicator on Boss HUD, and PvE [DEATH RECAP] + !recap (v0.7.0 Wave 3)."
    },
    @{
        Title = '[v0.8.0] Guilds/Clans, Whispers & Refactor sandbox_server.py Monolith'
        Labels = @('enhancement')
        State = 'open'
        Body = "Persistent Guilds (!guild/!g) + private whispers (/w/!r) and extracted mmo_economy/mmo_comlink/mmo_social modules shipped in v0.7.0; full sandbox_server split remains open."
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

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
    },
    @{
        Title = '[KJK-T1-1] Spec Sheet: Curated K1 & TSL Emissive Light-Fitting Tables'
        Labels = @('enhancement', 'spec-sheet', 'graphics')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t1-1 — Parse MIT-licensed k1.toml/tsl.toml/fittings.toml light rules in pbr.cpp/objectlights.cpp while filtering lamp=false fake glows."
    },
    @{
        Title = '[KJK-T1-2] QUIRKS.md Engine Fixes: Concave/Multi-Floor Triggers, TXI Fallback & Particle Birth-Heading'
        Labels = @('bug', 'spec-sheet', 'engine')
        State = 'closed'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t1-2 — Ported Q-0023/Q-0024 even-odd + stacked-floor Trigger::isIn, loose TGA -> stock TPC TXI fallback, and AlignedToParticleDir birth basis (Q-0133..0764 audit tracked in spec)."
    },
    @{
        Title = '[KJK-T1-3] One-Click F12 Bug-Report Bundle (Engine Hotkey + Sanitized .zip Exporter)'
        Labels = @('enhancement', 'spec-sheet', 'qa')
        State = 'closed'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t1-3 — Added C++ F12 hotkey & bugreport console command plus Launcher/diagnostics zero-secret .zip exporter with screenshot and breadcrumbs."
    },
    @{
        Title = '[KJK-T2-1] Spec Sheet: 6-Directional Per-Model Light Probes & Capsule Contact Shadows'
        Labels = @('enhancement', 'spec-sheet', 'graphics')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-1 — Sample 6-axis lightmap irradiance per model + soft capsule contact darkening in OpenGL PBR shaders."
    },
    @{
        Title = '[KJK-T2-2] Spec Sheet: Procedural Character Life (head_look, foot_plant, hilt_stow)'
        Labels = @('enhancement', 'spec-sheet', 'animation')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-2 — Procedural speaker/target head look, stair/ramp foot IK, and K2-robe-aware hip saber holstering."
    },
    @{
        Title = '[KJK-T2-3] Spec Sheet: glow_shell ProgFX & Saber/Body Scorch Decals'
        Labels = @('enhancement', 'spec-sheet', 'graphics')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-3 — 2cm extruded energy shield/buff/stealth shells (ProgFX 1401-1426, 1800) and persistent saber/body impact marks."
    },
    @{
        Title = '[KJK-T2-4] Spec Sheet: GPU Room Occlusion Queries & Fog-Range VIS Expansion'
        Labels = @('enhancement', 'spec-sheet', 'performance')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-4 — GL_ANY_SAMPLES_PASSED room AABB culling (15-frame hysteresis) + Q-0305 SunFogFar room visibility expansion."
    },
    @{
        Title = '[KJK-T2-5] Spec Sheet: Deterministic Peer-Synced TSL Weather'
        Labels = @('enhancement', 'spec-sheet', 'world')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-5 — FNV-1a(resref, sim_time/300s) deterministic rain/snow/lightning honoring DisableWeather rooms at 0 net overhead."
    },
    @{
        Title = '[KJK-T2-6] Spec Sheet: NAT-Free Co-Op Join Codes / UDP Relay & Persisted seats.json Recovery'
        Labels = @('enhancement', 'spec-sheet', 'networking')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-6 — Disk-persisted rejoinToken per host (seats.json) + UDP hole-punch/relay join codes for zero-port-forward testing."
    },
    @{
        Title = '[KJK-T2-7] Spec Sheet: Client-Side Active Ragdolls & Optional Saber Dismemberment'
        Labels = @('enhancement', 'spec-sheet', 'low-priority')
        State = 'open'
        Body = "Spec: docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md#kjk-t2-7 — View-only client ragdolls and deterministic seeded saber severing with cooling caps (deferred pending C++ physics integration)."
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

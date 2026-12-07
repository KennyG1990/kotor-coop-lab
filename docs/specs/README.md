# Atomic Feature & Function Spec Sheets

**Rule:** 1 atomic feature, fix, phase, or function = 1 standalone spec file (`docs/specs/<id>-<slug>.md`) = 1 GitHub Issue + 1 GitHub Project card. Never bundle multiple features into a master roadmap or combined spec file.

## Required Frontmatter & Sections

Each `.md` spec sheet (except this `README.md`) MUST begin with single-line YAML frontmatter:

```yaml
---
id: KJK-T2-5
title: Deterministic Peer-Synced Weather (FNV-1a Epoch & DisableWeather)
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: enhancement, spec-sheet, world, repo:kotor-coop-player2
source_ref: engine/kjk docs/GRASS-WEATHER.md, crates/game/src/weather.rs (MIT)
commits: 8867b3c (main)
validation: validation/2026-12-05-kjk-t2-4a-fog-vis-and-t2-5-weather.json
---
```

Valid `status` values: `Todo`, `In Progress`, `Done`, `Deferred`.
Required headings: `## Problem`, `## Scope & Target Functions`, `## Design & Contracts`, `## Acceptance Criteria`, `## Negative & Edge-Case Checks`, `## Validation`.

## Sync to GitHub Issues & GitHub Projects

```powershell
python tools/sync_github_projects.py --owner KennyG1990 --repo KennyG1990/kotor-unscripted --project-number 9 --project-title "KotOR: Unscripted"
```

## Explicit Tier 3 Non-Goals (Excluded From Adoption)

- **Core Odyssey Parsers / NWScript VM (`fmt_odyssey`, `script_ncs`):** Redundant with our `reone` C++20 fork.
- **Jedi Academy Real-Time Combat / Ghoul2 (`sim/combat`, `asset_ja`):** Breaks d20 RPG raid balance and forces a third game install.
- **DLSS 310.5.3 / wgpu Ray Queries / `egui` Save Editor:** Tightly coupled to `wgpu`/Bevy and NGX licensing.
- **Pure-Rust Bink Decoder (`crates/bink`):** Low ROI for MMO Free Mode gameplay.

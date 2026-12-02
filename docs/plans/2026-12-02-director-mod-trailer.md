# KotOR: Unscripted — Living Galaxy MMO & WoW: Forever Mod Launch Trailer Plan

**Date:** 2026-12-02
**Lane:** FULL (`SPECIFIED` -> `VERIFIED`)
**Director Slug:** `kotor-unscripted-living-galaxy-mmo-trail`
**Budget Cap:** `$0.00` (`providers` all set to `handoff`; zero paid cloud generation calls)

## 1. Honest Design Critique
- Stitching raw 20 fps debug-bannered test harness clips directly together with silence produces a flat diagnostic reel and fails `director.qc_film` (missing audio stream, mismatched frame rate/aspect across `1280x720` and `1920x1080`, baked `[BOSS RAID]` HUD bars).
- Avoiding two known `qc_film` faults seen in prior projects:
  1. Peak clipping (`max_db > -0.5 dBFS`) from `normalize=true` + `limiter=false`.
  2. `mid_shot_cuts` / `mid_shot_jumps` triggered by pre-splicing hard cuts inside a single shot asset.
- Post-first-render visual critique also caught `t7` overlapping the `2x2` quad middle seam (`y=0.50..0.53`) and weak camera angles on initial `s01`/`s04`/`s05` takes; all four were re-captured/repositioned cleanly (`t6`/`t7` at `y=0.37`/`0.45`, outdoor Taris spire promenade for `s01`, Dantooine golden sunset river for `s04`, and unoccluded multi-player shard shots for `s05`/`s06`).

## 2. Storyboard (4 Acts, 10 Shots, 53.0s)

| Act / Scene | Shot | Duration | Module / Source | Focus |
|---|---|---|---|---|
| `sc01` World Reborn | `s01` | `5.0s` | `tar_m02ab` live rain glide | Outdoor Taris spire promenade & wet metal reflections |
| `sc01` World Reborn | `s02` | `5.0s` | `manm26ab` live clear glide | Waterfall, Snell water refraction & caustics |
| `sc01` World Reborn | `s03` | `5.0s` | `unk_m41aa` live storm glide | Ebon Hawk hull & smoothed tide puddles |
| `sc01` World Reborn | `s04` | `5.0s` | `danm14aa` live sunset glide | Golden volumetric sunbeams & river refraction |
| `sc02` Orders & Shards | `s05` | `5.0s` | `danm14aa` live shard pan | Independent Dantooine player shard & speeders |
| `sc02` Orders & Shards | `s06` | `5.0s` | `korr_m35aa` Academy shard pan | Sith Academy hierarchy & joinable orders |
| `sc03` Raid Bosses | `s07` | `5.5s` | `AriaVanguard` cropped 1080p POV | Tank vanguard & Force Valor party buffs |
| `sc03` Raid Bosses | `s08` | `5.5s` | 4-POV Boss Raid quad-split | 4 live clients fighting Exiled Dark Master |
| `sc04` Faction PvP | `s09` | `5.5s` | `MalgusRavager` cropped 1080p POV | Dark Sith Force Lightning duel |
| `sc04` Faction PvP | `s10` | `6.5s` | 4-POV 2v2 PvP quad + title hold | Light vs Dark open-world PvP & finale card |

## 3. Acceptance Contract & Negative Checks
- **Resolution & Timing:** `1920x1080`, `24 fps`, `53.0s` assembled duration (`final.mp4` + export zip).
- **Audio Integrity:** `has_audio == true`, `silent == false`, `clipping == false` (`max_db <= -0.5 dBFS`), stereo 48 kHz music + effects + procedural weather ambiences (`mean_db: -18.0`, `max_db: -2.8`).
- **Cut Integrity:** `mid_shot_cuts == []`, `mid_shot_jumps == []`, `black_spans == []`.
- **Spend Integrity:** `spent_usd == 0.0`.
- **Visual Verification:** Inspect rendered 10-shot storyboard contact sheet, poster frame, and `final.mp4` directly.
- **Process Cleanup & Isolation:** Headless captures use `REONE_COOP_LOOPBACK=1`, ephemeral control port, and temp workspace; verify zero lingering `engine.exe` processes.
- **Rollback:** Delete the Director film directory and revert the two new documentation/validation files if needed; no runtime game files or friend-coop binaries are modified.

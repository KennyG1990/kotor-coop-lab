# Project Adapter & AAR Ledger (`KotOR: Unscripted`)

## 1. Authoritative References & Ledgers
- **Repo & Branches:**
  - Companion & Launcher Lab: `g:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop` (`self-directed-build`)
  - Engine Fork (GPL-3.0): `g:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop-player2` (`self-directed-levelup`, staged in `play/fork/`)
- **Notion Sync Targets (via `notion-mcp-server`):**
  - Gameplay Features Spec: `4214618ed15b81e18873d68493bca594`
  - Roadmap & Shipping Checklist: `4164618ed15b81968a6dc8add6840d7d`
  - Live Handoff Ledger: `4224618ed15b814d83cdcca773ac1975`
- **Local Planning & Evidence Dir (git-ignored):** `local/player2-engine-runs/`

## 2. Validation & Packaging Gates
- **Unit & Integration Suite:** `python -m pytest -q` (must pass 100% with 0 failures).
- **Hidden Multi-Module Campaign Harness:**
  - Scripted (`0` joules): `$env:REONE_COOP_LOOPBACK='1'; python tools/playthrough_harness.py --scripted`
  - Live Player2 (`gpt-oss-120b`, stop floor `1,000` joules): `$env:REONE_COOP_LOOPBACK='1'; python tools/playthrough_harness.py --live`
- **Targeted Hidden-Game Bot Checks:** `tools/talk_bot_check.py`, `tools/settings_page_bot_check.py`, `tools/pack_ui_bot_check.py`, `tools/loot_bot_check.py`, `tools/voice_bot_check.py`, `tools/wave7_bot_check.py`.
- **Engine Fork Regressions (required after any C++ edit):** C++ GoogleTests + `tools/friend_seat_bot_check.py` (`9/9`) + `tools/smoke_reone.py --mode free` (`32/32`) & `--mode story` (`24/24`).
- **Distribution Build & Unpack Gate:**
  - `python tools/package.py`
  - `Start-Process -FilePath ".\dist\KotOR-Unscripted-Setup-<engine_sha>.exe" -ArgumentList @("--unpack-to", $scratch, "--no-launch") -Wait -PassThru`

## 3. Banked AAR Lessons
- **2026-11-26 (Wave 8 — Playthrough Harness & 16 Field Fixes, `733b02b`):**
  - *Lesson:* Scripted dialogue logs in KotOR emit silent checks, computer terminal options (`[Computer] ...`, `Log out.`), lowercase/bracket placeable tags (`Supplies`, `[Trap]`), and `stunt_*` cutscene arrivals (`Untitled`). Filter non-human speakers in both `interject.py` and `witness.py` so background appraisal/lie-detection never fires on UI chrome.
  - *Lesson:* Companion follow/navigation across multi-room KotOR modules requires opening intermediate unlocked shut doors along the path, allowing active shrinking-distance corridor walks more time before teleporting, and returning to `follow` automatically after one-off interactions unless `wait` was explicitly ordered.
- **2026-11-26 (Wave 9 — Conversation Settings Purge & Unified Mod Settings, `62153c1`):**
  - *Lesson:* Never place meta configuration toggles inside companion `.dlg` conversations; keep all 15 companion & global settings unified across `Options -> Companions` (`settings_page.py`) and Launcher `#modSettingsModal` (`launcher_app.py` / `launcher_ui.html`).
  - *Hazard:* Removing or adding fixed rows in `talk.exchange` shifts hardcoded `pick(N)` indices in `tests/test_talk.py` and `tests/test_reactance.py`; grep `pick\(` before running the full suite.
  - *Hazard:* Win32 GUI EXEs (`/SUBSYSTEM:WINDOWS`) run asynchronously under `&` in PowerShell; always wait explicitly via `Start-Process -Wait -PassThru`.
- **2026-11-26 (Wave 10 — Headless Gameplay & In-Game UI/UX Polish):**
  - *Lesson:* Multi-round `task` sweeps (`[What happened ... You are on a job:]`) must execute intermediate steps silently (`silent_task_step` in `controller.py`), speaking only on the initial player order and final completion/obstruction turn so companions never spam repetitive `"I'll check the remaining containers"` lines.
  - *Lesson:* Safe hubs (`ebo_m12aa` Ebon Hawk & cantinas) stack up to 6+ non-dialogue utilities (`give`, `owed`, `journal`, `jedi`, `bench`, `shop`, `retire_ask`, `bout_menu`); use `[More actions together]` (`talk.actions_exchange`) when `len(utilities) > 3` so `>= 2` roleplay dialogue replies always stay visible and zero contextual actions are silently dropped.
  - *Hazard:* `cooplegend` creatures inherit `quickCharacterForAutomation(slot)` base-class proficiencies (no Jedi feats); assigning `g_a_jedirobe01` or `g_w_lghtsbr01` fails `Creature::equip` prerequisite checks and leaves Legends in underwear.
  - *Hazard:* Clicking a creature via `host.cmd('click <id> now')` selects that creature on the host console; always call `host.cmd('selectleader')` before running leader-targeted console commands (`additem`, `setskill`, `addspell`).

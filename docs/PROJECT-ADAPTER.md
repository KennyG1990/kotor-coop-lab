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
- **Hidden Multi-Module Campaign Harnesses:**
  - Scripted (`0` joules): `$env:REONE_COOP_LOOPBACK='1'; python tools/playthrough_harness.py --scripted` (`18/18`) & `python tools/organic_playthrough_harness.py --scripted` (`12/12`)
  - Live Player2 (`gpt-oss-120b`, stop floor `1,000` joules): `$env:REONE_COOP_LOOPBACK='1'; python tools/playthrough_harness.py --live` & `python tools/organic_playthrough_harness.py --live --fresh` (`13/13`)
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
- **2026-11-27 (Wave 11 — OpenRouter Layer Studio, ENet Reconnect Fix, Anti-Repeat & Organic No-Cheats Harness):**
  - *Lesson:* `AiLive`-style 6-subsystem OpenRouter routing (`talk`, `jedi`, `combat`, `build`, `story`, `upkeep`) requires live model-catalog discovery (`openrouter_catalog.py`), DPAPI encrypted key capture/scrubbing, a 1h USD spend ledger (`openrouter-spend.json`), per-layer reasoning effort + token headroom, channel-tag unwrapping, degenerate-whitespace retry, and automatic fallback to the workspace default model.
  - *Lesson:* During heavy module warps (`tar_m02aa` / `ebo_m12aa`), ENet can auto-reconnect the companion via `rejoinToken`, spawning `coop_guest_2` with `talkable=False`, `talkRequests=0`, and `packUi=False`. Both `controller._talk_turn` (via `engine.seat_talk_status()`) and `pack_ui.watch` must re-mark `cooptalkable` / `cooppackui` and reset `talk_seen` whenever `seat_cid` changes, `seat_talkable` drops `False`, or `asked < talk_seen`.
  - *Lesson:* `controller._plan_tick` (`area_sweep`) must redirect non-container placeable picks (like `Workbench`) to the closest `unchecked_unlocked_containers` entry and skip unreachable queued boxes instead of aborting `self.task`; `life.check_chapter` must use `_trim_prose` word-boundary caps instead of hard slicing (`[:700]` / `[:240]`); and `said_again_note` + `options_rules` must explicitly ban reusing prior intro stems so companions do not repeat their opening pitch when asked about their past.
  - *Hazard:* Adding rules to `HARD RULES` (`player2.py`) can push un-trimmed `companion_decision` test packets over `compiler.ALLOWANCES['companion_decision']`, silently dropping optional `world` (`rank=1`) and `inner` (`rank=3`) sections (`tests/test_inner.py`); keep `ALLOWANCES` headroom matched to prompt growth.
  - *Hazard:* `SW_SHOWMINNOACTIVE` produces all-black `0` pixel OpenGL captures on Windows; run organic harnesses headless (`visible=False` FBO). Always gate `p2talk` submenu clicks on `talkstate.opened != prev_opened`, verify `ctx().get('module')` + `actions_allowed` + `!paused` after `warp`, and call `os._exit(rc)` after teardown so stalled executor threads never hang script exit.
- **2026-11-27 (Wave 12 — `gpt-oss-120b` Context Engineering, Budget Isolation & OpenRouter Cloud Check Upgrade):**
  - *Lesson:* Model quirks on `gpt-oss-120b` (`their`/`your` pronoun flips on `p2talk` options, suggesting already-looted `Footlocker`s, `"Hey, Trask."` / `"Nice work, Duros"` bystander greetings, echoing `"id 71"` during conversational pointing, and `"boarding-party sergeant"` Republic backstory inversion) were prompt/schema-order bugs in Python (`talk.py`, `persona.py`, `player2.py`, `scout.py`). Fixing `ping_id` placement **before** `reply` (`ping=True`), explicit partner naming (`turn_to_talk` + `OBSERVED NOW` + `appraisal_messages`), `seen_health(..., keep_empty=...)`, and validation-error `retry_hint` in `_structured_once` raised `scout_live_check.py` from `5/6` to `6/6` and eliminated mis-greetings & pronoun drift live (`13/13` organic live with `has_life: true`).
  - *Lesson:* Older companions (`age >= 45`) frequently failed `check_skeleton` on `older_by` live-parent bounds or timed out at `wait=90`; injecting `max_living_gap = OLDEST - age`, raising `write_life_bones` to `wait=150`, skipping background `_write_life`/`_maybe_party_view` while `self.talk` is active, and isolating harness `Controller`/`Player2Client` `root=run_dir` keeps user `local/player2/joules-today.json` byte-identical across test campaigns.
  - *Hazard:* Keep `decision_schema(True, True)` identical to `DECISION_SCHEMA` and `decision_schema(False)` property order untouched (`tests/test_inner.py`), preserve `'THE FIGHT, AND WHAT LED UP TO IT (oldest first)'` at line 0 of `appraisal_messages` user prompt (`tests/test_fight_view.py`), and guard `strip_leaked_ids` / `_normalize_label_pronouns` against currency/distance units and plural inanimate nouns (`credits`, `lockers`, etc.).
- **2026-11-27 (Wave 13 — Visual Bug-Hunt, Multi-Planet Exploration & 120b Fixes):**
  - *Lesson:* In `engine.chat_lines`, replace prose `'; '` with `' - '` before stripping control bytes and bare `;` command separators so companion semicolons read cleanly without opening console injection; in `controller._maybe_style`, skip appending duplicate `'settled how they fight'` memory rows when `(feats, powers, grenades)` match the prior pick; widen `OverBudget` `last_action` error slices to `[:140]` so messages are not truncated mid-word.
  - *Lesson:* Adding explicit `side` count phrasing in `goal._stands()` fixed the 120b `'1 of 3'` goal recall failure (`22/22`); keeping `diary.entry_messages` free of generic `"plain spoken notes"` phrasing avoids conflicting with rambler voices while explicitly banning unmentioned wishes/backstory.
  - *Hazard:* In reone harness console, `guidump <tag>` prints `<tag> missing` and exits `ok=True`; always inspect `'<tag> at=' in output and 'visible=1' in output`. In `tools/explore_check.py`, exclude or annotate overheard ambient NPCs from `person` stranger probes.

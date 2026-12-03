# 2026-12-03 — Starting Worlds, Grounded LLM Dynamic Quests, Wall-Hugged Hub Kiosks & GitHub Workbook

## 1. Architecture & Honest Critique

1. **Client-Chosen Starting Worlds (Safe Hub + Adjacent Hunting Pair):**
   - Letting any fresh Level-1 character spawn straight into hostile open-world modules (such as `korr_m36aa` Valley of Dark Lords or `kas_m24aa` Shadowlands) causes instant spawn-camping and skips onboarding.
   - Instead, each of the 6 KOTOR worlds maps a **Safe Arrival Spaceport/Colony Hub** cleanly to an **adjacent open-world PvE/Boss Hunting Ground**:
     - **Taris:** `tar_m02aa` (Upper City South) -> `tar_m03aa` (Lower City)
     - **Dantooine:** `danm13` (Jedi Enclave) -> `danm14aa` (Courtyard)
     - **Korriban:** `korr_m33aa` (Dreshdae Colony) -> `korr_m36aa` (Valley of Dark Lords)
     - **Tatooine:** `tat_m17aa` (Anchorhead) -> `tat_m18aa` (Dune Sea)
     - **Manaan:** `manm26aa` (Ahto West) -> `manm27aa` (Sith Base, newly promoted to Sandbox combat zone)
     - **Kashyyyk:** `kas_m22aa` (Czerka Landing Port) -> `kas_m24aa` (Upper Shadowlands, newly promoted to Sandbox combat zone)
   - Client selection is exposed in the Launcher (`#sbxClientStartZone` -> `--start-zone`), C++ CLI (`--coop-start-zone`), and gateway `!_startzone <zone|choose>` (auto-redirected once for brand-new characters; returning characters refuse origin reset to protect existing progress).

2. **Grounded Capability-Compiled Dynamic Quests & Manaan-Style Murder Mysteries:**
   - Freeform LLM-only quest generation fails in KotOR because an LLM can invent NPCs, items, doors, or plot hooks that do not exist in runtime module assets.
   - Instead, `kotor_player2/dynamic_quests.py` compiles a deterministic, 100%-executable contract first across 5 playable archetypes (`cull_hunt`, `bounty_execution`, `salvage_recovery`, `sabotage_sweep`, and `murder_investigation`), constrains LLM copy strictly inside JSON schemas over those concrete targets, and injects live Job Board + active-quest ground truth into NPC dialogue (`answer_npc_with_quest_board`) when players ask *"Is there anything I can do here?"*.
   - **Murder Investigations** materialize a clickable victim corpse (`PLC_Corpse`, `42`), an encrypted evidence case (`PLC_MetalCase`, `138`), and 2 clickable suspect NPCs (`dq_suspect_*`) with interrogation choices (`Alibi`, `Confront with Forensics`, `Accuse`, or `Hush-Money Bribe`). Accusing without examining both physical corpse and evidence case is rejected; righteous conviction, corrupt bribery, and false accusation each resolve distinctly across all 6 reward axes (`XP`, `Credits`, `Items`, `Faction Reputation`, `Patron Influence + NPC Opinion`, and `Alignment`), synced live to native KotOR `journal.gui` via `NoticeKind::JournalQuest` (`coopsandbox journal_to`).

3. **Wall-Hugged BioWare Kiosks, Safe `tar_m02aa` Gateway & Native Transitions:**
   - Replaced misplaced `103` (`PLC_StarMap`) and `63` (`PLC_KolTank`) props with wall-hugged `53` (`PLC_InfoTerm`), `39` (`PLC_FootLker`), and `23` (`PLC_CompPnl`) placed by 24-ray `Area::snapPlaceableAgainstWall` (with corridor offset retry when doorways crowd an anchor).
   - Stripped vanilla `tar_m02aa` `OnEnter` Sith interrogation ambushers (`Trooper1`, `droid1`, `droid2`) so Taris remains `[SANCTUARY - SAFE ZONE]` with zero Apex Rancor boss.
   - Fixed `Trigger::acceptsTransitionActivator` in `trigger.cpp` and `ebn12_ebonexit` in `area.cpp` so sandbox-controlled client characters (`coop->isPlayerControlled`) trigger vanilla Ebon Hawk ramps (`dan13_tom12aa`) and doors cleanly.
   - **Kiosk necessity verdict:** Onboard and spaceport `ebon_board` terminals become secondary shortcuts wherever native Ebon Hawk ramp triggers operate, whereas `ops_board` (`Lv 8+` Promotion, Party, World Boss tracking, Vault save), `kolto_tank` (Heal/Alignment station), and `local_transit` (quick-lift access to sealed modules) remain essential MMO infrastructure.

4. **GitHub Project v2 Tracker (`KotOR: Unscripted Agent Workbook`):**
   - Created `https://github.com/users/KennyG1990/projects/6` linking `KennyG1990/kotor-coop-lab` and `KennyG1990/kotor-coop-player2` with `Track`, `Phase`, `Next actor`, `Size`, `Details`, `Next action`, `Commit`, `Test steps`, `Evidence`, and `Friction status` fields, seeded with 7 epic/roadmap issues.

## 2. Modified Files
- Engine (`kotor-coop-player2`, branch `self-directed-levelup`): `include/reone/game/coopsession.h`, `include/reone/net/protocol.h`, `include/reone/game/object/area.h`, `src/libs/game/object/area.cpp`, `src/libs/game/object/trigger.cpp`, `src/libs/game/coopflows.cpp`, `src/libs/game/coopfree.cpp`, `src/libs/game/coopgame.cpp`, `src/libs/game/coopsession.cpp`, `src/libs/game/coopchatsession.cpp`, `src/libs/net/protocol.cpp`, `src/apps/engine/options.h`, `src/apps/engine/optionsparser.cpp`, `src/apps/engine/engine.cpp`, `test/game/coopnet.cpp`, `test/net/roundtrip.cpp`.
- Companion / Launcher / Harnesses (`kotor-coop`, branch `self-directed-build`): `kotor_player2/dynamic_quests.py`, `kotor_player2/sandbox.py`, `kotor_player2/sandbox_server.py`, `kotor_player2/launcher_app.py`, `kotor_player2/launcher_ui.html`, `tools/sandbox_client.py`, `tools/mmo_hub_kiosk_and_safezone_harness.py`, `tools/mmo_origins_and_dynamic_quests_harness.py`, `tests/test_dynamic_quests_and_origins.py`, `tests/test_sandbox_server.py`, `play/fork/engine.json`.

# Status at 2026-12-06 (`v0.8.0` Monorepo, Modular Server, Server Browser & 23-Species Sync)

**PARTIAL: integrated monorepo (`KennyG1990/kotor-unscripted`), C++ engine unit suite, 23-species multiplayer sync (`RACE-2`), deep crafting (`CRAFT-0..5`), modular server + opt-in Server Browser (`V080-3`, `V080-2B`), and full Python suite (`2073 passed`) pass; real 2-PC WAN play (`OPS-1` / `COOP-001`..`COOP-005`) remains open.**

The project consolidated the legacy engine fork (`KennyG1990/kotor-coop-player2`, archived) into `engine/` inside `KennyG1990/kotor-unscripted`, shipping the Launcher one-click updater, 16-player multi-shard sandbox server (decomposed into `mmo_director.py`, `mmo_progression.py`, `mmo_transit.py`, and `mmo_chat_commands.py`), opt-in Public Server Directory & Browser (`mmo_directory.py` / `tools/server_directory.py`), Player2 AI companions, 23 playable species with multiplayer Dark Side sync (`RACE-1..2`), deep crafting + BoP Work-Order escrow (`CRAFT-0..5`), player vendors (`MARKET-1..2`), and telegraph raids (`RAID-1..2`). Across **92** atomic specs tracked in [docs/specs/](specs/) and [GitHub Project #9](https://github.com/users/KennyG1990/projects/9), **59 are `Done`**, **0 are `In Progress`**, **32 are `Todo`**, and **1 is `Deferred`** (`KJK-T2-7`).

## Latest Local Evidence

| Result | Check | Observed Scope |
|---|---|---|
| VERIFIED, `2073 passed` (+ `17/17` post-UI-polish) | Full Python test suite & Chromium Server Browser QA (`NO_PROXY=127.0.0.1,localhost`) | `V080-3` mixin extraction (`sandbox_server.py` `7,498 -> 1,403` lines, `133/133` parity), `V080-2B` default-private publisher + offline degradation + Chromium `Server Browser` & `1-click Connect` (`0` console/page errors) |
| VERIFIED, `69/69` GTests + `85/85` pytest + `4/4` PNGs | `RACE-2` 23-species CharGen & multiplayer `SpeciesLook` sync (`tools/race2_multiplayer_species_probe.py`) | Local 23-species picker + live Skin & Dark I-IV preview, `CoopAppearanceEntry` wire sync, remote Twi'lek / Zabrak Stage 4 / Wookiee / Devaronian Stage 4 renders + ENet reconnect persistence (`ORPHAN_ENGINE_COUNT=0`) |
| VERIFIED, `47/47` passed | C++ focused GTests (`CraftForgeTest.*:NetRoundTrip.*:CoopDedicatedSessionTest.*`) | Custom forged item binary roundtrip, DC bounds, `DamageVulnerability` percentage formatting |
| VERIFIED, `21/21` passed | Python crafting/vendor/spec suite (`NO_PROXY=127.0.0.1,localhost`) | Specializations, BoP work-order escrow, Bio-Chem consumables, vendor anti-arbitrage, spec validator, GitHub sync |
| VERIFIED, `10/10` checks + `0` findings | `tools/mmo_crafting_live_probe.py` & `tools/crafting_balance_audit.py` | 2-client OpenGL host/guest synthesis, disconnect/reconnect persistence, wear attenuation/repair, `MARKET-1` trade, `craft5-forged-tooltip-pct.png` UI inspect (`ORPHAN_ENGINE_COUNT=0`) |
| VERIFIED, `880/880` build / `46/46` GTests / `53` pytest | `v0.7.0` release verification (`DEPLOY-2`) | Integrated `engine/` build, `KotOR-Unscripted-Setup-v0.7.0.exe` `--unpack-to` check, GitHub `/releases/latest` HTTP `200` |
| VERIFIED (historical 2026-11-11 baseline) | Story & Free Mode co-op smoke (`v0.5.2`) | Two localhost/LAN clients on upstream baseline (`play/host`, `play/join`), admission, movement, restart/rejoin (`22/22`, `32/32`, `32/32`) |

Sanitized machine-readable reports live in [validation/](../validation/) — see [2026-12-06-v080-refactor-directory-and-release.json](../validation/2026-12-06-v080-refactor-directory-and-release.json), [2026-12-06-race-2-multiplayer-species-sync-and-chargen.json](../validation/2026-12-06-race-2-multiplayer-species-sync-and-chargen.json), [2026-12-06-craft-5-work-orders-specializations-biochem-and-tooltip-fix.json](../validation/2026-12-06-craft-5-work-orders-specializations-biochem-and-tooltip-fix.json), and the original [2026-11-11-summary.json](../validation/2026-11-11-summary.json). Full raw engine captures and private runtime folders remain local (`local/`).

## Remaining Acceptance Gaps (Honest Blockers to Full Claim)

- [ ] **COOP-001 / `OPS-1`:** A real second PC connects over the internet (Mini PC / WAN), passes handshake/host admission, and plays cleanly on both machines.
- [ ] **COOP-002:** Complete an ordinary manual guest character creator flow over a real 2-PC WAN session across matching game data (`RACE-2` 23-species CharGen + loopback remote sync verified locally; real 2-PC WAN session still open).
- [ ] **COOP-003:** Extended two-PC WAN combat, area transitions, and raid load streaming (`LOAD-1..2`, `NET-1..3`, `MMO-BUG-5` are still `Todo`).
- [ ] **COOP-004:** Full host save/load and client recovery after restarting a real WAN host.
- [ ] **COOP-005:** Complete a natural co-op campaign before claiming full campaign completion.

Windows Firewall rules are verified locally on the host development PC only; router port forwarding, external CGNAT, and real packet-loss WAN behavior remain unverified outside loopback emulation.

## Preservation and Provenance

Game data for local testing was copied from an already modified owner install (`15,363 files / 3,596,661,059 bytes`, omitting saves/ReShade); players supply their own clean KotOR (and optional KotOR II) installation. `Play-KotOR-Coop.cmd` (`play/host` and `play/join`) keeps the upstream [McChaffeeFAF/kotor-coop v0.5.2](https://github.com/McChaffeeFAF/kotor-coop/releases/tag/v0.5.2) reference baseline (`0e24548823c9e7c7e43816cc33ac2f0c7ce022339bd7fefa3a5e04fd96715e42`), while custom MMO builds live in `engine/` -> `play/fork/`. See [NOTICE.md](../NOTICE.md) and [REPRODUCING.md](REPRODUCING.md).

---
id: CONQUEST-2
title: Planetary Ownership Effects, Occupying Patrol Swaps, Clamped Tariffs, Harvester Yield & War Map
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, conquest, economy, ui, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/mmo_director.py, kotor-coop/kotor_player2/mmo_economy.py, kotor-coop/kotor_player2/mmo_vendors.py, kotor-coop/kotor_player2/mmo_comlink.py, kotor-coop/kotor_player2/dynamic_quests.py
commits: Implemented on main (DIEGETIC-1 + CONQUEST-2/3 + FACTION-3 wave)
validation: tests/test_conquest.py + pytest tests (2105/2105) + tools/mmo_conquest_full_e2e_harness.py (7/7, conquest-field-qm-{owner,rival}.png 1920x1080 verified, validation/2026-12-07-conquest-2-3-faction-3-diegetic-e2e.json)
---

# [CONQUEST-2] Planetary Ownership Effects, Occupying Patrol Swaps, Clamped Tariffs, Harvester Yield & War Map

## Problem

Capturing a planet or sector has no tangible world, economic, or quest impact unless zone patrols, non-sanctuary vendor pricing, resource extraction, dynamic mission framing, and the Galactic Comlink reflect whichever of the 12 factions holds the territory—while naive faction discounts risk re-opening `STRESS-1` buy-to-sell credit-printing loops.

## Scope & Target Functions

- `kotor-coop/kotor_player2/conquest.py` & `mmo_director.py`: 12-faction retail `.utc` occupying patrol rosters (`g_sithtroop*`, Republic, Mandalorians, Vulkars, Beks, Exchange, Hunters, Czerka, Sand People, Wookiees, GenoHaradan) + dynamic Beacon/Banner overhead tags
- `kotor-coop/kotor_player2/mmo_economy.py` & `mmo_vendors.py`: non-sanctuary vendor controller discount (`-15%`) & rival tariff (`+10%`), strictly clamped above `sell_value_for(...)`
- `kotor-coop/kotor_player2/mmo_crafting.py` (`CRAFT-7` integration): `+15%` planetary harvester resource yield bonus for owning-faction members
- `kotor-coop/kotor_player2/dynamic_quests.py` & `mmo_comlink.py`: ownership-reactive Occupation vs. Resistance quests + paginated Comlink Galaxy War Map (`open_war_map_menu`)

## Design & Contracts

- **12-Faction Occupying Patrol Swaps:** Whenever territory sovereignty flips in `CONQUEST-1`, frontier camp spawns and patrolling guards swap smoothly to verified K1+K2 retail `.utc` templates representing the controlling faction (e.g., Sith troopers for Sith Academy, Mandalorians for Mandalorian Clans, Czerka guards for Czerka Corp) without touching safe Spaceport or HQ spawns.
- **Arbitrage-Safe Non-Sanctuary Tariffs & Discounts:** Non-sanctuary quartermasters/field vendors apply `-15%` buy prices for controlling-faction members and `+10%` buy tariff for active rivals (never affecting immutable HQs or Safe Spaceport vanilla hubs). Every effective `buy_price` is strictly clamped above `max(sell_value_for(...) * 2 + 1, buy_floor)` across `0.25x..5.0x` `vendor_price_multiplier` to guarantee `STRESS-1` round-trip arbitrage remains impossible.
- **Harvester Yield & Ownership-Aware Quests:** `CRAFT-7` deployable harvesters inside owned zones yield `+15%` output for controlling-faction members. `dynamic_quests.py` tags zone contracts as **Occupation Patrol/Suppression** (when matching controller) vs. **Underground Resistance/Sabotage** (when contesting an enemy-held world).
- **Comlink Galaxy War Map:** Paginated `ModMenuScreen` & `!warmap` command displaying all contested sectors, controlling faction banner, remaining Stabilization Lock timer, active Challenger progress, and all 12 protected HQs.

## Acceptance Criteria

- Territory flips update occupying patrol rosters, field vendor prices, harvester yields, occupation/resistance quest generation, and the Comlink Galaxy War Map cleanly without restarting shards.
- Mathematical property test across all `0.25x..5.0x` multipliers & all 12 faction discounts verifies `sell_value < effective_buy_price` on every item and Kolto crate.

## Negative & Edge-Case Checks

- Discounted `-15%` vendor stock NEVER sells back for profit at any `vendor_price_multiplier` (`0.25x..5.0x`) or to `MARKET-1` NPC travelers.
- Spaceport Landing Zone vendors and all 12 immutable HQ vendors retain canonical neutral pricing (`tariff = 0%`) regardless of outer-zone flips.
- Flipping ownership mid-mission updates new offers cleanly without corrupting players' already-accepted in-progress `QUEST-1` stage graphs.

## Validation

- Property sweep test verifying zero buy->sell arbitrage with `-15%` faction discounts across `0.25x..5.0x` presets (`tests/test_conquest.py`).
- Live hidden-engine 1080p capture of Comlink Galaxy War Map `ModMenuScreen` and swapped occupying patrols in a contested hunting zone.

---
id: SHIP-2
title: Capital Flagship Orbital Staging, Ebon Hawk Shuttle Docking, Crew Roster & Homestead Deck Upgrades
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, strongholds, economy, crafting, world
source_ref: kotor_player2/{mmo_ship_fleet.py,sandbox.py,sandbox_server.py,mmo_transit.py,mmo_crafting.py,mmo_economy.py,mmo_comlink.py,mmo_chat_commands.py}, tests/test_ship_fleet_and_crew.py
commits: pending-push
validation: tools/crafting_balance_audit.py (FINDINGS: []) + pytest (59 passed: tests/test_ship_hulls.py + tests/test_ship_fleet_and_crew.py + tests/test_all_39_zones_integrity.py + tests/test_diegetic.py + tests/test_mmo_economy_and_comlink.py + tests/test_sandbox_server.py + tests/test_mmo_crafting.py + tests/test_spec_sheets.py) + live 2-client headless OpenGL ship_leviathan_cmd (lev_m40ab) verification (validation/2026-12-10-ship2-flagship-staging-crew-verification.json)
---

# [SHIP-2] Capital Flagship Orbital Staging, Ebon Hawk Shuttle Docking, Crew Roster & Homestead Deck Upgrades

## Problem

Players unlocked alternative hulls in `SHIP-1`, but cannot yet stage large Republic/Sith flagships over specific planets, fly between their personal **Ebon Hawk** tender and an orbiting capital ship, or invest earned in-game credits into hiring shipboard crew (`Captain`, `Chief Engineer`, `Shipboard Armorer`, `Medical Officer`, `Quartermaster`) and upgrading homestead deck systems (`Medbay`, `Engineering Bay`, `Crafting Forge`, `Cargo Vault`, `Tactical Holodeck`, `Trophy Hall`). Meanwhile, adding passive AFK credit generation or unvalidated corridor furniture spawns would break server economy and clip KotOR walkmeshes.

## Scope & Target Functions

- `kotor_player2/sandbox.py`: expand `SHIP_HULLS` / `EXTRA_SHIP_ZONES` with verified large capital interiors `ship_leviathan_cmd` (`lev_m40ab`), `ship_harbinger` (`151har`), and `ship_peragus_station` (`101per`), keeping `len(SANDBOX_ZONES) == 43` untouched.
- `kotor_player2/mmo_ship_fleet.py`: implement orbital staging (`stage_ship`, `staged_orbit_for`, `effective_jump_cost`), Ebon Hawk tender <-> capital flagship shuttling (`shuttle_to_ship`), hired crew/captain lifecycle (`hire_or_promote_crew`, `fire_crew`, `deposit_fuel_escrow`, `process_crew_payroll`), Quartermaster timed salvage missions (`start_salvage_mission`, `claim_salvage_missions`), Chief Engineer automated orbital `CRAFT-7` harvester refueling (`try_orbital_refuel_harvester`), Shipboard Armorer + Crafting Forge subcomponent quality bonus (`shipboard_crafting_quality_bonus`), and 6 Homestead Deck Upgrade Bays (`upgrade_deck_bay`, `ship_vault_slot_bonus`).
- `kotor_player2/{sandbox_server.py,mmo_transit.py,mmo_crafting.py,mmo_economy.py,mmo_comlink.py,mmo_chat_commands.py}`: persist new player fleet state, enforce orbital boarding/shuttle rules, expand Galactic Vault capacity cleanly (`max_bank_slots_for`), paginate `open_ship_hangar_menu` across 7 hulls + Fleet Ops Comlink submenus, and extend `!ship` / Docking / Ramp hooks.

## Design & Contracts

- **Net-Sink Fleet Economy (Anti-Garrison Safeguard):** Orbital jumps cost `500 cr` (reduced up to `-50%` by active Captain Rank `1..3`) with cooldown; crew draw upkeep strictly from player-funded `ship_fuel_escrow` (pausing cleanly with `0` bonus if escrow runs empty); Quartermaster expeditions burn `350 cr` upfront (`-15%..-35%` by `engineering_bay` tier) to retrieve `0 cr` NPC-sell raw 4-axis planetary materials matching the flagship's orbited world — zero passive credit printing across `0.25x..5.0x` vendor multipliers.
- **Backward-Compatible Phased Boarding:** Unstaged hulls behave cleanly like `SHIP-1` (docked at current port); once staged over a planet, spaceport boarding requires orbiting that planet or holding an active Captain Rank `>= 1` shuttle, while shuttling from the Ebon Hawk (`ebo_m12aa`) always docks directly to the player's staged capital ship.

## Acceptance Criteria

- Players can unlock, stage at a planet (`!ship stage <hull> <planet>` or Comlink), and shuttle between `ebo_m12aa` and capital flagships (`ship_corvette`, `ship_sith_cruiser`, `ship_leviathan_cmd`, `ship_harbinger`, `ship_peragus_station`).
- Players can fund Fuel & Payroll Escrow, hire/promote all 5 crew roles (`Rank 1..3`), auto-refuel orbited `CRAFT-7` harvesters via Engineer, craft higher-quality subcomponents aboard ship via Armorer + Forge upgrade, expand Galactic Vault slots via `cargo_vault`, and dispatch/claim Quartermaster planetary material expeditions.
- Disembarking down a staged capital ship's ramp lands at the ship's staged orbit planet.

## Negative & Edge-Case Checks

- Staging `Ebon Hawk` (personal shuttle), unowned hulls, cross-epoch K2 hulls on K1 servers, or invalid destination zones is refused without debiting credits or mutating state.
- Unpaid crew (`paused=True` when `ship_fuel_escrow < upkeep`) provide `0` bonus and cannot run orbital harvester refueling or salvage missions until funded.
- Boarding a capital ship staged over a different planet from a ground spaceport without a hired Captain is refused cleanly with directions to board Ebon Hawk or hire a Captain.
- Medbay discounts and Quartermaster expeditions never yield net-positive vendor credits across `0.25x..5.0x`.

## Validation

- Verified via `tools/crafting_balance_audit.py` (`FINDINGS: []`) and `pytest tests/test_ship_hulls.py tests/test_ship_fleet_and_crew.py tests/test_all_39_zones_integrity.py tests/test_diegetic.py tests/test_mmo_economy_and_comlink.py tests/test_sandbox_server.py tests/test_mmo_crafting.py tests/test_spec_sheets.py -q` (**59 passed, 0 failed** in `34.56s`), covering 3 capital hulls (`ship_leviathan_cmd`, `ship_harbinger`, `ship_peragus_station`), orbital staging credits/cooldown/Captain discounts, Ebon Hawk shuttle transfers, crew payroll escrow & unpaid pause, Chief Engineer orbital harvester auto-refuel, Shipboard Armorer + Forge quality boost, `cargo_vault` bank expansion (`40 -> 50..70`), Quartermaster planetary salvage deliveries, `0.25x..5.0x` anti-arbitrage envelopes, and `ModMenu` `_validate_spec` bounds across all Fleet/Hangar pages.
- Verified live on 2 isolated headless OpenGL clients (`CaptainAria` `1280x720` FBO + `SoloVex` `800x600`) in `ship_leviathan_cmd` (`lev_m40ab`, `validation/2026-12-10-ship2-flagship-staging-crew-verification.json`): `CaptainAria` unlocked, staged at `korr_m33aa`, hired `captain` + `armorer`, boarded `ebo_m12aa`, shuttled onto shared `ship_leviathan_cmd` (`phases`: `981422579` vs `431707536`), mutual 3D snapshot invisibility, zero vanilla Leviathan hostiles, all 6 stations (`min_dist = 2.708m >= 1.8m`), `1280x720` frame visually inspected cleanly, solo disembark onto staged `korr_m33aa`, and `orphan_engine_count=0`.

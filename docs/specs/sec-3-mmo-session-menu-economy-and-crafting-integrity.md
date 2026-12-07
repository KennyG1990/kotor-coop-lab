---
id: SEC-3
title: MMO Session, Chat Authentication, Menu Binding, Economy & Crafting Integrity Hardening
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: security, bug, economy, crafting, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox_server.py,mmo_chat_commands.py,mmo_transit.py,sandbox_cluster.py,cluster_store.py,mmo_economy.py,mmo_crafting.py,mmo_vendors.py,mmo_raids.py,story_director.py}, kotor-coop/engine/src/libs/game/{coopchatsession.cpp,coopfree.cpp}
commits: SEC-3 hardening commit on main
validation: C++ Coop tests 303/303 passed; Targeted SEC-3 pytest suites 85/85 passed; Full pytest 2,140 passed, 0 failed; Live multi-shard hidden-engine E2E 4/4 passed; ORPHAN_ENGINE_COUNT=0
---

# [SEC-3] MMO Session, Chat Authentication, Menu Binding, Economy & Crafting Integrity Hardening

## Problem

`[REPRODUCED]` Auditing the Python MMO server runtime revealed critical session, menu, cross-shard state, and economy/crafting integrity vulnerabilities:
1. **Chat Impersonation & Menu Hijack (`mmo_chat_commands.py`, `sandbox_server.py`):** Parsing `coopchat` lines with `partition(':')` lets a client forge admin/victim identity, while `!_menu <idx>` leaves stale `_pending_menus[cid]` closures active after menu dismissal/location change and across disconnects (`clientId` reuse allows executing the prior player's menu actions). Also contains a duplicated dead `!_menu` branch (`mmo_chat_commands.py:1001-1016`).
2. **Swapped Args, Premature Eviction & Broken Ops/Party Relay (`sandbox_server.py:1872`, `mmo_transit.py:728`, `sandbox_cluster.py`, `mmo_raids.py`):** `_provision_new_guests` passes `(ag, aname)` reversed into `_say_private`; `_travel_to_zone` calls `_evict_player` prematurely during async cold-shard boots / NAT waits before redirect executes; `_pump_cluster_chat` passes numeric `cid` for Party/Ops chat; `OpsGroupManager` never reloads `ClusterStore` across shards.
3. **Economy & Crafting Integrity Loopholes (`mmo_economy.py`, `mmo_crafting.py`, `mmo_vendors.py`):**
   - `bank_withdraw` ignores `metadata` on expired-vendor vaulted items, destroying forged gear/schematics/essences into base junk; `bank_deposit` and `TradeManager` strip `craftId` and ignore `bound_to` (laundering BoP items).
   - Self-crafted raid-catalyst recipes leave `bound_to=''` (`mmo_crafting.py:1946`), permitting Bazaar listing.
   - Dismissing crafting (`BTN_BACK`) or hitting 100% progress without credits wedges `CraftingManager.sessions` permanently.
   - `collect_work_order_rewards` grants items/credits before persisting state (`_save_unlocked`), allowing crash double-payout; `craft_consumable` fails to claw back partial item grants before refunding fees/materials.
   - `VendorManager` reads `self.data` outside `mgr.lock` on display paths and misses lowercasing `vid` in `collect_earnings`; `_sandbox_op` lacks `\r`/`\n` neutralization.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_chat_commands.py` & `sandbox_server.py`: structured `poll_events` chat attribution, nonce/TTL/player/origin-bound `_pending_menus`, `_evict_player` cleanup, swapped MOTD fix (`1872`), `_sandbox_op` newline sanitization
- `kotor-coop/kotor_player2/mmo_transit.py`, `sandbox_cluster.py`, `mmo_raids.py`: remove premature `_evict_player`, `OpsGroupManager` shared `ClusterStore` reload/persistence, Party/Ops cross-shard relay resolution
- `kotor-coop/kotor_player2/mmo_economy.py`, `mmo_crafting.py`, `mmo_vendors.py`: full `metadata` preservation / BoP rejection in bank & trade, catalyst BoP enforcement, crafting session unlock on cancel/fail, save-before-grant work orders, partial-grant clawback, lock-safe `VendorManager` reads + lowercase `vid`

## Design & Contracts

- Attribute chat and menu interactions strictly from authenticated C++ `clientId` / `player` records with per-menu `(cid, player, nonce, ttl, origin_pos)` validation; never mutate disconnected or moved-away targets.
- Preserve forged `craftId` metadata end-to-end across Bazaar expiry -> Vault -> `bank_withdraw` while strictly rejecting `bound_to` transfers via bank/trade/Bazaar and committing SQLite state before issuing item/credit payouts.

## Acceptance Criteria

- Spoofed `:` names, stale/cross-player `!_menu` replay, MOTD argument swap, premature cold-boot eviction, forged Vault item destruction, BoP laundering, crafting session wedge, work-order double payout, and partial-grant duplication all fail closed or operate cleanly under unit + concurrent stress tests.

## Negative & Edge-Case Checks

- Player B triggering `!_menu` with reused `cid`, depositing `bound_to` / forged items to launder stats, aborting crafting via `BTN_BACK` or zero credits, or transferring during async cold shard boot leaves all state consistent with zero leaks or item loss.

## Validation

- Targeted unit tests across `tests/test_mmo_economy*.py`, `tests/test_mmo_crafting.py`, `tests/test_mmo_vendors.py`, `tests/test_sandbox_server.py`, and `tests/test_mmo_adversarial_stress.py`, plus full pytest + live multi-shard E2E.

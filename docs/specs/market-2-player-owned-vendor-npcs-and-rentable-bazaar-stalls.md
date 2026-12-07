---
id: MARKET-2
title: Player-Owned Vendor NPCs (Stronghold Shop Hooks & Rentable City Bazaar Stalls)
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, economy, strongholds, social
source_ref: kotor-coop/kotor_player2/{mmo_vendors.py,sandbox.py,sandbox_cluster.py,sandbox_server.py,mmo_comlink.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-market-1-2-vendor-trade-and-bazaar-stalls.json
---

# [MARKET-2] Player-Owned Vendor NPCs (Stronghold Shop Hooks & Rentable City Bazaar Stalls)

## Problem

Players want to buy and operate their own persistent Vendor NPCs (`"buy a vendor NPC and give it items for people to purchase"`), managing inventory, custom prices, and sales ledgers while talking to their vendor to collect earnings. However, allowing unbounded personal NPC spawning anywhere in KotOR's narrow 2003 city corridors would trigger walkmesh body-blocking traffic jams, entity clutter, and permanent prime-spot squatting by inactive accounts.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: extend `VendorConsignmentManager` (`<server_dir>/vendors.json` under `SandboxClusterCoordinator.players_lock` `threading.RLock()`) with `PlayerVendorStore` exposing `buy_vendor_deed()`, `deploy_vendor()`, `rent_bazaar_stall()`, `stock_vendor_item()`, `withdraw_vendor_item()`, `get_vendor_ledger()`, `collect_vendor_earnings()`, and `reap_expired_stalls()`.
- `kotor-coop/kotor_player2/sandbox.py` & `sandbox_server.py`: define curated walkmesh-verified **City Bazaar Stall Pads** (`6..8` pads per hub plaza across `tar_m02aa`, `manm26aa`, `tat_m17aa`, `korr_m33aa`, `301nar`, `201tel`), spawn deployed player vendors via `cooplegend` / `hub_legends` (`RACE-1`/`RACE-2` playable species or protocol/merchant droid templates with custom shop name and greeting bark), and wire per-client `send_remote_menu` (`ModMenuScreen`) plus a read-only city **Bazaar Directory Kiosk**.

## Design & Contracts

- **Two Anti-Clutter Deployment Tiers (Zero Corridor Spam):**
  1. *Phased Stronghold & Ship Shop Hooks (`HOUSE-1` / `SHIP-1`):* Any player who purchases a Vendor Deed (`cap <= 2` deeds per character) may deploy it on a dedicated Shop Hook inside their phased apartment (`phaseId >= 2_000_000`) or unlocked starship (`phaseId >= 1_000_000`) with zero public corridor clutter, optionally enabling `!house public-shop on` so shoppers can visit the storefront phase and buy directly.
  2. *Finite Rentable City Bazaar Stalls:* Each major hub plaza provides `6..8` pre-verified walkmesh stall pads leased with recurring weekly credit upkeep (e.g., `500 cr / 7 days`, `max 1` public stall per account). If upkeep lapses past a `48h` grace window, `reap_expired_stalls()` cleanly despawns the stall NPC, frees the pad for active merchants, and transfers unsold stock plus uncollected proceeds safely into the owner's persistent ledger and Vault claim box (zero lost items, zero dead-account squatting).
- **Unified Stock, Owner Ledger, NPC Buyers & In-Person Collection:** Reuses `MARKET-1`'s exact ledger schema, `5%` commission sink, debit-before-grant `players_lock` (`RLock`) atomicity, and **Anti-Arbitrage NPC Buyer Rules** (player-first exclusive window, `max_npc_bid < live_buy_price` scaled with `vendor_price_multiplier`, and a **shared per-player daily NPC buyout cap** across both vanilla consignment shelves and personal vendor NPCs so owners cannot multiply NPC payouts by stacking multiple vendors).
- **In-World Discovery Kiosk (Physical Shopping Preserved):** A read-only **Bazaar Directory Kiosk** in each city hub lists active Bazaar Stall pads and open `public-shop` Stronghold storefronts by category/item, while purchases still require walking up to and talking to that Vendor NPC in person (`ModMenuScreen`, never `--dedicated` `talkopen` broadcast).

## Acceptance Criteria

- Player buys a Vendor Deed, picks a merchant appearance (`RACE-1`/`RACE-2` species or protocol droid) and shop title, deploys it on a `HOUSE-1` Shop Hook or an open City Bazaar Stall pad, stocks items at chosen prices, and views every stocked and sold entry in its ledger.
- Visiting players click/talk to the Vendor NPC to browse and buy via per-client `ModMenuScreen`, while simulated NPC visitors purchase fairly priced stock after the player-first window within shared anti-arbitrage caps; the owner talks to their vendor to inspect sales (`sold_player` / `sold_npc`) and collect accrued earnings atomically.
- Letting a City Bazaar Stall lease expire past its grace window despawns the public NPC cleanly, frees the pad for another merchant, and preserves 100% of unsold stock and accrued credits for the owner.

## Negative & Edge-Case Checks

- Deploying a Vendor NPC outside verified `HOUSE-1`/`SHIP-1` Shop Hooks or unleased/occupied Bazaar Stall pads is rejected cleanly.
- Stacking multiple vendors (vanilla consignment shelf + stronghold vendor + city bazaar stall) enforces one shared per-player daily NPC buyout quota so NPC demand cannot be farmed.
- Non-owners cannot alter prices, withdraw stock, or collect earnings on another player's vendor; concurrent pad-rental races award the pad to strictly `1` tenant.

## Validation

- Verified via `tests/test_mmo_vendors.py` (deed caps, 10-thread Bazaar Pad #1 race, `interact_register` role `pv_v0001`, shared daily NPC quota across consignment + Stronghold + Bazaar stalls, grace-period expiry reap restoring 100% of unsold stock & credits to `players.json` Vault, and `ModMenuModel` bounds).
- Verified live on 2 real `engine.exe` clients (`tools/mmo_vendor_live_probe.py`, `9/9 passed`, `ORPHAN_ENGINE_COUNT=0`): verified K1+K2 `.utc` NPC spawn via `coopsandbox spawn` visible on both clients, interactive `ModMenuScreen` shopper purchase (`market2-bazaar-vendor-npc.png`), anti-arbitrage NPC buyout filtering, and live despawn + Vault preservation on stall expiry (`validation/2026-12-06-market-1-2-vendor-trade-and-bazaar-stalls.json`).

---
id: HOUSE-1
title: Phased Stronghold Apartments With Snap-Grid Facility & Trophy Hooks
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, strongholds, social
source_ref: kotor-coop/kotor_player2/{sandbox.py,sandbox_server.py,mmo_comlink.py}, kotor-coop/tools/mmo_instanced_ebon_hawk_harness.py
commits: pending
validation: pending (Todo spec sheet; implementation not started)
---

# [HOUSE-1] Phased Stronghold Apartments With Snap-Grid Facility & Trophy Hooks

## Problem

Endgame wealth, `RAID-2` Boss Trophies, and guild hangouts lack a persistent spatial anchor players own on planets (`"own different apartments and build your own house"`), while unphased open placement in public zones would clutter corridors across shared servers.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox.py`: register verified safehouse/apartment interior modules (`tar_m02af` Taris Upper Apartments, Manaan/Nar Shaddaa/Dxun safehouses) as purchaseable stronghold deeds mapped onto dedicated phase instances (`phaseId = ownerStrongholdId >= 2_000_000`).
- `kotor-coop/kotor_player2/sandbox_server.py` & `mmo_comlink.py`: add `!house buy/visit/invite/kick/place/remove` + Comlink Stronghold UI persisting per-owner/per-guild hook layouts in `<server_dir>/strongholds.json` (guarded by `players_lock`), spawning interactive verified retail `.utp` placeables (`placeables.2da` IDs) at curated walkmesh-safe snap hooks.

## Design & Contracts

- **Bounded Snap-Hook Architecture (Safe From Arbitrary Mesh Clipping):** Each apartment exposes `8..16` pre-verified walkmesh coordinates (`hooks`) categorized into *Utility* (Upgrade Workbench -> opens `BenchView`, Chemical Lab, Kolto Bacta Tank heal station, Galactic Vault terminal), *Social* (Pazaak Table, Cantina Holoprojector, Personal Vendor NPC Shop Hook per `MARKET-2`, Companion Idle Spots), and *Prestige* (`RAID-2` Boss Trophy Pedestals, Armor Mannequins).
- Placing or removing a hook mutates only the owner's `phaseId` and checks ownership of the unlocked item/trophy token in `players.json` (`players_lock`), preventing free item duplication.
- Access control defaults to `private`, with toggles for `party`, `guild` (`<TAG>`), and read-only `public-shop` storefront keys so guildmates can craft, buff, and rally inside one shared stronghold instance while shoppers can browse deployed `MARKET-2` vendor NPCs without hook-edit rights.

## Acceptance Criteria

- Players can buy a Taris/Manaan/Nar Shaddaa/Dxun apartment deed, furnish its snap hooks with functional facilities (`Workbench`, `Lab`, `Kolto Tank`, `Pazaak`) and earned `RAID-2` trophies, and persist layouts cleanly across server restarts.
- Two owners visiting their respective apartments on the same shard stay isolated in separate `phaseId` instances while invited party/guild visitors see the exact same placed props and interactive stations.
- Functional placed stations open working `BenchView` / heal / vault interactions.

## Negative & Edge-Case Checks

- Guests without key/party/guild permission are refused `!house visit <owner>` cleanly; removing a placed facility does not consume or lose unique `RAID-2` trophies.
- Attempting to place an unverified `.utp` ID, place outside bounded room hook indices, or spam rapid spawn/despawn cycles is blocked server-side (`<= 16` props per phase).

## Validation

- Pending unit tests in `tests/test_stronghold_apartments.py` covering hook bounds, permission revocation, trophy consumption/restore safety, and JSON persistence + hidden multi-client phase isolation probe.

---
id: MMO-BUG-1
title: Fix Galactic Comlink Shop Pagination, Sell Page Clamp & Kolto Cost Label
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: bug, ux, mmo-economy, spec-sheet, repo:kotor-coop-lab
source_ref: MMO server/client live bug hunt
commits: kotor-coop@self-directed-build
validation: validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json
---

# [MMO-BUG-1] Fix Galactic Comlink Shop Pagination, Sell Page Clamp & Kolto Cost Label

## Problem

Three bugs existed inside the Galactic Comlink `ModMenuScreen` navigator (`kotor_player2/mmo_comlink.py`):
1. `open_character_menu` labeled Row 3 `'3. Full Kolto Medbay Refill (Free)'` even though clicking it calls `daemon._buy_kolto_crystal(p, g)` and charges `200 cr`.
2. `open_shop_tier_menu` truncated every 5-item vendor tier to `items[:4]` with zero pagination, making item #5 (`belt1`, `gloves1`, `shieldband`, `wararmor`, `battleplate`) unreachable through Comlink in all 5 K1 and K2 tiers.
3. `open_sell_menu` did not clamp `page` when the last item on page `N > 0` was sold, dropping the player onto an empty screen claiming `"No unequipped items in backpack to sell."`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_comlink.py`:
  - `open_shop_tier_menu(daemon, cid, pname, guest_entry, tier, page=0)`
  - `open_sell_menu(daemon, cid, pname, guest_entry, page=0)`
  - `open_character_menu(daemon, cid, pname, guest_entry)`

## Design & Contracts

- Add `page: int = 0` to `open_shop_tier_menu`: render 4 items per page (`items = all_items[pg*4 : pg*4+4]`) plus Row 5 `'5. More Items (2/2) >'` when more items follow, preserving `len(rows) <= 5` and staying on the active page after purchase.
- Clamp `page` in `open_sell_menu` to `[0, (len(backpack) - 1) // 4]` whenever `backpack` is non-empty.
- Rename `open_character_menu` Row 3 to `'3. Kolto Supply Crate (200 cr)'`.

## Acceptance Criteria

- Every item across all 5 K1 & K2 tiers is purchasable in Galactic Comlink within `ModMenuModel::parse` 5-row limits.
- Selling the sole item on page 2 returns cleanly to page 1.
- Kolto crate menu item displays exact `200 cr` cost.

## Negative & Edge-Case Checks

- Out-of-bounds `page=99` or negative `page=-1` clamps safely in both `open_shop_tier_menu` and `open_sell_menu`.

## Validation

- Verified by `tests/test_mmo_bugfixes.py::test_mmo_bug_1_comlink_pagination_sell_clamp_and_kolto_label`, `tests/test_mmo_economy_and_comlink.py`, and live hidden-engine check.

---
id: HOTBAR-1
title: Dedicated Form Cycling Hotkeys (F2/F3) & Quick-Pin Radial Wheel for Stims, Medpacs, Shields & Grenades
repo: kotor-unscripted
milestone: v0.9.0-ux-combat
status: Done
labels: enhancement, ui, hotkeys, combat, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{d20/forms.h,keymap.h,quickwheel.h,gui/hud.h},src/libs/game/{d20/forms.cpp,keymap.cpp,quickwheel.cpp,game.cpp,gamekeys.cpp,coopgame.cpp,gui/{actionbar.cpp,hud.cpp,hudcoop.cpp}}}
commits: Wave 3 (`HOTBAR-1` + `REVIVE-1`) implemented and verified
validation: Full GTest suite (4204 passed, 13 pre-existing skips, 0 failed; Wave3Hotbar.* + NetProtocol/NetCoverage green), 34 Python tests green, and live 2-client 1280x720 OpenGL verification + wave3-hotbar-quick-wheel.png visual audit passed.
---

# [HOTBAR-1] Dedicated Form Cycling Hotkeys (F2/F3) & Quick-Pin Radial Wheel for Stims, Medpacs, Shields & Grenades

> **Superseded in part (2026-12-10):** the F2/F3 form hotkeys and their HUD label are retired; forms are chosen from action-bar slot 0 again (FORMS-2, done 2026-12-10). In addition, the quick wheel's look is being redesigned (HOTBAR-2). The quick wheel's behaviour stays.

## Problem

`ActionBar::update` (`actionbar.cpp:232-252`) packs all personal Force powers AND all 11 Lightsaber/Force forms into a single cycling slot (`slot 0`), forcing slow scrolling mid-fight in unpaused co-op, while consumables (medpacs, stims, shields, grenades) require hunting tiny inventory stacks instead of pinned quick-wheel access.

## Scope & Target Functions

- `engine/src/libs/game/gui/actionbar.cpp` & `hud.cpp`: separate known Forms from personal Force powers or provide instant `F2`/`F3` cycling with non-intrusive HUD form pill readout
- `engine/src/libs/game/gamekeys.cpp` & `hud.cpp`: hold-key Quick-Pin Radial Wheel (`Up to 8 pinned slots`, mouse/arrow selection, release-to-use) persisted per character

## Design & Contracts

- Pressing `F2` / `F3` (rebindable) cycles known Lightsaber & Force forms immediately (`0` cast time) with live visual aura & `*` indicator sync.
- Holding the Quick-Wheel key renders a clean vector radial overlay over the active HUD without stealing movement or stalling network ticks.

## Acceptance Criteria

- Players can cycle saber/Force forms via `F2`/`F3` in 1 keypress and trigger pinned stims/medpacs/shields/grenades via the Quick-Pin wheel while moving in combat.

## Negative & Edge-Case Checks

- Consuming the last stack of a pinned item gracefully greys out or unpins the slot with zero null-pointer dereference.
- Radial wheel suppresses safely inside conversations, loading screens, main menu, and `--nullrhi` dedicated servers.

## Validation

- Pending Wave 3 C++ GTests + live OpenGL HUD radial-wheel screenshot audit via `read_file`.

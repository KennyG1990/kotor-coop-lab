---
id: MMO-BUG-6
title: Enforce UTF-8 Byte-Length Clamping & Validation in Python ModMenu Builders
repo: kotor-coop-lab
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, ux, comlink, spec-sheet, repo:kotor-coop-lab
source_ref: kotor-coop-player2/src/libs/game/modmenu.cpp:15-39,72 & kotor-coop/kotor_player2/settings_page.py, sandbox_server.py, mmo_comlink.py
commits: Pending kotor-coop commit (verified locally)
validation: validation/2026-12-06-mp1-pause-removed-and-sp-options-purged.json
---

# [MMO-BUG-6] Enforce UTF-8 Byte-Length Clamping & Validation in Python ModMenu Builders

## Problem

`[REPRODUCED]` C++ `ModMenuModel::parse` (`src/libs/game/modmenu.cpp:15-39,72`) validates `button <= 24`, `title <= 40`, `back <= 16`, `text <= 2000`, and `row <= 64` using `std::string::size()` (UTF-8 **byte** length). However, `kotor_player2/mmo_comlink.py:24` (`'COMLINK // ' + daemon.zone.label` sliced with `[:40]`), `sandbox_server.py:1036-1044`, and `settings_page._validate_spec` measured Python Unicode `len(...)` characters. In zones whose label contains a 3-byte UTF-8 em-dash `—` (such as `Dantooine — Jedi Enclave Landing Pad`), a 40-character title encodes to 42 UTF-8 bytes and triggers `modmenu: "title" is longer than 40`, silently blocking `!menu`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/settings_page.py`: `_clip_utf8`, `_wrap_desc`, `_validate_spec`, `page`
- `kotor-coop/kotor_player2/sandbox_server.py`: `SandboxServerDaemon.send_remote_menu`
- `kotor-coop/kotor_player2/mmo_comlink.py`: `open_main_comlink`
- `kotor-coop/tests/test_mod_settings.py`: multibyte UTF-8 validation & clipping regression tests

## Design & Contracts

- Add `settings_page._clip_utf8(value, max_bytes)` to slice UTF-8 bytes cleanly (`errors='ignore'`) without splitting multibyte codepoints.
- Update `settings_page._validate_spec(spec)` so all 5 length checks verify `len(val.encode('utf-8'))` against C++ `ModMenuModel::parse` limits (`button <= 24`, `title <= 40`, `back <= 16`, `text <= 2000`, `1 <= row_bytes <= 64`).
- Clamp every `button`, `title`, `back`, `text`, and `rows` entry via `_clip_utf8` inside `SandboxServerDaemon.send_remote_menu` and `mmo_comlink.open_main_comlink` (`'—'` -> `'-'`, clamped to `<= 40` UTF-8 bytes).

## Acceptance Criteria

- `!menu` (`open_main_comlink`) opens `ModMenuScreen` cleanly in `danm13` (`Dantooine — Jedi Enclave Landing Pad`) and across all zones containing em-dashes or non-ASCII characters.
- `settings_page._validate_spec` catches multibyte UTF-8 byte overflows locally before base64 serialization.

## Negative & Edge-Case Checks

- `_validate_spec` raises `AssertionError` on a 40-character string whose UTF-8 byte length exceeds `40` (e.g., 38 ASCII chars + `\u2014` em-dash = 41 UTF-8 bytes).
- `_clip_utf8` truncating right in the middle of a 3-byte UTF-8 codepoint produces valid UTF-8 whose byte length never exceeds `max_bytes`.
- Clamping an all-whitespace/truncation-empty label falls back cleanly to non-empty defaults inside `send_remote_menu`.

## Validation

- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_mod_settings.py tests/test_mmo_economy_and_comlink.py -q`
- Live hidden-engine `danm13` `!menu` verification + `1920x1080` PNG visual inspection (`mp1-comlink-intact.png`).

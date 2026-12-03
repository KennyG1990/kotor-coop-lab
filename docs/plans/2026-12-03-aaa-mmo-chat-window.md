# AAA HoloCom MMO Chat Window & Multi-Channel Architecture

## Summary
Implemented a full-featured AAA MMO HoloCom chat box in `kotor-coop-player2` (C++ engine) paired with cross-shard cluster routing in `kotor-coop` (Python). Players can type interactively in-game, filter across six channels, scroll and recall command/message history, and minimize/hide the window to a tiny unread-badged restore pill while preserving binary network compatibility (`net::ChatChannel` and `net::kMaxChatBytes=200`).

## Six MMO Channels & Routing Rules
1. **Global (`[#G] `)** — Broadcast across every active shard in the cluster (`SandboxClusterCoordinator._relay_cross_shard_chat`), ignoring module boundaries, instances, and proximity.
2. **Planet (`[#P] `)** — Broadcast across all non-instanced shards sharing the same `planet` (`SandboxZoneSpec.planet`, e.g., `tar_m02aa <-> tar_m03aa`), isolated from other planets (`danm13`) and private `ebo_m12aa` ship phases.
3. **Local (`[#L] `)** — Same shard + same instance phase (`client.phaseId`) + spatial proximity `<= 35.0m` (`kLocalChatRangeMeters = 35.0f`).
4. **Party (`net::ChatChannel::Team`)** — Routed across all shards exclusively to members sharing the same `party_id` (`reputes.customPartyOf` / `party_id`), targeted per client ID via `coopsandbox chat_inject party ... <client_id>`.
5. **Combat (`[#C] `)** — Live engine D20 combat log streamed from `AttackBuffer::executeAttack` (hit/miss/crit/deflect/parry, natural d20, total vs defense, resolved difficulty-scaled damage) and `combatfeedback.cpp` (healing and immunity events) via `CoopSession::hostSendCombatLog`, plus `sandbox_server._say_combat` and combat banner auto-classification (`[WARD SHATTERED]`, `[FORCE COMBO]`, `[PVP`). Delivered to nearby players (`<= 35m`) and same-party members in the matching phase.
6. **Server (`[#S] ` / host broadcasts)** — Shard and cluster announcements (`[SERVER]`, `[TRAVEL]`, `[PARTY]`, loot, raids, resets).

## Wire Protocol Compatibility
- `net::ChatChannel` enum bounds (`0=All`, `1=Team`) and `net::kMaxChatBytes` (`200`) remain unchanged so all `test/net/chatmessages.cpp` assertions stay green.
- Printable ASCII wire tags (`[#G] `, `[#P] `, `[#L] `, `[#C] `, `[#S] `) are stripped cleanly by `unpackMmoWireTag()` on `CoopSession::chatReceived()`, populating `ChatLine::mmoChannel` while storing clean `ChatLine::text`.
- Sandbox `!commands` (`!party`, `!duel`, `!roll`, etc.) remain untagged so `coopchat` polling continues to parse player commands verbatim, routed without proximity cutoff to the host & sender.

## HoloCom Chat Box UI & Controls (`hudchat.cpp`, `coopchatui.cpp`, `gamekeys.cpp`)
- **Typing & Editing**: `Enter` (auto-unhides if hidden), `/` quick slash-open, `Left`/`Right`/`Home`/`End`/`Backspace`/`Delete` UTF-8 cursor editing, `Up`/`Down` 20-entry send history, `PageUp`/`PageDown` + mouse-wheel feed scrolling (consumed before 3D camera zoom), `Tab`/`Shift+Tab` + clickable `[Channel v]` outgoing channel selector (`Planet <-> Local <-> Global <-> Party`), plus `/g`, `/pl`, `/l`, `/p`, `/clear`, `/hide`, and `Ctrl+H`.
- **Interactive Chrome & Channel Filtering**: 6 header channel filter pills (`Global`, `Planet`, `Local`, `Party`, `Combat`, `Server`), `[All]` reset button, `[Pin]` toggle, `[—]` hide button, `[v New]` jump-to-bottom pill + scrollbar when scrolled, obsidian-cyan HoloCom glass styling positioned dynamically above K1 HUD portraits (`chatOverlayBottom()`), and idle chrome auto-fade.
- **Disappear / Minimal Mode**: Clicking `[—]`, typing `/hide`, or pressing `Ctrl+H` hides the full chat box down to a single translucent `[HoloChat ^]` / `[HoloChat (N) ^]` unread-counter pill at bottom-left (`UserSettings` persistence via `chat.mask`, `chat.hidden`, `chat.pinned`, `chat.send_channel`).

## Task Record & Verification (Full Lane)
- **Baseline**: `kotor-coop` `d752591`, `kotor-coop-player2` `7e6f6ca`; isolated runtime harnesses and pre-existing user changes preserved.
- **Reconcile & Design**: Reused existing `HUD::renderCoopChat()`, `CoopChatInput`, `ChatLog`, `UserSettings::get`/`set`, `AttackBuffer::executeAttack`, `combatfeedback.cpp`, `coopsandbox`, and `SandboxClusterCoordinator`.
- **Checks**:
  - C++ CMake Release build (`engine.exe` + `tests.exe`): Exit `0`; staged `engine.exe` + `shaderpack.erf` verified with `preflight.check_engine_integrity` (`pass`, SHA-256 `59365e427d9fb73b29b2a89b4a11b4a941ecaf365707f0ec627b061fddda0eaa`).
  - C++ GTests (`tests.exe --gtest_filter="*NetChat*:*CoopChat*:*K2Prestige*:*K1HUD*:*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*Chat*:*StepF*:*Tactical*:*Shader*:*Graphics*:*BlasterDeflection*"`): `453/453` passed across `82` suites (including `CoopMmoChatModel`, `CoopMmoChatLog`, and `CoopMmoChatInput`).
  - Python PyTest suites (`test_factions.py`, `test_sandbox.py`, `test_sandbox_server.py`, `test_custom_character_and_flashpoint.py`, `test_launcher_server.py`, `test_mod_settings.py`): `52/52` passed (including `test_multishard_global_planet_local_party_combat_and_server_chat`).
  - Live `1920x1080` 3-shard `engine.exe` harness (`tools/mmo_aaa_chat_harness.py`): `15/15` passed (`chat_input_box_open_and_text`, `chat_default_channel_saved`, `local_within_35m_delivered`, `local_beyond_35m_isolated_negative`, `party_chat_delivered_and_isolated`, `live_combat_d20_log`, `server_channel_broadcast`, `global_cross_planet_relay`, `planet_same_planet_only_isolated_from_dantooine`, `channel_filter_toggles_hide_excluded`, `chat_hidden_counts_unread_messages`, `chat_restore_clears_unread`, + 3 x 1080p PNG captures visually inspected).
  - Clean state verified: `0` running `engine.exe` processes, `0` files in `test-install/Override`.
- **AAR**:
  - *Sustain*: Wire-prefix `[#X] ` tag design preserved `net::ChatChannel` compatibility with zero protocol breakage; unit tests (`CoopMmoChatInput`) immediately exposed a 2-character slash prefix edge case (`_text.size() < 2` for `/g`, `/l`, `/p`), fixed and re-verified before live harness execution.
  - *Improve Approach*: Always check helper class API headers (`UserSettings::get`/`set`, `ProfileStore` class validation `'scout'|'soldier'|'scoundrel'`) and return shapes (`mmo_h._capture_png` dict) before writing harnesses or persistence bindings.
  - *Improve Tools*: Added `coopchatsay`, `coopchatui`, and `coopsandbox chat_poll` / `chat_inject` for fast deterministic inspection and automation of HoloCom chat states.
  - *Highest-Risk Evidenced Weakness*: None open (`No evidenced risk delta`); mouse drag/resize was kept out of scope cleanly with deterministic fixed-corner anchoring above `chatOverlayBottom()`.

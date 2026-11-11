# Status at 2026-11-11

**PARTIAL: local two-player Free Mode works; separate-PC internet play and a full campaign are unverified.**

The agreed setup is two players on separate PCs, owner hosting, friend using an independent character. The selected candidate is [McChaffeeFAF/kotor-coop v0.5.2](https://github.com/McChaffeeFAF/kotor-coop/releases/tag/v0.5.2), a reone replacement engine. Protocol 15; observed build `reone-coop/p15/12612a2c89d82e82`.

## Evidence

| Result | Test | Observed scope |
|---|---|---|
| VERIFIED, 22 passed / 0 failed | Story Mode smoke | Two real clients on localhost; companion control, movement, shared credits and pause |
| VERIFIED, 32 passed / 0 failed | Free Mode smoke | Two real clients on localhost; separate guest character and credits, movement agreement, pause, character file and rendered captures |
| VERIFIED, 32 passed / 0 failed | Prepared-host connection simulation | Two real clients on one PC through that PC's LAN address, exact prepared host on UDP 27015, admission, own character, movement, bidirectional chat and guest-process restart/rejoin |
| VERIFIED within the captured session | Visible simulated guest | Host-rendered view showed SimulatedFriend; persistent hidden real client moved through the network path while the user controlled the visible host |
| VERIFIED configuration | Windows Firewall | One owner-approved enabled inbound Allow rule for the exact prepared host, UDP 27015, Private/Public, active policy status OK |
| BLOCKED at startup | Native beta.8 alternative | Isolated installation passed; copied Steam executable reached `Application load error 5:0000065434` before the plugin ran |

The three check counts are separate bounded runs, not independent measures of overall reliability. Bots used the engine's local control interface and scripted tutorial steps. Guest creation was quick-generated. The visible demo's desktop screenshot approval timed out; its evidence was the game's own rendered capture plus process/window state.

The connection simulation observed 103 replicas, zero unmatched objects and zero violations at the checked point. A restarted guest recovered the same character with the same running host, without recreation or a second approval. This does not establish host restart, host save/load or crash recovery.

The last demo handoff left the visible host and hidden guest running. This is a dated observation, not a claim that those processes remain open. Demo saves are retained in the isolated host runtime. No game process is stopped by documenting or publishing this project.

Sanitized machine-readable results, per-check names and hashes of the corresponding private result files are in [validation/2026-11-11-summary.json](../validation/2026-11-11-summary.json). Full raw evidence and earlier failed iterations remain local.

## Remaining acceptance gaps

- [ ] **COOP-001:** A real second PC connects through an internet route, receives host approval and observes movement on both computers.
- [ ] **COOP-002:** Verify matching engine version and compatible game data; complete the ordinary guest character creator.
- [ ] **COOP-003:** Observe both players through combat, later area transitions and extended play.
- [ ] **COOP-004:** Verify host save/load and both players' recovery after restarting the host.
- [ ] **COOP-005:** Complete a natural co-op campaign before claiming campaign support is proven here.

The same acceptance IDs are recorded in the [private Notion project home](https://app.notion.com/p/4154618ed15b81eaae44c7dc702d8520?pvs=204).

Windows Firewall configuration is verified; external delivery is not. A read-only UPnP query returned no UDP 27015 entry, which does not rule out a manual forward. Router forwarding, WAN reachability and CGNAT are unknown. No router or tunnel configuration was changed.

## Preservation and provenance

Game data was physically copied and hash-checked: 15,363 files / 3,596,661,059 bytes. Original saves and graphics overrides/ReShade were omitted. This data came from an already modified installation and is not certified pristine vanilla. The original installation and saves were not modified.

The selected Windows ZIP SHA-256 is `0e24548823c9e7c7e43816cc33ac2f0c7ce022339bd7fefa3a5e04fd96715e42`; the tested engine SHA-256 is `0b56b95879d5403404ebc9ddc57d9eded7f295cd44a540fe54f2d0d807cce4ba`.

The native alternative is [ChristopherVR/kotor-coop v0.1.0-beta.8](https://github.com/ChristopherVR/kotor-coop/releases/tag/v0.1.0-beta.8). The project workflow began from [coop-anything's KotOR playbook](https://github.com/cranebeaker/coop-anything/tree/a71be2ca706c5d6e4edc02f957e0081fd2742e43/games/kotor). These are separate upstream projects, not code or releases owned by this lab.

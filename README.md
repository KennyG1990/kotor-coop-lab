# KotOR Co-op Lab

Private integration, launch scripts and validation records for playing KotOR 1 with two players. This repository does not contain the game or either upstream co-op engine.

Project records: [GitHub](https://github.com/KennyG1990/kotor-coop-lab) and [private Notion project home](https://app.notion.com/p/4154618ed15b81eaae44c7dc702d8520?pvs=204). See [the dated status and acceptance gaps](docs/STATUS.md), [preparation instructions](docs/REPRODUCING.md), and [upstream attribution](NOTICE.md). These are paired records; automatic synchronization is not configured.

Target: **two players on separate PCs**, using their own copies of the original game.
Current phase: **Free Mode passed 32 local paired-client checks**. The prepared host uses the replacement engine; two-PC internet reachability remains pending.

## Candidates

| Candidate | What it changes | Current package | Published evidence limits |
|---|---|---|---|
| [ChristopherVR/kotor-coop](https://github.com/ChristopherVR/kotor-coop/releases/tag/v0.1.0-beta.8) | Hooks the original engine; each player has their own character | beta.8, November 3 | Selected scenes and startup tests; complete campaign and independent-PC internet play unverified |
| [McChaffeeFAF/kotor-coop](https://github.com/McChaffeeFAF/kotor-coop/releases/tag/v0.5.2) | Runs game data in reone; Story Mode uses companions, Free Mode supports separate characters | v0.5.2, October 26 | Our current package passed the local Free Mode smoke and connection simulations; outside reachability and full campaign remain unverified |

The ready candidate is **McChaffeeFAF v0.5.2, Free Mode**: you host and your friend creates their own character. The native beta installed correctly, but the copied Steam executable stopped before the plugin ran with `Application load error 5:0000065434`. Its added files were preserved under ignored `local/` and removed from the game-data copy; the copied core root files were verified against the original copy manifest.

Run [Play-KotOR-Coop.cmd](Play-KotOR-Coop.cmd). It uses fresh `play/host/` state and the isolated data copy. See [FRIEND-SETUP.md](FRIEND-SETUP.md) for the exact version and Free Mode join instructions.

## What has been checked

- Both Windows ZIPs match their publisher's SHA-256 and asset size.
- At preparation, the isolated copy contained 15,363 physically copied, hash-verified files (3,596,661,059 bytes), with an empty save directory and no reparse points. Later demo saves stay in the isolated runtime.
- Every archive member was decompressed for hashing and ZIP CRC validation; no archive traversal or symlink members were found. That does not establish software safety or gameplay behavior.
- The locally installed executable matches the shared playbook's documented Steam v1.0.3/build 4143502 baseline.
- The existing installation contains graphics mods and Vortex links. The isolated baseline omits Override/ReShade and original saves. It is derived from existing data and is not asserted to be pristine Steam content.
- The original game and saves have not been changed. Only project scripts, documentation and sanitized validation summaries are versioned here.

Private identities, paths, package text, hashes and the copy manifest are under ignored `local/`. Archives are under ignored `packages/`.

## Checks actually run

- Native beta.8: isolated installation and file-layout checks passed; runtime blocked by the Steam copied-launch error. No native co-op claim.
- reone v0.5.2 Story Mode: 22 checks passed using two real localhost clients.
- reone v0.5.2 **Free Mode: 32 checks passed**, including quick guest character creation, host/guest world binding, guest outside the host's companion party, actual movement and host/replica position agreement, separate credits, guest character file persistence, shared pause/resume, rendered captures and clean exits.
- The bot used the game's console/control port and a scripted new game. It looted and equipped the opening gear and handled tutorial dialogue/party-selection screens. This is automated integration evidence, not an independent human playthrough. The guest was quick-generated through the harness rather than manually through every character-creation screen.
- Earlier failed runs and their diagnostic captures are retained privately. They exposed sandbox launch restrictions and test-driver assumptions about host inspection, movement reachability and tutorial screens. An incorrect zero-based interpretation of the auto-skip reply command was corrected from the tagged source; actual `pickreply` and auto-skip use different numbering.

## Online hosting still pending

The owner-approved Windows Firewall rule is **applied and independently verified** in active policy: **inbound UDP 27015**, limited to the prepared `play/host/engine.exe`, on Private/Public profiles. Windows reports its status as OK. The administrator prompt completed successfully; no protection was disabled. The rule can be removed with `tools/Enable-HostFirewall.ps1 -Remove` from an administrator shell, after authorization.

Router forwarding and tunnels are unchanged. Router forwarding or another authorized route may still be needed; genuinely outside reachability has not been tested. Private before/after evidence is under `local/`.

Combat, later area progression, save/reload and reconnect, stores/minigames, long sessions and a full co-op campaign were not gated by this 32-check smoke test. The character file check does not establish recovery across a crash or rejoin.

## Requested simulated connection — latest check

A second real game client named **SimulatedFriend** connected to the exact prepared host executable on **UDP 27015**, through this PC's LAN IPv4 address. **32 checks passed, 0 failed**. The guest waited for explicit host approval, entered as its own character, moved with matching host/replica positions, exchanged chat in both directions, disconnected, restarted as a new process and rejoined with the same character without another approval. Rendered views were captured and inspected. Both owned test processes exited cleanly.

This closes a bounded **guest-process restart/rejoin** check with the same running host. It does not establish host-crash recovery, host save/reload, two-PC internet reachability or full campaign progression. The earlier 32-check smoke result remains a separate run.

The read-only Windows UPnP query exposed a mapping collection but returned no UDP 27015 entry (lookup error `0x80070002`). This does not rule out a manually configured forward or establish the router's WAN/CGNAT situation. No router or firewall setting changed during the simulation.

The engine's automatic saves are placed beside its executable, even when its process working directory is disposable. There were no play saves before the run. The two new test-only autosave/checkpoint folders were archived privately, restoring the play save directory to its prior absent state. The simulation script now refuses existing play save entries and captures its generated autosaves on cleanup. Private evidence is under `local/connection-simulations/`.

## Visible live demo

At the owner's request, a **visible host window** was launched with a separate hidden real client named **SimulatedFriend**. The guest was admitted, its avatar was observed in the host's rendered view, and its network-driven movement was checked. The helper keeps the guest connected and uses ordinary movement intents to pace or follow near the host's current leader.

Tutorial automation is disabled after setup. The helper does not move the user's character or answer later dialogue; it waits during menus/conversations. Closing the host stops the guest/helper. The isolated demo saves are retained under `play/host/saves` because the owner may continue playing; the retail installation and its saves remain outside this setup.

The live state is in ignored `local/live-demo-current.json`. Its last-position timestamp may pause while the host is in a menu or conversation. The game window and both engine processes were present/responding at handoff. The desktop screenshot tool's app approval timed out; verification used the game-owned rendered capture and process/window metadata instead. This remains a local demo, with no new internet-connectivity claim.

See [the plan](docs/plans/2026-11-11-kotor-coop.md) and [source-backed notes](games/kotor/NOTES.md).

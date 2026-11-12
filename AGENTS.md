# Project scope

Maintain the owner's two-player KotOR 1 co-op setup and its linked Notion/GitHub records. The owner hosts; the friend uses an independent character. Current selection: McChaffeeFAF/kotor-coop v0.5.2, Free Mode.

- Read README.md and docs/STATUS.md before continuing. Use exact pinned releases; do not silently upgrade.
- Owner's decisions, 2026-11-11: he forked the engine (github.com/KennyG1990/kotor-coop-player2) and switched the **Player2 companion launcher** to a build of that fork with the party seat on. That build is in ignored `play/fork/` and is selected by `play/fork/engine.json` (`kotor_player2.engine.engine_set`). The pinned upstream release in `play/host` and `play/join` is unchanged and is still what `Play-KotOR-Coop.cmd` and the friend guide use; delete or rename the manifest to put the companion back on it. Do not undo this as an "unpinned" engine. His stated priority is the Player2 NPC, not friend co-op. Plan and status: the Notion scope plan and north star under the project home.
- Preserve unrelated work, the installed game, original saves and existing isolated player saves. Do not overwrite saves to rerun a demonstration or smoke test.
- Keep game data, engine/release binaries, saves, raw transcripts, account details, machine paths and private network addresses out of commits. These belong in the ignored local directories. Use an explicit file allowlist when publishing.
- User approval for the existing exact-host UDP 27015 firewall rule is recorded. It does not authorize router changes, broader rules or changes to a different executable path. Do not expand network configuration without authorization.
- A running visible demonstration belongs to the user. Do not terminate it for documentation or repository maintenance.
- Separate VERIFIED local behavior, PARTIAL readiness, FAILED checks and BLOCKED paths. Local paired clients do not establish second-PC or internet connectivity. A rendered capture does not certify ordinary physical UI input.
- Preserve failed iterations and their diagnostic records locally; summarize their limitations honestly. Do not promote a smoke result to full-campaign proof.
- Keep the Notion project record and this repository consistent when material outcomes change. Do not contact friends or post upstream issues/PRs without specific instructions.
- Give concise direct analysis; distinguish observed facts from estimates. Verify unstable technical claims against owning sources.

Workflow source: [coop-anything AGENTS.md at the reviewed commit](https://github.com/cranebeaker/coop-anything/blob/a71be2ca706c5d6e4edc02f957e0081fd2742e43/AGENTS.md). The owner's explicit instructions and approvals take precedence.

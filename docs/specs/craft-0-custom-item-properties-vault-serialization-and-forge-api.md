---
id: CRAFT-0
title: Custom Forged Item Properties, Binary Vault Serialization, and Allowlisted Forge API
repo: kotor-coop-player2
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, netcode, security, repo:kotor-coop-player2
source_ref: kotor-coop-player2/include/reone/{game/object/item.h,net/protocol.h,game/coopprogress.h}, kotor-coop-player2/src/libs/{game/object/item.cpp,game/object/creature.cpp,game/attack.cpp,game/itemdescription.cpp,game/coopprogress.cpp,game/coopinventory.cpp,game/coopfree.cpp,net/protocol.cpp}
commits: 7073406 (engine/, merged in 26fac9d)
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-0] Custom Forged Item Properties, Binary Vault Serialization, and Allowlisted Forge API

## Problem

Vanilla KotOR blueprints (`uti`) are static read-only resources whose properties do not serialize dynamically per item instance across `SharedInventory`, `CharacterSheet`, or `GuestCharacter`, and reone previously skipped equipped item bonuses for `SkillBonus`, `BlasterBoltDeflectIncrease`, `ImprovedForceResistance`, and their negative drawbacks. Deep player crafting needs custom per-instance stats, `BonusFeat` imprints, Maker's Marks, durability wear (`0..100`), and non-stacking separation over multiplayer and reconnects.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/object/item.h` & `src/libs/game/object/item.cpp`: `kMaxCustomProperties = 6`, craft flags (`kCraftFlagCorrupted`, `kCraftFlagMasterwork`, `kCraftFlagAttenuated`), `setCraftMetadata`, `setCraftDurability` (`<20` strips positive custom properties while preserving negative drawbacks), `clone`, and non-stacking `isStackCompatibleWith`.
- `kotor-coop-player2/src/libs/game/object/creature.cpp` & `attack.cpp`: evaluate equipped `SkillBonus`, `DecreasedSkillModifier`, `BlasterBoltDeflectIncrease`/`Decrease`, and `ImprovedForceResistance` cleanly alongside existing `BonusFeat`/`AttackBonus`/`AcBonus`/`DamageVulnerability`.
- `kotor-coop-player2/src/libs/game/itemdescription.cpp`: render `"Crafted Gear"` inspect block (Maker's Mark, `Corrupted Over-Tuned` / `Masterwork`, `Condition: N/100`, attenuation tag).
- `kotor-coop-player2/include/reone/net/protocol.h` & `src/libs/net/protocol.cpp` (`kMaxGuestCharacterBytes = 65536`) + `coopprogress.cpp` / `coopinventory.cpp`: trailing wire serialization for `ItemCustomProp` & `ItemCraftMeta`.
- `kotor-coop-player2/src/libs/game/coopfree.cpp`: `buildAllowlistedCraftProperty`, `coopsandbox forge_item`, `coopsandbox item_durability`, and non-crafted protection in `coopsandbox take_item`.

## Design & Contracts

- Every forged instance carries `craftId`, optional `customName` (`<= 64B`), `makerMark` (`<= 64B`), `flags`, `durability` (`0..100`), and `<= 6` allowlisted `PropertyEntry` items resolved dynamically via `TwoDA` (`iprp_*`).
- Wire compatibility uses optional trailing blocks (`tag = 1` on `SharedInventory`/`CharacterSheet`, `tag = 2` on `GuestCharacter`) so un-crafted vanilla characters incur zero overhead.
- `coopsandbox take_item` omits crafted items whenever the optional `craft_id` argument is omitted, protecting custom gear from accidental generic blueprint removal.

## Acceptance Criteria

- Custom crafted stats (`BonusFeat`, `SkillBonus`, `AttackBonus`, `AcBonus`/`DecreasedAc`, `BlasterBoltDeflectIncrease`, `ImprovedForceResistance`, `DamageVulnerability`) apply live on host & client, serialize across `GuestCharacter` binary roundtrips, and display inside KotOR item tooltips.
- Durability `< 20` attenuates all positive crafted bonuses while keeping Corrupted negative drawbacks active, and restoring durability to `100` re-enables all positive stats cleanly.

## Negative & Edge-Case Checks

- `coopsandbox forge_item` strictly rejects `on_hit instant_death`, hard-CC `on_hit` (`stun`/`paralyze`/`fear`/`confusion`) with `DC > 14`, `> 6` properties, over-cap bonuses (`attack_bonus > 5`, `ac_bonus > 4`), and non-allowlisted `BonusFeat` entries.
- Crafted items never merge stacks with vanilla blueprints (`isStackCompatibleWith() == false`) and cannot be removed by `take_item` without exact `craft_id`.

## Validation

- C++ unit & session tests in `test/net/roundtrip.cpp`, `test/game/craftforge.cpp`, and `test/game/coopnet.cpp` plus live 2-client OpenGL probe `validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json` (`craft-forged-item-inspect.png`).

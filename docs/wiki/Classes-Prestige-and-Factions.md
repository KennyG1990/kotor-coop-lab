# Classes, K2 Prestige Ascension, Factions & Level Bands

## 1. Level 8 Advanced Classes (`k1` & `combined`)

Starting characters begin as Soldier, Scout, Scoundrel, Guardian, Sentinel, or Consular. At **Level 8**, you can specialize:

| Command / Key | Class Label | Force User? | Role & Highlights |
|---|---|---|---|
| `commando` (`!commando`) | **Commando** | No | d12 HP, 1:1 BAB, 1 feat/lvl, Heavy Battle Armor, Master Toughness, Implant Lv 3, Repeating Blaster |
| `bounty_hunter` (`!hunter`) | **Bounty Hunter** | No | 1:1 BAB, Scoundrel's Luck +6 Defense, Sneak Attack, Uncanny Dodge II, Disruptor arsenal |
| `tech_specialist` (`!tech`) | **Tech Specialist** | No | All 3 high saves, 8 skill pts/lvl across all 8 skills, Medic & Cryo/Ion Grenade mastery |
| `guardian` (`!jedi` trial) | **Guardian** | Yes | 1:1 BAB frontline lightsaber master with Force Jump |
| `sentinel` (`!jedi` / `!sith` trial) | **Sentinel** | Yes | Balanced saber, skills, and natural Force Immunity |
| `consular` (`!jedi` / `!sith` trial) | **Consular** | Yes | High Force Point focus & unmatched Force power DC |

> **Tip (`!jedi` / `!sith`):** Force classes unlock by taking and passing the Jedi Order or Sith Academy Trial at **Level >= 8**!

---

## 2. Level 15 KotOR II Prestige Classes (`combined` / `k2` only)

On **Combined (`combined`)** and **KotOR II (`k2`)** servers, characters reaching **Level >= 15** can ascend with `!prestige <key>`:

| Command | Prestige Class | Required Alignment | Signature Kit |
|---|---|---|---|
| `!prestige weapon_master` | **Jedi Weapon Master** | Light (`80`) | Juyo lightsaber form, Superior Weapon Focus, `a_robe_15`, `g_w_lghtsbr01` |
| `!prestige jedi_master` | **Jedi Master** | Light (`85`) | Inspiring Aura, top-tier Force potency, `a_robe_15`, `g_w_lghtsbr03` |
| `!prestige watchman` | **Jedi Watchman** | Light (`75`) | Force Camouflage, Sneak Attack, immunity traits, `a_robe_15`, `g_w_lghtsbr04` |
| `!prestige sith_marauder` | **Sith Marauder** | Dark (`10`) | Juyo fury, Superior Melee/Lightsaber Focus, Ignore Pain, `a_robe_15`, `g_w_lghtsbr02` |
| `!prestige sith_lord` | **Sith Lord** | Dark (`5`) | Force Crush, Corrupt Presence, massive Force pool, `a_robe_15`, `g_w_lghtsbr05` |
| `!prestige sith_assassin` | **Sith Assassin** | Dark (`15`) | Force Cloak ambush & Sneak Attack chains, `a_robe_15`, `g_w_shortsbr02` |

*(Not available in Pure `--galaxy-mode k1`.)*

---

## 3. All 11 Factions, Rivals & Headquarters

Check your standings anytime with `!factions` and `!rep`, or swear allegiance with `!join <faction_id>`:

| Faction ID | Name | Pure K1 HQ | Combined / K2 HQ | Rival Lockouts (Must `!leave` first) |
|---|---|---|---|---|
| `jedi_order` | Jedi Order *(Trial Required)* | `danm13` | `danm13` | `sith_academy`, `the_exchange`, `genoharadan` |
| `sith_academy` | Sith Academy *(Trial Required)* | `korr_m35aa` | `korr_m35aa` | `jedi_order`, `republic_fleet` |
| `mandalorians` | Mandalorian Clans *(Non-Force only)* | `liv_m99aa` | **`402dxn` (Dxun Camp)** | `jedi_order`, `sith_academy`, `republic_fleet` |
| `hunters_lodge` | Hunters' Lodge | `tat_m17ad` | **`301nar` (Nar Shaddaa)** | None |
| `republic_fleet` | Republic Fleet Command | `manm26ae` | `manm26ae` | `sith_academy`, `the_exchange`, `genoharadan` |
| `hidden_beks` | Hidden Beks | `tar_m11aa` | `tar_m11aa` | `black_vulkars` |
| `black_vulkars` | Black Vulkars | `tar_m10aa` | `tar_m10aa` | `hidden_beks` |
| `the_exchange` | The Exchange | `tar_m08aa` | `tar_m08aa` | `republic_fleet`, `jedi_order` |
| `czerka_corp` | Czerka Corporation | `tat_m17ag` | `tat_m17ag` | `wookiee_resistance`, `sand_people` |
| `sand_people` | Sand People | `tat_m20aa` | `tat_m20aa` | `czerka_corp` |
| `wookiee_resistance` | Wookiee Resistance | `kas_m23aa` | `kas_m23aa` | `czerka_corp` |
| `genoharadan` | GenoHaradan | `manm26ab` | `manm26ab` | `republic_fleet`, `jedi_order` |

*(Count: 12 defined factions total including `jedi_order` and `sith_academy`.)*

---

## 4. Zone Progression & Level Scaling Ladder

In **Pure K1 (`k1`)**, zones cap cleanly at Level 20. In **Combined (`combined`)**, K1 zones scale across Levels 8–42 so KotOR II characters don't steamroll KotOR I planets, and all Endgame Raids scale to **Level 50** (full d20 saves, attributes, Defense, and 4-player minimum boss tuning):

| Zone ID | Planet / Encounter | Pure K1 Target Lv | Combined Target Lv |
|---|---|---|---|
| `tar_m03aa` | Taris Lower City | Lv 5 | Lv 8 |
| `tar_m05aa` | Taris Sewers | Lv 7 | Lv 11 |
| `danm14aa` | Dantooine Courtyard | Lv 10 | Lv 14 |
| `fp_enclave` | Flashpoint: Enclave Siege | Lv 10 | Lv 16 |
| `201tel` | Telos Citadel Station | *(Locked)* | Lv 14 |
| `tat_m18aa` | Tatooine Dune Sea | Lv 13 | Lv 20 |
| `kas_m24aa` | Kashyyyk Shadowlands | Lv 15 | Lv 24 |
| `303nar` | Nar Shaddaa Promenade | *(Locked)* | Lv 26 |
| `manm27aa` | Manaan Sith Base | Lv 16 | Lv 28 |
| `korr_m36aa` | Korriban Valley of Dark Lords | Lv 18 | Lv 34 |
| `501ond` | Onderon (Iziz) | *(Locked)* | Lv 36 |
| `401dxn` | Dxun Jungle Wilds | *(Locked)* | Lv 38 |
| `unk_m41aa` | Lehon (Rakatan Beach) | Lv 20 | Lv 40 |
| `raid_leviathan` | Raid: Interdictor Leviathan | Lv 15 | Lv 42 |
| `raid_star_forge` | **Raid: The Star Forge** | **Lv 20** | **Lv 50** |
| `raid_ravager` | **Raid: The Ravager** | *(Locked)* | **Lv 50** |
| `raid_trayus` | **Raid: Trayus Core** | *(Locked)* | **Lv 50** |
| `raid_revan` | **Raid: Korriban Secret Tomb** | *(Locked)* | **Lv 50** |

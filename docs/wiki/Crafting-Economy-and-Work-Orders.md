# Crafting, Specializations, BoP Work Orders & Economy

**KotOR: Unscripted** replaces vanilla single-player workbench upgrades (`+1..+5`) with an interlocking 5-stage MMO crafting economy implemented in `kotor_player2/mmo_crafting.py`, `kotor_player2/mmo_vendors.py`, and the C++ `engine/` vault/tooltip layer (`CRAFT-0`..`CRAFT-5`).

---

## 1. 4-Axis Planetary Material Chemistry (`CRAFT-1`)

Raw materials harvested from frontier resource veins (`PLC_RESOURCE_VEINS`, `90s` per-vein harvest cooldown) never have a single "best rarity." Each harvested lot carries **4 competing stats (`1..1000`)** across four families (`Beskar / Cortosis Ore`, `Resonant Saber Crystal`, `Refined Biopolymer`, `Precision Tech Parts`), re-rolled deterministically every **6 hours** (`EPOCH_DURATION_SEC = 21600`):

* **`conductivity`** — drives Energy/Ion damage & OnHit Save DC, while trading off Stability.
* **`density`** — drives AC/Armor mitigation and critical power.
* **`resonance`** — drives Force regeneration, Wisdom/Charisma/Keen weights, and Feat Imprint quality.
* **`stability`** — determines starting Synthesis Stability (`CRAFT-2`) and protection against unintended blow-outs.

**Regional Profiles:** Worlds favor distinct trade-offs (for example, **Korriban** rolls high `conductivity`/`resonance` with low `stability`; **Onderon** rolls high `density`/`stability`; **Manaan** rolls high `resonance`/`stability`). Harvest zones map straight to these veins across 16 K1/K2 frontier maps (`FRONTIER_HARVEST_ZONES`).

---

## 2. Choose-2-of-4 Crafting Specializations (`CRAFT-5`)

Every character may learn at most **`2`** specializations (`MAX_SPECIALIZATIONS = 2`), with respec/drop available for **`500` credits** (`SPEC_RESPEC_COST`):

| ID | Profession | Focus | Specialist Unlocks & Bonuses |
| :--- | :--- | :--- | :--- |
| `artifice` | **Artifice** | Lightsabers, Shortsabers, Force Robes | BoP Catalyst Force/Saber forges & Work Orders; `-15%` fee & `+60 Q` on Saber parts (`emitter_matrix`, `focusing_chamber`, `power_core`); `+10` Start Stability & `+80` Start Quality on matching synthesis |
| `armormech` | **Armormech** | Beskar Armor & Force Robes | BoP Armor Catalyst forges & Work Orders; `-15%` fee & `+60 Q` on Armor parts (`underlay_weave`, `overlay_plating`, `utility_harness`); `+10` Start Stability & `+80` Start Quality |
| `armstech` | **Armstech** | Blasters, Pistols, Vibroblades | BoP Ordnance Catalyst forges & Work Orders; `-15%` fee & `+60 Q` on Blaster parts (`rifled_barrel`, `targeting_scope`, `gas_power_pack`); `+10` Start Stability & `+80` Start Quality |
| `biochem` | **Biochem** | Raid Consumables & Ordinance | Exclusive unlock for all **Tier-2** Bio-Chem recipes (`Life Support Pack Batch`, `Hyper-* Stim Packs`, `Verpine Prototype Shield`, `Thermal Detonator Pack`) |

---

## 3. 3-Part Modular Assembly & Augment Essences (`CRAFT-4`)

High-end weapons and armor are assembled at any **Master Crafting Workbench** (`mmo_workbench`) from **3 family sub-components** plus an optional **Augment Essence** and/or **BoP Raid Catalyst**:

* **Lightsaber / Shortsaber (`lightsaber`):** `emitter_matrix` + `focusing_chamber` + `power_core`
* **Armor / Robes (`armor`):** `underlay_weave` + `overlay_plating` + `utility_harness`
* **Blaster / Pistol / Vibroblade (`blaster`):** `rifled_barrel` + `targeting_scope` + `gas_power_pack`

Sub-components (`sc*`), raw mats, Salvage Cores (`T1/T2/T3`), and **8 Augment Essences** (`keen_edge`, `ion_capacitor`, `slow_resonator`, `deflection_field`, `beskar_weave`, `force_conduit`, `mind_ward`, `precision_optics`) can be sold cleanly on **Galactic Exchange (`MARKET-1`)** and **Player Bazaar Vendors (`MARKET-2`)**.

---

## 4. Tactical 8-Turn Workbench Synthesis (`CRAFT-2`)

Opening synthesis renders inside KotOR's 5-row `ModMenuScreen` (`SYNTH T<turn>/8 // <CONDITION>`), tracking **Progress (`0..100%`)**, **Quality (`1..1000`)**, **Stability (`-35..100`)**, and **2 Flux Stabilize charges**:

* **Workbench Conditions:** `STABLE`, `HARMONIC` (`+40%` Quality, `-25%` Stability cost), `SURGING` (`+35%` Progress / `+30%` Quality), and `VOLATILE` (`+55%` Quality & `+55%` Stability drain).
* **5 Skill-Driven Actions:**
  1. `weld` (*Repair*) — reliable Progress & moderate Quality.
  2. `tune` (*Computer Use*) — high Quality gain; shines during `HARMONIC` / `SURGING` turns.
  3. `stabilize` (*Treat Injury*, max 2 charges) — restores Stability and adds `+12%` Progress (`-6` Quality).
  4. `overcharge` (*Demolitions*) — huge Quality burst at steep Stability cost.
  5. `finish` / `finalize` (*Awareness*) — high-efficiency finishing action; seals item once Progress reaches `100%`.
* **Feat Imprinting & Corrupted Over-Tuning:** High Quality unlocks `BonusFeat` imprinting (e.g., `toughness`, `dueling`, `double_weapon_fighting`, `finesse_lightsabers`, `armor_prof_heavy`, `weapon_focus_*`, `iron_will`, `gear_head`). Deliberately pushing **Stability `< 0`** (`-1..-34`) triggers **Corrupted Over-Tuning** — adding a Tier-S offensive/utility bonus permanently paired with a real C++ drawback (e.g., `Damage Vulnerability: Energy 50%` formatted cleanly in `engine/src/libs/game/itemdescription.cpp`). Pushing Stability `<= -35` triggers a **Controlled Blow-Out** that consumes sub-components while returning any BoP Raid Catalyst untouched.

---

## 5. BoP Raid Catalyst Work-Order Commission Escrow (`CRAFT-5`)

`RAID-2` boss drops (`star_forge_alloy`, `nihilus_void_essence`, `malachor_conduit`) are **Bind-on-Pickup (BoP)**. Raiders who lack a weapon/armor profession commission a specialist cleanly through **Work-Order Escrow**:

1. Customer deposits their BoP Catalyst (+ optional Essence / Feat + credit fee `100..50000`) into escrow (`!craft order post <frame> <catalyst> <fee>`).
2. Only a distinct Master Crafter with the matching specialization and 3 sub-components may claim it (`!craft order claim <id>`, **`900s` claim TTL** before automatic reap).
3. Controlled blow-outs consume only the crafter's sub-components and reopen the customer's escrowed Catalyst/Essence/fee untouched.
4. Successful synthesis stamps `Forged by <Crafter> for <Customer> - Q<N>`, locks **`bound_to`** (non-consignable on `MARKET-1`/`MARKET-2`), delivers directly to the customer (or queues in `pending_deliveries` if offline), and queues the fee into `pending_payouts` (`!craft order collect`).

---

## 6. Bio-Chem Consumable Sinks (`CRAFT-5`)

Once gear is forged, squads burn raid-night consumables synthesized from `biopolymer`, `crystal`, `techparts`, and `ore` (all verified anti-arbitrage across `0.25x..5.0x` vendor multipliers):

* **Tier 1 (Open to All):** `medpac` (*Field Medpac Batch*), `alacrity_stim` (*Battle Alacrity Stim*), `frag_grenade` (*Fragmentation Grenades*), `energy_shield` (*Energy Shield Cell*).
* **Tier 2 (`biochem` Specialist Required):** `life_support_pack` (*Life Support Pack Batch*), `hyper_alacrity` (*Hyper-Alacrity Stim Pack*), `hyper_strength` (*Hyper-Battle Strength Stim*), `hyper_stamina` (*Hyper-Endurance Stamina Stim*), `verpine_shield` (*Verpine Prototype Shield*), `thermal_detonator` (*Thermal Detonator Pack*).

---

## 7. Maker's Mark, Wear Attenuation & Reverse Engineering (`CRAFT-3` / `CRAFT-4`)

* **Non-Destructive Wear (`0..100`):** Every forged piece tracks durability `0..100` alongside `craftId` and Maker's Mark (`engine/src/libs/game/object/item.cpp`). Dropping below **20/100** marks the item `Attenuated` (disabling positive crafted boons while keeping any Corrupted drawbacks active) without ever deleting the item; Master Repair Kits (`!repair` / `!craft buykit`) restore it to `100/100`.
* **Pity-Protected Reverse Engineering (`!re <item>`):** Dismantling unequipped non-raid gear rolls Augment Essence extraction and guarantees a Variant Schematic discovery by attempt **6** (`RE_PITY_THRESHOLD = 6`), while generic-resref queries protect custom forged gear unless specified by exact `craftId` or custom name.

---

## 8. Crafting Chat Commands Quick Reference

```text
!craft                                  Open Workbench / Synthesis ModMenuScreen
!craft bag                              Show mats, parts, essences, scrolls, repair kits & active specs
!craft spec                             List current crafting specializations (max 2)
!craft spec learn <id>                  Learn artifice | armormech | armstech | biochem
!craft spec drop <id>                   Drop a specialization (costs 500 credits)
!craft part <kind> [salvage_tier]       Forge a modular sub-component (e.g. emitter_matrix)
!craft start <frame> [cat|ess|feat]     Start Workbench Synthesis on a frame
!craft step <weld|tune|stabilize|overcharge|finish|finalize>
!craft order list                       Browse open BoP Catalyst Work Orders
!craft order post <frame> <cat> <fee>   Post escrowed BoP Work Order (optional ess/feat)
!craft order claim <id>                 Claim & start synthesis (matching specialist required)
!craft order cancel <id>                Refund escrowed BoP Catalyst, Essence & fee
!craft order collect                    Claim offline completed orders & payouts
!craft chem list                        Show Tier-1 & Tier-2 Bio-Chem recipes
!craft chem <recipe>                    Craft a consumable batch
!craft buykit [qty]                     Buy Master Repair Kit(s)
!re <item_or_craftId>                   Reverse Engineer gear into essences/schematics
!repair [item]                          Restore worn crafted gear to 100/100 condition
```

---

## 9. Upcoming Crafting Specs Tracked on GitHub Project `#9`

* **Cosmetic Assembly, Socket Reforging & Crafted 2pc/4pc Set Synergies:** tracked in [`docs/specs/craft-6-cosmetic-assembly-socket-reforging-and-crafted-set-bonuses.md`](../specs/craft-6-cosmetic-assembly-socket-reforging-and-crafted-set-bonuses.md) (`Todo`).
* **Deployable Planetary Extraction Harvesters:** tracked in [`docs/specs/craft-7-deployable-planetary-extraction-harvesters.md`](../specs/craft-7-deployable-planetary-extraction-harvesters.md) (`Todo`).

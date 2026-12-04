# Raids & 3D Ground Telegraph Mechanics

Endgame dungeons and raids in **KotOR: Unscripted** use active MMO boss choreography rendered directly on the floor. You cannot AFK auto-attack Lv-50 raid bosses—their combat stats (`Defense`, saves, BAB), `80% DR` Force Wards, **4-player minimum HP floor**, and strict 2-player mechanics will punish solo attempts.

---

## 1. How to Read 3D Floor Telegraphs

| Ground Visual | Name | What To Do |
|---|---|---|
| **Red Filled Circle** | Hazard AoE (`circle`) | **MOVE OUT** before it expires (`2.8s–3.6s`). Deals heavy damage (`420–620`). |
| **Red Directional Cone** | Frontal Cleave (`cone`) | **DODGE BEHIND OR SIDEWAYS** out of the boss's weapon arc (`~95°–110°`). |
| **Red Outer Ring (Hollow Center)** | Safe-Inside Surge (`ring`) | **STACK IN THE CENTER** (`< 4.0m–4.5m` of the boss) — the outer red band explodes! |
| **Glowing Cyan/Green Circle** | Co-Op Soak (`soak`) | **STACK TOGETHER INSIDE.** In Lv-50 raids, at least **`2` players** must soak simultaneously to heal, break Boss Force Wards (`12s`), and stop a Raid Shatter Nova! |

### Additional Boss Mechanics
* **Force Ward (`80% DR`):** While active, incoming boss damage is reduced by 80%. Break Wards via **2-Player Force Combos**, **Cyan Soaks**, **Stasis Tanks**, or **Resonance Pylons**.
* **Boss HP Ceiling & Soak Punishment:** Endgame raid bosses scale up to the engine's `30000` HP ceiling (`int16_t` wire compatibility), and failing a **Cyan Soak** actually **heals** the boss cleanly (`tune_npc +<heal>`) on top of triggering a Raid Shatter Nova.
* **Shatterpoint (`33% HP`):** Off-tank should pull agro and burn hard during the final phase.
* **No Pause & Raid Gates:** You cannot pause in raids (`Space` disabled). On `combined`/`k2` servers, all party members must meet **Level 50** to enter `raid_star_forge`, `raid_ravager`, `raid_trayus`, and `raid_revan` (Lv 20 for `raid_star_forge` in pure `k1`).

---

## 2. Flashpoints & Co-Op Raid Guide

All operations are charted from your instanced **Ebon Hawk Galaxy Map Console** (`!board` at any spaceport -> Ebon Hawk -> Galaxy Map -> Page 3/4/5) or `!travel <zone_id>` while aboard.

### Flashpoint: Enclave Siege (`fp_enclave` -> Dantooine)
* **Stage 1 (Perimeter Minefield):** Click the **Rakatan Slicing Console** (`fp_slice`) to detonate Volatile Perimeter Mines onto the Sith guards (`+250 XP, +150 cr`).
* **Stage 2 (Defense Matrix):** Click **Rakatan Defense Matrix** (`fp_turret`) to flip Assault Droids to `Friendly1` against the Sith Security Overseer (`+400 XP, +250 cr`).
* **Stage 3 (Archon Vaelor):** Break his `80% DR` Force Ward using a **2-Player Force Combo**.
* **Rewards:** `+1000 XP`, `+750 cr`, `g_w_lghtsbr06`, `g_w_sbrcrstl18` *(Mantle of the Force)* -> Extraction Shuttle.

### Raid 1: Interdictor Leviathan (`raid_leviathan` -> `lev_m40ac`)
* **Stage 1 (Detention Hangar):** Overload the **Detention Security Console** to detonate hangar charges (`+350 XP, +200 cr`).
* **Stage 2 (Saul Karath Bridge):** Flip **Bridge Turret Matrix** IFF keys so War Droids turn on Admiral Saul Karath (`+600 XP, +400 cr`).
* **Stage 3 (Darth Malak — Leviathan):** Break his `80% DR` Force Ward via 2-Player Combo or Ion/Thermal Grenade.
* **Rewards:** `+1800 XP`, `+1200 cr`, `g_a_class9003` *(Heavy Exoskeleton)*, `g_w_dsrptpstl002`.

### Raid 2: The Star Forge (`raid_star_forge` -> `sta_m45ad`)
*(Lv 20 in Pure `k1`; **Lv 50** in `combined`)*
* **Stage 1 (Foundry Breach):** Overload the **Foundry Conduit** (`fp_sf_foundry`) to arc plasma across Lv-20/Lv-50 Assault Droids (`+1000 / +1500 XP`).
* **Stage 2 (Dark Masters):** Trigger the **Rakatan Force Suppressor** (`fp_sf_suppressor`) to strip Wards and damage Dark Jedi Masters (`+1500 / +2200 XP`).
* **Stage 3 (Darth Malak):**
  * Watch Malak's 3 alternating telegraphs: **Dark Nova (`circle`)**, **Sith Saber Cleave (`cone`)**, and **Star Forge Surge (`ring` + `soak`)**.
  * If Malak hits `<= 55% HP`, he drains surviving **Captive Jedi Stasis Tanks** (`fp_sf_stasis`) to heal & re-raise his Ward—interact with tanks to **Sever** (Light Side) or **Drain** (Dark Side, unlocks Secret Boss!).
* **Rewards:** `+3500 / +6500 XP`, `+2500 / +5000 cr`, `g_a_mstrrobe07`, `g_w_sbrcrstl19` *(Heart of the Guardian)*, `g_w_rptnblstr03`.
* **Secret Hard Mode Boss:** See **[How to Summon Both Revans](How-to-Summon-Both-Revans)** to unlock the **Rakatan Crucible Altar** and summon **Darth Revan**!

### Raid 3: The Ravager (`raid_ravager` -> `852nih`, **Combined / K2 Lv 50**)
* **Stage 1 (Proton Breach):** Click **Mandalorian Proton Core** (`fp_rav_core`) to blast Lv-50 Sith Commandos (`3400 AoE dmg`).
* **Stage 2 (Tractor Stabilizer):** Activate **Bridge Mass-Shadow Stabilizer** (`fp_rav_beam`) for `3800` damage against Nihilus's Sith Masters.
* **Stage 3 (Darth Nihilus, Lord of Hunger):**
  * **Drain Life Nova (`circle`):** Red pool beneath targeted player — evacuate immediately.
  * **Void Breach Anchor (`soak`):** Strict **`2+` players** must soak the Cyan Anchor or Nihilus casts a `560`-dmg Raid Nova and **heals `+2200 HP`**!
  * **Ravager Force Repulse (`ring`):** Stand inside `< 4.0m` safe center!
  * At `<= 50% HP`, **Force Hunger** phase activates.
* **Rewards:** `+7500 XP`, `+6000 cr`, `a_robe_15`, `g_w_lghtsbr06`, `u_l_crys_18` + Unlocks **`ravager`** Revan Echo!

### Raid 4: Malachor V — Trayus Core (`raid_trayus` -> `907mal`, **Combined / K2 Lv 50**)
* **Stage 1 (Sith Vanguard):** Surge **Malachor Core Conduit** (`fp_tr_conduit`, `-3500 AoE`) and clear Lv-50 Sith Assassins.
* **Stage 2 (Darth Sion, Lord of Pain):** Dodge Sion's `110°` **Pain Slam Cone** behind his back while burning him down.
* **Stage 3 (Darth Traya, Lord of Betrayal + 3 Floating Sabers):**
  * **Telekinetic Saber Storm (`circle`):** Red AoE pools target individual players (`520 dmg`).
  * **Malachor Echo Seal (`soak`):** Strict **`2+` players** must soak Cyan Seal to break Traya's `80% DR` Force Crush ward (`580` punish dmg if failed).
* **Rewards:** `+9000 XP`, `+7500 cr`, `a_robe_16`, `g_w_drkjdisbr01`, `u_l_crys_19` + Unlocks **`malachor`** Revan Echo!

### Raid 5 (Apex): Korriban Secret Tomb (`raid_revan` -> `711kor`, **Combined / K2 Lv 50**)
* **Empty on Arrival!** You **cannot** just walk in and pull a boss — see **[How to Summon Both Revans](How-to-Summon-Both-Revans)** for the complete 4-Beacon + Twin Polarity Ritual walkthrough!

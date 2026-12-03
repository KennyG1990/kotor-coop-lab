# How to Summon Both Revans

Neither Revan encounter spawns passively when you walk into a room. Both require your party to trigger explicit **in-world Hard Mode / Summoning Ritual events**.

---

## Event 1: Secret Boss **Darth Revan — Dark Lord of the Sith** (`raid_star_forge`)

*Location: **The Star Forge** (`raid_star_forge` -> `sta_m45ad`)*  
*Available in: **Both Pure K1 (Lv 20)** and **Combined / K2 (Lv 50)***

### Step-by-Step Summoning Ritual: *"The Unbroken Crucible"*

1. **Reach Stage 3 (Darth Malak):** Clear Foundry Breach & Viewing Deck Dark Masters as normal.
2. **Meet the Hard Mode Trigger Before Killing Malak:**  
   During Malak's fight, two **Captive Jedi Stasis Tanks** (`fp_sf_stasis`) spawn. Do **at least ONE** of the following:
   * **Option A (No-Cut Corner):** Leave **at least 1 Stasis Tank unbroken** until Malak dies, **OR**
   * **Option B (Dark Temptation):** Interact with a Stasis Tank and pick **"2. Drain Stasis Force (Dark Side)"** (`dark_drains >= 1`).  
   *(If you Light-sever BOTH Stasis Tanks before Malak dies, the raid finishes cleanly at Stage 4 without unlocking the Crucible.)*
3. **Unlock the Altar:** When Hard Mode Malak falls, your party receives Malak's loot + the **`star_forge` Revan Echo**, the **Extraction Shuttle** spawns (if you want to cash out), AND the glowing **Rakatan Crucible Altar (`fp_sf_revan_altar`)** appears on the platform.
4. **Hold the Awakening Soak:** Interact with the **Rakatan Crucible Altar** -> **"1. Begin Darth Revan Summoning Ritual"**:
   * A **5.5-second Cyan Awakening Soak** (`3.2m` radius) spawns on the altar alongside 2 **Red Forge Plasma Flares** (`4.2m` left/right).
   * **Soak Requirement:** At least **`2+` players** must stand inside the Cyan Soak (`1+` player in Pure `k1`) when the 5.5s timer ends.
   * **If Failed:** The ritual aborts with `[CRUCIBLE RITUAL FAILED]` and you must re-interact with the Altar.
   * **If Passed:** The server broadcasts a galaxy-wide `[WORLD EVENT]` and summons **DARTH REVAN — Dark Lord of the Sith** (`n_darthrevan` / `revan_fake`).

### Mechanics & Rewards
* Cycles **Force Storm (`circle`)**, **Sith Saber Cleave (`cone`)**, and **Star Forge Outer Surge (`ring` + `soak`)**.
* **Secret Drops:** Bonus `+5000 XP` / `+4000 cr` (`+2500/+2000` in K1), `g_a_mstrrobe07`, **`g_w_drkjdisbr001` (Darth Revan's Dark Jedi Saber)**, `g_w_sbrcrstl19`.

---

## Event 2: **Both Revans -> Revan Reborn** (`raid_revan` -> `711kor`)

*Location: **Korriban Secret Tomb** (`raid_revan` -> `711kor`)*  
*Available in: **Combined (`combined`) / KotOR II (`k2`) Lv 50 Endgame***

> When you land at `711kor`, **the tomb is empty**. No Revan awaits an idle wanderer—you will only find **4 Dormant Galaxy Echo Beacons** and the sealed **Shattered Mirror Shrine (`fp_rev_mirror`)**.

### Step 1: Collect or Challenge the 4 Galaxy Echo Beacons

Check your unlocked Echoes anytime in HoloChat by typing **`!echoes`** `(0/4 .. 4/4)`.

| Beacon Role | Echo Key | How to Earn Across the Galaxy *(Account-Saved)* | Tomb Fallback (If Unowned) |
|---|---|---|---|
| `fp_rev_beacon_sf` | **`star_forge`** | Defeat Darth Malak in **The Star Forge** (`raid_star_forge`) | Click Beacon -> Summon & defeat 2 Lv-50 Assault Droids/Dark Jedi |
| `fp_rev_beacon_rav` | **`ravager`** | Defeat Darth Nihilus in **The Ravager** (`raid_ravager`) | Click Beacon -> Summon & defeat 2 Lv-50 Sith Masters |
| `fp_rev_beacon_tr` | **`malachor`** | Defeat Sion & Traya in **Trayus Core** (`raid_trayus`) | Click Beacon -> Summon & defeat 2 Lv-50 Sith Assassins |
| `fp_rev_beacon_rift` | **`rift`** | Capture a **Wilderness Relic Rift** (`!rift` -> `!claim`) | Click Beacon -> Summon & defeat 2 Lv-50 Hssiss Horrors |

* **Party-Shared:** If **any player currently in your `711kor` party/shard** holds that Echo in `players.json`, interacting with the Beacon offers **"Channel `<Player>`'s Echo -> Light Beacon"** immediately with zero extra trash waves!
* **Anti-Skip Seal:** Clicking the **Shattered Mirror Shrine** before `4/4` Beacons are lit refuses to summon and tells you which Echoes are still dormant.

### Step 2: Execute the **Twin Polarity Ritual** (`2+` Players Required)

Once `4/4` Beacons burn bright, interact with the **Shattered Mirror Shrine (`fp_rev_mirror`)** -> **"1. Strike Mirror -> Begin Twin Ritual"**:

1. Two opposing polarity pads appear `~5.0m` apart across the chamber plus an outer perimeter warning ring (`5.5s` timer):
   * **Left Pad (Cyan/Green Soak):** Light Side Polarity (`rev_ritual_light`, `2.2m` radius)
   * **Right Pad (Red Hazard Circle):** Dark Side Polarity (`rev_ritual_dark`, `2.2m` radius)
2. **Simultaneous Hold Requirement:** At least **1 Hero MUST stand inside the Left Cyan Pad** AND **1 Hero MUST stand inside the Right Red Pad** when the `5.5s` timer finishes! *(One hero cannot occupy both pads at once.)*
3. **If Failed (`Light=0` or `Dark=0`):** The Mirror resets cleanly to Stage 1 (`Beacons stay lit (4/4)`—just reposition and strike the Mirror again).
4. **If Passed:** The Mirror shatters, a **galaxy-wide `[WORLD EVENT]`** broadcasts across every planet shard, and **Stage 3 Phase 1** begins!

### Step 3: Fight Phase 1 — **Split Soul (BOTH Revans Live Simultaneously)**

Both halves manifest side-by-side at **Level 50**:
* **Darth Revan — Dark Lord of the Sith** *(East/Right, masked dark cloak)* -> casts **Dark Storm (`circle`)** targeting players.
* **Revan the Prodigal Knight — Light Master** *(West/Left, Jedi Council robes)* -> casts **Blinding Light Surge (`ring` + `soak`)**.
* **CRITICAL MECHANIC — Fractured Balance (`20%` HP Tether):**  
  Assign half your DPS to **Darth Revan** and half to **Prodigal Revan**. Whenever their remaining HP percentages drift more than **`20%` apart**, **Force Equalization** fires (`12s` CD): it blasts the entire raid for `320` AoE damage and **heals the lower-HP Revan `+2500 HP`**!

### Step 4: Fight Phase 2 — **Convergence: *Revan Reborn***

When **BOTH Twin Revans drop to `<= 25% HP`** (or one dies while the other is `<= 35% HP`), they converge into **Revan Reborn — Master of Light & Dark** (`n_darthrevan002` / `revan_fake`, `80% DR` Force Ward, `[WORLD EVENT]` broadcast):

1. Two Resonance Pylons spawn on the dais flanks:
   * **Revan Light Resonance Pylon (`fp_rev_light`)**
   * **Revan Dark Crucible Pylon (`fp_rev_dark`)**
2. Interact with a Pylon to deal **`-3500` backlash damage** and **Shatter Revan Reborn's Force Ward (`12s`)**.
3. Dodge accelerated `6.5s` cycles of **Force Storm (`circle`)**, **Reborn Saber Arc (`cone`)**, and **Unity Crucible (`soak`, strict `2+` players or `+2500` boss heal + `650` AoE wipe pulse)**.

### Apex Twin-Revan Loot Table
* `+15,000 XP`, `+12,000 cr`, Galaxy-wide `[WORLD EVENT]` victory announcement
* **`g_a_mstrrobe06` & `g_a_mstrrobe07`** *(Twin Revan Light & Dark Master Robes)*
* **`g_w_lghtsbr06`**, **`g_w_sbrcrstl18` *(Mantle of the Force)***, **`g_w_sbrcrstl19` *(Heart of the Guardian)***

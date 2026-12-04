# Getting Started, Travel & HoloChat Controls

## 1. Choosing Your Starting World

When you join a server for the first time, use the interactive Starting World menu or type `!origin` in chat:

* **KotOR I Starting Hubs:**
  * `tar_m02aa` — **Taris (Upper City Promenade)** *(Mercenary / Swoop)*
  * `danm13` — **Dantooine (Jedi Enclave)** *(Jedi / Republic)*
  * `korr_m33aa` — **Korriban (Dreshdae Spaceport)** *(Sith / Dark Side)*
  * `tat_m17aa` — **Tatooine (Anchorhead Spaceport)** *(Bounty Guild / Czerka)*
  * `manm26aa` — **Manaan (Ahto West Plaza)** *(Republic / GenoHaradan)*
* **KotOR II Starting Hubs (`combined` / `k2` servers only):**
  * `301nar` — **Nar Shaddaa (Refugee Landing Pad)** *(Smuggler / Exchange / Hunters' Lodge)*
  * `201tel` — **Telos (Citadel Station Promenade)** *(Republic Restoration)*
  * `401dxn` — **Dxun (Jungle & Mandalorian Outpost)** *(Mandalorian Clans)*

Once chosen, your origin is saved to your character vault (`!origin` locks in).

---

## 2. How Travel Works (The Ebon Hawk Rule)

You **cannot teleport across planets** from the middle of a dungeon or desert:
1. Travel within your current planet using local transit terminals or `!travel <local_zone_id>`.
2. Return to your planet's **Spaceport** (`manm26aa`, `tat_m17aa`, `danm13`, `korr_m33aa`, `tar_m02aa`, `kas_m22aa`, `unk_m41aa`, `liv_m99aa`, `301nar`, `201tel`, `401dxn`, `501ond`).
3. Board the **Ebon Hawk** (`!board` or click the Boarding Hatch). Each Solo player or Party gets their own **instanced Ebon Hawk** (`Party Leader` steers).
4. Inside the Ebon Hawk, interact with the **Galaxy Map Console** to plot a course (Planets, K2 Worlds, Flashpoints, or Lv-50 Endgame Raids), then walk down the **Boarding Ramp** to land together!

---

## 3. HoloChat, Safe Zones & Keybinds

* **`Enter` or `/`:** Focus HoloChat input box
* **`Tab` (while typing):** Cycle channels (`Global`, `Planet`, `Local`, `Party`, `Combat`, `Server`)
* **`Ctrl+H`:** Show / hide HoloChat panel
* **`Sanctuary` / City Spaceports (`[SANCTUARY - SAFE ZONE]`):**
  * Forced peace (no open-world PvP inside Safe Zones).
  * `!rest` heals you to full HP/FP at the hub plaza and packs a spare Medpac (`30s` cooldown).

---

## 4. Alignment & Open-World PvP

* **Jedi Order vs. Sith Academy** have permanent faction war status outside Sanctuaries.
* **Unaffiliated / Neutral players** are PvE-safe by default until opting into open-world PvP via `!pvp align` or `!pvp ffa`.
* Use `!peace` to clear voluntary FFA PvP once out of combat.

---

## 5. Complete Player Chat Command Reference

| Command | Effect |
|---|---|
| `!help` | Print command summary in chat |
| `!menu` / `!comlink` | Open the **Galactic Comlink** UI menu (Vendor, Bank, Respec/Class, Travel/`!taunt`, Party/Jobs) |
| `!shop [1..5 \| menu]` | Browse 5-tier K1/K2 vendor equipment & consumables (`!shop 1..5` or open Vendor menu) |
| `!buy <code> [qty]` | Purchase gear, medpacs, crystals, or implants for credits |
| `!sell <item\|#> [qty]` | Sell unequipped backpack items for credits (equipped gear protected) |
| `!bank [deposit \| withdraw]` | Store or withdraw credits and items across planets & K1/K2 epochs |
| `!trade <player\|add\|credits\|confirm\|cancel>` | Atomic 2-player credit & item trade |
| `!respec [confirm]` | Reset build to Level 1 while preserving XP & gear for scaling credit fee |
| `!taunt` | Pull aggro from the nearest boss or hostile enemy onto yourself |
| `!guild <create\|invite\|accept\|leave\|kick\|roster>` | Create or manage a persistent Guild (`!g <msg>` for private Guild chat) |
| `/w <player> <msg>` / `!w` / `!r <msg>` | Send a private 1-on-1 Whisper or quick-reply to the last sender |
| `!recap` | Replay your latest combat Death Recap (attacker, damage taken & zone) |
| `!status` | Show level, rank, party, alignment band, PvP K/D, bounty, factions & active boss phase |
| `!origin [zone]` | Pick your starting world (before lock-in) |
| `!zones [filter]` | List zone IDs & planets (e.g., `!zones raid` or `!zones nar`) |
| `!travel <zone>` | Local planet travel, disembark Ebon Hawk, or cross-epoch ferry between Spaceports |
| `!board` | Board your Solo or Party instanced Ebon Hawk from a Spaceport / Raid exit |
| `!flashpoint` | Launch directly into Enclave Siege while aboard the Ebon Hawk |
| `!echoes` | Show which of the 4 Revan Galaxy Echoes (`star_forge`, `ravager`, `malachor`, `rift`) you hold |
| `!party ...` / `!group ...` | Manage co-op party (`create`, `invite <name>`, `accept`, `leave`, `kick`, `status`) |
| `!rally` | Rally nearby/shard party members |
| `!jobs [accept <1..3> \| murder]` | Open the planet Dynamic Job Board or Investigation Mystery Board (`!case` / `!verdict`) |
| `!quest` / `!abandon` | Check active quest objective or abandon a stuck board contract |
| `!boss` / `!where` / `!radar` | Check zone world boss status, compass bearing & distance |
| `!rift` / `!claim` | Spawn or anchor a **Wilderness Relic Rift** (grants `rift` Revan Echo + crystal loot!) |
| `!factions` / `!join <id>` / `!leave <id>` / `!rep` / `!perks` | Browse factions, swear allegiance, leave rivals, inspect reputation ranks & perks |
| `!talk <npc>` / `!ask <msg>` | Converse with a companion or AI traveller NPC |
| `!prestige <key>` | **(`combined`/`k2`, Lv 15+)** Ascend into a KotOR II Prestige Class |
| `!class <key>` / `!jedi` / `!sith` | Advance into Lv 8 classes or request the Jedi/Sith Trial |
| `!tech` / `!spec` / `!commando` / `!hunter` / `!gunslinger` | Shortcut commands for non-Force advanced class specialization |
| `!align <up\|down\|status>` / `!pvp [align\|ffa\|off]` / `!peace` | Adjust alignment or PvP flags |
| `!loot` / `!spawn` | Roll loot / trigger nearby encounter utilities where permitted |
| `!rest` / `!unstuck` | Recover full HP/FP inside Safe Zones, or warp free if stuck in geometry |

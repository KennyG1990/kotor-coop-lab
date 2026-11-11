# Join this KotOR 1 Free Mode campaign

This setup uses **McChaffeeFAF/kotor-coop v0.5.2**, a fan-made replacement engine based on reone. Both players use their own KotOR 1 game data. **Free Mode** gives the joining player their own character; the host owns the shared campaign.

## Host on the prepared PC

Run `Play-KotOR-Coop.cmd` in this project. It launches an explicit isolated game copy in **Free Mode**, on **UDP 27015**, with the KotOR 1 HUD. Start a fresh game or use a save created by this candidate. The host accepts the guest's join request.

The normal launcher enables no debug control ports, auto-skip or test credits. Saves/logs belong to `play/host/`; the later visible demonstration left isolated demo saves there. Launching does not clear those saves. The normal installed game's saves are separate.

## Joining player's PC

1. Have your own installed **KotOR 1**, preferably the English Steam build supported by this project. Both players need matching core game data and the same co-op version.
2. Download [KotOR-Coop-v0.5.2.zip from the official release](https://github.com/McChaffeeFAF/kotor-coop/releases/tag/v0.5.2). Extract it to a separate folder, outside the game's install.
3. Verify its SHA-256: `0e24548823c9e7c7e43816cc33ac2f0c7ce022339bd7fefa3a5e04fd96715e42`.
4. In a terminal in the extracted package folder, launch with your own paths/address:

   ```powershell
   .\engine.exe --game 'C:\path\to\your\swkotor' --hud k1 --coop-mode free --coop-name GuestPlayer --join 'HOST_ADDRESS:27015' --fullscreen 0 --borderless 0
   ```

5. Complete the guest character creator on the first join. Keep the same `--coop-name` and runtime folder for later sessions so the candidate can recover that guest's saved character.

You can also use the package launcher after configuring `game`, `hud=k1`, `coop-mode=free` and `coop-name` in its `reone.cfg`. Avoid silently accepting its default Story Mode: that mode controls companions.

## Internet hosting status

The host must be reachable on **UDP 27015**. On the prepared host PC, the explicitly approved Windows Firewall rule is applied and verified for the isolated host executable only, on Private/Public profiles. Router forwarding and tunnels are unchanged. Local paired testing and the firewall rule do not establish outside reachability.

Neither selected release supplies a ready-to-use Steam relay. An optional join-code service in the source is separate infrastructure, not something this preparation deployed. Do not assume sharing an IP address will work before a real outside connection is checked.

## Validation limits

This is an alpha candidate. Tests here are scripted local game clients, not an ordinary two-person playthrough. A complete campaign, long sessions, internet reachability, and compatibility with arbitrary graphics/content mods remain unverified. The copied baseline omits the host's Vortex graphics overrides and ReShade; its remaining data was copied from an already modified installation and is not certified stock content.

The separate ChristopherVR native-engine beta was installed only in a disposable copy; its Steam executable stopped at `Application load error 5:0000065434` before the plugin ran. That error is not evidence that this replacement engine failed.

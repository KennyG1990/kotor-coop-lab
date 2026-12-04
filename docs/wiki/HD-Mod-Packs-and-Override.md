# HD Character Mod Packs & `override/` Compatibility Guide

**KotOR: Unscripted** does **not** bundle any third-party Nexus Mods artwork or meshes (`override/` stays clean in official releases). However, players can drop community HD head, robe, armor, normal/material maps, and texture packs straight into the game directory and the co-op engine will automatically render them cleanly:

## Recommended Folder Layout

1. **`<GameDir>/override/` (Standard KotOR HD Packs)**
   - Supports high-poly `.mdl` / `.mdx` character heads/bodies, 2K/4K `.tga` and `.dds` (DXT1/DXT5/BC5/BC7) textures, and `.txi` shader hints.
   - Because KotOR: Unscripted clients run with **`--enhanced 1 --anisofilter 4`** (`16x` anisotropic filtering + SMAA + ACES tone mapping + GTAO + Bloom + SaberFX), detailed robes and metallic armor trims remain crisp at grazing angles.
2. **`<EngineDir>/enhanced_textures/` (Surface Detail Normal & Material Maps)**
   - Drop `<texture_name>_n.tga` / `.dds` (tangent-space normal map) and `<texture_name>_m.tga` / `.dds` (specular/roughness map) here when `CB_NORMALMAPS` is enabled (`1` by default in `usersettings.cpp`).

## Alpha Hair & Silhouette Tips
- Hair card textures using 1-bit/soft alpha cutouts automatically go through `f_pbr_opaqmodel.glsl`'s hashed alpha test (`FEATURE_HASHEDALPHATEST`) or weighted OIT (`f_oit_model.glsl`), preventing solid black hair halos around modded heads.
- For best clarity on HD packs, set Texture Quality (`optgraphicsadv`) to High and keep Anisotropic Filtering at `4` (`16x`, default in `sandbox_client.py`).

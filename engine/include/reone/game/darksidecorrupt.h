/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "reone/game/species.h"

namespace reone {

namespace graphics {
class Texture;
}

namespace game {

enum class CorruptionRegion : uint8_t {
    Skin = 0,
    Eyelid = 1,
    Eyeball = 2,
    Portrait = 3,
};

/**
 * Pure CPU RGBA8 translator applying species skin/fur palette shifting and
 * KotOR-style Dark Side corruption (pallor/matted fur, capillary veins,
 * bruised eyelids, and Sith yellow-amber or Chiss crimson iris glowing).
 */
void transformSpeciesAndDarkSideRgba(
    std::vector<uint8_t> &rgba,
    int width,
    int height,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored);

/**
 * Decodes `source` (DXT1/DXT5/RGB8/RGBA8/BGR8/BGRA8) to RGBA8, runs
 * `transformSpeciesAndDarkSideRgba`, and uploads a new GPU texture named
 * `syntheticName` (owned by the caller's Creature so GL lifetimes stay scoped).
 */
std::shared_ptr<graphics::Texture> synthesizeSpeciesTexture(
    const graphics::Texture &source,
    const std::string &syntheticName,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored);

} // namespace game

} // namespace reone

/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#pragma once

#include <string>

#include <glm/mat4x4.hpp>

namespace reone {

namespace scene {

class ModelSceneNode;

struct HipStowResult {
    std::string boneName;
    glm::mat4 localTransform {1.0f};
    float lateralOffset {0.195f};
    bool valid {false};
};

/**
 * Returns true if \p nodeName identifies a KotOR II flowing robe/skirt/cape
 * mesh or bone that must be excluded when measuring rigid pelvis width for
 * hip-stowed saber holsters (KJK-T2-2B).
 */
bool isRobeSkirtExcludedNodeName(const std::string &nodeName);

/**
 * Measures the lateral hip half-width in character rest space around \p hipBoneName,
 * excluding dangly meshes and K2 skirt/cape nodes, returning a clamped offset in
 * metres so hilts sit flush along the hip without clipping or floating.
 */
float computeHipLateralOffset(
    const ModelSceneNode &bodyModel,
    const std::string &hipBoneName,
    float minOffset = 0.14f,
    float maxOffset = 0.28f);

/**
 * Computes the hip holster bone name and bone-local transform for an unignited
 * lightsaber hilt on \p bodyModel.
 */
HipStowResult computeHipStowTransform(
    const ModelSceneNode &bodyModel,
    bool isLeftHand,
    bool isDoubleBladed);

} // namespace scene

} // namespace reone

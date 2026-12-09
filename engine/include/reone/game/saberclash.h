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

#include <cstdint>
#include <vector>

#include <glm/vec3.hpp>

namespace reone {

namespace scene {

class ModelSceneNode;

} // namespace scene

namespace game {

class Creature;

struct SaberBladeSegment {
    glm::vec3 hilt {0.0f};
    glm::vec3 tip {0.0f};
    glm::vec3 color {0.65f, 0.85f, 1.0f};
    bool doubleBladed {false};
    bool offHand {false};
};

struct SegmentClosestResult {
    glm::vec3 pointA {0.0f};
    glm::vec3 pointB {0.0f};
    glm::vec3 midpoint {0.0f};
    glm::vec3 clashNormal {0.0f, 0.0f, 1.0f};
    float paramA {0.0f};
    float paramB {0.0f};
    float distance {0.0f};
    bool parallel {false};
};

SegmentClosestResult closestSegmentPoints(
    const glm::vec3 &a0,
    const glm::vec3 &a1,
    const glm::vec3 &b0,
    const glm::vec3 &b1);

glm::vec3 blendClashColors(const glm::vec3 &colorA, const glm::vec3 &colorB);

glm::vec3 extractSaberBladeColor(const scene::ModelSceneNode &weaponModel);

std::vector<SaberBladeSegment> extractCreatureSaberSegments(const Creature &creature);

glm::vec3 computeRicochetDirection(
    const glm::vec3 &incomingDir,
    const glm::vec3 &defenderForward,
    float yawScatterRad,
    float pitchScatterRad);

uint64_t totalSaberClashCount();
void incrementSaberClashCount();
uint64_t totalBoltRicochetCount();
void incrementBoltRicochetCount();
uint64_t totalRedirectShotCount();
void incrementRedirectShotCount();
uint64_t totalWallSlamCount();
void incrementWallSlamCount();

} // namespace game

} // namespace reone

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

#include <glm/vec2.hpp>
#include <glm/vec3.hpp>
#include <glm/trigonometric.hpp>

namespace reone {

namespace game {

namespace hitphysics {

constexpr float kDefaultKnockbackInitialSpeed = 25.0f;
constexpr float kMinKnockbackSpeed = 6.5f;
constexpr float kWallSlamVelocityThreshold = 9.0f;
constexpr float kWallSlamRemainingThreshold = 0.45f;
constexpr float kMaxHitRecoilAngleRad = glm::radians(22.0f);

struct KnockbackState {
    glm::vec2 direction {0.0f};
    float initialDistance {0.0f};
    float remaining {0.0f};
    float initialSpeed {kDefaultKnockbackInitialSpeed};
    float velocity {0.0f};
    bool ignoreObstacles {false};
    bool wallSlammed {false};
};

void initKnockback(
    KnockbackState &state,
    const glm::vec2 &direction,
    float distance,
    bool ignoreObstacles,
    float initialSpeed = kDefaultKnockbackInitialSpeed);

/// Advance one simulation tick (`dt`) using deterministic velocity damping;
/// returns the displacement step length to attempt along `state.direction`.
float stepKnockback(KnockbackState &state, float dt);

/// True when a blocked knockback impact had sufficient residual speed/distance to trigger wall-slam.
bool isWallSlamImpact(const KnockbackState &state);

/// Bounded wall-slam impact damage (`6..24`) derived strictly from impact speed.
int wallSlamDamage(float impactSpeed);

struct HitRecoilSpring {
    glm::vec2 targetAnglesRad {0.0f}; /**< x = pitch, y = roll */
    float timer {0.0f};
    float duration {0.16f};

    void trigger(const glm::vec3 &incomingDirLocal, float strength = 1.0f);
    glm::vec2 sample(float dt);
};

} // namespace hitphysics

} // namespace game

} // namespace reone

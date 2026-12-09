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

#include "reone/game/hitphysics.h"

#include <glm/geometric.hpp>
#include <glm/gtc/constants.hpp>

#include <algorithm>
#include <cmath>

namespace reone {

namespace game {

namespace hitphysics {

void initKnockback(
    KnockbackState &state,
    const glm::vec2 &direction,
    float distance,
    bool ignoreObstacles,
    float initialSpeed) {
    state = KnockbackState {};
    const float len = glm::length(direction);
    if (distance <= 0.0f || len < 1e-4f || !std::isfinite(distance)) {
        return;
    }
    state.direction = direction / len;
    state.initialDistance = distance;
    state.remaining = distance;
    state.initialSpeed = std::max(kMinKnockbackSpeed, initialSpeed);
    state.velocity = state.initialSpeed;
    state.ignoreObstacles = ignoreObstacles;
    state.wallSlammed = false;
}

float stepKnockback(KnockbackState &state, float dt) {
    if (state.remaining <= 0.0f || dt <= 0.0f || !std::isfinite(dt)) {
        state.velocity = 0.0f;
        return 0.0f;
    }
    const float denom = std::max(0.001f, state.initialDistance);
    const float ratio = std::clamp(state.remaining / denom, 0.0f, 1.0f);
    // Ease out velocity as remaining distance drains so Force pushes launch fast and decelerate.
    state.velocity = kMinKnockbackSpeed + (state.initialSpeed - kMinKnockbackSpeed) * ratio;
    return std::min(state.velocity * dt, state.remaining);
}

bool isWallSlamImpact(const KnockbackState &state) {
    return !state.ignoreObstacles &&
           !state.wallSlammed &&
           state.velocity >= kWallSlamVelocityThreshold &&
           state.remaining >= kWallSlamRemainingThreshold;
}

int wallSlamDamage(float impactSpeed) {
    if (!std::isfinite(impactSpeed) || impactSpeed <= 0.0f) {
        return 6;
    }
    return std::clamp(static_cast<int>(std::lround(impactSpeed * 0.9f)), 6, 24);
}

void HitRecoilSpring::trigger(const glm::vec3 &incomingDirLocal, float strength) {
    if (strength <= 0.0f || !std::isfinite(strength)) {
        return;
    }
    glm::vec2 dir2(incomingDirLocal.x, incomingDirLocal.y);
    const float len = glm::length(dir2);
    if (len < 1e-4f || !std::isfinite(len)) {
        dir2 = glm::vec2(0.0f, 1.0f);
    } else {
        dir2 /= len;
    }
    const float baseAngle = glm::radians(11.0f) * std::clamp(strength, 0.25f, 2.0f);
    // Rock away along incoming strike vector: +Y (forward strike) pitches torso back; +X rolls right.
    glm::vec2 delta(-dir2.y * baseAngle, dir2.x * baseAngle * 0.75f);
    if (timer <= 0.0f) {
        targetAnglesRad = delta;
    } else {
        targetAnglesRad += delta;
    }
    const float mag = glm::length(targetAnglesRad);
    if (mag > kMaxHitRecoilAngleRad && mag > 1e-5f) {
        targetAnglesRad *= (kMaxHitRecoilAngleRad / mag);
    }
    timer = std::max(0.05f, duration);
}

glm::vec2 HitRecoilSpring::sample(float dt) {
    if (timer <= 0.0f || duration <= 0.001f) {
        targetAnglesRad = glm::vec2(0.0f);
        timer = 0.0f;
        return glm::vec2(0.0f);
    }
    timer = std::max(0.0f, timer - std::max(0.0f, dt));
    const float remainFrac = timer / duration;
    const float phase = 1.0f - remainFrac;
    const float env = remainFrac * std::sin(phase * glm::pi<float>());
    if (timer <= 0.0f) {
        targetAnglesRad = glm::vec2(0.0f);
    }
    return targetAnglesRad * env;
}

} // namespace hitphysics

} // namespace game

} // namespace reone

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

#include "reone/scene/roomocclusion.h"

#include "reone/graphics/camera.h"

#include <algorithm>
#include <cmath>

namespace reone {

namespace scene {

void RoomOcclusionCuller::setEnabled(bool enabled) {
    if (_enabled == enabled) {
        return;
    }
    _enabled = enabled;
    if (!_enabled) {
        resetVisibility();
    }
}

float RoomOcclusionCuller::computeNearGuardRadius(const graphics::Camera &camera) {
    float fallback = std::max(1.0f, camera.zNear() * 2.5f + 0.5f);
    glm::vec4 cornerClip(1.0f, 1.0f, -1.0f, 1.0f);
    glm::vec4 cornerView = camera.projectionInv() * cornerClip;
    if (std::abs(cornerView.w) > 1e-5f) {
        glm::vec3 xyz = glm::vec3(cornerView) / cornerView.w;
        float len = glm::length(xyz);
        if (std::isfinite(len) && len > 0.0f) {
            return std::max(fallback, len + 0.5f);
        }
    }
    return fallback;
}

bool RoomOcclusionCuller::isNearCameraOrInside(
    const glm::vec3 &camPos,
    float nearGuardRadius,
    const graphics::AABB &worldAabb) {
    if (worldAabb.isDegenerate()) {
        return true;
    }
    const glm::vec3 closest = glm::clamp(camPos, worldAabb.min(), worldAabb.max());
    const glm::vec3 delta = camPos - closest;
    const float radius = std::max(0.0f, nearGuardRadius);
    return glm::dot(delta, delta) <= radius * radius;
}

std::vector<glm::vec4> RoomOcclusionCuller::buildInflatedCorners(
    const graphics::AABB &worldAabb,
    float inflate) {
    std::vector<glm::vec4> out;
    if (worldAabb.isDegenerate()) {
        out.assign(8, glm::vec4(0.0f, 0.0f, 0.0f, 1.0f));
        return out;
    }
    float pad = std::max(0.0f, inflate);
    graphics::AABB expanded(worldAabb.min() - glm::vec3(pad), worldAabb.max() + glm::vec3(pad));
    const auto &corners = expanded.corners();
    out.reserve(corners.size());
    for (const auto &c : corners) {
        out.emplace_back(c, 1.0f);
    }
    return out;
}

void RoomOcclusionCuller::beginFrame(const glm::vec3 &camPos, bool supported) {
    _supported = supported;
    for (auto &[key, entry] : _entries) {
        entry.touchedThisFrame = false;
        entry.queryEligibleThisFrame = false;
    }
    if (!_enabled || !supported) {
        resetVisibility();
        return;
    }
    if (_hasLastCamPos && glm::distance(camPos, _lastCamPos) > kRoomOcclusionCameraJumpResetDist) {
        resetVisibility();
    }
    _lastCamPos = camPos;
    _hasLastCamPos = true;
}

void RoomOcclusionCuller::recordQueryResult(const void *roomKey, bool anySamplesPassed) {
    auto it = _entries.find(roomKey);
    if (it == _entries.end()) {
        return;
    }
    it->second.queryPending = false;
    ++_queriesCompleted;
    if (anySamplesPassed) {
        it->second.occludedStreak = 0;
        it->second.occluded = false;
    } else {
        ++it->second.occludedStreak;
        if (it->second.occludedStreak >= kRoomOcclusionHysteresisFrames) {
            it->second.occluded = true;
        }
    }
}

bool RoomOcclusionCuller::evaluateRoom(
    const void *roomKey,
    const graphics::AABB &worldAabb,
    const glm::vec3 &camPos,
    float nearGuardRadius,
    bool inFrustum,
    bool supported) {
    auto &entry = _entries[roomKey];
    entry.touchedThisFrame = true;
    entry.worldAabb = worldAabb;

    if (!inFrustum || !_enabled || !supported || isNearCameraOrInside(camPos, nearGuardRadius, worldAabb)) {
        entry.occludedStreak = 0;
        entry.occluded = false;
        entry.queryEligibleThisFrame = false;
        return false;
    }

    entry.queryEligibleThisFrame = true;
    return entry.occluded;
}

void RoomOcclusionCuller::markQueryIssued(const void *roomKey) {
    auto it = _entries.find(roomKey);
    if (it == _entries.end()) {
        return;
    }
    it->second.queryPending = true;
    ++_queriesIssued;
}

void RoomOcclusionCuller::removeRoom(const void *roomKey, const std::function<void(uint32_t)> &deleteQuery) {
    auto it = _entries.find(roomKey);
    if (it == _entries.end()) {
        return;
    }
    if (it->second.queryId != 0 && deleteQuery) {
        deleteQuery(it->second.queryId);
    }
    _entries.erase(it);
}

void RoomOcclusionCuller::clear(const std::function<void(uint32_t)> &deleteQuery) {
    if (deleteQuery) {
        for (const auto &[key, entry] : _entries) {
            if (entry.queryId != 0) {
                deleteQuery(entry.queryId);
            }
        }
    }
    _entries.clear();
    _hasLastCamPos = false;
    _queriesIssued = 0;
    _queriesCompleted = 0;
}

void RoomOcclusionCuller::resetVisibility() {
    for (auto &[key, entry] : _entries) {
        entry.occludedStreak = 0;
        entry.occluded = false;
    }
}

RoomOcclusionStats RoomOcclusionCuller::stats() const {
    RoomOcclusionStats s;
    s.enabled = _enabled;
    s.supported = _supported;
    s.roomsTracked = _entries.size();
    s.queriesIssued = _queriesIssued;
    s.queriesCompleted = _queriesCompleted;
    for (const auto &[key, entry] : _entries) {
        if (entry.queryEligibleThisFrame) {
            ++s.roomsQueried;
        }
        if (entry.occluded && entry.touchedThisFrame) {
            ++s.roomsCulled;
        }
    }
    return s;
}

} // namespace scene

} // namespace reone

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

#include "reone/graphics/aabb.h"

namespace reone {

namespace graphics {

class Camera;

} // namespace graphics

namespace scene {

static constexpr int kRoomOcclusionHysteresisFrames = 15;
static constexpr float kRoomOcclusionBoxInflate = 0.05f;
static constexpr float kRoomOcclusionCameraJumpResetDist = 10.0f;

struct RoomOcclusionEntry {
    uint32_t queryId {0};
    bool queryPending {false};
    int occludedStreak {0};
    bool occluded {false};
    bool touchedThisFrame {false};
    bool queryEligibleThisFrame {false};
    graphics::AABB worldAabb;
};

struct RoomOcclusionStats {
    bool enabled {true};
    bool supported {false};
    size_t roomsTracked {0};
    size_t roomsQueried {0};
    size_t roomsCulled {0};
    uint64_t queriesIssued {0};
    uint64_t queriesCompleted {0};
};

/**
 * Pure GL-free 15-frame hysteresis state machine for hardware room AABB
 * occlusion queries (KJK-T2-4B).
 */
class RoomOcclusionCuller {
public:
    bool isEnabled() const { return _enabled; }
    void setEnabled(bool enabled);

    static float computeNearGuardRadius(const graphics::Camera &camera);

    static bool isNearCameraOrInside(
        const glm::vec3 &camPos,
        float nearGuardRadius,
        const graphics::AABB &worldAabb);

    static std::vector<glm::vec4> buildInflatedCorners(
        const graphics::AABB &worldAabb,
        float inflate = kRoomOcclusionBoxInflate);

    void beginFrame(const glm::vec3 &camPos, bool supported);

    void recordQueryResult(const void *roomKey, bool anySamplesPassed);

    /**
     * Evaluate whether `roomKey` should be occlusion-culled on this frame.
     * Always returns false (visible) if not in frustum, disabled, unsupported,
     * degenerate, or containing/touching the camera near guard sphere.
     */
    bool evaluateRoom(
        const void *roomKey,
        const graphics::AABB &worldAabb,
        const glm::vec3 &camPos,
        float nearGuardRadius,
        bool inFrustum,
        bool supported);

    void markQueryIssued(const void *roomKey);

    std::unordered_map<const void *, RoomOcclusionEntry> &entries() { return _entries; }
    const std::unordered_map<const void *, RoomOcclusionEntry> &entries() const { return _entries; }

    void removeRoom(const void *roomKey, const std::function<void(uint32_t)> &deleteQuery);
    void clear(const std::function<void(uint32_t)> &deleteQuery);
    void resetVisibility();

    RoomOcclusionStats stats() const;

private:
    bool _enabled {true};
    bool _supported {false};
    bool _hasLastCamPos {false};
    glm::vec3 _lastCamPos {0.0f};
    uint64_t _queriesIssued {0};
    uint64_t _queriesCompleted {0};
    std::unordered_map<const void *, RoomOcclusionEntry> _entries;
};

} // namespace scene

} // namespace reone

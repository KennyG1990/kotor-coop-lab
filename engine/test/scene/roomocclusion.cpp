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

#include <gtest/gtest.h>

#include "reone/graphics/camera/perspective.h"
#include "reone/scene/roomocclusion.h"

#include <cmath>

using namespace reone;
using namespace reone::graphics;
using namespace reone::scene;

namespace {

TEST(RoomOcclusionTest, CullsOnlyAfterFifteenConsecutiveOccludedFramesAndUnhidesImmediately) {
    RoomOcclusionCuller culler;
    int fakeRoom = 1;
    const void *roomKey = &fakeRoom;
    const AABB roomBox({10.0f, 10.0f, 0.0f}, {20.0f, 20.0f, 5.0f});
    const glm::vec3 camPos(0.0f, 0.0f, 1.5f);
    const float nearGuard = 1.5f;

    for (int f = 0; f < kRoomOcclusionHysteresisFrames - 1; ++f) {
        culler.beginFrame(camPos, true);
        EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, camPos, nearGuard, true, true));
        culler.entries()[roomKey].queryId = 42;
        culler.markQueryIssued(roomKey);
        culler.recordQueryResult(roomKey, false);
        EXPECT_FALSE(culler.entries()[roomKey].occluded);
    }

    // Before 15th frame evaluation: still visible (`occludedStreak == 14`).
    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, camPos, nearGuard, true, true));
    culler.markQueryIssued(roomKey);
    culler.recordQueryResult(roomKey, false);

    // Next frame evaluation sees `occludedStreak == 15` -> occluded.
    culler.beginFrame(camPos, true);
    EXPECT_TRUE(culler.evaluateRoom(roomKey, roomBox, camPos, nearGuard, true, true));
    EXPECT_EQ(1u, culler.stats().roomsCulled);

    // First visible sample clears `occluded` immediately and requires another 15 occluded frames.
    culler.markQueryIssued(roomKey);
    culler.recordQueryResult(roomKey, true);
    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, camPos, nearGuard, true, true));
    EXPECT_EQ(0u, culler.stats().roomsCulled);

    culler.markQueryIssued(roomKey);
    culler.recordQueryResult(roomKey, false);
    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, camPos, nearGuard, true, true));
}

TEST(RoomOcclusionTest, NeverCullsCameraRoomOrNearPlaneIntersection) {
    RoomOcclusionCuller culler;
    int insideRoom = 1;
    int nearRoom = 2;
    const AABB insideBox({-5.0f, -5.0f, 0.0f}, {5.0f, 5.0f, 4.0f});
    const AABB nearBox({1.2f, -2.0f, 0.0f}, {8.0f, 2.0f, 4.0f});
    const glm::vec3 camPos(0.0f, 0.0f, 1.5f);
    const float nearGuard = 1.5f;

    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(&insideRoom, insideBox, camPos, nearGuard, true, true));
    EXPECT_FALSE(culler.entries()[&insideRoom].queryEligibleThisFrame);

    EXPECT_FALSE(culler.evaluateRoom(&nearRoom, nearBox, camPos, nearGuard, true, true));
    EXPECT_FALSE(culler.entries()[&nearRoom].queryEligibleThisFrame);

    // Even if manually seeded with occluded state, proximity resets streak & keeps visible.
    culler.entries()[&nearRoom].occluded = true;
    culler.entries()[&nearRoom].occludedStreak = kRoomOcclusionHysteresisFrames;
    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(&nearRoom, nearBox, camPos, nearGuard, true, true));
    EXPECT_EQ(0, culler.entries()[&nearRoom].occludedStreak);
}

TEST(RoomOcclusionTest, ResetsOnFrustumExitTeleportDisableUnsupportedAndDegenerateBox) {
    RoomOcclusionCuller culler;
    int fakeRoom = 1;
    const void *roomKey = &fakeRoom;
    const AABB roomBox({20.0f, 20.0f, 0.0f}, {30.0f, 30.0f, 4.0f});
    const glm::vec3 camPos(0.0f, 0.0f, 1.5f);

    for (int f = 0; f < kRoomOcclusionHysteresisFrames; ++f) {
        culler.beginFrame(camPos, true);
        culler.evaluateRoom(roomKey, roomBox, camPos, 1.2f, true, true);
        culler.markQueryIssued(roomKey);
        culler.recordQueryResult(roomKey, false);
    }
    culler.beginFrame(camPos, true);
    EXPECT_TRUE(culler.evaluateRoom(roomKey, roomBox, camPos, 1.2f, true, true));

    // Leaving frustum resets streak immediately.
    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, camPos, 1.2f, false, true));
    culler.beginFrame(camPos, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, camPos, 1.2f, true, true));

    // Re-cull then trigger camera jump > kRoomOcclusionCameraJumpResetDist.
    for (int f = 0; f < kRoomOcclusionHysteresisFrames; ++f) {
        culler.beginFrame(camPos, true);
        culler.evaluateRoom(roomKey, roomBox, camPos, 1.2f, true, true);
        culler.markQueryIssued(roomKey);
        culler.recordQueryResult(roomKey, false);
    }
    const glm::vec3 teleportedCam(0.0f, 15.0f, 1.5f);
    culler.beginFrame(teleportedCam, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, teleportedCam, 1.2f, true, true));

    // Unsupported GPU queries and setEnabled(false) always degrade to visible.
    culler.entries()[roomKey].occluded = true;
    culler.beginFrame(teleportedCam, false);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, teleportedCam, 1.2f, true, false));

    culler.beginFrame(teleportedCam, true);
    culler.entries()[roomKey].occluded = true;
    culler.setEnabled(false);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, roomBox, teleportedCam, 1.2f, true, true));
    culler.setEnabled(true);

    // Degenerate AABB stays visible and does not request GPU queries.
    culler.beginFrame(teleportedCam, true);
    EXPECT_FALSE(culler.evaluateRoom(roomKey, AABB(), teleportedCam, 1.2f, true, true));
    EXPECT_FALSE(culler.entries()[roomKey].queryEligibleThisFrame);
}

TEST(RoomOcclusionTest, RemoveAndClearReleaseAllQueryIdsAndGeometryHelpersHold) {
    RoomOcclusionCuller culler;
    int r1 = 1;
    int r2 = 2;
    const AABB box({10.0f, 10.0f, 0.0f}, {12.0f, 12.0f, 2.0f});

    culler.beginFrame({0.0f, 0.0f, 0.0f}, true);
    culler.evaluateRoom(&r1, box, {0.0f, 0.0f, 0.0f}, 1.0f, true, true);
    culler.evaluateRoom(&r2, box, {0.0f, 0.0f, 0.0f}, 1.0f, true, true);
    culler.entries()[&r1].queryId = 101;
    culler.entries()[&r2].queryId = 202;

    std::vector<uint32_t> freed;
    auto deleter = [&freed](uint32_t id) { freed.push_back(id); };
    culler.removeRoom(&r1, deleter);
    ASSERT_EQ(1u, freed.size());
    EXPECT_EQ(101u, freed[0]);

    culler.clear(deleter);
    ASSERT_EQ(2u, freed.size());
    EXPECT_EQ(202u, freed[1]);
    EXPECT_EQ(0u, culler.stats().roomsTracked);

    auto corners = RoomOcclusionCuller::buildInflatedCorners(box, 0.05f);
    ASSERT_EQ(8u, corners.size());
    for (const auto &c : corners) {
        EXPECT_TRUE(std::isfinite(c.x) && std::isfinite(c.y) && std::isfinite(c.z));
        EXPECT_FLOAT_EQ(1.0f, c.w);
    }
    EXPECT_FLOAT_EQ(9.95f, corners[0].x);
    EXPECT_FLOAT_EQ(12.05f, corners[7].x);

    PerspectiveCamera cam;
    cam.setProjection(glm::radians(60.0f), 16.0f / 9.0f, 0.25f, 2500.0f);
    float guard = RoomOcclusionCuller::computeNearGuardRadius(cam);
    EXPECT_GT(guard, 1.0f);
    EXPECT_TRUE(std::isfinite(guard));
}

} // namespace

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

#include <cmath>

#include "reone/game/saberclash.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/model.h"
#include "reone/system/threadutil.h"

#include "../fixtures/audio.h"
#include "../fixtures/graphics.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

using namespace reone;
using namespace reone::audio;
using namespace reone::game;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::scene;

TEST(SaberClashTest, ClosestSegmentPointsCrossingSkewParallelDegenerate) {
    // 1. Exact crossing segments at (0.5, 0, 1.0)
    auto cross = closestSegmentPoints(
        {0.0f, 0.0f, 1.0f}, {1.0f, 0.0f, 1.0f},
        {0.5f, -0.5f, 1.0f}, {0.5f, 0.5f, 1.0f});
    EXPECT_FALSE(cross.parallel);
    EXPECT_NEAR(cross.distance, 0.0f, 1e-5f);
    EXPECT_NEAR(cross.midpoint.x, 0.5f, 1e-5f);
    EXPECT_NEAR(cross.midpoint.y, 0.0f, 1e-5f);
    EXPECT_NEAR(cross.midpoint.z, 1.0f, 1e-5f);

    // 2. Skew orthogonal segments separated by 0.25 in Z
    auto skew = closestSegmentPoints(
        {0.0f, 0.0f, 1.0f}, {2.0f, 0.0f, 1.0f},
        {1.0f, -1.0f, 1.25f}, {1.0f, 1.0f, 1.25f});
    EXPECT_NEAR(skew.distance, 0.25f, 1e-5f);
    EXPECT_NEAR(skew.midpoint.x, 1.0f, 1e-5f);
    EXPECT_NEAR(skew.midpoint.y, 0.0f, 1e-5f);
    EXPECT_NEAR(skew.midpoint.z, 1.125f, 1e-5f);

    // 3. Parallel overlapping segments (|cross| == 0): no NaN, midpoint stays in overlap
    auto parallel = closestSegmentPoints(
        {0.0f, 0.0f, 1.0f}, {1.0f, 0.0f, 1.0f},
        {0.2f, 0.2f, 1.0f}, {0.8f, 0.2f, 1.0f});
    EXPECT_TRUE(parallel.parallel);
    EXPECT_TRUE(std::isfinite(parallel.midpoint.x) && std::isfinite(parallel.clashNormal.z));
    EXPECT_NEAR(parallel.distance, 0.2f, 1e-5f);
    EXPECT_NEAR(parallel.midpoint.x, 0.5f, 1e-4f);

    // 4. Clamped endpoints + degenerate zero-length segment safety
    auto clamped = closestSegmentPoints(
        {0.0f, 0.0f, 0.0f}, {1.0f, 0.0f, 0.0f},
        {2.0f, 0.0f, 0.0f}, {2.0f, 1.0f, 0.0f});
    EXPECT_NEAR(clamped.distance, 1.0f, 1e-5f);

    auto degen = closestSegmentPoints(
        {1.0f, 2.0f, 3.0f}, {1.0f, 2.0f, 3.0f},
        {1.0f, 2.0f, 3.0f}, {1.0f, 2.0f, 3.0f});
    EXPECT_NEAR(degen.distance, 0.0f, 1e-5f);
    EXPECT_TRUE(std::isfinite(degen.clashNormal.z));
}

TEST(SaberClashTest, TransientPointLightPoolCapAndObjectLightsInjection) {
    markMainThread();
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();
    SceneGraph scene("test", pipelineFactory, graphicsOpt, graphicsModule.services(), audioModule.services(), resourceModule.services());

    auto rootNode = std::make_shared<ModelNode>(0, "duelist", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    Model duelistModel("duelist", MdlClassification::character, rootNode, {}, "", 1.0f);
    duelistModel.init();
    auto duelist = scene.newModel(duelistModel, ModelUsage::Creature);
    duelist->setLocalTransform(glm::mat4(1.0f));
    scene.addRoot(duelist);

    // Insert 10 transient lights; pool must remain bounded at 8.
    for (int i = 0; i < 10; ++i) {
        scene.addTransientPointLight({0.5f, 0.5f, 1.2f}, {1.0f, 0.6f, 0.4f}, 5.5f, 2.4f, 0.12f);
    }
    EXPECT_EQ(scene.transientPointLightCount(), 8u);

    // Must immediately illuminate dynamic character model with nonzero frame-1 intensity.
    scene.updateObjectLighting(0.0f);
    ASSERT_TRUE(duelist->hasObjectLights());
    ASSERT_FALSE(duelist->objectLights().empty());
    EXPECT_GT(duelist->objectLights().front().color.r, 0.5f);

    // Expire cleanly after 0.12s duration.
    scene.updatePresentation(0.13f);
    EXPECT_EQ(scene.transientPointLightCount(), 0u);
}

TEST(SaberClashTest, RicochetDirectionHemisphereAndNaNSafety) {
    const glm::vec3 incoming = glm::normalize(glm::vec3(1.0f, 0.0f, 0.0f));
    const glm::vec3 defenderFwd(-1.0f, 0.0f, 0.0f);
    const glm::vec3 dir = computeRicochetDirection(incoming, defenderFwd, 0.3f, 0.1f);
    EXPECT_NEAR(glm::length(dir), 1.0f, 1e-4f);
    EXPECT_LT(glm::dot(dir, incoming), 0.0f);

    const glm::vec3 safe = computeRicochetDirection(glm::vec3(0.0f), glm::vec3(0.0f), 0.0f, 0.0f);
    EXPECT_NEAR(glm::length(safe), 1.0f, 1e-4f);
    EXPECT_TRUE(std::isfinite(safe.x) && std::isfinite(safe.y) && std::isfinite(safe.z));
}

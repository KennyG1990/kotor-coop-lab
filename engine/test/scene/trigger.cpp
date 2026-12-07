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

#include "reone/game/game.h"
#include "reone/game/object/trigger.h"
#include "reone/graphics/options.h"
#include "reone/graphics/walkmesh.h"
#include "reone/resource/gff.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/trigger.h"
#include "reone/scene/node/walkmesh.h"
#include "reone/system/threadutil.h"

#include "../fixtures/audio.h"
#include "../fixtures/engine.h"
#include "../fixtures/graphics.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

using namespace reone;
using namespace reone::audio;
using namespace reone::game;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::scene;

using testing::_;
using testing::NiceMock;
using testing::Return;
using testing::ReturnRef;

namespace {

std::shared_ptr<Gff> makeTriggerGff(float zPos, const std::vector<glm::vec3> &poly) {
    std::vector<std::shared_ptr<Gff>> pts;
    pts.reserve(poly.size());
    for (const auto &p : poly) {
        pts.push_back(Gff::Builder()
                          .field(Gff::Field::newFloat("PointX", p.x))
                          .field(Gff::Field::newFloat("PointY", p.y))
                          .field(Gff::Field::newFloat("PointZ", p.z))
                          .build());
    }
    return Gff::Builder()
        .type(0)
        .field(Gff::Field::newCExoString("Tag", "test_trigger"))
        .field(Gff::Field::newFloat("XPosition", 0.0f))
        .field(Gff::Field::newFloat("YPosition", 0.0f))
        .field(Gff::Field::newFloat("ZPosition", zPos))
        .field(Gff::Field::newList("Geometry", std::move(pts)))
        .build();
}

TEST(TriggerSceneNode, Q0023_concave_u_shape_excludes_notch_and_handles_degenerate_polys) {
    NiceMock<MockSceneGraph> sceneGraph;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();

    // Concave U-shape spanning [0, 6] x [0, 6] with an open notch in [2, 4] x [2, 6].
    std::vector<glm::vec3> uShape {
        {0.0f, 0.0f, 0.0f},
        {6.0f, 0.0f, 0.0f},
        {6.0f, 6.0f, 0.0f},
        {4.0f, 6.0f, 0.0f},
        {4.0f, 2.0f, 0.0f},
        {2.0f, 2.0f, 0.0f},
        {2.0f, 6.0f, 0.0f},
        {0.0f, 6.0f, 0.0f},
    };
    TriggerSceneNode node(
        uShape,
        sceneGraph,
        graphicsModule.services(),
        audioModule.services(),
        resourceModule.services());
    node.setLocalTransform(glm::mat4(1.0f));

    // Inside left arm, bottom bar, right arm.
    EXPECT_TRUE(node.isIn(glm::vec2(1.0f, 4.0f)));
    EXPECT_TRUE(node.isIn(glm::vec2(3.0f, 1.0f)));
    EXPECT_TRUE(node.isIn(glm::vec2(5.0f, 4.0f)));

    // Inside concave notch and outside polygon bounds.
    EXPECT_FALSE(node.isIn(glm::vec2(3.0f, 4.0f)));
    EXPECT_FALSE(node.isIn(glm::vec2(-1.0f, 3.0f)));
    EXPECT_FALSE(node.isIn(glm::vec2(7.0f, 3.0f)));

    // Degenerate polygons (< 3 vertices) never crash or return true.
    TriggerSceneNode emptyNode(
        std::vector<glm::vec3> {},
        sceneGraph,
        graphicsModule.services(),
        audioModule.services(),
        resourceModule.services());
    emptyNode.init();
    EXPECT_FALSE(emptyNode.isIn(glm::vec2(0.0f, 0.0f)));

    TriggerSceneNode lineNode(
        std::vector<glm::vec3> {{0.0f, 0.0f, 0.0f}, {1.0f, 0.0f, 0.0f}},
        sceneGraph,
        graphicsModule.services(),
        audioModule.services(),
        resourceModule.services());
    EXPECT_FALSE(lineNode.isIn(glm::vec2(0.5f, 0.0f)));
}

TEST(SceneGraphWalkable, Q0024_walkable_elevations_at_returns_sorted_deduplicated_floors) {
    markMainThread();
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    graphicsModule.init();
    audioModule.init();
    resourceModule.init();

    SceneGraph graph("test", pipelineFactory, graphicsOpt, graphicsModule.services(), audioModule.services(), resourceModule.services());
    graph.setWalkableSurfaces({1});

    Walkmesh walkmesh;
    walkmesh.vertices = {
        {0.0f, 0.0f, 0.0f}, {10.0f, 0.0f, 0.0f}, {0.0f, 10.0f, 0.0f},
        {0.0f, 0.0f, 0.1f}, {10.0f, 0.0f, 0.1f}, {0.0f, 10.0f, 0.1f}, // within 0.25m dedup band
        {0.0f, 0.0f, 4.0f}, {10.0f, 0.0f, 4.0f}, {0.0f, 10.0f, 4.0f},
    };
    walkmesh.faces = {
        {{0, 1, 2}},
        {{3, 4, 5}},
        {{6, 7, 8}},
    };
    walkmesh.normals = {
        {0.0f, 0.0f, 1.0f},
        {0.0f, 0.0f, 1.0f},
        {0.0f, 0.0f, 1.0f},
    };
    walkmesh.materials = {1, 1, 1};

    auto node = std::make_shared<WalkmeshSceneNode>(
        walkmesh,
        graph,
        graphicsModule.services(),
        audioModule.services(),
        resourceModule.services());
    graph.addRoot(node);

    auto floors = graph.walkableElevationsAt(glm::vec2(2.0f, 2.0f));
    ASSERT_EQ(2u, floors.size());
    EXPECT_NEAR(0.0f, floors[0], 1e-4f);
    EXPECT_NEAR(4.0f, floors[1], 1e-4f);

    auto offMesh = graph.walkableElevationsAt(glm::vec2(20.0f, 20.0f));
    EXPECT_TRUE(offMesh.empty());
}

TEST(TriggerHeight, Q0024_stacked_floors_isolated_while_single_floor_floating_triggers_preserved) {
    TestEngine &engine = testEngine();
    engine.init();
    StubConsole console;
    Game game(GameID::KotOR, "", engine.options(), engine.services(), console);

    NiceMock<MockSceneGraph> sceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(sceneGraph));
    ON_CALL(sceneGraph, newTrigger(_)).WillByDefault([&](std::vector<glm::vec3> g) {
        return std::make_shared<TriggerSceneNode>(
            std::move(g),
            sceneGraph,
            engine.graphicsModule().services(),
            engine.audioModule().services(),
            engine.resourceModule().services());
    });

    std::vector<glm::vec3> square {{0.0f, 0.0f, 0.0f}, {4.0f, 0.0f, 0.0f}, {4.0f, 4.0f, 0.0f}, {0.0f, 4.0f, 0.0f}};

    // Case 1: Stacked walkable floors at z=0.0 and z=4.0; lower-floor trigger rejects upper floor.
    ON_CALL(sceneGraph, walkableElevationsAt(_)).WillByDefault(Return(std::vector<float> {0.0f, 4.0f}));
    auto lowerTrigger = game.newTrigger();
    lowerTrigger->deserialize(*makeTriggerGff(0.0f, square), SerializedIdentityContext {});

    EXPECT_TRUE(lowerTrigger->isIn(glm::vec3(2.0f, 2.0f, 0.0f)));
    EXPECT_TRUE(lowerTrigger->isIn(glm::vec3(2.0f, 2.0f, 0.3f)));
    EXPECT_FALSE(lowerTrigger->isIn(glm::vec3(2.0f, 2.0f, 4.0f)));
    EXPECT_FALSE(lowerTrigger->isIn(glm::vec3(8.0f, 8.0f, 0.0f)));

    // Case 2: Single-floor spot with floating outline (e.g. Dantooine Star Map at +7.5m) still fires.
    ON_CALL(sceneGraph, walkableElevationsAt(_)).WillByDefault(Return(std::vector<float> {0.0f}));
    auto starMapTrigger = game.newTrigger();
    starMapTrigger->deserialize(*makeTriggerGff(7.5f, square), SerializedIdentityContext {});

    EXPECT_TRUE(starMapTrigger->isIn(glm::vec3(2.0f, 2.0f, 0.0f)));

    // Case 3: Off-mesh trigger enforces +-2.0m Z window around trigger geometry.
    ON_CALL(sceneGraph, walkableElevationsAt(_)).WillByDefault(Return(std::vector<float> {}));
    EXPECT_TRUE(starMapTrigger->isIn(glm::vec3(2.0f, 2.0f, 6.0f)));
    EXPECT_FALSE(starMapTrigger->isIn(glm::vec3(2.0f, 2.0f, 0.0f)));
}

} // namespace

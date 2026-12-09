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

#include "reone/graphics/mesh.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/graphics/texture.h"
#include "reone/scene/collision.h"
#include "reone/scene/graph.h"
#include "reone/scene/node/mesh.h"
#include "reone/scene/node/model.h"
#include "reone/scene/sabermarks.h"
#include "reone/system/threadutil.h"

#include "../fixtures/audio.h"
#include "../fixtures/graphics.h"
#include "../fixtures/resource.h"
#include "../fixtures/scene.h"

using namespace reone;
using namespace reone::audio;
using namespace reone::graphics;
using namespace reone::resource;
using namespace reone::scene;

TEST(SaberMarksTest, RingBufferCapsAt64AndRecyclesOldest) {
    SaberMarkBuffer buf;
    for (int i = 0; i < 80; ++i) {
        const bool added = buf.add(
            glm::vec3(static_cast<float>(i) * 0.5f, 0.0f, 1.0f),
            glm::vec3(0.0f, -1.0f, 0.0f),
            glm::vec3(1.0f, 0.0f, 0.0f));
        EXPECT_TRUE(added);
    }
    ASSERT_EQ(buf.size(), kMaxSaberMarks);
    EXPECT_FLOAT_EQ(buf.marks().front().position.x, 16.0f * 0.5f);
    EXPECT_FLOAT_EQ(buf.marks().back().position.x, 79.0f * 0.5f);
}

TEST(SaberMarksTest, CoolingCurveAndExpiry) {
    const auto fresh = evaluateSaberMarkAppearance(0.0f, kSaberMarkLifetime);
    const auto cooling = evaluateSaberMarkAppearance(2.0f, kSaberMarkLifetime);
    const auto cooled = evaluateSaberMarkAppearance(4.0f, kSaberMarkLifetime);

    EXPECT_GT(fresh.glowAlpha, 0.8f);
    EXPECT_GT(fresh.glowColor.g, cooling.glowColor.g);
    EXPECT_FLOAT_EQ(cooled.glowAlpha, 0.0f);
    EXPECT_GT(cooled.charAlpha, 0.5f);

    SaberMarkBuffer buf;
    ASSERT_TRUE(buf.add({0.0f, 0.0f, 1.0f}, {0.0f, 1.0f, 0.0f}, {1.0f, 0.0f, 0.0f}));
    buf.update(3.0f);
    EXPECT_EQ(buf.size(), 1u);
    buf.update(3.1f);
    EXPECT_EQ(buf.size(), 0u);
}

TEST(SaberMarksTest, StaticGeometrySegmentIntersection) {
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

    auto roomRoot = std::make_shared<ModelNode>(0, "room_root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, nullptr);
    auto wallNode = std::make_shared<ModelNode>(1, "wall_quad", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, roomRoot.get());

    auto layout = Mesh::VertexLayoutBuilder()
                      .stride(8 * sizeof(float))
                      .offPosition(0)
                      .offNormals(3 * sizeof(float))
                      .offUV1(6 * sizeof(float))
                      .build();
    // Vertical wall in YZ plane at X = 2.0f, facing -X
    std::vector<Mesh::Vertex> verts {
        Mesh::VertexBuilder().position({2.0f, -2.0f, 0.0f}).normal({-1.0f, 0.0f, 0.0f}).uv1({0, 0}).build(),
        Mesh::VertexBuilder().position({2.0f, 2.0f, 0.0f}).normal({-1.0f, 0.0f, 0.0f}).uv1({1, 0}).build(),
        Mesh::VertexBuilder().position({2.0f, 2.0f, 3.0f}).normal({-1.0f, 0.0f, 0.0f}).uv1({1, 1}).build(),
        Mesh::VertexBuilder().position({2.0f, -2.0f, 3.0f}).normal({-1.0f, 0.0f, 0.0f}).uv1({0, 1}).build(),
    };
    std::vector<Mesh::Face> faces {{Mesh::Face({0, 1, 2})}, {Mesh::Face({0, 2, 3})}};
    auto triMesh = std::make_shared<ModelNode::TriangleMesh>();
    triMesh->render = true;
    triMesh->mesh = std::make_shared<Mesh>(std::move(verts), std::move(layout), std::move(faces));
    wallNode->setMesh(triMesh);
    roomRoot->addChild(wallNode);

    Model room("room", 0, roomRoot, {}, "", 1.0f);
    auto roomScene = scene.newModel(room, ModelUsage::Room);
    roomScene->setLocalTransform(glm::mat4(1.0f));

    Texture::Properties texProps;
    auto dummyTex = std::make_shared<Texture>("wall_tex", TextureType::TwoDim, texProps);
    static_cast<MeshSceneNode *>(roomScene->getNodeByName("wall_quad"))->setMainTexture(dummyTex.get());
    roomScene->update(0.0f);
    scene.addRoot(roomScene);

    Collision hit;
    ASSERT_TRUE(scene.testStaticGeometrySegment({1.4f, 0.25f, 1.25f}, {2.4f, 0.25f, 1.25f}, hit));
    EXPECT_NEAR(hit.intersection.x, 2.0f, 1e-4f);
    EXPECT_NEAR(hit.intersection.y, 0.25f, 1e-4f);
    EXPECT_NEAR(hit.intersection.z, 1.25f, 1e-4f);
    EXPECT_NEAR(hit.normal.x, -1.0f, 1e-4f);

    Collision missHit;
    EXPECT_FALSE(scene.testStaticGeometrySegment({0.5f, 0.0f, 1.0f}, {1.8f, 0.0f, 1.0f}, missHit));
    EXPECT_FALSE(scene.testStaticGeometrySegment({0.5f, 0.0f, 1.0f}, {0.5f, 0.0f, 1.0f}, missHit));
}

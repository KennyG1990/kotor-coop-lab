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

#include "reone/graphics/animation.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/scene/graph.h"
#include "reone/scene/hiltstow.h"
#include "reone/scene/node/model.h"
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

namespace {

std::shared_ptr<Mesh> makeBoxMesh(float halfX, float halfY, float minZ, float maxZ) {
    auto layout = Mesh::VertexLayoutBuilder()
                      .stride(8 * sizeof(float))
                      .offPosition(0)
                      .offNormals(3 * sizeof(float))
                      .offUV1(6 * sizeof(float))
                      .build();
    std::vector<Mesh::Vertex> verts {
        Mesh::VertexBuilder().position({-halfX, -halfY, minZ}).normal({0, 0, 1}).uv1({0, 0}).build(),
        Mesh::VertexBuilder().position({halfX, -halfY, minZ}).normal({0, 0, 1}).uv1({1, 0}).build(),
        Mesh::VertexBuilder().position({halfX, halfY, maxZ}).normal({0, 0, 1}).uv1({1, 1}).build(),
        Mesh::VertexBuilder().position({-halfX, halfY, maxZ}).normal({0, 0, 1}).uv1({0, 1}).build(),
        Mesh::VertexBuilder().position({-halfX, 0.0f, 0.5f * (minZ + maxZ)}).normal({-1, 0, 0}).uv1({0, 0.5f}).build(),
        Mesh::VertexBuilder().position({halfX, 0.0f, 0.5f * (minZ + maxZ)}).normal({1, 0, 0}).uv1({1, 0.5f}).build(),
    };
    std::vector<Mesh::Face> faces {{Mesh::Face({0, 1, 2})}, {Mesh::Face({0, 2, 3})}};
    return std::make_shared<Mesh>(std::move(verts), std::move(layout), std::move(faces));
}

} // namespace

TEST(HiltStowTest, RobeSkirtExclusionNames) {
    EXPECT_TRUE(isRobeSkirtExcludedNodeName("pmbnm"));
    EXPECT_TRUE(isRobeSkirtExcludedNodeName("PFBNM_skirt01"));
    EXPECT_TRUE(isRobeSkirtExcludedNodeName("RobeLower_g"));
    EXPECT_TRUE(isRobeSkirtExcludedNodeName("jedi_cape_geo"));
    EXPECT_TRUE(isRobeSkirtExcludedNodeName("dangly_hem"));
    EXPECT_FALSE(isRobeSkirtExcludedNodeName("pelvis_g"));
    EXPECT_FALSE(isRobeSkirtExcludedNodeName("torso_g"));
    EXPECT_FALSE(isRobeSkirtExcludedNodeName("chest"));
}

TEST(HiltStowTest, HipLateralOffsetExcludesRobeSkirtAndDangly) {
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

    auto bodyRoot = std::make_shared<ModelNode>(0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto pelvis = std::make_shared<ModelNode>(1, "pelvis_g", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, bodyRoot.get());
    auto rhand = std::make_shared<ModelNode>(2, "rhand", glm::vec3(0.35f, 0.0f, 0.9f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, bodyRoot.get());
    auto lhand = std::make_shared<ModelNode>(3, "lhand", glm::vec3(-0.35f, 0.0f, 0.9f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, bodyRoot.get());

    auto torsoMeshNode = std::make_shared<ModelNode>(4, "torso_waist", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, bodyRoot.get());
    auto torsoTri = std::make_shared<ModelNode::TriangleMesh>();
    torsoTri->render = true;
    torsoTri->mesh = makeBoxMesh(0.17f, 0.12f, -0.05f, 0.10f);
    torsoMeshNode->setMesh(torsoTri);

    auto skirtMeshNode = std::make_shared<ModelNode>(5, "pmbnm_skirt", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, bodyRoot.get());
    auto skirtTri = std::make_shared<ModelNode::TriangleMesh>();
    skirtTri->render = true;
    skirtTri->mesh = makeBoxMesh(0.55f, 0.18f, -0.05f, 0.10f);
    skirtMeshNode->setMesh(skirtTri);

    auto capeMeshNode = std::make_shared<ModelNode>(6, "back_mesh", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, bodyRoot.get());
    auto capeTri = std::make_shared<ModelNode::TriangleMesh>();
    capeTri->render = true;
    capeTri->mesh = makeBoxMesh(0.70f, 0.18f, -0.05f, 0.10f);
    capeTri->danglymesh = std::make_shared<ModelNode::Danglymesh>();
    capeMeshNode->setMesh(capeTri);

    auto armMeshNode = std::make_shared<ModelNode>(7, "Rarm_Geo", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), false, bodyRoot.get());
    auto armTri = std::make_shared<ModelNode::TriangleMesh>();
    armTri->render = true;
    armTri->mesh = makeBoxMesh(0.55f, 0.15f, -0.05f, 0.05f);
    armMeshNode->setMesh(armTri);

    bodyRoot->addChild(pelvis);
    bodyRoot->addChild(rhand);
    bodyRoot->addChild(lhand);
    bodyRoot->addChild(torsoMeshNode);
    bodyRoot->addChild(skirtMeshNode);
    bodyRoot->addChild(capeMeshNode);
    bodyRoot->addChild(armMeshNode);

    Model body("body", MdlClassification::character, bodyRoot, {}, "", 1.0f);
    auto bodyScene = scene.newModel(body, ModelUsage::Creature);

    const float offset = computeHipLateralOffset(*bodyScene, "pelvis_g");
    EXPECT_NEAR(offset, 0.195f, 0.01f);
    EXPECT_GE(offset, 0.14f);
    EXPECT_LE(offset, 0.28f);

    const auto rightStow = computeHipStowTransform(*bodyScene, false, false);
    const auto leftStow = computeHipStowTransform(*bodyScene, true, false);
    ASSERT_TRUE(rightStow.valid);
    ASSERT_TRUE(leftStow.valid);
    EXPECT_EQ(rightStow.boneName, "pelvis_g");
    EXPECT_GT(glm::vec3(rightStow.localTransform[3]).x, 0.14f);
    EXPECT_LT(glm::vec3(leftStow.localTransform[3]).x, -0.14f);
    EXPECT_LT(glm::vec3(rightStow.localTransform[3]).z, -0.05f);
    EXPECT_GT(rightStow.localTransform[2].z, 0.85f);
    EXPECT_GT(glm::vec3(rightStow.localTransform[3]).y, 0.02f);
    EXPECT_LT(glm::vec3(leftStow.localTransform[3]).z, -0.05f);
    EXPECT_GT(leftStow.localTransform[2].z, 0.85f);
    EXPECT_GT(glm::vec3(leftStow.localTransform[3]).y, 0.02f);
}

TEST(HiltStowTest, ReparentAttachmentAndDetachNoPhantomDuplicate) {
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

    auto bodyRoot = std::make_shared<ModelNode>(0, "root_node", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    bodyRoot->addChild(std::make_shared<ModelNode>(1, "pelvis_g", glm::vec3(0.0f, 0.0f, 1.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, bodyRoot.get()));
    bodyRoot->addChild(std::make_shared<ModelNode>(2, "rhand", glm::vec3(0.35f, 0.0f, 0.9f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, bodyRoot.get()));
    bodyRoot->addChild(std::make_shared<ModelNode>(3, "lhand", glm::vec3(-0.35f, 0.0f, 0.9f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, bodyRoot.get()));
    Model body("body", MdlClassification::character, bodyRoot, {}, "", 1.0f);

    auto saberRRoot = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    auto saberLRoot = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), glm::quat(1.0f, 0.0f, 0.0f, 0.0f), true, nullptr);
    Model saberR("saber_r", MdlClassification::lightsaber, saberRRoot, {}, "", 1.0f);
    Model saberL("saber_l", MdlClassification::lightsaber, saberLRoot, {}, "", 1.0f);

    auto bodyNode = scene.newModel(body, ModelUsage::Creature);
    auto rNode = scene.newModel(saberR, ModelUsage::Equipment);
    auto lNode = scene.newModel(saberL, ModelUsage::Equipment);

    bodyNode->attach("rhand", *rNode);
    bodyNode->attach("lhand", *lNode);
    EXPECT_TRUE(bodyNode->isAttachmentOnBone("rhand", "rhand"));
    EXPECT_TRUE(bodyNode->isAttachmentOnBone("lhand", "lhand"));

    // Reparent both weapons to pelvis_g without overwriting/colliding attachment slot keys.
    auto rightStow = computeHipStowTransform(*bodyNode, false, false);
    auto leftStow = computeHipStowTransform(*bodyNode, true, false);
    ASSERT_TRUE(bodyNode->reparentAttachment("rhand", rightStow.boneName, rightStow.localTransform));
    ASSERT_TRUE(bodyNode->reparentAttachment("lhand", leftStow.boneName, leftStow.localTransform));

    EXPECT_EQ(bodyNode->getAttachment("rhand"), rNode.get());
    EXPECT_EQ(bodyNode->getAttachment("lhand"), lNode.get());
    EXPECT_TRUE(bodyNode->isAttachmentOnBone("rhand", "pelvis_g"));
    EXPECT_TRUE(bodyNode->isAttachmentOnBone("lhand", "pelvis_g"));
    EXPECT_EQ(bodyNode->getNodeByName("rhand")->children().size(), 0u);
    EXPECT_EQ(bodyNode->getNodeByName("lhand")->children().size(), 0u);
    EXPECT_EQ(bodyNode->getNodeByName("pelvis_g")->children().size(), 2u);

    // Draw back to hands: leaves pelvis_g cleanly with zero phantom hip duplicates.
    ASSERT_TRUE(bodyNode->reparentAttachment("rhand", "rhand", glm::mat4(1.0f)));
    ASSERT_TRUE(bodyNode->reparentAttachment("lhand", "lhand", glm::mat4(1.0f)));
    EXPECT_EQ(bodyNode->getNodeByName("pelvis_g")->children().size(), 0u);
    EXPECT_EQ(bodyNode->getNodeByName("rhand")->children().size(), 1u);
    EXPECT_EQ(bodyNode->getNodeByName("lhand")->children().size(), 1u);

    bodyNode->detach("rhand");
    EXPECT_EQ(bodyNode->getAttachment("rhand"), nullptr);
    EXPECT_EQ(bodyNode->getNodeByName("rhand")->children().size(), 0u);
    EXPECT_EQ(rNode->parent(), nullptr);
}

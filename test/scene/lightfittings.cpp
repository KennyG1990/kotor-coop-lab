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

#include "reone/graphics/model.h"
#include "reone/graphics/modelnode.h"
#include "reone/graphics/options.h"
#include "reone/graphics/preset.h"
#include "reone/graphics/texture.h"
#include "reone/scene/graph.h"
#include "reone/scene/lightfittings.h"
#include "reone/scene/node/light.h"
#include "reone/scene/node/model.h"
#include "reone/scene/objectlights.h"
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

using testing::_;
using testing::Return;

namespace {

const glm::quat kIdentity(1.0f, 0.0f, 0.0f, 0.0f);

std::vector<LightSceneNode *> collectSyntheticLights(SceneNode &node) {
    std::vector<LightSceneNode *> out;
    if (node.type() == SceneNodeType::Light) {
        out.push_back(static_cast<LightSceneNode *>(&node));
    }
    for (auto &child : node.children()) {
        auto sub = collectSyntheticLights(*child);
        out.insert(out.end(), sub.begin(), sub.end());
    }
    return out;
}

TEST(LightFittingsTableTest, parses_valid_records_skips_lamp_false_and_survives_malformed_input) {
    LightFittingsTable empty;
    EXPECT_FALSE(empty.loadToml("# comments only\n[not_a_kind]\nfoo = 1\n"));
    EXPECT_EQ(0u, empty.size());

    LightFittingsTable table;
    bool loaded = table.loadToml(R"(
        [[kind]]
        texture = "PLC_BurnJunk"
        on = "placeable"
        form = "faint"
        colour = [1.0, 0.55, 0.2]
        reach = 7.0
        strength = 0.15
        gather = true
        always = true
        dark = true

        [[kind]]
        texture = "plc_beer"
        on = "placeable"
        lamp = false

        [[kind]]
        texture = "bad_nums"
        on = "room"
        reach = not_a_float
        strength = 99.0
    )");
    EXPECT_TRUE(loaded);
    EXPECT_EQ(3u, table.size());

    const LightFitting *burn = table.find("plc_burnjunk", true);
    ASSERT_NE(nullptr, burn);
    EXPECT_TRUE(burn->lamp);
    EXPECT_TRUE(burn->gather);
    EXPECT_FLOAT_EQ(7.0f, burn->reach);
    EXPECT_FLOAT_EQ(0.15f, burn->strength);
    EXPECT_NEAR(0.55f, burn->color.g, 1e-5f);
    EXPECT_EQ(nullptr, table.find("plc_burnjunk", false));

    const LightFitting *beer = table.find("PLC_BEER", true);
    ASSERT_NE(nullptr, beer);
    EXPECT_FALSE(beer->lamp);

    const LightFitting *bad = table.find("bad_nums", false);
    ASSERT_NE(nullptr, bad);
    EXPECT_FLOAT_EQ(2.0f, bad->reach); // invalid float ignored, default preserved
    EXPECT_FLOAT_EQ(5.0f, bad->strength); // clamped to <= 5.0
}

TEST(LightFittingsTableTest, embedded_k1_and_tsl_tables_cover_lamps_and_fake_glow_exclusions) {
    const auto &k1 = defaultLightFittings(false);
    EXPECT_GT(k1.size(), 150u);

    for (const char *placeableLamp : {"plc_comppnl", "plc_burnjunk", "plc_firepit2", "plc_frcdist01"}) {
        const auto *f = k1.find(placeableLamp, true);
        ASSERT_NE(nullptr, f) << placeableLamp;
        EXPECT_TRUE(f->lamp) << placeableLamp;
    }
    EXPECT_NE(nullptr, k1.find("lda_lite01", false));
    EXPECT_TRUE(k1.find("lda_lite01", false)->lamp);

    for (const char *excluded : {"plc_beer", "lta_dor02"}) {
        const auto *f = k1.find(excluded, true);
        ASSERT_NE(nullptr, f) << excluded;
        EXPECT_FALSE(f->lamp) << excluded;
    }
    ASSERT_NE(nullptr, k1.find("lda_trim03", false));
    EXPECT_FALSE(k1.find("lda_trim03", false)->lamp);

    const auto &tsl = defaultLightFittings(true);
    EXPECT_GT(tsl.size(), 150u);
    ASSERT_NE(nullptr, tsl.find("har_lt02", false));
    EXPECT_TRUE(tsl.find("har_lt02", false)->lamp);
    ASSERT_NE(nullptr, tsl.find("nar_jtrm", false));
    EXPECT_TRUE(tsl.find("nar_jtrm", false)->lamp);
    ASSERT_NE(nullptr, tsl.find("nar_cr8s", false));
    EXPECT_FALSE(tsl.find("nar_cr8s", false)->lamp);
    ASSERT_NE(nullptr, tsl.find("tel_st01", false));
    EXPECT_FALSE(tsl.find("tel_st01", false)->lamp);
}

TEST(LightFittingsPreset, enhanced_turns_emissive_fittings_on_retail_leaves_it_off) {
    GraphicsOptions retail;
    applyGraphicsPreset(retail, GraphicsPreset::Retail);
    EXPECT_FALSE(retail.emissiveFittings);
    EXPECT_TRUE(matchesGraphicsPreset(retail, GraphicsPreset::Retail));

    GraphicsOptions enhanced;
    applyGraphicsPreset(enhanced, GraphicsPreset::Enhanced);
    EXPECT_TRUE(enhanced.emissiveFittings);
    EXPECT_TRUE(matchesGraphicsPreset(enhanced, GraphicsPreset::Enhanced));
}

struct LightSpawnFixture {
    GraphicsOptions graphicsOpt;
    MockRenderPipelineFactory pipelineFactory;
    TestGraphicsModule graphicsModule;
    TestAudioModule audioModule;
    TestResourceModule resourceModule;
    std::unique_ptr<SceneGraph> graph;

    LightSpawnFixture(bool enableEmissive, bool tsl = false) {
        markMainThread();
        graphicsOpt.emissiveFittings = enableEmissive;
        graphicsModule.init();
        audioModule.init();
        resourceModule.init();
        graph = std::make_unique<SceneGraph>(
            "test",
            pipelineFactory,
            graphicsOpt,
            graphicsModule.services(),
            audioModule.services(),
            resourceModule.services());
        graph->setTSLScene(tsl);
        auto dummyTex = std::make_shared<Texture>("dummy", TextureType::TwoDim, Texture::Properties {});
        EXPECT_CALL(resourceModule.textures(), get(_, _)).WillRepeatedly(Return(dummyTex));
    }

    std::shared_ptr<ModelSceneNode> buildModel(std::shared_ptr<ModelNode> root, ModelUsage usage) {
        auto model = std::make_shared<Model>("test_mdl", 0, std::move(root), std::vector<std::shared_ptr<Animation>> {}, "", 1.0f);
        model->init();
        return graph->newModel(*model, usage);
    }
};

std::shared_ptr<ModelNode> makeMeshNode(uint16_t num, const std::string &name, glm::vec3 pos,
                                        const std::string &diffuse, ModelNode *parent, bool selfIllum = false) {
    auto node = std::make_shared<ModelNode>(num, name, pos, kIdentity, true, parent);
    auto tm = std::make_shared<ModelNode::TriangleMesh>();
    tm->render = true;
    tm->diffuseMap = diffuse;
    node->setMesh(tm);
    if (selfIllum) {
        node->vectorTracks()[ControllerTypes::selfIllumColor].add(0.0f, glm::vec3(1.0f));
    }
    return node;
}

TEST(LightFittingsSpawn, spawns_for_gathered_placeable_skips_excluded_or_mdl_lit_and_caps_room) {
    // 1. Retail (off) spawns zero synthetic lights for plc_burnjunk.
    {
        LightSpawnFixture f(false);
        auto root = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), kIdentity, true, nullptr);
        root->addChild(makeMeshNode(1, "flame1", glm::vec3(0.0f, 0.0f, 0.0f), "plc_burnjunk", root.get()));
        auto sceneNode = f.buildModel(root, ModelUsage::Placeable);
        EXPECT_TRUE(collectSyntheticLights(*sceneNode).empty());
    }

    // 2. Enhanced spawns 1 gathered warm light across 2 plc_burnjunk meshes and 0 for plc_beer.
    {
        LightSpawnFixture f(true);
        auto burnRoot = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), kIdentity, true, nullptr);
        burnRoot->addChild(makeMeshNode(1, "f1", glm::vec3(0.0f, 0.0f, 0.0f), "plc_burnjunk", burnRoot.get()));
        burnRoot->addChild(makeMeshNode(2, "f2", glm::vec3(2.0f, 0.0f, 0.0f), "plc_burnjunk", burnRoot.get()));
        auto burnNode = f.buildModel(burnRoot, ModelUsage::Placeable);
        auto lights = collectSyntheticLights(*burnNode);
        ASSERT_EQ(1u, lights.size());
        EXPECT_NEAR(1.0f, lights.front()->origin().x, 1e-4f);
        EXPECT_NEAR(7.0f, lights.front()->radius(), 1e-4f);

        auto beerRoot = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), kIdentity, true, nullptr);
        beerRoot->addChild(makeMeshNode(1, "glass", glm::vec3(0.0f), "plc_beer", beerRoot.get()));
        auto beerNode = f.buildModel(beerRoot, ModelUsage::Placeable);
        EXPECT_TRUE(collectSyntheticLights(*beerNode).empty());
    }

    // 3. Existing MDL light within 1.0m suppresses duplicate synthetic light.
    {
        LightSpawnFixture f(true);
        auto root = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), kIdentity, true, nullptr);
        root->addChild(makeMeshNode(1, "pnl", glm::vec3(0.0f), "plc_comppnl", root.get()));
        auto existingLight = std::make_shared<ModelNode>(2, "mdl_light", glm::vec3(0.2f, 0.0f, 0.0f), kIdentity, true, root.get());
        existingLight->setLight(std::make_shared<ModelNode::Light>());
        root->addChild(existingLight);
        auto node = f.buildModel(root, ModelUsage::Placeable);
        auto lights = collectSyntheticLights(*node);
        EXPECT_EQ(1u, lights.size()); // only the MDL light itself, no synthetic added
    }

    // 4. Room model with 12 spaced glowing lda_lite01 panels caps at <= 6 synthetic lights.
    {
        LightSpawnFixture f(true);
        auto roomRoot = std::make_shared<ModelNode>(0, "root", glm::vec3(0.0f), kIdentity, true, nullptr);
        for (int i = 0; i < 12; ++i) {
            roomRoot->addChild(makeMeshNode(
                static_cast<uint16_t>(i + 1),
                "lamp_" + std::to_string(i),
                glm::vec3(static_cast<float>(i) * 4.0f, 0.0f, 2.5f),
                "lda_lite01",
                roomRoot.get(),
                true));
        }
        auto roomNode = f.buildModel(roomRoot, ModelUsage::Room);
        auto roomLights = collectSyntheticLights(*roomNode);
        ASSERT_EQ(6u, roomLights.size());
        for (auto *light : roomLights) {
            ASSERT_NE(nullptr, light->modelNode().light());
            EXPECT_GE(light->modelNode().light()->priority, 100);
        }
    }

    // 5. Synthetic lights (priority 100, dynamicType 1) never displace native MDL lights in selectObjectLights.
    {
        ObjectLightSource synth;
        synth.position = glm::vec3(0.0f);
        synth.color = glm::vec3(1.0f, 0.8f, 0.5f);
        synth.radius = 8.0f;
        synth.priority = 100;
        synth.dynamicType = 1;
        synth.affectDynamic = true;

        ObjectLightSource mdlNative;
        mdlNative.position = glm::vec3(2.0f, 0.0f, 0.0f);
        mdlNative.color = glm::vec3(0.7f, 0.8f, 1.0f);
        mdlNative.radius = 12.0f;
        mdlNative.priority = 5;
        mdlNative.dynamicType = 0;
        mdlNative.affectDynamic = true;

        auto picked = selectObjectLights({synth, mdlNative}, glm::vec3(0.0f), 1, true);
        ASSERT_EQ(1u, picked.size());
        EXPECT_EQ(1, picked.front());
    }
}

} // namespace

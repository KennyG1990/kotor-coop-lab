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

#include "../../src/apps/engine/optionsparser.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/options.h"
#include "reone/graphics/preset.h"
#include "reone/scene/render/pipeline.h"
#include "reone/scene/render/vkrt.h"

using namespace reone;
using namespace reone::graphics;
using namespace reone::scene;

TEST(VulkanRT, option_defaults_off_toggles_and_changes_pipeline_key) {
    GraphicsOptions options;
    EXPECT_FALSE(options.vkrt);
    auto baseKey = renderPipelineKey(options);

    setGraphicsOption(options, "vkrt", "1");
    EXPECT_TRUE(options.vkrt);
    EXPECT_NE(baseKey, renderPipelineKey(options));
    EXPECT_NE(std::string::npos, graphicsOptionsJson(options).find("\"vkrt\":1"));

    applyGraphicsPreset(options, GraphicsPreset::Enhanced);
    EXPECT_TRUE(options.vkrt);
    EXPECT_TRUE(matchesGraphicsPreset(options, GraphicsPreset::Enhanced));

    setGraphicsOption(options, "vkrt", "0");
    EXPECT_FALSE(options.vkrt);
    EXPECT_NE(std::string::npos, graphicsOptionsJson(options).find("\"vkrt\":0"));

    EXPECT_THROW(setGraphicsOption(options, "vkrt", "maybe"), std::invalid_argument);
}

TEST(VulkanRT, cli_flag_parses_vkrt_and_preserves_default_off) {
    std::vector<std::string> baseArgs {"engine"};
    std::vector<char *> baseArgv {baseArgs[0].data()};
    auto baseOpts = OptionsParser(static_cast<int>(baseArgv.size()), baseArgv.data()).parse();
    EXPECT_FALSE(baseOpts->graphics.vkrt);

    std::vector<std::string> onArgs {"engine", "--vkrt", "1"};
    std::vector<char *> onArgv {onArgs[0].data(), onArgs[1].data(), onArgs[2].data()};
    auto onOpts = OptionsParser(static_cast<int>(onArgv.size()), onArgv.data()).parse();
    EXPECT_TRUE(onOpts->graphics.vkrt);
}

TEST(VulkanRT, negative_path_forced_unavailable_fails_cleanly_without_throw) {
    VulkanRTContext ctx;
    EXPECT_FALSE(ctx.init(glm::ivec2(64, 64), /*withGlInterop=*/false, /*forceUnavailable=*/true));
    EXPECT_FALSE(ctx.isReady());
    EXPECT_FALSE(ctx.lastError().empty());
    EXPECT_NE(std::string::npos, ctx.statsJson().find("\"ready\":0"));
    ctx.deinit();
    EXPECT_FALSE(ctx.isReady());
}

TEST(VulkanRT, hardware_blas_tlas_and_compute_dispatch_when_supported) {
    VulkanRTContext ctx;
    if (!ctx.init(glm::ivec2(64, 64), /*withGlInterop=*/false, /*forceUnavailable=*/false)) {
        GTEST_SKIP() << "Vulkan RT not available on this host: " << ctx.lastError();
    }

    Mesh::VertexLayout layout = Mesh::VertexLayoutBuilder()
                                    .stride(8 * sizeof(float))
                                    .offPosition(0)
                                    .offNormals(3 * sizeof(float))
                                    .offUV1(6 * sizeof(float))
                                    .build();
    std::vector<Mesh::Vertex> vertices {
        Mesh::VertexBuilder().position({-1.0f, -1.0f, 0.0f}).normal({0.0f, 0.0f, 1.0f}).uv1({0.0f, 0.0f}).build(),
        Mesh::VertexBuilder().position({1.0f, -1.0f, 0.0f}).normal({0.0f, 0.0f, 1.0f}).uv1({1.0f, 0.0f}).build(),
        Mesh::VertexBuilder().position({1.0f, 1.0f, 0.0f}).normal({0.0f, 0.0f, 1.0f}).uv1({1.0f, 1.0f}).build(),
        Mesh::VertexBuilder().position({-1.0f, 1.0f, 0.0f}).normal({0.0f, 0.0f, 1.0f}).uv1({0.0f, 1.0f}).build(),
    };
    std::vector<Mesh::Face> faces {
        Mesh::Face({0, 1, 2}),
        Mesh::Face({0, 2, 3}),
    };
    Mesh mesh(std::move(vertices), layout, std::move(faces));

    EXPECT_TRUE(ctx.buildSyntheticSceneTest(mesh));
    auto stats = ctx.stats();
    EXPECT_TRUE(stats.ready);
    EXPECT_FALSE(stats.gpuName.empty());
    EXPECT_EQ(1u, stats.blasCount);
    EXPECT_EQ(1u, stats.tlasInstances);
    EXPECT_EQ(2u, stats.triangles);
    EXPECT_EQ(1u, stats.frameIndex);

    ctx.deinit();
    EXPECT_FALSE(ctx.isReady());
}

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

#include "reone/graphics/options.h"
#include "reone/graphics/preset.h"
#include "reone/graphics/texture.h"
#include "reone/scene/lightprobes.h"

using namespace reone;
using namespace reone::graphics;
using namespace reone::scene;

namespace {

DecodedTextureRGB makeSolidRGB(const glm::vec3 &color) {
    DecodedTextureRGB tex;
    tex.width = 1;
    tex.height = 1;
    tex.clamp = true;
    tex.rgb = {color};
    return tex;
}

ProbeTriangle makeQuadHalf(
    const glm::vec3 &a,
    const glm::vec3 &b,
    const glm::vec3 &c,
    const glm::vec3 &normal,
    int lightmapIdx,
    int diffuseIdx) {
    ProbeTriangle tri;
    tri.corners = {a, b, c};
    tri.normal = normal;
    tri.lmUv = {glm::vec2(0.5f), glm::vec2(0.5f), glm::vec2(0.5f)};
    tri.diffUv = {glm::vec2(0.5f), glm::vec2(0.5f), glm::vec2(0.5f)};
    tri.lightmapIdx = lightmapIdx;
    tri.diffuseIdx = diffuseIdx;
    return tri;
}

void appendQuad(
    std::vector<ProbeTriangle> &tris,
    const glm::vec3 &p0,
    const glm::vec3 &p1,
    const glm::vec3 &p2,
    const glm::vec3 &p3,
    const glm::vec3 &normal,
    int lightmapIdx,
    int diffuseIdx) {
    tris.push_back(makeQuadHalf(p0, p1, p2, normal, lightmapIdx, diffuseIdx));
    tris.push_back(makeQuadHalf(p0, p2, p3, normal, lightmapIdx, diffuseIdx));
}

TEST(LightProbesTest, GraphicsPresetTogglesMatchRetailVsEnhanced) {
    GraphicsOptions retail;
    applyGraphicsPreset(retail, GraphicsPreset::Retail);
    EXPECT_FALSE(retail.lightProbes);
    EXPECT_FALSE(retail.contactShadows);

    GraphicsOptions enhanced;
    applyGraphicsPreset(enhanced, GraphicsPreset::Enhanced);
    EXPECT_TRUE(enhanced.lightProbes);
    EXPECT_TRUE(enhanced.contactShadows);
}

TEST(LightProbesTest, CapturesDirectionalWarmVsCoolWallsAndFloorLightmap) {
    std::vector<DecodedTextureRGB> lightmaps {
        makeSolidRGB(glm::vec3(0.45f, 0.55f, 0.65f)), // 0: cool floor overhead
        makeSolidRGB(glm::vec3(0.95f, 0.35f, 0.15f)), // 1: warm +X wall
        makeSolidRGB(glm::vec3(0.15f, 0.40f, 0.90f)), // 2: cool -X wall
    };
    std::vector<DecodedTextureRGB> diffuses {
        makeSolidRGB(glm::vec3(1.0f, 1.0f, 1.0f)),
    };

    std::vector<ProbeTriangle> surfaces;
    // Floor at z=0, facing +Z
    appendQuad(
        surfaces,
        glm::vec3(-4.0f, -4.0f, 0.0f),
        glm::vec3(4.0f, -4.0f, 0.0f),
        glm::vec3(4.0f, 4.0f, 0.0f),
        glm::vec3(-4.0f, 4.0f, 0.0f),
        glm::vec3(0.0f, 0.0f, 1.0f),
        0,
        0);
    // Warm wall at x=+3, facing -X (so +X rays from probe hit it)
    appendQuad(
        surfaces,
        glm::vec3(3.0f, -4.0f, 0.0f),
        glm::vec3(3.0f, 4.0f, 0.0f),
        glm::vec3(3.0f, 4.0f, 4.0f),
        glm::vec3(3.0f, -4.0f, 4.0f),
        glm::vec3(-1.0f, 0.0f, 0.0f),
        1,
        0);
    // Cool wall at x=-3, facing +X (so -X rays from probe hit it)
    appendQuad(
        surfaces,
        glm::vec3(-3.0f, 4.0f, 0.0f),
        glm::vec3(-3.0f, -4.0f, 0.0f),
        glm::vec3(-3.0f, -4.0f, 4.0f),
        glm::vec3(-3.0f, 4.0f, 4.0f),
        glm::vec3(1.0f, 0.0f, 0.0f),
        2,
        0);

    std::vector<glm::vec3> positions {glm::vec3(0.0f, 0.0f, 1.0f)};
    LightProbeGrid grid;
    grid.build(surfaces, lightmaps, diffuses, positions);
    ASSERT_FALSE(grid.empty());
    EXPECT_EQ(grid.probeCount(), 1u);

    std::array<glm::vec3, 6> faces {};
    ASSERT_TRUE(grid.sample(glm::vec3(0.2f, 0.0f, 0.0f), faces));

    // +X slot (0) should be dominated by red warm wall; -X slot (1) by blue cool wall.
    EXPECT_GT(faces[0].r, faces[0].b);
    EXPECT_GT(faces[1].b, faces[1].r);
    // +Z slot (4) reads floor overhead lightmap.
    EXPECT_NEAR(faces[4].g, 0.55f, 0.05f);
    EXPECT_NEAR(faces[4].b, 0.65f, 0.05f);
}

TEST(LightProbesTest, NegativePathsEmptySurfacesAndOutOfRangeReturnFalse) {
    LightProbeGrid emptyGrid;
    emptyGrid.build({}, {}, {}, {glm::vec3(0.0f, 0.0f, 1.0f)});
    EXPECT_TRUE(emptyGrid.empty());

    std::array<glm::vec3, 6> faces {};
    EXPECT_FALSE(emptyGrid.sample(glm::vec3(0.0f), faces));

    // Out-of-range sample returns false cleanly
    std::vector<DecodedTextureRGB> lightmaps {makeSolidRGB(glm::vec3(0.5f))};
    std::vector<ProbeTriangle> surfaces;
    appendQuad(
        surfaces,
        glm::vec3(-2.0f, -2.0f, 0.0f),
        glm::vec3(2.0f, -2.0f, 0.0f),
        glm::vec3(2.0f, 2.0f, 0.0f),
        glm::vec3(-2.0f, 2.0f, 0.0f),
        glm::vec3(0.0f, 0.0f, 1.0f),
        0,
        -1);
    emptyGrid.build(surfaces, lightmaps, {}, {glm::vec3(0.0f, 0.0f, 1.0f)});
    ASSERT_FALSE(emptyGrid.empty());
    EXPECT_FALSE(emptyGrid.sample(glm::vec3(25.0f, 25.0f, 0.0f), faces));
}

TEST(LightProbesTest, DecodeTextureRGBHandlesRGBAAndRejectsEmpty) {
    Texture tex("lm_test", TextureType::TwoDim, Texture::Properties());
    auto buf = std::make_shared<ByteBuffer>(std::vector<char> {
        static_cast<char>(200), static_cast<char>(100), static_cast<char>(50), static_cast<char>(255),
    });
    Texture::Layer layer;
    layer.pixels = buf;
    tex.setPixels(1, 1, PixelFormat::RGBA8, std::move(layer), false);

    DecodedTextureRGB decoded = decodeTextureRGB(tex, 128);
    ASSERT_FALSE(decoded.empty());
    glm::vec3 s = decoded.sample(glm::vec2(0.5f));
    EXPECT_NEAR(s.r, 200.0f / 255.0f, 0.01f);
    EXPECT_NEAR(s.g, 100.0f / 255.0f, 0.01f);
    EXPECT_NEAR(s.b, 50.0f / 255.0f, 0.01f);

    Texture emptyTex("empty", TextureType::TwoDim, Texture::Properties());
    EXPECT_TRUE(decodeTextureRGB(emptyTex, 128).empty());
}

TEST(ContactShadowsTest, BuildsCapsuleForHumanoidAndRejectsDegenerateOrInvisible) {
    ContactShadowCapsule cap;
    EXPECT_TRUE(buildContactShadowCapsule(glm::vec3(-0.35f, -0.30f, 0.0f), glm::vec3(0.35f, 0.30f, 1.80f), 0.9f, cap));
    EXPECT_NEAR(cap.baseRadius.w, 0.252f, 0.01f);
    EXPECT_LT(cap.baseRadius.z, cap.topStrength.z);
    EXPECT_NEAR(cap.topStrength.w, 0.9f, 0.001f);

    // Negative: degenerate flat or invisible creature must be rejected
    EXPECT_FALSE(buildContactShadowCapsule(glm::vec3(0.0f), glm::vec3(0.5f, 0.5f, 0.1f), 1.0f, cap));
    EXPECT_FALSE(buildContactShadowCapsule(glm::vec3(-0.35f, -0.30f, 0.0f), glm::vec3(0.35f, 0.30f, 1.80f), 0.0f, cap));
}

} // namespace

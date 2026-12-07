/*
 * Copyright (c) 2020-2023 The reone project contributors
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

#include <array>
#include <cstdint>
#include <unordered_map>
#include <vector>

#include "reone/graphics/uniforms.h"

namespace reone {

namespace graphics {

class Texture;
class Walkmesh;

} // namespace graphics

namespace scene {

class ModelSceneNode;

/**
 * Downsampled CPU RGB texture cache used when baking 6-directional
 * room lightmap irradiance probes (clean-room MIT-inspired design from kjk-engine/kjk).
 */
struct DecodedTextureRGB {
    int width {0};
    int height {0};
    bool clamp {false};
    std::vector<glm::vec3> rgb;

    bool empty() const { return width <= 0 || height <= 0 || rgb.empty(); }
    glm::vec3 sample(const glm::vec2 &uv) const;
};

DecodedTextureRGB decodeTextureRGB(const graphics::Texture &texture, int maxSide);

struct ProbeTriangle {
    std::array<glm::vec3, 3> corners {};
    glm::vec3 normal {0.0f, 0.0f, 1.0f};
    std::array<glm::vec2, 3> lmUv {};
    std::array<glm::vec2, 3> diffUv {};
    int lightmapIdx {-1};
    int diffuseIdx {-1};
    glm::vec3 selfIllum {0.0f};
};

/**
 * 6-axis irradiance probe at a walkable point (Z-up KotOR world space):
 * index 0:+X, 1:-X, 2:+Y, 3:-Y, 4:+Z (above/overhead), 5:-Z (floor bounce).
 */
struct LightProbe {
    glm::vec3 position {0.0f};
    std::array<glm::vec3, 6> faces {};
    bool valid {false};
};

class LightProbeGrid {
public:
    static constexpr float kProbeSpacing = 2.0f;
    static constexpr float kProbeHeight = 1.0f;
    static constexpr float kFloorReach = 3.5f;
    static constexpr float kSightReach = 16.0f;
    static constexpr float kCellSize = 2.5f;
    static constexpr float kBlendReach = 3.2f;
    static constexpr float kBlendZ = 1.6f;

    void clear();
    bool empty() const { return _probes.empty(); }
    size_t probeCount() const { return _probes.size(); }

    void build(
        const std::vector<ProbeTriangle> &surfaces,
        const std::vector<DecodedTextureRGB> &lightmaps,
        const std::vector<DecodedTextureRGB> &diffuses,
        const std::vector<glm::vec3> &probePositions);

    bool sample(const glm::vec3 &worldPos, std::array<glm::vec3, 6> &outFaces) const;

private:
    struct CellKey {
        int x {0};
        int y {0};

        bool operator==(const CellKey &other) const {
            return x == other.x && y == other.y;
        }
    };

    struct CellKeyHash {
        size_t operator()(const CellKey &k) const {
            uint64_t a = static_cast<uint32_t>(k.x);
            uint64_t b = static_cast<uint32_t>(k.y);
            uint64_t h = (a << 32) ^ b;
            h ^= (h >> 33);
            h *= 0xff51afd7ed558ccdULL;
            h ^= (h >> 33);
            return static_cast<size_t>(h);
        }
    };

    std::vector<LightProbe> _probes;
    std::unordered_map<CellKey, std::vector<uint32_t>, CellKeyHash> _grid;
};

/**
 * Collect candidate probe positions (`spacing` grid, +`height` m over walkable faces),
 * deduplicating vertically stacked floors closer than `storeyGap`.
 */
std::vector<glm::vec3> generateProbePositionsFromWalkmeshes(
    const std::vector<const graphics::Walkmesh *> &walkmeshes,
    float spacing = LightProbeGrid::kProbeSpacing,
    float height = LightProbeGrid::kProbeHeight,
    float storeyGap = 1.5f);

/**
 * Pack a world-space creature AABB into a soft contact-shadow capsule.
 * Returns false if the AABB is degenerate or too small to cast a contact shadow.
 */
bool buildContactShadowCapsule(
    const glm::vec3 &aabbMin,
    const glm::vec3 &aabbMax,
    float strength,
    graphics::ContactShadowCapsule &outCapsule);

} // namespace scene

} // namespace reone

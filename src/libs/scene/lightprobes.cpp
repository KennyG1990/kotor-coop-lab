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

#include "reone/scene/lightprobes.h"

#include <algorithm>
#include <cmath>
#include <limits>
#include <unordered_set>

#include "reone/graphics/dxtutil.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/walkmesh.h"

namespace reone {

namespace scene {

namespace {

const std::array<glm::vec3, 6> kProbeAxes {{
    glm::vec3(1.0f, 0.0f, 0.0f),
    glm::vec3(-1.0f, 0.0f, 0.0f),
    glm::vec3(0.0f, 1.0f, 0.0f),
    glm::vec3(0.0f, -1.0f, 0.0f),
    glm::vec3(0.0f, 0.0f, 1.0f),
    glm::vec3(0.0f, 0.0f, -1.0f),
}};

constexpr int kAboveSlot = 4;
constexpr int kBelowSlot = 5;
constexpr float kRayLean = 0.55f;
constexpr float kFacingMin = 0.25f;
constexpr float kUnseenSideShare = 0.55f;

struct VoxelKey {
    int x {0};
    int y {0};
    int z {0};

    bool operator==(const VoxelKey &o) const {
        return x == o.x && y == o.y && z == o.z;
    }
};

struct VoxelKeyHash {
    size_t operator()(const VoxelKey &k) const {
        uint64_t h = static_cast<uint64_t>(static_cast<uint32_t>(k.x)) * 73856093ULL;
        h ^= static_cast<uint64_t>(static_cast<uint32_t>(k.y)) * 19349663ULL;
        h ^= static_cast<uint64_t>(static_cast<uint32_t>(k.z)) * 83492791ULL;
        return static_cast<size_t>(h);
    }
};

VoxelKey voxelOf(const glm::vec3 &p, float cellSize) {
    return VoxelKey {
        static_cast<int>(std::floor(p.x / cellSize)),
        static_cast<int>(std::floor(p.y / cellSize)),
        static_cast<int>(std::floor(p.z / cellSize)),
    };
}

bool rayHitTriangleUV(
    const glm::vec3 &origin,
    const glm::vec3 &dir,
    const std::array<glm::vec3, 3> &tri,
    float maxDist,
    float &outT,
    float &outU,
    float &outV) {
    const glm::vec3 ab = tri[1] - tri[0];
    const glm::vec3 ac = tri[2] - tri[0];
    const glm::vec3 p = glm::cross(dir, ac);
    const float det = glm::dot(ab, p);
    if (std::abs(det) < 1e-8f) {
        return false;
    }
    const float invDet = 1.0f / det;
    const glm::vec3 toOrig = origin - tri[0];
    const float u = glm::dot(toOrig, p) * invDet;
    if (u < 0.0f || u > 1.0f) {
        return false;
    }
    const glm::vec3 q = glm::cross(toOrig, ab);
    const float v = glm::dot(dir, q) * invDet;
    if (v < 0.0f || (u + v) > 1.0f) {
        return false;
    }
    const float t = glm::dot(ac, q) * invDet;
    if (t <= 1e-4f || t > maxDist) {
        return false;
    }
    outT = t;
    outU = u;
    outV = v;
    return true;
}

class SurfaceGrid {
public:
    SurfaceGrid(const std::vector<ProbeTriangle> &surfaces, const glm::vec3 &boxMin, const glm::vec3 &boxMax, float cellSize) :
        _surfaces(surfaces),
        _cellSize(cellSize) {
        for (uint32_t idx = 0; idx < static_cast<uint32_t>(surfaces.size()); ++idx) {
            const auto &tri = surfaces[idx].corners;
            glm::vec3 triMin = glm::min(tri[0], glm::min(tri[1], tri[2]));
            glm::vec3 triMax = glm::max(tri[0], glm::max(tri[1], tri[2]));
            if (glm::any(glm::greaterThan(triMin, boxMax)) || glm::any(glm::lessThan(triMax, boxMin))) {
                continue;
            }
            VoxelKey lo = voxelOf(glm::max(triMin, boxMin), _cellSize);
            VoxelKey hi = voxelOf(glm::min(triMax, boxMax), _cellSize);
            for (int x = lo.x; x <= hi.x; ++x) {
                for (int y = lo.y; y <= hi.y; ++y) {
                    for (int z = lo.z; z <= hi.z; ++z) {
                        _cells[VoxelKey {x, y, z}].push_back(idx);
                    }
                }
            }
        }
    }

    bool cast(
        const glm::vec3 &origin,
        const glm::vec3 &dir,
        float maxDist,
        uint32_t &outSurface,
        float &outT,
        float &outU,
        float &outV) const {
        VoxelKey cell = voxelOf(origin, _cellSize);
        const auto sgn = [](float v) -> int { return (v > 0.0f) ? 1 : ((v < 0.0f) ? -1 : 0); };
        const int stepX = sgn(dir.x);
        const int stepY = sgn(dir.y);
        const int stepZ = sgn(dir.z);
        const float inf = std::numeric_limits<float>::infinity();
        const auto boundary = [&](int c, int step, float o, float d) -> float {
            if (step == 0 || std::abs(d) < 1e-8f) {
                return inf;
            }
            float edge = static_cast<float>(c + (step > 0 ? 1 : 0)) * _cellSize;
            return (edge - o) / d;
        };
        float nextX = boundary(cell.x, stepX, origin.x, dir.x);
        float nextY = boundary(cell.y, stepY, origin.y, dir.y);
        float nextZ = boundary(cell.z, stepZ, origin.z, dir.z);
        const float deltaX = (stepX == 0 || std::abs(dir.x) < 1e-8f) ? inf : (_cellSize / std::abs(dir.x));
        const float deltaY = (stepY == 0 || std::abs(dir.y) < 1e-8f) ? inf : (_cellSize / std::abs(dir.y));
        const float deltaZ = (stepZ == 0 || std::abs(dir.z) < 1e-8f) ? inf : (_cellSize / std::abs(dir.z));

        bool found = false;
        float bestT = maxDist;
        uint32_t bestIdx = 0;
        float bestU = 0.0f;
        float bestV = 0.0f;

        for (int iter = 0; iter < 128; ++iter) {
            auto it = _cells.find(cell);
            if (it != _cells.end()) {
                for (uint32_t idx : it->second) {
                    float t = 0.0f, u = 0.0f, v = 0.0f;
                    if (rayHitTriangleUV(origin, dir, _surfaces[idx].corners, bestT, t, u, v)) {
                        found = true;
                        bestT = t;
                        bestIdx = idx;
                        bestU = u;
                        bestV = v;
                    }
                }
            }
            const float exitT = std::min(nextX, std::min(nextY, nextZ));
            if ((found && bestT <= exitT) || exitT > maxDist) {
                break;
            }
            if (nextX <= nextY && nextX <= nextZ) {
                cell.x += stepX;
                nextX += deltaX;
            } else if (nextY <= nextZ) {
                cell.y += stepY;
                nextY += deltaY;
            } else {
                cell.z += stepZ;
                nextZ += deltaZ;
            }
        }
        if (!found) {
            return false;
        }
        outSurface = bestIdx;
        outT = bestT;
        outU = bestU;
        outV = bestV;
        return true;
    }

private:
    const std::vector<ProbeTriangle> &_surfaces;
    float _cellSize;
    std::unordered_map<VoxelKey, std::vector<uint32_t>, VoxelKeyHash> _cells;
};

void orthonormalBasis(const glm::vec3 &n, glm::vec3 &outSide, glm::vec3 &outAcross) {
    const glm::vec3 up = (std::abs(n.z) < 0.9f) ? glm::vec3(0.0f, 0.0f, 1.0f) : glm::vec3(1.0f, 0.0f, 0.0f);
    outSide = glm::normalize(glm::cross(up, n));
    outAcross = glm::cross(n, outSide);
}

bool walkableHeightAt(const glm::vec3 &a, const glm::vec3 &b, const glm::vec3 &c, float x, float y, float &outZ) {
    const float denom = (b.y - c.y) * (a.x - c.x) + (c.x - b.x) * (a.y - c.y);
    if (std::abs(denom) < 1e-6f) {
        return false;
    }
    const float l1 = ((b.y - c.y) * (x - c.x) + (c.x - b.x) * (y - c.y)) / denom;
    const float l2 = ((c.y - a.y) * (x - c.x) + (a.x - c.x) * (y - c.y)) / denom;
    const float l3 = 1.0f - l1 - l2;
    if (l1 < -1e-4f || l2 < -1e-4f || l3 < -1e-4f) {
        return false;
    }
    outZ = l1 * a.z + l2 * b.z + l3 * c.z;
    return true;
}

} // namespace

glm::vec3 DecodedTextureRGB::sample(const glm::vec2 &uv) const {
    if (width <= 0 || height <= 0 || rgb.empty()) {
        return glm::vec3(1.0f);
    }
    const float x = uv.x * static_cast<float>(width) - 0.5f;
    const float y = uv.y * static_cast<float>(height) - 0.5f;
    const float x0f = std::floor(x);
    const float y0f = std::floor(y);
    const float fx = x - x0f;
    const float fy = y - y0f;
    const int x0 = static_cast<int>(x0f);
    const int y0 = static_cast<int>(y0f);
    const auto fetch = [&](int tx, int ty) -> const glm::vec3 & {
        if (clamp) {
            tx = std::clamp(tx, 0, width - 1);
            ty = std::clamp(ty, 0, height - 1);
        } else {
            tx = ((tx % width) + width) % width;
            ty = ((ty % height) + height) % height;
        }
        return rgb[static_cast<size_t>(ty) * static_cast<size_t>(width) + static_cast<size_t>(tx)];
    };
    const glm::vec3 top = glm::mix(fetch(x0, y0), fetch(x0 + 1, y0), fx);
    const glm::vec3 bot = glm::mix(fetch(x0, y0 + 1), fetch(x0 + 1, y0 + 1), fx);
    return glm::mix(top, bot, fy);
}

DecodedTextureRGB decodeTextureRGB(const graphics::Texture &texture, int maxSide) {
    DecodedTextureRGB out;
    const int w = texture.width();
    const int h = texture.height();
    if (w <= 0 || h <= 0 || texture.layers().empty() || !texture.layers().front().pixels) {
        return out;
    }
    const auto &pixels = *texture.layers().front().pixels;
    const auto fmt = texture.pixelFormat();

    std::vector<glm::vec3> fullRgb;
    if (fmt == graphics::PixelFormat::DXT1 || fmt == graphics::PixelFormat::DXT5) {
        const bool isDxt5 = (fmt == graphics::PixelFormat::DXT5);
        const uint32_t bx = static_cast<uint32_t>((w + 3) / 4);
        const uint32_t by = static_cast<uint32_t>((h + 3) / 4);
        const size_t needed = static_cast<size_t>(bx) * static_cast<size_t>(by) * (isDxt5 ? 16 : 8);
        if (pixels.size() < needed) {
            return out;
        }
        std::vector<uint32_t> packed(static_cast<size_t>(w) * static_cast<size_t>(h), 0);
        const auto *raw = reinterpret_cast<const uint8_t *>(pixels.data());
        if (isDxt5) {
            graphics::decompressDXT5(static_cast<uint32_t>(w), static_cast<uint32_t>(h), raw, packed.data());
        } else {
            graphics::decompressDXT1(static_cast<uint32_t>(w), static_cast<uint32_t>(h), raw, packed.data());
        }
        fullRgb.resize(packed.size());
        for (size_t i = 0; i < packed.size(); ++i) {
            const uint32_t px = packed[i];
            fullRgb[i] = glm::vec3(
                static_cast<float>((px >> 24) & 0xFF) / 255.0f,
                static_cast<float>((px >> 16) & 0xFF) / 255.0f,
                static_cast<float>((px >> 8) & 0xFF) / 255.0f);
        }
    } else if (fmt == graphics::PixelFormat::RGB8 || fmt == graphics::PixelFormat::BGR8 ||
               fmt == graphics::PixelFormat::RGBA8 || fmt == graphics::PixelFormat::BGRA8) {
        const size_t bpp = (fmt == graphics::PixelFormat::RGB8 || fmt == graphics::PixelFormat::BGR8) ? 3 : 4;
        const bool bgr = (fmt == graphics::PixelFormat::BGR8 || fmt == graphics::PixelFormat::BGRA8);
        const size_t count = static_cast<size_t>(w) * static_cast<size_t>(h);
        if (pixels.size() < count * bpp) {
            return out;
        }
        fullRgb.resize(count);
        const auto *raw = reinterpret_cast<const uint8_t *>(pixels.data());
        for (size_t i = 0; i < count; ++i) {
            const float c0 = static_cast<float>(raw[i * bpp + 0]) / 255.0f;
            const float c1 = static_cast<float>(raw[i * bpp + 1]) / 255.0f;
            const float c2 = static_cast<float>(raw[i * bpp + 2]) / 255.0f;
            fullRgb[i] = bgr ? glm::vec3(c2, c1, c0) : glm::vec3(c0, c1, c2);
        }
    } else {
        return out;
    }

    int step = 1;
    const int longest = std::max(w, h);
    if (maxSide > 0 && longest > maxSide) {
        step = std::max(1, (longest + maxSide - 1) / maxSide);
    }
    if (step == 1) {
        out.width = w;
        out.height = h;
        out.rgb = std::move(fullRgb);
        return out;
    }
    const int dw = std::max(1, w / step);
    const int dh = std::max(1, h / step);
    out.width = dw;
    out.height = dh;
    out.rgb.resize(static_cast<size_t>(dw) * static_cast<size_t>(dh), glm::vec3(0.0f));
    for (int y = 0; y < dh; ++y) {
        for (int x = 0; x < dw; ++x) {
            glm::vec3 sum(0.0f);
            int samples = 0;
            for (int sy = 0; sy < step && (y * step + sy) < h; ++sy) {
                for (int sx = 0; sx < step && (x * step + sx) < w; ++sx) {
                    sum += fullRgb[static_cast<size_t>(y * step + sy) * static_cast<size_t>(w) + static_cast<size_t>(x * step + sx)];
                    ++samples;
                }
            }
            out.rgb[static_cast<size_t>(y) * static_cast<size_t>(dw) + static_cast<size_t>(x)] =
                samples > 0 ? (sum / static_cast<float>(samples)) : glm::vec3(1.0f);
        }
    }
    return out;
}

void LightProbeGrid::clear() {
    _probes.clear();
    _grid.clear();
}

void LightProbeGrid::build(
    const std::vector<ProbeTriangle> &surfaces,
    const std::vector<DecodedTextureRGB> &lightmaps,
    const std::vector<DecodedTextureRGB> &diffuses,
    const std::vector<glm::vec3> &probePositions) {
    clear();
    if (surfaces.empty() || probePositions.empty()) {
        return;
    }

    glm::vec3 pMin(std::numeric_limits<float>::max());
    glm::vec3 pMax(std::numeric_limits<float>::lowest());
    for (const auto &p : probePositions) {
        pMin = glm::min(pMin, p);
        pMax = glm::max(pMax, p);
    }
    pMin -= glm::vec3(kSightReach + 2.0f);
    pMax += glm::vec3(kSightReach + 2.0f);

    SurfaceGrid rayGrid(surfaces, pMin, pMax, kCellSize);
    const float leanCos = std::cos(kRayLean);
    const float leanSin = std::sin(kRayLean);

    for (const glm::vec3 &pos : probePositions) {
        LightProbe probe;
        probe.position = pos;
        std::array<bool, 6> hitAny {};

        for (int slot = 0; slot < 6; ++slot) {
            const glm::vec3 &facing = kProbeAxes[slot];
            const bool fromFloor = (slot == kAboveSlot);
            const glm::vec3 castDir = fromFloor ? -facing : facing;
            const float reach = fromFloor ? kFloorReach : kSightReach;

            glm::vec3 side, across;
            orthonormalBasis(castDir, side, across);
            const std::array<std::pair<glm::vec3, float>, 5> rays {{
                {castDir, 1.0f},
                {glm::normalize(castDir * leanCos + side * leanSin), leanCos},
                {glm::normalize(castDir * leanCos - side * leanSin), leanCos},
                {glm::normalize(castDir * leanCos + across * leanSin), leanCos},
                {glm::normalize(castDir * leanCos - across * leanSin), leanCos},
            }};

            glm::vec3 sum(0.0f);
            float weightSum = 0.0f;

            for (const auto &[dir, rayWeight] : rays) {
                uint32_t surfIdx = 0;
                float t = 0.0f, u = 0.0f, v = 0.0f;
                if (!rayGrid.cast(pos, dir, reach, surfIdx, t, u, v)) {
                    continue;
                }
                const ProbeTriangle &tri = surfaces[surfIdx];
                if (fromFloor) {
                    if (tri.lightmapIdx < 0 || static_cast<size_t>(tri.lightmapIdx) >= lightmaps.size() ||
                        lightmaps[tri.lightmapIdx].empty()) {
                        continue;
                    }
                    if (glm::dot(tri.normal, facing) < kFacingMin) {
                        continue;
                    }
                    const float w0 = 1.0f - u - v;
                    const glm::vec2 uv = tri.lmUv[0] * w0 + tri.lmUv[1] * u + tri.lmUv[2] * v;
                    const glm::vec3 lmSample = lightmaps[tri.lightmapIdx].sample(uv);
                    const float w = rayWeight / (1.0f + 0.5f * t);
                    sum += lmSample * w;
                    weightSum += w;
                } else {
                    if (glm::dot(tri.normal, dir) > -kFacingMin) {
                        continue;
                    }
                    const float w0 = 1.0f - u - v;
                    glm::vec3 lmCol(0.0f);
                    if (tri.lightmapIdx >= 0 && static_cast<size_t>(tri.lightmapIdx) < lightmaps.size() &&
                        !lightmaps[tri.lightmapIdx].empty()) {
                        const glm::vec2 lmUv = tri.lmUv[0] * w0 + tri.lmUv[1] * u + tri.lmUv[2] * v;
                        lmCol = lightmaps[tri.lightmapIdx].sample(lmUv);
                    }
                    glm::vec3 texCol(0.65f);
                    if (tri.diffuseIdx >= 0 && static_cast<size_t>(tri.diffuseIdx) < diffuses.size() &&
                        !diffuses[tri.diffuseIdx].empty()) {
                        const glm::vec2 dUv = tri.diffUv[0] * w0 + tri.diffUv[1] * u + tri.diffUv[2] * v;
                        texCol = diffuses[tri.diffuseIdx].sample(dUv);
                    }
                    const glm::vec3 drawn = glm::clamp(lmCol + tri.selfIllum, glm::vec3(0.0f), glm::vec3(1.0f)) * texCol;
                    sum += drawn * rayWeight;
                    weightSum += rayWeight;
                }
            }

            if (weightSum > 0.0f) {
                probe.faces[slot] = sum / weightSum;
                hitAny[slot] = true;
            }
        }

        glm::vec3 sideSum(0.0f);
        int sideCount = 0;
        for (int slot = 0; slot < 6; ++slot) {
            if (slot != kAboveSlot && hitAny[slot]) {
                sideSum += probe.faces[slot];
                ++sideCount;
            }
        }
        const glm::vec3 sideMean = (sideCount > 0) ? (sideSum / static_cast<float>(sideCount)) : glm::vec3(0.0f);
        for (int slot = 0; slot < 6; ++slot) {
            if (hitAny[slot]) {
                continue;
            }
            if (slot == kAboveSlot) {
                probe.faces[slot] = (sideCount > 0) ? sideMean : glm::vec3(0.0f);
            } else if (sideCount > 0) {
                probe.faces[slot] = sideMean;
            } else if (hitAny[kAboveSlot]) {
                probe.faces[slot] = probe.faces[kAboveSlot] * kUnseenSideShare;
            }
        }

        probe.valid = std::any_of(hitAny.begin(), hitAny.end(), [](bool v) { return v; });
        if (probe.valid) {
            const uint32_t idx = static_cast<uint32_t>(_probes.size());
            _probes.push_back(probe);
            const CellKey key {
                static_cast<int>(std::floor(probe.position.x / kProbeSpacing)),
                static_cast<int>(std::floor(probe.position.y / kProbeSpacing)),
            };
            _grid[key].push_back(idx);
        }
    }
}

bool LightProbeGrid::sample(const glm::vec3 &worldPos, std::array<glm::vec3, 6> &outFaces) const {
    if (_probes.empty()) {
        return false;
    }
    const glm::vec3 samplePos = worldPos + glm::vec3(0.0f, 0.0f, kProbeHeight);
    const int cx = static_cast<int>(std::floor(samplePos.x / kProbeSpacing));
    const int cy = static_cast<int>(std::floor(samplePos.y / kProbeSpacing));
    const int span = static_cast<int>(std::ceil(kBlendReach / kProbeSpacing));

    std::array<glm::vec3, 6> accum {};
    float totalWeight = 0.0f;

    for (int dx = -span; dx <= span; ++dx) {
        for (int dy = -span; dy <= span; ++dy) {
            auto it = _grid.find(CellKey {cx + dx, cy + dy});
            if (it == _grid.end()) {
                continue;
            }
            for (uint32_t idx : it->second) {
                const LightProbe &probe = _probes[idx];
                const float dz = std::abs(probe.position.z - samplePos.z);
                if (dz >= kBlendZ) {
                    continue;
                }
                const float dxy = glm::distance(
                    glm::vec2(probe.position.x, probe.position.y),
                    glm::vec2(samplePos.x, samplePos.y));
                if (dxy >= kBlendReach) {
                    continue;
                }
                const float wxy = std::max(1e-4f, (1.0f - dxy / kBlendReach) * (1.0f - dxy / kBlendReach));
                const float wz = std::max(1e-3f, 1.0f - dz / kBlendZ);
                const float w = wxy * wz;
                for (int s = 0; s < 6; ++s) {
                    accum[s] += probe.faces[s] * w;
                }
                totalWeight += w;
            }
        }
    }

    if (totalWeight <= 0.0f) {
        return false;
    }
    for (int s = 0; s < 6; ++s) {
        outFaces[s] = accum[s] / totalWeight;
    }
    return true;
}

std::vector<glm::vec3> generateProbePositionsFromWalkmeshes(
    const std::vector<const graphics::Walkmesh *> &walkmeshes,
    float spacing,
    float height,
    float storeyGap) {
    struct WalkTri {
        glm::vec3 v[3];
    };
    std::vector<WalkTri> walkableTris;
    glm::vec3 bMin(std::numeric_limits<float>::max());
    glm::vec3 bMax(std::numeric_limits<float>::lowest());

    for (const auto *wm : walkmeshes) {
        if (!wm) {
            continue;
        }
        for (size_t i = 0; i < wm->faces.size(); ++i) {
            auto face = wm->getFace(static_cast<uint32_t>(i));
            if (face.normal.z < 0.25f) {
                continue;
            }
            WalkTri wt {{face.vertices[0], face.vertices[1], face.vertices[2]}};
            walkableTris.push_back(wt);
            for (const auto &v : wt.v) {
                bMin = glm::min(bMin, v);
                bMax = glm::max(bMax, v);
            }
        }
    }
    if (walkableTris.empty() || spacing <= 0.1f) {
        return {};
    }

    std::vector<glm::vec3> out;
    const int x0 = static_cast<int>(std::ceil(bMin.x / spacing));
    const int x1 = static_cast<int>(std::floor(bMax.x / spacing));
    const int y0 = static_cast<int>(std::ceil(bMin.y / spacing));
    const int y1 = static_cast<int>(std::floor(bMax.y / spacing));

    std::vector<float> zHits;
    for (int gx = x0; gx <= x1; ++gx) {
        for (int gy = y0; gy <= y1; ++gy) {
            const float x = static_cast<float>(gx) * spacing;
            const float y = static_cast<float>(gy) * spacing;
            zHits.clear();
            for (const auto &wt : walkableTris) {
                float z = 0.0f;
                if (walkableHeightAt(wt.v[0], wt.v[1], wt.v[2], x, y, z)) {
                    zHits.push_back(z);
                }
            }
            if (zHits.empty()) {
                continue;
            }
            std::sort(zHits.begin(), zHits.end());
            float lastZ = -1e9f;
            for (float z : zHits) {
                if (std::abs(z - lastZ) >= storeyGap) {
                    out.emplace_back(x, y, z + height);
                    lastZ = z;
                }
            }
        }
    }
    if (out.empty()) {
        const auto &wt = walkableTris.front();
        glm::vec3 center = (wt.v[0] + wt.v[1] + wt.v[2]) / 3.0f;
        out.push_back(center + glm::vec3(0.0f, 0.0f, height));
    }
    return out;
}

bool buildContactShadowCapsule(
    const glm::vec3 &aabbMin,
    const glm::vec3 &aabbMax,
    float strength,
    graphics::ContactShadowCapsule &outCapsule) {
    if (strength <= 0.01f) {
        return false;
    }
    const glm::vec3 extent = aabbMax - aabbMin;
    if (extent.x <= 0.05f || extent.y <= 0.05f || extent.z <= 0.25f) {
        return false;
    }
    if (extent.x > 6.0f || extent.y > 6.0f || extent.z > 6.0f) {
        return false;
    }
    const glm::vec2 centerXY = 0.5f * glm::vec2(aabbMin.x + aabbMax.x, aabbMin.y + aabbMax.y);
    const float radius = std::clamp(0.42f * std::min(extent.x, extent.y), 0.16f, 0.72f);
    const float baseZ = std::min(aabbMin.z + radius * 0.50f, aabbMax.z);
    const float topZ = std::max(baseZ + 0.05f, aabbMax.z - radius * 0.50f);
    outCapsule.baseRadius = glm::vec4(centerXY.x, centerXY.y, baseZ, radius);
    outCapsule.topStrength = glm::vec4(centerXY.x, centerXY.y, topZ, std::clamp(strength, 0.0f, 1.0f));
    return true;
}

} // namespace scene

} // namespace reone

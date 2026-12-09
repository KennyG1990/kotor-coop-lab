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

#include "reone/game/saberclash.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <cmath>
#include <functional>
#include <limits>
#include <optional>
#include <string>

#include <glm/geometric.hpp>

#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/graphics/model.h"
#include "reone/graphics/texture.h"
#include "reone/scene/lightprobes.h"
#include "reone/scene/node/mesh.h"
#include "reone/scene/node/model.h"

namespace reone {

namespace game {

namespace {

std::string toLowerAscii(const std::string &s) {
    std::string out = s;
    for (char &ch : out) {
        ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
    }
    return out;
}

std::optional<glm::vec3> keywordBladeColor(const std::string &texName) {
    const std::string low = toLowerAscii(texName);
    if (low.find("red") != std::string::npos || low.find("crim") != std::string::npos) {
        return glm::vec3(1.0f, 0.20f, 0.16f);
    }
    if (low.find("blu") != std::string::npos) {
        return glm::vec3(0.24f, 0.56f, 1.0f);
    }
    if (low.find("gre") != std::string::npos) {
        return glm::vec3(0.24f, 1.0f, 0.36f);
    }
    if (low.find("yel") != std::string::npos || low.find("gold") != std::string::npos) {
        return glm::vec3(1.0f, 0.88f, 0.22f);
    }
    if (low.find("vio") != std::string::npos || low.find("pur") != std::string::npos) {
        return glm::vec3(0.76f, 0.30f, 1.0f);
    }
    if (low.find("ora") != std::string::npos) {
        return glm::vec3(1.0f, 0.52f, 0.14f);
    }
    if (low.find("cya") != std::string::npos) {
        return glm::vec3(0.28f, 0.94f, 1.0f);
    }
    if (low.find("vir") != std::string::npos) {
        return glm::vec3(0.42f, 1.0f, 0.62f);
    }
    if (low.find("brz") != std::string::npos || low.find("bron") != std::string::npos) {
        return glm::vec3(0.92f, 0.54f, 0.24f);
    }
    if (low.find("sil") != std::string::npos || low.find("whi") != std::string::npos) {
        return glm::vec3(0.88f, 0.94f, 1.0f);
    }
    return std::nullopt;
}

void collectBladeMeshes(
    const scene::SceneNode &node,
    const scene::ModelSceneNode &weaponRoot,
    std::vector<const scene::MeshSceneNode *> &outMeshes) {
    if (&node != &weaponRoot && node.type() == scene::SceneNodeType::Model) {
        return;
    }
    if (node.type() == scene::SceneNodeType::Mesh) {
        const auto &meshNode = static_cast<const scene::MeshSceneNode &>(node);
        if (meshNode.modelNode().isSaberMesh() || meshNode.isGlowMesh()) {
            outMeshes.push_back(&meshNode);
        }
    }
    for (const auto *child : node.children()) {
        if (child) {
            collectBladeMeshes(*child, weaponRoot, outMeshes);
        }
    }
}

} // namespace

SegmentClosestResult closestSegmentPoints(
    const glm::vec3 &a0,
    const glm::vec3 &a1,
    const glm::vec3 &b0,
    const glm::vec3 &b1) {
    SegmentClosestResult res;
    const glm::vec3 d1 = a1 - a0;
    const glm::vec3 d2 = b1 - b0;
    const glm::vec3 r = a0 - b0;
    const float a = glm::dot(d1, d1);
    const float e = glm::dot(d2, d2);
    const float f = glm::dot(d2, r);
    constexpr float kEps = 1e-6f;

    float s = 0.0f;
    float t = 0.0f;
    bool isParallel = false;

    if (a <= kEps && e <= kEps) {
        s = 0.0f;
        t = 0.0f;
    } else if (a <= kEps) {
        s = 0.0f;
        t = std::clamp(f / e, 0.0f, 1.0f);
    } else {
        const float c = glm::dot(d1, r);
        if (e <= kEps) {
            t = 0.0f;
            s = std::clamp(-c / a, 0.0f, 1.0f);
        } else {
            const float b = glm::dot(d1, d2);
            const float denom = a * e - b * b;
            if (std::abs(denom) <= kEps * a * e + 1e-8f) {
                isParallel = true;
                const float b0OnA = std::clamp(-c / a, 0.0f, 1.0f);
                const float b1OnA = std::clamp((b - c) / a, 0.0f, 1.0f);
                s = 0.5f * (b0OnA + b1OnA);
                t = std::clamp((b * s + f) / e, 0.0f, 1.0f);
            } else {
                s = std::clamp((b * f - c * e) / denom, 0.0f, 1.0f);
                t = (b * s + f) / e;
                if (t < 0.0f) {
                    t = 0.0f;
                    s = std::clamp(-c / a, 0.0f, 1.0f);
                } else if (t > 1.0f) {
                    t = 1.0f;
                    s = std::clamp((b - c) / a, 0.0f, 1.0f);
                }
            }
        }
    }

    res.paramA = s;
    res.paramB = t;
    res.parallel = isParallel;
    res.pointA = a0 + d1 * s;
    res.pointB = b0 + d2 * t;
    res.midpoint = 0.5f * (res.pointA + res.pointB);
    res.distance = glm::distance(res.pointA, res.pointB);

    const glm::vec3 n = glm::cross(d1, d2);
    const float nLen = glm::length(n);
    if (nLen > 1e-4f) {
        res.clashNormal = n / nLen;
    } else {
        const glm::vec3 diff = res.pointB - res.pointA;
        const float diffLen = glm::length(diff);
        res.clashNormal = (diffLen > 1e-4f) ? (diff / diffLen) : glm::vec3(0.0f, 0.0f, 1.0f);
    }
    return res;
}

glm::vec3 blendClashColors(const glm::vec3 &colorA, const glm::vec3 &colorB) {
    const glm::vec3 mixed = 0.5f * (colorA + colorB);
    const glm::vec3 incandescent(1.0f, 0.96f, 0.88f);
    return glm::clamp(glm::mix(mixed, incandescent, 0.35f), glm::vec3(0.10f), glm::vec3(1.0f));
}

glm::vec3 extractSaberBladeColor(const scene::ModelSceneNode &weaponModel) {
    std::vector<const scene::MeshSceneNode *> bladeMeshes;
    collectBladeMeshes(weaponModel, weaponModel, bladeMeshes);

    for (const auto *meshNode : bladeMeshes) {
        const graphics::Texture *tex = meshNode->diffuseTexture();
        if (!tex) {
            continue;
        }
        auto decoded = scene::decodeTextureRGB(*tex, 16);
        if (!decoded.empty()) {
            glm::vec3 accum(0.0f);
            float weightSum = 0.0f;
            for (const glm::vec3 &px : decoded.rgb) {
                const float maxC = std::max({px.r, px.g, px.b});
                const float minC = std::min({px.r, px.g, px.b});
                const float chroma = maxC - minC;
                if (maxC > 0.25f) {
                    const float w = maxC * (0.25f + chroma * 3.0f);
                    accum += px * w;
                    weightSum += w;
                }
            }
            if (weightSum > 1e-4f) {
                glm::vec3 avg = accum / weightSum;
                const float peak = std::max({avg.r, avg.g, avg.b});
                if (peak > 1e-3f) {
                    avg /= peak;
                }
                return glm::clamp(avg, glm::vec3(0.10f), glm::vec3(1.0f));
            }
        }
        if (auto kw = keywordBladeColor(tex->name())) {
            return *kw;
        }
    }
    return glm::vec3(0.65f, 0.85f, 1.0f);
}

std::vector<SaberBladeSegment> extractCreatureSaberSegments(const Creature &creature) {
    std::vector<SaberBladeSegment> out;
    if (!creature.areLightsabersPowered() || creature.isDead() || creature.sceneHidesWeapons()) {
        return out;
    }
    auto sceneNode = creature.sceneNode();
    if (!sceneNode || sceneNode->type() != scene::SceneNodeType::Model) {
        return out;
    }
    const auto &body = static_cast<const scene::ModelSceneNode &>(*sceneNode);

    const std::array<std::pair<const char *, bool>, 2> slots {{
        {"rhand", false},
        {"lhand", true},
    }};
    for (const auto &[handBone, isOffHand] : slots) {
        const auto *weapon = dynamic_cast<const scene::ModelSceneNode *>(body.getAttachment(handBone));
        if (!weapon || weapon->model().classification() != graphics::MdlClassification::lightsaber) {
            continue;
        }
        if (!body.isAttachmentOnBone(handBone, handBone)) {
            continue;
        }
        const std::string anim = weapon->activeAnimationName();
        if (anim == "off" || anim == "powerdown") {
            continue;
        }
        const auto item = creature.getEquippedItem(isOffHand ? InventorySlots::leftWeapon : InventorySlots::rightWeapon);
        const bool isDouble = item && item->weaponWield() == WeaponWield::DoubleBladedSword;
        const glm::vec3 color = extractSaberBladeColor(*weapon);

        std::vector<const scene::MeshSceneNode *> bladeMeshes;
        collectBladeMeshes(*weapon, *weapon, bladeMeshes);

        std::vector<SaberBladeSegment> handSegs;
        for (const auto *meshNode : bladeMeshes) {
            auto triMesh = meshNode->modelNode().mesh();
            if (!triMesh || !triMesh->mesh || triMesh->mesh->aabb().isDegenerate()) {
                continue;
            }
            const graphics::AABB &localAabb = triMesh->mesh->aabb();
            const glm::vec3 size = localAabb.max() - localAabb.min();
            int axis = 2;
            if (size.x >= size.y && size.x >= size.z) {
                axis = 0;
            } else if (size.y >= size.z) {
                axis = 1;
            }
            if (size[axis] < 0.35f) {
                continue;
            }
            const glm::vec3 center = 0.5f * (localAabb.min() + localAabb.max());
            glm::vec3 localA = center;
            glm::vec3 localB = center;
            localA[axis] = localAabb.min()[axis];
            localB[axis] = localAabb.max()[axis];
            const glm::mat4 &xf = meshNode->absoluteTransform();
            glm::vec3 worldA = glm::vec3(xf * glm::vec4(localA, 1.0f));
            glm::vec3 worldB = glm::vec3(xf * glm::vec4(localB, 1.0f));
            const glm::vec3 hiltPos = weapon->origin();
            if (glm::distance(worldB, hiltPos) < glm::distance(worldA, hiltPos)) {
                std::swap(worldA, worldB);
            }
            const glm::vec3 segMid = 0.5f * (worldA + worldB);
            const bool duplicateCrossPlane = std::any_of(handSegs.begin(), handSegs.end(), [&](const SaberBladeSegment &existing) {
                return glm::distance(0.5f * (existing.hilt + existing.tip), segMid) < 0.25f;
            });
            if (!duplicateCrossPlane) {
                handSegs.push_back(SaberBladeSegment {worldA, worldB, color, isDouble, isOffHand});
            }
        }

        if (!handSegs.empty()) {
            if (isDouble && handSegs.size() == 1) {
                const glm::vec3 hilt = weapon->origin();
                const glm::vec3 dir = glm::normalize(handSegs.front().tip - handSegs.front().hilt);
                if (glm::distance(handSegs.front().hilt, handSegs.front().tip) < 1.5f) {
                    handSegs.push_back(SaberBladeSegment {hilt, hilt - dir * 1.05f, color, true, isOffHand});
                }
            }
            out.insert(out.end(), handSegs.begin(), handSegs.end());
        } else {
            const glm::mat4 &xf = weapon->absoluteTransform();
            const glm::vec3 hilt = weapon->origin();
            const glm::vec3 dir = glm::normalize(glm::vec3(xf * glm::vec4(0.0f, 0.0f, 1.0f, 0.0f)));
            out.push_back(SaberBladeSegment {hilt + dir * 0.08f, hilt + dir * 1.13f, color, isDouble, isOffHand});
            if (isDouble) {
                out.push_back(SaberBladeSegment {hilt - dir * 0.08f, hilt - dir * 1.13f, color, true, isOffHand});
            }
        }
    }
    return out;
}

glm::vec3 computeRicochetDirection(
    const glm::vec3 &incomingDir,
    const glm::vec3 &defenderForward,
    float yawScatterRad,
    float pitchScatterRad) {
    glm::vec3 outBase(0.0f, 1.0f, 0.0f);
    const float inLen = glm::length(incomingDir);
    const float fwdLen = glm::length(defenderForward);
    if (inLen > 1e-4f && fwdLen > 1e-4f) {
        outBase = glm::normalize((-incomingDir / inLen) + 0.65f * (defenderForward / fwdLen));
    } else if (inLen > 1e-4f) {
        outBase = -incomingDir / inLen;
    } else if (fwdLen > 1e-4f) {
        outBase = defenderForward / fwdLen;
    }

    const float cy = std::cos(yawScatterRad);
    const float sy = std::sin(yawScatterRad);
    glm::vec3 rotated(
        outBase.x * cy - outBase.y * sy,
        outBase.x * sy + outBase.y * cy,
        outBase.z + std::sin(pitchScatterRad) * 0.55f);
    rotated.z = std::clamp(rotated.z, -0.35f, 0.55f);
    const float len = glm::length(rotated);
    if (len < 1e-4f || !std::isfinite(len)) {
        return glm::vec3(0.0f, 1.0f, 0.15f);
    }
    return rotated / len;
}

namespace {

std::atomic<uint64_t> g_totalSaberClashes {0};
std::atomic<uint64_t> g_totalBoltRicochets {0};
std::atomic<uint64_t> g_totalRedirectShots {0};
std::atomic<uint64_t> g_totalWallSlams {0};

} // namespace

uint64_t totalSaberClashCount() {
    return g_totalSaberClashes.load(std::memory_order_relaxed);
}

void incrementSaberClashCount() {
    g_totalSaberClashes.fetch_add(1, std::memory_order_relaxed);
}

uint64_t totalBoltRicochetCount() {
    return g_totalBoltRicochets.load(std::memory_order_relaxed);
}

void incrementBoltRicochetCount() {
    g_totalBoltRicochets.fetch_add(1, std::memory_order_relaxed);
}

uint64_t totalRedirectShotCount() {
    return g_totalRedirectShots.load(std::memory_order_relaxed);
}

void incrementRedirectShotCount() {
    g_totalRedirectShots.fetch_add(1, std::memory_order_relaxed);
}

uint64_t totalWallSlamCount() {
    return g_totalWallSlams.load(std::memory_order_relaxed);
}

void incrementWallSlamCount() {
    g_totalWallSlams.fetch_add(1, std::memory_order_relaxed);
}

} // namespace game

} // namespace reone

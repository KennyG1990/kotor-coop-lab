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

#include "reone/scene/hiltstow.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <functional>
#include <vector>

#include <glm/ext/matrix_transform.hpp>
#include <glm/gtc/constants.hpp>

#include "reone/scene/node/mesh.h"
#include "reone/scene/node/model.h"

namespace reone {

namespace scene {

namespace {

constexpr float kDefaultHipLateralOffset = 0.195f;
constexpr float kHiltClearanceRadius = 0.025f;

std::string toLowerCopy(const std::string &s) {
    std::string out = s;
    for (char &ch : out) {
        ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
    }
    return out;
}

glm::mat4 computeRestTransformToRoot(const graphics::ModelNode &node) {
    std::vector<const graphics::ModelNode *> chain;
    for (const graphics::ModelNode *cur = &node; cur; cur = cur->parent()) {
        chain.push_back(cur);
    }
    glm::mat4 mat(1.0f);
    for (auto it = chain.rbegin(); it != chain.rend(); ++it) {
        const glm::mat4 local =
            glm::translate(glm::mat4(1.0f), (*it)->restPosition()) *
            glm::mat4_cast((*it)->restOrientation());
        mat *= local;
    }
    return mat;
}

const ModelNodeSceneNode *findBoneCaseInsensitive(const ModelSceneNode &bodyModel, const std::string &name) {
    auto &nonConst = const_cast<ModelSceneNode &>(bodyModel);
    if (auto *direct = nonConst.getNodeByName(name)) {
        return direct;
    }
    std::string needle = toLowerCopy(name);
    std::function<const ModelNodeSceneNode *(const SceneNode &)> walk = [&](const SceneNode &cur) -> const ModelNodeSceneNode * {
        if (&cur != &bodyModel && cur.type() == SceneNodeType::Model) {
            return nullptr;
        }
        if (cur.type() == SceneNodeType::Dummy || cur.type() == SceneNodeType::Mesh) {
            auto &mn = static_cast<const ModelNodeSceneNode &>(cur);
            if (toLowerCopy(mn.modelNode().name()) == needle) {
                return &mn;
            }
        }
        for (const auto *child : cur.children()) {
            if (child) {
                if (auto *found = walk(*child)) {
                    return found;
                }
            }
        }
        return nullptr;
    };
    return walk(bodyModel);
}

bool isArmOrHandExcludedNodeName(const std::string &nodeName) {
    const std::string low = toLowerCopy(nodeName);
    static constexpr std::array<const char *, 9> kExcludedTokens {
        "rarm",
        "larm",
        "rhand",
        "lhand",
        "sleeve",
        "bicep",
        "forearm",
        "fngr",
        "thumb",
    };
    for (const char *tok : kExcludedTokens) {
        if (low.find(tok) != std::string::npos) {
            return true;
        }
    }
    return false;
}

void collectRigidHipAbsX(
    const SceneNode &node,
    const ModelSceneNode &bodyModel,
    float hipZ,
    float hipY,
    std::vector<float> &outAbsX) {
    if (&node != &bodyModel && node.type() == SceneNodeType::Model) {
        const auto &subModel = static_cast<const ModelSceneNode &>(node);
        if (subModel.usage() == ModelUsage::Equipment) {
            return;
        }
    }
    if (node.type() == SceneNodeType::Mesh) {
        const auto &meshScene = static_cast<const MeshSceneNode &>(node);
        const auto &mn = meshScene.modelNode();
        auto triMesh = mn.mesh();
        if (triMesh && triMesh->mesh && triMesh->render &&
            !mn.isDanglymesh() && !mn.isAABBMesh() && !mn.isSaberMesh() &&
            !meshScene.isSkybox() && !meshScene.isTransparent() &&
            !isRobeSkirtExcludedNodeName(mn.name()) &&
            !isArmOrHandExcludedNodeName(mn.name())) {
            const glm::mat4 toRoot = computeRestTransformToRoot(mn);
            const auto &verts = triMesh->mesh->vertices();
            for (const auto &v : verts) {
                glm::vec3 p = glm::vec3(toRoot * glm::vec4(v.position, 1.0f));
                if (!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z)) {
                    continue;
                }
                // Sample only the rigid upper-pelvis waist belt slice and core torso depth
                // so loose arms, sleeves, and ankle-level robe flares are ignored.
                if (p.z >= hipZ - 0.16f && p.z <= hipZ + 0.08f && std::abs(p.y - hipY) <= 0.22f) {
                    float ax = std::abs(p.x);
                    if (ax >= 0.04f && ax <= 0.28f) {
                        outAbsX.push_back(ax);
                    }
                }
            }
        }
    }
    for (const auto *child : node.children()) {
        if (child) {
            collectRigidHipAbsX(*child, bodyModel, hipZ, hipY, outAbsX);
        }
    }
}

} // namespace

bool isRobeSkirtExcludedNodeName(const std::string &nodeName) {
    const std::string low = toLowerCopy(nodeName);
    static constexpr std::array<const char *, 9> kExcludedTokens {
        "pmbnm",
        "pfbnm",
        "skirt",
        "robe",
        "cape",
        "dangly",
        "cloak",
        "tail",
        "cloth",
    };
    for (const char *tok : kExcludedTokens) {
        if (low.find(tok) != std::string::npos) {
            return true;
        }
    }
    return false;
}

float computeHipLateralOffset(
    const ModelSceneNode &bodyModel,
    const std::string &hipBoneName,
    float minOffset,
    float maxOffset) {
    const auto *hipNode = findBoneCaseInsensitive(bodyModel, hipBoneName);
    glm::vec3 hipPos(0.0f);
    if (hipNode) {
        glm::mat4 hipMat = computeRestTransformToRoot(hipNode->modelNode());
        hipPos = glm::vec3(hipMat[3]);
    }
    std::vector<float> absX;
    collectRigidHipAbsX(bodyModel, bodyModel, hipPos.z, hipPos.y, absX);
    if (absX.empty()) {
        return std::clamp(kDefaultHipLateralOffset, minOffset, maxOffset);
    }
    std::sort(absX.begin(), absX.end());
    size_t pctIdx = static_cast<size_t>(std::floor(0.92 * static_cast<double>(absX.size() - 1)));
    float measuredHalfWidth = absX[std::min(pctIdx, absX.size() - 1)];
    return std::clamp(measuredHalfWidth + kHiltClearanceRadius, minOffset, maxOffset);
}

HipStowResult computeHipStowTransform(
    const ModelSceneNode &bodyModel,
    bool isLeftHand,
    bool isDoubleBladed) {
    HipStowResult result;
    const ModelNodeSceneNode *hipNode = nullptr;
    for (const char *candidate : {"pelvis_g", "pelvis", "torso_g", "torso"}) {
        if ((hipNode = findBoneCaseInsensitive(bodyModel, candidate))) {
            result.boneName = hipNode->modelNode().name();
            break;
        }
    }
    if (!hipNode) {
        return result;
    }

    const glm::mat4 hipToRoot = computeRestTransformToRoot(hipNode->modelNode());
    const glm::vec3 hipPos(hipToRoot[3]);

    float lateral = computeHipLateralOffset(bodyModel, result.boneName, 0.14f, 0.28f);
    if (isDoubleBladed) {
        lateral = std::clamp(lateral + 0.015f, 0.14f, 0.28f);
    }
    result.lateralOffset = lateral;

    // Match left/right side to actual skeleton hand placement in body rest space.
    float rightSign = 1.0f;
    if (const auto *rhand = findBoneCaseInsensitive(bodyModel, "rhand")) {
        float rx = glm::vec3(computeRestTransformToRoot(rhand->modelNode())[3]).x - hipPos.x;
        if (std::abs(rx) > 0.02f) {
            rightSign = (rx >= 0.0f) ? 1.0f : -1.0f;
        }
    } else if (const auto *lhand = findBoneCaseInsensitive(bodyModel, "lhand")) {
        float lx = glm::vec3(computeRestTransformToRoot(lhand->modelNode())[3]).x - hipPos.x;
        if (std::abs(lx) > 0.02f) {
            rightSign = (lx >= 0.0f) ? -1.0f : 1.0f;
        }
    }
    float sideSign = isLeftHand ? -rightSign : rightSign;

    // Position the hilt flush outside the waist line in character root space
    // (+Y forward, +Z up), keeping the +Z emitter upright at the belt so the
    // -Z pommel hangs naturally downward along the outer thigh and clears robes.
    glm::vec3 targetPosInBody = hipPos + glm::vec3(
        sideSign * lateral,
        isDoubleBladed ? 0.07f : 0.09f,
        isDoubleBladed ? -0.32f : -0.16f);

    glm::mat4 rotInBody =
        glm::rotate(glm::mat4(1.0f), -sideSign * (isDoubleBladed ? 0.14f : 0.12f), glm::vec3(0.0f, 1.0f, 0.0f)) *
        glm::rotate(glm::mat4(1.0f), isDoubleBladed ? -0.30f : -0.22f, glm::vec3(1.0f, 0.0f, 0.0f));

    glm::mat4 targetInBody = glm::translate(glm::mat4(1.0f), targetPosInBody) * rotInBody;
    result.localTransform = glm::inverse(hipToRoot) * targetInBody;
    result.valid = true;
    return result;
}

} // namespace scene

} // namespace reone

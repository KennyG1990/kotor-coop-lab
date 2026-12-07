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

#include "reone/scene/node/trigger.h"

#include <algorithm>
#include <limits>

#include "reone/graphics/context.h"
#include "reone/graphics/di/services.h"
#include "reone/graphics/material.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/statistic.h"
#include "reone/graphics/uniforms.h"
#include "reone/scene/render/pipeline.h"

using namespace reone::graphics;

namespace reone {

namespace scene {

void TriggerSceneNode::initGeometry() {
    size_t numVertices = _geometry.size();
    if (numVertices == 0) {
        return;
    }

    std::vector<glm::vec3> normals(numVertices + 1, glm::vec3(0.0f));
    std::vector<Mesh::Face> faces;

    glm::vec3 centroid(0.0f);
    for (auto &vert : _geometry) {
        centroid += vert;
    }
    centroid /= static_cast<float>(numVertices);

    for (size_t i = 0; i < numVertices; ++i) {
        int i1 = i + 1;
        int i2 = (i == numVertices - 1) ? 1 : (i + 2);

        auto normal = glm::cross(_geometry[i1 - 1] - centroid, _geometry[i2 - 1] - centroid);
        normals[0] += normal;
        normals[i1] += normal;
        normals[i2] += normal;

        Mesh::Face face;
        face.vertices[0] = 0;
        face.vertices[1] = i1;
        face.vertices[2] = i2;
        face.normal = std::move(normal);
        face.material = kMaxWalkmeshMaterials - 1;
        faces.push_back(std::move(face));
    }

    for (size_t i = 0; i < normals.size(); ++i) {
        normals[i] = glm::normalize(normals[i]);
    }

    std::vector<float> vertices;
    vertices.push_back(centroid.x);
    vertices.push_back(centroid.y);
    vertices.push_back(centroid.z);
    vertices.push_back(normals[0].x);
    vertices.push_back(normals[0].y);
    vertices.push_back(normals[0].z);
    vertices.push_back(1.0f); // material
    for (size_t i = 0; i < numVertices; ++i) {
        vertices.push_back(_geometry[i].x);
        vertices.push_back(_geometry[i].y);
        vertices.push_back(_geometry[i].z);
        vertices.push_back(normals[i + 1].x);
        vertices.push_back(normals[i + 1].y);
        vertices.push_back(normals[i + 1].z);
        vertices.push_back(1.0f); // material
    }

    Mesh::VertexLayout vertexLayout;
    vertexLayout.stride = 7 * sizeof(float);
    vertexLayout.offPosition = 0;
    vertexLayout.offNormals = 3 * sizeof(float);
    vertexLayout.offMaterial = 6 * sizeof(float);

    _mesh = std::make_unique<Mesh>(
        std::move(vertices),
        std::move(vertexLayout),
        std::move(faces));

    for (auto &point : _geometry) {
        _aabb.expand(point);
    }
}

void TriggerSceneNode::init() {
    if (_mesh) {
        _mesh->init();
    }
}

void TriggerSceneNode::render(IRenderPass &pass) {
    if (!_mesh) {
        return;
    }
    _graphicsSvc.uniforms.setWalkmesh([this](auto &walkmesh) {
        walkmesh.materials[kMaxWalkmeshMaterials - 1] = _debugColor;
    });

    Material material;
    material.type = MaterialType::Walkmesh;
    material.faceCulling = FaceCullMode::None;
    material.polygonMode = PolygonMode::Line;
    pass.draw(*_mesh, material, _absTransform, _absTransformInv);
}

bool TriggerSceneNode::isIn(const glm::vec2 &pt) const {
    const size_t n = _geometry.size();
    if (n < 3) {
        return false;
    }

    auto pointObjSpace = glm::vec3(_absTransformInv * glm::vec4(pt.x, pt.y, 0.0f, 1.0f));
    bool inside = false;
    for (size_t i = 0, j = n - 1; i < n; j = i++) {
        const glm::vec3 &a = _geometry[i];
        const glm::vec3 &b = _geometry[j];
        if ((a.y > pointObjSpace.y) != (b.y > pointObjSpace.y)) {
            float xIntersect = a.x + (pointObjSpace.y - a.y) * (b.x - a.x) / (b.y - a.y);
            if (pointObjSpace.x < xIntersect) {
                inside = !inside;
            }
        }
    }

    return inside;
}

float TriggerSceneNode::worldMeanZ() const {
    if (_geometry.empty()) {
        return _absTransform[3].z;
    }
    float sum = 0.0f;
    for (const auto &pt : _geometry) {
        sum += glm::vec3(_absTransform * glm::vec4(pt, 1.0f)).z;
    }
    return sum / static_cast<float>(_geometry.size());
}

glm::vec2 TriggerSceneNode::worldZRange() const {
    if (_geometry.empty()) {
        float z = _absTransform[3].z;
        return glm::vec2(z, z);
    }
    float minZ = std::numeric_limits<float>::max();
    float maxZ = -std::numeric_limits<float>::max();
    for (const auto &pt : _geometry) {
        float z = glm::vec3(_absTransform * glm::vec4(pt, 1.0f)).z;
        minZ = std::min(minZ, z);
        maxZ = std::max(maxZ, z);
    }
    return glm::vec2(minZ, maxZ);
}

} // namespace scene

} // namespace reone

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

#include "reone/scene/sabermarks.h"

#include <algorithm>
#include <cmath>

#include <glm/geometric.hpp>

namespace reone {

namespace scene {

namespace {

bool isFiniteVec3(const glm::vec3 &v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}

} // namespace

SaberMarkAppearance evaluateSaberMarkAppearance(float age, float lifetime) {
    SaberMarkAppearance out;
    const float safeLife = std::max(lifetime, 0.001f);
    const float t = std::clamp(age / safeLife, 0.0f, 1.0f);

    // Molten white-orange plasma glow cools into deep ember red by ~3.3s.
    const float coolFrac = std::clamp(t / 0.55f, 0.0f, 1.0f);
    const glm::vec3 hotWhiteOrange(1.0f, 0.88f, 0.55f);
    const glm::vec3 midOrange(1.0f, 0.36f, 0.05f);
    const glm::vec3 coolEmber(0.68f, 0.09f, 0.02f);
    out.glowColor = (coolFrac < 0.45f)
                        ? glm::mix(hotWhiteOrange, midOrange, coolFrac / 0.45f)
                        : glm::mix(midOrange, coolEmber, (coolFrac - 0.45f) / 0.55f);
    out.glowAlpha = (coolFrac < 1.0f) ? (std::pow(1.0f - coolFrac, 1.6f) * 0.95f) : 0.0f;

    // Carbonized dark slash scorch appears immediately and fades cleanly at the end.
    const float fadeIn = std::clamp(age / 0.12f, 0.35f, 1.0f);
    const float fadeOut = (t > 0.72f) ? std::clamp(1.0f - (t - 0.72f) / 0.28f, 0.0f, 1.0f) : 1.0f;
    out.charColor = glm::vec3(0.04f, 0.03f, 0.03f);
    out.charAlpha = 0.84f * fadeIn * fadeOut;
    return out;
}

bool SaberMarkBuffer::add(
    const glm::vec3 &position,
    const glm::vec3 &normal,
    const glm::vec3 &tangent,
    float halfLength,
    float halfWidth,
    float minSpacing) {
    if (!isFiniteVec3(position) || !isFiniteVec3(normal)) {
        return false;
    }
    const float normalLen = glm::length(normal);
    if (normalLen < 1e-4f) {
        return false;
    }
    const glm::vec3 n = normal / normalLen;

    glm::vec3 t = isFiniteVec3(tangent) ? (tangent - glm::dot(tangent, n) * n) : glm::vec3(0.0f);
    float tLen = glm::length(t);
    if (tLen < 1e-4f) {
        const glm::vec3 fallbackAxis = (std::abs(n.z) < 0.9f) ? glm::vec3(0.0f, 0.0f, 1.0f) : glm::vec3(1.0f, 0.0f, 0.0f);
        t = glm::cross(n, fallbackAxis);
        tLen = glm::length(t);
    }
    if (tLen < 1e-4f) {
        return false;
    }
    t /= tLen;

    const float safeMinSpacing = std::max(0.0f, minSpacing);
    if (!_marks.empty() && safeMinSpacing > 0.0f) {
        const auto &recent = _marks.back();
        if (recent.age < 0.35f && glm::distance(recent.position, position) < safeMinSpacing) {
            return false;
        }
    }

    if (_marks.size() >= kMaxSaberMarks) {
        _marks.pop_front();
    }
    SaberMark mark;
    mark.position = position;
    mark.normal = n;
    mark.tangent = t;
    mark.halfLength = std::clamp(halfLength, 0.04f, 0.80f);
    mark.halfWidth = std::clamp(halfWidth, 0.015f, 0.25f);
    mark.age = 0.0f;
    mark.lifetime = kSaberMarkLifetime;
    _marks.push_back(mark);
    return true;
}

void SaberMarkBuffer::update(float dt) {
    const float safeDt = std::max(0.0f, dt);
    if (safeDt <= 0.0f) {
        return;
    }
    for (auto it = _marks.begin(); it != _marks.end();) {
        it->age += safeDt;
        if (it->age >= it->lifetime) {
            it = _marks.erase(it);
        } else {
            ++it;
        }
    }
}

} // namespace scene

} // namespace reone

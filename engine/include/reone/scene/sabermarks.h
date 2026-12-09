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

#pragma once

#include <cstddef>
#include <deque>

#include <glm/vec3.hpp>

namespace reone {

namespace scene {

inline constexpr size_t kMaxSaberMarks = 64;
inline constexpr float kSaberMarkLifetime = 6.0f;
inline constexpr float kSaberMarkNormalBias = 0.008f;

struct SaberMark {
    glm::vec3 position {0.0f};
    glm::vec3 normal {0.0f, 0.0f, 1.0f};
    glm::vec3 tangent {1.0f, 0.0f, 0.0f};
    float halfLength {0.22f};
    float halfWidth {0.045f};
    float age {0.0f};
    float lifetime {kSaberMarkLifetime};
};

struct SaberMarkAppearance {
    glm::vec3 charColor {0.04f, 0.03f, 0.03f};
    float charAlpha {0.0f};
    glm::vec3 glowColor {1.0f, 0.45f, 0.08f};
    float glowAlpha {0.0f};
};

SaberMarkAppearance evaluateSaberMarkAppearance(float age, float lifetime);

/**
 * Bounded FIFO ring buffer of projected cooling lightsaber scorch marks
 * (KJK-T2-3A). Pure scene-level presentation data; zero simulation impact.
 */
class SaberMarkBuffer {
public:
    bool add(
        const glm::vec3 &position,
        const glm::vec3 &normal,
        const glm::vec3 &tangent,
        float halfLength = 0.22f,
        float halfWidth = 0.045f,
        float minSpacing = 0.11f);

    void update(float dt);
    void clear() { _marks.clear(); }

    size_t size() const { return _marks.size(); }
    bool empty() const { return _marks.empty(); }
    const std::deque<SaberMark> &marks() const { return _marks; }

private:
    std::deque<SaberMark> _marks;
};

} // namespace scene

} // namespace reone

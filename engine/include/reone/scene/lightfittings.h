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

#include <string>
#include <string_view>
#include <unordered_map>

#include <glm/vec3.hpp>

namespace reone {

namespace scene {

enum class LightFittingForm {
    Point,
    Panel,
    Strip,
    Down,
    Faint
};

/**
 * Curated emissive light-fitting metadata derived from MIT-licensed
 * kjk-engine/kjk tables (`data/lights/k1.toml`, `data/lights/tsl.toml`).
 */
struct LightFitting {
    std::string texture;
    bool onPlaceable {false};
    bool lamp {true};
    LightFittingForm form {LightFittingForm::Faint};
    glm::vec3 color {1.0f};
    float reach {2.0f};
    float strength {0.4f};
    float cone {0.0f};
    bool gather {false};
    bool always {false};
    bool dark {false};
    bool tint {false};
    float lift {0.0f};
};

class LightFittingsTable {
public:
    /**
     * Parses `[[kind]]` records from TOML text. Malformed numbers or incomplete
     * blocks without a texture name are ignored cleanly rather than throwing.
     */
    bool loadToml(std::string_view tomlText);

    const LightFitting *find(std::string_view texture, bool onPlaceable) const;

    size_t size() const { return _entries.size(); }

private:
    std::unordered_map<std::string, LightFitting> _entries;
};

/**
 * Returns the cached light-fitting table for KotOR 1 (`isTSL == false`) or TSL
 * (`isTSL == true`), optionally overridden by `$KOTOR_LIGHT_FITTINGS_DIR/<game>.toml`
 * or `./data/lights/<game>.toml`.
 */
const LightFittingsTable &defaultLightFittings(bool isTSL);

} // namespace scene

} // namespace reone

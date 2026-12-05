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

#include "reone/scene/lightfittings.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <optional>
#include <sstream>

#include <glm/common.hpp>

#include "lightfittings_data.h"

namespace reone {

namespace scene {

namespace {

std::string toLowerTrim(std::string_view sv) {
    size_t begin = 0;
    size_t end = sv.size();
    while (begin < end && std::isspace(static_cast<unsigned char>(sv[begin]))) {
        ++begin;
    }
    while (end > begin && std::isspace(static_cast<unsigned char>(sv[end - 1]))) {
        --end;
    }
    std::string out;
    out.reserve(end - begin);
    for (size_t i = begin; i < end; ++i) {
        out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(sv[i]))));
    }
    return out;
}

std::string stripComment(std::string_view line) {
    bool inQuote = false;
    bool escaped = false;
    std::string out;
    out.reserve(line.size());
    for (char ch : line) {
        if (escaped) {
            out.push_back(ch);
            escaped = false;
            continue;
        }
        if (ch == '\\' && inQuote) {
            out.push_back(ch);
            escaped = true;
            continue;
        }
        if (ch == '"') {
            inQuote = !inQuote;
            out.push_back(ch);
            continue;
        }
        if (ch == '#' && !inQuote) {
            break;
        }
        out.push_back(ch);
    }
    return out;
}

std::optional<std::string> parseString(std::string_view raw) {
    std::string trimmed = toLowerTrim(raw);
    if (trimmed.size() < 2 || trimmed.front() != '"' || trimmed.back() != '"') {
        return std::nullopt;
    }
    return trimmed.substr(1, trimmed.size() - 2);
}

std::optional<bool> parseBool(std::string_view raw) {
    std::string v = toLowerTrim(raw);
    if (v == "true") {
        return true;
    }
    if (v == "false") {
        return false;
    }
    return std::nullopt;
}

std::optional<float> parseFloat(std::string_view raw) {
    std::string s = toLowerTrim(raw);
    if (s.empty()) {
        return std::nullopt;
    }
    char *endPtr = nullptr;
    float val = std::strtof(s.c_str(), &endPtr);
    if (endPtr == s.c_str() || *endPtr != '\0' || !std::isfinite(val)) {
        return std::nullopt;
    }
    return val;
}

std::optional<glm::vec3> parseColorArray(std::string_view raw) {
    std::string s = toLowerTrim(raw);
    if (s.size() < 5 || s.front() != '[' || s.back() != ']') {
        return std::nullopt;
    }
    std::string inner = s.substr(1, s.size() - 2);
    std::stringstream ss(inner);
    std::string part;
    float comps[3] {1.0f, 1.0f, 1.0f};
    int idx = 0;
    while (std::getline(ss, part, ',')) {
        if (idx >= 3) {
            return std::nullopt;
        }
        auto val = parseFloat(part);
        if (!val) {
            return std::nullopt;
        }
        comps[idx++] = glm::clamp(*val, 0.0f, 1.0f);
    }
    if (idx != 3) {
        return std::nullopt;
    }
    return glm::vec3(comps[0], comps[1], comps[2]);
}

LightFittingForm parseForm(std::string_view s) {
    if (s == "point") {
        return LightFittingForm::Point;
    }
    if (s == "panel") {
        return LightFittingForm::Panel;
    }
    if (s == "strip") {
        return LightFittingForm::Strip;
    }
    if (s == "down") {
        return LightFittingForm::Down;
    }
    return LightFittingForm::Faint;
}

std::string makeKey(std::string_view texture, bool onPlaceable) {
    std::string key = toLowerTrim(texture);
    key.push_back('|');
    key.push_back(onPlaceable ? 'p' : 'r');
    return key;
}

std::optional<std::string> readOptionalTomlOverride(bool isTSL) {
    namespace fs = std::filesystem;
    const char *fileName = isTSL ? "tsl.toml" : "k1.toml";
    std::vector<fs::path> probePaths;
    if (const char *envDir = std::getenv("KOTOR_LIGHT_FITTINGS_DIR")) {
        if (*envDir != '\0') {
            probePaths.push_back(fs::path(envDir) / fileName);
        }
    }
    std::error_code ec;
    probePaths.push_back(fs::current_path(ec) / "data" / "lights" / fileName);
    for (const auto &p : probePaths) {
        if (fs::is_regular_file(p, ec)) {
            std::ifstream in(p, std::ios::binary);
            if (in) {
                std::ostringstream buf;
                buf << in.rdbuf();
                return buf.str();
            }
        }
    }
    return std::nullopt;
}

} // namespace

bool LightFittingsTable::loadToml(std::string_view tomlText) {
    _entries.clear();
    LightFitting current;
    bool inBlock = false;

    auto commitCurrent = [&]() {
        if (!inBlock || current.texture.empty()) {
            return;
        }
        current.color = glm::clamp(current.color, glm::vec3(0.0f), glm::vec3(1.0f));
        current.reach = glm::clamp(current.reach, 0.5f, 16.0f);
        current.strength = glm::clamp(current.strength, 0.0f, 5.0f);
        current.cone = glm::clamp(current.cone, 0.0f, 1.0f);
        _entries[makeKey(current.texture, current.onPlaceable)] = current;
    };

    std::istringstream lines {std::string(tomlText)};
    std::string rawLine;
    while (std::getline(lines, rawLine)) {
        std::string line = stripComment(rawLine);
        std::string trimmed = toLowerTrim(line);
        if (trimmed.empty()) {
            continue;
        }
        if (trimmed == "[[kind]]" || trimmed == "[[fitting]]") {
            commitCurrent();
            current = LightFitting {};
            inBlock = true;
            continue;
        }
        if (!trimmed.empty() && trimmed.front() == '[') {
            commitCurrent();
            inBlock = false;
            continue;
        }
        if (!inBlock) {
            continue;
        }
        size_t eq = line.find('=');
        if (eq == std::string::npos) {
            continue;
        }
        std::string key = toLowerTrim(std::string_view(line).substr(0, eq));
        std::string_view valRaw = std::string_view(line).substr(eq + 1);
        if (key == "texture") {
            if (auto s = parseString(valRaw)) {
                current.texture = *s;
            }
        } else if (key == "on") {
            if (auto s = parseString(valRaw)) {
                current.onPlaceable = (*s == "placeable");
            }
        } else if (key == "lamp") {
            if (auto b = parseBool(valRaw)) {
                current.lamp = *b;
            }
        } else if (key == "form") {
            if (auto s = parseString(valRaw)) {
                current.form = parseForm(*s);
            }
        } else if (key == "colour" || key == "color") {
            if (auto c = parseColorArray(valRaw)) {
                current.color = *c;
            }
        } else if (key == "reach" || key == "radius") {
            if (auto f = parseFloat(valRaw)) {
                current.reach = *f;
            }
        } else if (key == "strength") {
            if (auto f = parseFloat(valRaw)) {
                current.strength = *f;
            }
        } else if (key == "cone") {
            if (auto f = parseFloat(valRaw)) {
                current.cone = *f;
            }
        } else if (key == "gather") {
            if (auto b = parseBool(valRaw)) {
                current.gather = *b;
            }
        } else if (key == "always") {
            if (auto b = parseBool(valRaw)) {
                current.always = *b;
            }
        } else if (key == "dark") {
            if (auto b = parseBool(valRaw)) {
                current.dark = *b;
            }
        } else if (key == "tint") {
            if (auto b = parseBool(valRaw)) {
                current.tint = *b;
            }
        } else if (key == "lift") {
            if (auto f = parseFloat(valRaw)) {
                current.lift = *f;
            }
        }
    }
    commitCurrent();
    return !_entries.empty();
}

const LightFitting *LightFittingsTable::find(std::string_view texture, bool onPlaceable) const {
    auto it = _entries.find(makeKey(texture, onPlaceable));
    if (it != _entries.end()) {
        return &it->second;
    }
    return nullptr;
}

const LightFittingsTable &defaultLightFittings(bool isTSL) {
    static const LightFittingsTable k1Table = []() {
        LightFittingsTable table;
        if (auto ov = readOptionalTomlOverride(false)) {
            if (table.loadToml(*ov)) {
                return table;
            }
        }
        table.loadToml(detail::kDefaultK1LightFittingsToml);
        return table;
    }();

    static const LightFittingsTable tslTable = []() {
        LightFittingsTable table;
        if (auto ov = readOptionalTomlOverride(true)) {
            if (table.loadToml(*ov)) {
                return table;
            }
        }
        table.loadToml(detail::kDefaultTslLightFittingsToml);
        return table;
    }();

    return isTSL ? tslTable : k1Table;
}

} // namespace scene

} // namespace reone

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

#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>

#include <glm/vec2.hpp>

namespace reone {

namespace game {

class Creature;
class Game;
class Item;
class Spell;
class UserSettings;

constexpr size_t kQuickWheelSlots = 8;

enum class QuickWheelCategory : uint8_t {
    Empty = 0,
    Healing = 1,
    Defensive = 2,
    Grenade = 3
};

struct QuickWheelResolvedSlot {
    std::string resref;
    std::string label;
    int stackCount {0};
    bool available {false};
    bool hostile {false};
    QuickWheelCategory category {QuickWheelCategory::Empty};
    std::shared_ptr<Item> item;
    std::shared_ptr<Spell> spell;
};

/**
 * 8-slot Quick-Pin Radial Wheel (`HOTBAR-1`) for medpacs, stims, shields,
 * and grenades with per-character persistent pins and zero-stack safety.
 */
class QuickWheelState {
public:
    static std::string characterSettingsKeyPrefix(const std::string &characterName);
    bool isLoadedFor(const std::string &characterName) const;

    void pinSlot(size_t slot, const std::string &resref);
    void unpinSlot(size_t slot);
    void clearPins();
    const std::array<std::string, kQuickWheelSlots> &pins() const { return _pins; }
    const std::string &loadedCharacter() const { return _loadedCharacter; }

    void loadForCharacter(const UserSettings &settings, const std::string &characterName);
    void saveForCharacter(UserSettings &settings, const std::string &characterName) const;

    /** Auto-populate empty wheel once with distinct usable Healing/Defensive/Attacking items. */
    void autoPopulateDefaults(const Game &game, const Creature &leader);

    /** Resolve live inventory items & stack counts; depleted pins stay cleanly un-callable (`available=false`). */
    std::array<QuickWheelResolvedSlot, kQuickWheelSlots> resolve(const Game &game, const Creature &leader) const;

    void open(glm::vec2 center);
    void close();
    bool isOpen() const { return _open; }
    glm::vec2 center() const { return _center; }

    int selectedSlot() const { return _selectedSlot; }
    void setSelectedSlot(int slot);
    int updateSelectionFromCursor(glm::vec2 cursor, float deadzonePx = 28.0f);
    int stepSelection(int delta);

private:
    std::array<std::string, kQuickWheelSlots> _pins {};
    std::string _loadedCharacter;
    bool _open {false};
    int _selectedSlot {-1};
    glm::vec2 _center {0.0f};
};

} // namespace game

} // namespace reone

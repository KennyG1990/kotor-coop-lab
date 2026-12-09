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

#include "reone/game/quickwheel.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <unordered_set>

#include <boost/algorithm/string.hpp>
#include <glm/gtc/constants.hpp>

#include "reone/game/coopsession.h"
#include "reone/game/d20/itemattributes.h"
#include "reone/game/d20/spell.h"
#include "reone/game/game.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/party.h"
#include "reone/game/usersettings.h"

namespace reone {

namespace game {

namespace {

std::string normalizeResRef(const std::string &raw) {
    return boost::to_lower_copy(boost::trim_copy(raw));
}

std::string sanitizeCharacterKey(const std::string &name) {
    std::string out;
    out.reserve(name.size());
    for (unsigned char ch : name) {
        if (std::isalnum(ch)) {
            out.push_back(static_cast<char>(std::tolower(ch)));
        } else if (ch == '_' || ch == '-' || ch == ' ') {
            out.push_back('_');
        }
    }
    if (out.empty()) {
        out = "default";
    }
    return out;
}

std::vector<std::tuple<QuickWheelCategory, std::shared_ptr<Item>, std::shared_ptr<Spell>>> gatherUsableEntries(
    const Game &game,
    const Creature &leader) {
    std::vector<std::tuple<QuickWheelCategory, std::shared_ptr<Item>, std::shared_ptr<Spell>>> out;
    auto &mutGame = const_cast<Game &>(game);
    std::vector<const Creature *> sources;
    auto addSource = [&sources](const Creature *c) {
        if (c && std::find(sources.begin(), sources.end(), c) == sources.end()) {
            sources.push_back(c);
        }
    };
    if (auto *coop = game.coop(); coop && coop->isClient()) {
        if (auto player = mutGame.party().player()) {
            addSource(player.get());
        }
        auto leaderPtr = std::const_pointer_cast<Creature>(game.getObjectById<Creature>(leader.id()));
        if (auto holder = std::dynamic_pointer_cast<Creature>(mutGame.party().sharedInventoryReceiver(leaderPtr))) {
            addSource(holder.get());
        }
        addSource(&leader);
    } else {
        addSource(&leader);
        if (auto holder = mutGame.party().sharedItemHolder(leader)) {
            addSource(holder.get());
        }
    }

    std::unordered_set<uint32_t> seenItemIds;
    std::unordered_set<const Item *> seenItemPtrs;
    auto collectKind = [&](ItemAttributes::Kind kind, QuickWheelCategory cat) {
        for (const Creature *src : sources) {
            for (const auto &[item, spell] : src->itemAttributes().spells(kind)) {
                if (!item || !spell || item->stackSize() <= 0) {
                    continue;
                }
                if (!seenItemPtrs.insert(item.get()).second) {
                    continue;
                }
                if (item->id() != 0 && !seenItemIds.insert(item->id()).second) {
                    continue;
                }
                out.emplace_back(cat, item, spell);
            }
        }
    };
    collectKind(ItemAttributes::Kind::Healing, QuickWheelCategory::Healing);
    collectKind(ItemAttributes::Kind::Defensive, QuickWheelCategory::Defensive);
    collectKind(ItemAttributes::Kind::Attacking, QuickWheelCategory::Grenade);
    return out;
}

QuickWheelCategory categorizeResRefFallback(const std::string &resref) {
    if (resref.find("med") != std::string::npos || resref.find("adren") != std::string::npos ||
        resref.find("stim") != std::string::npos || resref.find("antid") != std::string::npos) {
        return QuickWheelCategory::Healing;
    }
    if (resref.find("shld") != std::string::npos || resref.find("shield") != std::string::npos ||
        resref.find("belt") != std::string::npos) {
        return QuickWheelCategory::Defensive;
    }
    if (resref.find("gren") != std::string::npos || resref.find("det") != std::string::npos) {
        return QuickWheelCategory::Grenade;
    }
    return QuickWheelCategory::Healing;
}

} // namespace

std::string QuickWheelState::characterSettingsKeyPrefix(const std::string &characterName) {
    return "quickwheel." + sanitizeCharacterKey(characterName) + ".slot";
}

bool QuickWheelState::isLoadedFor(const std::string &characterName) const {
    return !_loadedCharacter.empty() && _loadedCharacter == sanitizeCharacterKey(characterName);
}

void QuickWheelState::pinSlot(size_t slot, const std::string &resref) {
    if (slot >= kQuickWheelSlots) {
        return;
    }
    _pins[slot] = normalizeResRef(resref);
}

void QuickWheelState::unpinSlot(size_t slot) {
    if (slot < kQuickWheelSlots) {
        _pins[slot].clear();
    }
}

void QuickWheelState::clearPins() {
    for (auto &pin : _pins) {
        pin.clear();
    }
}

void QuickWheelState::loadForCharacter(const UserSettings &settings, const std::string &characterName) {
    clearPins();
    _loadedCharacter = sanitizeCharacterKey(characterName);
    const std::string prefix = characterSettingsKeyPrefix(characterName);
    for (size_t i = 0; i < kQuickWheelSlots; ++i) {
        if (auto val = settings.get(prefix + std::to_string(i))) {
            _pins[i] = normalizeResRef(*val);
        }
    }
}

void QuickWheelState::saveForCharacter(UserSettings &settings, const std::string &characterName) const {
    const std::string prefix = characterSettingsKeyPrefix(characterName);
    for (size_t i = 0; i < kQuickWheelSlots; ++i) {
        const std::string key = prefix + std::to_string(i);
        if (_pins[i].empty()) {
            settings.erase(key);
        } else {
            settings.set(key, _pins[i]);
        }
    }
}

void QuickWheelState::autoPopulateDefaults(const Game &game, const Creature &leader) {
    bool anyPinned = std::any_of(_pins.begin(), _pins.end(), [](const std::string &p) { return !p.empty(); });
    if (anyPinned) {
        return;
    }
    std::unordered_set<std::string> seen;
    size_t idx = 0;
    for (const auto &[cat, item, spell] : gatherUsableEntries(game, leader)) {
        (void)cat;
        (void)spell;
        std::string rr = normalizeResRef(item->blueprintResRef());
        if (rr.empty() || !seen.insert(rr).second) {
            continue;
        }
        _pins[idx++] = std::move(rr);
        if (idx >= kQuickWheelSlots) {
            break;
        }
    }
}

std::array<QuickWheelResolvedSlot, kQuickWheelSlots> QuickWheelState::resolve(const Game &game, const Creature &leader) const {
    std::array<QuickWheelResolvedSlot, kQuickWheelSlots> result;
    const auto entries = gatherUsableEntries(game, leader);

    for (size_t i = 0; i < kQuickWheelSlots; ++i) {
        QuickWheelResolvedSlot &out = result[i];
        out.resref = _pins[i];
        if (out.resref.empty()) {
            continue;
        }
        out.category = categorizeResRefFallback(out.resref);
        out.label = out.resref;
        for (const auto &[cat, item, spell] : entries) {
            std::string rr = normalizeResRef(item->blueprintResRef());
            if (rr != out.resref) {
                continue;
            }
            if (!out.item) {
                out.item = item;
                out.spell = spell;
                out.category = cat;
                out.hostile = spell->hostile || (cat == QuickWheelCategory::Grenade);
                out.label = !item->localizedName().empty() ? item->localizedName() : rr;
            }
            out.stackCount += std::max(0, item->stackSize());
        }
        out.available = (out.stackCount > 0 && out.item != nullptr && out.spell != nullptr);
    }
    return result;
}

void QuickWheelState::open(glm::vec2 center) {
    _open = true;
    _center = center;
    if (_selectedSlot < -1 || _selectedSlot >= static_cast<int>(kQuickWheelSlots)) {
        _selectedSlot = -1;
    }
}

void QuickWheelState::close() {
    _open = false;
    _selectedSlot = -1;
}

void QuickWheelState::setSelectedSlot(int slot) {
    if (slot < 0) {
        _selectedSlot = -1;
    } else if (slot >= static_cast<int>(kQuickWheelSlots)) {
        _selectedSlot = static_cast<int>(kQuickWheelSlots) - 1;
    } else {
        _selectedSlot = slot;
    }
}

int QuickWheelState::updateSelectionFromCursor(glm::vec2 cursor, float deadzonePx) {
    if (!_open) {
        return -1;
    }
    glm::vec2 delta = cursor - _center;
    float dist = std::hypot(delta.x, delta.y);
    if (dist < deadzonePx) {
        _selectedSlot = -1;
        return -1;
    }
    // Clockwise from 12 o'clock (-Y up in screen coords).
    float rad = std::atan2(delta.x, -delta.y);
    float deg = rad * (180.0f / glm::pi<float>());
    if (deg < 0.0f) {
        deg += 360.0f;
    }
    int sector = static_cast<int>(std::floor((deg + 22.5f) / 45.0f)) % static_cast<int>(kQuickWheelSlots);
    _selectedSlot = sector;
    return _selectedSlot;
}

int QuickWheelState::stepSelection(int delta) {
    if (!_open || delta == 0) {
        return _selectedSlot;
    }
    const int n = static_cast<int>(kQuickWheelSlots);
    if (_selectedSlot < 0) {
        _selectedSlot = delta > 0 ? 0 : (n - 1);
    } else {
        _selectedSlot = ((_selectedSlot + delta) % n + n) % n;
    }
    return _selectedSlot;
}

} // namespace game

} // namespace reone

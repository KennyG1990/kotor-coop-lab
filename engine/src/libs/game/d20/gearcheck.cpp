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

#include "reone/game/d20/gearcheck.h"

#include <algorithm>

namespace reone {

namespace game {

namespace gearcheck {

std::vector<int> selectCraftedImmunities(
    const std::vector<std::vector<int>> &perItem,
    int cap,
    std::vector<int> *dormant) {

    std::vector<int> active;
    auto has = [](const std::vector<int> &list, int kind) {
        return std::find(list.begin(), list.end(), kind) != list.end();
    };
    for (const auto &kinds : perItem) {
        for (int kind : kinds) {
            if (has(active, kind)) {
                continue;
            }
            if (static_cast<int>(active.size()) < std::max(0, cap)) {
                active.push_back(kind);
            } else if (dormant && !has(*dormant, kind)) {
                dormant->push_back(kind);
            }
        }
    }
    return active;
}

} // namespace gearcheck

} // namespace game

} // namespace reone

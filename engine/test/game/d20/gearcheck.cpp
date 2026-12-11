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

#include <gtest/gtest.h>

#include "reone/game/d20/gearcheck.h"

#include <vector>

using namespace reone::game::gearcheck;

TEST(GearCheck, two_crafted_immunity_kinds_at_most) {
    EXPECT_EQ(kMaxCraftedImmunities, 2);
    std::vector<int> dormant;
    // Body: mind + poison; implant: fear. Fear is dormant.
    auto active = selectCraftedImmunities({{1, 2}, {4}}, kMaxCraftedImmunities, &dormant);
    EXPECT_EQ(active, (std::vector<int> {1, 2}));
    EXPECT_EQ(dormant, (std::vector<int> {4}));
}

TEST(GearCheck, a_kind_already_counted_costs_nothing_again) {
    std::vector<int> dormant;
    // Two items both give mind: one kind. Fear fits as the second.
    auto active = selectCraftedImmunities({{1}, {1}, {4}}, kMaxCraftedImmunities, &dormant);
    EXPECT_EQ(active, (std::vector<int> {1, 4}));
    EXPECT_TRUE(dormant.empty());
}

TEST(GearCheck, slot_order_decides_and_dormant_kinds_are_listed_once) {
    std::vector<int> dormant;
    auto active = selectCraftedImmunities({{12}, {1, 2}, {2, 31}, {31}}, kMaxCraftedImmunities, &dormant);
    EXPECT_EQ(active, (std::vector<int> {12, 1}));
    EXPECT_EQ(dormant, (std::vector<int> {2, 31}));
    // Taking the first item off wakes the next kinds in order.
    dormant.clear();
    active = selectCraftedImmunities({{1, 2}, {2, 31}, {31}}, kMaxCraftedImmunities, &dormant);
    EXPECT_EQ(active, (std::vector<int> {1, 2}));
    EXPECT_EQ(dormant, (std::vector<int> {31}));
    EXPECT_TRUE(selectCraftedImmunities({}).empty());
    EXPECT_TRUE(selectCraftedImmunities({{1, 2}}, 0).empty());
}

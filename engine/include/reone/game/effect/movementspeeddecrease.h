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

#pragma once

#include "../effect.h"

namespace reone {

namespace game {

/** Contributes while applied, through Creature::getMovementSpeedFactor. */
class MovementSpeedDecreaseEffect : public Effect {
public:
    MovementSpeedDecreaseEffect(int percentChange) :
        Effect(EffectType::MovementSpeedDecrease),
        _percentChange(percentChange) {
    }

    // COND-1: SW5e slowed levels from one source (1..4). Such an effect has no
    // percentage: Creature::slowedLevel adds the levels of every live source,
    // and the speed factor takes SW5e's flat cut after speed bonuses.
    MovementSpeedDecreaseEffect(int percentChange, int slowedLevels) :
        Effect(EffectType::MovementSpeedDecrease),
        _percentChange(percentChange),
        _slowedLevels(slowedLevels < 0 ? 0 : (slowedLevels > 4 ? 4 : slowedLevels)) {
    }

    void applyTo(Object &object) override {}

    int percentChange() const { return _percentChange; }
    int slowedLevels() const { return _slowedLevels; }

private:
    int _percentChange;
    int _slowedLevels {0};
};

} // namespace game

} // namespace reone

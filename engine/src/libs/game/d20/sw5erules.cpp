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

#include "reone/game/d20/sw5erules.h"

#include "reone/system/randomutil.h"

#include <algorithm>

namespace reone {

namespace game {

namespace sw5e {

Edge combineEdge(bool anyAdvantage, bool anyDisadvantage) {
    if (anyAdvantage == anyDisadvantage) {
        return Edge::None;
    }
    return anyAdvantage ? Edge::Advantage : Edge::Disadvantage;
}

D20Roll rollD20(Edge edge, const RandomIntFn &random) {
    auto draw = [&random]() {
        int value = random ? random(1, 20) : randomInt(1, 20);
        return std::clamp(value, 1, 20);
    };
    D20Roll roll;
    roll.edge = edge;
    roll.first = draw();
    if (edge == Edge::None) {
        roll.kept = roll.first;
        return roll;
    }
    roll.second = draw();
    roll.kept = edge == Edge::Advantage
                    ? std::max(roll.first, roll.second)
                    : std::min(roll.first, roll.second);
    return roll;
}

Edge edgeFromGrants(const std::vector<EdgeGrant> &grants, RollKind kind) {
    bool anyAdvantage = false;
    bool anyDisadvantage = false;
    for (const auto &grant : grants) {
        if (grant.kind != kind || grant.remaining <= 0.0f) {
            continue;
        }
        anyAdvantage = anyAdvantage || grant.edge == Edge::Advantage;
        anyDisadvantage = anyDisadvantage || grant.edge == Edge::Disadvantage;
    }
    return combineEdge(anyAdvantage, anyDisadvantage);
}

void addEdgeGrant(std::vector<EdgeGrant> &grants, RollKind kind, Edge edge, float seconds) {
    if (edge == Edge::None || !(seconds > 0.0f)) {
        return;
    }
    for (auto &grant : grants) {
        if (grant.kind == kind && grant.edge == edge) {
            grant.remaining = std::max(grant.remaining, seconds);
            return;
        }
    }
    grants.push_back(EdgeGrant {kind, edge, seconds});
}

void tickEdgeGrants(std::vector<EdgeGrant> &grants, float dt) {
    float step = std::max(0.0f, dt);
    for (auto &grant : grants) {
        grant.remaining -= step;
    }
    grants.erase(
        std::remove_if(grants.begin(), grants.end(), [](const EdgeGrant &grant) { return grant.remaining <= 0.0f; }),
        grants.end());
}

std::string describeD20(int kept, int first, int second, Edge edge) {
    std::string text = std::to_string(kept);
    if (edge == Edge::None) {
        return text;
    }
    text += edge == Edge::Advantage ? " (adv " : " (dis ";
    text += std::to_string(first) + "/" + std::to_string(second) + ")";
    return text;
}

SaveKind saveForAbility(Ability ability) {
    switch (ability) {
    case Ability::Strength:
    case Ability::Constitution:
        return SaveKind::Fortitude;
    case Ability::Dexterity:
        return SaveKind::Reflex;
    case Ability::Intelligence:
    case Ability::Wisdom:
    case Ability::Charisma:
    default:
        return SaveKind::Will;
    }
}

int proficiencyBonus(int characterLevel) {
    int level = std::clamp(characterLevel, 1, 20);
    return 2 + (level - 1) / 4;
}

int saveDC(int characterLevel, int abilityModifier) {
    return 10 + std::max(0, characterLevel) / 2 + abilityModifier;
}

int concentrationDC(int damage) {
    return std::max(10, std::max(0, damage) / 2);
}

float feetToMeters(float feet) {
    return feet / 5.0f * kMetersPerFiveFeet;
}

float roundsToSeconds(float rounds) {
    return rounds * kRoundSeconds;
}

float minutesToSeconds(float minutes) {
    return roundsToSeconds(minutes * kRoundsPerMinute);
}

int powerCostPoints(int powerLevel) {
    return std::max(0, powerLevel) + 1;
}

int pointsToForcePoints(int points) {
    return std::max(0, points) * kForcePointsPerPoint;
}

int powerForcePointCost(int powerLevel) {
    return pointsToForcePoints(powerCostPoints(powerLevel));
}

bool advanceShortRest(float &seconds, float step, bool quiet) {
    if (!quiet) {
        seconds = 0.0f;
        return false;
    }
    seconds += std::max(0.0f, step);
    if (seconds >= kShortRestSeconds) {
        seconds = 0.0f;
        return true;
    }
    return false;
}

void refillChargePools(std::vector<ChargePool> &pools, RestKind kind) {
    for (auto &pool : pools) {
        if (kind == RestKind::Short && pool.refill != RestKind::Short) {
            continue;
        }
        int amount = pool.refillAmount > 0 ? pool.refillAmount : pool.max;
        pool.current = std::min(pool.max, pool.current + amount);
    }
}

bool spendCharges(ChargePool &pool, int count) {
    if (count <= 0 || pool.current < count) {
        return false;
    }
    pool.current -= count;
    return true;
}

const char *restKindName(RestKind kind) {
    return kind == RestKind::Short ? "short" : "long";
}

bool parseRestKind(const std::string &text, RestKind &kind) {
    if (text == "short") {
        kind = RestKind::Short;
        return true;
    }
    if (text == "long") {
        kind = RestKind::Long;
        return true;
    }
    return false;
}

} // namespace sw5e

} // namespace game

} // namespace reone

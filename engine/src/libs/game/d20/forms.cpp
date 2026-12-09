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

#include "reone/game/d20/forms.h"

#include "reone/game/d20/attributes.h"
#include "reone/game/d20/spell.h"

#include <algorithm>
#include <array>
#include <cctype>

namespace reone {

namespace game {

namespace forms {

bool isForm(int spell) {
    return spell >= kShiiCho && spell <= kMastery;
}

bool isSaberForm(int spell) {
    return spell >= kShiiCho && spell <= kJuyo;
}

bool isForceForm(int spell) {
    return spell >= kChannel && spell <= kMastery;
}

bool isInEffect(int activeForm, int form, bool wieldsLightsaber) {
    if (activeForm != form || !isForm(form)) {
        return false;
    }
    return !isSaberForm(form) || wieldsLightsaber;
}

int saberFormInEffect(int activeForm, bool wieldsLightsaber) {
    return isSaberForm(activeForm) && wieldsLightsaber ? activeForm : kNoForm;
}

int attackModifier(int saberForm, bool targetWieldsLightsaber) {
    switch (saberForm) {
    case kShiiCho:
        return 1;
    case kMakashi:
        return targetWieldsLightsaber ? 3 : 0;
    case kShien:
        return 2;
    case kNiman:
        return 1;
    default:
        return 0;
    }
}

int damageModifier(int saberForm) {
    return saberForm == kMakashi ? 3 : 0;
}

int defenseModifier(int saberForm, bool attackerIsCurrentTarget) {
    switch (saberForm) {
    case kShiiCho:
        return attackerIsCurrentTarget ? 0 : 3;
    case kSoresu:
        return attackerIsCurrentTarget ? 2 : 0;
    case kAtaru:
        return attackerIsCurrentTarget ? 3 : -2;
    case kShien:
        return attackerIsCurrentTarget ? -5 : 0;
    case kNiman:
        return 1;
    case kJuyo:
        return attackerIsCurrentTarget ? -2 : -4;
    default:
        return 0;
    }
}

int threatRangeModifier(int saberForm) {
    switch (saberForm) {
    case kSoresu:
        return -1;
    case kAtaru:
        return 1;
    default:
        return 0;
    }
}

int criticalMultiplierModifier(int saberForm) {
    return saberForm == kShien ? 1 : 0;
}

int criticalConfirmationBonus(int saberForm) {
    return saberForm == kJuyo ? 4 : 0;
}

int extraAttacks(int saberForm) {
    return saberForm == kJuyo ? 1 : 0;
}

int forceSaveModifier(int activeForm, bool wieldsLightsaber) {
    switch (saberFormInEffect(activeForm, wieldsLightsaber)) {
    case kMakashi:
        return 2;
    case kNiman:
        return 1;
    case kJuyo:
        return -4;
    default:
        break;
    }
    switch (activeForm) {
    case kChannel:
        return 2;
    case kMastery:
        return -4;
    default:
        return 0;
    }
}

int opponentForceSaveModifier(int activeForm) {
    return activeForm == kMastery ? -2 : 0;
}

float forcePointCostMultiplier(int activeForm) {
    return activeForm == kPotency || activeForm == kMastery ? 1.2f : 1.0f;
}

float inCombatForceRegenBase(int activeForm, bool wieldsLightsaber, float inCombatBase, float outOfCombatBase) {
    if (activeForm == kNiman && wieldsLightsaber) {
        return outOfCombatBase * 0.3f;
    }
    if (activeForm == kAffinity) {
        return outOfCombatBase * 0.6f;
    }
    return inCombatBase;
}

float forceRegenBonus(int activeForm) {
    return activeForm == kChannel ? 0.5f : 0.0f;
}

int blasterDeflectionModifier(int saberForm) {
    switch (saberForm) {
    case kSoresu:
    case kShien:
        return 2;
    case kMakashi:
    case kAtaru:
    case kJuyo:
        return -2;
    default:
        return 0;
    }
}

bool redirectsBlasterBolts(int saberForm, int deflectMargin) {
    if (saberForm == kShien) {
        return true;
    }
    if (saberForm == kSoresu) {
        return deflectMargin >= 3;
    }
    if (isSaberForm(saberForm)) {
        return deflectMargin >= 6;
    }
    return false;
}

float forcePowerDamageMultiplier(int activeForm) {
    return (activeForm == kPotency || activeForm == kMastery) ? 1.30f : 1.0f;
}

float forceBuffDurationMultiplier(int activeForm) {
    return (activeForm == kMastery) ? 2.0f : 1.0f;
}

FormVisualSpec formVisualSpec(int form) {
    static constexpr FormVisualSpec kNone {"None", "", glm::vec3(0.0f), false};
    static constexpr std::array<FormVisualSpec, 11> kSpecs {{
        {"Shii-Cho", "Determination", glm::vec3(0.28f, 0.88f, 0.65f), false},
        {"Makashi", "Contention", glm::vec3(0.95f, 0.82f, 0.36f), false},
        {"Soresu", "Resilience", glm::vec3(0.24f, 0.72f, 1.00f), false},
        {"Ataru", "Aggression", glm::vec3(0.32f, 0.96f, 0.38f), false},
        {"Shien", "Perseverance", glm::vec3(1.00f, 0.66f, 0.18f), false},
        {"Niman", "Moderation", glm::vec3(0.45f, 0.56f, 1.00f), false},
        {"Juyo", "Ferocity", glm::vec3(1.00f, 0.22f, 0.22f), false},
        {"Force Channel", "Flow", glm::vec3(0.62f, 0.88f, 1.00f), true},
        {"Force Potency", "Intensity", glm::vec3(0.92f, 0.32f, 0.96f), true},
        {"Force Affinity", "Equilibrium", glm::vec3(0.26f, 0.96f, 0.88f), true},
        {"Force Mastery", "Dominion", glm::vec3(0.76f, 0.38f, 1.00f), true},
    }};
    if (!isForm(form)) {
        return kNone;
    }
    return kSpecs[static_cast<size_t>(form - kShiiCho)];
}

int formFromName(const std::string &name) {
    std::string key;
    key.reserve(name.size());
    for (unsigned char ch : name) {
        if (ch == ' ' || ch == '-') {
            key.push_back('_');
        } else {
            key.push_back(static_cast<char>(std::tolower(ch)));
        }
    }
    if (key.empty() || key == "none" || key == "clear" || key == "off" || key == "0") {
        return kNoForm;
    }
    struct Entry {
        const char *token;
        int id;
    };
    static constexpr std::array<Entry, 15> kNames {{
        {"shii_cho", kShiiCho},
        {"shiicho", kShiiCho},
        {"makashi", kMakashi},
        {"soresu", kSoresu},
        {"ataru", kAtaru},
        {"shien", kShien},
        {"niman", kNiman},
        {"juyo", kJuyo},
        {"channel", kChannel},
        {"force_channel", kChannel},
        {"potency", kPotency},
        {"force_potency", kPotency},
        {"affinity", kAffinity},
        {"force_affinity", kAffinity},
        {"mastery", kMastery},
    }};
    if (key == "force_mastery") {
        return kMastery;
    }
    for (const auto &entry : kNames) {
        if (key == entry.token) {
            return entry.id;
        }
    }
    try {
        size_t used = 0;
        int parsed = std::stoi(key, &used);
        if (used == key.size() && isForm(parsed)) {
            return parsed;
        }
    } catch (const std::exception &) {
    }
    return -1;
}

int encodeProgressForm(int form) {
    return isForm(form) ? (form - kShiiCho + 1) : 0;
}

int decodeProgressForm(uint8_t nibble) {
    if (nibble == 0 || nibble > 11) {
        return kNoForm;
    }
    return kShiiCho + static_cast<int>(nibble) - 1;
}

int chooseEnemyForm(const EnemyFormContext &ctx) {
    auto allowed = [&](int form) {
        if (!isForm(form)) {
            return false;
        }
        if (isSaberForm(form) && !ctx.wieldsLightsaber) {
            return false;
        }
        if (ctx.knownMask == 0) {
            return true;
        }
        return (ctx.knownMask & (1u << (form - kShiiCho))) != 0;
    };
    auto pickFirst = [&](std::initializer_list<int> order) {
        for (int f : order) {
            if (allowed(f)) {
                return f;
            }
        }
        return kNoForm;
    };

    if (ctx.castingOffensiveForce) {
        if (int f = pickFirst({kMastery, kPotency, kChannel, kNiman}); f != kNoForm) {
            return f;
        }
    }
    if (ctx.underRangedFire && ctx.wieldsLightsaber) {
        if (int f = pickFirst({kShien, kSoresu, kShiiCho}); f != kNoForm) {
            return f;
        }
    }
    if (ctx.hpFrac <= 0.45f && ctx.wieldsLightsaber) {
        if (int f = pickFirst({kJuyo, kAtaru, kMakashi, kShiiCho}); f != kNoForm) {
            return f;
        }
    }
    if (ctx.targetWieldsLightsaber && ctx.nearbyEnemies <= 1 && ctx.wieldsLightsaber) {
        if (int f = pickFirst({kMakashi, kAtaru, kJuyo, kShiiCho}); f != kNoForm) {
            return f;
        }
    }
    if (ctx.nearbyEnemies >= 2 && ctx.wieldsLightsaber) {
        if (int f = pickFirst({kSoresu, kShien, kShiiCho}); f != kNoForm) {
            return f;
        }
    }
    return ctx.wieldsLightsaber
               ? pickFirst({kShiiCho, kSoresu, kMakashi, kNiman})
               : pickFirst({ctx.isDarkSide ? kPotency : kAffinity, kChannel, kMastery});
}

int cycleKnownForm(
    const CreatureAttributes &attributes,
    int currentActiveForm,
    bool hasLightsaber,
    int direction) {
    std::vector<int> candidates;
    candidates.reserve(11);
    for (int f = kShiiCho; f <= kMastery; ++f) {
        if (!attributes.hasSpell(static_cast<SpellType>(f))) {
            continue;
        }
        if (isSaberForm(f) && !hasLightsaber) {
            continue;
        }
        candidates.push_back(f);
    }
    if (candidates.empty()) {
        return kNoForm;
    }
    auto it = std::find(candidates.begin(), candidates.end(), currentActiveForm);
    if (it == candidates.end()) {
        return direction >= 0 ? candidates.front() : candidates.back();
    }
    size_t idx = static_cast<size_t>(std::distance(candidates.begin(), it));
    int step = direction >= 0 ? 1 : -1;
    size_t nextIdx = static_cast<size_t>((static_cast<int>(idx) + step + static_cast<int>(candidates.size())) %
                                         static_cast<int>(candidates.size()));
    return candidates[nextIdx];
}

std::string shortFormName(int form) {
    static constexpr const char *kNames[11] = {
        "Form I: Shii-Cho",
        "Form II: Makashi",
        "Form III: Soresu",
        "Form IV: Ataru",
        "Form V: Shien",
        "Form VI: Niman",
        "Form VII: Juyo",
        "Force Channel",
        "Force Potency",
        "Force Affinity",
        "Force Mastery",
    };
    if (!isForm(form)) {
        return "No Form";
    }
    return kNames[form - kShiiCho];
}

enum class FormLine {
    None,
    Guardian,
    Consular,
    Sentinel
};

static FormLine lineOf(ClassType type) {
    switch (type) {
    case ClassType::JediGuardian:
    case ClassType::JediWeaponMaster:
    case ClassType::SithMarauder:
        return FormLine::Guardian;
    case ClassType::JediConsular:
    case ClassType::JediMaster:
    case ClassType::SithLord:
        return FormLine::Consular;
    case ClassType::JediSentinel:
    case ClassType::JediWatchman:
    case ClassType::SithAssassin:
        return FormLine::Sentinel;
    default:
        return FormLine::None;
    }
}

std::vector<int> formsDue(ClassType lineClass, int forceLevel, int goodEvil) {
    std::vector<int> result;
    auto line = lineOf(lineClass);
    if (line == FormLine::None || forceLevel < 1) {
        return result;
    }
    auto add = [&result](int form) {
        if (std::find(result.begin(), result.end(), form) == result.end()) {
            result.push_back(form);
        }
    };
    // K2's teachers' order, story steps 0, 1 and 2.
    int darkFirst = goodEvil < 50 ? kPotency : kAffinity;
    int lightSecond = goodEvil < 50 ? kAffinity : kPotency;
    int steps[3] {kNoForm, kNoForm, kNoForm};
    switch (line) {
    case FormLine::Guardian:
        steps[0] = kAtaru;
        steps[1] = kShien;
        steps[2] = kJuyo;
        break;
    case FormLine::Consular:
        steps[0] = darkFirst;
        steps[1] = lightSecond;
        steps[2] = kMastery;
        break;
    case FormLine::Sentinel:
        steps[0] = kShien;
        steps[1] = kAtaru;
        steps[2] = kNiman;
        break;
    default:
        break;
    }
    struct Grant {
        int level;
        int form;
    };
    const Grant schedule[] {
        {1, kShiiCho},
        {1, kChannel},
        {2, kSoresu},
        {4, steps[0]},
        {6, kMakashi},
        {8, steps[1]},
        {10, kNiman},
        {12, steps[2]}};
    for (const auto &grant : schedule) {
        if (grant.level <= forceLevel && grant.form != kNoForm) {
            add(grant.form);
        }
    }
    return result;
}

} // namespace forms

} // namespace game

} // namespace reone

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

#include "reone/game/tacticalbrain.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <limits>
#include <vector>

#include <glm/geometric.hpp>

#include "reone/game/action/attackobject.h"
#include "reone/game/action/castspellatobject.h"
#include "reone/game/action/usefeat.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/spells.h"
#include "reone/game/di/services.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/game/object/module.h"
#include "reone/game/reputes.h"
#include "reone/system/logutil.h"

namespace reone {

namespace game {

namespace tactical {

namespace {

constexpr float kClusterRadius = 5.5f;
constexpr float kDrainAoERadius = 6.0f;
constexpr float kAntiKiteRange = 6.0f;
constexpr float kEngagementRange = 35.0f;
constexpr float kMaxSpellSeekRange = 28.0f;
constexpr int kHealCooldownRounds = 4;

std::string lowerAscii(const std::string &input) {
    std::string out;
    out.reserve(input.size());
    for (char c : input) {
        out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
    }
    return out;
}

float planarDistance(const glm::vec3 &a, const glm::vec3 &b) {
    return glm::length(glm::vec2(a.x - b.x, a.y - b.y));
}

int popcount3(uint32_t mask) {
    uint32_t v = mask & 0x7u;
    int count = 0;
    while (v != 0u) {
        count += static_cast<int>(v & 1u);
        v >>= 1u;
    }
    return count;
}

bool isForceProfile(TacticalAIProfile profile) {
    return profile == TacticalAIProfile::ForceAdept ||
           profile == TacticalAIProfile::ForceBoss ||
           profile == TacticalAIProfile::RaidBoss;
}

const TacticalSpellInfo *findKnownAffordable(const TacticalView &view, SpellType spellId) {
    for (const auto &sp : view.knownSpells) {
        if (sp.type == spellId && sp.forceCost <= view.forcePoints) {
            return &sp;
        }
    }
    return nullptr;
}

bool hasFeat(const TacticalView &view, FeatType feat) {
    return std::find(view.knownFeats.begin(), view.knownFeats.end(), feat) != view.knownFeats.end();
}

const TacticalSpellInfo *firstSpellInList(const TacticalView &view, const std::vector<SpellType> &order) {
    for (SpellType st : order) {
        if (const auto *sp = findKnownAffordable(view, st)) {
            return sp;
        }
    }
    return nullptr;
}

bool hasBuffFamilyActive(const TacticalActor &self, SpellType candidate) {
    int id = static_cast<int>(candidate);
    if (self.hasActiveSpell(id)) {
        return true;
    }
    // Speed line shares one family.
    if (candidate == SpellType::SpeedBurst || candidate == SpellType::KnightSpeed || candidate == SpellType::SpeedMastery) {
        return self.hasActiveSpell(static_cast<int>(SpellType::SpeedBurst)) ||
               self.hasActiveSpell(static_cast<int>(SpellType::KnightSpeed)) ||
               self.hasActiveSpell(static_cast<int>(SpellType::SpeedMastery));
    }
    // Force Armor / Aura share one family.
    if (candidate == SpellType::ForceAura || candidate == SpellType::ForceArmor) {
        return self.hasActiveSpell(static_cast<int>(SpellType::ForceAura)) ||
               self.hasActiveSpell(static_cast<int>(SpellType::ForceArmor));
    }
    // Force Mind / Valor family.
    if (candidate == SpellType::ForceMind || candidate == SpellType::KnightMind || candidate == SpellType::MindMastery) {
        return self.hasActiveSpell(static_cast<int>(SpellType::ForceMind)) ||
               self.hasActiveSpell(static_cast<int>(SpellType::KnightMind)) ||
               self.hasActiveSpell(static_cast<int>(SpellType::MindMastery));
    }
    return false;
}

int countClusteredEnemies(const TacticalView &view, const glm::vec3 &center, float radius, bool organicOnly, bool nonDisabledOnly) {
    int count = 0;
    for (const auto &enemy : view.enemies) {
        if (enemy.immortal) {
            continue;
        }
        if (organicOnly && enemy.droid) {
            continue;
        }
        if (nonDisabledOnly && (enemy.disabled || enemy.immuneStun)) {
            continue;
        }
        if (planarDistance(center, enemy.position) <= radius) {
            ++count;
        }
    }
    return count;
}

std::pair<int, int> countDisabledOrDebuffedInCluster(const TacticalView &view, const glm::vec3 &center, float radius) {
    int disabledCount = 0;
    int debuffedCount = 0;
    for (const auto &enemy : view.enemies) {
        if (enemy.immortal || enemy.hitPoints <= 0) {
            continue;
        }
        if (planarDistance(center, enemy.position) <= radius) {
            if (enemy.disabled) {
                ++disabledCount;
            }
            if (enemy.debuffed) {
                ++debuffedCount;
            }
        }
    }
    return {disabledCount, debuffedCount};
}

const TacticalActor *chooseTarget(const TacticalView &view) {
    const TacticalActor *best = nullptr;
    float bestScore = -std::numeric_limits<float>::infinity();
    for (const auto &enemy : view.enemies) {
        if (enemy.immortal || enemy.hitPoints <= 0) {
            continue;
        }
        float dist = planarDistance(view.self.position, enemy.position);
        float score = -dist;
        if (enemy.caster) {
            score += 22.0f;
        }
        if (enemy.hpRatio() < 0.35f) {
            score += 20.0f;
        }
        if (enemy.disabled || enemy.debuffed) {
            score += 14.0f;
        }
        if (enemy.target == view.self.id) {
            score += 12.0f;
        }
        if (view.forcedTauntTargetId != 0 && enemy.id == view.forcedTauntTargetId) {
            score += 1000.0f;
        }
        int cluster = countClusteredEnemies(view, enemy.position, kClusterRadius, false, false);
        if (cluster > 1) {
            score += static_cast<float>(cluster - 1) * 8.0f;
        }
        if (!best || score > bestScore) {
            best = &enemy;
            bestScore = score;
        }
    }
    return best;
}

FeatType chooseCombatFeat(const TacticalView &view) {
    static const std::array<FeatType, 9> kMeleeFeats {
        FeatType::MasterPowerAttack,
        FeatType::WhirlwindAttack,
        FeatType::MasterCriticalStrike,
        FeatType::ImprovedFlurry,
        FeatType::ImprovedPowerAttack,
        FeatType::ImprovedCriticalStrike,
        FeatType::Flurry,
        FeatType::PowerAttack,
        FeatType::CriticalStrike,
    };
    static const std::array<FeatType, 9> kRangedFeats {
        FeatType::MasterPowerBlast,
        FeatType::MultiShot,
        FeatType::MasterSniperShot,
        FeatType::ImprovedRapidShot,
        FeatType::ImprovedPowerBlast,
        FeatType::ImprovedSniperShot,
        FeatType::RapidShot,
        FeatType::PowerBlast,
        FeatType::SniperShot,
    };
    const auto &list = view.ranged ? kRangedFeats : kMeleeFeats;
    for (FeatType f : list) {
        if (hasFeat(view, f)) {
            return f;
        }
    }
    return FeatType::Invalid;
}

bool isSpellBuff(SpellType st) {
    switch (st) {
    case SpellType::ForceImmunity:
    case SpellType::ForceArmor:
    case SpellType::ForceAura:
    case SpellType::ForceShield:
    case SpellType::ResistColdHeatEnergy:
    case SpellType::ResistForce:
    case SpellType::SpeedMastery:
    case SpellType::KnightSpeed:
    case SpellType::SpeedBurst:
    case SpellType::MindMastery:
    case SpellType::KnightMind:
    case SpellType::ForceMind:
    case SpellType::BattleMeditation:
        return true;
    default:
        return false;
    }
}

bool hasSpellDebuffEffect(int spellId) {
    return spellId == static_cast<int>(SpellType::Plague) ||
           spellId == static_cast<int>(SpellType::Affliction) ||
           spellId == static_cast<int>(SpellType::Slow);
}

bool hasSpellBuffEffect(int spellId) {
    return isSpellBuff(static_cast<SpellType>(spellId));
}

bool isDisabledCreature(const Creature &c) {
    static const std::array<EffectType, 13> kDisableEffects {
        EffectType::Stunned,
        EffectType::Paralyze,
        EffectType::DroidStun,
        EffectType::Horrified,
        EffectType::Frightened,
        EffectType::Confused,
        EffectType::Entangle,
        EffectType::Sleep,
        EffectType::Dazed,
        EffectType::Choke,
        EffectType::CutSceneStunned,
        EffectType::CutSceneParalyze,
        EffectType::CutSceneHorrified,
    };
    for (EffectType et : kDisableEffects) {
        if (c.hasEffect(et)) {
            return true;
        }
    }
    return false;
}

bool isDebuffedCreature(const Creature &c) {
    static const std::array<EffectType, 11> kDebuffEffects {
        EffectType::Poison,
        EffectType::Disease,
        EffectType::Curse,
        EffectType::Slow,
        EffectType::AbilityDecrease,
        EffectType::AttackDecrease,
        EffectType::DamageDecrease,
        EffectType::ACDecrease,
        EffectType::MovementSpeedDecrease,
        EffectType::SavingThrowDecrease,
        EffectType::ForceResistanceDecrease,
    };
    for (EffectType et : kDebuffEffects) {
        if (c.hasEffect(et)) {
            return true;
        }
    }
    return false;
}

bool isCasterCreature(const Creature &c) {
    if (c.forcePoints() > 0 || c.attributes().hasFeat(FeatType::ForceSensitive)) {
        return true;
    }
    for (SpellType sp : c.attributes().spells()) {
        if (sp == SpellType::Heal || sp == SpellType::Cure || sp == SpellType::Lightning ||
            sp == SpellType::ForceStorm || sp == SpellType::Insanity || sp == SpellType::DeathField) {
            return true;
        }
    }
    return false;
}

void populateActor(TacticalActor &out, const Creature &c) {
    out.id = c.id();
    out.position = c.position();
    out.hitPoints = c.currentHitPoints();
    out.maxHitPoints = std::max(1, c.maxHitPoints());
    out.droid = c.racialType() == RacialType::Droid;
    out.immortal = c.isImmortal();
    out.caster = isCasterCreature(c);
    out.disabled = isDisabledCreature(c);
    out.debuffed = isDebuffedCreature(c);
    out.immuneStun = c.attributes().hasFeat(FeatType::ForceImmunityStun) ||
                     c.attributes().hasFeat(FeatType::ForceImmunityParalysis) ||
                     c.hasEffect(EffectType::SpellImmunity);
    out.forceResistant = c.hasEffect(EffectType::ForceResistanceIncrease) || c.hasEffect(EffectType::SpellImmunity);
    out.shielded = c.hasEffect(EffectType::ForceShield);
    if (auto tgt = c.getAttackTarget()) {
        out.target = tgt->id();
    }
    for (const auto &eff : c.effects()) {
        if (eff.spellId != std::numeric_limits<uint32_t>::max()) {
            int sid = static_cast<int>(eff.spellId);
            out.activeSpells.push_back(sid);
            if (hasSpellDebuffEffect(sid)) {
                out.debuffed = true;
            }
            if (hasSpellBuffEffect(sid)) {
                out.buffed = true;
            }
        }
    }
    if (c.hasEffect(EffectType::MovementSpeedIncrease) || c.hasEffect(EffectType::ACIncrease)) {
        out.buffed = true;
    }
    std::sort(out.activeSpells.begin(), out.activeSpells.end());
    out.activeSpells.erase(std::unique(out.activeSpells.begin(), out.activeSpells.end()), out.activeSpells.end());
}

TacticalDecision finishRound(
    TacticalDecision decision,
    TacticalCombatState &state,
    bool offensiveForceUsed,
    bool healUsed) {
    state.recentForceMask = ((state.recentForceMask << 1u) | (offensiveForceUsed ? 1u : 0u)) & 0xFFu;
    if (offensiveForceUsed) {
        state.lastOffensiveForceRound = state.roundCount;
    }
    if (healUsed) {
        state.lastHealRound = state.roundCount;
    }
    if (decision.kind == TacticalDecisionKind::CastSpell) {
        state.lastSpellId = static_cast<int>(decision.spell);
        ++state.totalForceCasts;
    }
    if (decision.isComboFollowup) {
        ++state.combosExecuted;
    }
    state.lastReason = decision.reason;
    return decision;
}

} // namespace

TacticalAIProfile parseTacticalAIProfile(const std::string &name) {
    std::string key = lowerAscii(name);
    if (key == "skirmisher" || key == "1") {
        return TacticalAIProfile::Skirmisher;
    }
    if (key == "force_adept" || key == "forceadept" || key == "2") {
        return TacticalAIProfile::ForceAdept;
    }
    if (key == "force_boss" || key == "forceboss" || key == "3") {
        return TacticalAIProfile::ForceBoss;
    }
    if (key == "raid_boss" || key == "raidboss" || key == "4") {
        return TacticalAIProfile::RaidBoss;
    }
    return TacticalAIProfile::Default;
}

const char *tacticalAIProfileName(TacticalAIProfile profile) {
    switch (profile) {
    case TacticalAIProfile::Skirmisher:
        return "skirmisher";
    case TacticalAIProfile::ForceAdept:
        return "force_adept";
    case TacticalAIProfile::ForceBoss:
        return "force_boss";
    case TacticalAIProfile::RaidBoss:
        return "raid_boss";
    case TacticalAIProfile::Default:
    default:
        return "default";
    }
}

bool TacticalActor::hasActiveSpell(int spellId) const {
    return std::binary_search(activeSpells.begin(), activeSpells.end(), spellId) ||
           std::find(activeSpells.begin(), activeSpells.end(), spellId) != activeSpells.end();
}

TacticalDecision decideTacticalRound(const TacticalView &view, TacticalCombatState &state) {
    ++state.roundCount;
    TacticalDecision decision;

    const TacticalActor *target = chooseTarget(view);
    if (!target) {
        decision.kind = TacticalDecisionKind::None;
        decision.reason = "no_target";
        return finishRound(std::move(decision), state, false, false);
    }

    float targetDist = planarDistance(view.self.position, target->position);
    bool forceUser = isForceProfile(view.profile);

    // 1. Defensive Opener / Buff Refresh (paced every >=3 rounds so bosses don't spend 4 straight rounds buffing).
    if (forceUser && (state.roundCount - state.lastBuffRound) >= 3) {
        static const std::vector<SpellType> kBuffPriority {
            SpellType::ForceImmunity,
            SpellType::ForceArmor,
            SpellType::ForceAura,
            SpellType::ResistColdHeatEnergy,
            SpellType::SpeedMastery,
            SpellType::KnightSpeed,
            SpellType::MindMastery,
            SpellType::ForceMind,
            SpellType::BattleMeditation,
        };
        for (SpellType candidate : kBuffPriority) {
            if (hasBuffFamilyActive(view.self, candidate)) {
                continue;
            }
            if (findKnownAffordable(view, candidate)) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = view.self.id;
                decision.spell = candidate;
                decision.reason = "buff:opener";
                state.lastBuffRound = state.roundCount;
                return finishRound(std::move(decision), state, false, false);
            }
        }
    }

    // 2. Self-Sustain with explicit cooldown (>= 4 rounds so bosses don't turtle-heal endlessly).
    bool sustainReady = (state.roundCount - state.lastHealRound) >= kHealCooldownRounds;
    if (forceUser && view.self.hpRatio() < 0.45f && sustainReady) {
        int organicNearby = countClusteredEnemies(view, view.self.position, kDrainAoERadius, true, false);
        if (organicNearby >= 2) {
            if (findKnownAffordable(view, SpellType::DeathField)) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = target->droid ? view.self.id : target->id;
                decision.spell = SpellType::DeathField;
                decision.reason = "combo:drain_aoe";
                decision.isComboFollowup = target->disabled || target->debuffed;
                return finishRound(std::move(decision), state, true, true);
            }
        }
        if (!target->droid) {
            if (findKnownAffordable(view, SpellType::DrainLife)) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = target->id;
                decision.spell = SpellType::DrainLife;
                decision.reason = "combo:drain_sustain";
                decision.isComboFollowup = target->disabled || target->debuffed;
                return finishRound(std::move(decision), state, true, true);
            }
        }
        if (const auto *heal = firstSpellInList(view, {SpellType::Heal, SpellType::Cure})) {
            decision.kind = TacticalDecisionKind::CastSpell;
            decision.targetId = view.self.id;
            decision.spell = heal->type;
            decision.reason = "sustain:heal";
            return finishRound(std::move(decision), state, false, true);
        }
    }

    // Force Cadence Discipline: limit consecutive offensive Force rounds.
    int recentOff = popcount3(state.recentForceMask);
    bool cadenceThrottled = false;
    if (view.profile == TacticalAIProfile::ForceAdept) {
        cadenceThrottled = (state.recentForceMask & 0x1u) != 0u;
    } else if (view.profile == TacticalAIProfile::ForceBoss || view.profile == TacticalAIProfile::RaidBoss) {
        cadenceThrottled = (recentOff >= 2);
    }

    if (forceUser && !cadenceThrottled) {
        // 3. Anti-Buff Counterplay.
        if (target->buffed || target->forceResistant || target->shielded) {
            if (const auto *breach = firstSpellInList(view, {SpellType::ForceBreach, SpellType::SupressForce})) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = target->id;
                decision.spell = breach->type;
                decision.reason = "combo:breach";
                decision.isComboFollowup = true;
                return finishRound(std::move(decision), state, true, false);
            }
        }

        int organicClusterAll = countClusteredEnemies(view, target->position, kClusterRadius, true, false);
        int organicClusterFree = countClusteredEnemies(view, target->position, kClusterRadius, true, true);
        int waveClusterFree = countClusteredEnemies(view, view.self.position, kClusterRadius, false, true);
        auto [clusterDisabled, clusterDebuffed] = countDisabledOrDebuffedInCluster(view, target->position, kClusterRadius);

        // 4a. Exploit disabled or debuffed target (or stunned/debuffed cluster beside target) without duplicating CC.
        if (target->disabled || target->debuffed || ((clusterDisabled > 0 || clusterDebuffed > 0) && organicClusterAll >= 2)) {
            std::vector<SpellType> exploitOrder;
            if (organicClusterAll >= 2) {
                exploitOrder.push_back(SpellType::ForceStorm);
                exploitOrder.push_back(SpellType::DeathField);
            }
            exploitOrder.push_back(SpellType::Lightning);
            exploitOrder.push_back(SpellType::Kill);
            exploitOrder.push_back(SpellType::DeathField);
            if (!target->droid) {
                exploitOrder.push_back(SpellType::DrainLife);
            }
            exploitOrder.push_back(SpellType::ForceStorm);
            exploitOrder.push_back(SpellType::Shock);
            exploitOrder.push_back(SpellType::Wound);
            if (target->droid) {
                exploitOrder.insert(exploitOrder.begin(), SpellType::DroidDestroy);
            }
            if (const auto *exploit = firstSpellInList(view, exploitOrder)) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = target->id;
                decision.spell = exploit->type;
                decision.reason = (target->disabled || clusterDisabled > 0) ? "combo:exploit_cc" : "combo:exploit_debuff";
                decision.isComboFollowup = true;
                return finishRound(std::move(decision), state, true, false);
            }
        }

        // 4b. AoE Crowd-Control Setup on clustered un-CC'd enemies.
        if (organicClusterFree >= 2 || waveClusterFree >= 2) {
            std::vector<SpellType> aoeCcOrder;
            if (organicClusterFree >= 2) {
                aoeCcOrder.push_back(SpellType::Insanity);
                aoeCcOrder.push_back(SpellType::Horror);
            }
            if (waveClusterFree >= 2) {
                aoeCcOrder.push_back(SpellType::ForceWave);
            }
            if (organicClusterFree >= 2) {
                aoeCcOrder.push_back(SpellType::Hold);
            }
            if (const auto *cc = firstSpellInList(view, aoeCcOrder)) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = (cc->type == SpellType::ForceWave) ? view.self.id : target->id;
                decision.spell = cc->type;
                decision.reason = "combo:aoe_cc";
                return finishRound(std::move(decision), state, true, false);
            }
        }

        // 4c. Debuff Setup vs healthy tanky organic target (cooldown per target so saves don't loop Plague).
        bool recentDebuffOnTarget = (state.lastDebuffTargetId == target->id) && ((state.roundCount - state.lastDebuffRound) < 3);
        if (target->hpRatio() > 0.65f && !target->debuffed && !target->droid && !recentDebuffOnTarget) {
            if (const auto *debuff = firstSpellInList(view, {SpellType::Plague, SpellType::Slow, SpellType::Affliction})) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = target->id;
                decision.spell = debuff->type;
                decision.reason = "combo:debuff_setup";
                state.lastDebuffTargetId = target->id;
                state.lastDebuffRound = state.roundCount;
                return finishRound(std::move(decision), state, true, false);
            }
        }

        // 4d. Anti-Kite & Single Control against distant or caster enemies.
        if ((!view.ranged && targetDist >= kAntiKiteRange) || target->caster) {
            std::vector<SpellType> ctrlOrder;
            if (target->droid) {
                ctrlOrder = {SpellType::DroidDestroy, SpellType::DroidDisable, SpellType::LightSaberThrowAdvanced, SpellType::LightSaberThrow};
            } else {
                ctrlOrder = {SpellType::LightSaberThrowAdvanced, SpellType::LightSaberThrow, SpellType::ForceWhirlwind,
                             SpellType::Choke, SpellType::ForcePush, SpellType::Stun};
            }
            if (const auto *ctrl = firstSpellInList(view, ctrlOrder)) {
                decision.kind = TacticalDecisionKind::CastSpell;
                decision.targetId = target->id;
                decision.spell = ctrl->type;
                decision.reason = (targetDist >= kAntiKiteRange) ? "combo:anti_kite" : "combo:control";
                return finishRound(std::move(decision), state, true, false);
            }
        }

        // 4e. Direct Force strike when eligible.
        std::vector<SpellType> directOrder = target->droid
            ? std::vector<SpellType>{SpellType::DroidDestroy, SpellType::ForceStorm, SpellType::Lightning, SpellType::Shock}
            : std::vector<SpellType>{SpellType::ForceStorm, SpellType::Lightning, SpellType::Kill, SpellType::Wound, SpellType::Shock};
        if (const auto *strike = firstSpellInList(view, directOrder)) {
            decision.kind = TacticalDecisionKind::CastSpell;
            decision.targetId = target->id;
            decision.spell = strike->type;
            decision.reason = "force:direct";
            return finishRound(std::move(decision), state, true, false);
        }
    }

    // 5. Combat Feat / Weapon Weave fallback.
    FeatType feat = chooseCombatFeat(view);
    if (feat != FeatType::Invalid) {
        decision.kind = TacticalDecisionKind::UseFeat;
        decision.targetId = target->id;
        decision.feat = feat;
        decision.reason = cadenceThrottled ? "weave:feat" : "attack:feat";
        return finishRound(std::move(decision), state, false, false);
    }

    decision.kind = TacticalDecisionKind::Attack;
    decision.targetId = target->id;
    decision.reason = cadenceThrottled ? "weave:attack" : "attack:basic";
    return finishRound(std::move(decision), state, false, false);
}

void runTacticalCombatRound(Game &game, Creature &creature) {
    if (creature.isDead() || creature.isTemporarilyDead()) {
        return;
    }
    auto module = game.module();
    auto area = module ? module->area() : nullptr;
    if (!area) {
        return;
    }
    auto &services = game.services().game;

    TacticalView view;
    populateActor(view.self, creature);
    view.profile = creature.tacticalAIProfile();
    view.forcePoints = creature.currentForce();
    view.attackRange = creature.getAttackRange();
    view.forcedTauntTargetId = creature.activeTauntTarget();
    if (auto weapon = creature.getEquippedItem(InventorySlots::rightWeapon); weapon && weapon->isRanged()) {
        view.ranged = true;
    }

    for (const auto &obj : area->getObjectsByType(ObjectType::Creature)) {
        auto other = std::static_pointer_cast<Creature>(obj);
        if (!other || other->id() == creature.id() || other->isDead() || other->isTemporarilyDead() ||
            !other->isRuntimeLive()) {
            continue;
        }
        float dist = glm::distance(creature.position(), other->position());
        if (dist > kEngagementRange) {
            continue;
        }
        if (services.reputes.getIsEnemy(creature, *other)) {
            if (other->isImmortal()) {
                continue;
            }
            TacticalActor enemy;
            populateActor(enemy, *other);
            view.enemies.push_back(std::move(enemy));
        } else if (other->faction() == creature.faction()) {
            TacticalActor ally;
            populateActor(ally, *other);
            view.allies.push_back(std::move(ally));
        }
    }

    for (SpellType st : creature.attributes().spells()) {
        auto spell = services.spells.get(st);
        if (!spell) {
            continue;
        }
        TacticalSpellInfo info;
        info.type = st;
        info.forceCost = creature.forcePowerCost(*spell);
        info.range = spell->range > 0.0f ? spell->range : kMaxSpellSeekRange;
        info.hostile = spell->hostile;
        view.knownSpells.push_back(info);
    }
    for (FeatType ft : creature.attributes().feats()) {
        view.knownFeats.push_back(ft);
    }

    TacticalDecision decision = decideTacticalRound(view, creature.tacticalState());
    if (decision.kind == TacticalDecisionKind::None) {
        return;
    }

    auto target = game.getObjectById(decision.targetId);
    if (!target || target->isDead()) {
        return;
    }

    creature.clearAllActions();
    switch (decision.kind) {
    case TacticalDecisionKind::CastSpell: {
        auto spell = services.spells.get(decision.spell);
        if (spell && creature.canAffordForcePower(*spell)) {
            creature.addAction(game.newAction<CastSpellAtObjectAction>(
                std::move(spell), std::move(target), std::optional<std::shared_ptr<Item>>(), /*cheat=*/false));
            return;
        }
        creature.addAction(game.newAction<AttackObjectAction>(std::move(target)));
        break;
    }
    case TacticalDecisionKind::UseFeat:
        creature.addAction(game.newAction<UseFeatAction>(decision.feat, std::move(target)));
        break;
    case TacticalDecisionKind::Attack:
    default:
        creature.addAction(game.newAction<AttackObjectAction>(std::move(target)));
        break;
    }
}

} // namespace tactical

} // namespace game

} // namespace reone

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

#include "reone/game/tacticalbrain.h"

using namespace reone::game;
using namespace reone::game::tactical;

namespace {

TacticalActor makeActor(uint32_t id, glm::vec3 pos, int hp = 120, int maxHp = 120) {
    TacticalActor a;
    a.id = id;
    a.position = pos;
    a.hitPoints = hp;
    a.maxHitPoints = maxHp;
    return a;
}

std::vector<TacticalSpellInfo> fullForceLoadout() {
    return {
        {SpellType::ForceImmunity, 20, 0.0f, false},
        {SpellType::ForceArmor, 15, 0.0f, false},
        {SpellType::SpeedMastery, 20, 0.0f, false},
        {SpellType::ForceBreach, 15, 25.0f, true},
        {SpellType::SupressForce, 15, 25.0f, true},
        {SpellType::Insanity, 20, 25.0f, true},
        {SpellType::ForceWave, 20, 10.0f, true},
        {SpellType::ForceStorm, 25, 25.0f, true},
        {SpellType::Lightning, 20, 25.0f, true},
        {SpellType::Plague, 15, 25.0f, true},
        {SpellType::DeathField, 25, 25.0f, true},
        {SpellType::DrainLife, 15, 25.0f, true},
        {SpellType::Kill, 20, 25.0f, true},
        {SpellType::LightSaberThrowAdvanced, 15, 25.0f, true},
        {SpellType::Heal, 15, 0.0f, false},
    };
}

} // namespace

TEST(TacticalBrain, opener_buffs_once_without_duplicate_recast) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    view.profile = TacticalAIProfile::RaidBoss;
    view.forcePoints = 500;
    view.knownSpells = {{SpellType::ForceArmor, 15, 0.0f, false}, {SpellType::Lightning, 20, 25.0f, true}};
    view.enemies = {makeActor(1, {4.0f, 0.0f, 0.0f}, 120, 120)};

    TacticalCombatState state;
    auto d1 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, d1.kind);
    EXPECT_EQ(SpellType::ForceArmor, d1.spell);
    EXPECT_EQ("buff:opener", d1.reason);

    // Once ForceArmor is active on self, the next round moves to offense instead of re-casting ForceAura/Armor.
    view.self.activeSpells = {static_cast<int>(SpellType::ForceArmor)};
    auto d2 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, d2.kind);
    EXPECT_NE(SpellType::ForceArmor, d2.spell);
}

TEST(TacticalBrain, breaches_buffed_or_resistant_target) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    view.self.activeSpells = {static_cast<int>(SpellType::ForceArmor)};
    view.profile = TacticalAIProfile::ForceBoss;
    view.forcePoints = 400;
    view.knownSpells = {
        {SpellType::ForceArmor, 15, 0.0f, false},
        {SpellType::ForceBreach, 15, 25.0f, true},
        {SpellType::Lightning, 20, 25.0f, true},
    };
    TacticalActor shielded = makeActor(1, {3.0f, 0.0f, 0.0f}, 140, 140);
    shielded.shielded = true;
    view.enemies = {shielded};

    TacticalCombatState state;
    auto d = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, d.kind);
    EXPECT_EQ(SpellType::ForceBreach, d.spell);
    EXPECT_EQ("combo:breach", d.reason);
    EXPECT_TRUE(d.isComboFollowup);
    EXPECT_EQ(1, state.combosExecuted);
}

TEST(TacticalBrain, two_step_aoe_cc_then_force_storm_combo_avoids_duplicate_cc) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2500, 2500);
    view.self.activeSpells = {
        static_cast<int>(SpellType::ForceImmunity),
        static_cast<int>(SpellType::ForceArmor),
        static_cast<int>(SpellType::SpeedMastery),
    };
    view.profile = TacticalAIProfile::RaidBoss;
    view.forcePoints = 500;
    view.knownSpells = fullForceLoadout();
    view.enemies = {
        makeActor(1, {8.0f, 0.0f, 0.0f}, 150, 150),
        makeActor(2, {9.5f, 1.5f, 0.0f}, 150, 150),
    };

    TacticalCombatState state;
    auto r1 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, r1.kind);
    EXPECT_EQ(SpellType::Insanity, r1.spell);
    EXPECT_EQ("combo:aoe_cc", r1.reason);

    // Next round both enemies are disabled by Insanity -> must exploit with ForceStorm, NOT recast Insanity!
    view.enemies[0].disabled = true;
    view.enemies[1].disabled = true;
    auto r2 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, r2.kind);
    EXPECT_EQ(SpellType::ForceStorm, r2.spell);
    EXPECT_EQ("combo:exploit_cc", r2.reason);
    EXPECT_TRUE(r2.isComboFollowup);
    EXPECT_GE(state.combosExecuted, 1);

    // Round 3: after 2 offensive Force casts in a row, cadence discipline weaves weapon/feat instead of spamming 3x!
    view.knownFeats = {FeatType::MasterPowerAttack};
    auto r3 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::UseFeat, r3.kind);
    EXPECT_EQ("weave:feat", r3.reason);
}

TEST(TacticalBrain, plague_debuff_chains_into_exploit_follow_up) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    view.self.activeSpells = {
        static_cast<int>(SpellType::ForceImmunity),
        static_cast<int>(SpellType::ForceArmor),
        static_cast<int>(SpellType::SpeedMastery),
    };
    view.profile = TacticalAIProfile::ForceBoss;
    view.forcePoints = 400;
    view.knownSpells = {
        {SpellType::Plague, 15, 25.0f, true},
        {SpellType::Lightning, 20, 25.0f, true},
        {SpellType::Kill, 20, 25.0f, true},
    };
    view.enemies = {makeActor(1, {2.0f, 0.0f, 0.0f}, 200, 200)};

    TacticalCombatState state;
    auto r1 = decideTacticalRound(view, state);
    EXPECT_EQ(SpellType::Plague, r1.spell);
    EXPECT_EQ("combo:debuff_setup", r1.reason);

    view.enemies[0].debuffed = true;
    auto r2 = decideTacticalRound(view, state);
    EXPECT_EQ(SpellType::Lightning, r2.spell);
    EXPECT_EQ("combo:exploit_debuff", r2.reason);
    EXPECT_GE(state.combosExecuted, 1);
}

TEST(TacticalBrain, low_hp_sustain_triggers_drain_with_cooldown) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 800, 2500);
    view.self.activeSpells = {
        static_cast<int>(SpellType::ForceImmunity),
        static_cast<int>(SpellType::ForceArmor),
        static_cast<int>(SpellType::SpeedMastery),
    };
    view.profile = TacticalAIProfile::RaidBoss;
    view.forcePoints = 400;
    view.knownSpells = {
        {SpellType::DeathField, 25, 25.0f, true},
        {SpellType::DrainLife, 15, 25.0f, true},
        {SpellType::Lightning, 20, 25.0f, true},
    };
    view.enemies = {
        makeActor(1, {2.0f, 0.0f, 0.0f}, 180, 180),
        makeActor(2, {3.0f, 1.0f, 0.0f}, 180, 180),
    };

    TacticalCombatState state;
    auto r1 = decideTacticalRound(view, state);
    EXPECT_EQ(SpellType::DeathField, r1.spell);
    EXPECT_EQ("combo:drain_aoe", r1.reason);

    // Still <45% next round, but heal cooldown prevents turtling back-to-back heals.
    auto r2 = decideTacticalRound(view, state);
    EXPECT_NE(SpellType::DeathField, r2.spell);
    EXPECT_NE("sustain:heal", r2.reason);
}

TEST(TacticalBrain, anti_kite_throws_lightsaber_at_distant_target_and_skips_immortals) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 600, 600);
    view.self.activeSpells = {static_cast<int>(SpellType::ForceArmor)};
    view.profile = TacticalAIProfile::ForceBoss;
    view.forcePoints = 200;
    view.knownSpells = {
        {SpellType::LightSaberThrowAdvanced, 15, 25.0f, true},
        {SpellType::Lightning, 20, 25.0f, true},
    };
    TacticalActor immortalHost = makeActor(1, {1.5f, 0.0f, 0.0f}, 9999, 9999);
    immortalHost.immortal = true;
    TacticalActor kitingPlayer = makeActor(2, {12.0f, 0.0f, 0.0f}, 120, 250);
    view.enemies = {immortalHost, kitingPlayer};

    TacticalCombatState state;
    auto d = decideTacticalRound(view, state);
    EXPECT_EQ(2u, d.targetId);
    EXPECT_EQ(SpellType::LightSaberThrowAdvanced, d.spell);
    EXPECT_EQ("combo:anti_kite", d.reason);
}

TEST(TacticalBrain, cluster_with_partial_insanity_stun_still_triggers_aoe_force_storm_combo) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    view.self.activeSpells = {
        static_cast<int>(SpellType::ForceImmunity),
        static_cast<int>(SpellType::ForceArmor),
        static_cast<int>(SpellType::SpeedMastery),
        static_cast<int>(SpellType::MindMastery),
    };
    view.profile = TacticalAIProfile::RaidBoss;
    view.forcePoints = 400;
    view.knownSpells = fullForceLoadout();
    // Enemy 1 saved vs Insanity and is attacking self (high score), while Enemy 2 beside them is disabled!
    TacticalActor standing = makeActor(1, {2.0f, 0.0f, 0.0f}, 180, 180);
    standing.caster = true;
    standing.target = 10;
    TacticalActor stunnedBeside = makeActor(2, {4.5f, 0.0f, 0.0f}, 180, 180);
    stunnedBeside.disabled = true;
    view.enemies = {standing, stunnedBeside};

    TacticalCombatState state;
    auto d = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, d.kind);
    EXPECT_EQ(SpellType::ForceStorm, d.spell);
    EXPECT_EQ("combo:exploit_cc", d.reason);
    EXPECT_TRUE(d.isComboFollowup);
    EXPECT_EQ(1, state.combosExecuted);
}

TEST(TacticalBrain, multi_buff_boss_pivots_after_first_opener_and_avoids_plague_spam_on_save) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    view.profile = TacticalAIProfile::RaidBoss;
    view.forcePoints = 400;
    view.knownSpells = fullForceLoadout();
    view.knownSpells.push_back({SpellType::Plague, 15, 25.0f, true});
    view.enemies = {
        makeActor(1, {2.0f, 0.0f, 0.0f}, 180, 180),
        makeActor(2, {4.0f, 0.5f, 0.0f}, 180, 180),
    };

    // Round 1 casts 1 opener buff; Round 2 pivots to AoE CC instead of chaining buffs; Round 3 exploits CC.
    TacticalCombatState state;
    auto r1 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, r1.kind);
    EXPECT_EQ(SpellType::ForceImmunity, r1.spell);
    EXPECT_EQ("buff:opener", r1.reason);
    view.self.activeSpells.push_back(static_cast<int>(SpellType::ForceImmunity));

    auto r2 = decideTacticalRound(view, state);
    EXPECT_EQ(TacticalDecisionKind::CastSpell, r2.kind);
    EXPECT_EQ(SpellType::Insanity, r2.spell);
    EXPECT_EQ("combo:aoe_cc", r2.reason);

    view.enemies[0].disabled = true;
    auto r3 = decideTacticalRound(view, state);
    EXPECT_EQ(SpellType::ForceStorm, r3.spell);
    EXPECT_EQ("combo:exploit_cc", r3.reason);
    EXPECT_TRUE(r3.isComboFollowup);
    EXPECT_EQ(1, state.combosExecuted);

    // Single target that resists Plague: casts combo:debuff_setup once, then avoids Plague spam on the next round.
    TacticalView singleView;
    singleView.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    singleView.self.activeSpells = {
        static_cast<int>(SpellType::ForceImmunity),
        static_cast<int>(SpellType::ForceArmor),
    };
    singleView.profile = TacticalAIProfile::ForceBoss;
    singleView.forcePoints = 400;
    singleView.knownSpells = {
        {SpellType::Plague, 15, 25.0f, true},
        {SpellType::Lightning, 20, 25.0f, true},
    };
    singleView.enemies = {makeActor(1, {2.0f, 0.0f, 0.0f}, 200, 200)};

    TacticalCombatState debuffState;
    auto d1 = decideTacticalRound(singleView, debuffState);
    EXPECT_EQ(SpellType::Plague, d1.spell);
    EXPECT_EQ("combo:debuff_setup", d1.reason);

    // Target saved (debuffed still false): next round switches to direct strike instead of repeating Plague.
    auto d2 = decideTacticalRound(singleView, debuffState);
    EXPECT_NE("combo:debuff_setup", d2.reason);
    EXPECT_EQ(SpellType::Lightning, d2.spell);
}

TEST(TacticalBrain, forced_taunt_target_overrides_threat_scoring) {
    TacticalView view;
    view.self = makeActor(10, {0.0f, 0.0f, 0.0f}, 2400, 2400);
    view.profile = TacticalAIProfile::RaidBoss;
    view.forcePoints = 0;
    view.forcedTauntTargetId = 1;

    TacticalActor taunter = makeActor(1, {8.0f, 0.0f, 0.0f}, 220, 220);
    TacticalActor injuredCaster = makeActor(2, {2.0f, 0.0f, 0.0f}, 20, 200);
    injuredCaster.caster = true;
    injuredCaster.target = 10;
    view.enemies = {injuredCaster, taunter};

    TacticalCombatState state;
    auto d = decideTacticalRound(view, state);
    EXPECT_EQ(1u, d.targetId);
}

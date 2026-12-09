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

// C10 movement and pathing: deterministic unstuck, local avoidance, the
// give-up rule, door barriers, party following and the friendly-collision
// option. See design note c10_movement.

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"

#include "reone/game/action/attackobject.h"
#include "reone/game/action/follow.h"
#include "reone/game/action/followleader.h"
#include "reone/game/action/movetolocation.h"
#include "reone/game/action/movetopoint.h"
#include "reone/game/action/interactobject.h"
#include "reone/game/action/opencontainer.h"
#include "reone/game/action/useskill.h"
#include "reone/game/coopreplication.h"
#include "reone/game/cooprevive.h"
#include "reone/game/d20/spell.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/effect/damage.h"
#include "reone/game/effect/death.h"
#include "reone/game/effect/movementspeedincrease.h"
#include "reone/game/effect/paralyze.h"
#include "reone/game/effect/stunned.h"
#include "reone/net/protocol.h"
#include "reone/game/hitphysics.h"
#include "reone/game/saberclash.h"
#include "reone/game/object/placeable.h"
#include "reone/game/game.h"
#include "reone/game/location.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/door.h"
#include "reone/game/party.h"
#include "reone/game/pathfinder.h"
#include "reone/graphics/walkmesh.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/game/object/item.h"
#include "reone/scene/collision.h"
#include "reone/system/randomutil.h"

using namespace reone;
using namespace reone::game;
using namespace testing;

namespace {

constexpr float kTick = 1.0f / 30.0f;

// A straight corridor, x in [-20, 20] and y in [-2, 2], as one room.
void loadCorridor(Pathfinder &pf) {
    graphics::Walkmesh walkmesh;
    walkmesh.vertices = {
        glm::vec3(-20.0f, -2.0f, 0.0f),
        glm::vec3(20.0f, -2.0f, 0.0f),
        glm::vec3(20.0f, 2.0f, 0.0f),
        glm::vec3(-20.0f, 2.0f, 0.0f)};
    walkmesh.faces = {{0, 1, 2}, {0, 2, 3}};
    walkmesh.materials = {0, 0};
    std::set<uint32_t> walkable {0};
    uniwalkLoadRoom(pf.uni, walkmesh, walkable);
    uniwalkFinalize(pf.uni);
    pf.paths.resize(64);
}

std::shared_ptr<resource::TwoDA> creatureSpeeds() {
    resource::TwoDA::Builder builder;
    builder.columns({"label", "2daname", "walkrate", "runrate"});
    builder.row({"PC_Movement", "PLAYER", "1.75", "5.40"});
    return std::shared_ptr<resource::TwoDA>(builder.build());
}

struct MovementHarness {
    TestEngine engine;
    NiceMock<scene::MockSceneGraph> sceneGraph;
    StubConsole console;
    std::unique_ptr<Game> game;
    std::shared_ptr<Area> area;
    std::shared_ptr<Creature> pc;

    explicit MovementHarness(bool corridor = true) {
        engine.init();
        ON_CALL(engine.sceneModule().graphs(), get(_))
            .WillByDefault(ReturnRef(sceneGraph));
        ON_CALL(sceneGraph, testElevation(_, _))
            .WillByDefault(Invoke([](const glm::vec3 &position, scene::Collision &collision) {
                // Ground exists only over the corridor.
                if (glm::abs(position.x) > 20.0f || glm::abs(position.y) > 2.0f) {
                    return false;
                }
                collision.intersection = position;
                collision.intersection.z = 0.0f;
                collision.material = 0;
                collision.user = nullptr;
                return true;
            }));
        ON_CALL(engine.resourceModule().twoDas(), get("creaturespeed"))
            .WillByDefault(Return(creatureSpeeds()));
        game = std::make_unique<Game>(resource::GameID::KotOR, "", engine.options(), engine.services(), console);
        area = game->newArea();
        TestGameModule::setActiveModuleArea(*game, area);
        if (corridor) {
            loadCorridor(area->pathfinder());
        }
        pc = spawn(glm::vec3(0.0f));
        game->party().addMember(kNpcPlayer, pc);
        game->party().setPlayer(pc);
    }

    std::shared_ptr<Creature> spawn(const glm::vec3 &position) {
        auto creature = game->newCreature();
        creature->setWalkRate(0);
        creature->setPosition(position);
        area->add(creature);
        return creature;
    }
};

// --- 1. Deterministic unstuck ------------------------------------------------

glm::vec3 steerWithoutProgress(MovementHarness &harness, const glm::vec3 &position, const glm::vec3 &next) {
    harness.pc->setPosition(position);
    const Uniwalk &uni = harness.area->pathfinder().uni;
    harness.pc->computeSteeringForce(uni, next, kTick);
    // The creature did not move since the previous tick.
    return harness.pc->computeSteeringForce(uni, next, kTick);
}

TEST(C10Unstuck, side_step_goes_to_the_open_side_of_the_walkmesh_and_stays_planar) {
    {
        MovementHarness harness;
        // Near the +y wall, heading +x: the open side is -y (the right).
        glm::vec3 force = steerWithoutProgress(harness, glm::vec3(0.0f, 1.5f, 0.0f), glm::vec3(5.0f, 1.5f, 0.0f));
        EXPECT_LT(force.y, -0.5f);
        EXPECT_FLOAT_EQ(0.0f, force.z);
    }
    {
        MovementHarness harness;
        // Near the -y wall: the open side is +y (the left).
        glm::vec3 force = steerWithoutProgress(harness, glm::vec3(0.0f, -1.5f, 0.0f), glm::vec3(5.0f, -1.5f, 0.0f));
        EXPECT_GT(force.y, 0.5f);
        EXPECT_FLOAT_EQ(0.0f, force.z);
    }
}

TEST(C10Unstuck, side_step_avoids_a_creature_on_the_open_side) {
    MovementHarness harness;
    // Mid-corridor both sides are on the walkmesh; a creature stands on the
    // right, so the side-step goes left.
    harness.spawn(glm::vec3(0.0f, -1.0f, 0.0f));
    glm::vec3 force = steerWithoutProgress(harness, glm::vec3(0.0f, 0.0f, 0.0f), glm::vec3(5.0f, 0.0f, 0.0f));
    EXPECT_GT(force.y, 0.5f);
}

TEST(C10Unstuck, side_step_is_identical_across_runs_and_draws_no_gameplay_randomness) {
    glm::vec3 first;
    glm::vec3 second;
    uint64_t drawsFirst = 0;
    uint64_t drawsSecond = 0;
    {
        MovementHarness harness;
        uint64_t before = gameplayRandom().draws();
        first = steerWithoutProgress(harness, glm::vec3(0.0f, 0.3f, 0.0f), glm::vec3(5.0f, 0.3f, 0.0f));
        drawsFirst = gameplayRandom().draws() - before;
    }
    {
        MovementHarness harness;
        uint64_t before = gameplayRandom().draws();
        second = steerWithoutProgress(harness, glm::vec3(0.0f, 0.3f, 0.0f), glm::vec3(5.0f, 0.3f, 0.0f));
        drawsSecond = gameplayRandom().draws() - before;
    }
    EXPECT_EQ(first, second);
    EXPECT_EQ(0u, drawsFirst);
    EXPECT_EQ(0u, drawsSecond);
}

TEST(C10Unstuck, progress_means_no_side_step) {
    MovementHarness harness;
    const Uniwalk &uni = harness.area->pathfinder().uni;
    harness.pc->setPosition(glm::vec3(0.0f, 1.5f, 0.0f));
    harness.pc->computeSteeringForce(uni, glm::vec3(5.0f, 1.5f, 0.0f), kTick);
    harness.pc->setPosition(glm::vec3(0.1f, 1.5f, 0.0f));
    glm::vec3 force = harness.pc->computeSteeringForce(uni, glm::vec3(5.0f, 1.5f, 0.0f), kTick);
    // Only the desired direction and the wall keep-out remain.
    EXPECT_GT(force.x, 0.9f);
    EXPECT_GT(force.y, -0.5f);
}

// --- 2. Creature-aware local avoidance ----------------------------------------

TEST(C10Avoidance, creature_ahead_is_passed_on_the_side_away_from_it) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    const glm::vec3 forward(1.0f, 0.0f, 0.0f);

    auto blocker = harness.spawn(glm::vec3(-8.5f, 0.3f, 0.0f));
    // The blocker is a little to the left: steer right (-y).
    EXPECT_LT(harness.pc->computeCreatureAvoidance(forward).y, 0.0f);

    blocker->setPosition(glm::vec3(-8.5f, -0.3f, 0.0f));
    EXPECT_GT(harness.pc->computeCreatureAvoidance(forward).y, 0.0f);

    // Dead ahead: keep right.
    blocker->setPosition(glm::vec3(-8.5f, 0.0f, 0.0f));
    EXPECT_LT(harness.pc->computeCreatureAvoidance(forward).y, 0.0f);
}

TEST(C10Avoidance, creatures_behind_beside_or_far_ahead_are_ignored) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    const glm::vec3 forward(1.0f, 0.0f, 0.0f);
    harness.spawn(glm::vec3(-11.0f, 0.0f, 0.0f));  // behind
    harness.spawn(glm::vec3(-9.0f, 1.8f, 0.0f));   // beside, clear of the route
    harness.spawn(glm::vec3(-3.0f, 0.0f, 0.0f));   // beyond the look-ahead
    EXPECT_EQ(glm::vec3(0.0f), harness.pc->computeCreatureAvoidance(forward));
}

TEST(C10Avoidance, a_dead_creature_is_not_an_obstacle) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    auto body = harness.spawn(glm::vec3(-8.5f, 0.2f, 0.0f));
    body->damage(100000, nullptr);
    ASSERT_TRUE(body->isDead());
    EXPECT_EQ(glm::vec3(0.0f), harness.pc->computeCreatureAvoidance(glm::vec3(1.0f, 0.0f, 0.0f)));
}

TEST(C10Avoidance, result_does_not_depend_on_the_order_creatures_were_added) {
    // The same two blockers, spawned in opposite orders so the area lists
    // them differently; ids are the same in both runs.
    glm::vec3 forces[2];
    for (int run = 0; run < 2; ++run) {
        MovementHarness harness;
        harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
        auto a = harness.game->newCreature();
        auto b = harness.game->newCreature();
        a->setPosition(glm::vec3(-8.6f, 0.25f, 0.0f));
        b->setPosition(glm::vec3(-8.0f, -0.4f, 0.0f));
        if (run == 0) {
            harness.area->add(a);
            harness.area->add(b);
        } else {
            harness.area->add(b);
            harness.area->add(a);
        }
        forces[run] = harness.pc->computeCreatureAvoidance(glm::vec3(1.0f, 0.0f, 0.0f));
    }
    EXPECT_NE(glm::vec3(0.0f), forces[0]);
    EXPECT_EQ(forces[0], forces[1]);
}

TEST(C10Avoidance, walking_down_a_corridor_goes_around_a_standing_creature) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    auto blocker = harness.spawn(glm::vec3(-5.0f, 0.0f, 0.0f));
    const glm::vec3 dest(0.0f, 0.0f, 0.0f);
    bool reached = false;
    float minClearance = 100.0f;
    for (int tick = 0; tick < 30 * 15 && !reached; ++tick) {
        reached = harness.pc->navigateTo(dest, false, 0.5f, kTick);
        minClearance = std::min(minClearance, glm::distance(glm::vec2(harness.pc->position()), glm::vec2(blocker->position())));
    }
    EXPECT_TRUE(reached);
    EXPECT_FALSE(harness.pc->navigationFailed());
    // Never walked through the blocker's personal space.
    EXPECT_GE(minClearance, 1.1f);
}

// --- 3. Give-up rule for blocked routes --------------------------------------

// A line of creatures across the corridor at x = 0 that nothing can pass.
std::vector<std::shared_ptr<Creature>> wallOfCreatures(MovementHarness &harness) {
    std::vector<std::shared_ptr<Creature>> wall;
    for (float y = -2.0f; y <= 2.01f; y += 1.0f) {
        wall.push_back(harness.spawn(glm::vec3(0.0f, y, 0.0f)));
    }
    return wall;
}

bool anyPathActive(const Pathfinder &pf) {
    return std::any_of(pf.paths.begin(), pf.paths.end(), [](const AStarPath &p) { return p.active; });
}

TEST(C10GiveUp, a_move_blocked_by_creatures_gives_up_after_repeated_bumps) {
    MovementHarness harness;
    wallOfCreatures(harness);
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    auto action = harness.game->newAction<MoveToPointAction>(glm::vec3(10.0f, 0.0f, 0.0f));
    harness.pc->addAction(action);

    int ticks = 0;
    float maxX = -100.0f;
    for (; ticks < 30 * 20 && !action->isCompleted(); ++ticks) {
        harness.pc->update(kTick);
        maxX = std::max(maxX, harness.pc->position().x);
    }
    ASSERT_TRUE(action->isCompleted());
    // K2 behaviour: walking up to the wall takes a few seconds, then the
    // bumps end the walk well before the no-progress backstop would.
    EXPECT_LT(ticks, static_cast<int>((Creature::kNavigationGiveUpSeconds + 8.0f) * 30));
    EXPECT_LT(maxX, 0.0f);

    // Nothing is left behind: queue empty, not moving, path slot released,
    // movement not restricted.
    harness.pc->update(kTick);
    EXPECT_TRUE(harness.pc->actions().empty());
    EXPECT_EQ(Creature::MovementType::None, harness.pc->movementType());
    EXPECT_FALSE(anyPathActive(harness.area->pathfinder()));
    EXPECT_FALSE(harness.pc->isMovementRestricted());
}

TEST(C10GiveUp, a_bump_counts_and_flips_the_remembered_pass_side) {
    MovementHarness harness;
    auto blocker = harness.spawn(glm::vec3(1.0f, 0.0f, 0.0f));
    blocker->setFacing(glm::radians(90.0f)); // facing the mover (-x)
    harness.pc->setFacing(glm::radians(-90.0f)); // facing +x
    ASSERT_FALSE(harness.pc->passesOnLeft());
    harness.pc->recordStepBlock(blocker->id(), false);
    steerWithoutProgress(harness, glm::vec3(0.0f), glm::vec3(5.0f, 0.0f, 0.0f));
    EXPECT_EQ(1, harness.pc->bumpCount());
    // K2 behaviour: the walker's side flips; facing each other, the blocker
    // takes the walker's new side.
    EXPECT_TRUE(harness.pc->passesOnLeft());
    EXPECT_TRUE(blocker->passesOnLeft());
}

TEST(C10GiveUp, a_step_nothing_blocked_is_not_a_bump) {
    MovementHarness harness;
    harness.pc->recordStepBlock(script::kObjectInvalid, false);
    steerWithoutProgress(harness, glm::vec3(0.0f), glm::vec3(5.0f, 0.0f, 0.0f));
    EXPECT_EQ(0, harness.pc->bumpCount());
}

TEST(C10GiveUp, a_blockage_that_clears_in_time_does_not_fail_the_move) {
    MovementHarness harness;
    auto wall = wallOfCreatures(harness);
    harness.pc->setPosition(glm::vec3(-3.0f, 0.0f, 0.0f));
    auto action = harness.game->newAction<MoveToPointAction>(glm::vec3(10.0f, 0.0f, 0.0f));
    harness.pc->addAction(action);
    // Blocked for about 3 s, then the creatures step aside.
    for (int tick = 0; tick < 90; ++tick) {
        harness.pc->update(kTick);
    }
    ASSERT_FALSE(action->isCompleted());
    for (auto &creature : wall) {
        creature->setPosition(glm::vec3(0.0f, creature->position().y > 0.0f ? 30.0f : -30.0f, 0.0f));
    }
    for (int tick = 0; tick < 30 * 20 && !action->isCompleted(); ++tick) {
        harness.pc->update(kTick);
    }
    EXPECT_TRUE(action->isCompleted());
    EXPECT_GT(harness.pc->position().x, 8.0f);
}

TEST(C10GiveUp, a_forced_move_keeps_trying_until_its_timeout) {
    MovementHarness harness;
    wallOfCreatures(harness);
    harness.pc->setPosition(glm::vec3(-3.0f, 0.0f, 0.0f));
    auto location = std::make_shared<Location>(glm::vec3(10.0f, 0.0f, 0.0f), 0.0f);
    auto action = harness.game->newAction<MoveToLocationAction>(location, false, true, 30.0f);
    harness.pc->addAction(action);
    for (int tick = 0; tick < static_cast<int>((Creature::kNavigationGiveUpSeconds * 2 + 2.0f) * 30); ++tick) {
        harness.pc->update(kTick);
    }
    // Past two give-up windows, still walking at the wall.
    EXPECT_FALSE(action->isCompleted());
}

TEST(C10GiveUp, an_ordinary_move_to_an_unreachable_point_finishes) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    auto location = std::make_shared<Location>(glm::vec3(50.0f, 0.0f, 0.0f), 0.0f);
    auto action = harness.game->newAction<MoveToLocationAction>(location, true);
    harness.pc->addAction(action);
    for (int tick = 0; tick < 60 && !action->isCompleted(); ++tick) {
        harness.pc->update(kTick);
    }
    EXPECT_TRUE(action->isCompleted());
}

// --- 4. Doors: barriers in path planning -------------------------------------

TEST(C10DoorBarriers, a_shut_doorway_blocks_planning_across_it) {
    MovementHarness harness;
    Pathfinder &pf = harness.area->pathfinder();
    const glm::vec3 from(-10.0f, 0.0f, 0.0f);
    const glm::vec3 to(10.0f, 0.0f, 0.0f);

    auto open = createPath(pf, from, to);
    ASSERT_TRUE(open);
    releasePath(pf, *open);

    setPathBarriers(pf, {PathBarrier {7, glm::vec2(0.0f, -3.0f), glm::vec2(0.0f, 3.0f)}});
    EXPECT_FALSE(createPath(pf, from, to));

    // Walking to the door itself is allowed: the barrier is at the
    // destination.
    auto toDoor = createPath(pf, from, glm::vec3(1.0f, 0.0f, 0.0f));
    EXPECT_TRUE(toDoor);
    if (toDoor) {
        releasePath(pf, *toDoor);
    }

    setPathBarriers(pf, {});
    auto reopened = createPath(pf, from, to);
    EXPECT_TRUE(reopened);
}

TEST(C10DoorBarriers, the_revision_changes_only_when_the_barrier_set_does) {
    MovementHarness harness;
    Pathfinder &pf = harness.area->pathfinder();
    uint32_t start = pf.barrierRevision;
    std::vector<PathBarrier> set {PathBarrier {7, glm::vec2(0.0f, -3.0f), glm::vec2(0.0f, 3.0f)}};
    setPathBarriers(pf, set);
    EXPECT_EQ(start + 1, pf.barrierRevision);
    setPathBarriers(pf, set);
    EXPECT_EQ(start + 1, pf.barrierRevision);
    setPathBarriers(pf, {});
    EXPECT_EQ(start + 2, pf.barrierRevision);
}

TEST(C10DoorBarriers, a_mover_replans_when_a_doorway_shuts_and_then_gives_up) {
    MovementHarness harness;
    Pathfinder &pf = harness.area->pathfinder();
    harness.pc->setPosition(glm::vec3(-10.0f, 0.0f, 0.0f));
    auto action = harness.game->newAction<MoveToPointAction>(glm::vec3(10.0f, 0.0f, 0.0f));
    harness.pc->addAction(action);
    for (int tick = 0; tick < 10; ++tick) {
        harness.pc->update(kTick);
    }
    ASSERT_TRUE(anyPathActive(pf));
    // The door ahead shuts and locks.
    setPathBarriers(pf, {PathBarrier {7, glm::vec2(0.0f, -3.0f), glm::vec2(0.0f, 3.0f)}});
    for (int tick = 0; tick < 60 && !action->isCompleted(); ++tick) {
        harness.pc->update(kTick);
    }
    // The replan finds no route; the move ends instead of walking into the
    // door.
    EXPECT_TRUE(action->isCompleted());
    EXPECT_LT(harness.pc->position().x, -1.0f);
}

// --- 5. Party following -----------------------------------------------------

std::shared_ptr<Creature> addFollower(MovementHarness &harness, const glm::vec3 &position) {
    auto follower = harness.spawn(position);
    harness.game->party().addAvailableMember(0, follower);
    EXPECT_TRUE(harness.game->party().addMember(0, follower));
    return follower;
}

TEST(C10Follow, follow_leader_walks_to_the_follow_distance_and_completes) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(12.0f, 0.0f, 0.0f));
    auto follower = addFollower(harness, glm::vec3(-3.0f, 0.0f, 0.0f));
    auto action = harness.game->newAction<FollowLeaderAction>();
    follower->addAction(action);
    for (int tick = 0; tick < 30 * 8 && !action->isCompleted(); ++tick) {
        follower->update(kTick);
    }
    EXPECT_TRUE(action->isCompleted());
    float gap = glm::distance(glm::vec2(follower->position()), glm::vec2(harness.pc->position()));
    EXPECT_LE(gap, FollowLeaderAction::kPartyFollowDistance + 0.1f);
    EXPECT_GE(gap, FollowLeaderAction::kPartyFollowDistance - 1.0f);
}

TEST(C10Follow, follow_leader_on_the_leader_itself_ends) {
    // A leader switch clears every queue, but a follow queued on the leader
    // afterwards (a heartbeat racing the switch) must not wait forever.
    MovementHarness harness;
    auto action = harness.game->newAction<FollowLeaderAction>();
    harness.pc->addAction(action);
    harness.pc->update(kTick);
    EXPECT_TRUE(action->isCompleted());
}

TEST(C10Follow, an_unreachable_follower_out_of_sight_regroups_behind_the_leader) {
    MovementHarness harness;
    // The leader cannot see anything: the ray is blocked right away.
    ON_CALL(harness.sceneGraph, testLineOfSight(_, _, _))
        .WillByDefault(Invoke([](const glm::vec3 &origin, const glm::vec3 &, scene::Collision &collision) {
            collision.user = nullptr;
            collision.intersection = origin;
            return true;
        }));
    harness.pc->setPosition(glm::vec3(10.0f, 0.0f, 0.0f));
    // Off the walkmesh, so no path can be planned from there.
    auto follower = addFollower(harness, glm::vec3(-15.0f, 10.0f, 0.0f));
    auto action = harness.game->newAction<FollowLeaderAction>();
    follower->addAction(action);
    for (int tick = 0; tick < 90 && !action->isCompleted(); ++tick) {
        follower->update(kTick);
    }
    EXPECT_TRUE(action->isCompleted());
    EXPECT_LT(glm::distance(glm::vec2(follower->position()), glm::vec2(harness.pc->position())), 3.0f);
}

TEST(C10Follow, a_visible_or_nearby_unreachable_follower_is_not_moved) {
    MovementHarness harness;
    harness.pc->setPosition(glm::vec3(10.0f, 0.0f, 0.0f));
    // The default scene lets the leader see the follower.
    auto follower = addFollower(harness, glm::vec3(-15.0f, 10.0f, 0.0f));
    auto action = harness.game->newAction<FollowLeaderAction>();
    follower->addAction(action);
    for (int tick = 0; tick < 90; ++tick) {
        follower->update(kTick);
    }
    EXPECT_EQ(glm::vec3(-15.0f, 10.0f, 0.0f), follower->position());
}

TEST(C10Follow, force_follow_persists_at_rest_and_resumes_when_the_followee_moves) {
    MovementHarness harness;
    auto followee = harness.spawn(glm::vec3(0.0f, 0.0f, 0.0f));
    harness.pc->setPosition(glm::vec3(-8.0f, 0.0f, 0.0f));
    auto action = harness.game->newAction<FollowAction>(followee, 3.0f);
    harness.pc->addAction(action);
    for (int tick = 0; tick < 30 * 8; ++tick) {
        harness.pc->update(kTick);
    }
    // Arrived and resting, but still following (nss: until ClearAllActions).
    EXPECT_FALSE(action->isCompleted());
    EXPECT_FALSE(action->isMoving());
    float gap = glm::distance(glm::vec2(harness.pc->position()), glm::vec2(followee->position()));
    EXPECT_LE(gap, 3.1f);

    followee->setPosition(glm::vec3(12.0f, 0.0f, 0.0f));
    for (int tick = 0; tick < 30 * 10; ++tick) {
        harness.pc->update(kTick);
    }
    EXPECT_FALSE(action->isCompleted());
    gap = glm::distance(glm::vec2(harness.pc->position()), glm::vec2(followee->position()));
    EXPECT_LE(gap, 3.1f);

    harness.pc->clearAllActions();
    EXPECT_TRUE(harness.pc->actions().empty() || action->isCompleted());
}

// --- 6. Friendly collision option ---------------------------------------------

TEST(C10FriendlyCollision, retail_collision_by_default) {
    MovementHarness harness;
    auto companion = addFollower(harness, glm::vec3(3.0f, 0.0f, 0.0f));
    EXPECT_FALSE(harness.area->ignoresCreatureCollision(*harness.pc, *companion));
}

TEST(C10FriendlyCollision, option_off_lets_friendly_pairs_pass_and_keeps_others_solid) {
    MovementHarness harness;
    harness.engine.options().game.friendlyCollisionOff = true;
    auto companion = addFollower(harness, glm::vec3(3.0f, 0.0f, 0.0f));
    auto coop = harness.spawn(glm::vec3(5.0f, 0.0f, 0.0f));
    coop->setCoopPartyCharacter(true);
    auto neutral = harness.spawn(glm::vec3(7.0f, 0.0f, 0.0f));

    EXPECT_TRUE(harness.area->ignoresCreatureCollision(*harness.pc, *companion));
    EXPECT_TRUE(harness.area->ignoresCreatureCollision(*harness.pc, *coop));
    EXPECT_TRUE(harness.area->ignoresCreatureCollision(*companion, *coop));
    EXPECT_FALSE(harness.area->ignoresCreatureCollision(*harness.pc, *neutral));
    EXPECT_FALSE(harness.area->ignoresCreatureCollision(*neutral, *coop));

    // Avoidance and the side-step probes skip friendlies only.
    harness.pc->setPosition(glm::vec3(1.5f, 0.2f, 0.0f));
    EXPECT_EQ(glm::vec3(0.0f), harness.pc->computeCreatureAvoidance(glm::vec3(1.0f, 0.0f, 0.0f)));
    EXPECT_TRUE(harness.area->isPointClearOfCreatures(*harness.pc, glm::vec3(3.0f, 0.0f, 0.0f)));
    EXPECT_FALSE(harness.area->isPointClearOfCreatures(*harness.pc, glm::vec3(7.0f, 0.0f, 0.0f)));
    harness.engine.options().game.friendlyCollisionOff = false;
}

TEST(C10FriendlyCollision, option_off_lets_the_leader_walk_through_a_companion) {
    for (bool off : {false, true}) {
        MovementHarness harness;
        harness.engine.options().game.friendlyCollisionOff = off;
        harness.pc->setPosition(glm::vec3(-2.0f, 0.0f, 0.0f));
        auto companion = addFollower(harness, glm::vec3(0.0f, 0.0f, 0.0f));
        auto area = harness.area;
        // One straight step into the companion.
        area->moveCreature(harness.pc, glm::vec2(1.0f, 0.0f), false, 1.0f);
        float x = harness.pc->position().x;
        if (off) {
            EXPECT_GT(x, -0.5f);
        } else {
            EXPECT_LT(x, -1.1f);
        }
        harness.engine.options().game.friendlyCollisionOff = false;
    }
}

} // namespace

// --- 7. A shut door between attacker and target --------------------------------

namespace {

// The sight line from anywhere meets door first while it is shut.
void blockSightWith(MovementHarness &harness, const std::shared_ptr<Door> &door) {
    ON_CALL(harness.sceneGraph, testLineOfSight(_, _, _))
        .WillByDefault(Invoke([door](const glm::vec3 &origin, const glm::vec3 &dest, scene::Collision &collision) {
            if (door->isOpen()) {
                return false;
            }
            collision.user = door.get();
            collision.intersection = 0.5f * (origin + dest);
            return true;
        }));
}

} // namespace

// Blows do not pass a shut door: in range, the attacker opens an unlocked
// one first (as the OnBlocked AI and a player's click do) and the target
// takes no damage while the door is shut. Before, the close-in rule let the
// attack land through it (tar_m10aa, patrol droids behind ptar_secdoor).
TEST(C10DoorBetween, an_attacker_opens_an_unlocked_door_before_it_attacks) {
    MovementHarness harness;
    auto target = harness.spawn(glm::vec3(1.5f, 0.0f, 0.0f));
    target->setFaction(Faction::Hostile1);
    target->setMaxHitPoints(40);
    target->setCurrentHitPoints(40);
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(0.75f, 0.0f, 0.0f));
    harness.area->add(door);
    blockSightWith(harness, door);
    int hp = target->currentHitPoints();

    auto action = harness.game->newAction<AttackObjectAction>(target);
    harness.pc->addAction(action);
    for (int tick = 0; tick < 30 && !door->isOpening() && !door->isOpen(); ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    EXPECT_TRUE(door->isOpening() || door->isOpen());
    EXPECT_EQ(hp, target->currentHitPoints());
}

TEST(C10DoorBetween, no_attack_lands_through_a_locked_door) {
    MovementHarness harness;
    auto target = harness.spawn(glm::vec3(1.5f, 0.0f, 0.0f));
    target->setFaction(Faction::Hostile1);
    target->setMaxHitPoints(40);
    target->setCurrentHitPoints(40);
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(0.75f, 0.0f, 0.0f));
    door->setLocked(true);
    harness.area->add(door);
    blockSightWith(harness, door);
    int hp = target->currentHitPoints();

    auto action = harness.game->newAction<AttackObjectAction>(target);
    harness.pc->addAction(action);
    for (int tick = 0; tick < 30 * 12; ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    EXPECT_FALSE(door->isOpening() || door->isOpen());
    EXPECT_EQ(hp, target->currentHitPoints());
}

namespace {

constexpr int kDoorTestPistol = 12;

std::shared_ptr<resource::TwoDA> pistolBaseItems() {
    resource::TwoDA::Builder builder;
    builder.columns({"maxattackrange", "crithitmult", "critthreat", "damageflags", "dietoroll",
                     "equipableslots", "itemclass", "numdice", "weapontype", "weaponwield",
                     "ammunitiontype", "bodyvar"});
    for (int i = 0; i <= kDoorTestPistol; ++i) {
        if (i == kDoorTestPistol) {
            builder.row({"23", "2", "2", "2", "6", "48", "w_blstrpstl", "1", "4", "4", "-1", ""});
        } else {
            builder.row({"", "", "", "", "", "", "", "", "", "", "", ""});
        }
    }
    return std::shared_ptr<resource::TwoDA>(builder.build());
}

} // namespace

// Behind a locked door the attacker does not stand in place: it walks the
// path to its target (in the game the path goes round the locked door, a path
// barrier). No blow lands while the door is on the sight line. Before, it
// stood for good (tar_m10aa: the PC 28 m from a rec-room Vulkar, 900 ticks).
TEST(C10DoorBetween, an_attacker_behind_a_locked_door_walks_toward_its_target) {
    MovementHarness harness;
    ON_CALL(harness.engine.resourceModule().twoDas(), get("baseitems"))
        .WillByDefault(Return(pistolBaseItems()));
    auto gff = resource::Gff::Builder()
                   .field(resource::Gff::Field::newCExoString("Tag", "pistol"))
                   .field(resource::Gff::Field::newInt("BaseItem", kDoorTestPistol))
                   .field(resource::Gff::Field::newWord("StackSize", 1))
                   .build();
    auto pistol = harness.game->newItem();
    pistol->deserialize(*gff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(harness.pc->equip(InventorySlots::rightWeapon, pistol));

    auto target = harness.spawn(glm::vec3(10.0f, 0.0f, 0.0f));
    target->setFaction(Faction::Hostile1);
    target->setMaxHitPoints(40);
    target->setCurrentHitPoints(40);
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(5.0f, 3.0f, 0.0f));
    door->setLocked(true);
    harness.area->add(door);
    blockSightWith(harness, door);
    float before = glm::distance(glm::vec2(harness.pc->position()), glm::vec2(target->position()));

    auto action = harness.game->newAction<AttackObjectAction>(target);
    harness.pc->addAction(action);
    for (int tick = 0; tick < 30 * 8; ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    float after = glm::distance(glm::vec2(harness.pc->position()), glm::vec2(target->position()));
    EXPECT_LT(after, before - 5.0f);
    EXPECT_FALSE(door->isOpening() || door->isOpen());
    EXPECT_EQ(40, target->currentHitPoints());
}

// A ranged attacker in range with a shut door well ahead walks to the door
// and opens it. Before, the walk to the target ended at once (in range) and
// dropped the path each frame, so the attacker never moved (tar_m05aa:
// Carth stood for 2500 ticks with the Gamorrean raid behind ptar_highdoor).
TEST(C10DoorBetween, a_ranged_attacker_walks_to_a_door_ahead_and_opens_it) {
    MovementHarness harness;
    ON_CALL(harness.engine.resourceModule().twoDas(), get("baseitems"))
        .WillByDefault(Return(pistolBaseItems()));
    auto gff = resource::Gff::Builder()
                   .field(resource::Gff::Field::newCExoString("Tag", "pistol"))
                   .field(resource::Gff::Field::newInt("BaseItem", kDoorTestPistol))
                   .field(resource::Gff::Field::newWord("StackSize", 1))
                   .build();
    auto pistol = harness.game->newItem();
    pistol->deserialize(*gff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(harness.pc->equip(InventorySlots::rightWeapon, pistol));
    ASSERT_GT(harness.pc->getAttackRange(), 10.0f);

    auto target = harness.spawn(glm::vec3(10.0f, 0.0f, 0.0f));
    target->setFaction(Faction::Hostile1);
    target->setMaxHitPoints(40);
    target->setCurrentHitPoints(40);
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(5.0f, 0.0f, 0.0f));
    harness.area->add(door);
    blockSightWith(harness, door);

    auto action = harness.game->newAction<AttackObjectAction>(target);
    harness.pc->addAction(action);
    for (int tick = 0; tick < 30 * 8 && !door->isOpening() && !door->isOpen(); ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    EXPECT_TRUE(door->isOpening() || door->isOpen());
    EXPECT_LT(glm::distance(glm::vec2(harness.pc->position()), glm::vec2(door->position())), 3.0f);
    EXPECT_EQ(40, target->currentHitPoints());
}

// An attack on a target no path reaches gives up, as a walk does, rather than
// holding the attacker for good. Before, the PC's attack on a guest locked in
// a side room of Davik's estate (tar08_davikguest03 behind ptar_lowdoor)
// never ended: 80 rounds, no move, no blow, and a companion's equip order
// queued behind such an attack never ran.
TEST(C10DoorBetween, an_attack_on_an_unreachable_target_gives_up) {
    MovementHarness harness;
    auto target = harness.spawn(glm::vec3(10.0f, 8.0f, 0.0f));
    target->setFaction(Faction::Hostile1);
    target->setMaxHitPoints(40);
    target->setCurrentHitPoints(40);

    auto action = harness.game->newAction<AttackObjectAction>(target);
    harness.pc->addAction(action);
    int tick = 0;
    for (; tick < 30 * 30 && !harness.pc->actions().empty(); ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    EXPECT_TRUE(harness.pc->actions().empty()) << "attack still queued after " << tick << " ticks";
    EXPECT_EQ(40, target->currentHitPoints());
}

// Interactions with a placeable no path reaches (a container in a room not
// yet open, as metalbox 102 is when coop_n2 sends Trask to it) give up as an
// attack does, instead of holding the queue: opening it, using it, and
// picking its lock. The lock order used to hold the creature for good.
namespace {

std::shared_ptr<Placeable> unreachableContainer(MovementHarness &harness, bool locked) {
    auto box = harness.game->newPlaceable();
    box->setPosition(glm::vec3(10.0f, 8.0f, 0.0f));
    box->setHasInventory(true);
    box->setLocked(locked);
    harness.area->add(box);
    return box;
}

int ticksUntilIdle(MovementHarness &harness) {
    int tick = 0;
    for (; tick < 30 * 30 && !harness.pc->actions().empty(); ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    return tick;
}

} // namespace

TEST(C10DoorBetween, opening_an_unreachable_container_gives_up) {
    MovementHarness harness;
    auto box = unreachableContainer(harness, false);
    harness.pc->addAction(harness.game->newAction<OpenContainerAction>(box));
    int ticks = ticksUntilIdle(harness);
    EXPECT_TRUE(harness.pc->actions().empty()) << "still queued after " << ticks << " ticks";
    EXPECT_GT(harness.pc->getDistanceTo(*box), 4.0f);
}

// A click on a container walks the leader up to it and only then opens it.
// A container's footprint is off the walkmesh, so the walk goes to the
// nearest ground beside it; before, that walk found no path and the click
// either opened the container from where the leader stood or did nothing.
TEST(C10DoorBetween, clicking_a_container_walks_to_it_before_opening) {
    MovementHarness harness;
    auto box = harness.game->newPlaceable();
    box->setPosition(glm::vec3(10.0f, 0.0f, 0.0f)); // on the walkmesh
    box->setHasInventory(true);
    harness.area->add(box);
    float openedAt = -1.0f;
    auto action = harness.game->newAction<OpenContainerAction>(box);
    action->setOnReached([&](const std::shared_ptr<Object> &) { openedAt = harness.pc->position().x; });
    harness.pc->addAction(action);
    harness.pc->update(kTick);
    EXPECT_LT(openedAt, 0.0f) << "opened on the first frame, from 10 m away";
    ticksUntilIdle(harness);
    EXPECT_GE(openedAt, 8.0f);
    EXPECT_LE(openedAt, 10.0f);
}

TEST(C10DoorBetween, clicking_a_container_off_the_walkmesh_walks_to_the_ground_beside_it) {
    MovementHarness harness;
    auto box = harness.game->newPlaceable();
    box->setPosition(glm::vec3(10.0f, 3.0f, 0.0f)); // 1 m past the corridor's edge
    box->setHasInventory(true);
    harness.area->add(box);
    bool opened = false;
    glm::vec3 openedAt(0.0f);
    auto action = harness.game->newAction<OpenContainerAction>(box);
    action->setOnReached([&](const std::shared_ptr<Object> &) {
        opened = true;
        openedAt = harness.pc->position();
    });
    harness.pc->addAction(action);
    harness.pc->update(kTick);
    EXPECT_FALSE(opened);
    ticksUntilIdle(harness);
    ASSERT_TRUE(opened);
    EXPECT_GT(openedAt.x, 7.0f);
    EXPECT_LT(glm::distance(glm::vec2(openedAt), glm::vec2(box->position())), 3.5f);
}

TEST(C10DoorBetween, using_a_placeable_off_the_walkmesh_walks_to_the_ground_beside_it) {
    MovementHarness harness;
    auto panel = harness.game->newPlaceable();
    panel->setPosition(glm::vec3(10.0f, 3.0f, 0.0f));
    harness.area->add(panel);
    auto action = harness.game->newAction<InteractObjectAction>(panel);
    harness.pc->addAction(action);
    harness.pc->update(kTick);
    EXPECT_FALSE(action->isCompleted());
    ticksUntilIdle(harness);
    EXPECT_GT(harness.pc->position().x, 7.0f);
}

TEST(C10DoorBetween, using_an_unreachable_placeable_gives_up) {
    MovementHarness harness;
    auto box = unreachableContainer(harness, false);
    harness.pc->addAction(harness.game->newAction<InteractObjectAction>(box));
    int ticks = ticksUntilIdle(harness);
    EXPECT_TRUE(harness.pc->actions().empty()) << "still queued after " << ticks << " ticks";
}

TEST(C10DoorBetween, picking_the_lock_of_an_unreachable_container_gives_up) {
    MovementHarness harness;
    auto box = unreachableContainer(harness, true);
    harness.pc->addAction(harness.game->newAction<UseSkillAction>(SkillType::Security, box));
    int ticks = ticksUntilIdle(harness);
    EXPECT_TRUE(harness.pc->actions().empty()) << "still queued after " << ticks << " ticks";
    EXPECT_TRUE(box->isLocked());
}

// The same for a ranged attacker in range with a wall in the way and no path
// to close in: the close-in walk is one walk, so its failures add up. Before,
// the walk into range ended "reached" every frame and reset them, and the PC
// stood for good 23 m from tar08_davikguest03 (locked in a side room).
TEST(C10DoorBetween, a_ranged_attack_with_no_line_of_fire_and_no_path_gives_up) {
    MovementHarness harness;
    ON_CALL(harness.engine.resourceModule().twoDas(), get("baseitems"))
        .WillByDefault(Return(pistolBaseItems()));
    auto gff = resource::Gff::Builder()
                   .field(resource::Gff::Field::newCExoString("Tag", "pistol"))
                   .field(resource::Gff::Field::newInt("BaseItem", kDoorTestPistol))
                   .field(resource::Gff::Field::newWord("StackSize", 1))
                   .build();
    auto pistol = harness.game->newItem();
    pistol->deserialize(*gff, SerializedIdentityContext::templateResource());
    ASSERT_TRUE(harness.pc->equip(InventorySlots::rightWeapon, pistol));

    auto target = harness.spawn(glm::vec3(8.0f, 8.0f, 0.0f));
    target->setFaction(Faction::Hostile1);
    target->setMaxHitPoints(40);
    target->setCurrentHitPoints(40);
    ASSERT_LT(harness.pc->getDistanceTo(*target), harness.pc->getAttackRange());
    // A wall (no door) between the two.
    ON_CALL(harness.sceneGraph, testLineOfSight(_, _, _))
        .WillByDefault(Invoke([](const glm::vec3 &origin, const glm::vec3 &dest, scene::Collision &collision) {
            collision.user = nullptr;
            collision.intersection = 0.5f * (origin + dest);
            return true;
        }));

    auto action = harness.game->newAction<AttackObjectAction>(target);
    harness.pc->addAction(action);
    int tick = 0;
    for (; tick < 30 * 30 && !harness.pc->actions().empty(); ++tick) {
        harness.pc->update(kTick);
        harness.game->combat().update(kTick);
    }
    EXPECT_TRUE(harness.pc->actions().empty()) << "attack still queued after " << tick << " ticks";
    EXPECT_EQ(40, target->currentHitPoints());
}

TEST(C10HitPhysics, knockback_damps_velocity_monotonically_and_clamps_to_zero) {
    hitphysics::KnockbackState kb;
    hitphysics::initKnockback(kb, glm::vec2(3.0f, 4.0f), 4.0f, false);
    EXPECT_TRUE(kb.remaining > 0.0f);
    EXPECT_NEAR(1.0f, glm::length(kb.direction), 1e-4f);
    EXPECT_FLOAT_EQ(hitphysics::kDefaultKnockbackInitialSpeed, kb.velocity);

    float prevVel = kb.velocity + 1.0f;
    for (int i = 0; i < 60 && kb.remaining > 0.0f; ++i) {
        const float step = hitphysics::stepKnockback(kb, kTick);
        EXPECT_GT(step, 0.0f);
        EXPECT_LE(kb.velocity, prevVel);
        EXPECT_GE(kb.velocity, hitphysics::kMinKnockbackSpeed);
        prevVel = kb.velocity;
        kb.remaining = std::max(0.0f, kb.remaining - step);
    }
    EXPECT_FLOAT_EQ(0.0f, kb.remaining);
    EXPECT_FLOAT_EQ(0.0f, hitphysics::stepKnockback(kb, kTick));
    EXPECT_FLOAT_EQ(0.0f, kb.velocity);

    // Invalid inputs leave knockback inactive.
    hitphysics::initKnockback(kb, glm::vec2(0.0f), 5.0f, false);
    EXPECT_FLOAT_EQ(0.0f, kb.remaining);
    hitphysics::initKnockback(kb, glm::vec2(1.0f, 0.0f), -2.0f, false);
    EXPECT_FLOAT_EQ(0.0f, kb.remaining);
}

TEST(C10HitPhysics, wall_slam_triggers_only_above_thresholds_and_bounds_damage) {
    hitphysics::KnockbackState kb;
    hitphysics::initKnockback(kb, glm::vec2(0.0f, 1.0f), 4.0f, false);
    EXPECT_TRUE(hitphysics::isWallSlamImpact(kb));

    // Ignored obstacles or already-slammed flags must suppress repeated wall slams.
    kb.wallSlammed = true;
    EXPECT_FALSE(hitphysics::isWallSlamImpact(kb));
    kb.wallSlammed = false;
    kb.ignoreObstacles = true;
    EXPECT_FALSE(hitphysics::isWallSlamImpact(kb));

    // Too slow or almost finished distance does not qualify.
    kb.ignoreObstacles = false;
    kb.velocity = hitphysics::kWallSlamVelocityThreshold - 0.1f;
    EXPECT_FALSE(hitphysics::isWallSlamImpact(kb));
    kb.velocity = hitphysics::kWallSlamVelocityThreshold + 1.0f;
    kb.remaining = hitphysics::kWallSlamRemainingThreshold - 0.05f;
    EXPECT_FALSE(hitphysics::isWallSlamImpact(kb));

    EXPECT_EQ(6, hitphysics::wallSlamDamage(-5.0f));
    EXPECT_EQ(6, hitphysics::wallSlamDamage(std::numeric_limits<float>::quiet_NaN()));
    EXPECT_EQ(24, hitphysics::wallSlamDamage(100.0f));
    EXPECT_GE(hitphysics::wallSlamDamage(8.0f), 6);
    EXPECT_LE(hitphysics::wallSlamDamage(8.0f), 24);
}

TEST(C10HitPhysics, recoil_spring_clamps_stacked_hits_at_22_degrees_and_recovers) {
    hitphysics::HitRecoilSpring spring;
    for (int i = 0; i < 8; ++i) {
        spring.trigger(glm::vec3(0.4f, 1.0f, 0.0f), 2.0f);
    }
    EXPECT_LE(glm::length(spring.targetAnglesRad), hitphysics::kMaxHitRecoilAngleRad + 1e-4f);

    const glm::vec2 first = spring.sample(0.04f);
    EXPECT_LE(glm::length(first), hitphysics::kMaxHitRecoilAngleRad + 1e-4f);
    EXPECT_GT(glm::length(first), 0.0f);

    glm::vec2 end(0.0f);
    for (int i = 0; i < 10; ++i) {
        end = spring.sample(0.05f);
    }
    EXPECT_FLOAT_EQ(0.0f, end.x);
    EXPECT_FLOAT_EQ(0.0f, end.y);
}

TEST(C10HitPhysics, knockback_stops_at_corridor_wall_and_deals_wall_slam_damage) {
    MovementHarness harness;
    auto target = harness.spawn(glm::vec3(0.0f, 1.5f, 0.0f));
    target->setMaxHitPoints(100);
    target->setCurrentHitPoints(100);

    const uint64_t slamsBefore = totalWallSlamCount();
    target->startKnockback(glm::vec2(0.0f, 1.0f), 4.0f, false);
    for (int i = 0; i < 20; ++i) {
        target->update(kTick);
    }
    EXPECT_GT(totalWallSlamCount(), slamsBefore);
    EXPECT_LT(target->currentHitPoints(), 100);
    EXPECT_GE(target->currentHitPoints(), 100 - 24);
    EXPECT_LE(target->position().y, 2.0f);
    EXPECT_TRUE(harness.area->walkablePointAt(target->position()));
}

namespace {

Spell makeWave2Spell(int id, int fp = 0, float range = 0.0f, bool hostile = false) {
    Spell spell;
    spell.type = static_cast<SpellType>(id);
    spell.forcePoints = fp;
    spell.range = range;
    spell.hostile = hostile;
    return spell;
}

void enableFactionReputes(MovementHarness &harness) {
    auto &reputes = static_cast<game::MockReputes &>(harness.engine.services().game.reputes);
    ON_CALL(reputes, getIsEnemy(An<const Creature &>(), An<const Creature &>()))
        .WillByDefault(Invoke([](const Creature &a, const Creature &b) {
            return a.faction() != b.faction() && a.faction() != Faction::Invalid && b.faction() != Faction::Invalid;
        }));
}

void grantTestForcePool(const std::shared_ptr<Creature> &creature, int maxFp, int currentFp = -1) {
    creature->attributes().addFeat(FeatType::ForceSensitive);
    creature->attributes().setAbilityScore(Ability::Wisdom, 10);
    creature->addBaseForcePoints(maxFp);
    creature->setCurrentForcePoints(currentFp >= 0 ? currentFp : maxFp);
}

} // namespace

TEST(C10Wave2Physics, tactical_roll_evades_on_walkmesh_enforces_cooldown_and_stops_at_closed_door) {
    MovementHarness harness;
    harness.pc->setFacing(glm::radians(-90.0f)); // +X forward (-sin(-90)=+1, cos(-90)=0)
    auto rollSpell = makeWave2Spell(tactical_abilities::kTacticalRoll);

    auto res = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, harness.pc, rollSpell);
    EXPECT_TRUE(res.ok);
    EXPECT_GT(harness.pc->position().x, 2.5f);
    EXPECT_LE(harness.pc->position().x, 4.0f);
    EXPECT_TRUE(harness.area->walkablePointAt(harness.pc->position()));
    EXPECT_GT(harness.pc->abilityCooldownRemaining(tactical_abilities::kTacticalRoll), 5.0f);

    // Cooldown gate blocks immediate recast.
    auto cdRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, harness.pc, rollSpell);
    EXPECT_FALSE(cdRes.ok);
    EXPECT_EQ("cooldown", cdRes.reason);

    // Negative check: closed door right in front blocks roll without triggering cooldown.
    harness.pc->update(7.0f);
    harness.pc->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(0.5f, 0.0f, 0.0f));
    harness.area->add(door);

    auto doorRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, harness.pc, rollSpell);
    EXPECT_FALSE(doorRes.ok);
    EXPECT_EQ("blocked_by_door", doorRes.reason);
    EXPECT_FLOAT_EQ(0.0f, harness.pc->position().x);
    EXPECT_FLOAT_EQ(0.0f, harness.pc->abilityCooldownRemaining(tactical_abilities::kTacticalRoll));
}

TEST(C10Wave2Physics, force_step_dashes_clear_and_refuses_closed_door_or_off_walkmesh) {
    MovementHarness harness;
    enableFactionReputes(harness);
    grantTestForcePool(harness.pc, 80, 80);
    harness.pc->setFacing(glm::radians(-90.0f)); // +X forward
    auto stepSpell = makeWave2Spell(tactical_abilities::kForceStep, 15, 20.0f, false);

    // Negative: off-walkmesh target refuses with zero FP/CD spent.
    auto offTarget = harness.spawn(glm::vec3(0.0f, 10.0f, 0.0f));
    auto offRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, offTarget, stepSpell);
    EXPECT_FALSE(offRes.ok);
    EXPECT_EQ("off_walkmesh", offRes.reason);
    EXPECT_EQ(80, harness.pc->currentForce());
    EXPECT_FLOAT_EQ(0.0f, harness.pc->abilityCooldownRemaining(tactical_abilities::kForceStep));

    // Negative: closed door between caster and target refuses with zero FP/CD spent.
    auto clearTarget = harness.spawn(glm::vec3(10.0f, 0.0f, 0.0f));
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(4.0f, 0.0f, 0.0f));
    harness.area->add(door);

    auto blockedRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, clearTarget, stepSpell);
    EXPECT_FALSE(blockedRes.ok);
    EXPECT_EQ("blocked_by_door", blockedRes.reason);
    EXPECT_EQ(80, harness.pc->currentForce());
    EXPECT_FLOAT_EQ(0.0f, harness.pc->position().x);

    // Opening door allows clear 7m dash.
    door->open(harness.pc.get());
    door->update(5.0f);
    auto okRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, clearTarget, stepSpell);
    EXPECT_TRUE(okRes.ok);
    EXPECT_GE(harness.pc->position().x, 6.0f);
    EXPECT_LE(harness.pc->position().x, 7.5f);
    EXPECT_EQ(65, harness.pc->currentForce());
    EXPECT_GT(harness.pc->abilityCooldownRemaining(tactical_abilities::kForceStep), 9.0f);
}

TEST(C10Wave2Physics, force_pull_pulls_non_boss_refuses_door_or_off_walkmesh_and_boss_resists) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.pc->setFaction(Faction::Player);
    grantTestForcePool(harness.pc, 80, 80);
    auto pullSpell = makeWave2Spell(tactical_abilities::kForcePull, 15, 20.0f, true);

    auto foe = harness.spawn(glm::vec3(10.0f, 0.0f, 0.0f));
    foe->setFaction(Faction::Hostile1);
    foe->setMaxHitPoints(200);
    foe->setCurrentHitPoints(200);

    auto boss = harness.spawn(glm::vec3(-10.0f, 0.0f, 0.0f));
    boss->setFaction(Faction::Hostile1);
    boss->setMaxHitPoints(1200);
    boss->setCurrentHitPoints(1200);
    EXPECT_FALSE(tactical_abilities::isBossLike(*foe));
    EXPECT_TRUE(tactical_abilities::isBossLike(*boss));

    // Negative: off-walkmesh target rejected cleanly.
    auto offFoe = harness.spawn(glm::vec3(5.0f, 10.0f, 0.0f));
    offFoe->setFaction(Faction::Hostile1);
    auto offRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, offFoe, pullSpell);
    EXPECT_FALSE(offRes.ok);
    EXPECT_EQ("off_walkmesh", offRes.reason);
    EXPECT_EQ(80, harness.pc->currentForce());

    // Negative: closed door between caster and foe refuses with zero FP spent.
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(5.0f, 0.0f, 0.0f));
    harness.area->add(door);
    auto doorRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, foe, pullSpell);
    EXPECT_FALSE(doorRes.ok);
    EXPECT_EQ("blocked_by_door", doorRes.reason);
    EXPECT_EQ(80, harness.pc->currentForce());

    // Open door: Force Pull brings non-boss into melee range along walkmesh.
    door->open(harness.pc.get());
    door->update(5.0f);
    auto okRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, foe, pullSpell);
    EXPECT_TRUE(okRes.ok);
    EXPECT_LT(foe->position().x, 3.0f);
    EXPECT_TRUE(harness.area->walkablePointAt(foe->position()));
    EXPECT_LT(foe->currentHitPoints(), 200);

    // Advance cooldown, cast on boss -> resists relocation + takes taunt.
    harness.pc->update(9.0f);
    auto bossRes = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, boss, pullSpell);
    EXPECT_TRUE(bossRes.ok);
    EXPECT_FLOAT_EQ(-10.0f, boss->position().x);
    EXPECT_EQ(harness.pc->id(), boss->activeTauntTarget());
    EXPECT_LT(boss->currentHitPoints(), 1200);
}

TEST(C10Wave2Physics, force_repulse_knocks_back_into_wall_slam) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.pc->setFaction(Faction::Player);
    harness.pc->setPosition(glm::vec3(0.0f, -1.0f, 0.0f));
    grantTestForcePool(harness.pc, 60, 60);

    auto foe = harness.spawn(glm::vec3(0.0f, 0.2f, 0.0f));
    foe->setFaction(Faction::Hostile1);
    foe->setMaxHitPoints(200);
    foe->setCurrentHitPoints(200);

    const uint64_t slamsBefore = totalWallSlamCount();
    auto repulseSpell = makeWave2Spell(tactical_abilities::kForceRepulse, 30, 0.0f, false);
    auto res = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, harness.pc, repulseSpell);
    EXPECT_TRUE(res.ok);
    EXPECT_GT(foe->knockbackRemaining(), 0.0f);
    for (int i = 0; i < 20; ++i) {
        foe->update(kTick);
    }
    EXPECT_GT(foe->position().y, 0.2f);
    EXPECT_GT(totalWallSlamCount(), slamsBefore);
    EXPECT_LE(foe->position().y, 2.0f);
    EXPECT_TRUE(harness.area->walkablePointAt(foe->position()));
}

TEST(C10Wave2Physics, sundering_strike_defense_cap_non_stacking) {
    MovementHarness harness;
    auto foe = harness.spawn(glm::vec3(2.0f, 0.0f, 0.0f));
    int baseDef = foe->getDefense();

    foe->applySunder(8.0f, 4);
    foe->applySunder(8.0f, 4);
    foe->applySunder(8.0f, 12);
    EXPECT_EQ(tactical_abilities::kMaxSunderPenalty, foe->sunderPenalty());
    EXPECT_EQ(baseDef - 4, foe->getDefense());

    foe->update(9.0f);
    EXPECT_EQ(0, foe->sunderPenalty());
    EXPECT_EQ(baseDef, foe->getDefense());
}

TEST(C10Wave2Physics, tutaminis_absorbs_energy_refunds_capped_fp_and_ignores_physical) {
    MovementHarness harness;
    harness.pc->setMaxHitPoints(300);
    harness.pc->setCurrentHitPoints(300);
    grantTestForcePool(harness.pc, 60, 20);
    harness.pc->activateTutaminis(4.0f, 30);

    // Physical slashing damage bypasses Tutaminis completely.
    harness.pc->applyEffect(std::make_shared<DamageEffect>(50, DamageType::Slashing, DamagePower::Normal), DurationType::Instant);
    EXPECT_EQ(250, harness.pc->currentHitPoints());
    EXPECT_EQ(20, harness.pc->currentForce());

    // Blaster damage absorbs 65% (65 prevented -> 35 HP lost) and restores bounded FP (budget = 30 -> 50 FP).
    harness.pc->applyEffect(std::make_shared<DamageEffect>(100, DamageType::Blaster, DamagePower::Normal), DurationType::Instant);
    EXPECT_EQ(215, harness.pc->currentHitPoints());
    EXPECT_EQ(50, harness.pc->currentForce());
}

TEST(C10Wave2Physics, dark_regenerate_cheats_lethal_damage_once_and_ignores_death_effect) {
    MovementHarness harness;
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);
    harness.pc->addBaseForcePoints(100);
    harness.pc->setCurrentForcePoints(100);
    harness.pc->setGoodEvil(20);
    auto drSpell = makeWave2Spell(tactical_abilities::kDarkRegenerate, 50, 0.0f, false);

    auto res = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, harness.pc, drSpell, true);
    ASSERT_TRUE(res.ok);
    EXPECT_TRUE(harness.pc->isDarkRegenActive());

    // First lethal hit triggers 25% HP cheat-death once.
    harness.pc->damage(500, nullptr);
    EXPECT_FALSE(harness.pc->isDead());
    EXPECT_EQ(50, harness.pc->currentHitPoints());
    EXPECT_TRUE(harness.pc->darkRegenCheatUsed());
    EXPECT_FALSE(harness.pc->isDarkRegenActive());

    // Second lethal hit kills normally.
    harness.pc->damage(500, nullptr);
    EXPECT_TRUE(harness.pc->isDead());

    // DeathEffect ignores Dark Regenerate even when fresh.
    auto victim = harness.spawn(glm::vec3(4.0f, 0.0f, 0.0f));
    victim->setMaxHitPoints(200);
    victim->setCurrentHitPoints(200);
    victim->activateDarkRegenerate(10.0f);
    victim->applyEffect(std::make_shared<DeathEffect>(false, false, false), DurationType::Instant);
    EXPECT_TRUE(victim->isDead());
}

TEST(C10Wave2Physics, force_lightsabers_caps_at_3_and_clears_on_stun_paralyze_and_death) {
    MovementHarness harness;
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);

    harness.pc->activateForceBlades(7, 12.0f);
    EXPECT_EQ(3, harness.pc->activeForceBladeCount());

    harness.pc->applyEffect(std::make_shared<StunnedEffect>(), DurationType::Temporary, 4.0f);
    harness.pc->update(kTick);
    EXPECT_EQ(0, harness.pc->activeForceBladeCount());

    harness.pc->update(5.0f);
    harness.pc->activateForceBlades(3, 12.0f);
    EXPECT_EQ(3, harness.pc->activeForceBladeCount());

    harness.pc->applyEffect(std::make_shared<ParalyzeEffect>(), DurationType::Temporary, 4.0f);
    harness.pc->update(kTick);
    EXPECT_EQ(0, harness.pc->activeForceBladeCount());

    harness.pc->update(5.0f);
    harness.pc->activateForceBlades(3, 12.0f);
    EXPECT_EQ(3, harness.pc->activeForceBladeCount());
    harness.pc->damage(500, nullptr);
    EXPECT_TRUE(harness.pc->isDead());
    EXPECT_EQ(0, harness.pc->activeForceBladeCount());
}

TEST(C10Wave2Physics, void_drain_drains_multiple_foes_heals_caster_and_transfers_fp) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.pc->setFaction(Faction::Player);
    harness.pc->setMaxHitPoints(500);
    harness.pc->setCurrentHitPoints(200);
    grantTestForcePool(harness.pc, 200, 100);

    auto foe1 = harness.spawn(glm::vec3(3.0f, 0.0f, 0.0f));
    foe1->setFaction(Faction::Hostile1);
    foe1->setMaxHitPoints(200);
    foe1->setCurrentHitPoints(200);
    grantTestForcePool(foe1, 50, 30);

    auto foe2 = harness.spawn(glm::vec3(-4.0f, 0.0f, 0.0f));
    foe2->setFaction(Faction::Hostile1);
    foe2->setMaxHitPoints(200);
    foe2->setCurrentHitPoints(200);
    grantTestForcePool(foe2, 50, 20);

    auto voidSpell = makeWave2Spell(tactical_abilities::kVoidDrain, 55, 18.0f, true);
    auto res = tactical_abilities::executeCustomAbility(*harness.game, *harness.pc, foe1, voidSpell, true);
    ASSERT_TRUE(res.ok);
    EXPECT_LT(foe1->currentHitPoints(), 200);
    EXPECT_LT(foe2->currentHitPoints(), 200);
    EXPECT_GT(harness.pc->currentHitPoints(), 200);
    EXPECT_EQ(132, harness.pc->currentForce());
    EXPECT_EQ(14, foe1->currentForce());
    EXPECT_EQ(4, foe2->currentForce());
}

TEST(C10Wave3Revive, channeled_revive_completes_restores_hp_name_and_spawn_grace) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.pc->setFaction(Faction::Player);
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);

    auto ally = harness.spawn(glm::vec3(1.5f, 0.0f, 0.0f));
    ally->setFaction(Faction::Player);
    ally->setName("Ally Aria");
    ally->setDestroyable(false, true, true);
    ally->setMaxHitPoints(200);
    ally->setCurrentHitPoints(200);
    ally->damage(250, nullptr);
    ASSERT_TRUE(ally->isDead());

    CoopReviveManager mgr;
    std::vector<ReviveEventOut> events;
    std::vector<std::pair<uint32_t, uint32_t>> completed;

    // Anti-double-revive lock: second rescuer is rejected with Busy while first rescuer channels.
    ASSERT_EQ(net::CommandReject::None, mgr.startChannel(*harness.game, *harness.pc, *ally, true, events));
    EXPECT_TRUE(mgr.isTargetBeingRevived(ally->id()));

    auto rescuer2 = harness.spawn(glm::vec3(2.2f, 0.0f, 0.0f));
    rescuer2->setFaction(Faction::Player);
    rescuer2->setMaxHitPoints(200);
    rescuer2->setCurrentHitPoints(200);
    EXPECT_EQ(net::CommandReject::Busy, mgr.startChannel(*harness.game, *rescuer2, *ally, true, events));

    // Tick 2.9s -> still channeling; tick past 3.0s -> completes cleanly.
    for (int i = 0; i < 87; ++i) {
        events.clear();
        completed.clear();
        mgr.tick(*harness.game, kTick, events, completed);
    }
    EXPECT_TRUE(completed.empty());
    EXPECT_TRUE(ally->isDead());

    for (int i = 0; i < 6 && completed.empty(); ++i) {
        events.clear();
        mgr.tick(*harness.game, kTick, events, completed);
    }
    ASSERT_EQ(1u, completed.size());
    EXPECT_FALSE(mgr.isTargetBeingRevived(ally->id()));
    EXPECT_FALSE(ally->isDead());
    EXPECT_GE(ally->currentHitPoints(), 70); // 35% of 200
    EXPECT_EQ("Ally Aria", ally->name());
    EXPECT_TRUE(ally->isReviveGraceActive());

    // 1.5s post-revive damage grace ignores damage while active, then allows damage after expiring.
    int revivedHp = ally->currentHitPoints();
    ally->damage(30, nullptr);
    EXPECT_EQ(revivedHp, ally->currentHitPoints());

    for (int i = 0; i < 50; ++i) {
        ally->update(kTick);
    }
    EXPECT_FALSE(ally->isReviveGraceActive());
    ally->damage(20, nullptr);
    EXPECT_EQ(revivedHp - 20, ally->currentHitPoints());
}

TEST(C10Wave3Revive, negative_rejects_and_interrupts_on_move_knockback_door_and_hostile) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.pc->setFaction(Faction::Player);
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);

    // 1. Negative: dead hostile / non-ally NPC is rejected.
    auto foe = harness.spawn(glm::vec3(1.2f, 0.0f, 0.0f));
    foe->setFaction(Faction::Hostile1);
    foe->setDestroyable(false, true, true);
    foe->setMaxHitPoints(100);
    foe->setCurrentHitPoints(100);
    foe->damage(150, nullptr);
    ASSERT_TRUE(foe->isDead());

    CoopReviveManager mgr;
    std::vector<ReviveEventOut> events;
    std::vector<std::pair<uint32_t, uint32_t>> completed;
    EXPECT_EQ(net::CommandReject::TargetInvalid, mgr.startChannel(*harness.game, *harness.pc, *foe, false, events));

    // 2. Negative: out of range (> 2.6m) is rejected.
    auto ally = harness.spawn(glm::vec3(4.5f, 0.0f, 0.0f));
    ally->setFaction(Faction::Player);
    ally->setDestroyable(false, true, true);
    ally->setMaxHitPoints(100);
    ally->setCurrentHitPoints(100);
    ally->damage(150, nullptr);
    ASSERT_TRUE(ally->isDead());
    EXPECT_EQ(net::CommandReject::TargetTooFar, mgr.startChannel(*harness.game, *harness.pc, *ally, true, events));

    // 3. Negative: closed door between rescuer and ally is rejected.
    ally->setPosition(glm::vec3(1.6f, 0.0f, 0.0f));
    auto door = harness.game->newDoor();
    door->setPosition(glm::vec3(0.8f, 0.0f, 0.0f));
    harness.area->add(door);
    EXPECT_EQ(net::CommandReject::TargetInvalid, mgr.startChannel(*harness.game, *harness.pc, *ally, true, events));

    // Move well clear of the door and verify movement abort (> 0.45m) emits cancel event (flags == 0).
    harness.pc->setPosition(glm::vec3(3.0f, 0.0f, 0.0f));
    ally->setPosition(glm::vec3(4.0f, 0.0f, 0.0f));
    ASSERT_EQ(net::CommandReject::None, mgr.startChannel(*harness.game, *harness.pc, *ally, true, events));
    harness.pc->setPosition(glm::vec3(2.2f, 0.0f, 0.0f));
    events.clear();
    mgr.tick(*harness.game, kTick, events, completed);
    EXPECT_FALSE(mgr.isTargetBeingRevived(ally->id()));
    ASSERT_FALSE(events.empty());
    EXPECT_EQ(0, events.back().flags);

    // 4. Knockback impulse aborts an active revive immediately.
    harness.pc->setPosition(glm::vec3(3.0f, 0.0f, 0.0f));
    events.clear();
    ASSERT_EQ(net::CommandReject::None, mgr.startChannel(*harness.game, *harness.pc, *ally, true, events));
    harness.pc->startKnockback(glm::vec2(-1.0f, 0.0f), 2.5f, false);
    events.clear();
    mgr.tick(*harness.game, kTick, events, completed);
    EXPECT_FALSE(mgr.isTargetBeingRevived(ally->id()));
    ASSERT_FALSE(events.empty());
    EXPECT_EQ(0, events.back().flags);
}

TEST(C10Wave4Mount, outdoor_speed_non_stacking_and_interior_combat_stealth_downed_rejections) {
    MovementHarness harness;
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);
    harness.area->setName("danm14aa");
    harness.area->setFlags(Area::kFlagNatural);

    ASSERT_TRUE(harness.area->allowsMounts());
    std::string reason;
    ASSERT_TRUE(harness.pc->setMounted(true, &reason));
    EXPECT_TRUE(harness.pc->isMounted());
    EXPECT_NEAR(5.40f * Creature::kMountSpeedMultiplier, harness.pc->runSpeed(), 0.01f);
    EXPECT_NEAR(1.75f * Creature::kMountSpeedMultiplier, harness.pc->walkSpeed(), 0.01f);
    EXPECT_GT(harness.pc->mountRiderZOffset(), 0.20f);
    EXPECT_LT(harness.pc->mountRiderZOffset(), 0.35f);

    // Force Speed / movement speed increase must not stack multiplicatively atop swoop speed.
    harness.pc->applyEffect(std::make_shared<MovementSpeedIncreaseEffect>(50), DurationType::Temporary, 10.0f);
    EXPECT_NEAR(5.40f * Creature::kMountSpeedMultiplier, harness.pc->runSpeed(), 0.01f);
    harness.pc->dismount();
    EXPECT_FALSE(harness.pc->isMounted());
    EXPECT_NEAR(5.40f * 1.50f, harness.pc->runSpeed(), 0.01f);
    EXPECT_FLOAT_EQ(0.0f, harness.pc->mountRiderZOffset());

    // BioWare retail ARE flag overrides: korr_m36aa outdoor canyon allows despite FlagInterior,
    // while tar_m02af indoor apartment disallows even with flags=0.
    harness.area->setName("korr_m36aa");
    harness.area->setFlags(Area::kFlagInterior);
    EXPECT_TRUE(harness.area->allowsMounts());
    EXPECT_TRUE(harness.pc->setMounted(true, &reason));
    harness.pc->dismount();

    harness.area->setName("tar_m02af");
    harness.area->setFlags(0);
    EXPECT_FALSE(harness.area->allowsMounts());
    EXPECT_FALSE(harness.pc->setMounted(true, &reason));
    EXPECT_EQ("Cannot mount indoors.", reason);

    // Generic interior rejects mount cleanly.
    harness.area->setName("end_m01aa");
    harness.area->setFlags(Area::kFlagInterior);
    EXPECT_FALSE(harness.area->allowsMounts());
    EXPECT_FALSE(harness.pc->setMounted(true, &reason));
    EXPECT_EQ("Cannot mount indoors.", reason);

    // Restore outdoor area and test combat / stealth / downed rejections.
    harness.area->setName("danm14aa");
    harness.area->setFlags(Area::kFlagNatural);

    harness.pc->activateCombat();
    EXPECT_FALSE(harness.pc->setMounted(true, &reason));
    EXPECT_EQ("Cannot mount during combat.", reason);
    harness.pc->cancelCombatNow();

    harness.pc->setReplicaStealthMode(true);
    EXPECT_FALSE(harness.pc->setMounted(true, &reason));
    EXPECT_EQ("Cannot mount while stealthed.", reason);
    harness.pc->setReplicaStealthMode(false);

    harness.pc->setReplicaDowned(true);
    EXPECT_FALSE(harness.pc->setMounted(true, &reason));
    EXPECT_EQ("Cannot mount while downed.", reason);
}

TEST(C10Wave4Mount, auto_dismounts_on_damage_combat_stealth_knockdown_and_area_retire) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.area->setName("tat_m18aa");
    harness.area->setFlags(Area::kFlagNatural);
    harness.pc->setFaction(Faction::Player);
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);

    auto attacker = harness.spawn(glm::vec3(2.0f, 0.0f, 0.0f));
    attacker->setFaction(Faction::Hostile1);
    attacker->setMaxHitPoints(100);
    attacker->setCurrentHitPoints(100);

    ASSERT_TRUE(harness.pc->setMounted(true));
    harness.pc->damage(10, attacker);
    EXPECT_FALSE(harness.pc->isMounted());

    ASSERT_TRUE(harness.pc->setMounted(true));
    harness.pc->activateCombat();
    EXPECT_FALSE(harness.pc->isMounted());
    harness.pc->cancelCombatNow();

    ASSERT_TRUE(harness.pc->setMounted(true));
    harness.pc->setStealthMode(true);
    EXPECT_FALSE(harness.pc->isMounted());
    harness.pc->setStealthMode(false);

    ASSERT_TRUE(harness.pc->setMounted(true));
    harness.pc->knockDown();
    EXPECT_FALSE(harness.pc->isMounted());
    for (int i = 0; i < 120; ++i) {
        harness.pc->update(kTick);
    }

    ASSERT_TRUE(harness.pc->setMounted(true));
    harness.pc->retireAreaRuntime(harness.area->pathfinder(), {});
    EXPECT_FALSE(harness.pc->isMounted());
}

TEST(C10Wave4Mount, replication_progress_bit_syncs_replica_mount_state_and_speed) {
    MovementHarness harness;
    harness.area->setName("danm14aa");
    harness.area->setFlags(Area::kFlagNatural);

    auto replica = harness.spawn(glm::vec3(1.5f, 0.0f, 0.0f));
    ASSERT_TRUE(harness.pc->setMounted(true));

    net::EntityState mountedState = CoopReplication::capture(*harness.pc, "");
    EXPECT_NE(0u, mountedState.progress & net::kProgressMounted);

    CoopReplication::apply(*harness.game, *replica, mountedState, net::kFieldProgress, false);
    EXPECT_TRUE(replica->isReplicaMounted());
    EXPECT_TRUE(replica->isMountedOrReplica());
    EXPECT_NEAR(5.40f * Creature::kMountSpeedMultiplier, replica->runSpeed(), 0.01f);
    EXPECT_GT(replica->mountRiderZOffset(), 0.20f);
    EXPECT_LT(replica->mountRiderZOffset(), 0.35f);

    harness.pc->dismount();
    net::EntityState dismountedState = CoopReplication::capture(*harness.pc, "");
    EXPECT_EQ(0u, dismountedState.progress & net::kProgressMounted);

    CoopReplication::apply(*harness.game, *replica, dismountedState, net::kFieldProgress, false);
    EXPECT_FALSE(replica->isReplicaMounted());
    EXPECT_FALSE(replica->isMountedOrReplica());
    EXPECT_NEAR(5.40f, replica->runSpeed(), 0.01f);
    EXPECT_FLOAT_EQ(0.0f, replica->mountRiderZOffset());
}

TEST(C10Wave4Arena, practice_actor_suppresses_xp_and_bodybag_and_tracks_combat_stats) {
    MovementHarness harness;
    enableFactionReputes(harness);
    harness.pc->setFaction(Faction::Player);
    harness.pc->setMaxHitPoints(200);
    harness.pc->setCurrentHitPoints(200);
    harness.game->party().setXP(0);

    auto foe = harness.spawn(glm::vec3(1.5f, 0.0f, 0.0f));
    foe->setFaction(Faction::Hostile1);
    foe->setChallengeRating(10.0f);
    foe->setMaxHitPoints(100);
    foe->setCurrentHitPoints(100);
    foe->setPracticeActor(true);
    EXPECT_TRUE(foe->isPracticeActor());

    foe->damage(35, harness.pc);
    EXPECT_GE(harness.pc->combatStats().damageDealt, 35);
    EXPECT_GE(foe->combatStats().damageTaken, 35);

    foe->damage(9999, harness.pc);
    EXPECT_TRUE(foe->isDead());
    EXPECT_EQ(0, harness.game->party().xp());

    for (int i = 0; i < 6; ++i) {
        foe->update(1.0f);
    }
    size_t bodyBags = 0;
    for (const auto &plc : harness.area->getObjectsByType(ObjectType::Placeable)) {
        if (plc && plc->tag() == "Body Bag") {
            ++bodyBags;
        }
    }
    EXPECT_EQ(0u, bodyBags);

    harness.pc->resetCombatStats();
    EXPECT_EQ(0, harness.pc->combatStats().damageDealt);
    EXPECT_EQ(0, harness.pc->combatStats().damageTaken);
}

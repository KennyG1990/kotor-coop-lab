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

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"

#include "reone/game/game.h"
#include "reone/scene/collision.h"
#include "reone/game/object.h"
#include "reone/game/object/area.h"
#include "reone/game/object/placeable.h"
#include "reone/system/exception/validation.h"

using namespace reone;
using namespace reone::game;
using namespace testing;

namespace {

TEST(Area, get_object_by_tag_should_partition_by_is_dead) {
    TestEngine &engine = testEngine();
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, "", engine.options(), engine.services(), console);
    NiceMock<scene::MockSceneGraph> sceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_))
        .WillByDefault(ReturnRef(sceneGraph));

    std::string tag = "foo";

    auto area = game.newArea();

    auto alive0 = game.newCreature();
    alive0->setTag(tag);

    auto dead1 = game.newCreature();
    dead1->setTag(tag);

    auto alive2 = game.newCreature();
    alive2->setTag(tag);

    auto dead3 = game.newCreature();
    dead3->setTag(tag);

    area->add(alive0);
    area->add(dead1);
    area->add(alive2);
    area->add(dead3);

    dead1->damage(1, nullptr);
    dead3->damage(1, nullptr);

    EXPECT_EQ(alive0, area->getObjectByTag(tag, 0));
    EXPECT_EQ(alive2, area->getObjectByTag(tag, 1));
    EXPECT_EQ(dead1, area->getObjectByTag(tag, 2));
    EXPECT_EQ(dead3, area->getObjectByTag(tag, 3));
}

TEST(Area, failed_room_attachment_rolls_back_area_ownership) {
    TestEngine &engine = testEngine();
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, "", engine.options(), engine.services(), console);
    NiceMock<scene::MockSceneGraph> sceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_))
        .WillByDefault(ReturnRef(sceneGraph));
    EXPECT_CALL(sceneGraph, testElevation(_, _))
        .WillOnce(Throw(ValidationException("injected room attachment failure")));

    auto area = game.newArea();
    auto item = game.newItem();
    item->setTag("attachment_failure");
    const size_t registrySize = engine.gameModule().objectRegistrySize(game);

    EXPECT_THROW(area->add(item), ValidationException);

    EXPECT_TRUE(item->isRuntimeLive());
    EXPECT_EQ(item, game.getObjectById(item->id()));
    EXPECT_EQ(registrySize, engine.gameModule().objectRegistrySize(game));
    EXPECT_TRUE(area->getObjectsByType(ObjectType::Item).empty());
    EXPECT_FALSE(area->getObjectByTag("attachment_failure", 0));
    EXPECT_EQ(nullptr, item->room());
}

// A walkable disc of the given radius around the origin, 1 m above nothing.
static void walkableDisc(scene::MockSceneGraph &sceneGraph, float radius) {
    ON_CALL(sceneGraph, testElevation(_, _))
        .WillByDefault(Invoke([radius](const glm::vec3 &position, scene::Collision &collision) {
            if (glm::length(glm::vec2(position)) > radius) {
                return false;
            }
            collision.intersection = glm::vec3(position.x, position.y, 0.0f);
            return true;
        }));
}

TEST(Area, a_created_creature_keeps_a_free_spot_and_moves_off_an_occupied_one) {
    TestEngine &engine = testEngine();
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, "", engine.options(), engine.services(), console);
    NiceMock<scene::MockSceneGraph> sceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_))
        .WillByDefault(ReturnRef(sceneGraph));
    walkableDisc(sceneGraph, 20.0f);

    auto area = game.newArea();
    auto occupant = game.newCreature();
    occupant->setPosition(glm::vec3(2.0f, 3.0f, 0.0f));
    area->add(occupant);
    auto newcomer = game.newCreature();

    // A free spot is kept exactly, height included.
    glm::vec3 free(-5.0f, 4.0f, 0.25f);
    EXPECT_EQ(free, area->findFreeCreaturePosition(*newcomer, free));

    // On top of the occupant: the nearest free spot, clear of its space.
    glm::vec3 taken(2.0f, 3.0f, 0.0f);
    glm::vec3 moved = area->findFreeCreaturePosition(*newcomer, taken);
    float apart = glm::distance(glm::vec2(moved), glm::vec2(occupant->position()));
    EXPECT_GE(apart, newcomer->creaturePersonalSpace() + occupant->creaturePersonalSpace());
    EXPECT_LE(apart, 2.0f);
    // The same spawn lands on the same spot.
    EXPECT_EQ(moved, area->findFreeCreaturePosition(*newcomer, taken));
}

TEST(Area, a_created_creature_off_the_walkmesh_is_placed_on_the_nearest_walkable_spot) {
    TestEngine &engine = testEngine();
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, "", engine.options(), engine.services(), console);
    NiceMock<scene::MockSceneGraph> sceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_))
        .WillByDefault(ReturnRef(sceneGraph));
    walkableDisc(sceneGraph, 5.2f);

    auto area = game.newArea();
    auto newcomer = game.newCreature();

    // 7 m out, inside geometry: the nearest walkable ring is toward the disc.
    glm::vec3 moved = area->findFreeCreaturePosition(*newcomer, glm::vec3(7.0f, 0.0f, 0.0f));
    EXPECT_LE(glm::length(glm::vec2(moved)), 5.2f);
    EXPECT_GE(moved.x, 4.0f);

    // With no walkable ground within reach the asked spot stays.
    walkableDisc(sceneGraph, 1.0f);
    glm::vec3 far(40.0f, 0.0f, 0.0f);
    EXPECT_EQ(far, area->findFreeCreaturePosition(*newcomer, far));
}

TEST(Area, Q0305_fog_range_vis_includes_rooms_within_sun_fog_far_and_skips_beyond) {
    graphics::AABB archRoom(glm::vec3(18.0f, -6.0f, 0.0f), glm::vec3(32.0f, 6.0f, 5.0f));
    glm::vec3 leader(0.0f, 0.0f, 1.0f); // 18 m from archRoom minimum X face

    EXPECT_TRUE(isRoomWithinFogRange(leader, archRoom, true, 25.0f));
    EXPECT_TRUE(isRoomWithinFogRange(leader, archRoom, true, 18.001f));
    EXPECT_FALSE(isRoomWithinFogRange(leader, archRoom, true, 17.5f));
    EXPECT_FALSE(isRoomWithinFogRange(leader, archRoom, false, 45.0f));
    EXPECT_FALSE(isRoomWithinFogRange(leader, graphics::AABB(), true, 45.0f));
}

class WallClipMockSceneGraph : public scene::MockSceneGraph {
public:
    MOCK_METHOD(bool, testStaticGeometrySegment, (const glm::vec3 &, const glm::vec3 &, scene::Collision &), (const override));
};

TEST(Area, vis1_snap_placeable_clears_sloped_wall_geometry_and_falls_back_on_tight_corners) {
    TestEngine &engine = testEngine();
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, "", engine.options(), engine.services(), console);
    NiceMock<WallClipMockSceneGraph> sceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_))
        .WillByDefault(ReturnRef(sceneGraph));

    // Walkable corridor floor extends to x = 4.0m, but a sloped plinth overhangs inward at x = 2.6m at z = 0.85m.
    walkableDisc(sceneGraph, 4.0f);
    ON_CALL(sceneGraph, testStaticGeometrySegment(_, _, _))
        .WillByDefault(Invoke([](const glm::vec3 &orig, const glm::vec3 &dest, scene::Collision &col) {
            constexpr float kWallPlaneX = 2.6f;
            if (orig.z >= 0.6f && dest.x >= kWallPlaneX && orig.x < kWallPlaneX && std::abs(dest.x - orig.x) > 1e-4f) {
                float t = (kWallPlaneX - orig.x) / (dest.x - orig.x);
                col.user = nullptr;
                col.intersection = glm::mix(orig, dest, t);
                return true;
            }
            return false;
        }));

    auto area = game.newArea();
    auto crate = game.newPlaceable();
    crate->setPosition(glm::vec3(1.5f, 0.0f, 0.0f));
    ASSERT_TRUE(area->snapPlaceableAgainstWall(*crate, 0.45f, 6.0f));
    // Default halfDepth = 0.55 + 0.35 = 0.90m standoff -> crate center along +X must stay <= 2.6 - 0.90 = 1.70m,
    // or snap cleanly onto another clear wall arc around the 4.0m disc without clipping x = 2.6m.
    EXPECT_LE(crate->position().x + 0.55f, 2.6f + 0.02f);

    // Negative check: surround all walls with an encroaching obstacle within effStandOff -> falls back without crashing.
    NiceMock<WallClipMockSceneGraph> tightSceneGraph;
    ON_CALL(engine.sceneModule().graphs(), get(_))
        .WillByDefault(ReturnRef(tightSceneGraph));
    walkableDisc(tightSceneGraph, 1.0f);
    ON_CALL(tightSceneGraph, testStaticGeometrySegment(_, _, _))
        .WillByDefault(Invoke([](const glm::vec3 &orig, const glm::vec3 &, scene::Collision &col) {
            col.user = nullptr;
            col.intersection = orig + glm::vec3(0.4f, 0.0f, 0.0f);
            return true;
        }));
    auto blockedArea = game.newArea();
    auto jammed = game.newPlaceable();
    jammed->setPosition(glm::vec3(0.0f, 0.0f, 0.0f));
    EXPECT_FALSE(blockedArea->snapPlaceableAgainstWall(*jammed, 0.45f, 6.0f));
}

} // namespace

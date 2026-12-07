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

#include "reone/game/effect/lightsaberthrow.h"

#include <glm/gtc/constants.hpp>
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtx/norm.hpp>

#include "reone/game/coopsession.h"
#include "reone/game/effect/damage.h"
#include "reone/game/game.h"
#include "reone/game/hitvisuals.h"
#include "reone/game/object/creature.h"
#include "reone/resource/provider/models.h"
#include "reone/scene/graph.h"
#include "reone/scene/graphs.h"
#include "reone/scene/node/model.h"
#include "reone/system/randomutil.h"

namespace reone {

namespace game {

// Applied to the thrower (the script's OBJECT_SELF), temporary, for the
// round. The engine does the damage: each target is hit once, always, for
// 1d6 per two levels of the thrower (at least 1d6), as the saber reaches it.
// While the effect lasts the thrower is held in the throw pose
// (Creature::getHeldPoseAnimation) and cannot act.

bool LightsaberThrowEffect::onApply(Object &object, const EffectInstance &instance) {
    auto *thrower = dyn_cast<Creature>(&object);
    if (!thrower || thrower->isDead()) {
        return false;
    }
    std::vector<std::shared_ptr<Object>> targets;
    for (auto *target : {&_target1, &_target2, &_target3}) {
        auto resolved = target->resolve();
        if (!resolved) {
            break; // the targets come in order; the first missing one ends the list
        }
        targets.push_back(std::move(resolved));
    }
    if (targets.empty()) {
        return false;
    }

    // The flight path: thrower, each target in turn, back to the thrower.
    std::vector<float> reached;
    glm::vec3 from = thrower->position();
    float length = 0.0f;
    for (const auto &target : targets) {
        length += glm::distance(from, target->position());
        reached.push_back(length);
        from = target->position();
    }
    length += glm::distance(from, thrower->position());

    Flight flight;
    for (size_t i = 0; i < targets.size(); ++i) {
        Hit hit;
        hit.time = length > 0.0f ? kFlightTime * reached[i] / length : 0.0f;
        hit.target = targets[i];
        flight.hits.push_back(std::move(hit));
        flight.fallbackPos.push_back(targets[i]->position());
    }
    if (auto *coop = thrower->game().coop(); coop && coop->isHost()) {
        coop->onSaberThrow(*thrower, targets);
    }
    if (thrower->sceneNode()) {
        std::string modelName = thrower->weaponModelName(InventorySlots::rightWeapon);
        if (modelName.empty()) {
            modelName = thrower->weaponModelName(InventorySlots::leftWeapon);
        }
        if (modelName.empty()) {
            modelName = "w_lghtsbr_001";
        }
        auto &services = thrower->game().services();
        if (auto saberModel = services.resource.models.get(modelName)) {
            auto &sceneGraph = services.scene.graphs.get(kSceneMain);
            auto node = sceneGraph.newModel(*saberModel, scene::ModelUsage::Equipment);
            if (node) {
                node->playAnimation("powered");
                glm::vec3 startPos = thrower->position() + glm::vec3(0.0f, 0.0f, 1.0f);
                glm::mat4 transform = glm::translate(glm::mat4(1.0f), startPos);
                transform = glm::rotate(transform, glm::half_pi<float>(), glm::vec3(1.0f, 0.0f, 0.0f));
                node->setLocalTransform(transform);
                sceneGraph.addRoot(node);
                flight.saberNode = std::move(node);
            }
        }
    }
    _flights[instance.id] = std::move(flight);
    thrower->enterHeldPose();
    return true;
}

void LightsaberThrowEffect::onRemove(Object &object, const EffectInstance &instance) {
    if (auto it = _flights.find(instance.id); it != _flights.end()) {
        if (it->second.saberNode) {
            object.game().services().scene.graphs.get(kSceneMain).removeRoot(*it->second.saberNode);
        }
        _flights.erase(it);
    }
    if (auto *thrower = dyn_cast<Creature>(&object)) {
        thrower->leaveHeldPose();
    }
}

bool LightsaberThrowEffect::onUpdate(Object &object, const EffectInstance &instance, float dt) {
    auto it = _flights.find(instance.id);
    auto *thrower = dyn_cast<Creature>(&object);
    if (it == _flights.end() || !thrower) {
        return true;
    }
    Flight &flight = it->second;
    flight.elapsed += dt;
    if (flight.saberNode && !flight.hits.empty()) {
        glm::vec3 origin = thrower->position() + glm::vec3(0.0f, 0.0f, 1.0f);
        float prevTime = 0.0f;
        glm::vec3 prevPos = origin;
        glm::vec3 saberPos = origin;
        bool placed = false;
        for (size_t i = 0; i < flight.hits.size(); ++i) {
            auto resolved = flight.hits[i].target.resolve();
            glm::vec3 curPos = (resolved ? resolved->position() : flight.fallbackPos[i]) + glm::vec3(0.0f, 0.0f, 1.0f);
            float hitTime = flight.hits[i].time;
            if (!placed && flight.elapsed <= hitTime) {
                float span = std::max(0.001f, hitTime - prevTime);
                float u = std::clamp((flight.elapsed - prevTime) / span, 0.0f, 1.0f);
                saberPos = glm::mix(prevPos, curPos, u);
                placed = true;
            }
            prevTime = hitTime;
            prevPos = curPos;
        }
        if (!placed) {
            float span = std::max(0.001f, kFlightTime - prevTime);
            float u = std::clamp((flight.elapsed - prevTime) / span, 0.0f, 1.0f);
            saberPos = glm::mix(prevPos, origin, u);
        }
        glm::mat4 transform = glm::translate(glm::mat4(1.0f), saberPos);
        transform = glm::rotate(transform, flight.elapsed * 18.0f, glm::vec3(0.0f, 0.0f, 1.0f));
        transform = glm::rotate(transform, glm::half_pi<float>(), glm::vec3(1.0f, 0.0f, 0.0f));
        flight.saberNode->setLocalTransform(transform);
    }
    while (flight.next < flight.hits.size() && flight.hits[flight.next].time <= flight.elapsed) {
        auto target = flight.hits[flight.next].target.resolve();
        ++flight.next;
        if (!target || target->isDead() || thrower->isDead()) {
            continue;
        }
        if (thrower->sceneNode()) {
            hitvisuals::presentAt(object.game(), object.game().services(),
                                  hitvisuals::kSparksMelee,
                                  target->position() + glm::vec3(0.0f, 0.0f, 1.0f),
                                  0.0f);
        }
        int dice = std::max(1, thrower->attributes().getAggregateLevel() / 2);
        int amount = 0;
        for (int i = 0; i < dice; ++i) {
            amount += randomInt(1, 6);
        }
        auto damage = std::make_shared<DamageEffect>(amount, DamageType::Blaster, DamagePower::Normal);
        damage->setSaveFacingCreator(object.game().getObjectById(object.id()));
        target->applyEffect(damage, DurationType::Instant);
    }
    return true;
}

} // namespace game

} // namespace reone

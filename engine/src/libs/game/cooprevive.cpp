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

#include "reone/game/cooprevive.h"

#include <algorithm>
#include <cmath>

#include "reone/game/di/services.h"
#include "reone/game/floatingtext.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/door.h"
#include "reone/game/object/module.h"
#include "reone/game/reputes.h"
#include "reone/graphics/context.h"
#include "reone/scene/graphs.h"

namespace reone {

namespace game {

namespace {

float pointToSegmentDistXY(const glm::vec2 &p, const glm::vec2 &a, const glm::vec2 &b) {
    glm::vec2 ab = b - a;
    float len2 = glm::dot(ab, ab);
    if (len2 <= 1e-6f) {
        return glm::distance(p, a);
    }
    float t = std::clamp(glm::dot(p - a, ab) / len2, 0.0f, 1.0f);
    return glm::distance(p, a + ab * t);
}

bool closedDoorBlocksSegment(Area &area, const glm::vec3 &a, const glm::vec3 &b, float clearance = 0.85f) {
    glm::vec2 a2(a.x, a.y);
    glm::vec2 b2(b.x, b.y);
    for (const auto &obj : area.getObjectsByType(ObjectType::Door)) {
        auto door = std::static_pointer_cast<Door>(obj);
        if (!door || door->isOpen() || !door->isRuntimeLive()) {
            continue;
        }
        glm::vec2 d2(door->position().x, door->position().y);
        if (pointToSegmentDistXY(d2, a2, b2) <= clearance) {
            return true;
        }
    }
    return false;
}

} // namespace

net::CommandReject CoopReviveManager::startChannel(
    Game &game,
    Creature &rescuer,
    Creature &target,
    bool targetIsCoopAlly,
    std::vector<ReviveEventOut> &eventsOut) {
    if (!rescuer.isRuntimeLive() || rescuer.isDead() || rescuer.isDebilitated() || rescuer.knockbackRemaining() > 0.0f) {
        return net::CommandReject::ActorUnavailable;
    }
    if (!target.isRuntimeLive() || !target.isDead() || !targetIsCoopAlly || target.id() == rescuer.id()) {
        return net::CommandReject::TargetInvalid;
    }
    const auto &reputes = game.services().game.reputes;
    if (reputes.getIsEnemy(rescuer, target) || reputes.phasesConflict(rescuer.id(), target.id())) {
        return net::CommandReject::TargetInvalid;
    }
    float dist = glm::distance(glm::vec2(rescuer.position().x, rescuer.position().y),
                               glm::vec2(target.position().x, target.position().y));
    if (dist > kMaxDistance || std::abs(rescuer.position().z - target.position().z) > 2.2f) {
        return net::CommandReject::TargetTooFar;
    }
    auto area = game.module() ? game.module()->area() : nullptr;
    if (!area || closedDoorBlocksSegment(*area, rescuer.position(), target.position())) {
        return net::CommandReject::TargetInvalid;
    }

    for (const auto &ch : _channels) {
        if (ch.targetId == target.id()) {
            if (ch.rescuerId == rescuer.id()) {
                return net::CommandReject::None;
            }
            return net::CommandReject::Busy;
        }
    }

    cancelByRescuer(rescuer.id(), eventsOut);

    rescuer.dismount();
    rescuer.clearAllActions();
    rescuer.face(target);

    ReviveChannelState state;
    state.rescuerId = rescuer.id();
    state.targetId = target.id();
    state.rescuerStartPos = rescuer.position();
    state.elapsed = 0.0f;
    state.duration = kChannelDurationSec;
    state.lastBroadcast = 0.0f;
    _channels.push_back(state);

    eventsOut.push_back(ReviveEventOut {rescuer.id(), target.id(), 1, 0.0f});
    return net::CommandReject::None;
}

bool CoopReviveManager::cancelByRescuer(uint32_t rescuerId, std::vector<ReviveEventOut> &eventsOut) {
    bool removed = false;
    for (auto it = _channels.begin(); it != _channels.end();) {
        if (it->rescuerId == rescuerId) {
            eventsOut.push_back(ReviveEventOut {it->rescuerId, it->targetId, 0, 0.0f});
            it = _channels.erase(it);
            removed = true;
        } else {
            ++it;
        }
    }
    return removed;
}

bool CoopReviveManager::cancelForTarget(uint32_t targetId, std::vector<ReviveEventOut> &eventsOut) {
    bool removed = false;
    for (auto it = _channels.begin(); it != _channels.end();) {
        if (it->targetId == targetId) {
            eventsOut.push_back(ReviveEventOut {it->rescuerId, it->targetId, 0, 0.0f});
            it = _channels.erase(it);
            removed = true;
        } else {
            ++it;
        }
    }
    return removed;
}

void CoopReviveManager::clear() {
    _channels.clear();
}

bool CoopReviveManager::isTargetBeingRevived(uint32_t targetId) const {
    return std::any_of(_channels.begin(), _channels.end(), [targetId](const ReviveChannelState &c) {
        return c.targetId == targetId;
    });
}

bool CoopReviveManager::isRescuerChanneling(uint32_t rescuerId) const {
    return std::any_of(_channels.begin(), _channels.end(), [rescuerId](const ReviveChannelState &c) {
        return c.rescuerId == rescuerId;
    });
}

std::optional<ReviveChannelState> CoopReviveManager::channelForTarget(uint32_t targetId) const {
    for (const auto &c : _channels) {
        if (c.targetId == targetId) {
            return c;
        }
    }
    return std::nullopt;
}

void CoopReviveManager::tick(
    Game &game,
    float dt,
    std::vector<ReviveEventOut> &eventsOut,
    std::vector<std::pair<uint32_t, uint32_t>> &completedOut) {
    if (_channels.empty()) {
        return;
    }
    float step = std::max(0.0f, dt);
    auto area = game.module() ? game.module()->area() : nullptr;

    std::vector<ReviveChannelState> remaining;
    remaining.reserve(_channels.size());

    std::vector<ReviveChannelState> snapshot = std::move(_channels);
    _channels.clear();

    for (auto ch : snapshot) {
        auto rescuer = game.getObjectById<Creature>(ch.rescuerId);
        auto target = game.getObjectById<Creature>(ch.targetId);
        if (!area || !rescuer || !target || !rescuer->isRuntimeLive() || !target->isRuntimeLive() ||
            rescuer->isDead() || rescuer->isDebilitated() || rescuer->knockbackRemaining() > 0.0f ||
            !target->isDead()) {
            eventsOut.push_back(ReviveEventOut {ch.rescuerId, ch.targetId, 0, 0.0f});
            continue;
        }
        float moved = glm::distance(glm::vec2(rescuer->position().x, rescuer->position().y),
                                    glm::vec2(ch.rescuerStartPos.x, ch.rescuerStartPos.y));
        float dist = glm::distance(glm::vec2(rescuer->position().x, rescuer->position().y),
                                   glm::vec2(target->position().x, target->position().y));
        if (moved > kMoveCancelDist || dist > kMaxDistance + 0.35f ||
            closedDoorBlocksSegment(*area, rescuer->position(), target->position())) {
            eventsOut.push_back(ReviveEventOut {ch.rescuerId, ch.targetId, 0, 0.0f});
            continue;
        }

        ch.elapsed += step;
        float progress = std::clamp(ch.elapsed / std::max(0.1f, ch.duration), 0.0f, 1.0f);
        if (ch.elapsed >= ch.duration) {
            target->setRaiseable(true);
            bool raised = target->resurrect(kRestoreHpPct);
            if (!raised && target->isDead()) {
                int reviveHp = std::max(1, static_cast<int>((static_cast<int64_t>(target->maxHitPoints()) * kRestoreHpPct) / 100));
                target->setCurrentHitPoints(reviveHp);
            }
            if (!target->isDead()) {
                target->activateReviveGrace(kSpawnGraceSec);
                target->deactivateCombat(0.0f);
                if (!graphics::isNoGpuMode()) {
                    game.services().scene.graphs.get(kSceneMain).addTransientPointLight(
                        target->position() + glm::vec3(0.0f, 0.0f, 1.0f),
                        glm::vec3(0.35f, 1.00f, 0.65f), 4.0f, 1.6f, 0.45f);
                }
                game.floatingText().addMessage(*target, "REVIVED!");
                completedOut.emplace_back(ch.rescuerId, ch.targetId);
                eventsOut.push_back(ReviveEventOut {ch.rescuerId, ch.targetId, 2, 1.0f});
            } else {
                eventsOut.push_back(ReviveEventOut {ch.rescuerId, ch.targetId, 0, 0.0f});
            }
            continue;
        }

        if (ch.elapsed - ch.lastBroadcast >= kProgressBroadcastIntervalSec) {
            ch.lastBroadcast = ch.elapsed;
            eventsOut.push_back(ReviveEventOut {ch.rescuerId, ch.targetId, 1, progress});
        }
        remaining.push_back(ch);
    }

    _channels = std::move(remaining);
}

} // namespace game

} // namespace reone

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

#pragma once

#include <cstdint>
#include <optional>
#include <utility>
#include <vector>

#include <glm/vec3.hpp>

#include "reone/net/protocol.h"

namespace reone {

namespace game {

class Creature;
class Game;

struct ReviveChannelState {
    uint32_t rescuerId {0};
    uint32_t targetId {0};
    glm::vec3 rescuerStartPos {0.0f};
    float elapsed {0.0f};
    float duration {3.0f};
    float lastBroadcast {0.0f};
};

struct ReviveEventOut {
    uint32_t rescuerId {0};
    uint32_t targetId {0};
    uint8_t flags {0}; // 0 cancel, 1 active/progress, 2 completed
    float progress {0.0f};
};

/**
 * Host-authoritative channeled hold-use (`E`) revive manager (`REVIVE-1`).
 * Tracks up to one active rescuer per downed co-op ally (`kProgressDowned`),
 * cancels cleanly on movement, knockback, incapacitation, or door/range loss,
 * and completes at 3.0s by restoring 35% HP + 1.5s spawn grace.
 */
class CoopReviveManager {
public:
    static constexpr float kChannelDurationSec = 3.0f;
    static constexpr float kMaxDistance = 2.6f;
    static constexpr float kMoveCancelDist = 0.45f;
    static constexpr int kRestoreHpPct = 35;
    static constexpr float kSpawnGraceSec = 1.5f;
    static constexpr float kProgressBroadcastIntervalSec = 0.10f;

    net::CommandReject startChannel(
        Game &game,
        Creature &rescuer,
        Creature &target,
        bool targetIsCoopAlly,
        std::vector<ReviveEventOut> &eventsOut);

    bool cancelByRescuer(uint32_t rescuerId, std::vector<ReviveEventOut> &eventsOut);
    bool cancelForTarget(uint32_t targetId, std::vector<ReviveEventOut> &eventsOut);
    void clear();

    bool isTargetBeingRevived(uint32_t targetId) const;
    bool isRescuerChanneling(uint32_t rescuerId) const;
    std::optional<ReviveChannelState> channelForTarget(uint32_t targetId) const;
    const std::vector<ReviveChannelState> &activeChannels() const { return _channels; }

    void tick(
        Game &game,
        float dt,
        std::vector<ReviveEventOut> &eventsOut,
        std::vector<std::pair<uint32_t, uint32_t>> &completedOut);

private:
    std::vector<ReviveChannelState> _channels;
};

} // namespace game

} // namespace reone

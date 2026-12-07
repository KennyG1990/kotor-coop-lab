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

#include "types.h"

#include <chrono>
#include <map>
#include <set>
#include <utility>

namespace reone {

namespace resource {

class ITwoDAs;
class Gff;
class TwoDA;

}

namespace game {

class Creature;

enum class PvpOrder : uint8_t {
    None = 0,
    Jedi = 1,
    Sith = 2,
    HiddenBeks = 3,
    BlackVulkars = 4,
    TheExchange = 5,
    HuntersLodge = 6,
    CzerkaCorp = 7,
    SandPeople = 8,
    WookieeResistance = 9,
    GenoHaradan = 10,
    RepublicFleet = 11,
    Mandalorians = 12,
};

class IReputes {
public:
    struct FactionDefinition {
        std::string name;
        uint32_t parentId {std::numeric_limits<uint32_t>::max()};
        bool global {true};
    };

    struct State {
        std::vector<FactionDefinition> factions;
        std::vector<std::string> labels;
        std::vector<std::vector<int>> values;
    };

    /** The friendliest reputation a faction can have toward another. */
    static constexpr int kMaxReputation = 100;

    virtual ~IReputes() = default;

    virtual State baseState() const = 0;
    virtual State state() const = 0;
    virtual std::optional<State> parse(const resource::Gff &gff) const = 0;
    virtual void replace(State state) = 0;

    // Reputation is directed: it is the source faction's disposition toward the
    // target faction, and the reverse relationship is independent of it.
    virtual int getReputation(Faction sourceFaction, Faction targetFaction) const = 0;
    virtual void adjustReputation(Faction sourceFaction, Faction targetFaction, int adjustment) = 0;

    virtual bool getIsEnemy(const Creature &source, const Creature &target) const = 0;
    virtual bool getIsEnemy(Faction sourceFaction, Faction targetFaction) const = 0;
    virtual bool getIsFriend(const Creature &source, const Creature &target) const = 0;
    virtual bool getIsNeutral(const Creature &source, const Creature &target) const = 0;

    /** Co-op duels: two creatures who are enemies to each other alone, whatever their factions. Nothing sets one
     *  but the coopduel console command; none exist otherwise, and none are saved. */
    virtual void setDuel(uint32_t first, uint32_t second, bool on) {}
    virtual bool inDuel(uint32_t first, uint32_t second) const { return false; }
    virtual void clearDuels() {}

    /** Sandbox PvP & custom party overlay for Free Mode guests. */
    virtual void setPvpGuest(uint32_t creatureId, bool on) {}
    virtual bool isPvpGuest(uint32_t creatureId) const { return false; }
    virtual void setCustomParty(uint32_t creatureId, uint32_t partyId) {}
    virtual uint32_t customPartyOf(uint32_t creatureId) const { return 0; }
    virtual bool sameCustomParty(uint32_t first, uint32_t second) const { return false; }
    virtual void clearAllCustomParties() {}
    virtual void setSanctuaryProtected(uint32_t creatureId, bool on) {}
    virtual bool isSanctuaryProtected(uint32_t creatureId) const { return false; }
    virtual void setFfaPvp(uint32_t creatureId, bool on) {}
    virtual bool isFfaPvp(uint32_t creatureId) const { return false; }
    virtual void setPvpOrder(uint32_t creatureId, PvpOrder order) {}
    virtual PvpOrder pvpOrderOf(uint32_t creatureId) const { return PvpOrder::None; }
    virtual void setOrderRival(PvpOrder first, PvpOrder second, bool rival) {}
    virtual bool areOrdersRival(PvpOrder first, PvpOrder second) const { return false; }
    virtual void clearOrderRivals() {}
    virtual void setBeaconContestant(uint32_t creatureId, bool on) {}
    virtual bool isBeaconContestant(uint32_t creatureId) const { return false; }
    virtual void setPvpGraceSeconds(uint32_t creatureId, double seconds) {}
    virtual bool isPvpGraceProtected(uint32_t creatureId) const { return false; }
    virtual void clearPvpGrace(uint32_t creatureId) {}
    virtual void setGarrisonOrder(uint32_t npcId, PvpOrder order) {}
    virtual PvpOrder garrisonOrderOf(uint32_t npcId) const { return PvpOrder::None; }
    virtual bool isGarrisonFriendly(const Creature &source, const Creature &target) const { return false; }
    virtual void setAlignPvp(uint32_t creatureId, bool on) {}
    virtual bool isAlignPvp(uint32_t creatureId) const { return false; }
    virtual bool canPvpEngage(const Creature &source, const Creature &target, bool allowBreakSourceGrace = false) const { return false; }
    virtual void triggerPartyPvp(uint32_t attackerId, uint32_t targetId) {}
    virtual bool inPvpHostile(uint32_t first, uint32_t second) const { return false; }
    virtual void clearPvpHostilityFor(uint32_t creatureId) {}
    virtual void clearAllPvpHostility() {}
    /** Instance phasing overlay (e.g. instanced Ebon Hawk ships): 0 = global/shared. */
    virtual void setPhase(uint32_t creatureId, uint32_t phaseId) {}
    virtual uint32_t phaseOf(uint32_t creatureId) const { return 0; }
    virtual bool phasesConflict(uint32_t first, uint32_t second) const { return false; }
    virtual void clearAllPhases() {}
};

class Reputes : public IReputes, boost::noncopyable {
public:
    Reputes(resource::ITwoDAs &twoDas) :
        _twoDas(twoDas) {
        seedDefaultRivalOrders();
    }

    void init();

    State baseState() const override;
    State state() const override;
    std::optional<State> parse(const resource::Gff &gff) const override;
    void replace(State state) override;

    const std::vector<FactionDefinition> &factions() const { return _factions; }

    int getReputation(Faction sourceFaction, Faction targetFaction) const override;
    void adjustReputation(Faction sourceFaction, Faction targetFaction, int adjustment) override;

    bool getIsEnemy(const Creature &source, const Creature &target) const override;
    bool getIsEnemy(Faction sourceFaction, Faction targetFaction) const override;
    bool getIsFriend(const Creature &source, const Creature &target) const override;
    bool getIsNeutral(const Creature &source, const Creature &target) const override;

    void setDuel(uint32_t first, uint32_t second, bool on) override;
    bool inDuel(uint32_t first, uint32_t second) const override;
    void clearDuels() override { _duels.clear(); }

    void setPvpGuest(uint32_t creatureId, bool on) override;
    bool isPvpGuest(uint32_t creatureId) const override;
    void setCustomParty(uint32_t creatureId, uint32_t partyId) override;
    uint32_t customPartyOf(uint32_t creatureId) const override;
    bool sameCustomParty(uint32_t first, uint32_t second) const override;
    void clearAllCustomParties() override;
    void setSanctuaryProtected(uint32_t creatureId, bool on) override;
    bool isSanctuaryProtected(uint32_t creatureId) const override;
    void setFfaPvp(uint32_t creatureId, bool on) override;
    bool isFfaPvp(uint32_t creatureId) const override;
    void setPvpOrder(uint32_t creatureId, PvpOrder order) override;
    PvpOrder pvpOrderOf(uint32_t creatureId) const override;
    void setOrderRival(PvpOrder first, PvpOrder second, bool rival) override;
    bool areOrdersRival(PvpOrder first, PvpOrder second) const override;
    void clearOrderRivals() override { _rivalOrders.clear(); }
    void setBeaconContestant(uint32_t creatureId, bool on) override;
    bool isBeaconContestant(uint32_t creatureId) const override;
    void setPvpGraceSeconds(uint32_t creatureId, double seconds) override;
    bool isPvpGraceProtected(uint32_t creatureId) const override;
    void clearPvpGrace(uint32_t creatureId) override;
    void setGarrisonOrder(uint32_t npcId, PvpOrder order) override;
    PvpOrder garrisonOrderOf(uint32_t npcId) const override;
    bool isGarrisonFriendly(const Creature &source, const Creature &target) const override;
    void setAlignPvp(uint32_t creatureId, bool on) override;
    bool isAlignPvp(uint32_t creatureId) const override;
    bool canPvpEngage(const Creature &source, const Creature &target, bool allowBreakSourceGrace = false) const override;
    void triggerPartyPvp(uint32_t attackerId, uint32_t targetId) override;
    bool inPvpHostile(uint32_t first, uint32_t second) const override;
    void clearPvpHostilityFor(uint32_t creatureId) override;
    void clearAllPvpHostility() override { _pvpHostilePairs.clear(); }
    void setPhase(uint32_t creatureId, uint32_t phaseId) override;
    uint32_t phaseOf(uint32_t creatureId) const override;
    bool phasesConflict(uint32_t first, uint32_t second) const override;
    void clearAllPhases() override { _instancePhase.clear(); }

private:
    resource::ITwoDAs &_twoDas;
    std::vector<FactionDefinition> _factions;
    std::vector<std::string> _factionLabels;
    std::vector<std::vector<int>> _factionValues;
    std::set<std::pair<uint32_t, uint32_t>> _duels; // smaller id first
    std::set<uint32_t> _pvpGuests;
    std::map<uint32_t, uint32_t> _customParty;
    std::set<uint32_t> _sanctuaryProtected;
    std::set<uint32_t> _ffaPvpFlagged;
    std::map<uint32_t, PvpOrder> _pvpOrder;
    std::set<std::pair<PvpOrder, PvpOrder>> _rivalOrders;
    std::set<uint32_t> _beaconContestants;
    std::map<uint32_t, std::chrono::steady_clock::time_point> _pvpGraceUntil;
    std::map<uint32_t, PvpOrder> _garrisonOrder;
    std::set<uint32_t> _alignPvpFlagged;
    std::set<std::pair<uint32_t, uint32_t>> _pvpHostilePairs; // smaller id first
    std::map<uint32_t, uint32_t> _instancePhase; // creature id -> instance phase (0 = shared)

    void seedDefaultRivalOrders();

    void loadBase(
        const resource::TwoDA &repute,
        size_t factionCount,
        std::vector<std::vector<int>> &values) const;
};

} // namespace game

} // namespace reone

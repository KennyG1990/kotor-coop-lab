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

#include "reone/game/reputes.h"

#include <algorithm>
#include <cmath>

#include "reone/resource/2da.h"
#include "reone/resource/gff.h"
#include "reone/resource/provider/2das.h"

#include "reone/game/object/creature.h"

using namespace reone::resource;

namespace reone {

namespace game {

static constexpr int kDefaultRepute = 50;
static constexpr int kMinRepute = 0;
static constexpr int kMaxRepute = IReputes::kMaxReputation;

void Reputes::init() {
    replace(baseState());
}

IReputes::State Reputes::baseState() const {
    std::shared_ptr<TwoDA> repute(_twoDas.get("repute"));
    if (!repute) {
        return State();
    }

    std::vector<FactionDefinition> factions;
    std::vector<std::string> labels;
    factions.reserve(repute->getRowCount());
    labels.reserve(repute->getRowCount());
    for (int row = 0; row < repute->getRowCount(); ++row) {
        std::string label = boost::to_lower_copy(repute->getString(row, "label"));
        factions.push_back({label});
        labels.push_back(std::move(label));
    }

    std::vector<std::vector<int>> values;
    loadBase(*repute, factions.size(), values);

    return {std::move(factions), std::move(labels), std::move(values)};
}

IReputes::State Reputes::state() const {
    return {_factions, _factionLabels, _factionValues};
}

std::optional<IReputes::State> Reputes::parse(const resource::Gff &gff) const {
    std::shared_ptr<TwoDA> repute(_twoDas.get("repute"));
    if (!repute) {
        return std::nullopt;
    }

    auto hasList = [&gff](std::string_view label) {
        return std::any_of(gff.fields().begin(), gff.fields().end(), [label](const Gff::Field &field) {
            return field.type == Gff::FieldType::List && boost::iequals(field.label, label);
        });
    };
    if (!hasList("FactionList") || !hasList("RepList")) {
        return std::nullopt;
    }
    const auto factionList = gff.getList("FactionList");
    const auto repList = gff.getList("RepList");
    if (factionList.empty()) {
        return std::nullopt;
    }

    std::vector<FactionDefinition> factions;
    std::vector<std::string> labels;
    factions.reserve(std::max<size_t>(factionList.size(), repute->getRowCount()));
    labels.reserve(std::max<size_t>(factionList.size(), repute->getRowCount()));

    for (const auto &saved : factionList) {
        std::string name;
        uint32_t parentId = 0;
        if (!saved->readString(name, "FactionName") ||
            !saved->readDword(parentId, "FactionParentID")) {
            return std::nullopt;
        }
        uint16_t global = 1;
        saved->readWord(global, "FactionGlobal");
        factions.push_back({name, parentId, global != 0});
        labels.push_back(boost::to_lower_copy(name));
    }

    // Odyssey preserves saved faction IDs by list order, then appends only the
    // base-table rows beyond the saved list's length.
    for (int row = static_cast<int>(factions.size()); row < repute->getRowCount(); ++row) {
        std::string label = boost::to_lower_copy(repute->getString(row, "label"));
        factions.push_back({label});
        labels.push_back(std::move(label));
    }

    std::vector<std::vector<int>> values;
    loadBase(*repute, factions.size(), values);

    for (const auto &saved : repList) {
        uint32_t factionId1 = 0;
        uint32_t factionId2 = 0;
        uint32_t reputation = 0;
        if (!saved->readDword(factionId1, "FactionID1") ||
            !saved->readDword(factionId2, "FactionID2") ||
            !saved->readDword(reputation, "FactionRep")) {
            return std::nullopt;
        }

        // FAC stores the target as ID1 and the NPC source as ID2. Player (0)
        // is not an NPC source; invalid pairs are ignored by the retail setter.
        if (factionId1 >= values.size() || factionId2 == 0 || factionId2 >= values.size()) {
            continue;
        }
        values[factionId2][factionId1] = std::clamp(
            static_cast<int64_t>(reputation),
            static_cast<int64_t>(kMinRepute),
            static_cast<int64_t>(kMaxRepute));
    }

    return State {std::move(factions), std::move(labels), std::move(values)};
}

// Saved state is replaced only after the complete FAC validates.
void Reputes::replace(State state) {
    _factions = std::move(state.factions);
    _factionLabels = std::move(state.labels);
    _factionValues = std::move(state.values);
    _duels.clear(); // a loaded game has other objects under those ids
    _pvpGuests.clear();
    _customParty.clear();
    _sanctuaryProtected.clear();
    _ffaPvpFlagged.clear();
    _pvpOrder.clear();
    _alignPvpFlagged.clear();
    _pvpHostilePairs.clear();
    _instancePhase.clear();
}

void Reputes::loadBase(
    const TwoDA &repute,
    size_t factionCount,
    std::vector<std::vector<int>> &values) const {

    values.assign(factionCount, std::vector<int>(factionCount, kMaxRepute));
    size_t baseCount = std::min(factionCount, static_cast<size_t>(repute.getRowCount()));
    std::vector<std::string> baseLabels;
    baseLabels.reserve(baseCount);
    for (size_t index = 0; index < baseCount; ++index) {
        baseLabels.push_back(boost::to_lower_copy(repute.getString(static_cast<int>(index), "label")));
    }

    // Preserve Reone's established source-row/target-column runtime contract
    // for authored base relationships. Cells outside the base table retain the
    // retail faction-manager initialization value of 100.
    for (size_t row = 0; row < baseCount; ++row) {
        for (size_t column = 0; column < baseCount; ++column) {
            const std::string &label = baseLabels[column];
            if (label == "player") {
                // repute.2da has a Player row but no Player column. Retail
                // treats a faction's view of the player as the player's view
                // of that faction (retail K1 repute.fac is symmetric here).
                values[row][column] = row == column
                                          ? kMaxRepute
                                          : repute.getInt(static_cast<int>(column), baseLabels[row], kDefaultRepute);
            } else if (label == "glb_xor") {
                values[row][column] = kDefaultRepute;
            } else {
                values[row][column] = repute.getInt(
                    static_cast<int>(row), label, kDefaultRepute);
            }
        }
    }
}

int Reputes::getReputation(Faction sourceFaction, Faction targetFaction) const {
    int source = static_cast<int>(sourceFaction);
    int target = static_cast<int>(targetFaction);

    if (source < 0 || source >= static_cast<int>(_factionValues.size()) ||
        target < 0 || target >= static_cast<int>(_factionValues[source].size()))
        return kDefaultRepute;

    return _factionValues[source][target];
}

void Reputes::adjustReputation(Faction sourceFaction, Faction targetFaction, int adjustment) {
    int source = static_cast<int>(sourceFaction);
    int target = static_cast<int>(targetFaction);

    // Only the source faction's view of the target moves. A faction's view of
    // itself is fixed, and out-of-range factions have no cell to adjust.
    if (source < 0 || source >= static_cast<int>(_factionValues.size()) ||
        target < 0 || target >= static_cast<int>(_factionValues[source].size()) ||
        source == target) {
        return;
    }

    int64_t adjusted = static_cast<int64_t>(_factionValues[source][target]) + adjustment;
    _factionValues[source][target] = static_cast<int>(
        std::clamp(adjusted, static_cast<int64_t>(kMinRepute), static_cast<int64_t>(kMaxRepute)));
}

void Reputes::seedDefaultRivalOrders() {
    _rivalOrders.clear();
    static constexpr std::pair<PvpOrder, PvpOrder> kDefaultRivals[] = {
        {PvpOrder::Jedi, PvpOrder::Sith},
        {PvpOrder::Jedi, PvpOrder::TheExchange},
        {PvpOrder::Jedi, PvpOrder::GenoHaradan},
        {PvpOrder::Jedi, PvpOrder::Mandalorians},
        {PvpOrder::Sith, PvpOrder::RepublicFleet},
        {PvpOrder::HiddenBeks, PvpOrder::BlackVulkars},
        {PvpOrder::TheExchange, PvpOrder::RepublicFleet},
        {PvpOrder::CzerkaCorp, PvpOrder::WookieeResistance},
        {PvpOrder::CzerkaCorp, PvpOrder::SandPeople},
        {PvpOrder::Sith, PvpOrder::Mandalorians},
        {PvpOrder::Mandalorians, PvpOrder::RepublicFleet},
    };
    for (const auto &[a, b] : kDefaultRivals) {
        setOrderRival(a, b, true);
    }
}

bool Reputes::getIsEnemy(const Creature &source, const Creature &target) const {
    if (inDuel(source.id(), target.id())) {
        return true;
    }
    if (source.id() != target.id() && isPvpGuest(source.id()) && isPvpGuest(target.id())) {
        return canPvpEngage(source, target);
    }
    const auto gs = garrisonOrderOf(source.id());
    const auto gt = garrisonOrderOf(target.id());
    if (gs != PvpOrder::None || gt != PvpOrder::None) {
        if (gs != PvpOrder::None && gt != PvpOrder::None) {
            return gs != gt && areOrdersRival(gs, gt);
        }
        const uint32_t guestId = (gs != PvpOrder::None) ? target.id() : source.id();
        const uint32_t npcId = (gs != PvpOrder::None) ? source.id() : target.id();
        if (isPvpGuest(guestId)) {
            const PvpOrder npcOrd = (gs != PvpOrder::None) ? gs : gt;
            const PvpOrder guestOrd = pvpOrderOf(guestId);
            if (isGarrisonFriendly(source, target) || isSanctuaryProtected(guestId) || isPvpGraceProtected(guestId)) {
                return false;
            }
            return areOrdersRival(npcOrd, guestOrd) || isBeaconContestant(guestId) || inPvpHostile(npcId, guestId);
        }
    }
    return getIsEnemy(source.reputationFaction(), target.reputationFaction());
}

bool Reputes::getIsEnemy(Faction sourceFaction, Faction targetFaction) const {
    return getReputation(sourceFaction, targetFaction) < 50;
}

bool Reputes::getIsFriend(const Creature &source, const Creature &target) const {
    if (inDuel(source.id(), target.id())) {
        return false;
    }
    if (source.id() != target.id() && isPvpGuest(source.id()) && isPvpGuest(target.id())) {
        return sameCustomParty(source.id(), target.id());
    }
    const auto gs = garrisonOrderOf(source.id());
    const auto gt = garrisonOrderOf(target.id());
    if (gs != PvpOrder::None || gt != PvpOrder::None) {
        if (gs != PvpOrder::None && gt != PvpOrder::None) {
            return gs == gt;
        }
        const uint32_t guestId = (gs != PvpOrder::None) ? target.id() : source.id();
        if (isPvpGuest(guestId)) {
            const PvpOrder npcOrd = (gs != PvpOrder::None) ? gs : gt;
            const PvpOrder guestOrd = pvpOrderOf(guestId);
            return guestOrd != PvpOrder::None && guestOrd == npcOrd;
        }
    }
    return getReputation(source.reputationFaction(), target.reputationFaction()) > 50;
}

bool Reputes::getIsNeutral(const Creature &source, const Creature &target) const {
    if (inDuel(source.id(), target.id())) {
        return false;
    }
    if (source.id() != target.id() && isPvpGuest(source.id()) && isPvpGuest(target.id())) {
        if (sameCustomParty(source.id(), target.id())) {
            return false;
        }
        return !getIsEnemy(source, target);
    }
    const auto gs = garrisonOrderOf(source.id());
    const auto gt = garrisonOrderOf(target.id());
    if (gs != PvpOrder::None || gt != PvpOrder::None) {
        if (gs != PvpOrder::None && gt != PvpOrder::None) {
            return gs != gt && !areOrdersRival(gs, gt);
        }
        const uint32_t guestId = (gs != PvpOrder::None) ? target.id() : source.id();
        if (isPvpGuest(guestId)) {
            return !getIsFriend(source, target) && !getIsEnemy(source, target);
        }
    }
    return getReputation(source.reputationFaction(), target.reputationFaction()) == 50;
}

void Reputes::setDuel(uint32_t first, uint32_t second, bool on) {
    if (first == second) {
        return;
    }
    auto pair = std::minmax(first, second);
    if (on) {
        _duels.insert({pair.first, pair.second});
    } else {
        _duels.erase({pair.first, pair.second});
    }
}

bool Reputes::inDuel(uint32_t first, uint32_t second) const {
    if (_duels.empty() || first == second) {
        return false;
    }
    auto pair = std::minmax(first, second);
    return _duels.count({pair.first, pair.second}) != 0;
}

void Reputes::setPvpGuest(uint32_t creatureId, bool on) {
    if (!creatureId) {
        return;
    }
    if (on) {
        _pvpGuests.insert(creatureId);
    } else {
        _pvpGuests.erase(creatureId);
        _customParty.erase(creatureId);
        _sanctuaryProtected.erase(creatureId);
        _ffaPvpFlagged.erase(creatureId);
        _pvpOrder.erase(creatureId);
        _beaconContestants.erase(creatureId);
        _pvpGraceUntil.erase(creatureId);
        _garrisonOrder.erase(creatureId);
        _alignPvpFlagged.erase(creatureId);
        clearPvpHostilityFor(creatureId);
        _instancePhase.erase(creatureId);
    }
}

bool Reputes::isPvpGuest(uint32_t creatureId) const {
    return creatureId != 0 && _pvpGuests.count(creatureId) != 0;
}

void Reputes::setCustomParty(uint32_t creatureId, uint32_t partyId) {
    if (!creatureId) {
        return;
    }
    if (partyId == 0) {
        _customParty.erase(creatureId);
    } else {
        _customParty[creatureId] = partyId;
    }
}

uint32_t Reputes::customPartyOf(uint32_t creatureId) const {
    auto it = _customParty.find(creatureId);
    return it == _customParty.end() ? 0u : it->second;
}

bool Reputes::sameCustomParty(uint32_t first, uint32_t second) const {
    if (first == 0 || second == 0) {
        return false;
    }
    if (first == second) {
        return true;
    }
    uint32_t p1 = customPartyOf(first);
    return p1 != 0 && p1 == customPartyOf(second);
}

void Reputes::clearAllCustomParties() {
    _customParty.clear();
}

void Reputes::setSanctuaryProtected(uint32_t creatureId, bool on) {
    if (!creatureId) {
        return;
    }
    if (on) {
        _sanctuaryProtected.insert(creatureId);
    } else {
        _sanctuaryProtected.erase(creatureId);
    }
}

bool Reputes::isSanctuaryProtected(uint32_t creatureId) const {
    return creatureId != 0 && _sanctuaryProtected.count(creatureId) != 0;
}

void Reputes::setFfaPvp(uint32_t creatureId, bool on) {
    if (!creatureId) {
        return;
    }
    if (on) {
        _ffaPvpFlagged.insert(creatureId);
    } else {
        _ffaPvpFlagged.erase(creatureId);
    }
}

bool Reputes::isFfaPvp(uint32_t creatureId) const {
    return creatureId != 0 && _ffaPvpFlagged.count(creatureId) != 0;
}

void Reputes::setPvpOrder(uint32_t creatureId, PvpOrder order) {
    if (!creatureId) {
        return;
    }
    if (order == PvpOrder::None) {
        _pvpOrder.erase(creatureId);
    } else {
        _pvpOrder[creatureId] = order;
    }
}

PvpOrder Reputes::pvpOrderOf(uint32_t creatureId) const {
    if (!creatureId) {
        return PvpOrder::None;
    }
    auto it = _pvpOrder.find(creatureId);
    return it == _pvpOrder.end() ? PvpOrder::None : it->second;
}

void Reputes::setOrderRival(PvpOrder first, PvpOrder second, bool rival) {
    if (first == PvpOrder::None || second == PvpOrder::None || first == second) {
        return;
    }
    auto pair = std::minmax(first, second);
    if (rival) {
        _rivalOrders.insert({pair.first, pair.second});
    } else {
        _rivalOrders.erase({pair.first, pair.second});
    }
}

bool Reputes::areOrdersRival(PvpOrder first, PvpOrder second) const {
    if (first == PvpOrder::None || second == PvpOrder::None || first == second) {
        return false;
    }
    auto pair = std::minmax(first, second);
    return _rivalOrders.count({pair.first, pair.second}) != 0;
}

void Reputes::setBeaconContestant(uint32_t creatureId, bool on) {
    if (!creatureId) {
        return;
    }
    if (on) {
        _beaconContestants.insert(creatureId);
    } else {
        _beaconContestants.erase(creatureId);
    }
}

bool Reputes::isBeaconContestant(uint32_t creatureId) const {
    return creatureId != 0 && _beaconContestants.count(creatureId) != 0;
}

void Reputes::setPvpGraceSeconds(uint32_t creatureId, double seconds) {
    if (!creatureId) {
        return;
    }
    if (!std::isfinite(seconds) || seconds <= 0.0) {
        _pvpGraceUntil.erase(creatureId);
        return;
    }
    double clamped = std::min(seconds, 600.0);
    auto dur = std::chrono::duration_cast<std::chrono::steady_clock::duration>(std::chrono::duration<double>(clamped));
    _pvpGraceUntil[creatureId] = std::chrono::steady_clock::now() + dur;
}

bool Reputes::isPvpGraceProtected(uint32_t creatureId) const {
    if (!creatureId) {
        return false;
    }
    auto it = _pvpGraceUntil.find(creatureId);
    if (it == _pvpGraceUntil.end()) {
        return false;
    }
    return std::chrono::steady_clock::now() < it->second;
}

void Reputes::clearPvpGrace(uint32_t creatureId) {
    if (creatureId) {
        _pvpGraceUntil.erase(creatureId);
    }
}

void Reputes::setGarrisonOrder(uint32_t npcId, PvpOrder order) {
    if (!npcId) {
        return;
    }
    if (order == PvpOrder::None) {
        _garrisonOrder.erase(npcId);
    } else {
        _garrisonOrder[npcId] = order;
    }
}

PvpOrder Reputes::garrisonOrderOf(uint32_t npcId) const {
    if (!npcId) {
        return PvpOrder::None;
    }
    auto it = _garrisonOrder.find(npcId);
    return it == _garrisonOrder.end() ? PvpOrder::None : it->second;
}

bool Reputes::isGarrisonFriendly(const Creature &source, const Creature &target) const {
    if (source.id() == target.id() || inDuel(source.id(), target.id())) {
        return false;
    }
    auto gs = garrisonOrderOf(source.id());
    auto gt = garrisonOrderOf(target.id());
    if (gs != PvpOrder::None && gt != PvpOrder::None) {
        return gs == gt;
    }
    if (gs != PvpOrder::None && isPvpGuest(target.id())) {
        auto ot = pvpOrderOf(target.id());
        return ot != PvpOrder::None && ot == gs;
    }
    if (gt != PvpOrder::None && isPvpGuest(source.id())) {
        auto os = pvpOrderOf(source.id());
        return os != PvpOrder::None && os == gt;
    }
    return false;
}

void Reputes::setAlignPvp(uint32_t creatureId, bool on) {
    if (!creatureId) {
        return;
    }
    if (on) {
        _alignPvpFlagged.insert(creatureId);
    } else {
        _alignPvpFlagged.erase(creatureId);
    }
}

bool Reputes::isAlignPvp(uint32_t creatureId) const {
    return creatureId != 0 && _alignPvpFlagged.count(creatureId) != 0;
}

bool Reputes::canPvpEngage(const Creature &source, const Creature &target, bool allowBreakSourceGrace) const {
    if (source.id() == target.id()) {
        return false;
    }
    if (inDuel(source.id(), target.id())) {
        return true;
    }
    if (!isPvpGuest(source.id()) || !isPvpGuest(target.id())) {
        return false;
    }
    if (sameCustomParty(source.id(), target.id())) {
        return false;
    }
    if (isSanctuaryProtected(source.id()) || isSanctuaryProtected(target.id())) {
        return false;
    }
    if (isPvpGraceProtected(target.id())) {
        return false;
    }
    if (!allowBreakSourceGrace && isPvpGraceProtected(source.id())) {
        return false;
    }
    if (inPvpHostile(source.id(), target.id())) {
        return true;
    }
    auto oa = pvpOrderOf(source.id());
    auto ob = pvpOrderOf(target.id());
    if (oa != PvpOrder::None && ob != PvpOrder::None) {
        if (areOrdersRival(oa, ob)) {
            return true;
        }
        if (oa != ob && (isBeaconContestant(source.id()) || isBeaconContestant(target.id()))) {
            return true;
        }
    }
    bool sLight = (oa == PvpOrder::Jedi) || (isAlignPvp(source.id()) && source.goodEvil() >= 65);
    bool sDark = (oa == PvpOrder::Sith) || (isAlignPvp(source.id()) && source.goodEvil() <= 35);
    bool tLight = (ob == PvpOrder::Jedi) || (isAlignPvp(target.id()) && target.goodEvil() >= 65);
    bool tDark = (ob == PvpOrder::Sith) || (isAlignPvp(target.id()) && target.goodEvil() <= 35);
    if ((sLight && tDark) || (sDark && tLight)) {
        return true;
    }
    if (isFfaPvp(source.id()) && isFfaPvp(target.id())) {
        return true;
    }
    return false;
}

void Reputes::triggerPartyPvp(uint32_t attackerId, uint32_t targetId) {
    if (attackerId) {
        clearPvpGrace(attackerId);
    }
    if (!attackerId || !targetId || attackerId == targetId || sameCustomParty(attackerId, targetId)) {
        return;
    }
    auto membersOf = [&](uint32_t seedId) {
        std::vector<uint32_t> out;
        uint32_t pid = customPartyOf(seedId);
        if (pid == 0) {
            out.push_back(seedId);
            return out;
        }
        for (uint32_t gid : _pvpGuests) {
            if (customPartyOf(gid) == pid) {
                out.push_back(gid);
            }
        }
        if (std::find(out.begin(), out.end(), seedId) == out.end()) {
            out.push_back(seedId);
        }
        return out;
    };
    auto atkGroup = membersOf(attackerId);
    auto tgtGroup = membersOf(targetId);
    for (uint32_t a : atkGroup) {
        for (uint32_t b : tgtGroup) {
            if (a != b && !sameCustomParty(a, b)) {
                auto pair = std::minmax(a, b);
                _pvpHostilePairs.insert({pair.first, pair.second});
            }
        }
    }
}

bool Reputes::inPvpHostile(uint32_t first, uint32_t second) const {
    if (_pvpHostilePairs.empty() || first == second) {
        return false;
    }
    auto pair = std::minmax(first, second);
    return _pvpHostilePairs.count({pair.first, pair.second}) != 0;
}

void Reputes::clearPvpHostilityFor(uint32_t creatureId) {
    for (auto it = _pvpHostilePairs.begin(); it != _pvpHostilePairs.end();) {
        if (it->first == creatureId || it->second == creatureId) {
            it = _pvpHostilePairs.erase(it);
        } else {
            ++it;
        }
    }
}

void Reputes::setPhase(uint32_t creatureId, uint32_t phaseId) {
    if (!creatureId) {
        return;
    }
    if (phaseId == 0) {
        _instancePhase.erase(creatureId);
    } else {
        _instancePhase[creatureId] = phaseId;
    }
}

uint32_t Reputes::phaseOf(uint32_t creatureId) const {
    if (!creatureId) {
        return 0;
    }
    auto it = _instancePhase.find(creatureId);
    return it == _instancePhase.end() ? 0u : it->second;
}

bool Reputes::phasesConflict(uint32_t first, uint32_t second) const {
    if (first == 0 || second == 0 || first == second) {
        return false;
    }
    uint32_t a = phaseOf(first);
    uint32_t b = phaseOf(second);
    return a != 0 && b != 0 && a != b;
}

} // namespace game

} // namespace reone

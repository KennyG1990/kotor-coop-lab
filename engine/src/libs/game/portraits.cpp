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

#include "reone/game/portraits.h"

#include <cstdlib>
#include <functional>

#include "reone/resource/2da.h"
#include "reone/resource/provider/2das.h"
#include "reone/resource/provider/textures.h"

#include "reone/game/portrait.h"

using namespace reone::graphics;
using namespace reone::resource;

namespace reone {

namespace game {

namespace {

std::shared_ptr<Texture> findFallbackPcPortrait(
    const std::vector<Portrait> &portraits,
    const std::function<std::shared_ptr<Texture>(const Portrait &)> &loadTex,
    int sex,
    int seed) {
    std::vector<const Portrait *> sameSex;
    std::vector<const Portrait *> anyPc;
    for (const auto &candidate : portraits) {
        if (!candidate.forPC || candidate.resRef.empty() || candidate.resRef == "po_no") {
            continue;
        }
        anyPc.push_back(&candidate);
        if (sex >= 0 && candidate.sex == sex) {
            sameSex.push_back(&candidate);
        }
    }
    auto tryPool = [&loadTex, seed](const std::vector<const Portrait *> &pool) -> std::shared_ptr<Texture> {
        if (pool.empty()) {
            return nullptr;
        }
        const size_t start = static_cast<size_t>(std::abs(seed)) % pool.size();
        for (size_t offset = 0; offset < pool.size(); ++offset) {
            if (auto tex = loadTex(*pool[(start + offset) % pool.size()])) {
                return tex;
            }
        }
        return nullptr;
    };
    if (auto tex = tryPool(sameSex)) {
        return tex;
    }
    return tryPool(anyPc);
}

} // namespace

void Portraits::init() {
    std::shared_ptr<TwoDA> portraits(_twoDas.get("portraits"));
    if (!portraits) {
        return;
    }

    for (int row = 0; row < portraits->getRowCount(); ++row) {
        std::string resRef(boost::to_lower_copy(portraits->getString(row, "baseresref")));

        Portrait portrait;
        portrait.resRef = resRef;
        portrait.resRefE = boost::to_lower_copy(portraits->getString(row, "baseresrefe"));
        portrait.resRefVE = boost::to_lower_copy(portraits->getString(row, "baseresrefve"));
        portrait.resRefVVE = boost::to_lower_copy(portraits->getString(row, "baseresrefvve"));
        portrait.resRefVVVE = boost::to_lower_copy(portraits->getString(row, "baseresrefvvve"));
        portrait.appearanceNumber = portraits->getInt(row, "appearancenumber");
        portrait.appearanceS = portraits->getInt(row, "appearance_s");
        portrait.appearanceL = portraits->getInt(row, "appearance_l");
        portrait.forPC = portraits->getBool(row, "forpc");
        portrait.sex = portraits->getInt(row, "sex");

        _portraits.push_back(std::move(portrait));
    }
}

std::shared_ptr<Texture> Portraits::getTextureByIndex(int index) const {
    return getTextureByIndex(index, 0);
}

std::shared_ptr<Texture> Portraits::getTextureByIndex(int index, int darkSideStage) const {
    if (index < 0 || index >= static_cast<int>(_portraits.size())) {
        return nullptr;
    }
    const Portrait &portrait = _portraits[index];
    if (auto tex = getPortraitTexture(portrait, darkSideStage)) {
        return tex;
    }
    if (portrait.resRef.empty() || portrait.resRef == "po_no") {
        return nullptr;
    }
    return findFallbackPcPortrait(
        _portraits,
        [this, darkSideStage](const Portrait &candidate) {
            return getPortraitTexture(candidate, darkSideStage);
        },
        portrait.sex,
        index);
}

std::shared_ptr<Texture> Portraits::getTextureByAppearance(int appearance) const {
    return getTextureByAppearance(appearance, 0);
}

std::shared_ptr<Texture> Portraits::getTextureByAppearance(int appearance, int darkSideStage) const {
    const Portrait *matchedMissing = nullptr;
    for (const auto &portrait : _portraits) {
        if (portrait.appearanceNumber == appearance ||
            portrait.appearanceS == appearance ||
            portrait.appearanceL == appearance) {
            if (auto tex = getPortraitTexture(portrait, darkSideStage)) {
                return tex;
            }
            if (!matchedMissing && !portrait.resRef.empty() && portrait.resRef != "po_no") {
                matchedMissing = &portrait;
            }
        }
    }
    if (matchedMissing) {
        return findFallbackPcPortrait(
            _portraits,
            [this, darkSideStage](const Portrait &candidate) {
                return getPortraitTexture(candidate, darkSideStage);
            },
            matchedMissing->sex,
            appearance);
    }
    return nullptr;
}

std::shared_ptr<Texture> Portraits::getPortraitTexture(const Portrait &portrait, int darkSideStage) const {
    std::vector<const std::string *> candidates;
    if (darkSideStage >= 4) {
        candidates.push_back(&portrait.resRefVVVE);
    }
    if (darkSideStage >= 3) {
        candidates.push_back(&portrait.resRefVVE);
    }
    if (darkSideStage >= 2) {
        candidates.push_back(&portrait.resRefVE);
    }
    if (darkSideStage >= 1) {
        candidates.push_back(&portrait.resRefE);
    }
    candidates.push_back(&portrait.resRef);
    for (const std::string *candidate : candidates) {
        if (!candidate->empty()) {
            if (auto tex = _textures.get(*candidate, TextureUsage::GUI)) {
                return tex;
            }
        }
    }
    return nullptr;
}

} // namespace game

} // namespace reone

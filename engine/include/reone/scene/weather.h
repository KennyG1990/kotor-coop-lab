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
#include <string>

#include "reone/scene/graph.h"

namespace reone {

namespace scene {

constexpr double kWeatherEpochSeconds = 300.0;
constexpr double kWeatherEpochBlendSeconds = 12.0;

struct WeatherState {
    float precipIntensity {0.0f};
    float wetness {0.0f};
    float windScale {1.0f};
    float lightningFlash {0.0f};
    float precipType {0.0f};
    float overcast {0.0f};
    glm::vec2 windDir {0.76f, -0.65f};
};

/** 64-bit FNV-1a hash seeded from (lowercased areaResRef, epoch index, channel). */
uint64_t weatherEpochHash(const std::string &areaResRef, uint64_t epoch, uint32_t channel = 0);

/** Uniform deterministic roll in [0, 99] matching KotOR ARE ChanceRain/Snow/Lightning percentages. */
int weatherEpochRollPercent(const std::string &areaResRef, uint64_t epoch, uint32_t channel = 0);

/**
 * Evaluate deterministic peer-synced outdoor weather (KJK-T2-5).
 * Returns clear sheltered state inside interiors or ARE_Rooms::DisableWeather rooms,
 * respects explicit weather overrides, and blends adjacent 300s epochs smoothly.
 */
WeatherState evaluateDeterministicWeather(
    const std::string &mode,
    const std::string &profile,
    const ISceneGraph::WeatherProperties &areaWeather,
    float windPower,
    float atmosTime,
    double weatherClock = -1.0);

} // namespace scene

} // namespace reone

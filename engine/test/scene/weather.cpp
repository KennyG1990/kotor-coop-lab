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

#include "reone/scene/weather.h"

using namespace reone::scene;

namespace {

TEST(DeterministicWeatherTest, fnv1a_epoch_hash_and_percent_are_deterministic_and_varied) {
    uint64_t h1 = weatherEpochHash("401DXN", 3, 2);
    uint64_t h2 = weatherEpochHash("401dxn", 3, 2);
    EXPECT_EQ(h1, h2);
    EXPECT_NE(h1, weatherEpochHash("401dxn", 4, 2));
    EXPECT_NE(h1, weatherEpochHash("201tel", 3, 2));

    int roll = weatherEpochRollPercent("401dxn", 3, 2);
    EXPECT_GE(roll, 0);
    EXPECT_LT(roll, 100);
    EXPECT_EQ(roll, weatherEpochRollPercent("401DXN", 3, 2));
}

TEST(DeterministicWeatherTest, peers_at_same_sim_clock_agree_and_disable_weather_shelters) {
    ISceneGraph::WeatherProperties dxun;
    dxun.areaResRef = "401dxn";
    dxun.chanceRain = 100;
    dxun.chanceLightning = 100;
    dxun.windPower = 2;

    // Two clients synchronized at sim clock t = 150s get identical storm parameters regardless of profile/local clock.
    WeatherState peerA = evaluateDeterministicWeather("auto", "dxun", dxun, 2.0f, 12.0f, 150.0);
    WeatherState peerB = evaluateDeterministicWeather("auto", "dxun", dxun, 2.0f, 999.0f, 150.0);
    EXPECT_FLOAT_EQ(1.0f, peerA.precipType);
    EXPECT_GT(peerA.precipIntensity, 0.4f);
    EXPECT_FLOAT_EQ(peerA.precipIntensity, peerB.precipIntensity);
    EXPECT_FLOAT_EQ(peerA.wetness, peerB.wetness);
    EXPECT_FLOAT_EQ(peerA.lightningFlash, peerB.lightningFlash);

    // DisableWeather room flag suppresses precipitation & wetness cleanly while leaving explicit override functional.
    dxun.roomWeatherDisabled = true;
    WeatherState sheltered = evaluateDeterministicWeather("auto", "dxun", dxun, 2.0f, 150.0f, 150.0);
    EXPECT_FLOAT_EQ(0.0f, sheltered.precipType);
    EXPECT_FLOAT_EQ(0.0f, sheltered.precipIntensity);
    EXPECT_FLOAT_EQ(0.0f, sheltered.wetness);

    WeatherState forced = evaluateDeterministicWeather("snow", "dxun", dxun, 2.0f, 150.0f, 150.0);
    EXPECT_FLOAT_EQ(3.0f, forced.precipType);
    EXPECT_GT(forced.precipIntensity, 0.5f);
}

TEST(DeterministicWeatherTest, zero_percent_chance_is_dry_and_epoch_boundary_crossfades_smoothly) {
    ISceneGraph::WeatherProperties snowPlanet;
    snowPlanet.areaResRef = "201tel";
    snowPlanet.chanceSnow = 100;
    snowPlanet.windPower = 1;
    WeatherState snow = evaluateDeterministicWeather("auto", "telos", snowPlanet, 1.0f, 5.0f, 45.0);
    EXPECT_FLOAT_EQ(3.0f, snow.precipType);
    EXPECT_GT(snow.precipIntensity, 0.3f);

    // Explicitly 0% chances never leak precipitation even inside outdoor areas.
    ISceneGraph::WeatherProperties dry;
    dry.areaResRef = "tat_m17aa";
    WeatherState clear = evaluateDeterministicWeather("auto", "tatooine", dry, 1.0f, 90.0f, 90.0);
    EXPECT_FLOAT_EQ(0.0f, clear.precipType);
    EXPECT_FLOAT_EQ(0.0f, clear.precipIntensity);

    // Epoch crossfade across t = 300s stays bounded and continuous.
    ISceneGraph::WeatherProperties rainOnly;
    rainOnly.areaResRef = "401dxn";
    rainOnly.chanceRain = 100;
    WeatherState beforeBoundary = evaluateDeterministicWeather("auto", "dxun", rainOnly, 1.0f, 299.9f, 299.9);
    WeatherState midBlend = evaluateDeterministicWeather("auto", "dxun", rainOnly, 1.0f, 306.0f, 306.0);
    WeatherState afterBlend = evaluateDeterministicWeather("auto", "dxun", rainOnly, 1.0f, 315.0f, 315.0);
    EXPECT_FLOAT_EQ(1.0f, midBlend.precipType);
    EXPECT_GE(midBlend.precipIntensity, std::min(beforeBoundary.precipIntensity, afterBlend.precipIntensity) - 1e-4f);
    EXPECT_LE(midBlend.precipIntensity, std::max(beforeBoundary.precipIntensity, afterBlend.precipIntensity) + 1e-4f);
}

} // namespace

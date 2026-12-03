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

#include "../fixtures/audio.h"
#include "../fixtures/resource.h"

#include "reone/audio/clip.h"
#include "reone/audio/format/wavreader.h"
#include "reone/audio/source.h"
#include "reone/scene/weatheraudio.h"
#include "reone/system/stream/fileinput.h"

#include <cmath>
#include <cstdint>
#include <filesystem>

using namespace reone;
using namespace reone::audio;
using namespace reone::resource;
using namespace reone::scene;

using testing::_;
using testing::Return;

namespace {

int16_t readS16(const ByteBuffer &buf, size_t sampleIdx, int channel) {
    size_t off = sampleIdx * 4 + static_cast<size_t>(channel) * 2;
    uint16_t raw = static_cast<uint16_t>(static_cast<uint8_t>(buf[off])) |
                   (static_cast<uint16_t>(static_cast<uint8_t>(buf[off + 1])) << 8);
    return static_cast<int16_t>(raw);
}

std::shared_ptr<AudioSource> fakePlayingSource(const std::shared_ptr<AudioClip> &clip, float gain, bool loop) {
    auto src = std::make_shared<AudioSource>(clip, gain, loop);
    src->startPaused(); // marks isPlaying() == true without needing an OpenAL device
    return src;
}

} // namespace

TEST(WeatherAudio, synthesized_loop_stems_are_seamless_stereo_and_non_empty) {
    const char *loops[] {
        "wx_rain_loop",
        "wx_storm_loop",
        "wx_wind_loop",
        "wx_sandstorm_loop",
        "wx_snow_loop"};
    for (const char *name : loops) {
        auto clip = WeatherAudio::synthesizeClip(name);
        ASSERT_TRUE(clip) << name;
        ASSERT_EQ(1, clip->getFrameCount()) << name;
        const auto &frame = clip->getFrame(0);
        EXPECT_EQ(AudioFormat::Stereo16, frame.format) << name;
        EXPECT_EQ(WeatherAudio::kSampleRate, frame.sampleRate) << name;
        EXPECT_EQ(static_cast<size_t>(WeatherAudio::kLoopFrames * 4), frame.samples.size()) << name;

        const size_t n = WeatherAudio::kLoopFrames;
        double sumSqL = 0.0;
        double sumSqDiffLR = 0.0;
        double sumSqStep = 0.0;
        for (size_t i = 0; i < n; ++i) {
            double l = static_cast<double>(readS16(frame.samples, i, 0)) / 32768.0;
            double r = static_cast<double>(readS16(frame.samples, i, 1)) / 32768.0;
            sumSqL += l * l;
            sumSqDiffLR += (l - r) * (l - r);
            if (i > 0) {
                double prev = static_cast<double>(readS16(frame.samples, i - 1, 0)) / 32768.0;
                sumSqStep += (l - prev) * (l - prev);
            }
        }
        double rmsL = std::sqrt(sumSqL / static_cast<double>(n));
        double diffRms = std::sqrt(sumSqDiffLR / static_cast<double>(n));
        double stepRms = std::sqrt(sumSqStep / static_cast<double>(n - 1));

        EXPECT_GT(rmsL, 0.02) << name;
        EXPECT_GT(diffRms, 0.01) << name;

        // Wrap-boundary continuity: |sample[0] - sample[N-1]| has no loop click.
        double l0 = static_cast<double>(readS16(frame.samples, 0, 0)) / 32768.0;
        double lLast = static_cast<double>(readS16(frame.samples, n - 1, 0)) / 32768.0;
        EXPECT_LT(std::abs(l0 - lLast), std::max(0.08, stepRms * 5.0)) << name;
    }

    auto thunder = WeatherAudio::synthesizeClip("wx_thunder_01");
    ASSERT_TRUE(thunder);
    const auto &tf = thunder->getFrame(0);
    EXPECT_EQ(static_cast<size_t>(WeatherAudio::kThunderFrames * 4), tf.samples.size());
    // Thunder tail decays cleanly to near zero at the end.
    double tailPeak = 0.0;
    for (size_t i = tf.samples.size() / 4 - 441; i < tf.samples.size() / 4; ++i) {
        tailPeak = std::max(tailPeak, std::abs(static_cast<double>(readS16(tf.samples, i, 0))) / 32768.0);
    }
    EXPECT_LT(tailPeak, 0.02);
}

TEST(WeatherAudio, clear_sky_makes_zero_mixer_calls_and_rain_crossfades_with_thunder_and_shelter_ducking) {
    TestAudioModule audioMod;
    audioMod.init();
    TestResourceModule resMod;
    resMod.init();

    // Custom override clip on wx_rain_loop verifies resource lookup precedence.
    auto overrideRain = std::make_shared<AudioClip>();
    AudioClip::Frame f;
    f.format = AudioFormat::Stereo16;
    f.sampleRate = 44100;
    f.samples.assign(400, 1);
    overrideRain->add(std::move(f));

    ON_CALL(resMod.audioClips(), get(_)).WillByDefault(Return(nullptr));
    ON_CALL(resMod.audioClips(), get("wx_rain_loop")).WillByDefault(Return(overrideRain));

    EXPECT_CALL(audioMod.mixer(), play(_, _, _, _, _)).Times(0);

    WeatherAudio wa(audioMod.services(), resMod.services());
    WeatherAudioInput clearIn;
    clearIn.outdoorActive = true;
    clearIn.simulationRunning = true;
    clearIn.precipType = 0.0f;
    clearIn.precipIntensity = 0.0f;
    clearIn.mode = "clear";
    wa.update(0.1f, clearIn);
    EXPECT_EQ(0, wa.playingSourceCount());

    testing::Mock::VerifyAndClearExpectations(&audioMod.mixer());

    EXPECT_CALL(audioMod.mixer(), play(_, AudioType::Sound, _, _, _))
        .WillRepeatedly([](std::shared_ptr<AudioClip> clip, AudioType, float gain, bool loop, std::optional<glm::vec3>) {
            return fakePlayingSource(clip, gain, loop);
        });

    WeatherAudioInput rainIn;
    rainIn.outdoorActive = true;
    rainIn.simulationRunning = true;
    rainIn.precipType = 1.0f;
    rainIn.precipIntensity = 0.80f;
    rainIn.overcast = 0.80f;
    rainIn.windScale = 1.5f;
    rainIn.ambientScale = 1.0f;
    rainIn.mode = "rain";
    for (int i = 0; i < 40; ++i) {
        wa.update(0.05f, rainIn);
    }
    float exposedRainGain = wa.stemGain(WeatherStem::Rain);
    EXPECT_GT(exposedRainGain, 0.50f);
    EXPECT_GT(wa.stemGain(WeatherStem::Storm), 0.20f);
    EXPECT_GE(wa.playingSourceCount(), 2);

    // Moving under shelter ducks rain stems cleanly.
    rainIn.ambientScale = 0.0f;
    for (int i = 0; i < 40; ++i) {
        wa.update(0.05f, rainIn);
    }
    EXPECT_LT(wa.stemGain(WeatherStem::Rain), exposedRainGain * 0.45f);

    // Lightning strike rising edge triggers thunder once per cooldown.
    rainIn.ambientScale = 1.0f;
    rainIn.lightningFlash = 0.92f;
    wa.update(0.05f, rainIn);
    EXPECT_EQ(1, wa.thunderCount());
    wa.update(0.05f, rainIn);
    EXPECT_EQ(1, wa.thunderCount());

    // Fade back to clear stops active loop stems cleanly.
    clearIn.mode = "clear";
    for (int i = 0; i < 60; ++i) {
        wa.update(0.05f, clearIn);
    }
    EXPECT_NEAR(0.0f, wa.stemGain(WeatherStem::Rain), 1e-4f);
    EXPECT_NEAR(0.0f, wa.stemGain(WeatherStem::Storm), 1e-4f);
    EXPECT_NEAR(0.0f, wa.stemGain(WeatherStem::Wind), 1e-4f);
}

TEST(WeatherAudio, exports_valid_wav_previews_readable_by_wav_reader) {
    TestAudioModule audioMod;
    audioMod.init();
    TestResourceModule resMod;
    resMod.init();

    WeatherAudio wa(audioMod.services(), resMod.services());
    auto tmpDir = std::filesystem::temp_directory_path() / "reone_weather_audio_test";
    std::error_code ec;
    std::filesystem::remove_all(tmpDir, ec);

    int count = wa.exportWavPreviews(tmpDir);
    EXPECT_EQ(6, count);
    auto rainWav = tmpDir / "wx_rain_loop.wav";
    ASSERT_TRUE(std::filesystem::is_regular_file(rainWav));

    {
        FileInputStream stream(rainWav);
        MockMp3ReaderFactory mp3Factory;
        WavReader reader(stream, mp3Factory);
        reader.load();
        auto decoded = reader.stream();
        ASSERT_TRUE(decoded);
        ASSERT_EQ(1, decoded->getFrameCount());
        EXPECT_EQ(44100, decoded->getFrame(0).sampleRate);
        EXPECT_EQ(AudioFormat::Stereo16, decoded->getFrame(0).format);
    }

    std::filesystem::remove_all(tmpDir, ec);
}

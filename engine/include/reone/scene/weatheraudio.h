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

#include <array>
#include <filesystem>
#include <memory>
#include <string>
#include <unordered_map>

#include <boost/noncopyable.hpp>

namespace reone {

namespace audio {

struct AudioServices;
class AudioClip;
class AudioSource;

} // namespace audio

namespace resource {

struct ResourceServices;

}

namespace scene {

enum class WeatherStem : int {
    Rain = 0,
    Storm = 1,
    Wind = 2,
    Sandstorm = 3,
    Snow = 4,
    Count = 5
};

struct WeatherAudioInput {
    bool outdoorActive {false};
    bool simulationRunning {true};
    float precipType {0.0f};      // 0 none, 1 rain, 2 sand/dust, 3 snow
    float precipIntensity {0.0f}; // 0..1
    float overcast {0.0f};        // 0..1
    float windScale {1.0f};       // >= 1
    float lightningFlash {0.0f};  // 0..1
    float ambientScale {1.0f};    // ARE Rooms AmbientScale 0..1
    std::string mode;
    std::string profile;
};

/**
 * Seamless procedural weather audio stem synthesizer and crossfader.
 *
 * Resolves override clips (`wx_rain_loop`, `wx_storm_loop`, `wx_wind_loop`,
 * `wx_sandstorm_loop`, `wx_snow_loop`, `wx_thunder_01..03`) from game
 * resources first, falling back to seamlessly looping 44.1 kHz Stereo16
 * procedural audio clips when no override exists.
 */
class WeatherAudio : boost::noncopyable {
public:
    static constexpr int kSampleRate = 44100;
    static constexpr int kLoopSeconds = 8;
    static constexpr int kLoopFrames = kSampleRate * kLoopSeconds;
    static constexpr int kThunderFrames = kSampleRate * 4 + kSampleRate / 2;

    WeatherAudio(audio::AudioServices &audioSvc, resource::ResourceServices &resourceSvc);
    ~WeatherAudio();

    void update(float dt, const WeatherAudioInput &input);
    void stopAll();

    void setEnabled(bool enabled);
    bool isEnabled() const { return _enabled; }

    std::string statsJson() const;
    int thunderCount() const { return _thunderCount; }
    float stemGain(WeatherStem stem) const;
    int playingSourceCount() const;

    /** Export 16-bit stereo RIFF WAV previews of all built-in stems + thunder. */
    int exportWavPreviews(const std::filesystem::path &dir);

    /** Synthesize a standalone 44.1 kHz Stereo16 weather clip by resref name. */
    static std::shared_ptr<audio::AudioClip> synthesizeClip(const std::string &resRef);
    static const char *stemResRef(WeatherStem stem);
    static const char *thunderResRef(int variantIndex);

private:
    struct StemState {
        std::shared_ptr<audio::AudioSource> source;
        float currentGain {0.0f};
        float targetGain {0.0f};
    };

    audio::AudioServices &_audioSvc;
    resource::ResourceServices &_resourceSvc;

    bool _enabled {true};
    bool _lastActive {false};
    float _lastAmbientScale {1.0f};
    float _prevLightningFlash {0.0f};
    float _thunderCooldown {0.0f};
    int _nextThunderVariant {0};
    int _thunderCount {0};
    std::string _lastMode {"clear"};
    std::string _lastProfile;

    std::array<StemState, static_cast<size_t>(WeatherStem::Count)> _stems;
    std::vector<std::shared_ptr<audio::AudioSource>> _activeThunder;
    std::unordered_map<std::string, std::shared_ptr<audio::AudioClip>> _clipCache;

    std::shared_ptr<audio::AudioClip> resolveClip(const std::string &resRef);
    void computeTargetGains(const WeatherAudioInput &input);
    void updateStemSource(WeatherStem stem, float rate);
    void triggerThunder(float ambientScale);
};

} // namespace scene

} // namespace reone

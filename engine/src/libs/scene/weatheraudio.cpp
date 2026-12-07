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

#include "reone/scene/weatheraudio.h"

#include "reone/audio/clip.h"
#include "reone/audio/di/services.h"
#include "reone/audio/mixer.h"
#include "reone/audio/source.h"
#include "reone/resource/di/services.h"
#include "reone/resource/provider/audioclips.h"

#include <boost/json.hpp>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <vector>

using namespace reone::audio;

namespace reone {

namespace scene {

namespace {

constexpr float kPi = 3.14159265358979323846f;
constexpr float kTwoPi = 2.0f * kPi;

class SplitMixRng {
public:
    explicit SplitMixRng(uint64_t seed) :
        _state(seed) {}

    uint64_t nextU64() {
        uint64_t z = (_state += 0x9e3779b97f4a7c15ULL);
        z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
        z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
        return z ^ (z >> 31);
    }

    float uniform01() {
        return static_cast<float>((nextU64() >> 40) & 0xFFFFFFULL) / 16777216.0f;
    }

    float uniformSigned() {
        return uniform01() * 2.0f - 1.0f;
    }

    // Approximate zero-mean unit-variance Gaussian by CLT sum of 4 uniforms.
    float gaussianApprox() {
        float sum = uniformSigned() + uniformSigned() + uniformSigned() + uniformSigned();
        return sum * 0.5f;
    }

private:
    uint64_t _state;
};

struct CytomicSVF {
    float ic1eq {0.0f};
    float ic2eq {0.0f};

    void reset() {
        ic1eq = 0.0f;
        ic2eq = 0.0f;
    }

    struct Outputs {
        float low {0.0f};
        float band {0.0f};
        float high {0.0f};
    };

    Outputs process(float x, float cutoffHz, float q) {
        float fc = std::clamp(cutoffHz, 15.0f, 18500.0f);
        float g = std::tan(kPi * fc / static_cast<float>(WeatherAudio::kSampleRate));
        float k = 1.0f / std::max(q, 0.2f);
        float a1 = 1.0f / (1.0f + g * (g + k));
        float a2 = g * a1;
        float a3 = g * a2;
        float v3 = x - ic2eq;
        float v1 = a1 * ic1eq + a2 * v3;
        float v2 = ic2eq + a2 * ic1eq + a3 * v3;
        ic1eq = 2.0f * v1 - ic1eq;
        ic2eq = 2.0f * v2 - ic2eq;
        return Outputs {v2, v1, x - k * v1 - v2};
    }
};

void writeStereo16Samples(AudioClip::Frame &frame, const std::vector<float> &left, const std::vector<float> &right, float targetPeak) {
    const size_t n = left.size();
    float peak = 1e-6f;
    for (size_t i = 0; i < n; ++i) {
        peak = std::max(peak, std::max(std::abs(left[i]), std::abs(right[i])));
    }
    const float scale = targetPeak / peak;

    frame.format = AudioFormat::Stereo16;
    frame.sampleRate = WeatherAudio::kSampleRate;
    frame.samples.resize(n * 4);
    for (size_t i = 0; i < n; ++i) {
        float fl = std::clamp(std::tanh(left[i] * scale * 1.15f), -0.99f, 0.99f);
        float fr = std::clamp(std::tanh(right[i] * scale * 1.15f), -0.99f, 0.99f);
        auto il = static_cast<int16_t>(std::lrintf(fl * 32760.0f));
        auto ir = static_cast<int16_t>(std::lrintf(fr * 32760.0f));
        size_t o = i * 4;
        frame.samples[o + 0] = static_cast<uint8_t>(il & 0xFF);
        frame.samples[o + 1] = static_cast<uint8_t>((il >> 8) & 0xFF);
        frame.samples[o + 2] = static_cast<uint8_t>(ir & 0xFF);
        frame.samples[o + 3] = static_cast<uint8_t>((ir >> 8) & 0xFF);
    }
}

void writeWavFile(const std::filesystem::path &path, const AudioClip &clip) {
    if (clip.getFrameCount() == 0) {
        return;
    }
    const auto &frame = clip.getFrame(0);
    const uint32_t dataSize = static_cast<uint32_t>(frame.samples.size());
    const uint32_t riffSize = 36u + dataSize;
    const uint16_t channels = 2;
    const uint32_t sampleRate = static_cast<uint32_t>(frame.sampleRate);
    const uint16_t bitsPerSample = 16;
    const uint16_t blockAlign = channels * (bitsPerSample / 8);
    const uint32_t byteRate = sampleRate * blockAlign;

    std::ofstream out(path, std::ios::binary);
    auto put32 = [&out](uint32_t v) {
        char b[4] {
            static_cast<char>(v & 0xFF),
            static_cast<char>((v >> 8) & 0xFF),
            static_cast<char>((v >> 16) & 0xFF),
            static_cast<char>((v >> 24) & 0xFF)};
        out.write(b, 4);
    };
    auto put16 = [&out](uint16_t v) {
        char b[2] {static_cast<char>(v & 0xFF), static_cast<char>((v >> 8) & 0xFF)};
        out.write(b, 2);
    };

    out.write("RIFF", 4);
    put32(riffSize);
    out.write("WAVE", 4);
    out.write("fmt ", 4);
    put32(16);
    put16(1);
    put16(channels);
    put32(sampleRate);
    put32(byteRate);
    put16(blockAlign);
    put16(bitsPerSample);
    out.write("data", 4);
    put32(dataSize);
    out.write(reinterpret_cast<const char *>(frame.samples.data()), dataSize);
}

std::shared_ptr<AudioClip> buildRainLoop() {
    const int n = WeatherAudio::kLoopFrames;
    const int pre = WeatherAudio::kSampleRate;
    SplitMixRng rng(0x5241494E4C4F4F50ULL);
    std::vector<float> nL(n), nR(n);
    for (int i = 0; i < n; ++i) {
        nL[i] = rng.gaussianApprox();
        nR[i] = rng.gaussianApprox();
    }

    std::vector<float> outL(n, 0.0f), outR(n, 0.0f);
    CytomicSVF bedL, bedR, airL, airR, hiL, hiR;
    for (int i = -pre; i < n; ++i) {
        int idx = (i + n) % n;
        float tNorm = static_cast<float>(idx) / static_cast<float>(n);
        float swellL = 0.90f + 0.10f * std::sin(kTwoPi * 1.0f * tNorm) + 0.05f * std::sin(kTwoPi * 2.0f * tNorm + 0.8f);
        float swellR = 0.90f + 0.10f * std::sin(kTwoPi * 1.0f * tNorm + 1.1f) + 0.05f * std::sin(kTwoPi * 2.0f * tNorm + 2.3f);

        float bL = bedL.process(nL[idx], 420.0f, 0.55f).low;
        float bR = bedR.process(nR[idx], 420.0f, 0.55f).low;
        float pL = airL.process(nL[idx], 1550.0f, 0.85f).band * 0.52f + hiL.process(nL[idx], 3600.0f, 1.05f).band * 0.22f;
        float pR = airR.process(nR[idx], 1620.0f, 0.85f).band * 0.52f + hiR.process(nR[idx], 3750.0f, 1.05f).band * 0.22f;

        if (i >= 0) {
            outL[i] = (bL * 0.72f + pL) * swellL;
            outR[i] = (bR * 0.72f + pR) * swellR;
        }
    }

    // Add 96 modulo-wrapped resonant water droplets on leaves & puddles.
    for (int d = 0; d < 96; ++d) {
        int start = static_cast<int>(rng.uniform01() * static_cast<float>(n));
        float f0 = 900.0f + rng.uniform01() * 1700.0f;
        float amp = 0.06f + rng.uniform01() * 0.12f;
        float pan = rng.uniform01();
        float decay = 110.0f + rng.uniform01() * 140.0f;
        int dur = static_cast<int>(0.045f * WeatherAudio::kSampleRate);
        float phase = 0.0f;
        for (int k = 0; k < dur; ++k) {
            float dtSec = static_cast<float>(k) / static_cast<float>(WeatherAudio::kSampleRate);
            float env = std::sin(std::min(dtSec * 650.0f, kPi * 0.5f)) * std::exp(-decay * dtSec);
            float freq = f0 * (1.0f + 0.35f * dtSec * 22.0f);
            phase += kTwoPi * freq / static_cast<float>(WeatherAudio::kSampleRate);
            float s = std::sin(phase) * env * amp;
            int pos = (start + k) % n;
            outL[pos] += s * (1.0f - pan * 0.65f);
            outR[pos] += s * (0.35f + pan * 0.65f);
        }
    }

    auto clip = std::make_shared<AudioClip>();
    AudioClip::Frame frame;
    writeStereo16Samples(frame, outL, outR, 0.52f);
    clip->add(std::move(frame));
    return clip;
}

std::shared_ptr<AudioClip> buildStormLoop() {
    const int n = WeatherAudio::kLoopFrames;
    const int pre = WeatherAudio::kSampleRate;
    SplitMixRng rng(0x53544F524D4C4F50ULL);
    std::vector<float> nL(n), nR(n);
    for (int i = 0; i < n; ++i) {
        nL[i] = rng.gaussianApprox();
        nR[i] = rng.gaussianApprox();
    }

    std::vector<float> outL(n, 0.0f), outR(n, 0.0f);
    CytomicSVF subL, subR, pourL, pourR, howlL, howlR;
    for (int i = -pre; i < n; ++i) {
        int idx = (i + n) % n;
        float tNorm = static_cast<float>(idx) / static_cast<float>(n);
        float gustL = 0.80f + 0.20f * std::sin(kTwoPi * 1.0f * tNorm) + 0.12f * std::sin(kTwoPi * 3.0f * tNorm + 0.5f);
        float gustR = 0.80f + 0.20f * std::sin(kTwoPi * 1.0f * tNorm + 1.57f) + 0.12f * std::sin(kTwoPi * 2.0f * tNorm + 1.9f);
        float howlFcL = 290.0f + 135.0f * std::sin(kTwoPi * 1.0f * tNorm + 0.3f) + 60.0f * std::sin(kTwoPi * 2.0f * tNorm);
        float howlFcR = 305.0f + 135.0f * std::sin(kTwoPi * 1.0f * tNorm + 1.8f) + 60.0f * std::sin(kTwoPi * 3.0f * tNorm);

        float rumbleL = subL.process(nL[idx], 115.0f, 0.70f).low * 0.92f;
        float rumbleR = subR.process(nR[idx], 115.0f, 0.70f).low * 0.92f;
        float rainL = pourL.process(nL[idx], 1250.0f, 0.65f).band * 0.62f;
        float rainR = pourR.process(nR[idx], 1280.0f, 0.65f).band * 0.62f;
        float windL = howlL.process(nL[idx], howlFcL, 2.8f).band * 0.42f;
        float windR = howlR.process(nR[idx], howlFcR, 2.8f).band * 0.42f;

        if (i >= 0) {
            outL[i] = (rumbleL + rainL + windL) * gustL;
            outR[i] = (rumbleR + rainR + windR) * gustR;
        }
    }

    auto clip = std::make_shared<AudioClip>();
    AudioClip::Frame frame;
    writeStereo16Samples(frame, outL, outR, 0.62f);
    clip->add(std::move(frame));
    return clip;
}

std::shared_ptr<AudioClip> buildWindLoop() {
    const int n = WeatherAudio::kLoopFrames;
    const int pre = WeatherAudio::kSampleRate;
    SplitMixRng rng(0x57494E444C4F4F50ULL);
    std::vector<float> nL(n), nR(n);
    for (int i = 0; i < n; ++i) {
        nL[i] = rng.gaussianApprox();
        nR[i] = rng.gaussianApprox();
    }

    std::vector<float> outL(n, 0.0f), outR(n, 0.0f);
    CytomicSVF form1L, form1R, form2L, form2R, airL, airR;
    for (int i = -pre; i < n; ++i) {
        int idx = (i + n) % n;
        float tNorm = static_cast<float>(idx) / static_cast<float>(n);
        float fc1L = 220.0f + 95.0f * std::sin(kTwoPi * 1.0f * tNorm) + 45.0f * std::sin(kTwoPi * 2.0f * tNorm + 0.9f);
        float fc1R = 232.0f + 95.0f * std::sin(kTwoPi * 1.0f * tNorm + 1.4f) + 45.0f * std::sin(kTwoPi * 2.0f * tNorm + 2.1f);
        float fc2L = 410.0f + 120.0f * std::sin(kTwoPi * 2.0f * tNorm + 0.4f);
        float fc2R = 425.0f + 120.0f * std::sin(kTwoPi * 2.0f * tNorm + 1.9f);
        float gustL = 0.78f + 0.22f * std::sin(kTwoPi * 1.0f * tNorm + 0.6f);
        float gustR = 0.78f + 0.22f * std::sin(kTwoPi * 1.0f * tNorm + 2.2f);

        float v1L = form1L.process(nL[idx], fc1L, 3.4f).band * 0.56f;
        float v1R = form1R.process(nR[idx], fc1R, 3.4f).band * 0.56f;
        float v2L = form2L.process(nL[idx], fc2L, 2.2f).band * 0.30f;
        float v2R = form2R.process(nR[idx], fc2R, 2.2f).band * 0.30f;
        float aL = airL.process(nL[idx], 760.0f, 0.60f).low * 0.38f;
        float aR = airR.process(nR[idx], 760.0f, 0.60f).low * 0.38f;

        if (i >= 0) {
            outL[i] = (v1L + v2L + aL) * gustL;
            outR[i] = (v1R + v2R + aR) * gustR;
        }
    }

    auto clip = std::make_shared<AudioClip>();
    AudioClip::Frame frame;
    writeStereo16Samples(frame, outL, outR, 0.48f);
    clip->add(std::move(frame));
    return clip;
}

std::shared_ptr<AudioClip> buildSandstormLoop() {
    const int n = WeatherAudio::kLoopFrames;
    const int pre = WeatherAudio::kSampleRate;
    SplitMixRng rng(0x53414E445354524DULL);
    std::vector<float> nL(n), nR(n);
    for (int i = 0; i < n; ++i) {
        nL[i] = rng.gaussianApprox();
        nR[i] = rng.gaussianApprox();
    }

    std::vector<float> outL(n, 0.0f), outR(n, 0.0f);
    CytomicSVF galeL, galeR, gritL, gritR;
    for (int i = -pre; i < n; ++i) {
        int idx = (i + n) % n;
        float tNorm = static_cast<float>(idx) / static_cast<float>(n);
        float surgeL = 0.72f + 0.28f * std::sin(kTwoPi * 2.0f * tNorm) + 0.14f * std::sin(kTwoPi * 5.0f * tNorm + 0.7f);
        float surgeR = 0.72f + 0.28f * std::sin(kTwoPi * 2.0f * tNorm + 1.5f) + 0.14f * std::sin(kTwoPi * 3.0f * tNorm + 2.1f);
        float galeFcL = 175.0f + 95.0f * std::sin(kTwoPi * 1.0f * tNorm + 0.2f);
        float galeFcR = 185.0f + 95.0f * std::sin(kTwoPi * 1.0f * tNorm + 1.6f);
        float gritFcL = 3900.0f + 1300.0f * std::sin(kTwoPi * 3.0f * tNorm);
        float gritFcR = 4050.0f + 1300.0f * std::sin(kTwoPi * 3.0f * tNorm + 1.3f);

        float lowL = galeL.process(nL[idx], galeFcL, 1.9f).low * 0.78f;
        float lowR = galeR.process(nR[idx], galeFcR, 1.9f).low * 0.78f;
        float hissL = gritL.process(nL[idx], gritFcL, 1.35f).band * (0.40f * surgeL);
        float hissR = gritR.process(nR[idx], gritFcR, 1.35f).band * (0.40f * surgeR);

        if (i >= 0) {
            outL[i] = lowL * (0.85f + 0.15f * surgeL) + hissL;
            outR[i] = lowR * (0.85f + 0.15f * surgeR) + hissR;
        }
    }

    auto clip = std::make_shared<AudioClip>();
    AudioClip::Frame frame;
    writeStereo16Samples(frame, outL, outR, 0.56f);
    clip->add(std::move(frame));
    return clip;
}

std::shared_ptr<AudioClip> buildSnowLoop() {
    const int n = WeatherAudio::kLoopFrames;
    const int pre = WeatherAudio::kSampleRate;
    SplitMixRng rng(0x534E4F574C4F4F50ULL);
    std::vector<float> nL(n), nR(n);
    for (int i = 0; i < n; ++i) {
        nL[i] = rng.gaussianApprox();
        nR[i] = rng.gaussianApprox();
    }

    std::vector<float> outL(n, 0.0f), outR(n, 0.0f);
    CytomicSVF lowL, lowR, wispL, wispR;
    for (int i = -pre; i < n; ++i) {
        int idx = (i + n) % n;
        float tNorm = static_cast<float>(idx) / static_cast<float>(n);
        float fcL = 205.0f + 85.0f * std::sin(kTwoPi * 1.0f * tNorm + 0.5f);
        float fcR = 218.0f + 85.0f * std::sin(kTwoPi * 1.0f * tNorm + 2.0f);
        float modL = 0.80f + 0.20f * std::sin(kTwoPi * 2.0f * tNorm);
        float modR = 0.80f + 0.20f * std::sin(kTwoPi * 2.0f * tNorm + 1.4f);

        float coldL = lowL.process(nL[idx], fcL, 2.6f).low * 0.72f;
        float coldR = lowR.process(nR[idx], fcR, 2.6f).low * 0.72f;
        float iceL = wispL.process(nL[idx], 2350.0f, 1.4f).band * 0.16f;
        float iceR = wispR.process(nR[idx], 2420.0f, 1.4f).band * 0.16f;

        if (i >= 0) {
            outL[i] = (coldL + iceL) * modL;
            outR[i] = (coldR + iceR) * modR;
        }
    }

    auto clip = std::make_shared<AudioClip>();
    AudioClip::Frame frame;
    writeStereo16Samples(frame, outL, outR, 0.42f);
    clip->add(std::move(frame));
    return clip;
}

std::shared_ptr<AudioClip> buildThunderCue(int variant) {
    const int n = WeatherAudio::kThunderFrames;
    SplitMixRng rng(0x5448554E44455231ULL + static_cast<uint64_t>(variant) * 97ULL);
    std::vector<float> outL(n, 0.0f), outR(n, 0.0f);
    CytomicSVF crackL, crackR, boomL, boomR;

    const float crackWeight = (variant == 0) ? 1.0f : ((variant == 1) ? 0.55f : 0.20f);
    const float boomFc = (variant == 0) ? 115.0f : ((variant == 1) ? 95.0f : 72.0f);
    const float peakTime = (variant == 0) ? 0.08f : ((variant == 1) ? 0.16f : 0.30f);

    for (int i = 0; i < n; ++i) {
        float t = static_cast<float>(i) / static_cast<float>(WeatherAudio::kSampleRate);
        float wL = rng.gaussianApprox();
        float wR = rng.gaussianApprox();

        float atk = std::clamp(t / std::max(peakTime, 0.01f), 0.0f, 1.0f);
        float crackEnv = crackWeight * atk * std::exp(-t * 9.5f);
        float bodyEnv = atk * (0.70f * std::exp(-t * 1.15f) + 0.45f * std::exp(-std::max(t - 0.52f, 0.0f) * 1.45f) * (t > 0.48f ? 1.0f : 0.0f));
        float endFade = std::clamp((4.48f - t) / 0.35f, 0.0f, 1.0f);

        float crL = crackL.process(wL, 1250.0f, 0.75f).band * crackEnv;
        float crR = crackR.process(wR, 1320.0f, 0.75f).band * crackEnv;
        float bmL = boomL.process(wL, boomFc + 35.0f * std::exp(-t * 1.8f), 0.90f).low * bodyEnv;
        float bmR = boomR.process(wR, boomFc + 32.0f * std::exp(-t * 1.8f), 0.90f).low * bodyEnv;

        outL[i] = (crL * 0.75f + bmL * 1.35f) * endFade;
        outR[i] = (crR * 0.75f + bmR * 1.35f) * endFade;
    }

    // Subtle stereo canyon delay tap (~210 ms L->R, 340 ms R->L).
    const int d1 = static_cast<int>(0.21f * WeatherAudio::kSampleRate);
    const int d2 = static_cast<int>(0.34f * WeatherAudio::kSampleRate);
    for (int i = n - 1; i >= 0; --i) {
        if (i >= d1) {
            outR[i] += outL[i - d1] * 0.34f;
        }
        if (i >= d2) {
            outL[i] += outR[i - d2] * 0.24f;
        }
    }

    auto clip = std::make_shared<AudioClip>();
    AudioClip::Frame frame;
    writeStereo16Samples(frame, outL, outR, 0.85f);
    clip->add(std::move(frame));
    return clip;
}

} // namespace

WeatherAudio::WeatherAudio(AudioServices &audioSvc, resource::ResourceServices &resourceSvc) :
    _audioSvc(audioSvc),
    _resourceSvc(resourceSvc) {
}

WeatherAudio::~WeatherAudio() {
    stopAll();
}

const char *WeatherAudio::stemResRef(WeatherStem stem) {
    switch (stem) {
    case WeatherStem::Rain:
        return "wx_rain_loop";
    case WeatherStem::Storm:
        return "wx_storm_loop";
    case WeatherStem::Wind:
        return "wx_wind_loop";
    case WeatherStem::Sandstorm:
        return "wx_sandstorm_loop";
    case WeatherStem::Snow:
        return "wx_snow_loop";
    default:
        return "wx_wind_loop";
    }
}

const char *WeatherAudio::thunderResRef(int variantIndex) {
    switch (variantIndex % 3) {
    case 0:
        return "wx_thunder_01";
    case 1:
        return "wx_thunder_02";
    default:
        return "wx_thunder_03";
    }
}

std::shared_ptr<AudioClip> WeatherAudio::synthesizeClip(const std::string &resRef) {
    if (resRef == "wx_rain_loop") {
        return buildRainLoop();
    }
    if (resRef == "wx_storm_loop") {
        return buildStormLoop();
    }
    if (resRef == "wx_wind_loop") {
        return buildWindLoop();
    }
    if (resRef == "wx_sandstorm_loop") {
        return buildSandstormLoop();
    }
    if (resRef == "wx_snow_loop") {
        return buildSnowLoop();
    }
    if (resRef == "wx_thunder_01") {
        return buildThunderCue(0);
    }
    if (resRef == "wx_thunder_02") {
        return buildThunderCue(1);
    }
    if (resRef == "wx_thunder_03") {
        return buildThunderCue(2);
    }
    return nullptr;
}

std::shared_ptr<AudioClip> WeatherAudio::resolveClip(const std::string &resRef) {
    auto it = _clipCache.find(resRef);
    if (it != _clipCache.end()) {
        return it->second;
    }
    std::shared_ptr<AudioClip> clip = _resourceSvc.audioClips.get(resRef);
    if (!clip) {
        clip = synthesizeClip(resRef);
    }
    if (clip) {
        _clipCache.emplace(resRef, clip);
    }
    return clip;
}

void WeatherAudio::setEnabled(bool enabled) {
    _enabled = enabled;
    if (!enabled) {
        stopAll();
    }
}

void WeatherAudio::stopAll() {
    for (auto &stem : _stems) {
        if (stem.source) {
            stem.source->stop();
            stem.source.reset();
        }
        stem.currentGain = 0.0f;
        stem.targetGain = 0.0f;
    }
    for (auto &src : _activeThunder) {
        if (src) {
            src->stop();
        }
    }
    _activeThunder.clear();
    _lastActive = false;
    _prevLightningFlash = 0.0f;
    _thunderCooldown = 0.0f;
}

void WeatherAudio::computeTargetGains(const WeatherAudioInput &input) {
    for (auto &stem : _stems) {
        stem.targetGain = 0.0f;
    }
    if (!_enabled || !input.outdoorActive || !input.simulationRunning) {
        return;
    }

    float scale = std::clamp(input.ambientScale, 0.0f, 1.0f);
    float hiDuck = glm::mix(0.32f, 1.0f, scale);
    float loDuck = glm::mix(0.58f, 1.0f, scale);
    float precip = std::clamp(input.precipIntensity, 0.0f, 1.0f);
    float overcast = std::clamp(input.overcast, 0.0f, 1.0f);

    if (input.precipType > 0.5f && input.precipType < 1.5f) {
        _stems[static_cast<size_t>(WeatherStem::Rain)].targetGain = std::clamp(precip * 0.72f, 0.0f, 0.72f) * hiDuck;
        _stems[static_cast<size_t>(WeatherStem::Storm)].targetGain = std::clamp((precip - 0.55f) * 1.45f, 0.0f, 0.68f) * loDuck;
        _stems[static_cast<size_t>(WeatherStem::Wind)].targetGain = std::clamp(overcast * 0.30f + std::max(input.windScale - 1.0f, 0.0f) * 0.22f, 0.0f, 0.50f) * loDuck;
    } else if (input.precipType >= 1.5f && input.precipType < 2.5f) {
        _stems[static_cast<size_t>(WeatherStem::Sandstorm)].targetGain = std::clamp(precip * 0.68f, 0.0f, 0.68f) * hiDuck;
        _stems[static_cast<size_t>(WeatherStem::Wind)].targetGain = std::clamp(precip * 0.38f, 0.0f, 0.42f) * loDuck;
    } else if (input.precipType >= 2.5f) {
        _stems[static_cast<size_t>(WeatherStem::Snow)].targetGain = std::clamp(precip * 0.58f, 0.0f, 0.58f) * hiDuck;
        _stems[static_cast<size_t>(WeatherStem::Wind)].targetGain = std::clamp(0.20f + precip * 0.30f, 0.0f, 0.48f) * loDuck;
    } else if (overcast > 0.25f) {
        _stems[static_cast<size_t>(WeatherStem::Wind)].targetGain = std::clamp(overcast * 0.34f, 0.0f, 0.34f) * loDuck;
    }
}

void WeatherAudio::updateStemSource(WeatherStem stemEnum, float rate) {
    auto &stem = _stems[static_cast<size_t>(stemEnum)];
    if (stem.currentGain < stem.targetGain) {
        stem.currentGain = std::min(stem.targetGain, stem.currentGain + rate);
    } else {
        stem.currentGain = std::max(stem.targetGain, stem.currentGain - rate);
    }

    if (stem.targetGain > 0.005f) {
        if (!stem.source || !stem.source->isPlaying()) {
            if (auto clip = resolveClip(stemResRef(stemEnum))) {
                stem.source = _audioSvc.mixer.play(std::move(clip), AudioType::Sound, 1.0f, /*loop=*/true);
            }
        }
        if (stem.source) {
            stem.source->setGainFactor(stem.currentGain);
        }
    } else if (stem.source) {
        if (stem.currentGain <= 0.001f) {
            stem.source->stop();
            stem.source.reset();
            stem.currentGain = 0.0f;
        } else {
            stem.source->setGainFactor(stem.currentGain);
        }
    }
}

void WeatherAudio::triggerThunder(float ambientScale) {
    const char *resRef = thunderResRef(_nextThunderVariant);
    _nextThunderVariant = (_nextThunderVariant + 1) % 3;
    if (auto clip = resolveClip(resRef)) {
        float gain = glm::mix(0.55f, 0.92f, std::clamp(ambientScale, 0.0f, 1.0f));
        if (auto src = _audioSvc.mixer.play(std::move(clip), AudioType::Sound, gain, /*loop=*/false)) {
            _activeThunder.push_back(std::move(src));
            ++_thunderCount;
        }
    }
    _thunderCooldown = 3.5f;
}

void WeatherAudio::update(float dt, const WeatherAudioInput &input) {
    float clampedDt = std::clamp(dt, 0.0f, 0.25f);
    _lastAmbientScale = std::clamp(input.ambientScale, 0.0f, 1.0f);
    if (!input.mode.empty()) {
        _lastMode = input.mode;
    }
    _lastProfile = input.profile;

    _activeThunder.erase(
        std::remove_if(_activeThunder.begin(), _activeThunder.end(), [](const auto &s) {
            return !s || !s->isPlaying();
        }),
        _activeThunder.end());

    _thunderCooldown = std::max(0.0f, _thunderCooldown - clampedDt);

    computeTargetGains(input);
    float maxTarget = 0.0f;
    for (const auto &stem : _stems) {
        maxTarget = std::max(maxTarget, stem.targetGain);
    }
    _lastActive = _enabled && input.outdoorActive && input.simulationRunning && maxTarget > 0.005f;

    float rate = 0.85f * clampedDt;
    for (int i = 0; i < static_cast<int>(WeatherStem::Count); ++i) {
        auto stemEnum = static_cast<WeatherStem>(i);
        auto &stem = _stems[i];
        // Avoid touching AudioMixer/AudioClips when both current and target gains are zero.
        if (stem.currentGain <= 0.0f && stem.targetGain <= 0.005f && !stem.source) {
            continue;
        }
        updateStemSource(stemEnum, rate);
    }

    if (_enabled && input.outdoorActive && input.simulationRunning &&
        input.lightningFlash >= 0.55f && _prevLightningFlash < 0.55f && _thunderCooldown <= 0.0f) {
        triggerThunder(_lastAmbientScale);
    }
    _prevLightningFlash = input.lightningFlash;
}

float WeatherAudio::stemGain(WeatherStem stem) const {
    return _stems[static_cast<size_t>(stem)].currentGain;
}

int WeatherAudio::playingSourceCount() const {
    int count = 0;
    for (const auto &stem : _stems) {
        if (stem.source && stem.source->isPlaying()) {
            ++count;
        }
    }
    for (const auto &src : _activeThunder) {
        if (src && src->isPlaying()) {
            ++count;
        }
    }
    return count;
}

int WeatherAudio::exportWavPreviews(const std::filesystem::path &dir) {
    std::filesystem::create_directories(dir);
    int written = 0;
    const char *names[] {
        "wx_rain_loop",
        "wx_storm_loop",
        "wx_wind_loop",
        "wx_sandstorm_loop",
        "wx_snow_loop",
        "wx_thunder_01"};
    for (const char *name : names) {
        if (auto clip = synthesizeClip(name)) {
            writeWavFile(dir / (std::string(name) + ".wav"), *clip);
            ++written;
        }
    }
    return written;
}

std::string WeatherAudio::statsJson() const {
    boost::json::object stems;
    stems["rain"] = stemGain(WeatherStem::Rain);
    stems["storm"] = stemGain(WeatherStem::Storm);
    stems["wind"] = stemGain(WeatherStem::Wind);
    stems["sandstorm"] = stemGain(WeatherStem::Sandstorm);
    stems["snow"] = stemGain(WeatherStem::Snow);

    boost::json::object obj;
    obj["enabled"] = _enabled;
    obj["active"] = _lastActive;
    obj["mode"] = _lastMode;
    obj["profile"] = _lastProfile;
    obj["ambient_scale"] = _lastAmbientScale;
    obj["playing_sources"] = playingSourceCount();
    obj["thunder_count"] = _thunderCount;
    obj["stems"] = std::move(stems);
    return boost::json::serialize(obj);
}

} // namespace scene

} // namespace reone

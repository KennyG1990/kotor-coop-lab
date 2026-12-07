/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/darksidecorrupt.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "reone/graphics/texture.h"
#include "reone/graphics/types.h"

namespace reone {

namespace game {

namespace {

float clamp01(float v) {
    return std::max(0.0f, std::min(1.0f, v));
}

float mixf(float a, float b, float t) {
    return a + (b - a) * clamp01(t);
}

glm::vec3 mix3(const glm::vec3 &a, const glm::vec3 &b, float t) {
    float k = clamp01(t);
    return a * (1.0f - k) + b * k;
}

float smoothstepf(float edge0, float edge1, float x) {
    float t = clamp01((x - edge0) / std::max(edge1 - edge0, 1e-5f));
    return t * t * (3.0f - 2.0f * t);
}

void rgbToHsv(const glm::vec3 &c, float &hDeg, float &s, float &v) {
    float mx = std::max({c.r, c.g, c.b});
    float mn = std::min({c.r, c.g, c.b});
    float d = mx - mn;
    v = mx;
    s = (mx > 1e-5f) ? (d / mx) : 0.0f;
    if (d <= 1e-5f) {
        hDeg = 0.0f;
        return;
    }
    if (mx == c.r) {
        hDeg = 60.0f * std::fmod(((c.g - c.b) / d) + 6.0f, 6.0f);
    } else if (mx == c.g) {
        hDeg = 60.0f * (((c.b - c.r) / d) + 2.0f);
    } else {
        hDeg = 60.0f * (((c.r - c.g) / d) + 4.0f);
    }
}

glm::vec3 hsvToRgb(float hDeg, float s, float v) {
    float h = std::fmod(hDeg, 360.0f);
    if (h < 0.0f) {
        h += 360.0f;
    }
    float c = clamp01(s) * clamp01(v);
    float x = c * (1.0f - std::fabs(std::fmod(h / 60.0f, 2.0f) - 1.0f));
    float m = clamp01(v) - c;
    glm::vec3 r(0.0f);
    if (h < 60.0f) r = {c, x, 0.0f};
    else if (h < 120.0f) r = {x, c, 0.0f};
    else if (h < 180.0f) r = {0.0f, c, x};
    else if (h < 240.0f) r = {0.0f, x, c};
    else if (h < 300.0f) r = {x, 0.0f, c};
    else r = {c, 0.0f, x};
    return r + glm::vec3(m);
}

float shortestHueBlendDeg(float h0, float h1, float t) {
    float diff = std::fmod(h1 - h0 + 540.0f, 360.0f) - 180.0f;
    float out = std::fmod(h0 + diff * clamp01(t) + 360.0f, 360.0f);
    return out;
}

float hash2d(int x, int y) {
    uint32_t n = static_cast<uint32_t>(x) * 374761393u + static_cast<uint32_t>(y) * 668265263u + 1442695041u;
    n = (n ^ (n >> 13)) * 1274126177u;
    n ^= (n >> 16);
    return static_cast<float>(n & 0xFFFFu) / 65535.0f;
}

float valueNoise(float x, float y) {
    int xi = static_cast<int>(std::floor(x));
    int yi = static_cast<int>(std::floor(y));
    float xf = x - static_cast<float>(xi);
    float yf = y - static_cast<float>(yi);
    float u = xf * xf * (3.0f - 2.0f * xf);
    float v = yf * yf * (3.0f - 2.0f * yf);
    float a = hash2d(xi, yi);
    float b = hash2d(xi + 1, yi);
    float c = hash2d(xi, yi + 1);
    float d = hash2d(xi + 1, yi + 1);
    return mixf(mixf(a, b, u), mixf(c, d, u), v);
}

float ridgedCapillaryVeins(float u, float v, int stage, uint8_t accentVariant) {
    if (stage < 2) {
        return 0.0f;
    }
    float seedShift = static_cast<float>(accentVariant) * 3.17f;
    float wx = u * 11.0f + valueNoise(u * 6.5f + seedShift, v * 6.5f) * 2.1f;
    float wy = v * 11.0f + valueNoise(u * 6.5f + 4.3f, v * 6.5f + seedShift) * 2.1f;
    float r1 = 1.0f - std::fabs(2.0f * valueNoise(wx * 1.4f, wy * 1.4f) - 1.0f);
    float r2 = 1.0f - std::fabs(2.0f * valueNoise(wx * 2.9f + 7.1f, wy * 2.9f + 2.7f) - 1.0f);
    float web = std::pow(clamp01(r1), 7.5f) * 0.72f + std::pow(clamp01(r2), 9.0f) * 0.52f;
    float stageOpacity = (stage == 2) ? 0.22f : (stage == 3) ? 0.44f : 0.68f;
    return clamp01(web) * stageOpacity;
}

float organicMaskWeight(const SpeciesSpec &spec, float hDeg, float s, float v) {
    if (v < 0.14f) {
        return 0.0f; // deep crevices, eyebrows, Bao-Dur tattoos, hair roots
    }
    // Bright near-achromatic highlights are typically teeth or metal buckles/headbands
    if (v > 0.78f && s < 0.13f) {
        return 0.0f;
    }
    if (spec.darkSideMode == DarkSideMode::FurredDarkPelt) {
        // Wookiee/Cathar fur retains tone across lower saturation browns/greys; guard bright chrome buckles
        if (s < 0.11f && v > 0.62f) {
            return 0.0f;
        }
        return smoothstepf(0.14f, 0.24f, v);
    }
    if (spec.darkSideMode == DarkSideMode::MaskedWeathering) {
        return smoothstepf(0.14f, 0.26f, v);
    }
    // Twi'lek silver headband / metallic trinkets have very low saturation across medium luminance
    if (spec.id == "twilek" && s < 0.16f && v > 0.28f) {
        return 0.0f;
    }
    // Devaronian horns & eyebrows are dark charcoal
    if (spec.id == "devaronian" && v < 0.24f) {
        return 0.0f;
    }
    // Miraluka Visas crimson trim/scarf vs warm facial skin
    if (spec.id == "miraluka" && (hDeg < 10.0f || hDeg > 335.0f) && v < 0.40f && s > 0.45f) {
        return 0.0f;
    }
    // Duros eyes are crimson-red texels inside N_Duros01's head mesh without separate eye submeshes
    if (spec.id == "duros" && (hDeg <= 22.0f || hDeg >= 338.0f) && s > 0.44f && v > 0.22f) {
        return 0.0f;
    }
    if (spec.id == "zabrak") {
        // Bao-Dur's neutral skin has low base chroma (s ~ 0.05..0.12); preserve dark facial tattoos (v < 0.14)
        // while giving full mask weight across lit skin so crimson/ochre/obsidian palettes read vividly.
        if (v < 0.14f) {
            return 0.0f;
        }
        return smoothstepf(0.14f, 0.22f, v) * smoothstepf(0.02f, 0.06f, s);
    }
    // For organic skin meshes, require subtle chroma OR authored skin range
    float satW = spec.authoredDarkBase ? smoothstepf(0.05f, 0.16f, s) : smoothstepf(0.08f, 0.20f, s);
    return satW * smoothstepf(0.14f, 0.24f, v);
}

const SpeciesPalette &pickPalette(const SpeciesSpec &spec, uint8_t skinVariant) {
    static const SpeciesPalette kDefault;
    if (spec.palettes.empty()) {
        return kDefault;
    }
    size_t idx = static_cast<size_t>(skinVariant) % spec.palettes.size();
    return spec.palettes[idx];
}

ByteBuffer decodeDxtRgba8(const ByteBuffer &blocks, int width, int height, bool dxt5) {
    ByteBuffer out(static_cast<size_t>(width) * height * 4, 0);
    int bw = (width + 3) / 4;
    int bh = (height + 3) / 4;
    size_t blockSize = dxt5 ? 16 : 8;
    auto rgb565 = [](uint16_t c, uint8_t *rgb) {
        rgb[0] = static_cast<uint8_t>(((c >> 11) & 31) * 255 / 31);
        rgb[1] = static_cast<uint8_t>(((c >> 5) & 63) * 255 / 63);
        rgb[2] = static_cast<uint8_t>((c & 31) * 255 / 31);
    };
    for (int by = 0; by < bh; ++by) {
        for (int bx = 0; bx < bw; ++bx) {
            size_t offset = (static_cast<size_t>(by) * bw + bx) * blockSize;
            if (offset + blockSize > blocks.size()) {
                return out;
            }
            const auto *b = reinterpret_cast<const uint8_t *>(blocks.data()) + offset;
            uint8_t alpha[8] {};
            uint64_t alphaBits = 0;
            if (dxt5) {
                alpha[0] = b[0];
                alpha[1] = b[1];
                for (int i = 0; i < 6; ++i) {
                    alphaBits |= static_cast<uint64_t>(b[2 + i]) << (8 * i);
                }
                if (alpha[0] > alpha[1]) {
                    for (int i = 1; i < 7; ++i) {
                        alpha[1 + i] = static_cast<uint8_t>(((7 - i) * alpha[0] + i * alpha[1]) / 7);
                    }
                } else {
                    for (int i = 1; i < 5; ++i) {
                        alpha[1 + i] = static_cast<uint8_t>(((5 - i) * alpha[0] + i * alpha[1]) / 5);
                    }
                    alpha[6] = 0;
                    alpha[7] = 255;
                }
                b += 8;
            }
            uint16_t c0 = static_cast<uint16_t>(b[0] | (b[1] << 8));
            uint16_t c1 = static_cast<uint16_t>(b[2] | (b[3] << 8));
            uint8_t col[4][4];
            rgb565(c0, col[0]);
            rgb565(c1, col[1]);
            col[0][3] = col[1][3] = col[2][3] = 255;
            col[3][3] = 255;
            bool fourColors = dxt5 || c0 > c1;
            for (int k = 0; k < 3; ++k) {
                if (fourColors) {
                    col[2][k] = static_cast<uint8_t>((2 * col[0][k] + col[1][k]) / 3);
                    col[3][k] = static_cast<uint8_t>((col[0][k] + 2 * col[1][k]) / 3);
                } else {
                    col[2][k] = static_cast<uint8_t>((col[0][k] + col[1][k]) / 2);
                    col[3][k] = 0;
                }
            }
            if (!fourColors) {
                col[3][3] = 0;
            }
            uint32_t bits = b[4] | (b[5] << 8) | (b[6] << 16) | (static_cast<uint32_t>(b[7]) << 24);
            for (int py = 0; py < 4; ++py) {
                for (int px = 0; px < 4; ++px) {
                    int x = bx * 4 + px;
                    int y = by * 4 + py;
                    if (x >= width || y >= height) {
                        continue;
                    }
                    int idx = (bits >> (2 * (py * 4 + px))) & 3;
                    uint8_t *o = reinterpret_cast<uint8_t *>(out.data()) + (static_cast<size_t>(y) * width + x) * 4;
                    o[0] = col[idx][0];
                    o[1] = col[idx][1];
                    o[2] = col[idx][2];
                    o[3] = dxt5 ? alpha[(alphaBits >> (3 * (py * 4 + px))) & 7] : col[idx][3];
                }
            }
        }
    }
    return out;
}

} // namespace

void transformSpeciesAndDarkSideRgba(
    std::vector<uint8_t> &rgba,
    int width,
    int height,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored) {
    if (width <= 0 || height <= 0 || rgba.size() < static_cast<size_t>(width) * height * 4) {
        return;
    }
    int stage = std::clamp(darkSideStage, 0, 4);
    float s = static_cast<float>(stage) / 4.0f;
    const SpeciesPalette &pal = pickPalette(spec, skinVariant);

    // Pure vanilla human on natural default skin with authored D1..D base needs zero synthetic modification
    if (spec.id == "human" && skinVariant == 0 && (stage == 0 || baseAlreadyDarkAuthored)) {
        return;
    }

    for (int y = 0; y < height; ++y) {
        float fy = (static_cast<float>(y) + 0.5f) / static_cast<float>(height);
        for (int x = 0; x < width; ++x) {
            float fx = (static_cast<float>(x) + 0.5f) / static_cast<float>(width);
            size_t idx = (static_cast<size_t>(y) * width + x) * 4;
            glm::vec3 rgb(
                static_cast<float>(rgba[idx + 0]) / 255.0f,
                static_cast<float>(rgba[idx + 1]) / 255.0f,
                static_cast<float>(rgba[idx + 2]) / 255.0f);

            if (region == CorruptionRegion::Eyelid) {
                if (stage > 0) {
                    rgb *= mix3(glm::vec3(1.0f), glm::vec3(0.46f, 0.40f, 0.50f), s);
                }
            } else if (region == CorruptionRegion::Eyeball) {
                float lum = 0.299f * rgb.r + 0.587f * rgb.g + 0.114f * rgb.b;
                float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
                rgbToHsv(rgb, hDeg, sat, val);
                if (lum >= 0.10f) {
                    if (lum > 0.62f && sat < 0.24f) {
                        if (stage > 0) {
                            rgb *= mix3(glm::vec3(1.0f), glm::vec3(0.76f, 0.72f, 0.74f), s);
                        }
                    } else {
                        // Iris pixels: preserve shading while applying Chiss neutral red or Sith sulfur-amber glow
                        glm::vec3 targetIris = pal.eyeTint;
                        float eyeBlend = 0.0f;
                        if (stage >= 2) {
                            if (stage >= 4 && !pal.forceNeutralEyeTint && spec.id != "zabrak") {
                                targetIris = mix3(pal.eyeTint, glm::vec3(0.92f, 0.36f, 0.08f), 0.72f);
                            } else if (stage >= 4 && (pal.forceNeutralEyeTint || spec.id == "zabrak")) {
                                targetIris = glm::vec3(0.86f, 0.14f, 0.10f);
                            }
                            eyeBlend = (stage == 2) ? 0.55f : (stage == 3) ? 0.80f : 0.96f;
                        } else if (pal.forceNeutralEyeTint) {
                            eyeBlend = 0.88f;
                        }
                        if (eyeBlend > 0.0f) {
                            float shade = clamp01((lum - 0.08f) / 0.36f) * 0.55f + 0.55f;
                            rgb = mix3(rgb, targetIris * shade, eyeBlend);
                        }
                    }
                }
            } else {
                float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
                rgbToHsv(rgb, hDeg, sat, val);
                float mask = organicMaskWeight(spec, hDeg, sat, val);
                if (region == CorruptionRegion::Portrait) {
                    float dx = (fx - 0.5f) * 2.0f;
                    float dy = (fy - 0.48f) * 2.0f;
                    float vignette = 1.0f - smoothstepf(0.45f, 1.08f, std::sqrt(dx * dx + dy * dy));
                    mask *= vignette;
                }
                if (mask > 0.01f) {
                    float nh = hDeg;
                    float ns = sat;
                    float nv = val;

                    // 1. Apply species / skinVariant palette shift (unless neutral baseline hueBlend==0)
                    if (pal.hueBlend > 0.001f || std::fabs(pal.satScale - 1.0f) > 0.001f || std::fabs(pal.valScale - 1.0f) > 0.001f) {
                        nh = shortestHueBlendDeg(nh, pal.targetHueDeg, pal.hueBlend * mask);
                        float targetSat = clamp01(ns * pal.satScale);
                        if (pal.hueBlend > 0.35f && pal.satScale > 0.75f) {
                            targetSat = std::max(targetSat, std::min(0.84f, 0.50f * pal.satScale));
                        }
                        ns = clamp01(mixf(ns, targetSat, mask));
                        nv = clamp01(nv * mixf(1.0f, pal.valScale, mask));
                    }

                    // 2. Apply species-aware Dark Side corruption
                    if (stage > 0) {
                        if (baseAlreadyDarkAuthored) {
                            // BioWare/Obsidian hand-painted veins are already baked in; apply subtle extra pallor on tinted near-humans
                            ns *= (1.0f - 0.25f * s * mask);
                        } else if (spec.darkSideMode == DarkSideMode::FurredDarkPelt) {
                            // Hanharr/Dark Cathar matted fur: desaturate + darken instead of bleaching
                            ns *= (1.0f - 0.58f * s * mask);
                            nv *= (1.0f - 0.34f * s * mask);
                        } else if (spec.darkSideMode == DarkSideMode::MaskedWeathering) {
                            ns *= (1.0f - 0.35f * s * mask);
                            nv *= (1.0f - 0.20f * s * mask);
                        } else {
                            // BioWare PFHA01-calibrated chroma drain + pale cold ash lift + fine capillary vein network
                            float drain = (spec.id == "devaronian") ? 0.82f : 0.62f;
                            ns *= (1.0f - drain * s * mask);
                            if (spec.id == "devaronian" && stage >= 3) {
                                nh = shortestHueBlendDeg(nh, 220.0f, 0.25f * s * mask);
                            }
                            float liftedV = std::min(nv + 0.15f, 0.80f);
                            nv = mixf(nv, liftedV, 0.55f * s * mask);
                        }
                    }

                    rgb = hsvToRgb(nh, ns, nv);

                    if (stage >= 2 && !baseAlreadyDarkAuthored &&
                        (spec.darkSideMode == DarkSideMode::ProceduralSkin || spec.darkSideMode == DarkSideMode::AuthoredBaseTint) &&
                        region != CorruptionRegion::Portrait) {
                        float vein = ridgedCapillaryVeins(fx, fy, stage, accentVariant) * mask;
                        if (vein > 0.005f) {
                            rgb = mix3(rgb, pal.veinColor * (0.65f + 0.55f * nv), vein);
                        }
                    }
                }
            }

            rgba[idx + 0] = static_cast<uint8_t>(std::lround(clamp01(rgb.r) * 255.0f));
            rgba[idx + 1] = static_cast<uint8_t>(std::lround(clamp01(rgb.g) * 255.0f));
            rgba[idx + 2] = static_cast<uint8_t>(std::lround(clamp01(rgb.b) * 255.0f));
        }
    }
}

std::shared_ptr<graphics::Texture> synthesizeSpeciesTexture(
    const graphics::Texture &source,
    const std::string &syntheticName,
    const SpeciesSpec &spec,
    uint8_t skinVariant,
    uint8_t accentVariant,
    int darkSideStage,
    CorruptionRegion region,
    bool baseAlreadyDarkAuthored) {
    int w = source.width();
    int h = source.height();
    if (!source.is2D() || w <= 0 || h <= 0 || source.layers().empty() || !source.layers()[0].pixels) {
        return nullptr;
    }

    const ByteBuffer &srcBytes = *source.layers()[0].pixels;
    graphics::PixelFormat fmt = source.pixelFormat();
    std::vector<uint8_t> rgba(static_cast<size_t>(w) * h * 4, 255);

    if (fmt == graphics::PixelFormat::DXT1 || fmt == graphics::PixelFormat::DXT5) {
        ByteBuffer decoded = decodeDxtRgba8(srcBytes, w, h, fmt == graphics::PixelFormat::DXT5);
        std::memcpy(rgba.data(), decoded.data(), std::min(rgba.size(), decoded.size()));
    } else if (fmt == graphics::PixelFormat::RGBA8 || fmt == graphics::PixelFormat::BGRA8) {
        bool swapRb = (fmt == graphics::PixelFormat::BGRA8);
        size_t pxCount = static_cast<size_t>(w) * h;
        if (srcBytes.size() < pxCount * 4) {
            return nullptr;
        }
        const auto *p = reinterpret_cast<const uint8_t *>(srcBytes.data());
        for (size_t i = 0; i < pxCount; ++i) {
            rgba[i * 4 + 0] = swapRb ? p[i * 4 + 2] : p[i * 4 + 0];
            rgba[i * 4 + 1] = p[i * 4 + 1];
            rgba[i * 4 + 2] = swapRb ? p[i * 4 + 0] : p[i * 4 + 2];
            rgba[i * 4 + 3] = p[i * 4 + 3];
        }
    } else if (fmt == graphics::PixelFormat::RGB8 || fmt == graphics::PixelFormat::BGR8) {
        bool swapRb = (fmt == graphics::PixelFormat::BGR8);
        size_t pxCount = static_cast<size_t>(w) * h;
        if (srcBytes.size() < pxCount * 3) {
            return nullptr;
        }
        const auto *p = reinterpret_cast<const uint8_t *>(srcBytes.data());
        for (size_t i = 0; i < pxCount; ++i) {
            rgba[i * 4 + 0] = swapRb ? p[i * 3 + 2] : p[i * 3 + 0];
            rgba[i * 4 + 1] = p[i * 3 + 1];
            rgba[i * 4 + 2] = swapRb ? p[i * 3 + 0] : p[i * 3 + 2];
            rgba[i * 4 + 3] = 255;
        }
    } else {
        return nullptr;
    }

    transformSpeciesAndDarkSideRgba(
        rgba,
        w,
        h,
        spec,
        skinVariant,
        accentVariant,
        darkSideStage,
        region,
        baseAlreadyDarkAuthored);

    graphics::Texture::Properties props;
    if (region == CorruptionRegion::Portrait) {
        props.minFilter = graphics::Texture::Filtering::Linear;
        props.magFilter = graphics::Texture::Filtering::Linear;
        props.wrap = graphics::Texture::Wrapping::ClampToEdge;
    } else {
        props.minFilter = graphics::Texture::Filtering::LinearMipmapLinear;
        props.magFilter = graphics::Texture::Filtering::Linear;
        props.wrap = graphics::Texture::Wrapping::Repeat;
    }

    auto outBuf = std::make_shared<ByteBuffer>(rgba.begin(), rgba.end());
    auto outTex = std::make_shared<graphics::Texture>(syntheticName, source.type(), props);
    outTex->setFeatures(source.features());
    outTex->setPixels(w, h, graphics::PixelFormat::RGBA8, graphics::Texture::Layer {std::move(outBuf)});
    if (source.nameGL() != 0) {
        outTex->init();
    }
    return outTex;
}

} // namespace game

} // namespace reone

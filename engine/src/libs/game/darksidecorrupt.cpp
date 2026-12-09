/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/darksidecorrupt.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "reone/graphics/texture.h"
#include "reone/graphics/textureutil.h"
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

float lumaOf(const glm::vec3 &c) {
    return 0.299f * c.r + 0.587f * c.g + 0.114f * c.b;
}

glm::vec3 clipColor(glm::vec3 c) {
    float l = lumaOf(c);
    float mn = std::min({c.r, c.g, c.b});
    float mx = std::max({c.r, c.g, c.b});
    if (mn < 0.0f) {
        float denom = std::max(l - mn, 1e-5f);
        c = glm::vec3(l) + (c - glm::vec3(l)) * (l / denom);
    }
    if (mx > 1.0f) {
        float denom = std::max(mx - l, 1e-5f);
        c = glm::vec3(l) + (c - glm::vec3(l)) * ((1.0f - l) / denom);
    }
    return glm::vec3(clamp01(c.r), clamp01(c.g), clamp01(c.b));
}

glm::vec3 setLum(const glm::vec3 &c, float targetL) {
    float d = targetL - lumaOf(c);
    return clipColor(c + glm::vec3(d));
}

float organicMaskWeight(const SpeciesSpec &spec, float hDeg, float s, float v, float lum, bool baseAlreadyDarkAuthored) {
    // Smooth fade out for pitch black hair roots / deep shadow crevices without a hard lip/stubble cutoff
    float lumW = smoothstepf(0.06f, 0.16f, lum);
    if (lumW <= 0.001f) {
        return 0.0f;
    }
    // Protect teeth & bright near-achromatic ocular/metal specular highlights
    float teethW = 1.0f - smoothstepf(0.76f, 0.88f, lum) * (1.0f - smoothstepf(0.06f, 0.14f, s));
    if (spec.darkSideMode == DarkSideMode::FurredDarkPelt) {
        if (s < 0.11f && v > 0.62f) {
            return 0.0f;
        }
        return lumW * teethW;
    }
    if (spec.darkSideMode == DarkSideMode::MaskedWeathering) {
        return smoothstepf(0.10f, 0.22f, lum) * teethW;
    }
    // Twi'lek silver headband / metallic trinkets have very low saturation across medium/high luminance
    if (spec.id == "twilek" && lum > 0.24f) {
        return lumW * teethW * smoothstepf(0.10f, 0.20f, s);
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
        // Bao-Dur's dark facial tattoos stay protected below v=0.14 while lit skin tints vividly
        if (v < 0.14f) {
            return 0.0f;
        }
        return smoothstepf(0.14f, 0.22f, v) * smoothstepf(0.02f, 0.06f, s) * teethW;
    }
    // BioWare/Obsidian Dark Side textures drain pale cheeks and hand-painted veins to low chroma (0.02..0.22);
    // give full mask weight across them so tinted Chiss/Mirialan Dark Side bases shift uniformly.
    float satW = baseAlreadyDarkAuthored ? 1.0f : smoothstepf(0.02f, 0.10f, s);
    return lumW * teethW * satW;
}

glm::vec3 recolorSkinPixel(
    const glm::vec3 &rgb,
    const SpeciesSpec &spec,
    const SpeciesPalette &pal,
    int stage,
    bool baseAlreadyDarkAuthored,
    float mask) {
    if (mask <= 0.005f) {
        return rgb;
    }
    if (pal.hueBlend <= 0.001f && std::fabs(pal.satScale - 1.0f) <= 0.001f && std::fabs(pal.valScale - 1.0f) <= 0.001f) {
        return rgb;
    }
    float lum = lumaOf(rgb);
    float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
    rgbToHsv(rgb, hDeg, sat, val);
    float targetY = clamp01(lum * mixf(1.0f, pal.valScale, mask));

    float sOut = 0.0f;
    if (baseAlreadyDarkAuthored) {
        float sf = static_cast<float>(stage) / 4.0f;
        sOut = clamp01((sat * 0.90f + 0.18f * pal.hueBlend) * pal.satScale * (1.0f - 0.30f * sf));
    } else if (spec.id == "zabrak") {
        sOut = clamp01(mixf(sat * pal.satScale, std::min(0.82f, 0.52f * pal.satScale), pal.hueBlend * 0.85f));
    } else {
        sOut = clamp01(sat * pal.satScale);
    }

    // Rec.601 Photoshop Color-blend preserves the original sculpted facial shading luminance while
    // cleanly locking onto pal.targetHueDeg without passing through magenta between warm skin & blue.
    glm::vec3 targetRgb = setLum(hsvToRgb(pal.targetHueDeg, sOut, 1.0f), targetY);
    if (pal.hueBlend >= 0.65f) {
        float blend = clamp01(pal.hueBlend * 1.12f) * mask;
        return mix3(rgb, targetRgb, blend);
    }
    glm::vec3 origAdjusted = setLum(hsvToRgb(hDeg, sOut, 1.0f), targetY);
    glm::vec3 blended = mix3(origAdjusted, targetRgb, pal.hueBlend);
    return mix3(rgb, blended, mask);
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
    (void)accentVariant;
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

            if (region == CorruptionRegion::Eyeball) {
                float lum = lumaOf(rgb);
                float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
                rgbToHsv(rgb, hDeg, sat, val);
                if (lum >= 0.10f) {
                    if (lum > 0.62f && sat < 0.24f) {
                        if (stage > 0) {
                            rgb *= mix3(glm::vec3(1.0f), glm::vec3(0.76f, 0.72f, 0.74f), s);
                        }
                    } else {
                        // Iris pixels: preserve shading while applying Chiss neutral red or Sith sulfur-amber/crimson glow
                        glm::vec3 targetIris = pal.eyeTint;
                        float eyeBlend = 0.0f;
                        if (stage >= 1) {
                            if (stage >= 4 && !pal.forceNeutralEyeTint && spec.id != "zabrak") {
                                targetIris = mix3(pal.eyeTint, glm::vec3(0.92f, 0.36f, 0.08f), 0.72f);
                            } else if (stage >= 4 && (pal.forceNeutralEyeTint || spec.id == "zabrak")) {
                                targetIris = glm::vec3(0.86f, 0.14f, 0.10f);
                            }
                            eyeBlend = (stage == 1) ? 0.25f : (stage == 2) ? 0.55f : (stage == 3) ? 0.82f : 0.96f;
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
                float lum = lumaOf(rgb);
                float hDeg = 0.0f, sat = 0.0f, val = 0.0f;
                rgbToHsv(rgb, hDeg, sat, val);
                float mask = organicMaskWeight(spec, hDeg, sat, val, lum, baseAlreadyDarkAuthored);
                if (region == CorruptionRegion::Portrait) {
                    float dx = (fx - 0.5f) * 2.0f;
                    float dy = (fy - 0.48f) * 2.0f;
                    float vignette = 1.0f - smoothstepf(0.45f, 1.08f, std::sqrt(dx * dx + dy * dy));
                    mask *= vignette;
                }
                // Skin, Eyelid, and Portrait all share clean species recoloring with zero procedural veins;
                // Dark Side skin textures are used only when BioWare/Obsidian authored real D1..D artwork.
                rgb = recolorSkinPixel(rgb, spec, pal, stage, baseAlreadyDarkAuthored, mask);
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

    const bool keepAlpha = graphics::hasAlphaChannel(fmt);
    auto outTex = std::make_shared<graphics::Texture>(syntheticName, source.type(), props);
    outTex->setFeatures(source.features());
    if (keepAlpha) {
        auto outBuf = std::make_shared<ByteBuffer>(rgba.begin(), rgba.end());
        outTex->setPixels(w, h, graphics::PixelFormat::RGBA8, graphics::Texture::Layer {std::move(outBuf)});
    } else {
        size_t pxCount = static_cast<size_t>(w) * h;
        auto outBuf = std::make_shared<ByteBuffer>(pxCount * 3);
        for (size_t i = 0; i < pxCount; ++i) {
            (*outBuf)[i * 3 + 0] = static_cast<char>(rgba[i * 4 + 0]);
            (*outBuf)[i * 3 + 1] = static_cast<char>(rgba[i * 4 + 1]);
            (*outBuf)[i * 3 + 2] = static_cast<char>(rgba[i * 4 + 2]);
        }
        outTex->setPixels(w, h, graphics::PixelFormat::RGB8, graphics::Texture::Layer {std::move(outBuf)});
    }
    if (source.nameGL() != 0) {
        outTex->init();
    }
    return outTex;
}

} // namespace game

} // namespace reone

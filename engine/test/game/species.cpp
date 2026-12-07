/* Copyright (c) 2026 The reone project contributors */

#include <gtest/gtest.h>

#include <cmath>
#include <set>
#include <vector>

#include "../fixtures/engine.h"
#include "../fixtures/game.h"

#include "reone/game/darksidecorrupt.h"
#include "reone/game/game.h"
#include "reone/game/object/creature.h"
#include "reone/game/species.h"

using namespace reone;
using namespace reone::game;

namespace {

float pixelSat(uint8_t r, uint8_t g, uint8_t b) {
    uint8_t mx = std::max({r, g, b});
    uint8_t mn = std::min({r, g, b});
    return mx > 0 ? static_cast<float>(mx - mn) / static_cast<float>(mx) : 0.0f;
}

float pixelLum(uint8_t r, uint8_t g, uint8_t b) {
    return (0.299f * r + 0.587f * g + 0.114f * b) / 255.0f;
}

std::vector<uint8_t> solidPatch(int w, int h, uint8_t r, uint8_t g, uint8_t b, uint8_t a = 255) {
    std::vector<uint8_t> buf(static_cast<size_t>(w) * h * 4);
    for (int i = 0; i < w * h; ++i) {
        buf[i * 4 + 0] = r;
        buf[i * 4 + 1] = g;
        buf[i * 4 + 2] = b;
        buf[i * 4 + 3] = a;
    }
    return buf;
}

} // namespace

TEST(SpeciesRegistry, lists_all_23_t1_and_t2_species_with_valid_palettes) {
    const auto &all = allPlayableSpecies();
    ASSERT_EQ(23u, all.size());

    int t1 = 0;
    int t2 = 0;
    std::set<std::string> ids;
    for (const auto &s : all) {
        EXPECT_TRUE(ids.insert(s.id).second) << "Duplicate species id: " << s.id;
        EXPECT_FALSE(s.displayName.empty()) << s.id;
        EXPECT_FALSE(s.palettes.empty()) << s.id;
        if (s.tier == SpeciesTier::Tier1FullArmor) {
            ++t1;
            EXPECT_FALSE(s.defaultMaleHead.empty()) << s.id;
            EXPECT_GE(s.k1k2MaleBodyApp, 0);
            EXPECT_GE(s.k1k2FemaleBodyApp, 0);
        } else {
            ++t2;
            EXPECT_FALSE(s.fixedMaleBodyModel.empty()) << s.id;
            EXPECT_TRUE(s.fixedMaleBodyTex.empty()) << s.id;
            EXPECT_TRUE(s.fixedFemaleBodyTex.empty()) << s.id;
        }
    }
    EXPECT_EQ(10, t1);
    EXPECT_EQ(13, t2);
    ASSERT_NE(nullptr, findPlayableSpecies("Twilek"));
    ASSERT_NE(nullptr, findPlayableSpecies("WOOKIEE"));
    EXPECT_EQ(nullptr, findPlayableSpecies("hutt"));
}

TEST(SpeciesDarkSide, good_evil_thresholds_map_to_stages_0_through_4) {
    EXPECT_EQ(0, darkSideStageFromGoodEvil(100));
    EXPECT_EQ(0, darkSideStageFromGoodEvil(50));
    EXPECT_EQ(0, darkSideStageFromGoodEvil(41));
    EXPECT_EQ(1, darkSideStageFromGoodEvil(40));
    EXPECT_EQ(2, darkSideStageFromGoodEvil(30));
    EXPECT_EQ(3, darkSideStageFromGoodEvil(20));
    EXPECT_EQ(4, darkSideStageFromGoodEvil(10));
    EXPECT_EQ(4, darkSideStageFromGoodEvil(0));

    EXPECT_EQ("pfha01d", resolveAuthoredHeadDarkTexture("PFHA01", 4));
    EXPECT_EQ("p_bao_durhd2", resolveAuthoredHeadDarkTexture("p_baodurh", 4));
    EXPECT_EQ("p_visashd01", resolveAuthoredHeadDarkTexture("p_visash", 2));
}

TEST(SpeciesDarkSide, twilek_procedural_skin_desaturates_while_protecting_hair_and_metal) {
    const SpeciesSpec *twilek = findPlayableSpecies("twilek");
    ASSERT_NE(nullptr, twilek);

    float prevSat = 1.0f;
    for (int stage = 0; stage <= 4; ++stage) {
        auto patch = solidPatch(8, 8, 95, 165, 95);
        // Set two corner guard pixels: silver headband (140,140,140) and pitch black hair (12,12,12)
        patch[0] = 140; patch[1] = 140; patch[2] = 140;
        patch[4] = 12;  patch[5] = 12;  patch[6] = 12;
        transformSpeciesAndDarkSideRgba(patch, 8, 8, *twilek, 0, 0, stage, CorruptionRegion::Skin, false);

        EXPECT_EQ(140, patch[0]);
        EXPECT_EQ(140, patch[1]);
        EXPECT_EQ(140, patch[2]);
        EXPECT_EQ(12, patch[4]);
        EXPECT_EQ(12, patch[5]);
        EXPECT_EQ(12, patch[6]);

        // Interior skin pixel (index 10)
        size_t p = 10 * 4;
        float sat = pixelSat(patch[p + 0], patch[p + 1], patch[p + 2]);
        EXPECT_LT(sat, prevSat + 1e-4f) << "Stage " << stage;
        prevSat = sat;
    }
    auto neutral = solidPatch(8, 8, 95, 165, 95);
    auto corrupted = neutral;
    transformSpeciesAndDarkSideRgba(neutral, 8, 8, *twilek, 0, 0, 0, CorruptionRegion::Skin, false);
    transformSpeciesAndDarkSideRgba(corrupted, 8, 8, *twilek, 0, 0, 4, CorruptionRegion::Skin, false);
    EXPECT_LT(pixelSat(corrupted[0], corrupted[1], corrupted[2]),
              pixelSat(neutral[0], neutral[1], neutral[2]) * 0.55f);
}

TEST(SpeciesDarkSide, wookiee_fur_darkens_monotonically_instead_of_bleaching) {
    const SpeciesSpec *wookiee = findPlayableSpecies("wookiee");
    ASSERT_NE(nullptr, wookiee);

    float prevLum = 1.0f;
    for (int stage = 0; stage <= 4; ++stage) {
        auto patch = solidPatch(8, 8, 138, 92, 58);
        transformSpeciesAndDarkSideRgba(patch, 8, 8, *wookiee, 0, 0, stage, CorruptionRegion::Skin, false);
        float lum = pixelLum(patch[0], patch[1], patch[2]);
        if (stage > 0) {
            EXPECT_LT(lum, prevLum);
        }
        prevLum = lum;
    }
}

TEST(SpeciesDarkSide, eyeball_and_eyelid_preserve_pupil_and_shift_iris_to_chiss_red_or_sith_amber) {
    const SpeciesSpec *twilek = findPlayableSpecies("twilek");
    const SpeciesSpec *chiss = findPlayableSpecies("chiss");
    ASSERT_NE(nullptr, twilek);
    ASSERT_NE(nullptr, chiss);

    // Chiss neutral eyes (stage 0) get crimson iris while black pupil stays dark
    auto chissEye = solidPatch(4, 1, 90, 70, 50);
    chissEye[0] = 10; chissEye[1] = 10; chissEye[2] = 10;
    transformSpeciesAndDarkSideRgba(chissEye, 4, 1, *chiss, 0, 0, 0, CorruptionRegion::Eyeball, false);
    EXPECT_EQ(10, chissEye[0]);
    EXPECT_GT(chissEye[4], chissEye[5] + 40); // Red > Green
    EXPECT_GT(chissEye[4], chissEye[6] + 40); // Red > Blue

    // Twi'lek Dark Side Stage 3 shifts brown iris to amber/sulfur yellow (R > B, G > B)
    auto twiEye = solidPatch(4, 1, 90, 70, 50);
    twiEye[0] = 10; twiEye[1] = 10; twiEye[2] = 10;
    transformSpeciesAndDarkSideRgba(twiEye, 4, 1, *twilek, 0, 0, 3, CorruptionRegion::Eyeball, false);
    EXPECT_EQ(10, twiEye[0]);
    EXPECT_GT(twiEye[4], twiEye[6] + 60);
    EXPECT_GT(twiEye[5], twiEye[6] + 40);

    // Eyelid darkens monotonically across stages 0..4
    float prevLum = 1.0f;
    for (int stage = 0; stage <= 4; ++stage) {
        auto lid = solidPatch(4, 4, 150, 120, 100);
        transformSpeciesAndDarkSideRgba(lid, 4, 4, *twilek, 0, 0, stage, CorruptionRegion::Eyelid, false);
        float lum = pixelLum(lid[0], lid[1], lid[2]);
        if (stage > 0) {
            EXPECT_LT(lum, prevLum);
        }
        prevLum = lum;
    }
}

TEST(SpeciesCreatureAlignment, uninitialized_creature_zero_goodevil_does_not_corrupt_until_set) {
    TestEngine engine;
    engine.init();
    StubConsole console;
    Game game(resource::GameID::KotOR, std::filesystem::path {}, engine.options(), engine.services(), console);
    game.initLocalServices();
    auto creature = game.newCreature();
    EXPECT_EQ(0, creature->goodEvil());
    EXPECT_EQ(0, creature->darkSideStage());

    creature->setGoodEvil(5);
    EXPECT_EQ(5, creature->goodEvil());
    EXPECT_EQ(4, creature->darkSideStage());

    creature->setGoodEvil(50);
    EXPECT_EQ(50, creature->goodEvil());
    EXPECT_EQ(0, creature->darkSideStage());
}

TEST(SpeciesDarkSide, zabrak_dathomirian_crimson_tints_low_chroma_skin_vivid_red_preserving_dark_tattoos) {
    const SpeciesSpec *zabrak = findPlayableSpecies("zabrak");
    ASSERT_NE(nullptr, zabrak);

    // Low-chroma neutral Bao-Dur pixel (144, 134, 128) + dark tattoo pixel (30, 26, 24)
    auto patch = solidPatch(8, 8, 144, 134, 128);
    patch[0] = 30; patch[1] = 26; patch[2] = 24;
    transformSpeciesAndDarkSideRgba(patch, 8, 8, *zabrak, 1, 0, 0, CorruptionRegion::Skin, false);

    // Dark tattoo stays untouched
    EXPECT_EQ(30, patch[0]);
    EXPECT_EQ(26, patch[1]);
    EXPECT_EQ(24, patch[2]);

    // Lit skin shifts clearly into vivid crimson (R well above G & B)
    size_t p = 10 * 4;
    EXPECT_GT(patch[p + 0], patch[p + 1] + 45);
    EXPECT_GT(patch[p + 0], patch[p + 2] + 45);
}

TEST(SpeciesDarkSide, devaronian_stage4_drains_high_saturation_orange_to_pale_ash) {
    const SpeciesSpec *devaronian = findPlayableSpecies("devaronian");
    ASSERT_NE(nullptr, devaronian);

    auto neutral = solidPatch(8, 8, 220, 92, 22);
    auto corrupted = neutral;
    transformSpeciesAndDarkSideRgba(neutral, 8, 8, *devaronian, 0, 0, 0, CorruptionRegion::Skin, false);
    transformSpeciesAndDarkSideRgba(corrupted, 8, 8, *devaronian, 0, 0, 4, CorruptionRegion::Skin, false);

    float satNeutral = pixelSat(neutral[10 * 4 + 0], neutral[10 * 4 + 1], neutral[10 * 4 + 2]);
    float satStage4 = pixelSat(corrupted[10 * 4 + 0], corrupted[10 * 4 + 1], corrupted[10 * 4 + 2]);
    EXPECT_GT(satNeutral, 0.70f);
    EXPECT_LT(satStage4, 0.25f);
}

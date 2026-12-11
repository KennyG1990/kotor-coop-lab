/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 */

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include "../fixtures/engine.h"

#include "reone/game/attack.h"
#include "reone/game/coopprogress.h"
#include "reone/game/d20/skill.h"
#include "reone/game/effect/damageresistance.h"
#include "reone/game/effect/forceresistanceincrease.h"
#include "reone/game/effect/immunity.h"
#include "reone/game/game.h"
#include "reone/game/itemdescription.h"
#include "reone/game/object/area.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/item.h"
#include "reone/resource/2da.h"
#include "reone/resource/gff.h"

using namespace reone;
using namespace reone::game;
using namespace reone::resource;
using namespace testing;

namespace {

constexpr int kArmour = 1;
constexpr int kLightsaber = 8;

std::shared_ptr<TwoDA> makeCraftTable(
    const std::vector<std::string> &columns,
    const std::vector<std::vector<std::string>> &rows) {
    TwoDA::Builder builder;
    builder.columns(columns);
    for (const auto &row : rows) {
        builder.row(row);
    }
    return std::shared_ptr<TwoDA>(builder.build());
}

class CraftForgeTest : public Test {
protected:
    void SetUp() override {
        _engine.init();
        _game = std::make_unique<Game>(
            GameID::KotOR, std::filesystem::path {}, _engine.options(), _engine.services(), _console);
        _game->initLocalServices();
        ON_CALL(_engine.sceneModule().graphs(), get(_)).WillByDefault(ReturnRef(_sceneGraph));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("baseitems"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"equipableslots", "itemclass", "stacking", "weapontype", "rangedweapon", "modeltype",
                 "baseac", "dexbonus", "numdice", "dietoroll", "damageflags", "critthreat", "crithitmult"},
                {{"0x00010", "w_vbro", "1", "1", "0", "0", "", "", "1", "10", "8", "2", "2"},
                 {"0x00002", "a_class6", "1", "", "", "1", "6", "2", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "", "", "", "", ""},
                 {"0", "", "1", "", "", "0", "", "", "", "", "", "", ""},
                 {"0x00030", "w_lghtsbr", "1", "1", "0", "0", "", "", "2", "8", "128", "2", "2"}})));

        std::vector<std::vector<std::string>> costTables(26, {"", "", "0"});
        costTables[1] = {"iprp_bonuscost", "Bonus", "0"};
        costTables[4] = {"iprp_meleecost", "Melee", "0"};
        costTables[10] = {"iprp_srcost", "SR", "0"};
        costTables[12] = {"iprp_neg5cost", "Neg5", "0"};
        costTables[16] = {"iprp_damvulcost", "DamVul", "0"};
        costTables[21] = {"iprp_neg10cost", "Neg10", "0"};
        costTables[25] = {"iprp_onhitdc", "OnHitDC", "0"};
        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_costtable"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable({"name", "label", "clientload"}, costTables)));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_bonuscost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "cost", "value"},
                {{"0", "0", "0", "0"}, {"1", "+1", "1", "1"}, {"2", "+2", "2", "2"},
                 {"3", "+3", "3", "3"}, {"4", "+4", "4", "4"}, {"5", "+5", "5", "5"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_srcost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "cost", "value"},
                {{"0", "12", "1", "12"}, {"1", "18", "2", "18"}, {"2", "24", "3", "24"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_neg5cost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "cost", "value"},
                {{"0", "0", "0", "0"}, {"1", "-1", "1", "-1"}, {"2", "-2", "2", "-2"}, {"3", "-3", "3", "-3"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_damagetype"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"label"},
                {{"Bludgeoning"}, {"Piercing"}, {"Slashing"}, {"Universal"},
                 {"Acid"}, {"Cold"}, {"Light Side"}, {"Electrical"}, {"Fire"},
                 {"Dark Side"}, {"Sonic"}, {"Ion"}, {"Energy"}})));

        EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_damvulcost"))
            .Times(AnyNumber())
            .WillRepeatedly(Return(makeCraftTable(
                {"name", "label", "value"},
                {{"0", "25%", "25"}, {"1", "50%", "50"}})));

        _area = _game->newArea();
        TestGameModule::setActiveModuleArea(*_game, _area);
    }

    void TearDown() override {
        Mock::VerifyAndClearExpectations(&_engine.resourceModule().twoDas());
        _engine.resourceModule().twoDas().allowAnyLookup();
    }

    std::shared_ptr<Item> makeBaseItem(int baseIdx, const std::string &tag = "test_saber") {
        auto gff = Gff::Builder()
                       .field(Gff::Field::newCExoString("Tag", tag))
                       .field(Gff::Field::newInt("BaseItem", baseIdx))
                       .field(Gff::Field::newWord("StackSize", 1))
                       .build();
        auto item = _game->newItem();
        item->deserialize(*gff, SerializedIdentityContext::templateResource());
        return item;
    }

    std::shared_ptr<Creature> addCreature() {
        auto creature = _game->newCreature();
        creature->setMaxHitPoints(80);
        creature->setCurrentHitPoints(80);
        _area->add(creature);
        return creature;
    }

    TestEngine _engine;
    StubConsole _console;
    NiceMock<scene::MockSceneGraph> _sceneGraph;
    std::unique_ptr<Game> _game;
    std::shared_ptr<Area> _area;
};

} // namespace

TEST_F(CraftForgeTest, skill_deflect_and_force_resistance_properties_drive_live_stats) {
    auto wearer = addCreature();
    wearer->attributes().setSkillRank(SkillType::Repair, 5);
    wearer->attributes().addFeat(FeatType::WeaponProficiencyLightsaber);
    wearer->attributes().addFeat(FeatType::Deflect);

    const int baseRepair = wearer->getSkillValue(SkillType::Repair);
    const int baseFr = wearer->getForceResistance();
    const int baseDeflect = wearer->getBlasterDeflectionModifier();

    auto saber = makeBaseItem(kLightsaber);
    std::vector<Item::PropertyEntry> props;

    Item::PropertyEntry skillBonus;
    skillBonus.chanceAppear = 100;
    skillBonus.propertyName = static_cast<uint16_t>(ItemProperty::SkillBonus);
    skillBonus.subtype = static_cast<uint16_t>(SkillType::Repair);
    skillBonus.costTable = 1;
    skillBonus.costValue = 4; // +4 Repair
    props.push_back(skillBonus);

    Item::PropertyEntry deflectBonus;
    deflectBonus.chanceAppear = 100;
    deflectBonus.propertyName = static_cast<uint16_t>(ItemProperty::BlasterBoltDeflectIncrease);
    deflectBonus.costTable = 1;
    deflectBonus.costValue = 3; // +3 Deflection
    props.push_back(deflectBonus);

    Item::PropertyEntry frBonus;
    frBonus.chanceAppear = 100;
    frBonus.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedForceResistance);
    frBonus.costTable = 10;
    frBonus.costValue = 1; // Force Resistance 18
    props.push_back(frBonus);

    saber->setCraftMetadata(
        "cr_saber_1",
        "Harmonic Jedi Saber",
        "Forged by Kael - Q920",
        Item::kCraftFlagMasterwork,
        100,
        std::move(props));

    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, saber));
    EXPECT_EQ(baseRepair + 4, wearer->getSkillValue(SkillType::Repair));
    EXPECT_EQ(baseDeflect + 3, wearer->getBlasterDeflectionModifier());
    EXPECT_EQ(std::max(baseFr, 18), wearer->getForceResistance());

    EXPECT_TRUE(canAttemptBlasterDeflection(*wearer));
    const int deflectFeat = blasterDeflectionFeatBonus(*wearer);
    EXPECT_FALSE(resolveBlasterDeflection(10, deflectFeat, 10 + deflectFeat + 2));
    EXPECT_TRUE(resolveBlasterDeflection(10, deflectFeat + wearer->getBlasterDeflectionModifier(), 10 + deflectFeat + 2));
}

TEST_F(CraftForgeTest, soft_floor_durability_attenuates_bonuses_below_twenty_but_preserves_drawbacks_and_description) {
    auto wearer = addCreature();
    auto armour = makeBaseItem(kArmour, "crafted_plate");
    auto vanillaArmour = makeBaseItem(kArmour, "crafted_plate");
    vanillaArmour->setStackSize(1);

    std::vector<Item::PropertyEntry> props;
    Item::PropertyEntry tough;
    tough.chanceAppear = 100;
    tough.propertyName = static_cast<uint16_t>(ItemProperty::BonusFeat);
    tough.subtype = static_cast<uint16_t>(FeatType::Toughness);
    props.push_back(tough);

    Item::PropertyEntry acDown;
    acDown.chanceAppear = 100;
    acDown.propertyName = static_cast<uint16_t>(ItemProperty::DecreasedAc);
    acDown.subtype = 0;
    acDown.costTable = 12;
    acDown.costValue = 2; // -2 AC drawback
    props.push_back(acDown);

    armour->setCraftMetadata(
        "cr_plate_7",
        "Corrupted Beskar Cuirass",
        "Forged by Lyra - Q880",
        Item::kCraftFlagMasterwork | Item::kCraftFlagCorrupted,
        100,
        std::move(props));

    EXPECT_FALSE(armour->isStackCompatibleWith(*vanillaArmour)) << "crafted items must never stack with vanilla";
    EXPECT_EQ("Corrupted Beskar Cuirass", armour->localizedName());

    ASSERT_TRUE(wearer->equip(InventorySlots::body, armour));
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Toughness));
    const int fullDef = wearer->getDefense();

    armour->setCraftDurability(15);
    wearer->refreshEquippedItems();
    EXPECT_TRUE(armour->isAttenuated());
    EXPECT_FALSE(wearer->hasEffectiveFeat(FeatType::Toughness)) << "positive craft feat attenuates below 20 durability";
    EXPECT_EQ(armour->properties().size(), 1u) << "Corrupted drawback property remains active while worn";
    EXPECT_EQ(fullDef, wearer->getDefense());

    auto linesLow = joinItemDescriptionLines(buildItemDescriptionLines(*armour, _engine.services()));
    EXPECT_NE(std::string::npos, linesLow.find("Forged by Lyra - Q880"));
    EXPECT_NE(std::string::npos, linesLow.find("Corrupted Over-Tuned"));
    EXPECT_NE(std::string::npos, linesLow.find("Condition: 15/100 (Worn - Craft Bonuses Attenuated)"));

    armour->setCraftDurability(100);
    wearer->refreshEquippedItems();
    EXPECT_FALSE(armour->isAttenuated());
    EXPECT_TRUE(wearer->hasEffectiveFeat(FeatType::Toughness)) << "repair to 100 restores positive craft feat";
}

TEST_F(CraftForgeTest, only_crafted_wards_and_non_item_immunity_pass_a_gear_check) {
    auto wearer = addCreature();

    // A crafted armour carrying three immunity kinds: the first two are active, the third is dormant.
    auto armour = makeBaseItem(kArmour, "cr_ward_plate");
    std::vector<Item::PropertyEntry> props;
    for (auto type : {ImmunityType::Poison, ImmunityType::Paralysis, ImmunityType::Stun}) {
        Item::PropertyEntry ward;
        ward.chanceAppear = 100;
        ward.propertyName = static_cast<uint16_t>(ItemProperty::Immunity);
        ward.subtype = static_cast<uint16_t>(type);
        props.push_back(ward);
    }
    armour->setCraftMetadata("cr_ward_1", "Warded Plate", "Forged by Lyra", 0, 100, std::move(props));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, armour));

    // A retail weapon with the same property kind as a ward: Fear immunity.
    auto retailGff = Gff::Builder()
                         .field(Gff::Field::newCExoString("Tag", "retail_fear_blade"))
                         .field(Gff::Field::newInt("BaseItem", 0))
                         .field(Gff::Field::newWord("StackSize", 1))
                         .field(Gff::Field::newList(
                             "PropertiesList",
                             {Gff::Builder()
                                  .field(Gff::Field::newWord("PropertyName", static_cast<uint16_t>(ItemProperty::Immunity)))
                                  .field(Gff::Field::newWord("Subtype", static_cast<uint16_t>(ImmunityType::Fear)))
                                  .field(Gff::Field::newByte("CostTable", 0))
                                  .field(Gff::Field::newWord("CostValue", 0))
                                  .field(Gff::Field::newByte("UpgradeType", 255))
                                  .build()}))
                         .build();
    auto retail = _game->newItem();
    retail->deserialize(*retailGff, SerializedIdentityContext::templateResource());
    ASSERT_FALSE(retail->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, retail));

    EXPECT_TRUE(wearer->passesGearCheck(ImmunityType::Poison));
    EXPECT_TRUE(wearer->passesGearCheck(ImmunityType::Paralysis));
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::Stun)) << "a dormant crafted ward does not pass";
    EXPECT_FALSE(wearer->hasEffectImmunity(ImmunityType::Stun));
    EXPECT_TRUE(wearer->hasEffectImmunity(ImmunityType::Fear)) << "the retail item still grants its immunity";
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::Fear)) << "but a retail item never passes a check";

    // A non-item source (a Force power's effect) passes.
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::MindSpells));
    wearer->applyEffect(std::make_shared<ImmunityEffect>(ImmunityType::MindSpells), DurationType::Temporary, 30.0f);
    EXPECT_TRUE(wearer->passesGearCheck(ImmunityType::MindSpells));

    // Taking the armour off removes its wards.
    ASSERT_TRUE(wearer->takeEquippedItem(armour));
    EXPECT_FALSE(wearer->passesGearCheck(ImmunityType::Poison));
}

TEST_F(CraftForgeTest, a_void_check_reads_force_resistance_from_crafted_gear_and_non_item_sources_only) {
    auto wearer = addCreature();
    ASSERT_EQ(0, wearer->gearCheckForceResistance());

    // A retail robe with Force resistance 18: it protects, but a check does not count it.
    auto retailGff = Gff::Builder()
                         .field(Gff::Field::newCExoString("Tag", "retail_fr_robe"))
                         .field(Gff::Field::newInt("BaseItem", 0))
                         .field(Gff::Field::newWord("StackSize", 1))
                         .field(Gff::Field::newList(
                             "PropertiesList",
                             {Gff::Builder()
                                  .field(Gff::Field::newWord("PropertyName",
                                                             static_cast<uint16_t>(ItemProperty::ImprovedForceResistance)))
                                  .field(Gff::Field::newWord("Subtype", 0))
                                  .field(Gff::Field::newByte("CostTable", 10))
                                  .field(Gff::Field::newWord("CostValue", 1))
                                  .field(Gff::Field::newByte("UpgradeType", 255))
                                  .build()}))
                         .build();
    auto retail = _game->newItem();
    retail->deserialize(*retailGff, SerializedIdentityContext::templateResource());
    ASSERT_FALSE(retail->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, retail));
    const int retailFr = wearer->getForceResistance();
    EXPECT_GT(retailFr, 0) << "the retail item still grants its Force resistance";
    EXPECT_EQ(0, wearer->gearCheckForceResistance()) << "but a retail item never passes a check";

    // A crafted saber with Force resistance 18 counts.
    auto saber = makeBaseItem(kLightsaber);
    std::vector<Item::PropertyEntry> props;
    Item::PropertyEntry frBonus;
    frBonus.chanceAppear = 100;
    frBonus.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedForceResistance);
    frBonus.costTable = 10;
    frBonus.costValue = 1; // Force Resistance 18
    props.push_back(frBonus);
    saber->setCraftMetadata("cr_void_1", "Void Saber", "Forged by Kael", Item::kCraftFlagMasterwork, 100,
                            std::move(props));
    ASSERT_TRUE(wearer->takeEquippedItem(retail));
    ASSERT_TRUE(wearer->equip(InventorySlots::rightWeapon, saber));
    EXPECT_EQ(18, wearer->gearCheckForceResistance());
    EXPECT_EQ(18, wearer->getForceResistance());

    // A non-item source counts, and the best one wins (resistances do not stack).
    wearer->applyEffect(std::make_shared<ForceResistanceIncreaseEffect>(25), DurationType::Temporary, 30.0f);
    EXPECT_EQ(25, wearer->gearCheckForceResistance());

    // Taking the saber off leaves the Force power.
    ASSERT_TRUE(wearer->takeEquippedItem(saber));
    EXPECT_EQ(25, wearer->gearCheckForceResistance());
}

TEST_F(CraftForgeTest, element_and_resolve_checks_read_crafted_gear_and_non_item_sources_only) {
    EXPECT_CALL(_engine.resourceModule().twoDas(), get("iprp_resistcost"))
        .Times(AnyNumber())
        .WillRepeatedly(Return(makeCraftTable({"name", "label", "amount"}, {{"0", "5", "5"}, {"1", "10", "10"}})));
    auto wearer = addCreature();
    const int will = wearer->getSavingThrow(3);
    EXPECT_EQ(will, wearer->gearCheckSavingThrow(3));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Electrical));

    auto saveProp = [] {
        Item::PropertyEntry p;
        p.chanceAppear = 100;
        p.propertyName = static_cast<uint16_t>(ItemProperty::ImprovedSavingThrow);
        p.subtype = static_cast<uint16_t>(SavingThrowType::All);
        p.costTable = 1;
        p.costValue = 4; // +4 to every save
        return p;
    };
    auto resistProp = [] {
        Item::PropertyEntry p;
        p.chanceAppear = 100;
        p.propertyName = static_cast<uint16_t>(ItemProperty::DamageResistance);
        p.subtype = 7; // Electrical
        p.costTable = 7;
        p.costValue = 1; // resist 10
        return p;
    };
    auto gffProp = [](const Item::PropertyEntry &p) {
        return Gff::Builder()
            .field(Gff::Field::newWord("PropertyName", p.propertyName))
            .field(Gff::Field::newWord("Subtype", p.subtype))
            .field(Gff::Field::newByte("CostTable", p.costTable))
            .field(Gff::Field::newWord("CostValue", p.costValue))
            .field(Gff::Field::newByte("UpgradeType", 255))
            .build();
    };

    // Retail armour with +4 saves and electrical resistance 10: it protects, but a check counts neither.
    auto retailGff = Gff::Builder()
                         .field(Gff::Field::newCExoString("Tag", "retail_ward_plate"))
                         .field(Gff::Field::newInt("BaseItem", kArmour))
                         .field(Gff::Field::newWord("StackSize", 1))
                         .field(Gff::Field::newList("PropertiesList", {gffProp(saveProp()), gffProp(resistProp())}))
                         .build();
    auto retail = _game->newItem();
    retail->deserialize(*retailGff, SerializedIdentityContext::templateResource());
    ASSERT_FALSE(retail->hasCraftMetadata());
    ASSERT_TRUE(wearer->equip(InventorySlots::body, retail));
    EXPECT_EQ(will + 4, wearer->getSavingThrow(3)) << "the retail item still grants its saves";
    EXPECT_EQ(will, wearer->gearCheckSavingThrow(3)) << "but a retail item never passes a check";
    EXPECT_EQ(10, wearer->gearCheckDamageResistance(DamageType::Electrical, true));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Electrical));

    // The same properties on crafted armour count.
    auto plate = makeBaseItem(kArmour, "cr_ward_plate");
    std::vector<Item::PropertyEntry> props {saveProp(), resistProp()};
    plate->setCraftMetadata("cr_ward_1", "Insulated Plate", "Forged by Kael", Item::kCraftFlagMasterwork, 100,
                            std::move(props));
    ASSERT_TRUE(wearer->takeEquippedItem(retail));
    ASSERT_TRUE(wearer->equip(InventorySlots::body, plate));
    EXPECT_EQ(will + 4, wearer->gearCheckSavingThrow(3));
    EXPECT_EQ(will + 4, wearer->getSavingThrow(3));
    EXPECT_EQ(10, wearer->gearCheckDamageResistance(DamageType::Electrical));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Fire)) << "resistance answers only its own type";

    // A non-item source counts, and the best resistance wins.
    ASSERT_TRUE(wearer->takeEquippedItem(plate));
    wearer->applyEffect(std::make_shared<DamageResistanceEffect>(DamageType::Fire, 15, 0), DurationType::Temporary, 30.0f);
    EXPECT_EQ(15, wearer->gearCheckDamageResistance(DamageType::Fire));
    EXPECT_EQ(0, wearer->gearCheckDamageResistance(DamageType::Electrical));
    EXPECT_EQ(will, wearer->gearCheckSavingThrow(3));
}

TEST_F(CraftForgeTest, damage_vulnerability_tooltip_formats_percentage_instead_of_raw_row) {
    auto blaster = makeBaseItem(kArmour, "cr_vul_plate");

    std::vector<Item::PropertyEntry> props;
    Item::PropertyEntry vul;
    vul.chanceAppear = 100;
    vul.propertyName = static_cast<uint16_t>(ItemProperty::DamageVulnerability);
    vul.subtype = 12; // Energy
    vul.costTable = 16; // iprp_damvulcost
    vul.costValue = 1; // 50% in CraftForgeTest table
    props.push_back(vul);

    blaster->setCraftMetadata(
        "cr_vul_1",
        "Corrupted Repeater",
        "Forged by Vex - Q950",
        Item::kCraftFlagCorrupted,
        100,
        std::move(props));

    auto lines = joinItemDescriptionLines(buildItemDescriptionLines(*blaster, _engine.services()));
    EXPECT_NE(std::string::npos, lines.find("Damage Vulnerability: Energy 50%")) << lines;
    EXPECT_EQ(std::string::npos, lines.find("Damage Vulnerability: Energy 4")) << lines;
    EXPECT_EQ(std::string::npos, lines.find("Damage Vulnerability: Energy 1\n")) << lines;
}

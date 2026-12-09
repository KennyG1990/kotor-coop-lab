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

// Player settings, key bindings and selection cycling (design note p1_ui).

#include "reone/game/game.h"
#include "reone/game/action/switchweapons.h"

#include "reone/game/cooprevive.h"
#include "reone/game/coopsession.h"
#include "reone/game/action/castspellatobject.h"
#include "reone/game/d20/forms.h"
#include "reone/game/d20/spells.h"
#include "reone/game/d20/tacticalabilities.h"
#include "reone/game/floatingtext.h"
#include "reone/game/gui/confirmpopup.h"
#include "reone/game/object/item.h"
#include "reone/game/reputes.h"
#include "reone/resource/di/services.h"
#include "reone/resource/strings.h"
#include "reone/graphics/preset.h"
#include "reone/resource/provider/textures.h"

#include "reone/game/gui/hud.h"
#include "reone/game/gui/mainmenu.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/module.h"
#include "reone/resource/2da.h"
#include "reone/resource/provider/2das.h"
#include "reone/scene/collision.h"
#include "reone/scene/graphs.h"
#include "reone/scene/node/camera.h"
#include "reone/system/logutil.h"

#include <algorithm>

#include <boost/format.hpp>

#include <glm/gtc/matrix_transform.hpp>

namespace reone {

namespace game {

void Game::loadUserSettings() {
    // Defaults come from the running game's keymap.2da.
    std::vector<std::pair<std::string, std::string>> rows;
    try {
        if (auto table = _services.resource.twoDas.get("keymap")) {
            for (int row = 0; row < table->getRowCount(); ++row) {
                if (table->getInt(row, "disabled", 0) != 0 || table->getInt(row, "icpc", 0) == 0) {
                    continue;
                }
                rows.emplace_back(table->getString(row, "name"), table->getString(row, "character"));
            }
        }
    } catch (const std::exception &e) {
        warn(std::string("Keymap: keymap.2da did not load: ") + e.what());
    }
    _keymap.loadDefaults(rows);

    _launchOptions.audio = _options.audio;
    _launchOptions.difficulty = _options.game.clientDifficulty;
    _launchOptions.grass = _options.graphics.grass;
    _launchOptions.shadows = _options.graphics.shadows;
    _launchOptions.vsync = _options.graphics.vsync;
    _launchOptions.smartCompanions = _options.game.smartCompanions;
    _launchOptions.graphics = _options.graphics;

    // Our own file next to reone.cfg, in the build folder; never the install.
    if (!_options.game.configurationPath.empty()) {
        _userSettings.load(_options.game.configurationPath.parent_path() / UserSettings::kFilename);
    }
    applyUserSettings(false);
    // What the player's settings (or the built-in defaults) put in force at
    // startup, in the log: the same values the options screens show.
    info(str(boost::format("Settings: smart companions %d, bloom %d, ambient occlusion %d, anti-aliasing %d, volumes music %d voice %d sound %d movie %d") %
             (_options.game.smartCompanions ? 1 : 0) % (_options.graphics.bloom ? 1 : 0) % (_options.graphics.gtao ? 1 : 0) %
             static_cast<int>(graphics::antiAliasing(_options.graphics)) % _options.audio.musicVolume % _options.audio.voiceVolume %
             _options.audio.soundVolume % _options.audio.movieVolume));
}

void Game::applyUserSettings(bool save) {
    auto &s = _userSettings;
    const auto &launch = _launchOptions;
    auto volume = [&s](const char *key, int launchValue) {
        return std::clamp(s.getInt(key, launchValue), 0, 100);
    };
    _options.audio.musicVolume = volume("audio.music", launch.audio.musicVolume);
    _options.audio.voiceVolume = volume("audio.voice", launch.audio.voiceVolume);
    _options.audio.soundVolume = volume("audio.sound", launch.audio.soundVolume);
    _options.audio.movieVolume = volume("audio.movie", launch.audio.movieVolume);

    _options.game.clientDifficulty = static_cast<uint8_t>(
        std::clamp(s.getInt("gameplay.difficulty", launch.difficulty), 0, 2));

    _options.graphics.grass = s.getBool("optgraphics.CB_GRASS", launch.grass);
    _options.graphics.shadows = s.getBool("optgraphics.CB_SHADOWS", launch.shadows);
    _options.graphics.vsync = s.getBool("optgraphicsadv.CB_VSYNC", launch.vsync);
    _options.game.smartCompanions = s.getBool(kSmartCompanionsSetting, launch.smartCompanions);
    _options.game.cameos = s.getBool(kCameosSettingName, true);

    // Enhanced preset features (Options > Graphics > Advanced); unset keys
    // keep the launch values, so with no settings the look is unchanged.
    auto &gfx = _options.graphics;
    const auto &launchGfx = launch.graphics;
    int previousAnisotropy = gfx.anisotropicFiltering;
    int prevWidth = gfx.width;
    int prevHeight = gfx.height;
    int prevRefreshRate = gfx.refreshRate;
    bool prevVsync = gfx.vsync;
    int savedWidth = s.getInt("graphics.width", 0);
    int savedHeight = s.getInt("graphics.height", 0);
    if (savedWidth >= 640 && savedHeight >= 480) {
        gfx.width = savedWidth;
        gfx.height = savedHeight;
    }
    int savedHz = s.getInt("graphics.refreshRate", -1);
    if (savedHz >= 0) {
        gfx.refreshRate = savedHz;
    }
    gfx.dayNightCycle = s.getBool("optgraphicsadv.CB_DAYNIGHT",
                                  s.getBool("optgraphicadv.CB_DAYNIGHT", launchGfx.dayNightCycle));
    gfx.bloom = s.getBool(kGraphicsBloomSetting, launchGfx.bloom);
    gfx.gtao = s.getBool(kGraphicsAOSetting, launchGfx.gtao);
    gfx.softShadows = s.getBool(kGraphicsSoftShadowsSetting, launchGfx.softShadows);
    gfx.sharpen = s.getBool(kGraphicsSharpenSetting, launchGfx.sharpen);
    for (const auto &toggle : graphics::graphicsFeatureToggles()) {
        gfx.*toggle.field = s.getBool(graphicsFeatureSetting(toggle.settingTag), launchGfx.*toggle.field);
    }
    gfx.shadowResolution = s.getBool(kGraphicsHiResShadowsSetting, launchGfx.shadowResolution > 2048) ? std::max(4096, launchGfx.shadowResolution) : std::min(2048, launchGfx.shadowResolution);
    int aa = std::clamp(s.getInt(kGraphicsAntiAliasingSetting, static_cast<int>(graphics::antiAliasing(launchGfx))), 0, 3);
    graphics::setAntiAliasing(gfx, static_cast<graphics::AntiAliasing>(aa));
    gfx.anisotropicFiltering = std::clamp(s.getInt(kGraphicsAnisotropySetting, launchGfx.anisotropicFiltering), 0, 4);
    if (gfx.anisotropicFiltering != previousAnisotropy) {
        _services.resource.textures.applyAnisotropy();
    }
    if (gfx.width != prevWidth || gfx.height != prevHeight ||
        gfx.refreshRate != prevRefreshRate || gfx.vsync != prevVsync) {
        applyDisplayModeChange();
    }

    _selectionRadius = std::clamp(s.getFloat("select.radius", kDefaultSelectionRadius),
                                  kMinSelectionRadius, kMaxSelectionRadius);
    _fixedActionBar = s.getBool("hud.fixedActionBar", true);

    _keymap.resetToDefaults();
    _keymap.applySettings(s);
    _padBindings.resetToDefaults();
    _padBindings.applySettings(s);
    _padInput.setDeadZone(s.getFloat("pad.deadzone", 0.25f));

    if (_coop) {
        syncChatSettings(*_coop);
    }

    if (save) {
        _userSettings.save();
    }
}

void Game::syncChatSettings(CoopSession &session) {
    auto &s = _userSettings;
    auto &log = session.chatLog();
    uint32_t mask = static_cast<uint32_t>(s.getInt("chat.mask", static_cast<int>(kAllMmoChannelsMask)));
    log.setChannelMask(mask & kAllMmoChannelsMask);
    log.setHidden(s.getBool("chat.hidden", false));
    log.setPinned(s.getBool("chat.pinned", false));
    if (auto ch = parseMmoChannelName(s.get("chat.send_channel").value_or("planet"))) {
        if (isSendableMmoChannel(*ch)) {
            _chatInput.setSendChannel(*ch);
        }
    }
    log.markSettingsLoaded();
}

void Game::saveChatSettings() {
    auto &s = _userSettings;
    if (_coop) {
        const auto &log = _coop->chatLog();
        s.setInt("chat.mask", static_cast<int>(log.channelMask() & kAllMmoChannelsMask));
        s.setBool("chat.hidden", log.hidden());
        s.setBool("chat.pinned", log.pinned());
    }
    s.set("chat.send_channel", mmoChannelId(_chatInput.sendChannel()));
    _userSettings.save();
}

void Game::closeChatInput() {
    _chatInput.close();
}

void Game::applyDisplayModeChange() {
    if (_onDisplayModeChanged) {
        _onDisplayModeChanged();
    }
    if (_mainMenu) {
        _mainMenu->refreshLayout();
    }
    if (_hud) {
        _hud->refreshLayout();
    }
}

std::vector<Game::DisplayModeEntry> Game::queryDisplayModes() const {
    if (_displayModesQuery) {
        return _displayModesQuery();
    }
    return {};
}

void Game::cycleSelection(bool previous) {
    if (!_module) {
        return;
    }
    auto area = _module->area();
    auto camera = getActiveCamera();
    auto leader = _party.getLeader();
    if (!area || !camera || !leader) {
        return;
    }
    glm::mat4 projection(camera->cameraSceneNode()->camera()->projection());
    glm::mat4 view(camera->cameraSceneNode()->camera()->view());
    glm::vec3 cameraPos(camera->sceneNode()->origin());
    float radius2 = _selectionRadius * _selectionRadius;

    // On-screen selectable objects in range, left to right.
    std::vector<std::pair<float, std::shared_ptr<Object>>> candidates;
    for (const auto &object : area->objects()) {
        if (!object || object == leader || !object->isSelectable()) {
            continue;
        }
        if (_party.isMember(*object)) {
            continue;
        }
        glm::vec3 position(object->getSelectablePosition());
        if (glm::distance2(cameraPos, position) > radius2) {
            continue;
        }
        glm::vec3 screen = area->getSelectableScreenCoords(object, projection, view);
        if (screen.z >= 1.0f || screen.x < 0.0f || screen.x > 1.0f || screen.y < 0.0f || screen.y > 1.0f) {
            continue;
        }
        candidates.emplace_back(screen.x, object);
    }
    if (candidates.empty()) {
        return;
    }
    std::stable_sort(candidates.begin(), candidates.end(), [](auto &a, auto &b) {
        return a.first < b.first;
    });
    auto selected = area->selectedObject();
    int index = -1;
    for (size_t i = 0; i < candidates.size(); ++i) {
        if (candidates[i].second == selected) {
            index = static_cast<int>(i);
            break;
        }
    }
    int count = static_cast<int>(candidates.size());
    int next;
    if (index < 0) {
        next = previous ? count - 1 : 0;
    } else {
        next = (index + (previous ? count - 1 : 1)) % count;
    }
    area->selectObject(candidates[next].second);
}

void Game::toggleSoloModeAsKey() {
    if (_coop && (_coop->isClient() || _coop->isMmoFreeMode())) {
        return; // co-op: disabled for clients and MMO Free Mode hosts
    }
    auto leader = _party.getLeader();
    if (_party.isSoloMode() && leader && leader->isStealthed()) {
        // TLK 37892: "Turning off Solo Mode will take you out of Stealth Mode. Do you wish to turn off Solo Mode?"
        if (!_confirmPopup) {
            _confirmPopup = tryLoadGUI<ConfirmPopup>();
        }
        if (_confirmPopup && !_confirmPopup->isVisible()) {
            uint32_t id = leader->id();
            _confirmPopup->showConfirm(
                _services.resource.strings.getText(stealth::kStrRefSoloOffEndsStealth),
                [this, id]() {
                    _party.setSoloMode(false);
                    if (auto again = getObjectById<Creature>(id)) {
                        endStealth(*again);
                    }
                });
        }
        return;
    }
    _party.setSoloMode(!_party.isSoloMode());
}

void Game::ensureQuickWheelLoaded() {
    auto leader = _party.getLeader();
    std::string charName = (leader && !leader->name().empty()) ? leader->name() : "default";
    if (_quickWheel.isLoadedFor(charName)) {
        return;
    }
    _quickWheel.loadForCharacter(_userSettings, charName);
    bool anyPinned = false;
    for (const auto &p : _quickWheel.pins()) {
        if (!p.empty()) {
            anyPinned = true;
            break;
        }
    }
    if (!anyPinned && leader) {
        _quickWheel.autoPopulateDefaults(*this, *leader);
        bool populated = false;
        for (const auto &p : _quickWheel.pins()) {
            if (!p.empty()) {
                populated = true;
                break;
            }
        }
        if (populated) {
            _quickWheel.saveForCharacter(_userSettings, charName);
            _userSettings.save();
        }
    }
}

bool Game::cycleActiveForm(int direction) {
    auto leader = _party.getLeader();
    if (!leader || leader->isDead() || leader->isDebilitated()) {
        return false;
    }
    int nextForm = forms::cycleKnownForm(leader->attributes(), leader->activeForm(), leader->wieldsLightsaber(), direction);
    if (nextForm == forms::kNoForm || nextForm == leader->activeForm()) {
        return false;
    }
    if (_coop && _coop->isClient()) {
        _coop->submitRequest(net::CommandType::UsePower, _coop->controlledHostId(), static_cast<int32_t>(nextForm));
        _floatingText.addMessage(*leader, forms::shortFormName(nextForm));
        return true;
    }
    if (auto spell = _services.game.spells.get(static_cast<SpellType>(nextForm))) {
        auto action = newAction<CastSpellAtObjectAction>(std::move(spell), leader, std::nullopt);
        action->setUserAction(true);
        leader->addAction(std::move(action));
        _floatingText.addMessage(*leader, forms::shortFormName(nextForm));
        return true;
    }
    return false;
}

bool Game::requestToggleMount(Creature &actor, int mode) {
    if (_coop && _coop->isClient()) {
        return _coop->sendToggleMount(mode);
    }
    bool want = mode > 0 ? true : (mode < 0 ? false : !actor.isMounted());
    std::string reason;
    if (!actor.setMounted(want, &reason)) {
        std::string msg = reason.empty() ? "Cannot mount here." : reason;
        _messageLog.add(MessageLog::kFeedbackMessageType, MessageLog::Style::Normal, msg);
        if (_hud) {
            _hud->barkBubble().setBarkText(msg, 3.0f);
        }
        return false;
    }
    std::string msg = actor.isMounted() ? "Swoop bike summoned." : "Swoop bike dismissed.";
    _messageLog.add(MessageLog::kFeedbackMessageType, MessageLog::Style::Normal, msg);
    if (_hud) {
        _hud->barkBubble().setBarkText(msg, 2.5f);
    }
    return true;
}

bool Game::activateQuickWheelSlot(int slot) {
    auto leader = _party.getLeader();
    if (!leader || leader->isDead() || slot < 0 || slot >= static_cast<int>(kQuickWheelSlots)) {
        return false;
    }
    ensureQuickWheelLoaded();
    auto resolved = _quickWheel.resolve(*this, *leader);
    const QuickWheelResolvedSlot &entry = resolved[static_cast<size_t>(slot)];
    if (!entry.available || !entry.item || !entry.spell) {
        return false;
    }

    std::shared_ptr<Creature> target;
    if (entry.hostile) {
        if (auto area = _module ? _module->area() : nullptr) {
            if (auto sel = std::dynamic_pointer_cast<Creature>(area->selectedObject())) {
                if (!sel->isDead() && sel->id() != leader->id() && !isRevivableAlly(*sel) &&
                    _services.game.reputes.getIsEnemy(*leader, *sel)) {
                    target = sel;
                }
            }
            if (!target) {
                float bestDist = 15.0f;
                for (const auto &obj : area->objects()) {
                    auto cand = std::dynamic_pointer_cast<Creature>(obj);
                    if (!cand || !cand->isRuntimeLive() || cand->isDead() || cand->id() == leader->id() ||
                        isRevivableAlly(*cand) || !_services.game.reputes.getIsEnemy(*leader, *cand)) {
                        continue;
                    }
                    float d = glm::distance(leader->position(), cand->position());
                    if (d <= bestDist) {
                        bestDist = d;
                        target = cand;
                    }
                }
            }
        }
        if (!target) {
            return false;
        }
    }

    if (_coop && _coop->isClient()) {
        uint32_t targetHostId = (entry.hostile && target) ? _coop->resolveHostEntityId(target->id()) : 0u;
        return _coop->clientUseItem(entry.item, targetHostId);
    }
    std::shared_ptr<Object> actionTarget = target ? std::static_pointer_cast<Object>(target)
                                                  : std::static_pointer_cast<Object>(leader);
    auto action = newAction<CastSpellAtObjectAction>(entry.spell, std::move(actionTarget), std::optional<std::shared_ptr<Item>>(entry.item));
    action->setUserAction(true);
    leader->addAction(std::move(action));
    return true;
}

void Game::openQuickWheel() {
    if (_movie || _screen != Screen::InGame ||
        (_cameraType != CameraType::ThirdPerson && _cameraType != CameraType::FirstPerson) ||
        _chatInput.isOpen()) {
        return;
    }
    if (_reviveHoldActive) {
        cancelHoldRevive();
    }
    ensureQuickWheelLoaded();
    _quickWheel.open({static_cast<float>(_options.graphics.width) * 0.5f,
                      static_cast<float>(_options.graphics.height) * 0.5f});
}

void Game::closeQuickWheel(bool activateSelected) {
    if (!_quickWheel.isOpen()) {
        return;
    }
    int selected = _quickWheel.selectedSlot();
    _quickWheel.close();
    if (activateSelected && selected >= 0) {
        activateQuickWheelSlot(selected);
    }
}

bool Game::isRevivableAlly(const Creature &creature) const {
    auto leader = _party.getLeader();
    if (!leader || creature.id() == leader->id()) {
        return false;
    }
    if (!creature.isDead() && !creature.isReplicaDowned()) {
        return false;
    }
    if (_coop) {
        return _coop->isRevivableCoopAlly(creature);
    }
    return _party.isMember(creature);
}

std::shared_ptr<Creature> Game::findNearbyDownedAlly(float maxDist) const {
    auto leader = _party.getLeader();
    auto area = _module ? _module->area() : nullptr;
    if (!leader || !area || leader->isDead()) {
        return nullptr;
    }
    std::shared_ptr<Creature> best;
    float bestDist = maxDist;
    for (const auto &obj : area->objects()) {
        auto cand = std::dynamic_pointer_cast<Creature>(obj);
        if (!cand || !cand->isRuntimeLive() || !isRevivableAlly(*cand)) {
            continue;
        }
        float xyDist = glm::distance(glm::vec2(leader->position().x, leader->position().y),
                                     glm::vec2(cand->position().x, cand->position().y));
        if (xyDist <= bestDist && std::abs(leader->position().z - cand->position().z) <= 2.2f) {
            bestDist = xyDist;
            best = cand;
        }
    }
    return best;
}

bool Game::startHoldRevive() {
    auto leader = _party.getLeader();
    if (!leader || leader->isDead() || leader->isDebilitated() || leader->knockbackRemaining() > 0.0f) {
        return false;
    }
    auto target = findNearbyDownedAlly(CoopReviveManager::kMaxDistance);
    if (!target) {
        return false;
    }
    if (_coop && _coop->isClient()) {
        uint32_t hostId = _coop->resolveHostEntityId(target->id());
        if (hostId != 0 && _coop->clientRequestRevive(hostId, true)) {
            _reviveHoldActive = true;
            return true;
        }
        return false;
    }
    if (_coop) {
        if (_coop->hostStartRevive(*leader, *target) == net::CommandReject::None) {
            _reviveHoldActive = true;
            return true;
        }
    }
    return false;
}

void Game::cancelHoldRevive() {
    if (!_reviveHoldActive) {
        return;
    }
    _reviveHoldActive = false;
    if (_coop && _coop->isClient()) {
        _coop->clientRequestRevive(0u, false);
    } else if (_coop) {
        if (auto leader = _party.getLeader()) {
            _coop->hostCancelReviveByRescuer(leader->id());
        }
    }
}

bool Game::dispatchKeyAction(KeyAction action) {
    auto leader = _party.getLeader();
    switch (action) {
    case KeyAction::GameMenu:
        return handleEscape();
    case KeyAction::SelectPrev:
        cycleSelection(true);
        return true;
    case KeyAction::SelectNext:
        if (startHoldRevive()) {
            return true;
        }
        cycleSelection(false);
        return true;
    case KeyAction::PartyActive:
        if (_options.game.developer) {
            return false; // developer builds keep V for the camera toggle
        }
        toggleSoloModeAsKey();
        return true;
    case KeyAction::Freelook:
        toggleInGameCameraType();
        return true;
    case KeyAction::Equip:
        openInGameMenu(InGameMenuTab::Equipment);
        return true;
    case KeyAction::Inventory:
        openInGameMenu(InGameMenuTab::Inventory);
        return true;
    case KeyAction::Character:
        openInGameMenu(InGameMenuTab::Character);
        return true;
    case KeyAction::SkillsAndFeats:
        openInGameMenu(InGameMenuTab::Abilities);
        return true;
    case KeyAction::Messages:
        openInGameMenu(InGameMenuTab::Messages);
        return true;
    case KeyAction::Quests:
        openInGameMenu(InGameMenuTab::Journal);
        return true;
    case KeyAction::Map:
        openInGameMenu(InGameMenuTab::Map);
        return true;
    case KeyAction::Options:
        openInGameMenu(InGameMenuTab::Options);
        return true;
    case KeyAction::PauseKey:
        // World pause is permanently deleted for real-time multiplayer.
        return true;
    case KeyAction::TargetLeftAct:
    case KeyAction::TargetMiddleAct:
    case KeyAction::TargetRightAct:
        if (_hud) {
            _hud->activateTargetAction(static_cast<int>(action) - static_cast<int>(KeyAction::TargetLeftAct));
        }
        return true;
    case KeyAction::PersonalPowerAct:
    case KeyAction::PersonalMedicalAct:
    case KeyAction::PersonalOtherAct:
    case KeyAction::PersonalMinesAct:
        if (_hud) {
            _hud->activatePersonalAction(static_cast<int>(action) - static_cast<int>(KeyAction::PersonalPowerAct));
        }
        return true;
    case KeyAction::DefaultAction:
        if (_module) {
            if (auto selected = _module->area()->selectedObject()) {
                _module->onObjectClick(selected);
            }
        }
        return true;
    case KeyAction::CancelCombat:
        if (_reviveHoldActive) {
            cancelHoldRevive();
        }
        if (_coop && _coop->isClient()) {
            _coop->submitRequest(net::CommandType::Cancel, 0, 1);
        } else if (leader) {
            leader->cancelCombat();
        }
        return true;
    case KeyAction::SwitchWeapons:
        // As the HUD's swap button (both layouts).
        if (leader) {
            requestWeaponSwitch(*this, *leader);
        }
        return true;
    case KeyAction::ClearOneAction:
        if (_reviveHoldActive) {
            cancelHoldRevive();
        }
        if (_coop && _coop->isClient()) {
            _coop->submitRequest(net::CommandType::Cancel, 0, 2);
        } else if (leader) {
            leader->cancelLastQueuedAction();
        }
        return true;
    case KeyAction::Stealth:
        toggleStealthAsKey();
        return true;
    case KeyAction::CoopPing:
        if (!_coop) {
            return false;
        }
        pingAtCursor();
        return true;
    case KeyAction::TacticalRoll:
        if (_reviveHoldActive) {
            cancelHoldRevive();
        }
        if (_coop && _coop->isClient()) {
            _coop->submitRequest(net::CommandType::UsePower, _coop->controlledHostId(),
                                 tactical_abilities::kTacticalRoll);
            return true;
        }
        if (leader && leader->attributes().hasSpell(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
            if (auto spell = _services.game.spells.get(static_cast<SpellType>(tactical_abilities::kTacticalRoll))) {
                auto action = newAction<CastSpellAtObjectAction>(std::move(spell), std::move(leader), std::nullopt);
                action->setUserAction(true);
                leader->clearAllActions();
                leader->addAction(std::move(action));
                return true;
            }
        }
        return false;
    case KeyAction::FormPrev:
        return cycleActiveForm(-1);
    case KeyAction::FormNext:
        return cycleActiveForm(+1);
    case KeyAction::QuickWheel:
        openQuickWheel();
        return true;
    case KeyAction::ToggleMount:
        return leader ? requestToggleMount(*leader, 0) : false;
    default:
        // Bound but not acted on yet (Quickload): design note p1_ui.
        return false;
    }
}

bool Game::handleKeyActionUp(KeyAction action) {
    switch (action) {
    case KeyAction::QuickWheel:
        if (_quickWheel.isOpen()) {
            closeQuickWheel(true);
            return true;
        }
        return false;
    case KeyAction::SelectNext:
        if (_reviveHoldActive) {
            cancelHoldRevive();
            return true;
        }
        return false;
    default:
        return false;
    }
}

bool Game::handleEscape() {
    if (_quickWheel.isOpen()) {
        closeQuickWheel(false);
        return true;
    }
    if (_reviveHoldActive) {
        cancelHoldRevive();
    }
    switch (_screen) {
    case Screen::InGame:
        // keymap.2da "GUI": the game menu, on its options page.
        openInGameMenu(InGameMenuTab::Options);
        return true;
    case Screen::InGameMenu:
        openInGame();
        return true;
    case Screen::MainMenu:
    case Screen::Loading:
    case Screen::Conversation:
    case Screen::None:
        return false;
    default:
        if (auto gui = getScreenGUI()) {
            return gui->activateCancel();
        }
        return false;
    }
}

bool Game::handleChatInput(const input::Event &event) {
    // Co-op chat line (coopchatui.h): Enter (or '/') opens it in the world,
    // Ctrl+H toggles visibility, and typing edits/sends on the active MMO channel.
    if (!_coop) {
        return false;
    }
    bool inWorld = !_movie && _screen == Screen::InGame &&
                   (_cameraType == CameraType::ThirdPerson || _cameraType == CameraType::FirstPerson);
    if (!_chatInput.isOpen()) {
        if (!inWorld) {
            return false;
        }
        if (event.type == input::EventType::KeyDown && !event.key.repeat) {
            if (event.key.code == input::KeyCode::H &&
                (event.key.mod & input::KeyModifiers::control) != 0 &&
                (event.key.mod & (input::KeyModifiers::alt | input::KeyModifiers::gui)) == 0) {
                _coop->chatLog().setHidden(!_coop->chatLog().hidden());
                saveChatSettings();
                return true;
            }
            if (event.key.code == input::KeyCode::Slash &&
                (event.key.mod & (input::KeyModifiers::control | input::KeyModifiers::alt | input::KeyModifiers::gui | input::KeyModifiers::shift)) == 0) {
                _chatInput.openWithPrefix("/");
                _coop->chatLog().setOpen(true);
                if (_coop->chatLog().hidden()) {
                    _coop->chatLog().setHidden(false);
                    saveChatSettings();
                }
                return true;
            }
        }
    }
    auto result = _chatInput.handle(event, _keymap.keyFor(KeyAction::CoopChat));
    applyChatInputResult(result, _coop->chatLog());
    switch (result) {
    case CoopChatInput::Result::Ignored:
        return false;
    case CoopChatInput::Result::Opened:
        if (_coop->chatLog().hidden()) {
            _coop->chatLog().setHidden(false);
            saveChatSettings();
        }
        return true;
    case CoopChatInput::Result::Send: {
        auto prevCh = _chatInput.sendChannel();
        auto sub = _chatInput.takeSubmission();
        if (sub.action == CoopChatInput::OutgoingSubmission::Action::ClearLog) {
            _coop->chatLog().clear();
        } else if (sub.action == CoopChatInput::OutgoingSubmission::Action::HideWindow) {
            _coop->chatLog().setHidden(true);
            saveChatSettings();
        } else if (sub.action == CoopChatInput::OutgoingSubmission::Action::SendChat && !sub.text.empty()) {
            if (!_coop->chatSayMmo(sub.channel, sub.text)) {
                info("coop chat: the line was not sent");
            }
        }
        if (_chatInput.sendChannel() != prevCh) {
            saveChatSettings();
        }
        return true;
    }
    default:
        return true;
    }
}

bool Game::pingAtCursor() {
    if (!_coop || !_module || !_module->area()) {
        return false;
    }
    auto area = _module->area();
    if (auto *object = area->getObjectAt(_cursorPosition.x, _cursorPosition.y)) {
        return _coop->pingAt(object->position(), object->id());
    }
    // The ground under the cursor: the camera ray meets the leader's height,
    // then the walkmesh gives the elevation there.
    auto leader = _party.getLeader();
    glm::vec3 point = leader ? leader->position() : glm::vec3(0.0f);
    auto camera = getActiveCamera();
    auto cameraNode = camera ? camera->cameraSceneNode() : nullptr;
    auto graphicsCamera = cameraNode ? cameraNode->camera() : nullptr;
    if (graphicsCamera) {
        float width = static_cast<float>(_options.graphics.width);
        float height = static_cast<float>(_options.graphics.height);
        glm::vec4 viewport(0.0f, 0.0f, width, height);
        glm::vec3 window(static_cast<float>(_cursorPosition.x), height - static_cast<float>(_cursorPosition.y), 0.0f);
        glm::vec3 nearPoint = glm::unProject(window, graphicsCamera->view(), graphicsCamera->projection(), viewport);
        window.z = 1.0f;
        glm::vec3 farPoint = glm::unProject(window, graphicsCamera->view(), graphicsCamera->projection(), viewport);
        glm::vec3 dir = farPoint - nearPoint;
        if (std::abs(dir.z) > 1e-5f) {
            float t = (point.z - nearPoint.z) / dir.z;
            if (t > 0.0f && t < 1.0f) {
                point = nearPoint + dir * t;
                scene::Collision collision;
                if (_services.scene.graphs.get(kSceneMain).testElevation(point, collision)) {
                    point.z = collision.intersection.z;
                }
            }
        }
    }
    return _coop->pingAt(point, 0);
}

} // namespace game

} // namespace reone

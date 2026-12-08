/* Copyright (c) 2026 The reone project contributors */

// Co-op name tags above each player's character, and presentation-only HUD
// portraits for guest characters (stand-ins, Free Mode guests). Text and flat
// quads in the engine's HUD font plus the creature's own portrait texture, so
// the K1 and K2 layouts share it and it adds nothing to the party table.

#include "reone/game/gui/hud.h"

#include "reone/game/coopsession.h"
#include "reone/game/game.h"
#include "reone/game/object/area.h"
#include "reone/game/object/camera.h"
#include "reone/game/object/creature.h"
#include "reone/game/object/module.h"
#include "reone/game/party.h"
#include "reone/graphics/camera.h"
#include "reone/graphics/context.h"
#include "reone/graphics/font.h"
#include "reone/graphics/mesh.h"
#include "reone/graphics/meshregistry.h"
#include "reone/graphics/shaderregistry.h"
#include "reone/graphics/texture.h"
#include "reone/graphics/uniforms.h"
#include "reone/resource/provider/fonts.h"
#include "reone/scene/node/camera.h"

#include <algorithm>
#include <cmath>

#include <glm/gtc/matrix_transform.hpp>

using namespace reone::graphics;

namespace reone {

namespace game {

namespace {

void fillRect(ServicesView &services, glm::vec2 position, glm::vec2 size, glm::vec4 color) {
    glm::mat4 transform(1.0f);
    transform = glm::translate(transform, glm::vec3(position.x, position.y, 0.0f));
    transform = glm::scale(transform, glm::vec3(size.x, size.y, 1.0f));
    services.graphics.uniforms.setLocals([transform, color](auto &locals) {
        locals.reset();
        locals.model = transform;
        locals.color = color;
    });
    services.graphics.context.useProgram(services.graphics.shaderRegistry.get(ShaderProgramId::mvpColor));
    services.graphics.meshRegistry.get(MeshName::quad).draw(services.graphics.statistic);
}

glm::vec3 tint(uint8_t index) {
    auto c = chatColour(index);
    return glm::vec3(c.r, c.g, c.b);
}

std::vector<std::string> wrapHudText(const Font &font, const std::string &text, float textScale, float maxWidth, size_t maxLines) {
    std::vector<std::string> lines;
    if (text.empty() || maxLines == 0) {
        return lines;
    }
    auto fitWithEllipsis = [&](std::string s) {
        if (font.measure(s, textScale) <= maxWidth) {
            return s;
        }
        while (s.size() > 1 && font.measure(s + "...", textScale) > maxWidth) {
            s.pop_back();
        }
        return s + "...";
    };
    std::vector<std::string> words;
    size_t pos = 0;
    while (pos < text.size()) {
        while (pos < text.size() && (text[pos] == ' ' || text[pos] == '\t' || text[pos] == '\n')) {
            ++pos;
        }
        if (pos >= text.size()) {
            break;
        }
        size_t end = pos;
        while (end < text.size() && text[end] != ' ' && text[end] != '\t' && text[end] != '\n') {
            ++end;
        }
        words.push_back(text.substr(pos, end - pos));
        pos = end;
    }
    if (words.empty()) {
        return lines;
    }
    std::string cur;
    for (size_t i = 0; i < words.size(); ++i) {
        const std::string &w = words[i];
        std::string cand = cur.empty() ? w : (cur + " " + w);
        if (font.measure(cand, textScale) <= maxWidth) {
            cur = std::move(cand);
            continue;
        }
        if (lines.size() + 1 >= maxLines) {
            std::string tail = cur.empty() ? w : cand;
            for (size_t j = i + 1; j < words.size(); ++j) {
                tail += " " + words[j];
            }
            lines.push_back(fitWithEllipsis(std::move(tail)));
            cur.clear();
            break;
        }
        if (cur.empty()) {
            lines.push_back(fitWithEllipsis(w));
        } else {
            lines.push_back(std::move(cur));
            cur = font.measure(w, textScale) <= maxWidth ? w : fitWithEllipsis(w);
        }
    }
    if (!cur.empty() && lines.size() < maxLines) {
        lines.push_back(std::move(cur));
    }
    return lines;
}

} // namespace

BossHudLayout computeBossHudLayout(
    const std::string &rawBossName,
    int phase,
    int maxPhase,
    int hp,
    int maxHp,
    float boxW,
    float pad,
    float scale,
    const std::function<float(std::string_view, float)> &measureFn) {
    BossHudLayout out;
    out.innerWidth = std::max(60.0f, boxW - 2.0f * pad);
    out.gutter = std::max(12.0f, 12.0f * scale);

    auto pos = rawBossName.find(" -> ");
    std::string bossPart = pos == std::string::npos ? rawBossName : rawBossName.substr(0, pos);
    std::string targetPart = pos == std::string::npos ? std::string() : rawBossName.substr(pos + 4);

    out.rightLine = "[P" + std::to_string(phase) + "/" + std::to_string(maxPhase) + "] " +
                    std::to_string(hp) + " / " + std::to_string(maxHp);

    float bossScale = scale * 0.92f;
    float rightScale = scale * 0.84f;
    float targetScale = scale * 0.78f;

    auto fitClip = [&](std::string s, float textScale, float maxWidth) {
        if (s.empty() || measureFn(s, textScale) <= maxWidth) {
            return s;
        }
        while (!s.empty() && measureFn(s + "...", textScale) > maxWidth) {
            while (!s.empty() && (static_cast<unsigned char>(s.back()) & 0xC0) == 0x80) {
                s.pop_back();
            }
            if (!s.empty()) {
                s.pop_back();
            }
        }
        while (!s.empty() && s.back() == ' ') {
            s.pop_back();
        }
        if (s.empty()) {
            return measureFn("...", textScale) <= maxWidth ? std::string("...") : std::string();
        }
        return s + "...";
    };

    out.rightWidth = measureFn(out.rightLine, rightScale);
    float maxBossW = std::max(24.0f, out.innerWidth - out.rightWidth - out.gutter);
    out.bossLine = fitClip(std::move(bossPart), bossScale, maxBossW);
    out.bossWidth = measureFn(out.bossLine, bossScale);

    if (!targetPart.empty()) {
        out.targetLine = fitClip("Target: " + targetPart, targetScale, out.innerWidth);
        out.targetWidth = measureFn(out.targetLine, targetScale);
    }
    return out;
}

bool HUD::coopOverlaysShown() const {
    auto *coop = _game.coop();
    if (!coop || !_game.coopNameTags()) {
        return false;
    }
    // Hidden in conversations, cutscenes (a scripted camera), movies and minigames.
    if (_game.currentScreen() != Game::Screen::InGame || _game.isMoviePlaying() || _game.miniGame()) {
        return false;
    }
    auto camera = _game.cameraType();
    return camera == CameraType::ThirdPerson || camera == CameraType::FirstPerson;
}

void HUD::renderCoopNameTags() {
    _coopPortraits.clear();
    if (!coopOverlaysShown()) {
        return;
    }
    auto *coop = _game.coop();
    auto presences = coop->presences();
    if (presences.empty()) {
        return;
    }
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale;
    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });

    std::shared_ptr<graphics::Camera> graphicsCamera;
    if (auto camera = _game.getActiveCamera()) {
        if (auto node = camera->cameraSceneNode()) {
            graphicsCamera = node->camera();
        }
    }
    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
        if (!graphicsCamera) {
            return;
        }
        glm::vec4 viewport(0.0f, 0.0f, 1.0f, 1.0f);
        float pad = 4.0f * scale;
        float lineHeight = font.height() * scale * 1.2f;
        const auto &mmoHud = coop->mmoHudState();
        std::set<uint32_t> partyLocalIds;
        std::set<uint32_t> pvpLocalIds;
        uint32_t carrierLocalId = mmoHud.carrierHostId ? coop->resolveLocalEntityId(mmoHud.carrierHostId) : 0;
        for (uint32_t hid : mmoHud.partyHostIds) {
            partyLocalIds.insert(coop->resolveLocalEntityId(hid));
        }
        for (uint32_t hid : mmoHud.pvpHostileHostIds) {
            pvpLocalIds.insert(coop->resolveLocalEntityId(hid));
        }

        for (const auto &presence : presences) {
            const auto &creature = *presence.object;
            if (!creature.visible() || creature.isDead()) {
                continue;
            }
            glm::vec3 position = creature.position() + glm::vec3(0.0f, 0.0f, 1.9f);
            if (glm::dot(graphicsCamera->forward(), position - graphicsCamera->position()) <= 0.0f ||
                glm::distance(graphicsCamera->position(), position) > 40.0f) {
                continue;
            }
            glm::vec3 p = glm::project(position, graphicsCamera->view(), graphicsCamera->projection(), viewport);
            float x = p.x * options.width;
            float y = (1.0f - p.y) * options.height;
            uint32_t cid = creature.id();
            bool isPvp = pvpLocalIds.count(cid) > 0;
            bool isParty = partyLocalIds.count(cid) > 0;
            bool isCarrier = (carrierLocalId != 0 && cid == carrierLocalId);
            std::string displayName = presence.name;
            glm::vec3 nameColor = tint(presence.colour);
            if (isPvp) {
                displayName = "[PVP] " + displayName;
                nameColor = glm::vec3(1.0f, 0.34f, 0.34f);
            } else if (isParty) {
                displayName = "[PARTY] " + displayName;
            }
            float width = font.measure(displayName, scale);
            glm::vec4 bg = isPvp ? glm::vec4(0.28f, 0.04f, 0.06f, 0.72f) : glm::vec4(0.0f, 0.0f, 0.0f, 0.55f);
            fillRect(_services, {x - width * 0.5f - pad, y - lineHeight * 0.5f}, {width + 2.0f * pad, lineHeight}, bg);
            font.render(displayName, glm::vec3(x, y, 0.0f), glm::vec4(nameColor, 1.0f), TextGravity::CenterCenter, scale);
            if (isCarrier) {
                std::string crown = "[HOLOCRON CARRIER]";
                float cw = font.measure(crown, scale * 0.85f);
                float cy = y - lineHeight * 1.1f;
                fillRect(_services, {x - cw * 0.5f - pad, cy - lineHeight * 0.45f}, {cw + 2.0f * pad, lineHeight * 0.9f},
                         glm::vec4(0.24f, 0.16f, 0.02f, 0.82f));
                font.render(crown, glm::vec3(x, cy, 0.0f), glm::vec4(1.0f, 0.84f, 0.24f, 1.0f), TextGravity::CenterCenter, scale * 0.85f);
            }
        }

        // 3D Force Combo Primer countdown indicators over primed targets
        for (const auto &primer : mmoHud.primers) {
            if (primer.secondsLeft <= 0.05f || primer.hostTargetId == 0) {
                continue;
            }
            uint32_t localId = coop->resolveLocalEntityId(primer.hostTargetId);
            auto obj = _game.getObjectById(localId);
            auto *creature = obj ? dynamic_cast<Creature *>(obj.get()) : nullptr;
            if (!creature || !creature->visible() || creature->isDead()) {
                continue;
            }
            glm::vec3 position = creature->position() + glm::vec3(0.0f, 0.0f, 2.38f);
            if (glm::dot(graphicsCamera->forward(), position - graphicsCamera->position()) <= 0.0f ||
                glm::distance(graphicsCamera->position(), position) > 45.0f) {
                continue;
            }
            glm::vec3 p = glm::project(position, graphicsCamera->view(), graphicsCamera->projection(), viewport);
            float x = p.x * options.width;
            float y = (1.0f - p.y) * options.height;
            std::string tag = "[PRIMER: " + primer.label + " - DETONATE!]";
            float pw = std::max(150.0f * scale, font.measure(tag, scale * 0.88f) + 2.0f * pad);
            float barH = 4.0f * scale;
            fillRect(_services, {x - pw * 0.5f, y - lineHeight * 0.52f}, {pw, lineHeight + barH + 2.0f * scale},
                     glm::vec4(0.04f, 0.12f, 0.20f, 0.88f));
            font.render(tag, glm::vec3(x, y - 2.0f * scale, 0.0f), glm::vec4(0.38f, 0.94f, 1.0f, 1.0f),
                        TextGravity::CenterCenter, scale * 0.88f);
            float frac = std::clamp(primer.secondsLeft / 5.0f, 0.0f, 1.0f);
            fillRect(_services, {x - pw * 0.5f + 2.0f * scale, y + lineHeight * 0.42f},
                     {(pw - 4.0f * scale) * frac, barH}, glm::vec4(1.0f, 0.82f, 0.22f, 1.0f));
        }
    });

    std::vector<PortraitSource> sources;
    for (const auto &presence : presences) {
        if (presence.outsideParty && !presence.own) {
            if (auto creature = std::dynamic_pointer_cast<Creature>(presence.object)) {
                if (_seatedGuestIds.count(creature->id()) > 0) {
                    continue; // in a party portrait already (partyseats.h); its name tag stays
                }
                sources.push_back({std::move(creature), presence.name, presence.colour});
            }
        }
    }
    renderCoopPortraits(sources, scale);
}

void HUD::renderCoopPortraits(const std::vector<PortraitSource> &sources, float scale) {
    const auto &options = _game.options().graphics;
    auto &font = *_guestListFont;
    float size = 52.0f * scale;
    float gap = 6.0f * scale;
    float right = static_cast<float>(options.width) - 12.0f * scale;
    float top = 12.0f * scale;
    if (_controls.LBL_MAPVIEW) {
        const auto &extent = _controls.LBL_MAPVIEW->extent();
        right = static_cast<float>(_gui->controlOffset().x + extent.left + extent.width);
        top = static_cast<float>(_gui->controlOffset().y + extent.top + extent.height) + 8.0f * scale;
        // The Free Mode guest list is drawn first.
        auto *coop = _game.coop();
        if (coop && coop->freeMode()) {
            // Less the guests a party portrait shows: the list skips their lines.
            size_t listed = coop->guestList().size();
            listed -= std::min(listed, _seatedGuestNames.size());
            top += static_cast<float>(listed) * font.height() * scale * 1.15f;
        }
    }
    float x = right - size;
    float y = top;
    float labelHeight = font.height() * scale * 1.6f;
    for (const auto &presence : sources) {
        const auto &creature = presence.creature;
        _coopPortraits.push_back({creature, glm::vec4(x - 4.0f * scale, y - 4.0f * scale, size + 8.0f * scale, size + 12.0f * scale + labelHeight)});
        auto status = memberStatus(_services.resource.twoDas, *creature);
        float share = creature->maxHitPoints() > 0 ? std::clamp(static_cast<float>(creature->currentHitPoints()) / creature->maxHitPoints(), 0.0f, 1.0f) : 0.0f;
        bool selected = _game.module() && _game.module()->area() && _game.module()->area()->selectedObject() == creature;
        glm::vec3 colour = tint(presence.colour);
        _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
            // Frame in the player's colour (white when selected), then the portrait.
            float frame = (selected ? 3.0f : 2.0f) * scale;
            fillRect(_services, {x - frame, y - frame}, {size + 2.0f * frame, size + 2.0f * frame}, selected ? glm::vec4(1.0f) : glm::vec4(colour, 1.0f));
            fillRect(_services, {x, y}, {size, size}, glm::vec4(0.0f, 0.0f, 0.0f, 1.0f));
            if (auto portrait = creature->portrait()) {
                _services.graphics.context.bindTexture(*portrait);
                glm::mat4 transform(1.0f);
                transform = glm::translate(transform, glm::vec3(x, y, 0.0f));
                transform = glm::scale(transform, glm::vec3(size, size, 1.0f));
                _services.graphics.uniforms.setLocals([transform](auto &locals) {
                    locals.reset();
                    locals.model = transform;
                });
                _services.graphics.context.useProgram(_services.graphics.shaderRegistry.get(ShaderProgramId::mvpTexture));
                _services.graphics.meshRegistry.get(MeshName::quad).draw(_services.graphics.statistic);
            }
            // Status markers: down darkens it red; chips for cannot-act, effects and combat.
            if (status.down) {
                fillRect(_services, {x, y}, {size, size}, glm::vec4(0.6f, 0.0f, 0.0f, 0.55f));
            }
            float chip = 8.0f * scale;
            if (status.debilitated) {
                fillRect(_services, {x, y}, {chip, chip}, glm::vec4(1.0f, 0.85f, 0.2f, 1.0f));
            }
            if (status.helped) {
                fillRect(_services, {x + size - chip, y}, {chip, chip}, glm::vec4(0.3f, 0.8f, 1.0f, 1.0f));
            }
            if (status.hindered) {
                fillRect(_services, {x + size - chip, y + chip + scale}, {chip, chip}, glm::vec4(1.0f, 0.3f, 0.3f, 1.0f));
            }
            if (creature->isInCombat()) {
                fillRect(_services, {x, y + size - chip}, {chip, chip}, glm::vec4(1.0f, 0.5f, 0.1f, 1.0f));
            }
            // Health bar + Force Point bar under it, then the name.
            float barTop = y + size + 2.0f * scale;
            float barHeight = 5.0f * scale;
            float fpHeight = 4.0f * scale;
            glm::vec4 bar = share > 0.5f ? glm::vec4(0.3f, 0.85f, 0.3f, 1.0f) : share > 0.25f ? glm::vec4(0.95f, 0.8f, 0.2f, 1.0f) : glm::vec4(0.9f, 0.25f, 0.2f, 1.0f);
            fillRect(_services, {x, barTop}, {size, barHeight}, glm::vec4(0.0f, 0.0f, 0.0f, 0.7f));
            fillRect(_services, {x, barTop}, {size * share, barHeight}, bar);

            int curFp = creature->currentForce();
            int maxFp = creature->maxForcePoints();
            if (auto *hudCoop = _game.coop()) {
                for (const auto &[hid, fpair] : hudCoop->mmoHudState().fpByHostId) {
                    if (hudCoop->resolveLocalEntityId(hid) == creature->id()) {
                        curFp = fpair.first;
                        maxFp = fpair.second;
                        break;
                    }
                }
            }
            float nameYOffset = barTop + barHeight;
            if (maxFp > 0) {
                float fpTop = barTop + barHeight + 1.5f * scale;
                float fpShare = std::clamp(static_cast<float>(curFp) / static_cast<float>(maxFp), 0.0f, 1.0f);
                fillRect(_services, {x, fpTop}, {size, fpHeight}, glm::vec4(0.0f, 0.0f, 0.0f, 0.7f));
                fillRect(_services, {x, fpTop}, {size * fpShare, fpHeight}, glm::vec4(0.22f, 0.62f, 1.0f, 1.0f));
                nameYOffset = fpTop + fpHeight;
            }
            font.render(presence.name, glm::vec3(x + size * 0.5f, nameYOffset + font.height() * scale * 0.7f, 0.0f), glm::vec4(colour, 1.0f),
                        TextGravity::CenterCenter, scale);
        });
        y += size + gap + 11.0f * scale + labelHeight;
    }
}

bool HUD::handleCoopPortraitClick(const input::Event &event) {
    if (event.type != input::EventType::MouseButtonDown || event.button.button != input::MouseButton::Left || _coopPortraits.empty()) {
        return false;
    }
    auto module = _game.module();
    if (!module || !module->area()) {
        return false;
    }
    for (const auto &entry : _coopPortraits) {
        const auto &r = entry.rect;
        if (event.button.x >= r.x && event.button.x <= r.x + r.z && event.button.y >= r.y && event.button.y <= r.y + r.w) {
            // Selecting it targets it like any creature clicked in the world.
            module->area()->selectObject(entry.creature);
            return true;
        }
    }
    return false;
}

float HUD::mmoSidePanelTopY(float panelX, float panelW, float scale, float screenHeight) const {
    float topY = 14.0f * scale;
    if (!_gui) {
        return topY;
    }
    const auto &offset = _gui->controlOffset();
    float bandLeft = panelX - 8.0f * scale;
    float bandRight = panelX + panelW + 8.0f * scale;
    const gui::Control *topStrip[] = {
        _controls.LBL_MENUBG.get(),
        _controls.BTN_EQU.get(),
        _controls.BTN_INV.get(),
        _controls.BTN_CHAR.get(),
        _controls.BTN_ABI.get(),
        _controls.BTN_MSG.get(),
        _controls.BTN_JOU.get(),
        _controls.BTN_MAP.get(),
        _controls.BTN_OPT.get(),
        _controls.BTN_MINIMAP.get(),
        _controls.LBL_MOULDING1.get(),
        _controls.LBL_MOULDING2.get(),
        _controls.LBL_MOULDING3.get(),
    };
    for (const auto *ctrl : topStrip) {
        if (!ctrl) {
            continue;
        }
        const auto &ext = ctrl->extent();
        if (ext.width <= 0 || ext.height <= 0) {
            continue;
        }
        float ctrlLeft = static_cast<float>(offset.x + ext.left);
        float ctrlRight = ctrlLeft + static_cast<float>(ext.width);
        float ctrlTop = static_cast<float>(offset.y + ext.top);
        float ctrlBottom = ctrlTop + static_cast<float>(ext.height);
        if (ctrlBottom > 0.0f && ctrlTop < screenHeight * 0.35f &&
            ctrlRight > bandLeft && ctrlLeft < bandRight) {
            topY = std::max(topY, ctrlBottom + 10.0f * scale);
        }
    }
    return topY;
}

void HUD::renderMmoHudOverlays() {
    auto *coop = _game.coop();
    if (!coopOverlaysShown() || !coop || !coop->mmoHudState().active) {
        return;
    }
    const auto &hudState = coop->mmoHudState();
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::clamp(std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale, 0.85f, 3.2f);
    float pad = 8.0f * scale;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });
    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                        // 1. Top-Center Raid Boss & Force Ward Shield Frame
                        if (hudState.bossActive && !hudState.bossName.empty()) {
                            float boxW = std::clamp(410.0f * scale, 280.0f, static_cast<float>(options.width) * 0.46f);
                            auto layout = computeBossHudLayout(
                                hudState.bossName,
                                hudState.bossPhase,
                                hudState.bossMaxPhase,
                                hudState.bossHp,
                                hudState.bossMaxHp,
                                boxW,
                                pad,
                                scale,
                                [&font](std::string_view text, float s) { return font.measure(text, s); });
                            bool hasTarget = !layout.targetLine.empty();
                            float baseH = (hudState.bossWardActive ? 68.0f : 44.0f) + (hasTarget ? 14.0f : 0.0f);
                            float boxH = baseH * scale;
                            float boxX = (static_cast<float>(options.width) - boxW) * 0.5f;
                            float boxY = 12.0f * scale;
                            float borderPx = std::max(1.5f, 1.5f * scale);
                            glm::vec4 frameBorder = hudState.bossWardActive
                                                        ? glm::vec4(0.32f, 0.88f, 1.0f, 0.96f)
                                                        : glm::vec4(0.88f, 0.24f, 0.24f, 0.94f);
                            fillRect(_services, {boxX - borderPx, boxY - borderPx}, {boxW + 2.0f * borderPx, boxH + 2.0f * borderPx}, frameBorder);
                            fillRect(_services, {boxX, boxY}, {boxW, boxH}, glm::vec4(0.05f, 0.06f, 0.11f, 0.90f));

                            if (!layout.bossLine.empty()) {
                                font.render(layout.bossLine, glm::vec3(boxX + pad, boxY + 12.0f * scale, 0.0f),
                                            glm::vec4(1.0f, 0.86f, 0.42f, 1.0f), TextGravity::RightCenter, scale * 0.92f);
                            }
                            font.render(layout.rightLine, glm::vec3(boxX + boxW - pad, boxY + 12.0f * scale, 0.0f),
                                        glm::vec4(0.95f, 0.96f, 1.0f, 1.0f), TextGravity::LeftCenter, scale * 0.84f);
                            if (hasTarget) {
                                font.render(layout.targetLine, glm::vec3(boxX + pad, boxY + 26.0f * scale, 0.0f),
                                            glm::vec4(1.0f, 0.78f, 0.56f, 1.0f), TextGravity::RightCenter, scale * 0.78f);
                            }

                            float hpShare = std::clamp(static_cast<float>(hudState.bossHp) / static_cast<float>(std::max(1, hudState.bossMaxHp)), 0.0f, 1.0f);
                            float barW = boxW - 2.0f * pad;
                            float barY = boxY + (hasTarget ? 37.0f : 24.0f) * scale;
                            float barH = 11.0f * scale;
                            fillRect(_services, {boxX + pad, barY}, {barW, barH}, glm::vec4(0.0f, 0.0f, 0.0f, 0.80f));
                            fillRect(_services, {boxX + pad, barY}, {barW * hpShare, barH}, glm::vec4(0.86f, 0.16f, 0.18f, 1.0f));

                            if (hudState.bossWardActive) {
                                float wardY = barY + barH + 5.0f * scale;
                                float wardH = 8.0f * scale;
                                fillRect(_services, {boxX + pad, wardY}, {barW, wardH}, glm::vec4(0.06f, 0.14f, 0.24f, 0.95f));
                                fillRect(_services, {boxX + pad + 1.0f, wardY + 1.0f}, {barW - 2.0f, std::max(2.0f, wardH - 2.0f)},
                                         glm::vec4(0.28f, 0.86f, 1.0f, 0.96f));
                                font.render("FORCE WARD (80% DR) - 2P COMBO OR GRENADE!",
                                            glm::vec3(boxX + boxW * 0.5f, wardY + wardH + 9.0f * scale, 0.0f),
                                            glm::vec4(0.42f, 0.95f, 1.0f, 1.0f), TextGravity::CenterCenter, scale * 0.78f);
                            }
                        }

                        // 2. Sanctuary Badge & Objective Tracker (docked on opposite top corner from LBL_MAPVIEW)
                        bool minimapLeft = _controls.LBL_MAPVIEW &&
                                           (_gui->controlOffset().x + _controls.LBL_MAPVIEW->extent().left) < (static_cast<float>(options.width) * 0.4f);
                        float panelW = std::clamp(310.0f * scale, 210.0f, static_cast<float>(options.width) * 0.26f);
                        float panelX = minimapLeft ? (static_cast<float>(options.width) - panelW - 14.0f * scale) : (14.0f * scale);
                        float curY = mmoSidePanelTopY(panelX, panelW, scale, static_cast<float>(options.height));

                        if (hudState.inSanctuary) {
                            std::string sBadge = "[SANCTUARY - SAFE ZONE]";
                            float sh = 24.0f * scale;
                            fillRect(_services, {panelX - 1.5f, curY - 1.5f}, {panelW + 3.0f, sh + 3.0f}, glm::vec4(0.22f, 0.86f, 0.48f, 0.95f));
                            fillRect(_services, {panelX, curY}, {panelW, sh}, glm::vec4(0.04f, 0.16f, 0.10f, 0.88f));
                            font.render(sBadge, glm::vec3(panelX + panelW * 0.5f, curY + sh * 0.5f, 0.0f),
                                        glm::vec4(0.42f, 1.0f, 0.62f, 1.0f), TextGravity::CenterCenter, scale * 0.88f);
                            curY += sh + 6.0f * scale;
                        }

                        if (!hudState.objectiveTitle.empty()) {
                            float innerW = std::max(80.0f, panelW - 2.0f * pad);
                            float titleScale = scale * 0.86f;
                            float detailScale = scale * 0.78f;
                            auto titleLines = wrapHudText(font, hudState.objectiveTitle, titleScale, innerW, 2);
                            auto detailLines = wrapHudText(font, hudState.objectiveDetail, detailScale, innerW, 3);
                            float titleLineH = std::max(14.0f * scale, font.height() * titleScale * 1.15f);
                            float detailLineH = std::max(13.0f * scale, font.height() * detailScale * 1.15f);
                            float oh = 10.0f * scale +
                                       static_cast<float>(titleLines.size()) * titleLineH +
                                       (detailLines.empty() ? 0.0f : (3.0f * scale + static_cast<float>(detailLines.size()) * detailLineH));
                            fillRect(_services, {panelX - 1.5f, curY - 1.5f}, {panelW + 3.0f, oh + 3.0f}, glm::vec4(0.25f, 0.64f, 0.96f, 0.88f));
                            fillRect(_services, {panelX, curY}, {panelW, oh}, glm::vec4(0.04f, 0.07f, 0.14f, 0.86f));
                            float lineY = curY + 6.0f * scale + titleLineH * 0.5f;
                            for (const auto &ln : titleLines) {
                                font.render(ln, glm::vec3(panelX + pad, lineY, 0.0f),
                                            glm::vec4(1.0f, 0.84f, 0.32f, 1.0f), TextGravity::RightCenter, titleScale);
                                lineY += titleLineH;
                            }
                            if (!detailLines.empty()) {
                                lineY += 2.0f * scale;
                                for (const auto &ln : detailLines) {
                                    font.render(ln, glm::vec3(panelX + pad, lineY, 0.0f),
                                                glm::vec4(0.90f, 0.95f, 1.0f, 1.0f), TextGravity::RightCenter, detailScale);
                                    lineY += detailLineH;
                                }
                            }
                        }
                    });
                });
            });
        });
    });
}

void HUD::renderCoopReconnectOverlay() {
    auto *coop = _game.coop();
    if (!coop || !coop->isReconnectingToHost() || _game.currentScreen() != Game::Screen::InGame) {
        return;
    }
    const auto &options = _game.options().graphics;
    std::string fontResRef(options.width > 1279 ? "fnt_d16x16b" : "fnt_d16x16a");
    if (!_guestListFont) {
        _guestListFont = _services.resource.fonts.get(fontResRef);
    }
    if (!_guestListFont) {
        return;
    }
    auto &font = *_guestListFont;
    float scale = std::clamp(std::min(options.width / 800.0f, options.height / 600.0f) * options.guiScale * options.guiTextScale, 0.85f, 3.0f);

    bool updating = coop->isServerRestarting();
    std::string title = updating
                            ? "SERVER UPDATING - HOLDING YOUR CONNECTION"
                            : "CONNECTION INTERRUPTED - RECONNECTING...";
    std::string detail = coop->serverRestartMessage();
    if (detail.empty()) {
        detail = updating
                     ? "Stay in game - your character will rejoin automatically when the server returns."
                     : "Waiting for host response. Keeping your live world state active...";
    } else {
        detail += "  |  Stay in game - automatic rejoin queued.";
    }

    float titleW = font.measure(title, scale * 1.05f);
    float detailW = font.measure(detail, scale * 0.85f);
    float boxW = std::clamp(std::max(titleW, detailW) + 56.0f * scale, 420.0f * scale, static_cast<float>(options.width) * 0.88f);
    float boxH = 68.0f * scale;
    float boxX = (static_cast<float>(options.width) - boxW) * 0.5f;
    float boxY = 84.0f * scale;

    _services.graphics.uniforms.setGlobals([&options](auto &globals) {
        globals.reset();
        globals.projection = glm::ortho(0.0f, static_cast<float>(options.width), static_cast<float>(options.height), 0.0f, 0.0f, 100.0f);
        globals.projectionInv = glm::inverse(globals.projection);
    });
    _services.graphics.context.withViewport({0, 0, options.width, options.height}, [&]() {
        _services.graphics.context.withDepthTestMode(DepthTestMode::None, [&]() {
            _services.graphics.context.withDepthMask(false, [&]() {
                _services.graphics.context.withFaceCullMode(FaceCullMode::None, [&]() {
                    _services.graphics.context.withBlendMode(BlendMode::Normal, [&]() {
                        glm::vec4 border = updating ? glm::vec4(0.95f, 0.72f, 0.22f, 0.98f) : glm::vec4(0.25f, 0.80f, 1.0f, 0.98f);
                        float borderPx = std::max(2.0f, 2.0f * scale);
                        fillRect(_services, {boxX - borderPx, boxY - borderPx}, {boxW + 2.0f * borderPx, boxH + 2.0f * borderPx}, border);
                        fillRect(_services, {boxX, boxY}, {boxW, boxH}, glm::vec4(0.05f, 0.07f, 0.12f, 0.94f));
                        fillRect(_services, {boxX, boxY}, {boxW, 4.0f * scale}, border);

                        font.render(title, glm::vec3(boxX + boxW * 0.5f, boxY + 23.0f * scale, 0.0f),
                                    updating ? glm::vec4(1.0f, 0.84f, 0.36f, 1.0f) : glm::vec4(0.55f, 0.92f, 1.0f, 1.0f),
                                    TextGravity::CenterCenter, scale * 1.05f);
                        font.render(detail, glm::vec3(boxX + boxW * 0.5f, boxY + 47.0f * scale, 0.0f),
                                    glm::vec4(0.92f, 0.95f, 1.0f, 1.0f),
                                    TextGravity::CenterCenter, scale * 0.85f);
                    });
                });
            });
        });
    });
}

} // namespace game

} // namespace reone

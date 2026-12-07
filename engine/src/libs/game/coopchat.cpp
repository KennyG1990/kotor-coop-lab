/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/coopchat.h"

#include <algorithm>
#include <cctype>
#include <cmath>

namespace reone {

namespace game {

namespace {

std::string lowerAscii(const std::string &in) {
    std::string out = in;
    std::transform(out.begin(), out.end(), out.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return out;
}

bool startsWithPrefix(const std::string &text, const char *prefix) {
    size_t len = std::char_traits<char>::length(prefix);
    return text.size() >= len && text.compare(0, len, prefix) == 0;
}

bool isSandboxCommandText(const std::string &text) {
    if (text.empty()) {
        return false;
    }
    if (text[0] == '!') {
        return true;
    }
    if (text[0] != '/' || text.size() < 2) {
        return false;
    }
    auto matchSlash = [&](const char *cmd) -> bool {
        size_t len = std::char_traits<char>::length(cmd);
        if (text.size() < 1 + len) {
            return false;
        }
        for (size_t i = 0; i < len; ++i) {
            if (std::tolower(static_cast<unsigned char>(text[1 + i])) != static_cast<unsigned char>(cmd[i])) {
                return false;
            }
        }
        return text.size() == 1 + len || text[1 + len] == ' ';
    };
    return matchSlash("w") || matchSlash("whisper") || matchSlash("tell") || matchSlash("r");
}

} // namespace

const char *mmoChannelId(MmoChatChannel channel) {
    switch (channel) {
    case MmoChatChannel::Global: return "global";
    case MmoChatChannel::Planet: return "planet";
    case MmoChatChannel::Local:  return "local";
    case MmoChatChannel::Party:  return "party";
    case MmoChatChannel::Combat: return "combat";
    case MmoChatChannel::Server: return "server";
    default:                     return "local";
    }
}

const char *mmoChannelShortLabel(MmoChatChannel channel) {
    switch (channel) {
    case MmoChatChannel::Global: return "Global";
    case MmoChatChannel::Planet: return "Planet";
    case MmoChatChannel::Local:  return "Local";
    case MmoChatChannel::Party:  return "Party";
    case MmoChatChannel::Combat: return "Combat";
    case MmoChatChannel::Server: return "Server";
    default:                     return "Local";
    }
}

const char *mmoChannelTagPrefix(MmoChatChannel channel) {
    switch (channel) {
    case MmoChatChannel::Global: return "[#G] ";
    case MmoChatChannel::Planet: return "[#P] ";
    case MmoChatChannel::Local:  return "[#L] ";
    case MmoChatChannel::Party:  return "";
    case MmoChatChannel::Combat: return "[#C] ";
    case MmoChatChannel::Server: return "[#S] ";
    default:                     return "[#L] ";
    }
}

std::optional<MmoChatChannel> parseMmoChannelName(const std::string &name) {
    std::string low = lowerAscii(name);
    if (low == "g" || low == "global" || low == "1" || low == "galaxy") {
        return MmoChatChannel::Global;
    }
    if (low == "pl" || low == "planet" || low == "zone" || low == "2") {
        return MmoChatChannel::Planet;
    }
    if (low == "l" || low == "local" || low == "s" || low == "say" || low == "3") {
        return MmoChatChannel::Local;
    }
    if (low == "p" || low == "party" || low == "t" || low == "team" || low == "4") {
        return MmoChatChannel::Party;
    }
    if (low == "c" || low == "combat" || low == "dmg" || low == "5") {
        return MmoChatChannel::Combat;
    }
    if (low == "sv" || low == "srv" || low == "server" || low == "sys" || low == "system" || low == "6") {
        return MmoChatChannel::Server;
    }
    return std::nullopt;
}

bool isSendableMmoChannel(MmoChatChannel channel) {
    return channel == MmoChatChannel::Global ||
           channel == MmoChatChannel::Planet ||
           channel == MmoChatChannel::Local ||
           channel == MmoChatChannel::Party;
}

MmoChatChannel unpackMmoWireTag(uint32_t sender, net::ChatChannel netChannel, const std::string &rawText, std::string &cleanOut) {
    if (startsWithPrefix(rawText, "[#G] ")) {
        cleanOut = rawText.substr(5);
        return MmoChatChannel::Global;
    }
    if (startsWithPrefix(rawText, "[#P] ")) {
        cleanOut = rawText.substr(5);
        return MmoChatChannel::Planet;
    }
    if (startsWithPrefix(rawText, "[#L] ")) {
        cleanOut = rawText.substr(5);
        return MmoChatChannel::Local;
    }
    const bool systemSender = (sender == 0u || sender == 0xFFFFFFFEu);
    if (systemSender && startsWithPrefix(rawText, "[#C] ")) {
        cleanOut = rawText.substr(5);
        return MmoChatChannel::Combat;
    }
    if (systemSender && startsWithPrefix(rawText, "[#S] ")) {
        cleanOut = rawText.substr(5);
        return MmoChatChannel::Server;
    }
    if (netChannel == net::ChatChannel::Team) {
        if (startsWithPrefix(rawText, "[Party] ")) {
            cleanOut = rawText.substr(8);
        } else {
            cleanOut = rawText;
        }
        return MmoChatChannel::Party;
    }
    cleanOut = rawText;
    if (sender == 0) {
        if (startsWithPrefix(rawText, "[WARD SHATTERED") ||
            startsWithPrefix(rawText, "[FORCE COMBO") ||
            startsWithPrefix(rawText, "[PVP") ||
            startsWithPrefix(rawText, "[STASIS CONDUIT") ||
            startsWithPrefix(rawText, "[STAR FORGE DRAIN")) {
            return MmoChatChannel::Combat;
        }
        return MmoChatChannel::Server;
    }
    return MmoChatChannel::Local;
}

const char *chatVerdictText(ChatVerdict verdict) {
    switch (verdict) {
    case ChatVerdict::Ok:
        return "";
    case ChatVerdict::Empty:
        return "Nothing to send";
    case ChatVerdict::TooLong:
        return "That message is too long";
    case ChatVerdict::InvalidUtf8:
        return "That message could not be sent";
    case ChatVerdict::RateLimited:
        return "You are sending messages too fast";
    case ChatVerdict::Muted:
        return "The host has muted you";
    }
    return "";
}

const char *pingVerdictText(PingVerdict verdict) {
    switch (verdict) {
    case PingVerdict::Ok:
        return "";
    case PingVerdict::UnknownTarget:
        return "That cannot be pinged";
    case PingVerdict::RateLimited:
        return "You are pinging too fast";
    case PingVerdict::Muted:
        return "The host has muted you";
    }
    return "";
}

std::string stripChatControls(const std::string &text) {
    std::string out;
    out.reserve(text.size());
    bool pendingBlank = false;
    for (size_t i = 0; i < text.size(); ++i) {
        auto c = static_cast<unsigned char>(text[i]);
        // C1 controls are U+0080..U+009F, encoded C2 80 .. C2 9F.
        if (c == 0xC2 && i + 1 < text.size() && static_cast<unsigned char>(text[i + 1]) >= 0x80 &&
            static_cast<unsigned char>(text[i + 1]) <= 0x9F) {
            ++i;
            continue;
        }
        if (c == ' ' || c == '\t') {
            pendingBlank = !out.empty();
            continue;
        }
        if (c < 0x20 || c == 0x7F) {
            continue;
        }
        if (pendingBlank) {
            out.push_back(' ');
            pendingBlank = false;
        }
        out.push_back(static_cast<char>(c));
    }
    return out;
}

bool ChatRateLimiter::allow(double now) {
    while (!_times.empty() && now - _times.front() >= _seconds) {
        _times.pop_front();
    }
    if (static_cast<int>(_times.size()) >= _count) {
        return false;
    }
    _times.push_back(now);
    return true;
}

std::string CoopChatPolicy::key(const std::string &name) {
    return lowerAscii(name);
}

bool CoopChatPolicy::mutedSender(uint32_t sender) const {
    if (sender == 0) {
        return false;
    }
    auto it = _names.find(sender);
    return it != _names.end() && isMuted(it->second);
}

void CoopChatPolicy::forget(uint32_t sender) {
    _names.erase(sender);
    _chat.erase(sender);
    _commands.erase(sender);
    _pings.erase(sender);
}

ChatVerdict CoopChatPolicy::checkChat(uint32_t sender, const std::string &raw, double now, std::string &cleaned) {
    cleaned.clear();
    if (mutedSender(sender)) {
        return ChatVerdict::Muted;
    }
    if (raw.size() > net::kMaxChatBytes) {
        return ChatVerdict::TooLong;
    }
    if (!net::validUtf8(raw)) {
        return ChatVerdict::InvalidUtf8;
    }
    std::string text = stripChatControls(raw);
    if (text.empty()) {
        return ChatVerdict::Empty;
    }
    if (sender != 0) {
        std::string cmdBody;
        unpackMmoWireTag(sender, net::ChatChannel::All, text, cmdBody);
        if (isSandboxCommandText(cmdBody)) {
            auto it = _commands.try_emplace(sender, kCommandMessagesPerWindow, kChatWindowSeconds).first;
            if (!it->second.allow(now)) {
                return ChatVerdict::RateLimited;
            }
        } else {
            auto it = _chat.try_emplace(sender, kChatMessagesPerWindow, kChatWindowSeconds).first;
            if (!it->second.allow(now)) {
                return ChatVerdict::RateLimited;
            }
        }
    }
    cleaned = std::move(text);
    return ChatVerdict::Ok;
}

PingVerdict CoopChatPolicy::checkPing(uint32_t sender, bool targeted, bool targetExists, double now) {
    if (mutedSender(sender)) {
        return PingVerdict::Muted;
    }
    if (targeted && !targetExists) {
        return PingVerdict::UnknownTarget;
    }
    if (sender != 0) {
        auto it = _pings.try_emplace(sender, kPingsPerWindow, kPingWindowSeconds).first;
        if (!it->second.allow(now)) {
            return PingVerdict::RateLimited;
        }
    }
    return PingVerdict::Ok;
}

std::vector<uint32_t> chatRecipients(bool freeMode, net::ChatChannel channel, const ChatPeer &sender, const std::vector<ChatPeer> &peers) {
    std::vector<uint32_t> out;
    bool team = freeMode && channel == net::ChatChannel::Team;
    for (const auto &peer : peers) {
        if (!team || peer.side == sender.side) {
            out.push_back(peer.id);
        }
    }
    return out;
}

uint8_t chatColourFor(uint32_t sender) {
    if (sender == 0) {
        return 0;
    }
    return static_cast<uint8_t>(1 + (sender - 1) % (net::kChatColours - 1));
}

ChatColour chatColour(uint8_t index) {
    static const ChatColour palette[net::kChatColours] = {
        {1.00f, 0.85f, 0.30f}, {0.40f, 0.80f, 1.00f}, {0.55f, 1.00f, 0.55f}, {1.00f, 0.55f, 0.55f},
        {0.85f, 0.60f, 1.00f}, {1.00f, 0.70f, 0.30f}, {0.40f, 1.00f, 0.90f}, {1.00f, 0.60f, 0.85f},
        {0.75f, 0.90f, 0.35f}, {0.60f, 0.70f, 1.00f}, {1.00f, 1.00f, 0.60f}, {0.70f, 0.95f, 0.80f},
        {1.00f, 0.80f, 0.70f}, {0.80f, 0.75f, 1.00f}, {0.90f, 0.90f, 0.90f}, {0.65f, 0.85f, 0.95f}};
    return palette[index % net::kChatColours];
}

ChatColour mmoChannelBadgeColour(MmoChatChannel channel) {
    switch (channel) {
    case MmoChatChannel::Global: return {1.00f, 0.82f, 0.34f};
    case MmoChatChannel::Planet: return {0.36f, 0.88f, 1.00f};
    case MmoChatChannel::Local:  return {0.92f, 0.95f, 1.00f};
    case MmoChatChannel::Party:  return {0.40f, 0.95f, 0.62f};
    case MmoChatChannel::Combat: return {1.00f, 0.44f, 0.44f};
    case MmoChatChannel::Server: return {0.78f, 0.62f, 1.00f};
    default:                     return {0.92f, 0.95f, 1.00f};
    }
}

// Chat log

float ChatLog::alphaFor(double age) {
    return alphaFor(age, kShowSeconds);
}

float ChatLog::alphaFor(double age, double showSeconds) {
    if (age < showSeconds) {
        return 1.0f;
    }
    double t = (age - showSeconds) / kFadeSeconds;
    return t >= 1.0 ? 0.0f : static_cast<float>(1.0 - t);
}

void ChatLog::setTiming(double showSeconds, double secondsPerCharacter) {
    _showSeconds = std::clamp(showSeconds, 2.0, 120.0);
    _secondsPerCharacter = std::clamp(secondsPerCharacter, 0.0, 1.0);
}

size_t ChatLog::filteredCount() const {
    if (_channelMask == kAllMmoChannelsMask) {
        return _lines.size();
    }
    size_t count = 0;
    for (const auto &line : _lines) {
        if (isChannelEnabled(line.mmoChannel)) {
            ++count;
        }
    }
    return count;
}

void ChatLog::clampOffset(size_t windowSize) {
    size_t win = std::max<size_t>(1, windowSize);
    size_t n = filteredCount();
    size_t maxOffset = n > win ? n - win : 0;
    _offset = std::min(_offset, maxOffset);
}

void ChatLog::add(ChatLine line) {
    bool enabled = isChannelEnabled(line.mmoChannel);
    if (_hidden && enabled) {
        ++_unreadWhileHidden;
    }
    bool stay = (_offset > 0 && enabled);
    if (_lines.size() >= kHistory) {
        bool droppedEnabled = isChannelEnabled(_lines.front().mmoChannel);
        _lines.pop_front();
        if (_offset > 0 && droppedEnabled && !enabled) {
            --_offset;
        }
    }
    _lines.push_back(std::move(line));
    if (stay && _lines.size() < kHistory) {
        ++_offset;
    }
    clampOffset(kOverlayLines);
}

void ChatLog::setOpen(bool open) {
    _open = open;
    if (open && _hidden) {
        _hidden = false;
        _unreadWhileHidden = 0;
    }
    if (!open) {
        _offset = 0;
    }
}

size_t ChatLog::scroll(int lines, size_t windowSize) {
    size_t win = std::max<size_t>(1, windowSize);
    size_t n = filteredCount();
    size_t maxOffset = n > win ? n - win : 0;
    if (lines >= 0) {
        _offset = std::min(maxOffset, _offset + static_cast<size_t>(lines));
    } else {
        size_t back = static_cast<size_t>(-static_cast<int64_t>(lines));
        _offset = back > _offset ? 0 : _offset - back;
    }
    return _offset;
}

void ChatLog::setChannelMask(uint8_t mask) {
    _channelMask = static_cast<uint8_t>(mask & kAllMmoChannelsMask);
    clampOffset(kOverlayLines);
}

void ChatLog::setChannelEnabled(MmoChatChannel channel, bool enabled) {
    uint8_t bit = mmoChannelBit(channel);
    if (enabled) {
        _channelMask = static_cast<uint8_t>((_channelMask | bit) & kAllMmoChannelsMask);
    } else {
        _channelMask = static_cast<uint8_t>((_channelMask & ~bit) & kAllMmoChannelsMask);
    }
    clampOffset(kOverlayLines);
}

bool ChatLog::toggleChannel(MmoChatChannel channel) {
    bool next = !isChannelEnabled(channel);
    setChannelEnabled(channel, next);
    return next;
}

void ChatLog::setHidden(bool hidden) {
    _hidden = hidden;
    if (!hidden) {
        _unreadWhileHidden = 0;
    }
}

void ChatLog::clear() {
    _lines.clear();
    _offset = 0;
    _unreadWhileHidden = 0;
}

std::vector<ChatShown> ChatLog::visible(double now, size_t maxLines) const {
    std::vector<ChatShown> out;
    size_t limit = std::max<size_t>(1, maxLines);
    if (_hidden && !_open) {
        return out;
    }
    std::vector<const ChatLine *> matching;
    matching.reserve(_lines.size());
    for (const auto &line : _lines) {
        if (isChannelEnabled(line.mmoChannel)) {
            matching.push_back(&line);
        }
    }
    if (matching.empty()) {
        return out;
    }
    if (_open || _offset > 0 || _pinned) {
        size_t end = matching.size() - std::min(_offset, matching.size());
        size_t begin = end > limit ? end - limit : 0;
        for (size_t i = begin; i < end; ++i) {
            out.push_back({matching[i], 1.0f});
        }
        return out;
    }
    for (const ChatLine *line : matching) {
        float alpha = alphaFor(now - line->time, _showSeconds + _secondsPerCharacter * static_cast<double>(line->text.size()));
        if (alpha > 0.0f) {
            out.push_back({line, alpha});
        }
    }
    if (out.size() > limit) {
        out.erase(out.begin(), out.end() - limit);
    }
    return out;
}

// Pings

void PingBoard::add(const net::PingMarker &marker, double now) {
    float seconds = std::clamp(marker.seconds, 0.1f, net::kMaxPingSeconds);
    _pings[marker.sender] = {marker, now + seconds};
}

std::vector<PingShown> PingBoard::active(double now) {
    for (auto it = _pings.begin(); it != _pings.end();) {
        it = it->second.expires <= now ? _pings.erase(it) : std::next(it);
    }
    _shown.clear();
    _shown.reserve(_pings.size());
    std::vector<PingShown> out;
    for (const auto &[sender, entry] : _pings) {
        _shown.push_back(entry.marker);
        double left = entry.expires - now;
        float alpha = left >= kFadeSeconds ? 1.0f : static_cast<float>(left / kFadeSeconds);
        out.push_back({nullptr, alpha});
    }
    for (size_t i = 0; i < out.size(); ++i) {
        out[i].marker = &_shown[i];
    }
    return out;
}

} // namespace game

} // namespace reone

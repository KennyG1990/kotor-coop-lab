/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <cstdint>
#include <deque>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "reone/net/protocol.h"

namespace reone {

namespace game {

/*
 * Co-op text chat and pings: the parts that need no engine. The host validates
 * and relays; the client keeps a filtered multi-channel log, input state, and
 * markers it draws.
 */

enum class MmoChatChannel : uint8_t {
    Global = 0, // [Global] Galaxy-wide across all active shards
    Planet = 1, // [Planet] Planet-wide across shards on the same planet
    Local  = 2, // [Local]  <= 35m proximity in the same zone and phase
    Party  = 3, // [Party]  Strike party / team
    Combat = 4, // [Combat] D20 attack rolls, damage, heals, combos, ward shatters
    Server = 5, // [Server] Server announcements, loot, quests, travel, gates
    Count  = 6
};

constexpr uint8_t kAllMmoChannelsMask = 0x3Fu;
constexpr float kLocalChatRangeMeters = 35.0f;

inline constexpr uint8_t mmoChannelBit(MmoChatChannel channel) {
    return static_cast<uint8_t>(1u << static_cast<uint8_t>(channel));
}

const char *mmoChannelId(MmoChatChannel channel);
const char *mmoChannelShortLabel(MmoChatChannel channel);
const char *mmoChannelTagPrefix(MmoChatChannel channel);
std::optional<MmoChatChannel> parseMmoChannelName(const std::string &name);
bool isSendableMmoChannel(MmoChatChannel channel);

/**
 * Extract the MMO channel from printable ASCII wire tags ("[ #G ]", etc.)
 * and return the clean display text with the internal wire prefix removed.
 */
MmoChatChannel unpackMmoWireTag(uint32_t sender, net::ChatChannel netChannel, const std::string &rawText, std::string &cleanOut);

// Validation

enum class ChatVerdict {
    Ok,
    Empty,       // nothing left after control characters and blanks are removed
    TooLong,     // more than kMaxChatBytes
    InvalidUtf8, // not well-formed UTF-8
    RateLimited,
    Muted
};

enum class PingVerdict {
    Ok,
    UnknownTarget, // the object the ping names does not exist
    RateLimited,
    Muted
};

const char *chatVerdictText(ChatVerdict verdict);
const char *pingVerdictText(PingVerdict verdict);

/** Drops control characters (C0, DEL, C1) and trims blanks; collapses runs of blanks. Input must be valid UTF-8. */
std::string stripChatControls(const std::string &text);

/** At most count events within any window of seconds. */
class ChatRateLimiter {
public:
    ChatRateLimiter(int count = 5, double seconds = 5.0) :
        _count(count), _seconds(seconds) {}

    bool allow(double now);

private:
    int _count;
    double _seconds;
    std::deque<double> _times;
};

constexpr int kChatMessagesPerWindow = 5;
constexpr int kCommandMessagesPerWindow = 25;
constexpr double kChatWindowSeconds = 5.0;
constexpr int kPingsPerWindow = 3;
constexpr double kPingWindowSeconds = 4.0;
constexpr float kPingLifetime = 6.0f;

/** The host's rules: who may speak or ping, and what is let through. The host's own id is 0 and is never muted or limited. */
class CoopChatPolicy {
public:
    /** On Ok, cleaned is the text to relay. */
    ChatVerdict checkChat(uint32_t sender, const std::string &raw, double now, std::string &cleaned);
    PingVerdict checkPing(uint32_t sender, bool targeted, bool targetExists, double now);

    /** Mutes are by player name (case-insensitive), so they survive a reconnect. */
    void mute(const std::string &name) { _muted.insert(key(name)); }
    bool unmute(const std::string &name) { return _muted.erase(key(name)) > 0; }
    bool isMuted(const std::string &name) const { return _muted.count(key(name)) > 0; }
    void setName(uint32_t sender, const std::string &name) { _names[sender] = name; }
    void forget(uint32_t sender);
    const std::set<std::string> &muted() const { return _muted; }

private:
    static std::string key(const std::string &name);
    bool mutedSender(uint32_t sender) const;

    std::set<std::string> _muted;
    std::map<uint32_t, std::string> _names;
    std::map<uint32_t, ChatRateLimiter> _chat;
    std::map<uint32_t, ChatRateLimiter> _commands;
    std::map<uint32_t, ChatRateLimiter> _pings;
};

// Relay

enum class ChatSide : uint8_t {
    Party, // the host and players who control party members
    Guest  // Free Mode guests, outside the party
};

struct ChatPeer {
    uint32_t id {0}; // 0 is the host
    ChatSide side {ChatSide::Party};
};

/**
 * Who gets a line from sender. Everyone (the sender included, so their own
 * line shows) for the All channel; for Team, in Free Mode, the peers on the
 * sender's side; in Story Mode everyone is the party, so Team is All.
 */
std::vector<uint32_t> chatRecipients(bool freeMode, net::ChatChannel channel, const ChatPeer &sender, const std::vector<ChatPeer> &peers);

/** Colour index for a player: the host is 0, clients cycle through the rest. */
uint8_t chatColourFor(uint32_t sender);

struct ChatColour {
    float r, g, b;
};
ChatColour chatColour(uint8_t index);
ChatColour mmoChannelBadgeColour(MmoChatChannel channel);

// Overlay (client)

struct ChatLine {
    double time {0.0};
    uint32_t sender {0};
    std::string name;
    uint8_t colour {0};
    net::ChatChannel channel {net::ChatChannel::All};
    MmoChatChannel mmoChannel {MmoChatChannel::Local};
    std::string text;
};

struct ChatShown {
    const ChatLine *line {nullptr};
    float alpha {1.0f};
};

/**
 * The chat overlay's state. Keeps up to kHistory lines across all channels,
 * supports per-channel visibility masks, hide/minimize mode with unread
 * counter, pin mode, and independent scrolling over visible channels.
 */
class ChatLog {
public:
    static constexpr double kShowSeconds = 8.0;
    static constexpr double kFadeSeconds = 2.0;
    static constexpr size_t kOverlayLines = 6;
    static constexpr size_t kHistory = 200;

    void add(ChatLine line);
    const std::deque<ChatLine> &lines() const { return _lines; }

    /** The enabled lines to draw, oldest first, capped to maxLines (defaults to kOverlayLines). */
    std::vector<ChatShown> visible(double now, size_t maxLines = kOverlayLines) const;

    void setOpen(bool open);
    bool open() const { return _open; }

    /** Scroll back (positive) or forward (negative) through enabled lines; clamped. Returns the new offset. */
    size_t scroll(int lines, size_t windowSize = kOverlayLines);
    void scrollToEnd() { _offset = 0; }
    /** Enabled lines hidden below the window (0: at the newest). */
    size_t offset() const { return _offset; }
    size_t filteredCount() const;

    void setChannelMask(uint8_t mask);
    uint8_t channelMask() const { return _channelMask; }
    bool isChannelEnabled(MmoChatChannel channel) const {
        return (_channelMask & mmoChannelBit(channel)) != 0;
    }
    void setChannelEnabled(MmoChatChannel channel, bool enabled);
    bool toggleChannel(MmoChatChannel channel);

    void setHidden(bool hidden);
    bool hidden() const { return _hidden; }
    size_t unreadWhileHidden() const { return _unreadWhileHidden; }

    void setPinned(bool pinned) { _pinned = pinned; }
    bool pinned() const { return _pinned; }

    bool settingsLoaded() const { return _settingsLoaded; }
    void markSettingsLoaded() { _settingsLoaded = true; }

    void clear();

    static float alphaFor(double age);
    /** As above, for a line shown for the given time before it fades. */
    static float alphaFor(double age, double showSeconds);

    /** How long a line shows before it fades: seconds, and more for each character of it. Clamped. */
    void setTiming(double showSeconds, double secondsPerCharacter);
    double showSeconds() const { return _showSeconds; }
    double secondsPerCharacter() const { return _secondsPerCharacter; }
    /** How large the chat and its input line are drawn, as a multiple of their usual size. Clamped. */
    void setTextScale(double scale) { _textScale = scale < 1.0 ? 1.0 : (scale > 4.0 ? 4.0 : scale); }
    double textScale() const { return _textScale; }

private:
    void clampOffset(size_t windowSize = kOverlayLines);

    double _textScale {1.0};
    double _showSeconds {kShowSeconds};
    double _secondsPerCharacter {0.0};
    std::deque<ChatLine> _lines;
    bool _open {false};
    size_t _offset {0};
    uint8_t _channelMask {kAllMmoChannelsMask};
    bool _hidden {false};
    size_t _unreadWhileHidden {0};
    bool _pinned {false};
    bool _settingsLoaded {false};
};

struct PingShown {
    const net::PingMarker *marker {nullptr};
    float alpha {1.0f};
};

/** Markers in the world: one per sender, a new ping replaces the sender's old one. */
class PingBoard {
public:
    static constexpr double kFadeSeconds = 0.75;

    void add(const net::PingMarker &marker, double now);
    /** Live markers; the pointers stay valid until the next call. */
    std::vector<PingShown> active(double now);
    size_t size() const { return _pings.size(); }
    void clear() { _pings.clear(); }

private:
    struct Entry {
        net::PingMarker marker;
        double expires {0.0};
    };
    std::map<uint32_t, Entry> _pings;
    std::vector<net::PingMarker> _shown;
};

} // namespace game

} // namespace reone

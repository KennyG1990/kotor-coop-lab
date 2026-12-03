/* Copyright (c) 2026 The reone project contributors */

#pragma once

#include <deque>
#include <string>

#include "reone/game/coopchat.h"
#include "reone/input/event.h"

namespace reone {

namespace game {

/*
 * The co-op chat input state the player types into (in-game HoloCom chat box).
 * Supports cursor movement (Left/Right/Home/End/Delete/Backspace), up/down
 * recall history, PageUp/PageDown scrolling, Tab cycling across outgoing
 * channels (Global / Planet / Local / Party), and slash commands (/g, /pl,
 * /l, /p, /clear, /hide).
 */
class CoopChatInput {
public:
    enum class Result {
        Ignored,   // not for the chat line: the game handles the event
        Consumed,  // taken by the chat line
        Opened,    // the open key opened the line
        Send,      // Enter: takeSubmission() or takeLine() has the command/text
        Cancel,    // Escape: the line closed without sending
        ScrollUp,  // PageUp while chat input open
        ScrollDown // PageDown while chat input open
    };

    struct OutgoingSubmission {
        enum class Action {
            None,
            SendChat,
            ClearLog,
            HideWindow
        };
        Action action {Action::None};
        MmoChatChannel channel {MmoChatChannel::Planet};
        std::string text;
    };

    static constexpr size_t kMaxLength = 190; // leaves room for "[#G] " under net::kMaxChatBytes (200)
    static constexpr size_t kMaxSentHistory = 20;

    Result handle(const input::Event &event, input::KeyCode openKey);

    bool isOpen() const { return _open; }
    void open();
    void openWithPrefix(const std::string &prefix);
    void close();
    const std::string &text() const { return _text; }
    size_t cursor() const { return _cursor; }

    MmoChatChannel sendChannel() const { return _sendChannel; }
    void setSendChannel(MmoChatChannel channel);
    MmoChatChannel cycleSendChannel(int delta = 1);

    /** Legacy trimmed text helper (empty if cleared). */
    std::string takeLine();
    /** Parses leading /clear, /hide, /g, /pl, /l, /p, records history, and returns target channel + clean body. */
    OutgoingSubmission takeSubmission();

private:
    bool _open {false};
    std::string _text;
    size_t _cursor {0};
    MmoChatChannel _sendChannel {MmoChatChannel::Planet};
    std::deque<std::string> _sentHistory;
    int _historyPos {-1};
    std::string _draftBeforeHistory;

    void type(const input::KeyEvent &key);
    void moveCursorLeft();
    void moveCursorRight();
    void deleteBeforeCursor();
    void deleteAtCursor();
    void recallHistory(int delta);
    bool tryAutoSwitchLeadingSlashCommand();
};

/** Applies Open/Send/Cancel/PageScroll state updates to the ChatLog. */
void applyChatInputResult(CoopChatInput::Result result, ChatLog &log);

} // namespace game

} // namespace reone

/* Copyright (c) 2026 The reone project contributors */

#include "reone/game/coopchatui.h"

#include "reone/game/coopchat.h"

#include <algorithm>
#include <cctype>

namespace reone {

namespace game {

using input::EventType;
using input::KeyCode;

namespace {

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

// US layout: the characters a shifted key types.
char shifted(char c) {
    if (c >= 'a' && c <= 'z') {
        return static_cast<char>(c - 'a' + 'A');
    }
    switch (c) {
    case '1': return '!';
    case '2': return '@';
    case '3': return '#';
    case '4': return '$';
    case '5': return '%';
    case '6': return '^';
    case '7': return '&';
    case '8': return '*';
    case '9': return '(';
    case '0': return ')';
    case '-': return '_';
    case '=': return '+';
    case '[': return '{';
    case ']': return '}';
    case ';': return ':';
    case '\'': return '"';
    case ',': return '<';
    case '.': return '>';
    case '/': return '?';
    case '\\': return '|';
    case '`': return '~';
    default: return c;
    }
}

bool printable(KeyCode code) {
    int value = static_cast<int>(code);
    return value >= 0x20 && value < 0x7f;
}

std::string trimBlanks(const std::string &raw) {
    size_t begin = raw.find_first_not_of(' ');
    if (begin == std::string::npos) {
        return std::string();
    }
    size_t end = raw.find_last_not_of(' ');
    return raw.substr(begin, end - begin + 1);
}

std::string lowerStr(std::string s) {
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return s;
}

} // namespace

void CoopChatInput::open() {
    _open = true;
    _text.clear();
    _cursor = 0;
    _historyPos = -1;
    _draftBeforeHistory.clear();
}

void CoopChatInput::openWithPrefix(const std::string &prefix) {
    _open = true;
    _text = prefix.substr(0, std::min(prefix.size(), kMaxLength));
    _cursor = _text.size();
    _historyPos = -1;
    _draftBeforeHistory.clear();
}

void CoopChatInput::close() {
    _open = false;
    _text.clear();
    _cursor = 0;
    _historyPos = -1;
    _draftBeforeHistory.clear();
}

void CoopChatInput::setSendChannel(MmoChatChannel channel) {
    if (isSendableMmoChannel(channel)) {
        _sendChannel = channel;
    }
}

MmoChatChannel CoopChatInput::cycleSendChannel(int delta) {
    static constexpr MmoChatChannel kOrder[4] = {
        MmoChatChannel::Planet,
        MmoChatChannel::Local,
        MmoChatChannel::Global,
        MmoChatChannel::Party};
    int curIdx = 0;
    for (int i = 0; i < 4; ++i) {
        if (kOrder[i] == _sendChannel) {
            curIdx = i;
            break;
        }
    }
    int step = delta >= 0 ? 1 : 3;
    _sendChannel = kOrder[(curIdx + step) % 4];
    return _sendChannel;
}

std::string CoopChatInput::takeLine() {
    std::string line = trimBlanks(_text);
    _text.clear();
    _cursor = 0;
    _historyPos = -1;
    _draftBeforeHistory.clear();
    return line;
}

CoopChatInput::OutgoingSubmission CoopChatInput::takeSubmission() {
    OutgoingSubmission out;
    std::string raw = trimBlanks(_text);
    _text.clear();
    _cursor = 0;
    _historyPos = -1;
    _draftBeforeHistory.clear();
    if (raw.empty()) {
        return out;
    }
    if (_sentHistory.empty() || _sentHistory.back() != raw) {
        _sentHistory.push_back(raw);
        while (_sentHistory.size() > kMaxSentHistory) {
            _sentHistory.pop_front();
        }
    }
    if (raw[0] == '/') {
        size_t sp = raw.find(' ');
        std::string cmd = lowerStr(sp == std::string::npos ? raw.substr(1) : raw.substr(1, sp - 1));
        std::string rest = sp == std::string::npos ? std::string() : trimBlanks(raw.substr(sp + 1));
        if (cmd == "clear" || cmd == "cls") {
            out.action = OutgoingSubmission::Action::ClearLog;
            return out;
        }
        if (cmd == "hide" || cmd == "close") {
            out.action = OutgoingSubmission::Action::HideWindow;
            return out;
        }
        if (auto ch = parseMmoChannelName(cmd); ch && isSendableMmoChannel(*ch)) {
            _sendChannel = *ch;
            if (rest.empty()) {
                return out;
            }
            out.action = OutgoingSubmission::Action::SendChat;
            out.channel = *ch;
            out.text = std::move(rest);
            return out;
        }
    }
    out.action = OutgoingSubmission::Action::SendChat;
    out.channel = isSandboxCommandText(raw) ? MmoChatChannel::Local : _sendChannel;
    out.text = std::move(raw);
    return out;
}

void CoopChatInput::moveCursorLeft() {
    while (_cursor > 0) {
        --_cursor;
        if ((static_cast<unsigned char>(_text[_cursor]) & 0xC0) != 0x80) {
            break;
        }
    }
}

void CoopChatInput::moveCursorRight() {
    if (_cursor >= _text.size()) {
        return;
    }
    ++_cursor;
    while (_cursor < _text.size() && (static_cast<unsigned char>(_text[_cursor]) & 0xC0) == 0x80) {
        ++_cursor;
    }
}

void CoopChatInput::deleteBeforeCursor() {
    if (_cursor == 0 || _text.empty()) {
        return;
    }
    size_t old = _cursor;
    moveCursorLeft();
    _text.erase(_cursor, old - _cursor);
}

void CoopChatInput::deleteAtCursor() {
    if (_cursor >= _text.size()) {
        return;
    }
    size_t end = _cursor + 1;
    while (end < _text.size() && (static_cast<unsigned char>(_text[end]) & 0xC0) == 0x80) {
        ++end;
    }
    _text.erase(_cursor, end - _cursor);
}

void CoopChatInput::recallHistory(int delta) {
    if (_sentHistory.empty()) {
        return;
    }
    if (delta < 0) { // Up -> older
        if (_historyPos < 0) {
            _draftBeforeHistory = _text;
            _historyPos = static_cast<int>(_sentHistory.size()) - 1;
        } else if (_historyPos > 0) {
            --_historyPos;
        }
        _text = _sentHistory[static_cast<size_t>(_historyPos)];
        _cursor = _text.size();
    } else if (_historyPos >= 0) { // Down -> newer
        if (_historyPos + 1 < static_cast<int>(_sentHistory.size())) {
            ++_historyPos;
            _text = _sentHistory[static_cast<size_t>(_historyPos)];
        } else {
            _historyPos = -1;
            _text = _draftBeforeHistory;
        }
        _cursor = _text.size();
    }
}

bool CoopChatInput::tryAutoSwitchLeadingSlashCommand() {
    if (_cursor != _text.size() || _text.size() < 2 || _text[0] != '/') {
        return false;
    }
    std::string cmd = lowerStr(_text.substr(1));
    if (auto ch = parseMmoChannelName(cmd); ch && isSendableMmoChannel(*ch)) {
        _sendChannel = *ch;
        _text.clear();
        _cursor = 0;
        return true;
    }
    return false;
}

void CoopChatInput::type(const input::KeyEvent &key) {
    if (key.code == KeyCode::Backspace) {
        deleteBeforeCursor();
        return;
    }
    if (key.code == KeyCode::Delete) {
        deleteAtCursor();
        return;
    }
    if (key.code == KeyCode::Left) {
        moveCursorLeft();
        return;
    }
    if (key.code == KeyCode::Right) {
        moveCursorRight();
        return;
    }
    if (key.code == KeyCode::Home) {
        _cursor = 0;
        return;
    }
    if (key.code == KeyCode::End) {
        _cursor = _text.size();
        return;
    }
    if (key.code == KeyCode::Up) {
        recallHistory(-1);
        return;
    }
    if (key.code == KeyCode::Down) {
        recallHistory(1);
        return;
    }
    if (key.code == KeyCode::Tab) {
        bool shift = (key.mod & input::KeyModifiers::shift) != 0;
        cycleSendChannel(shift ? -1 : 1);
        return;
    }
    if ((key.mod & (input::KeyModifiers::control | input::KeyModifiers::alt | input::KeyModifiers::gui)) != 0) {
        return;
    }
    if (key.code == KeyCode::Space && tryAutoSwitchLeadingSlashCommand()) {
        return;
    }
    if (!printable(key.code) || _text.size() >= kMaxLength) {
        return;
    }
    char c = static_cast<char>(key.code);
    bool shift = (key.mod & input::KeyModifiers::shift) != 0;
    bool caps = (key.mod & input::KeyModifiers::capsLock) != 0;
    if (c >= 'a' && c <= 'z') {
        if (shift != caps) {
            c = shifted(c);
        }
    } else if (shift) {
        c = shifted(c);
    }
    _cursor = std::min(_cursor, _text.size());
    _text.insert(_cursor, 1, c);
    ++_cursor;
}

CoopChatInput::Result CoopChatInput::handle(const input::Event &event, KeyCode openKey) {
    if (event.type != EventType::KeyDown && event.type != EventType::KeyUp) {
        return Result::Ignored;
    }
    if (!_open) {
        if (event.type == EventType::KeyDown && !event.key.repeat && openKey != KeyCode::Unknown && event.key.code == openKey) {
            open();
            return Result::Opened;
        }
        return Result::Ignored;
    }
    if (event.type == EventType::KeyUp) {
        // Releasing a key cannot start anything; the game may need to let go of it.
        return Result::Ignored;
    }
    if (event.key.code == KeyCode::Return) {
        _open = false;
        return Result::Send;
    }
    if (event.key.code == KeyCode::Escape) {
        close();
        return Result::Cancel;
    }
    if (event.key.code == KeyCode::PageUp) {
        return Result::ScrollUp;
    }
    if (event.key.code == KeyCode::PageDown) {
        return Result::ScrollDown;
    }
    type(event.key);
    return Result::Consumed;
}

void applyChatInputResult(CoopChatInput::Result result, ChatLog &log) {
    switch (result) {
    case CoopChatInput::Result::Opened:
        log.setOpen(true);
        break;
    case CoopChatInput::Result::Send:
    case CoopChatInput::Result::Cancel:
        log.setOpen(false);
        break;
    case CoopChatInput::Result::ScrollUp:
        log.scroll(4);
        break;
    case CoopChatInput::Result::ScrollDown:
        log.scroll(-4);
        break;
    default:
        break;
    }
}

} // namespace game

} // namespace reone

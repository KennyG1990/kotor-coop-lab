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

#include "reone/system/loadtelemetry.h"

#include "reone/system/logutil.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <mutex>
#include <sstream>
#include <unordered_set>

namespace reone {

namespace loadtelemetry {

namespace {

std::atomic<bool> g_active {false};
std::mutex g_mutex;

struct State {
    bool streamOpen {false};
    bool fatal {false};
    std::ofstream stream;
    std::chrono::steady_clock::time_point startTime {};
    std::chrono::steady_clock::time_point lastFileEmitTime {};
    uint64_t loadedCount {0};
    uint64_t missingCount {0};
    uint64_t errorCount {0};
    std::string stage {"init"};
    std::string fatalResource;
    std::string fatalDetail;
    std::unordered_set<std::string> missingKeys;
};

State g_state;

int64_t elapsedMsUnlocked() {
    auto now = std::chrono::steady_clock::now();
    if (g_state.startTime.time_since_epoch().count() == 0) {
        return 0;
    }
    return std::chrono::duration_cast<std::chrono::milliseconds>(now - g_state.startTime).count();
}

void appendJsonString(std::string &out, std::string_view text) {
    out.push_back('"');
    for (unsigned char c : text) {
        switch (c) {
        case '"':
            out += "\\\"";
            break;
        case '\\':
            out += "\\\\";
            break;
        case '\b':
            out += "\\b";
            break;
        case '\f':
            out += "\\f";
            break;
        case '\n':
            out += "\\n";
            break;
        case '\r':
            out += "\\r";
            break;
        case '\t':
            out += "\\t";
            break;
        default:
            if (c < 0x20) {
                char buf[7];
                std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned int>(c));
                out += buf;
            } else {
                out.push_back(static_cast<char>(c));
            }
            break;
        }
    }
    out.push_back('"');
}

bool iequalsSlice(std::string_view a, std::string_view b) {
    if (a.size() != b.size()) {
        return false;
    }
    for (size_t i = 0; i < a.size(); ++i) {
        if (std::tolower(static_cast<unsigned char>(a[i])) !=
            std::tolower(static_cast<unsigned char>(b[i]))) {
            return false;
        }
    }
    return true;
}

std::string replaceAllInsensitive(std::string_view input, std::string_view needle, std::string_view replacement) {
    if (needle.empty() || input.size() < needle.size()) {
        return std::string(input);
    }
    std::string out;
    out.reserve(input.size());
    size_t i = 0;
    while (i < input.size()) {
        if (i + needle.size() <= input.size() && iequalsSlice(input.substr(i, needle.size()), needle)) {
            out += replacement;
            i += needle.size();
        } else {
            out.push_back(input[i]);
            ++i;
        }
    }
    return out;
}

std::string replaceUserPrefix(std::string text, std::string_view marker) {
    std::string out;
    out.reserve(text.size());
    size_t pos = 0;
    while (pos < text.size()) {
        size_t match = std::string::npos;
        for (size_t i = pos; i + marker.size() <= text.size(); ++i) {
            if (iequalsSlice(std::string_view(text).substr(i, marker.size()), marker)) {
                // Ensure Windows prefix begins at start, after whitespace/quote/punct, or right after "C:".
                bool validBoundary = (i == 0);
                if (!validBoundary) {
                    char prev = text[i - 1];
                    validBoundary = (prev == ' ' || prev == '\t' || prev == '"' || prev == '\'' || prev == '(' || prev == ':' || prev == '=');
                }
                if (validBoundary) {
                    match = i;
                    break;
                }
            }
        }
        if (match == std::string::npos) {
            out.append(text.substr(pos));
            break;
        }
        out.append(text.substr(pos, match - pos));
        // For "C:/Users/<name>" include drive prefix cleanly as "<USER>".
        if (marker.size() >= 3 && marker[1] == ':') {
            out += "<USER>";
        } else {
            out += "<USER>";
        }
        size_t userStart = match + marker.size();
        size_t userEnd = userStart;
        while (userEnd < text.size() && text[userEnd] != '/' && text[userEnd] != '\\' &&
               text[userEnd] != ' ' && text[userEnd] != '"' && text[userEnd] != '\'') {
            ++userEnd;
        }
        pos = userEnd;
    }
    return out;
}

void writeLineUnlocked(std::string_view line) {
    if (!g_state.streamOpen || !g_state.stream.good()) {
        return;
    }
    g_state.stream.write(line.data(), static_cast<std::streamsize>(line.size()));
    g_state.stream.put('\n');
    g_state.stream.flush();
}

std::string formatFriendlyStage(std::string_view stage) {
    if (stage == "init") return "Initializing";
    if (stage == "mount_k1") return "Mounting KotOR I Archives";
    if (stage == "mount_k2") return "Mounting KotOR II Archives";
    if (stage == "merge_2da") return "Merging 2DA Systems";
    if (stage == "load_module") return "Loading Module";
    if (stage == "net_listen") return "Opening Host Socket";
    if (stage == "net_connect") return "Connecting to Host";
    if (stage == "ready") return "Ready";
    if (stage == "fatal") return "Fatal Error";
    return std::string(stage);
}

void emitLocked(
    std::string_view kind,
    std::string_view stage,
    std::string_view resource,
    std::string_view source,
    double ms,
    bool fatal,
    std::string_view detail) {
    int64_t tsMs = elapsedMsUnlocked();
    std::string line = formatEventJson(
        tsMs,
        kind,
        stage,
        scrubPath(resource),
        scrubPath(source),
        g_state.loadedCount,
        g_state.missingCount,
        g_state.errorCount,
        ms,
        fatal,
        scrubPath(detail));
    writeLineUnlocked(line);
}

} // namespace

std::string scrubPath(std::string_view text) {
    if (text.empty()) {
        return {};
    }
    std::string norm(text);
    std::replace(norm.begin(), norm.end(), '\\', '/');

    auto scrubEnvVar = [&norm](const char *envName) {
        if (const char *val = std::getenv(envName); val && *val) {
            std::string envNorm(val);
            std::replace(envNorm.begin(), envNorm.end(), '\\', '/');
            while (envNorm.size() > 1 && envNorm.back() == '/') {
                envNorm.pop_back();
            }
            if (!envNorm.empty()) {
                norm = replaceAllInsensitive(norm, envNorm, "<USER>");
            }
        }
    };
    scrubEnvVar("USERPROFILE");
    scrubEnvVar("HOME");

    // Strip any drive-letter Windows profile path (C:/Users/<name>, D:/Users/<name>, etc.).
    for (char drive = 'A'; drive <= 'Z'; ++drive) {
        std::string marker;
        marker.push_back(drive);
        marker += ":/Users/";
        norm = replaceUserPrefix(std::move(norm), marker);
    }
    norm = replaceUserPrefix(std::move(norm), "/Users/");
    norm = replaceUserPrefix(std::move(norm), "/home/");
    return norm;
}

std::string formatEventJson(
    int64_t tsMs,
    std::string_view kind,
    std::string_view stage,
    std::string_view resource,
    std::string_view source,
    uint64_t loadedCount,
    uint64_t missingCount,
    uint64_t errorCount,
    double ms,
    bool fatal,
    std::string_view detail) {
    std::string out;
    out.reserve(256);
    out += "{\"ts_ms\":";
    out += std::to_string(tsMs);
    out += ",\"kind\":";
    appendJsonString(out, kind);
    out += ",\"stage\":";
    appendJsonString(out, stage);
    out += ",\"resource\":";
    appendJsonString(out, resource);
    out += ",\"source\":";
    appendJsonString(out, source);
    out += ",\"loaded_count\":";
    out += std::to_string(loadedCount);
    out += ",\"missing_count\":";
    out += std::to_string(missingCount);
    out += ",\"error_count\":";
    out += std::to_string(errorCount);
    out += ",\"ms\":";
    {
        char msBuf[32];
        double clamped = (ms >= 0.0 && ms < 1e9) ? ms : 0.0;
        std::snprintf(msBuf, sizeof(msBuf), "%.2f", clamped);
        out += msBuf;
    }
    out += ",\"fatal\":";
    out += (fatal ? "true" : "false");
    out += ",\"detail\":";
    appendJsonString(out, detail);
    out.push_back('}');
    return out;
}

bool init(const std::filesystem::path &path) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_state.stream.is_open()) {
        g_state.stream.flush();
        g_state.stream.close();
    }
    g_state.streamOpen = false;
    g_state.fatal = false;
    g_state.loadedCount = 0;
    g_state.missingCount = 0;
    g_state.errorCount = 0;
    g_state.stage = "init";
    g_state.fatalResource.clear();
    g_state.fatalDetail.clear();
    g_state.missingKeys.clear();
    g_state.startTime = std::chrono::steady_clock::now();
    g_state.lastFileEmitTime = {};

    g_active.store(true, std::memory_order_release);

    if (path.empty()) {
        return true;
    }

    std::error_code ec;
    auto parent = path.parent_path();
    if (!parent.empty()) {
        std::filesystem::create_directories(parent, ec);
    }
    g_state.stream.open(path, std::ios::out | std::ios::trunc);
    if (!g_state.stream.is_open()) {
        warn("loadtelemetry: unable to open telemetry output path: " + scrubPath(path.string()));
        return false;
    }
    g_state.streamOpen = true;
    return true;
}

void shutdown() {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_state.stream.is_open()) {
        g_state.stream.flush();
        g_state.stream.close();
    }
    g_state.streamOpen = false;
    g_active.store(false, std::memory_order_release);
}

void reset() {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_state.stream.is_open()) {
        g_state.stream.flush();
        g_state.stream.close();
    }
    g_state.streamOpen = false;
    g_state.fatal = false;
    g_state.loadedCount = 0;
    g_state.missingCount = 0;
    g_state.errorCount = 0;
    g_state.stage = "init";
    g_state.fatalResource.clear();
    g_state.fatalDetail.clear();
    g_state.missingKeys.clear();
    g_state.startTime = {};
    g_state.lastFileEmitTime = {};
    g_active.store(false, std::memory_order_release);
}

bool isActive() {
    return g_active.load(std::memory_order_acquire);
}

bool hasError() {
    if (!isActive()) {
        return false;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_state.fatal || g_state.errorCount > 0;
}

Stats stats() {
    std::lock_guard<std::mutex> lock(g_mutex);
    Stats s;
    s.active = g_active.load(std::memory_order_acquire);
    s.streamOpen = g_state.streamOpen;
    s.fatal = g_state.fatal;
    s.loadedCount = g_state.loadedCount;
    s.missingCount = g_state.missingCount;
    s.errorCount = g_state.errorCount;
    s.stage = g_state.stage;
    s.fatalDetail = g_state.fatalDetail;
    return s;
}

void emitStage(
    std::string_view stage,
    std::string_view resource,
    std::string_view detail,
    double ms) {
    if (!isActive()) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    if (!stage.empty()) {
        g_state.stage = std::string(stage);
    }
    std::string_view kind = (stage == "ready") ? "ready" : "stage";
    emitLocked(kind, g_state.stage, resource, "", ms, false, detail);
}

void emitNetStage(std::string_view stage, std::string_view detail) {
    if (!isActive()) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    if (!stage.empty()) {
        g_state.stage = std::string(stage);
    }
    emitLocked("net_stage", g_state.stage, "", "", 0.0, false, detail);
}

void recordFileLoaded(
    std::string_view resource,
    std::string_view source,
    double ms,
    bool forceEmit) {
    if (!isActive()) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    ++g_state.loadedCount;
    auto now = std::chrono::steady_clock::now();
    bool throttleElapsed =
        g_state.lastFileEmitTime.time_since_epoch().count() == 0 ||
        std::chrono::duration_cast<std::chrono::milliseconds>(now - g_state.lastFileEmitTime).count() >= 50;
    if (forceEmit || g_state.loadedCount <= 16 || (g_state.loadedCount % 25 == 0) || throttleElapsed) {
        g_state.lastFileEmitTime = now;
        emitLocked("file_loaded", g_state.stage, resource, source, ms, false, "");
    }
}

void emitFileMissing(
    std::string_view resource,
    std::string_view source,
    std::string_view detail) {
    if (!isActive()) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    std::string key;
    key.reserve(source.size() + 1 + resource.size());
    key.append(source);
    key.push_back(':');
    key.append(resource);
    if (!g_state.missingKeys.insert(std::move(key)).second) {
        return;
    }
    ++g_state.missingCount;
    emitLocked("file_missing", g_state.stage, resource, source, 0.0, false, detail);
}

void emitFileError(
    std::string_view resource,
    std::string_view source,
    std::string_view detail) {
    if (!isActive()) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    ++g_state.errorCount;
    emitLocked("file_error", g_state.stage, resource, source, 0.0, false, detail);
}

void emitFatal(
    std::string_view stage,
    std::string_view resource,
    std::string_view detail) {
    if (!isActive()) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    if (!stage.empty()) {
        g_state.stage = std::string(stage);
    }
    ++g_state.errorCount;
    g_state.fatal = true;
    g_state.fatalResource = scrubPath(resource);
    g_state.fatalDetail = scrubPath(detail);
    emitLocked("fatal", g_state.stage, g_state.fatalResource, "", 0.0, true, g_state.fatalDetail);
}

std::string statusLine() {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_state.fatal || !g_state.fatalDetail.empty()) {
        std::string msg = "LOAD ERROR [" + g_state.stage + "]";
        if (!g_state.fatalResource.empty() &&
            g_state.fatalDetail.find(g_state.fatalResource) == std::string::npos) {
            msg += " " + g_state.fatalResource;
        }
        if (!g_state.fatalDetail.empty()) {
            std::string trimmed = g_state.fatalDetail;
            if (trimmed.size() > 140) {
                trimmed.resize(137);
                trimmed += "...";
            }
            msg += ": " + trimmed;
        }
        return msg;
    }
    std::ostringstream oss;
    oss << formatFriendlyStage(g_state.stage)
        << " (" << g_state.loadedCount << " files";
    if (g_state.errorCount > 0) {
        oss << ", " << g_state.errorCount << " errors";
    }
    oss << ")";
    return oss.str();
}

} // namespace loadtelemetry

} // namespace reone

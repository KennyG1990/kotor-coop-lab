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

#pragma once

#include <cstdint>
#include <filesystem>
#include <string>
#include <string_view>

namespace reone {

/**
 * Progressive asset-load telemetry (LOAD-1): thread-safe NDJSON stream writer
 * and live LoadingScreen status provider.
 *
 * When disabled (pure unit tests outside Engine startup), all emit helpers are
 * wait-free no-ops after a single atomic check.
 */
namespace loadtelemetry {

struct Stats {
    bool active {false};
    bool streamOpen {false};
    bool fatal {false};
    uint64_t loadedCount {0};
    uint64_t missingCount {0};
    uint64_t errorCount {0};
    std::string stage;
    std::string fatalDetail;
};

/**
 * Enables in-memory stage/counter tracking and optionally opens `path` as a
 * truncated line-buffered NDJSON telemetry stream. If `path` is empty, tracking
 * stays active for in-game LoadingScreen status without file output. If `path`
 * cannot be opened, logs a single non-fatal warning and returns false.
 */
bool init(const std::filesystem::path &path = {});

/** Flushes and closes the NDJSON stream if open, resetting active state. */
void shutdown();

/** Resets all state, counters, and closes any open stream (for unit tests). */
void reset();

/** True when tracking (and/or NDJSON streaming) is active. */
bool isActive();

/** True when a fatal error has been recorded in the current session. */
bool hasError();

/** Thread-safe snapshot of current counters and stage. */
Stats stats();

/**
 * Scrubs local user home prefixes (C:\Users\<name>, /Users/<name>, /home/<name>,
 * %USERPROFILE%, $HOME) and normalizes separators to forward slashes.
 */
std::string scrubPath(std::string_view text);

/** Formats one NDJSON line without trailing newline. Exposed for unit tests. */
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
    std::string_view detail);

void emitStage(
    std::string_view stage,
    std::string_view resource = {},
    std::string_view detail = {},
    double ms = 0.0);

void emitNetStage(std::string_view stage, std::string_view detail = {});

void recordFileLoaded(
    std::string_view resource,
    std::string_view source,
    double ms = 0.0,
    bool forceEmit = false);

void emitFileMissing(
    std::string_view resource,
    std::string_view source = {},
    std::string_view detail = {});

void emitFileError(
    std::string_view resource,
    std::string_view source = {},
    std::string_view detail = {});

void emitFatal(
    std::string_view stage,
    std::string_view resource,
    std::string_view detail);

/**
 * Concise single-line human status suitable for LoadingScreen::LBL_HINT:
 * `"Stage: <stage> (<loaded> files, <missing> missing, <errors> errors)"`
 * or `"LOAD ERROR [<stage>]: <scrubbed detail>"` after a fatal error.
 */
std::string statusLine();

} // namespace loadtelemetry

} // namespace reone

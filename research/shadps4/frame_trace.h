// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <atomic>
#include <cstddef>
#include <string>
#include <utility>

namespace VideoCore {

/// Writes down how one whole frame is drawn, after a screenshot is asked for.
/// Any thread may ask. Everything else belongs to the thread that runs graphics commands.
class FrameTrace {
public:
    static constexpr std::size_t MaxBytes = 16 * 1024 * 1024;

    void Request() {
        requested.store(true, std::memory_order_relaxed);
    }

    [[nodiscard]] bool Active() const {
        return active;
    }

    /// Adds one line. Ignored when no frame is being recorded.
    void Line(const std::string& line) {
        if (!active || truncated) {
            return;
        }
        if (text.size() + line.size() > MaxBytes) {
            text += "The rest did not fit.\n";
            truncated = true;
            return;
        }
        text += line;
        text += '\n';
    }

    /// Call between frames. Returns the text of a frame that is now complete, or nothing.
    std::string EndFrame() {
        const bool start = requested.exchange(false, std::memory_order_relaxed);
        std::string complete = std::exchange(text, {});
        active = start;
        truncated = false;
        return complete;
    }

private:
    std::atomic<bool> requested{};
    bool active{};
    bool truncated{};
    std::string text;
};

inline FrameTrace frame_trace;

} // namespace VideoCore

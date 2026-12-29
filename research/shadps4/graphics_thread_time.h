// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>

namespace VideoCore::GraphicsThread {

/// What the thread that runs the game's graphics commands can be held up by.
enum class WaitFor : std::size_t { Game, Gpu, Display, Count };

inline std::array<std::atomic<std::uint64_t>, static_cast<std::size_t>(WaitFor::Count)> waited_ns{};
inline thread_local bool is_current = false;

/// Adds the time until the end of the scope. Does nothing on other threads.
class WaitScope {
public:
    explicit WaitScope(WaitFor reason_) : reason{reason_} {
        if (is_current) {
            start = std::chrono::steady_clock::now();
        }
    }
    ~WaitScope() {
        if (is_current) {
            const auto elapsed = std::chrono::steady_clock::now() - start;
            waited_ns[static_cast<std::size_t>(reason)] +=
                std::chrono::duration_cast<std::chrono::nanoseconds>(elapsed).count();
        }
    }
    WaitScope(const WaitScope&) = delete;
    WaitScope& operator=(const WaitScope&) = delete;

private:
    WaitFor reason;
    std::chrono::steady_clock::time_point start{};
};

/// Share of the last window spent on each wait, in percent. The rest was work.
class Shares {
public:
    struct Report {
        double busy, game, gpu, display;
    };

    Report Take(double window_ms) {
        std::array<double, static_cast<std::size_t>(WaitFor::Count)> percent{};
        double waiting = 0.0;
        for (std::size_t i = 0; i < percent.size(); ++i) {
            const std::uint64_t now = waited_ns[i].load();
            percent[i] = static_cast<double>(now - previous[i]) / 1e4 / window_ms;
            previous[i] = now;
            waiting += percent[i];
        }
        return {waiting < 100.0 ? 100.0 - waiting : 0.0, percent[0], percent[1], percent[2]};
    }

private:
    std::array<std::uint64_t, static_cast<std::size_t>(WaitFor::Count)> previous{};
};

} // namespace VideoCore::GraphicsThread

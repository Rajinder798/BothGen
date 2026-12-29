// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <algorithm>
#include <chrono>
#include <cstdint>

namespace framegen {

using Clock = std::chrono::steady_clock;
using Milliseconds = std::chrono::duration<double, std::milli>;

/// Follows how fast the game's frames arrive and decides whether a frame between two is worth
/// making, and how long after it the real one is shown.
class Pace {
public:
    /// The display's refresh rate, or 0 when it is not known.
    explicit Pace(double refresh_rate_) : refresh_rate{refresh_rate_} {}

    /// Call once for every frame of the game. Returns whether to make one before it.
    bool Arrived(Clock::time_point now) {
        const double gap = Milliseconds{now - last}.count();
        const bool is_first = last == Clock::time_point{};
        last = now;
        // What counts as a stop depends on the game: 100 ms are one at 60 FPS, but not at 15.
        const double longest =
            average == 0.0 ? LongestSlowGap : std::clamp(average * 1.8, LongestGap, LongestSlowGap);
        if (is_first || gap > longest) {
            // A pause or a loading screen says nothing about the frames that follow.
            average = 0.0;
            return false;
        }
        average = average == 0.0 ? gap : average + (gap - average) * 0.15;
        if (refresh_rate > 0.0) {
            // Twice the game's rate must fit the display. The two limits keep a rate close to one
            // of them from switching all the time.
            const double shown = 2000.0 / average;
            is_worth_it = shown < refresh_rate * (is_worth_it ? 1.25 : 1.1);
        }
        return is_worth_it;
    }

    /// Half the time between two frames of the game.
    [[nodiscard]] Clock::duration Half() const {
        return std::chrono::duration_cast<Clock::duration>(Milliseconds{average / 2.0});
    }

private:
    static constexpr double LongestGap = 70.0;
    static constexpr double LongestSlowGap = 130.0; ///< Below about 8 FPS nothing looks like motion.

    double refresh_rate;
    double average{};
    bool is_worth_it{true};
    Clock::time_point last{};
};

/// Tells a cut to another scene from sparks, smoke and flashes. Those leave much unexplained too,
/// but in one frame after another; a cut stands out from the frames before it.
class SceneWatch {
public:
    /// Call once for every pair of frames, with the share of the picture that no motion explains.
    bool IsCut(double share) {
        const bool is_cut = share > std::max(0.25, usual * 1.5 + 0.15);
        usual += (share - usual) * 0.2;
        return is_cut;
    }

    [[nodiscard]] double Usual() const {
        return usual;
    }

private:
    double usual{};
};

} // namespace framegen

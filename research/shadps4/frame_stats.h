// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <algorithm>
#include <cstddef>
#include <functional>
#include <numeric>
#include <optional>
#include <vector>

namespace Libraries::VideoOut {

/// Collects the time between frames the game shows and reports once per window.
class FrameStats {
public:
    static constexpr double WindowMs = 10'000.0;
    static constexpr double SlowMs = 50.0;

    struct Report {
        std::size_t frames;
        double seconds;
        double average_fps;
        double low_fps; ///< Average over the slowest 1% of the frames, at least one frame.
        double longest_ms;
        std::size_t slow_frames;
    };

    std::optional<Report> Add(double frame_ms) {
        times.push_back(frame_ms);
        total_ms += frame_ms;
        if (total_ms < WindowMs) {
            return std::nullopt;
        }
        std::ranges::sort(times, std::greater{});
        const std::size_t count = std::max<std::size_t>(times.size() / 100, 1);
        const double slowest = std::accumulate(times.begin(), times.begin() + count, 0.0);
        const Report report{
            .frames = times.size(),
            .seconds = total_ms / 1000.0,
            .average_fps = times.size() * 1000.0 / total_ms,
            .low_fps = count * 1000.0 / slowest,
            .longest_ms = times.front(),
            .slow_frames = static_cast<std::size_t>(
                std::ranges::count_if(times, [](double ms) { return ms > SlowMs; })),
        };
        times.clear();
        total_ms = 0.0;
        return report;
    }

private:
    std::vector<double> times;
    double total_ms{};
};

} // namespace Libraries::VideoOut

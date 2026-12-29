// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "frame_stats.h"
#include "graphics_thread_time.h"
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <thread>

void Check(bool value, const char* what) {
    if (!value) {
        std::cerr << "Failed: " << what << '\n';
        std::exit(1);
    }
}

bool Near(double a, double b) {
    return std::abs(a - b) < 0.01;
}

int main() {
    Libraries::VideoOut::FrameStats stats;

    // 500 even frames: nothing until the window is full, then one report.
    for (int i = 0; i < 499; ++i) {
        Check(!stats.Add(20.0), "early report");
    }
    const auto even = stats.Add(20.0);
    Check(even && even->frames == 500 && Near(even->seconds, 10.0), "window");
    Check(Near(even->average_fps, 50.0) && Near(even->low_fps, 50.0), "even rate");
    Check(even->slow_frames == 0 && Near(even->longest_ms, 20.0), "even frames");

    // One freeze stands out in the low and longest values. The last window is gone.
    Check(!stats.Add(1000.0), "reset");
    std::optional<Libraries::VideoOut::FrameStats::Report> frozen;
    for (int i = 0; i < 900 && !frozen; ++i) {
        frozen = stats.Add(10.0);
    }
    Check(frozen && frozen->frames == 901 && frozen->slow_frames == 1, "freeze count");
    Check(Near(frozen->average_fps, 90.1) && Near(frozen->longest_ms, 1000.0), "freeze average");
    Check(Near(frozen->low_fps, 9000.0 / 1080.0), "slowest 1% average");

    // A single gap longer than the window still reports.
    const auto gap = stats.Add(12'000.0);
    Check(gap && gap->frames == 1 && Near(gap->low_fps, 1000.0 / 12'000.0), "long gap");
    // Waits count only on the graphics thread, and only once per window.
    namespace T = VideoCore::GraphicsThread;
    T::Shares shares;
    {
        T::WaitScope ignored{T::WaitFor::Gpu};
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    Check(Near(shares.Take(10.0).busy, 100.0), "other thread");
    T::is_current = true;
    {
        T::WaitScope counted{T::WaitFor::Gpu};
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    const auto share = shares.Take(1000.0);
    Check(share.gpu >= 2.0 && Near(share.busy + share.gpu, 100.0) && Near(share.game, 0.0), "share");
    Check(Near(shares.Take(1000.0).busy, 100.0), "share reset");
    std::cout << "Frame statistics checks passed\n";
}

// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include <cstdio>
#include <cstdlib>

#include "pace.h"

using namespace framegen;

static void Require(bool condition, const char* what) {
    if (!condition) {
        std::fprintf(stderr, "FAILED: %s\n", what);
        std::exit(1);
    }
}

/// How many extra frames a second of game frames at this rate gets, and the last answer.
static int Play(Pace& pace, Clock::time_point& now, double rate, int frames) {
    int made = 0;
    for (int i = 0; i < frames; ++i) {
        now += std::chrono::duration_cast<Clock::duration>(Milliseconds{1000.0 / rate});
        made += pace.Arrived(now);
    }
    return made;
}

int main() {
    Clock::time_point now{std::chrono::hours{1}};
    {
        Pace pace{120.0};
        Require(!pace.Arrived(now), "nothing comes before the first frame");
        Require(Play(pace, now, 60.0, 100) == 100, "60 doubled fits 120");
        const double half = Milliseconds{pace.Half()}.count();
        Require(half > 8.2 && half < 8.5, "the extra frame gets half the time");
        now += std::chrono::milliseconds{500};
        Require(!pace.Arrived(now), "no frame between two sides of a freeze");
        Require(Play(pace, now, 60.0, 10) == 10, "it goes on after a freeze");
        Play(pace, now, 120.0, 60);
        Require(Play(pace, now, 120.0, 60) == 0, "240 does not fit 120");
        Play(pace, now, 60.0, 60);
        Require(Play(pace, now, 60.0, 60) == 60, "back at 60 it starts again");
    }
    {
        Pace pace{144.0};
        pace.Arrived(now);
        Require(Play(pace, now, 75.0, 100) == 100, "a little over the display's rate is fine");
        Require(Play(pace, now, 85.0, 200) == 200, "no switching close to the limit");
        Play(pace, now, 100.0, 60);
        Require(Play(pace, now, 85.0, 200) == 0, "no switching back close to the limit");
    }
    {
        Pace pace{60.0};
        pace.Arrived(now);
        Play(pace, now, 60.0, 30);
        Require(Play(pace, now, 60.0, 60) == 0, "a 60 Hz display has no room at 60 FPS");
        Play(pace, now, 30.0, 60);
        Require(Play(pace, now, 30.0, 60) == 60, "but it has at 30 FPS");
    }
    {
        Pace pace{0.0};
        pace.Arrived(now);
        Require(Play(pace, now, 120.0, 60) == 60, "an unknown display takes everything");
        Require(Play(pace, now, 5.0, 10) == 0, "too slow to look like motion");
    }
    {
        Pace pace{144.0};
        pace.Arrived(now);
        Require(Play(pace, now, 15.0, 50) == 50, "a slow but steady game gets its frames");
        int made = 0;
        for (int i = 0; i < 100; ++i) {
            now += std::chrono::milliseconds{i % 2 ? 90 : 50};
            made += pace.Arrived(now);
        }
        Require(made == 100, "also when they come unevenly");
        now += std::chrono::milliseconds{200};
        Require(!pace.Arrived(now), "a freeze stays a freeze");
        Play(pace, now, 60.0, 60);
        now += std::chrono::milliseconds{100};
        Require(!pace.Arrived(now), "at 60 FPS 100 ms are a stop");
    }
    {
        SceneWatch scenes;
        for (int i = 0; i < 60; ++i) {
            Require(!scenes.IsCut(0.05), "ordinary motion is no cut");
        }
        Require(scenes.IsCut(0.45), "a cut stands out");
        Require(!scenes.IsCut(0.05), "the frame after a cut is ordinary");
        int cuts = 0;
        for (int i = 0; i < 100; ++i) {
            cuts += scenes.IsCut(i % 2 ? 0.45 : 0.35);
        }
        Require(cuts <= 3, "lasting sparks and smoke are no cuts");
        Require(scenes.IsCut(0.95), "a cut is still seen between them");
    }
    std::puts("Frame generation pace: all checks passed");
    return 0;
}

// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "frame_trace.h"

#include <iostream>

static int failures = 0;

static void check(bool condition, const char* what) {
    if (!condition) {
        std::cerr << "failed: " << what << '\n';
        ++failures;
    }
}

int main() {
    VideoCore::FrameTrace trace;
    trace.Line("before");
    check(trace.EndFrame().empty() && !trace.Active(), "nothing is recorded unasked");

    trace.Request();
    trace.Line("rest of the current frame");
    check(!trace.Active(), "recording waits for a whole frame");
    check(trace.EndFrame().empty() && trace.Active(), "recording starts at the next frame");
    trace.Line("one");
    trace.Line("two");
    check(trace.EndFrame() == "one\ntwo\n" && !trace.Active(), "exactly one frame is returned");
    trace.Line("after");
    check(trace.EndFrame().empty(), "recording stops");

    trace.Request();
    trace.EndFrame();
    const std::string half(VideoCore::FrameTrace::MaxBytes / 2, 'x');
    for (int i = 0; i < 4; ++i) {
        trace.Line(half);
    }
    const std::string full = trace.EndFrame();
    check(full.size() < VideoCore::FrameTrace::MaxBytes + 100 && full.ends_with("did not fit.\n"),
          "the size is limited and says so");
    return failures;
}

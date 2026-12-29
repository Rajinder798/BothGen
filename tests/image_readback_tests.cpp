// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "image_readback.h"

#include <iostream>

static int failures = 0;

static void check(bool condition, const char* what) {
    if (!condition) {
        std::cerr << "failed: " << what << '\n';
        ++failures;
    }
}

using VideoCore::ReadbackHistory;

/// Whether the last of `count` readbacks, `step` frames apart, may arrive late.
static bool after(int count, std::uint64_t step, std::uint64_t bytes = 3072, bool packed = false) {
    ReadbackHistory history;
    bool late = false;
    for (int i = 0; i < count; ++i) {
        late = history.Add(1 + i * step, bytes, packed);
    }
    return late;
}

int main() {
    check(!after(1, 1), "the first result is waited for");
    check(!after(ReadbackHistory::MinRepeats, 1), "so are the next few");
    check(after(ReadbackHistory::MinRepeats + 1, 1), "a result made every frame may be late");
    check(after(50, ReadbackHistory::MaxGap), "also when a game cycles through copies");
    check(!after(50, ReadbackHistory::MaxGap + 1), "a result made now and then is waited for");
    check(!after(50, 1, ReadbackHistory::MaxBytes + 1), "large images are waited for");
    check(!after(50, 1, 3072, true), "images that can hold a packed texture are waited for");

    ReadbackHistory history;
    for (int i = 0; i < 50; ++i) {
        check(!history.Add(7, 16, false), "many readbacks in one frame are not a habit");
    }
    for (std::uint64_t frame = 8; frame < 40; ++frame) {
        history.Add(frame, 16, false);
    }
    check(history.Add(40, 16, false), "the habit forms");
    check(!history.Add(100, 16, false), "and ends after a pause");
    return failures;
}

// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include <cstdio>
#include <cstdlib>
#include <map>
#include <random>
#include <vector>

#include "guest_data.h"
#include "repeated_work.h"

namespace GuestData = VideoCore::GuestData;
using GuestData::ReuseCheck;
using GuestData::WrittenRange;

static void check(bool ok, const char* what) {
    if (!ok) {
        std::fprintf(stderr, "failed: %s\n", what);
        std::exit(1);
    }
}

static void written_range() {
    WrittenRange range;
    check(!range.Overlaps(0, ~0ULL, 0), "nothing is written at first");
    range.Add(0x1000, 0x100, 5);
    range.Add(0x3000, 0x10, 5);
    check(range.Overlaps(0x10FF, 1, 5) && range.Overlaps(0x2000, 4, 5), "all between is covered");
    check(!range.Overlaps(0x0FFF, 1, 5) && !range.Overlaps(0x3010, 4, 5), "the ends are not");
    check(!range.Overlaps(0x1000, 4, 6), "a new epoch has no writes yet");
    range.Add(0x9000, 4, 6);
    check(!range.Overlaps(0x1000, 4, 6), "old writes do not come back");
}

static void reuse_check() {
    ReuseCheck reuse;
    int due = 0;
    for (int i = 0; i < 1600; ++i) {
        if (reuse.IsDue()) {
            ++due;
            reuse.Result(true);
        }
    }
    check(due == 100, "one in 16 is compared at first");
    for (int i = 0; i < 20000; ++i) {
        reuse.Result(true);
    }
    due = 0;
    for (int i = 0; i < 102400; ++i) {
        due += reuse.IsDue();
    }
    check(due == 100, "one in 1024 is compared later");
    for (std::uint32_t i = 0; i < ReuseCheck::MaxDifferent; ++i) {
        check(reuse.IsAllowed(), "a single difference does not stop it");
        reuse.Result(false);
    }
    check(!reuse.IsAllowed(), "a few differences stop it for good");
}

// A model of the engine: memory that changes only at synchronization points, or through the
// constant engine. A reused copy must always hold what a new copy would.
static void model() {
    std::mt19937_64 random{7};
    std::vector<std::uint32_t> memory(64);
    std::vector<std::uint32_t> stream;
    VideoCore::AnswerTable<2, std::uint64_t, 16> copies;
    WrittenRange constants;
    int reused = 0;
    for (int step = 0; step < 400000; ++step) {
        const std::uint64_t at = random() % memory.size();
        const std::uint64_t now = GuestData::epoch.load();
        switch (random() % 40) {
        case 0:
            memory[at] = static_cast<std::uint32_t>(random());
            GuestData::MayChange();
            break;
        case 1:
            memory[at] = static_cast<std::uint32_t>(random());
            constants.Add(at, 1, now);
            break;
        default:
            const std::uint64_t size = 1 + random() % 2;
            if (at + size > memory.size() || constants.Overlaps(at, size, now)) {
                break;
            }
            if (const auto* offset = copies.Find({at, size}, now)) {
                ++reused;
                for (std::uint64_t i = 0; i < size; ++i) {
                    check(stream[*offset + i] == memory[at + i], "a reused copy is up to date");
                }
            } else {
                copies.Store({at, size}, stream.size(), now);
                stream.insert(stream.end(), memory.begin() + static_cast<std::ptrdiff_t>(at),
                              memory.begin() + static_cast<std::ptrdiff_t>(at + size));
            }
        }
    }
    check(reused > 1000, "copies are reused");
}

int main() {
    written_range();
    reuse_check();
    model();
    std::puts("ok");
}

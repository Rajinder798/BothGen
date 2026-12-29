// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "readback_pages.h"

#include <iostream>
#include <random>
#include <utility>

using VideoCore::ReadbackPages;
using Ranges = std::vector<std::pair<std::uint64_t, std::uint64_t>>;

static int failures = 0;

static void check(bool condition, const char* what) {
    if (!condition) {
        std::cerr << "failed: " << what << '\n';
        ++failures;
    }
}

static Ranges intact(const ReadbackPages& pages, std::uint64_t at, std::uint64_t size) {
    Ranges found;
    pages.ForEachIntact(at, size, [&](auto from, auto bytes) { found.emplace_back(from, bytes); });
    return found;
}

static Ranges watched(const ReadbackPages& pages) {
    Ranges found;
    pages.ForEachWatched([&](auto from, auto bytes) { found.emplace_back(from, bytes); });
    return found;
}

static void by_example() {
    // 0x1200 to 0x4A00 touches the pages 0x1000, 0x2000, 0x3000 and 0x4000.
    ReadbackPages pages{0x1200, 0x3800};
    check(watched(pages) == Ranges{{0x1000, 0x4000}}, "every touched page is watched");
    check(intact(pages, 0, 0x10000) == Ranges{{0x1200, 0x3800}}, "all of the result is intact");
    check(intact(pages, 0x2100, 0x10) == Ranges{{0x2100, 0x10}}, "a part can be asked for");
    check(intact(pages, 0x4A00, 0x100).empty(), "nothing exists past the end");
    check(pages.Overlaps(0x49FF, 1) && !pages.Overlaps(0x4A00, 1) && !pages.Overlaps(0x1100, 0x100),
          "overlap uses exact bounds");

    Ranges unwatched;
    const auto unwatch = [&](std::uint64_t page) { unwatched.emplace_back(page, 0); };
    pages.Write(0x1000, 8, unwatch);
    check(unwatched == Ranges{{0x1000, 0}}, "a neighbour's write ends the watch of its page");
    check(intact(pages, 0, 0x10000) == Ranges{{0x1200, 0x3800}}, "but takes nothing away");
    pages.Write(0x3008, 8, unwatch);
    check(intact(pages, 0, 0x10000) == Ranges{{0x1200, 0x1E00}, {0x4000, 0xA00}},
          "the game's own write takes its page back");
    pages.Write(0x3010, 8, unwatch);
    pages.Write(0x1200, 1, unwatch);
    check(unwatched == Ranges{{0x1000, 0}, {0x3000, 0}}, "each page is let go once");
    check(intact(pages, 0, 0x2000).empty(), "a page let go earlier can still be lost");
    check(watched(pages) == Ranges{{0x2000, 0x1000}, {0x4000, 0x1000}}, "the rest stays watched");
    pages.Write(0, 0x100000, unwatch);
    check(intact(pages, 0, 0x100000).empty() && watched(pages).empty(), "unmapping takes it all");
    pages.Write(0x9000, 0x1000, unwatch);
    pages.Write(0x2000, 0, unwatch);
    check(unwatched.size() == 4, "writes elsewhere and empty writes do nothing");
}

/// Compares with a model that keeps one flag for every byte.
static void against_a_model() {
    std::mt19937 random{20261228};
    constexpr std::uint64_t Space = 12 * ReadbackPages::PageSize;
    for (int round = 0; round < 300; ++round) {
        const std::uint64_t begin = random() % (Space - 1);
        const std::uint64_t size = 1 + random() % (Space - begin);
        ReadbackPages pages{begin, size};
        std::vector<bool> alive(Space);
        std::fill_n(alive.begin() + static_cast<std::ptrdiff_t>(begin), size, true);
        for (int step = 0; step < 6; ++step) {
            const std::uint64_t at = random() % Space;
            const std::uint64_t bytes = 1 + random() % (random() % 2 ? 16 : Space - at);
            pages.Write(at, bytes, [](std::uint64_t) {});
            const std::uint64_t from = std::max(at, begin);
            const std::uint64_t to = std::min(at + bytes, begin + size);
            if (from < to) {
                const std::uint64_t low = from / ReadbackPages::PageSize * ReadbackPages::PageSize;
                for (std::uint64_t i = low; i < Space && (i < to || i % ReadbackPages::PageSize);
                     ++i) {
                    alive[i] = false;
                }
            }
            std::vector<bool> reported(Space);
            pages.ForEachIntact(0, Space, [&](auto start, auto count) {
                std::fill_n(reported.begin() + static_cast<std::ptrdiff_t>(start), count, true);
            });
            check(reported == alive, "matches the model");
            const std::uint64_t part = random() % Space;
            const std::uint64_t part_size = random() % (Space - part);
            std::uint64_t expected = 0;
            std::uint64_t counted = 0;
            for (std::uint64_t i = part; i < part + part_size; ++i) {
                expected += alive[i];
            }
            pages.ForEachIntact(part, part_size, [&](auto start, auto count) {
                check(start >= part && start + count <= part + part_size, "stays in the part");
                counted += count;
            });
            check(counted == expected, "a part matches the model");
        }
    }
}

int main() {
    by_example();
    against_a_model();
    return failures != 0;
}

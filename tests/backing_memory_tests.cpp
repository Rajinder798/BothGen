// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include <cstdio>
#include <cstdlib>
#include <random>
#include <utility>
#include <vector>

#ifdef _WIN32
#define NOMINMAX
#endif
#include "backing_memory.h"

static void Require(bool condition, const char* what) {
    if (!condition) {
        std::fprintf(stderr, "FAILED: %s\n", what);
        std::exit(1);
    }
}

static void TestRanges() {
    using Parts = std::vector<std::pair<std::uint64_t, std::uint64_t>>;
    Core::CommittedRanges ranges;
    Parts parts;
    const auto keep = [&](std::uint64_t begin, std::uint64_t end) {
        parts.emplace_back(begin, end);
        return true;
    };
    ranges.Add(10, 20, keep);
    ranges.Add(30, 40, keep);
    ranges.Add(12, 18, keep);
    Require(parts == Parts{{10, 20}, {30, 40}}, "known memory is not asked for again");
    parts.clear();
    ranges.Add(5, 50, keep);
    Require(parts == Parts{{5, 10}, {20, 30}, {40, 50}}, "only the gaps are asked for");
    Require(ranges.Count() == 1 && ranges.Total() == 45, "touching ranges become one");
    Require(!ranges.Add(40, 70, [](std::uint64_t, std::uint64_t) { return false; }), "a refusal");
    Require(ranges.Total() == 45 && ranges.Count() == 1, "refused memory is not counted");
    parts.clear();
    ranges.Add(40, 70, keep);
    Require(parts == Parts{{50, 70}}, "refused memory is asked for again");

    // Compare with a plain list of what is there, in any order and with refusals.
    std::mt19937 random{7};
    Core::CommittedRanges many;
    std::vector<bool> there(300);
    for (int i = 0; i < 20'000; ++i) {
        if (i % 500 == 0) {
            many = {};
            there.assign(there.size(), false);
        }
        const std::uint64_t begin = random() % 290;
        const std::uint64_t end = begin + random() % 10;
        const bool is_done = many.Add(begin, end, [&](std::uint64_t from, std::uint64_t to) {
            Require(from < to && from >= begin && to <= end, "asked within the range");
            if (random() % 8 == 0) {
                return false;
            }
            for (std::uint64_t at = from; at < to; ++at) {
                Require(!there[at], "never asked twice");
                there[at] = true;
            }
            return true;
        });
        std::uint64_t total = 0;
        for (std::uint64_t at = 0; at < there.size(); ++at) {
            total += there[at];
            Require(!is_done || at < begin || at >= end || there[at], "all of it is there");
        }
        Require(total == many.Total(), "the total is right");
    }
}

#ifdef _WIN32
static void TestMemory() {
    const HANDLE process = GetCurrentProcess();
    // More than most PCs can give, so it only works if it is not asked for at once.
    constexpr std::uint64_t Size = 0x10'0000'0000;
    Core::BackingMemory memory;
    Require(memory.Create(process, Size), "64 GB of address space");
    Require(memory.IsGrowing(), "memory is taken when it is used");
    constexpr std::uint64_t At = 0x8'0000'4000, Length = 0x30'0000;
    Require(memory.Use(At, Length), "3 MB in the middle");
    Require(memory.Used() == 0x10000 + Length, "nothing more is taken");

    // As the engine does it: a view in a place that was kept free, with its own protection.
    constexpr std::uint64_t Map = At + 0xC000;
    auto* const place =
        VirtualAlloc2(process, nullptr, 0x20'0000, MEM_RESERVE | MEM_RESERVE_PLACEHOLDER,
                      PAGE_NOACCESS, nullptr, 0);
    auto* const view = static_cast<std::uint8_t*>(
        MapViewOfFile3(memory.Section(), process, place, Map, 0x20'0000, MEM_REPLACE_PLACEHOLDER,
                       PAGE_READWRITE, nullptr, 0));
    Require(view != nullptr, "a view of it");
    for (std::uint64_t i = 0; i < 0x20'0000; i += 0x1000) {
        Require(view[i] == 0, "new memory is empty");
        view[i] = static_cast<std::uint8_t>(i >> 12);
        Require(memory.Base()[Map + i] == view[i], "both views show the same memory");
    }
    DWORD before{};
    Require(VirtualProtect(view, 0x4000, PAGE_NOACCESS, &before) != 0, "protection changes");
    Require(memory.Use(At, Length * 2) && memory.Base()[Map + 0x5000] == 5, "growing keeps it");
    UnmapViewOfFile2(process, view, MEM_PRESERVE_PLACEHOLDER);
    Require(memory.Base()[Map + 0x6000] == 6, "it outlives the view");
    memory.Close();

    Core::BackingMemory whole;
    Require(whole.Create(process, 0x100'0000) && whole.Use(0, 0x100'0000), "the whole of it");
    whole.Base()[0xFF'FFFF] = 1;
    whole.Close();
}
#endif

int main() {
    TestRanges();
#ifdef _WIN32
    TestMemory();
#endif
    std::puts("Backing memory: all checks passed");
    return 0;
}

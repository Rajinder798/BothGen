// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace VideoCore {

/// The guest memory a finished picture will be written to, page by page, while the graphics card
/// still works on it. Pages are watched for writes meanwhile. A page the game writes to first
/// belongs to the game again: the late result must not overwrite it. The idea of deciding this per
/// page is from cuesta4's shadPS4 fork (branch eltutz, ReadbackTracker).
class ReadbackPages {
public:
    static constexpr std::uint64_t PageSize = 4096;

    ReadbackPages(std::uint64_t begin_, std::uint64_t size)
        : begin{begin_}, end{begin_ + size}, first_page{begin_ / PageSize * PageSize},
          pages((end - first_page + PageSize - 1) / PageSize, State::Watched) {}

    [[nodiscard]] bool Overlaps(std::uint64_t other, std::uint64_t size) const {
        return other < end && begin < other + size;
    }

    /// Something else wrote to memory. Calls unwatch(page address) for pages that no longer need
    /// watching: a page is writable after its first fault, so later writes would not be seen.
    template <class Func>
    void Write(std::uint64_t other, std::uint64_t size, Func&& unwatch) {
        const std::uint64_t other_end = other + size;
        const std::uint64_t pages_end = first_page + pages.size() * PageSize;
        if (size == 0 || other >= pages_end || other_end <= first_page) {
            return;
        }
        const std::size_t first = other <= first_page ? 0 : (other - first_page) / PageSize;
        const std::size_t last = (std::min(other_end, pages_end) - 1 - first_page) / PageSize;
        for (std::size_t i = first; i <= last; ++i) {
            const std::uint64_t page = first_page + i * PageSize;
            if (pages[i] == State::Watched) {
                unwatch(page);
                pages[i] = State::Intact;
            }
            // A neighbour that shares the first or last page does not take the result away.
            if (std::max({page, begin, other}) < std::min({page + PageSize, end, other_end})) {
                pages[i] = State::Lost;
            }
        }
    }

    /// Calls func(address, size) for each part of the range that still holds the result.
    template <class Func>
    void ForEachIntact(std::uint64_t other, std::uint64_t size, Func&& func) const {
        if (size == 0 || !Overlaps(other, size)) {
            return;
        }
        // Only look at the pages asked for: a texture can have thousands.
        const std::size_t from_page = other <= first_page ? 0 : (other - first_page) / PageSize;
        const std::size_t to_page = (std::min(end, other + size) - 1 - first_page) / PageSize + 1;
        ForEachRun(
            from_page, to_page, [](State state) { return state != State::Lost; },
            [&](std::uint64_t run_begin, std::uint64_t run_end) {
                const std::uint64_t from = std::max({run_begin, begin, other});
                const std::uint64_t to = std::min({run_end, end, other + size});
                if (from < to) {
                    func(from, to - from);
                }
            });
    }

    /// Calls func(address, size) for each run of whole pages that is still watched.
    template <class Func>
    void ForEachWatched(Func&& func) const {
        ForEachRun(
            0, pages.size(), [](State state) { return state == State::Watched; },
            [&](std::uint64_t from, std::uint64_t to) { func(from, to - from); });
    }

private:
    enum class State : std::uint8_t { Watched, Intact, Lost };

    template <class Match, class Func>
    void ForEachRun(std::size_t i, std::size_t last, Match&& match, Func&& func) const {
        while (i < last) {
            if (!match(pages[i])) {
                ++i;
                continue;
            }
            const std::size_t start = i;
            while (i < last && match(pages[i])) {
                ++i;
            }
            func(first_page + start * PageSize, first_page + i * PageSize);
        }
    }

    std::uint64_t begin;
    std::uint64_t end;
    std::uint64_t first_page;
    std::vector<State> pages;
};

} // namespace VideoCore

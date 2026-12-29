// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <algorithm>
#include <atomic>
#include <cstdint>

namespace VideoCore::GuestData {

/// Changes whenever the contents of the game's memory may be different for the next draw. The
/// console's graphics chip reads through caches, so a game has to synchronize before it lets a
/// draw read an address again that has new contents. Between two such points a copy stays good.
inline std::atomic<std::uint64_t> epoch{1};

inline void MayChange() {
    epoch.fetch_add(1, std::memory_order_release);
}

/// The constant engine writes constants for the coming draws while others are still being drawn.
/// Counting each of its writes as a change would make every epoch one draw long, so the memory it
/// wrote to in this epoch is remembered instead. Only the graphics thread uses this.
class WrittenRange {
public:
    void Add(std::uint64_t address, std::uint64_t size, std::uint64_t now) {
        if (now != since) {
            *this = {};
            since = now;
        }
        begin = std::min(begin, address);
        end = std::max(end, address + size);
    }

    [[nodiscard]] bool Overlaps(std::uint64_t address, std::uint64_t size,
                                std::uint64_t now) const {
        return now == since && address < end && begin < address + size;
    }

private:
    std::uint64_t begin = ~0ULL;
    std::uint64_t end = 0;
    std::uint64_t since = 0;
};

inline WrittenRange constant_engine_writes;

/// Whether a reused copy should be compared with the game's memory: often at first, rarely once
/// many comparisons went well. Reuse stops for good after a few that did not.
class ReuseCheck {
public:
    static constexpr std::uint32_t MaxDifferent = 3;

    [[nodiscard]] bool IsAllowed() const {
        return different < MaxDifferent;
    }

    [[nodiscard]] bool IsDue() {
        const std::uint32_t interval = compared < 20000 ? 16 : 1024;
        return ++reused % interval == 0;
    }

    void Result(bool same) {
        ++compared;
        different += !same;
    }

    [[nodiscard]] std::uint32_t Different() const {
        return different;
    }

private:
    std::uint64_t reused{};
    std::uint32_t compared{};
    std::uint32_t different{};
};

} // namespace VideoCore::GuestData

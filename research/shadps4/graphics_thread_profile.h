// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <span>

namespace VideoCore::GraphicsThread {

/// Whether the bytes before a return address look like a call instruction.
inline bool FollowsCall(std::span<const std::uint8_t, 8> before) {
    const auto at = [&](std::size_t back) { return before[8 - back]; };
    const auto is_call = [](std::uint8_t modrm) { return ((modrm >> 3) & 7) == 2; };
    return at(5) == 0xE8 ||                     // call rel32
           (at(2) == 0xFF && is_call(at(1))) || // call reg or [reg]
           (at(3) == 0xFF && is_call(at(2))) || // call [reg+disp8] or [reg+index]
           (at(4) == 0xFF && is_call(at(3))) || // call [reg+index+disp8]
           (at(6) == 0xFF && is_call(at(5))) || // call [rip+disp32] or [reg+disp32]
           (at(7) == 0xFF && is_call(at(6)));   // call [reg+index+disp32]
}

/// Finds what are probably return addresses in a copy of a stack, innermost first. Old values can
/// remain on a stack, so a rare wrong entry is expected. `code` starts at address `base`.
template <std::size_t N>
std::array<std::uint32_t, N> FindCallers(std::span<const std::uint64_t> stack, std::uint64_t base,
                                         std::span<const std::uint8_t> code) {
    std::array<std::uint32_t, N> callers{};
    std::size_t found = 0;
    for (const std::uint64_t value : stack) {
        if (found == N) {
            break;
        }
        if (value < base + 8 || value >= base + code.size()) {
            continue;
        }
        const std::size_t offset = value - base;
        if (FollowsCall(code.subspan(offset - 8).template first<8>())) {
            callers[found++] = static_cast<std::uint32_t>(offset);
        }
    }
    return callers;
}

/// Notes what the thread that creates it is doing, a few hundred times a second, while it works.
/// Only on Windows, and only when PS4_RUNTIME_PROFILE is set. Each line of the file is: seconds,
/// where the thread was, and up to six callers, as offsets into the program for the linker's map
/// file.
class Profiler {
public:
    explicit Profiler(const std::filesystem::path& path);
    ~Profiler();

private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};

} // namespace VideoCore::GraphicsThread

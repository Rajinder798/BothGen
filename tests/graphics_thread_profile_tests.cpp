// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "graphics_thread_profile.h"

#include <iostream>
#include <vector>

using namespace VideoCore::GraphicsThread;

static int failures = 0;

static void check(bool condition, const char* what) {
    if (!condition) {
        std::cerr << "failed: " << what << '\n';
        ++failures;
    }
}

int main() {
    constexpr std::uint64_t base = 0x700000000000;
    std::vector<std::uint8_t> code(256, 0x90);
    const auto put = [&](std::size_t at, std::initializer_list<int> bytes) {
        for (const int byte : bytes) {
            code[at++] = static_cast<std::uint8_t>(byte);
        }
    };
    put(20, {0xE8, 1, 2, 3, 4});       // call rel32, returns to 25
    put(40, {0xFF, 0xD0});             // call rax, returns to 42
    put(60, {0xFF, 0x50, 0x18});       // call [rax+0x18], returns to 63
    put(80, {0xFF, 0x15, 9, 0, 0, 0}); // call [rip+9], returns to 86
    put(100, {0xFF, 0xC0});            // inc eax, returns nowhere

    const std::vector<std::uint64_t> stack{0,         base + 42,  0x1234,    base + 102,
                                           base + 25, base + 24,  base + 3,  base + 63,
                                           ~0ULL,     base + 256, base + 86, base + 42};
    const auto found = FindCallers<4>(stack, base, code);
    check(found == std::array<std::uint32_t, 4>{42, 25, 63, 86}, "finds the calls in order");
    const auto more = FindCallers<8>(stack, base, code);
    check(more == std::array<std::uint32_t, 8>{42, 25, 63, 86, 42, 0, 0, 0}, "unused places are 0");
    check(FindCallers<2>({}, base, code) == std::array<std::uint32_t, 2>{}, "no stack, no callers");
    return failures;
}

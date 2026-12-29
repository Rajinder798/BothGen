// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <array>
#include <cstdint>
#include <string_view>

#include <vulkan/vulkan_core.h>

namespace framegen {

/// The small sign with the number of frames shown. The engine's own counter only knows the game's.
struct Counter {
    static constexpr std::uint32_t Letters = 13; ///< "120 FPS SHOWN"
    static constexpr std::uint32_t Columns = Letters * 6 + 5;
    static constexpr std::uint32_t Rows = 7 + 6;

    /// How large one dot is, so that the sign takes about the same part of any window.
    static constexpr std::uint32_t Scale(VkExtent2D window) {
        return window.height / 480 + 1;
    }

    static constexpr VkExtent2D Size(VkExtent2D window) {
        return {Columns * Scale(window), Rows * Scale(window)};
    }

    static constexpr bool Fits(VkExtent2D window) {
        const VkExtent2D size = Size(window);
        return size.width * 3 <= window.width && size.height * 3 <= window.height;
    }

    /// Writes white letters on black. All supported formats have four bytes, with alpha on top.
    static void Draw(std::uint32_t* pixels, std::string_view text, VkExtent2D window) {
        const VkExtent2D size = Size(window);
        const std::uint32_t scale = Scale(window);
        for (std::uint32_t y = 0; y < size.height; ++y) {
            for (std::uint32_t x = 0; x < size.width; ++x) {
                const bool lit = IsLit(text, static_cast<int>(x / scale) - 3,
                                       static_cast<int>(y / scale) - 3);
                pixels[y * size.width + x] = lit ? 0xFFFFFFFF : 0xFF000000;
            }
        }
    }

private:
    static constexpr std::string_view Known = "0123456789FPSHOWN";
    // Seven rows of five dots each, the leftmost dot in the highest bit.
    static constexpr std::array<std::array<std::uint8_t, 7>, Known.size()> Shapes{{
        {14, 17, 19, 21, 25, 17, 14}, {4, 12, 4, 4, 4, 4, 14},     {14, 17, 1, 2, 4, 8, 31},
        {31, 2, 4, 2, 1, 17, 14},     {2, 6, 10, 18, 31, 2, 2},    {31, 16, 30, 1, 1, 17, 14},
        {6, 8, 16, 30, 17, 17, 14},   {31, 1, 2, 4, 8, 8, 8},      {14, 17, 17, 14, 17, 17, 14},
        {14, 17, 17, 15, 1, 2, 12},   {31, 16, 16, 30, 16, 16, 16}, {30, 17, 17, 30, 16, 16, 16},
        {15, 16, 16, 14, 1, 1, 30},   {17, 17, 17, 31, 17, 17, 17}, {14, 17, 17, 17, 17, 17, 14},
        {17, 17, 17, 21, 21, 21, 10}, {17, 17, 25, 21, 19, 17, 17},
    }};

    static bool IsLit(std::string_view text, int x, int y) {
        if (x < 0 || y < 0 || y >= 7 || x % 6 == 5 || x / 6 >= static_cast<int>(text.size())) {
            return false;
        }
        const std::size_t shape = Known.find(text[static_cast<std::size_t>(x / 6)]);
        if (shape == Known.npos) {
            return false;
        }
        return (Shapes[shape][static_cast<std::size_t>(y)] >> (4 - x % 6) & 1) != 0;
    }
};

} // namespace framegen

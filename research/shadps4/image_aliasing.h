// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-FileCopyrightText: 2026 cuesta4 (alias copy rule)
// SPDX-FileCopyrightText: 2026 Rajinder Singh (update planning)
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>

// PS4 Runtime research, 27 December 2026. Several images can describe the same guest
// memory. On the console a write through one is visible through all; here each has its
// own storage. These rules decide which contents to copy, and how much of them.
//
// GetAliasCopyExtent is adapted from cuesta4's shadPS4 fork (branch eltutz, commit
// 189ca3b690d9c89453e6622980ee3db170c231a7, video_core/texture_cache/aliasing.cpp).
namespace VideoCore::Aliasing {

/// The part of dst that src describes with the same memory layout, if any.
template <class Info>
constexpr auto GetAliasCopyExtent(const Info& src, const Info& dst, bool formats_compatible)
    -> std::optional<decltype(dst.size)> {
    const bool same_layout =
        src.guest_address == dst.guest_address && src.num_bits == dst.num_bits &&
        src.num_samples == dst.num_samples && !src.props.is_depth && !dst.props.is_depth &&
        src.props.is_block == dst.props.is_block && src.props.is_pow2 == dst.props.is_pow2 &&
        src.type == dst.type && src.pitch == dst.pitch && src.tile_mode == dst.tile_mode &&
        src.array_mode == dst.array_mode && src.bank_swizzle == dst.bank_swizzle &&
        src.alt_tile == dst.alt_tile && src.resources.levels == 1 && dst.resources.levels == 1;
    if (!same_layout) {
        return std::nullopt;
    }
    if (src.pixel_format == dst.pixel_format && src.resources.layers >= dst.resources.layers &&
        src.size.width >= dst.size.width && src.size.height >= dst.size.height &&
        src.size.depth >= dst.size.depth) {
        return dst.size;
    }
    if (!formats_compatible || src.props.is_block || src.resources.layers != 1 ||
        dst.resources.layers != 1 || src.size.depth != 1 || dst.size.depth != 1 ||
        src.size.width != dst.size.width) {
        return std::nullopt;
    }
    auto extent = src.size;
    extent.height = std::min(src.size.height, dst.size.height);
    return extent;
}

/// Sorts newer contents oldest first and returns the index of the first copy needed:
/// everything before the newest copy that replaces the whole image is redundant.
/// Source needs `std::uint64_t generation` and `bool covers_all`.
template <class Source>
std::size_t PlanAliasCopies(std::span<Source> sources) {
    std::ranges::sort(sources, {}, &Source::generation);
    for (std::size_t i = sources.size(); i-- > 0;) {
        if (sources[i].covers_all) {
            return i;
        }
    }
    return 0;
}

} // namespace VideoCore::Aliasing

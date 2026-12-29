// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <cstdint>

namespace VideoCore {

/// Tells an image that is recomputed frame after frame from one that is made once.
/// A result that is replaced every few frames may reach guest memory a frame late. Something made
/// once, such as an unpacked texture, is usually read right away and has to be there at once.
class ReadbackHistory {
public:
    static constexpr std::uint64_t MaxGap = 4;     ///< Frames; games cycle through a few copies.
    static constexpr std::uint32_t MinRepeats = 8; ///< Different frames before it counts.
    static constexpr std::uint64_t MaxBytes = 512 * 1024;

    /// Call for every readback with a frame number that starts above zero and never decreases.
    /// Returns whether the result may arrive late.
    bool Add(std::uint64_t frame, std::uint64_t bytes, bool may_hold_packed_texture) {
        if (frame != last_frame) {
            repeats = last_frame != 0 && frame - last_frame <= MaxGap ? repeats + 1 : 0;
            last_frame = frame;
        }
        return repeats >= MinRepeats && bytes <= MaxBytes && !may_hold_packed_texture;
    }

private:
    std::uint64_t last_frame{};
    std::uint32_t repeats{};
};

} // namespace VideoCore

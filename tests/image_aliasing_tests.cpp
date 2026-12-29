// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "image_aliasing.h"
#include <array>
#include <cstdlib>
#include <iostream>

namespace A = VideoCore::Aliasing;

struct Extent {
    std::uint32_t width, height, depth;
    bool operator==(const Extent&) const = default;
};
// The fields of the engine's ImageInfo that the rule reads.
struct Info {
    std::uint64_t guest_address = 0x1000;
    std::uint32_t num_bits = 32, num_samples = 1;
    struct { bool is_depth, is_block, is_pow2; } props{};
    int type = 1, tile_mode = 13, array_mode = 4, bank_swizzle = 0, alt_tile = 0;
    std::uint32_t pitch = 128;
    struct { std::uint32_t levels = 1, layers = 1; } resources;
    int pixel_format = 1;
    Extent size{64, 64, 1};
};
struct Source {
    std::uint64_t generation;
    bool covers_all;
};

int checks = 0;
void Check(bool value) {
    ++checks;
    if (!value) {
        std::cerr << "Failed check " << checks << '\n';
        std::exit(1);
    }
}

template <class Change>
void Rejects(Change change) {
    Info other;
    change(other);
    Check(!A::GetAliasCopyExtent(other, Info{}, true));
    Check(!A::GetAliasCopyExtent(Info{}, other, true));
}

int main() {
    const Info base;
    Check(A::GetAliasCopyExtent(base, base, true) == base.size);

    // A larger source fills the whole destination; the reverse needs an equal width.
    Info tall = base;
    tall.size.height = 100;
    Check(A::GetAliasCopyExtent(tall, base, true) == base.size);
    Check(A::GetAliasCopyExtent(base, tall, true) == base.size);
    Info wide = base;
    wide.size.width = 100;
    Check(A::GetAliasCopyExtent(wide, base, true) == base.size);
    Check(!A::GetAliasCopyExtent(base, wide, true));

    // A different format is copied only when Vulkan can copy between the two.
    Info typed = base;
    typed.pixel_format = 2;
    Check(A::GetAliasCopyExtent(typed, base, true) == base.size);
    Check(!A::GetAliasCopyExtent(typed, base, false));

    // Any difference in memory layout means the bytes do not line up.
    Rejects([](Info& i) { i.guest_address += 0x100; });
    Rejects([](Info& i) { i.num_bits = 64; });
    Rejects([](Info& i) { i.num_samples = 4; });
    Rejects([](Info& i) { i.props.is_depth = true; });
    Rejects([](Info& i) { i.props.is_block = true; });
    Rejects([](Info& i) { i.props.is_pow2 = true; });
    Rejects([](Info& i) { i.type = 2; });
    Rejects([](Info& i) { i.pitch = 256; });
    Rejects([](Info& i) { i.tile_mode = 8; });
    Rejects([](Info& i) { i.array_mode = 2; });
    Rejects([](Info& i) { i.bank_swizzle = 1; });
    Rejects([](Info& i) { i.alt_tile = 1; });
    Rejects([](Info& i) { i.resources.levels = 2; });

    // Newer contents are applied in order; work hidden by a full copy is skipped.
    std::array partial{Source{7, false}, Source{3, false}, Source{5, false}};
    Check(A::PlanAliasCopies(std::span<Source>{partial}) == 0);
    Check(partial[0].generation == 3 && partial[1].generation == 5 && partial[2].generation == 7);
    std::array covered{Source{9, false}, Source{2, true}, Source{6, true}, Source{4, false}};
    const auto first = A::PlanAliasCopies(std::span<Source>{covered});
    Check(first == 2 && covered[first].generation == 6 && covered[3].generation == 9);
    Check(A::PlanAliasCopies(std::span<Source>{}) == 0);

    std::cout << checks << " image aliasing checks passed\n";
}

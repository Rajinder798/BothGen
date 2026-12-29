// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <algorithm>
#include <cstdint>
#include <iterator>
#include <map>

#ifdef _WIN32
#include <windows.h>
#endif

namespace Core {

class CommittedRanges {
public:
    template <class Commit>
    bool Add(std::uint64_t begin, std::uint64_t end, Commit&& commit) {
        auto next = ranges.upper_bound(begin);
        if (next != ranges.begin() && std::prev(next)->second >= begin) {
            --next;
        }
        std::uint64_t joined_begin = begin;
        std::uint64_t at = begin;
        while (at < end) {
            if (next != ranges.end() && next->first <= at) {
                joined_begin = std::min(joined_begin, next->first);
                at = std::max(at, next->second);
                next = ranges.erase(next);
                continue;
            }
            const std::uint64_t part_end = next == ranges.end() ? end : std::min(end, next->first);
            if (!commit(at, part_end)) {
                if (joined_begin < at) {
                    ranges[joined_begin] = at;
                }
                return false;
            }
            total += part_end - at;
            at = part_end;
        }
        if (next != ranges.end() && next->first == at) {
            at = next->second;
            ranges.erase(next);
        }
        if (joined_begin < at) {
            ranges[joined_begin] = at;
        }
        return true;
    }

    [[nodiscard]] std::uint64_t Total() const {
        return total;
    }

    [[nodiscard]] std::size_t Count() const {
        return ranges.size();
    }

private:
    std::map<std::uint64_t, std::uint64_t> ranges;
    std::uint64_t total{};
};

#ifdef _WIN32
class BackingMemory {
public:
    bool Create(HANDLE process_, std::uint64_t size_) {
        process = process_;
        size = size_;
        is_growing = Open(SEC_RESERVE) && CanGrow();
        if (!is_growing) {
            Close();
            return Open(SEC_COMMIT);
        }
        return true;
    }

    bool Use(std::uint64_t offset, std::uint64_t length) {
        if (!is_growing) {
            return true;
        }
        constexpr std::uint64_t Page = 0x1000;
        const std::uint64_t end = std::min(offset + length + Page - 1, size) / Page * Page;
        return used.Add(offset / Page * Page, end, [this](std::uint64_t from, std::uint64_t to) {
            return VirtualAlloc(base + from, to - from, MEM_COMMIT, PAGE_EXECUTE_READWRITE) !=
                   nullptr;
        });
    }

    void Close() {
        if (base) {
            UnmapViewOfFile2(process, base, MEM_PRESERVE_PLACEHOLDER);
            VirtualFreeEx(process, base, 0, MEM_RELEASE);
            base = nullptr;
        }
        if (section) {
            CloseHandle(section);
            section = nullptr;
        }
    }

    [[nodiscard]] HANDLE Section() const {
        return section;
    }

    [[nodiscard]] std::uint8_t* Base() const {
        return base;
    }

    [[nodiscard]] bool IsGrowing() const {
        return is_growing;
    }

    [[nodiscard]] std::uint64_t Used() const {
        return is_growing ? used.Total() : size;
    }

private:
    bool Open(ULONG kind) {
        section = CreateFileMapping2(INVALID_HANDLE_VALUE, nullptr, FILE_MAP_ALL_ACCESS,
                                     PAGE_EXECUTE_READWRITE, kind, size, nullptr, nullptr, 0);
        if (!section) {
            return false;
        }
        auto* const place = static_cast<std::uint8_t*>(
            VirtualAlloc2(process, nullptr, size, MEM_RESERVE | MEM_RESERVE_PLACEHOLDER,
                          PAGE_NOACCESS, nullptr, 0));
        if (!place) {
            return false;
        }
        if (!MapViewOfFile3(section, process, place, 0, size, MEM_REPLACE_PLACEHOLDER,
                            PAGE_EXECUTE_READWRITE, nullptr, 0)) {
            const DWORD error = GetLastError();
            VirtualFreeEx(process, place, 0, MEM_RELEASE);
            SetLastError(error);
            return false;
        }
        base = place;
        return true;
    }

    bool CanGrow() {
        constexpr std::uint64_t Part = 0x10000;
        if (!VirtualAlloc(base, Part, MEM_COMMIT, PAGE_EXECUTE_READWRITE)) {
            return false;
        }
        void* const view =
            MapViewOfFile3(section, process, nullptr, 0, Part, 0, PAGE_READWRITE, nullptr, 0);
        MEMORY_BASIC_INFORMATION info{};
        // Reading an uncommitted page would raise an access violation.
        const bool is_there = view && VirtualQuery(view, &info, sizeof(info)) != 0 &&
                              info.State == MEM_COMMIT && info.RegionSize >= Part;
        bool is_shared = false;
        if (is_there) {
            auto* const value = static_cast<volatile std::uint32_t*>(view);
            *value = 0x50533452;
            is_shared = *reinterpret_cast<volatile std::uint32_t*>(base) == 0x50533452;
            *value = 0;
        }
        if (view) {
            UnmapViewOfFile2(process, view, 0);
        }
        return is_shared && used.Add(0, Part, [](std::uint64_t, std::uint64_t) { return true; });
    }

    HANDLE process{};
    HANDLE section{};
    std::uint8_t* base{};
    std::uint64_t size{};
    bool is_growing{};
    CommittedRanges used;
};
#endif

} // namespace Core

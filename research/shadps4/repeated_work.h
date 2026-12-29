// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <array>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <mutex>
#include <stop_token>
#include <thread>
#include <utility>
#include <vector>

namespace VideoCore {

/// Remembers answers that stay right until the epoch changes. A game asks the same few hundred
/// questions thousands of times in every frame. Each key has one place, so a new answer simply
/// takes over an old one. The idea of an exact-match table in front of the image search is from
/// cuesta4's shadPS4 fork (branch eltutz, TextureCache::FindImage).
template <std::size_t Words, class Value, std::size_t Size>
class AnswerTable {
    static_assert((Size & (Size - 1)) == 0);

public:
    using Key = std::array<std::uint64_t, Words>;

    [[nodiscard]] const Value* Find(const Key& key, std::uint64_t epoch = 1) const {
        const Entry& entry = entries[Place(key)];
        return entry.epoch == epoch && entry.key == key ? &entry.value : nullptr;
    }

    /// The epoch must not be 0, which marks an empty place.
    void Store(const Key& key, const Value& value, std::uint64_t epoch = 1) {
        entries[Place(key)] = Entry{key, epoch, value};
    }

private:
    struct Entry {
        Key key{};
        std::uint64_t epoch{};
        Value value{};
    };

    static std::size_t Place(const Key& key) {
        std::uint64_t hash = 0;
        for (const std::uint64_t word : key) {
            hash = (hash ^ word) * 0x9E3779B97F4A7C15ULL;
            hash ^= hash >> 32;
        }
        return static_cast<std::size_t>(hash) & (Size - 1);
    }

    std::vector<Entry> entries = std::vector<Entry>(Size);
};

/// Destroys objects on a thread of its own. Giving the memory of a texture back to Windows takes
/// long enough to make a frame late.
template <class T>
class BackgroundDisposer {
public:
    BackgroundDisposer() : worker{[this](std::stop_token stop) { Run(stop); }} {}

    /// Everything handed over is gone when this returns.
    ~BackgroundDisposer() {
        worker.request_stop();
        worker.join();
    }

    /// Falls back to the caller's thread when the worker is far behind, so that memory that was
    /// given up cannot pile up.
    void Dispose(T&& object, std::uint64_t bytes) {
        {
            std::scoped_lock lk{mutex};
            if (waiting_bytes + bytes <= MaxWaitingBytes) {
                waiting.push_back({std::move(object), bytes});
                waiting_bytes += bytes;
                wake.notify_one();
                return;
            }
        }
        const T here{std::move(object)};
    }

    static constexpr std::uint64_t MaxWaitingBytes = 128ULL << 20;

private:
    struct Item {
        T object;
        std::uint64_t bytes;
    };

    void Run(std::stop_token stop) {
        std::unique_lock lk{mutex};
        while (true) {
            wake.wait(lk, stop, [this] { return !waiting.empty(); });
            if (waiting.empty()) {
                return;
            }
            std::vector<Item> items = std::exchange(waiting, {});
            lk.unlock();
            for (Item& item : items) {
                {
                    const T gone{std::move(item.object)};
                }
                std::scoped_lock done{mutex};
                waiting_bytes -= item.bytes;
            }
            lk.lock();
        }
    }

    std::mutex mutex;
    std::condition_variable_any wake;
    std::vector<Item> waiting;
    std::uint64_t waiting_bytes{};
    std::jthread worker;
};

} // namespace VideoCore

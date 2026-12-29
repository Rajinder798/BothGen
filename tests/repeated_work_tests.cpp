// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <random>
#include <thread>
#include <unordered_map>
#include <utility>

#include "repeated_work.h"

namespace {

void Check(bool ok, const char* what) {
    if (!ok) {
        std::fprintf(stderr, "FAILED: %s\n", what);
        std::exit(1);
    }
}

void AnswersAreExact() {
    using Table = VideoCore::AnswerTable<2, int, 64>;
    Table table;
    Check(!table.Find({0, 0}), "an empty table knows nothing, not even a key of zeros");
    table.Store({0, 0}, 7);
    Check(table.Find({0, 0}) && *table.Find({0, 0}) == 7, "a stored answer is found");
    Check(!table.Find({0, 0}, 2), "an answer from another epoch is not used");

    // Far more keys than places: a wrong answer must never come back.
    std::mt19937_64 random{1};
    std::unordered_map<std::uint64_t, int> truth;
    std::uint64_t epoch = 1;
    int hits = 0;
    for (int i = 0; i < 200000; ++i) {
        if (random() % 5000 == 0) {
            ++epoch;
            truth.clear();
        }
        const std::uint64_t name = random() % 300;
        const Table::Key key{name, name << 32};
        if (const int* found = table.Find(key, epoch)) {
            ++hits;
            Check(truth.contains(name) && truth[name] == *found, "a found answer is the last one");
        } else {
            truth[name] = i;
            table.Store(key, i, epoch);
        }
    }
    Check(hits > 1000, "answers are found again");
}

struct Texture {
    std::atomic<int>* gone{};
    std::thread::id* where{};
    Texture(std::atomic<int>* gone_, std::thread::id* where_) : gone{gone_}, where{where_} {}
    Texture(Texture&& other) : gone{std::exchange(other.gone, nullptr)}, where{other.where} {}
    Texture(const Texture&) = delete;
    ~Texture() {
        if (gone) {
            *where = std::this_thread::get_id();
            ++*gone;
        }
    }
};

void TexturesGoOnceAndElsewhere() {
    std::atomic<int> gone{};
    std::thread::id where{};
    {
        VideoCore::BackgroundDisposer<Texture> disposer;
        for (int i = 0; i < 1000; ++i) {
            disposer.Dispose(Texture{&gone, &where}, 1000);
        }
    }
    Check(gone == 1000, "every texture is gone, once, when the disposer is");
    Check(where != std::this_thread::get_id(), "another thread did it");
}

void TooMuchWaitingIsDoneAtOnce() {
    std::atomic<int> gone{};
    std::thread::id where{};
    VideoCore::BackgroundDisposer<Texture> disposer;
    disposer.Dispose(Texture{&gone, &where}, disposer.MaxWaitingBytes + 1);
    Check(gone == 1 && where == std::this_thread::get_id(), "a huge texture does not queue");
}

} // namespace

int main() {
    AnswersAreExact();
    TexturesGoOnceAndElsewhere();
    TooMuchWaitingIsDoneAtOnce();
    std::puts("ok");
}

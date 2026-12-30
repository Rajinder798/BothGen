# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Finds which part of a game's own code its busiest threads run, for frames the graphics card does not limit.

For development: on when the game's folder in build/play has a file named record-code.txt. About forty times a
second each of the busiest threads of the engine stops for a few microseconds and its place in the code is read.
Only places are kept, never the game's code or data. Windows only.
"""

import collections
import contextlib
import ctypes
import os
import struct
import sys
import threading
import time

SWITCH, SAMPLES = "record-code.txt", "ps5-code-samples.txt"
GAME_CODE = range(0x900000000, 0x910000000)  # Where the PS5 engine puts the game's program
THREADS, PERIOD, WINDOW = 5, 0.02, 10.0
STACK = 1024  # Bytes of the stack to look for the callers in
CALLERS = 3


def callers(stack, code=GAME_CODE):
    """The first places in the game's code that stand on a thread's stack: mostly the functions that called it."""
    values = struct.unpack(f"<{len(stack) // 8}Q", stack[:len(stack) // 8 * 8])
    return tuple(value for value in values if value in code)[:CALLERS]


def lines(seconds, samples, busy, keep=60):
    """One window as text: each thread's share of a processor core, then its most frequent places."""
    yield f"== {seconds:.0f} s"
    for thread, share in sorted(busy.items(), key=lambda item: -item[1]):
        places = samples.get(thread)
        if not places:
            continue
        total = sum(places.values())
        yield f"thread {thread} core {share:.2f} samples {total}"
        for (place, path), count in places.most_common(keep):
            yield f"  {count} {place:x} < " + " ".join(f"{value:x}" for value in path)


class Process:
    """The few calls to Windows this needs. PyDLL keeps Python's other threads out while a thread is stopped."""

    def __init__(self, pid):
        self.kernel = ctypes.PyDLL("kernel32", use_last_error=True)
        for name in ("OpenProcess", "OpenThread", "CreateToolhelp32Snapshot"):
            getattr(self.kernel, name).restype = ctypes.c_void_p
        self.pid, self.threads, self.times = pid, {}, {}
        self.handle = self.kernel.OpenProcess(0x0410, False, pid)  # Query it and read its memory
        if not self.handle:
            raise OSError("the engine cannot be opened")
        room = ctypes.create_string_buffer(1232 + 16)
        self.room, self.offset = room, -ctypes.addressof(room) % 16
        self.stack, self.read = ctypes.create_string_buffer(STACK), ctypes.c_size_t()

    def close(self):
        for handle in (*self.threads.values(), self.handle):
            self.kernel.CloseHandle(ctypes.c_void_p(handle))

    def busiest(self, seconds):
        """The threads that used the most processor time since the last call, with their share of a core."""
        present = {number for number, owner in each_thread(self.kernel) if owner == self.pid}
        for number in set(self.threads) - present:
            self.kernel.CloseHandle(ctypes.c_void_p(self.threads.pop(number)))
            self.times.pop(number, None)
        used = {}
        for number in present:
            if number not in self.threads:
                handle = self.kernel.OpenThread(0x004A, False, number)  # Stop it, read its place and its times
                if not handle:
                    continue
                self.threads[number] = handle
            times = (ctypes.c_uint64 * 4)()
            if self.kernel.GetThreadTimes(ctypes.c_void_p(self.threads[number]), *(ctypes.byref(times, i * 8) for i in range(4))):
                total = times[2] + times[3]
                used[number] = (total - self.times.get(number, total)) / 1e7 / max(seconds, 1e-3)
                self.times[number] = total
        return dict(sorted(used.items(), key=lambda item: -item[1])[:THREADS])

    def place(self, number):
        """Where a thread is now and who called it, or None."""
        handle = ctypes.c_void_p(self.threads[number])
        context = ctypes.addressof(self.room) + self.offset
        ctypes.c_uint32.from_address(context + 0x30).value = 0x100001  # Only the place and the stack's
        if self.kernel.SuspendThread(handle) == -1:
            return None
        try:
            if not self.kernel.GetThreadContext(handle, ctypes.c_void_p(context)):
                return None
            stack = ctypes.c_uint64.from_address(context + 0x98).value
            found = self.kernel.ReadProcessMemory(ctypes.c_void_p(self.handle), ctypes.c_void_p(stack), self.stack,
                                                  ctypes.c_size_t(STACK), ctypes.byref(self.read))
        finally:
            self.kernel.ResumeThread(handle)
        return ctypes.c_uint64.from_address(context + 0xF8).value, callers(self.stack.raw) if found else ()


def entries(kernel, flag, size, first, following):
    snapshot = ctypes.c_void_p(kernel.CreateToolhelp32Snapshot(flag, 0))
    entry = ctypes.create_string_buffer(size)
    struct.pack_into("<I", entry, 0, size)
    try:
        more = getattr(kernel, first)(snapshot, entry)
        while more:
            yield entry
            more = getattr(kernel, following)(snapshot, entry)
    finally:
        kernel.CloseHandle(snapshot)


def each_thread(kernel):
    for entry in entries(kernel, 4, 28, "Thread32First", "Thread32Next"):
        yield struct.unpack_from("<II", entry, 8)


def child_process(kernel, name):
    """The number of the program with this name that this one started, or None."""
    for entry in entries(kernel, 2, 304, "Process32First", "Process32Next"):
        if struct.unpack_from("<I", entry, 32)[0] == os.getpid() and entry.raw[44:].split(b"\0")[0].lower() == name:
            return struct.unpack_from("<I", entry, 8)[0]
    return None


def watch(process, output, stop):
    began = last = time.monotonic()
    process.busiest(1)
    if stop.wait(1):
        return
    busy, samples, listed = process.busiest(1), collections.defaultdict(collections.Counter), time.monotonic()
    shares = collections.Counter(busy)
    rounds = 1
    while not stop.wait(PERIOD):
        now = time.monotonic()
        if now - listed >= 1:
            busy, listed, rounds = process.busiest(now - listed), now, rounds + 1
            shares.update(busy)
        for number in busy:
            place = process.place(number) if number in process.threads else None
            if place:
                samples[number][place] += 1
        if now - last >= WINDOW:
            text = lines(now - began, samples, {thread: share / max(rounds, 1) for thread, share in shares.items()})
            output.write("\n".join(text) + "\n")
            output.flush()
            samples.clear()
            shares.clear()
            last, rounds = now, 0


@contextlib.contextmanager
def record_code(work, engine, wanted=None):
    """Records while the engine runs, if this is switched on. The game matters more than the figures."""
    path = work / SAMPLES
    path.unlink(missing_ok=True)
    if sys.platform != "win32" or not ((work / SWITCH).is_file() if wanted is None else wanted):
        yield
        return
    stop = threading.Event()

    def run():
        with path.open("w", encoding="utf-8") as output:
            try:
                kernel, pid = ctypes.PyDLL("kernel32"), None
                kernel.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
                while pid is None:
                    if stop.wait(0.5):
                        output.write(f"{engine.name} was not found\n")
                        return
                    pid = child_process(kernel, engine.name.lower().encode())
                process = Process(pid)
                try:
                    watch(process, output, stop)
                finally:
                    process.close()
            except Exception as error:
                output.write(f"stopped: {type(error).__name__}: {error}\n")

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()

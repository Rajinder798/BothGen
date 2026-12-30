# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""The recorder for a game's busiest code. No engine or game is executed."""
import collections
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import code_samples


class CodeSamplesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def test_callers_are_the_first_places_in_the_games_code(self):
        stack = struct.pack("<6Q", 5, 0x900001000, 0x7FF812340000, 0x90000A010, 0x900002000, 0x900003000)
        self.assertEqual(code_samples.callers(stack), (0x900001000, 0x90000A010, 0x900002000))
        self.assertEqual(code_samples.callers(b""), ())

    def test_a_window_lists_the_busiest_thread_first(self):
        places = {1: collections.Counter({(0x900000010, (0x900000020,)): 2}),
                  2: collections.Counter({(0x900000030, ()): 1, (0x900000040, ()): 3})}
        self.assertEqual(list(code_samples.lines(10, places, {1: 0.25, 2: 0.9, 3: 1.0})),
                         ["== 10 s", "thread 2 core 0.90 samples 4", "  3 900000040 < ", "  1 900000030 < ",
                          "thread 1 core 0.25 samples 2", "  2 900000010 < 900000020"])

    def test_nothing_is_recorded_unless_it_is_switched_on(self):
        old = self.work / code_samples.SAMPLES
        old.write_text("an earlier run")
        with mock.patch.object(code_samples.threading, "Thread") as thread:
            with code_samples.record_code(self.work, Path("engine.exe")):
                pass
        thread.assert_not_called()
        self.assertFalse(old.exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_it_finds_the_busy_thread_of_a_program_that_keeps_running(self):
        python = Path(getattr(sys, "_base_executable", None) or sys.executable).resolve()
        with mock.patch.object(code_samples, "WINDOW", 1.5), code_samples.record_code(self.work, python, wanted=True):
            process = subprocess.Popen([python, "-c", "import time\nend = time.time() + 7\nn = 0\n"
                                        "while time.time() < end: n += 1\nprint(n > 1000)"], stdout=subprocess.PIPE)
            output, _ = process.communicate(timeout=60)
        self.assertEqual((process.returncode, output.strip()), (0, b"True"))
        text = (self.work / code_samples.SAMPLES).read_text()
        shares = [float(line.split()[3]) for line in text.splitlines() if line.startswith("thread")]
        self.assertGreater(max(shares, default=0), 0.3, text[:2000])
        self.assertIn(" samples ", text)


if __name__ == "__main__":
    unittest.main()

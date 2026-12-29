# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""PS5 engine build contract. Nothing is fetched or built."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_ps5_engine as builder
import play_game


class Ps5EngineTests(unittest.TestCase):
    def test_sources_are_pinned_and_apart_from_the_ps4_engine(self):
        contract = builder.load_contract()
        self.assertEqual(contract["cmake_options"]["KYTY_BUILD_LAUNCHER"], "OFF")
        self.assertEqual(play_game.PS5_ENGINE.parent, builder.BINARY)
        self.assertNotIn(play_game.PS5_ENGINE, play_game.ENGINES)
        folders = {builder.SOURCE, builder.BINARY, builder.GLSLANG_SOURCE, builder.GLSLANG_BINARY, builder.EVIDENCE}
        self.assertEqual(len(folders), 5)
        self.assertTrue(all("shadps4" not in str(folder) and "aliasing" not in str(folder) for folder in folders))
        with mock.patch.object(builder.json, "loads", return_value={**contract, "revision": "main"}), \
                self.assertRaisesRegex(ValueError, "pinned"):
            builder.load_contract()

    def test_fetch_resumes_and_refuses_changed_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            origin, source = Path(temporary) / "origin", Path(temporary) / "source"
            git = ["git", "-C", str(origin), "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(["git", "init", "--quiet", str(origin)], check=True)
            (origin / "a.txt").write_text("a\n")
            subprocess.run([*git, "add", "a.txt"], check=True)
            subprocess.run([*git, "commit", "--quiet", "-m", "a"], check=True)
            revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            item = dict(repository=origin.as_uri(), revision=revision)
            builder.fetch(source, item)
            builder.fetch(source, item)
            (source / "a.txt").write_text("changed\n")
            with self.assertRaisesRegex(RuntimeError, "local changes"):
                builder.fetch(source, item)


if __name__ == "__main__":
    unittest.main()

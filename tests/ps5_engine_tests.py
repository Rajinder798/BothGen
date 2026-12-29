# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""PS5 engine build contract. Nothing is fetched or built."""
from pathlib import Path
import subprocess
import sys
import tarfile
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
        folders = {builder.SOURCE, builder.BINARY, builder.BUILD, builder.GLSLANG_SOURCE, builder.GLSLANG_BINARY,
                   builder.EVIDENCE}
        self.assertEqual(len(folders), 6)
        self.assertTrue(all("shadps4" not in str(folder) and "aliasing" not in str(folder) for folder in folders))
        with mock.patch.object(builder.json, "loads", return_value={**contract, "revision": "main"}), \
                self.assertRaisesRegex(ValueError, "pinned"):
            builder.load_contract()

    def test_the_engines_settings_go_next_to_it_and_old_ones_go(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary) / "source", Path(temporary) / "output"
            (source / "tools").mkdir(parents=True)
            output.mkdir()
            (output / "u59-preset.PPSA00000.json").write_text("{}")
            (output / "build.ninja").write_text("")
            with mock.patch.object(builder, "SOURCE", source):
                with self.assertRaisesRegex(RuntimeError, "settings are missing"):
                    builder.copy_presets("tools/u59-preset*.json", output)
                (source / "tools/u59-preset.json").write_text("{}")
                (source / "tools/u59-preset.PPSA11111.json").write_text("{}")
                builder.copy_presets(builder.load_contract()["presets"], output)
            self.assertEqual({path.name for path in output.iterdir()},
                             {"build.ninja", "u59-preset.json", "u59-preset.PPSA11111.json"})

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

    def test_only_the_needed_parts_of_the_compiler_are_kept(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            packed = root / "packed.tar.xz"
            with tarfile.open(packed, "w:xz") as archive:
                for name in ("top/bin/clang-cl.exe", "top/bin/clang.exe", "top/bin/lld-link.exe", "top/lib/clang/22/include/a.h",
                             "top/lib/clang/22/lib/windows/clang_rt.builtins-x86_64.lib", "top/lib/LLVMCore.lib"):
                    (root / "file").write_text(name)
                    archive.add(root / "file", name)
            item = dict(name="LLVM", url=packed.as_uri(), sha256=builder.baseline.digest(packed))
            with mock.patch.object(builder, "LLVM", root / "tools/llvm-1.2.3"):
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    builder.prepare_compiler({**item, "sha256": "0" * 64})
                builder.prepare_compiler(item)
                builder.prepare_compiler({**item, "url": "https://example.invalid/"})  # It is there already.
                files = {path.relative_to(builder.LLVM).as_posix() for path in builder.LLVM.rglob("*") if path.is_file()}
            self.assertEqual(files, {"bin/clang-cl.exe", "bin/lld-link.exe", "lib/clang/22/include/a.h",
                                     "lib/clang/22/lib/windows/clang_rt.builtins-x86_64.lib"})
            self.assertEqual([path.name for path in (root / "tools").iterdir() if path.name != "llvm-1.2.3.tar.xz.part"],
                             ["llvm-1.2.3"])

    def test_the_engine_in_use_stays_until_the_new_one_is_ready(self):
        with tempfile.TemporaryDirectory() as temporary:
            build, output = Path(temporary) / "build", Path(temporary) / "output"
            for folder, text in ((build, "new"), (output, "old")):
                folder.mkdir()
                (folder / "kyty_emulator.exe").write_text(text)
            (build / "assets/sounds").mkdir(parents=True)
            (build / "assets/sounds/a.wav").write_text("a")
            with mock.patch.object(builder, "BUILD", build), mock.patch.object(builder, "BINARY", output):
                builder.install()
            self.assertEqual({path.relative_to(output).as_posix(): path.read_text() for path in output.rglob("*") if path.is_file()},
                             {"kyty_emulator.exe": "new", "kyty_emulator.previous.exe": "old", "assets/sounds/a.wav": "a"})

    def test_patches_are_applied_once_and_nothing_else_is_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, patch = Path(temporary) / "source", Path(temporary) / "one.patch"

            def git(*arguments):
                return subprocess.check_output(["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t",
                                                "-c", "core.autocrlf=false", *arguments], text=True).strip()

            subprocess.run(["git", "init", "--quiet", str(source)], check=True)
            (source / "a.txt").write_bytes(b"a\n")
            git("add", "a.txt")
            git("commit", "--quiet", "-m", "a")
            (source / "a.txt").write_bytes(b"b\n")
            patch.write_bytes(git("diff").encode() + b"\n")
            git("add", "a.txt")
            tree = git("write-tree")
            git("reset", "--quiet", "--hard")
            pinned = [dict(path=patch, sha256=builder.baseline.digest(patch), expected_tree=tree)]
            with self.assertRaisesRegex(RuntimeError, "not the pinned patch"):
                builder.apply_patches(source, [{**pinned[0], "sha256": "0" * 64}])
            builder.apply_patches(source, pinned)
            builder.apply_patches(source, pinned)
            self.assertEqual((source / "a.txt").read_bytes(), b"b\n")
            (source / "b.txt").write_text("new")
            with self.assertRaisesRegex(RuntimeError, "local changes"):
                builder.apply_patches(source, pinned)

    def test_the_pinned_patches_are_the_ones_here(self):
        for patch in builder.load_contract()["patches"]:
            self.assertEqual(builder.baseline.digest(ROOT / patch["path"]), patch["sha256"])


if __name__ == "__main__":
    unittest.main()

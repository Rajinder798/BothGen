# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

import ast
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_framegen
import build_installer
import play_game


class InstallerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.engine, self.record = self.root / "engine.exe", self.root / "record.json"
        self.engine.write_bytes(b"MZ engine")
        self.tree = json.loads((ROOT / "config/image-aliasing.json").read_text(encoding="utf-8"))["expected_tree"]
        self.write_record()

    def write_record(self, **changes):
        self.record.write_text(json.dumps(dict(status="aliasing_engine_built", patched_tree=self.tree,
                                               executable_sha256=build_installer.digest(self.engine)) | changes))

    def test_installed_app_keeps_data_apart_from_the_program(self):
        program = self.root / "Programs/ps4-runtime"
        state, games, linked = play_game.installed_places(program, self.root)
        self.assertEqual((state, games, linked), (self.root / "ps4-runtime/play", self.root / "ps4-runtime/games", None))
        self.assertNotIn(program, state.parents)

    def test_a_linked_project_keeps_its_games_and_saves(self):
        (self.root / "ps4-runtime").mkdir()
        project = self.root / "Jeux \u00e9t\u00e9"
        # As NSIS writes it: UTF-16 with a byte order mark.
        (self.root / "ps4-runtime/data-folder.txt").write_text(str(project), encoding="utf-16")
        self.assertEqual(play_game.installed_places(self.root, self.root),
                         (project / "build/play", project / "games", project))

    def test_only_the_current_engine_is_packed(self):
        build_installer.check_engine(self.engine, self.record)
        for changes in (dict(patched_tree="older"), dict(status="failed"), dict(executable_sha256="0" * 64)):
            with self.subTest(changes):
                self.write_record(**changes)
                with self.assertRaises(build_installer.InstallerError):
                    build_installer.check_engine(self.engine, self.record)

    def test_a_changed_download_is_refused(self):
        source = self.root / "source.zip"
        source.write_bytes(b"something else")
        with self.assertRaisesRegex(build_installer.InstallerError, "not the expected file"):
            build_installer.fetch(source.as_uri(), "0" * 64, self.root / "downloads")
        self.assertFalse((self.root / "downloads/source.zip").exists())

    def test_layout(self):
        python = self.root / "python.zip"
        with zipfile.ZipFile(python, "w") as archive:
            for name in ("pythonw.exe", "python314.zip", "python314._pth"):
                archive.writestr(name, b"x")
        stage = self.root / "stage"
        build_installer.assemble(stage, self.engine, self.record, python, "0.1.0", self.frame_generation())
        self.assertEqual((stage / "python/python314._pth").read_text().split(), ["python314.zip", ".", "..\\tools"])
        self.assertEqual((stage / "engine/shadPS4.exe").read_bytes(), b"MZ engine")
        self.assertFalse(json.loads((stage / "installed.json").read_text())["redistribution_approved"])
        self.assertEqual({path.name for path in stage.iterdir()},
                         {"python", "tools", "engine", "framegen", "installed.json", "app.ico", "about.txt", "LICENSE.txt"})

    def frame_generation(self):
        folder = self.root / "framegen"
        folder.mkdir()
        (folder / build_framegen.LIBRARY).write_bytes(b"MZ layer")
        (folder / build_framegen.MANIFEST).write_bytes((build_framegen.SOURCE / build_framegen.MANIFEST).read_bytes())
        (folder / build_framegen.RECORD).write_text(json.dumps(dict(
            sources=build_framegen.source_digest(), library=build_installer.digest(folder / build_framegen.LIBRARY))))
        return folder

    def test_only_the_current_frame_generation_is_packed(self):
        folder = self.frame_generation()
        self.assertEqual(len(build_framegen.check(folder)), 3)
        (folder / build_framegen.LIBRARY).write_bytes(b"MZ another")
        with self.assertRaisesRegex(ValueError, "older than its source"):
            build_framegen.check(folder)
        (folder / build_framegen.LIBRARY).unlink()
        with self.assertRaisesRegex(ValueError, "not built"):
            build_framegen.check(folder)

    def test_the_kept_shader_code_belongs_to_the_shaders(self):
        text = (build_framegen.SOURCE / "shaders.h").read_text(encoding="utf-8")
        self.assertIn(f"// Sources: {build_framegen.shader_digest()}\n", text)

    def test_every_own_module_is_packed(self):
        packed = {Path(name).stem for name in build_installer.PROGRAM if name.endswith(".py")}
        own = {path.stem for path in (ROOT / "tools").glob("*.py")}
        for name in packed:
            for node in ast.walk(ast.parse((ROOT / f"tools/{name}.py").read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    self.assertLessEqual({item.name for item in node.names} & own, packed, name)
                    self.assertNotIn("tkinter", {item.name for item in node.names})  # not in this Python

    def test_setup_deletes_only_the_programs_own_folders(self):
        script = (ROOT / "installer/ps4-runtime.nsi").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'RMDir /r "([^"]+)"', script)),
                         {"$INSTDIR\\python", "$INSTDIR\\tools", "$INSTDIR\\engine", "$INSTDIR\\framegen"})
        self.assertNotIn("MUI_PAGE_DIRECTORY", script)
        self.assertEqual(re.findall(r'Delete "(\$\{DATA\}[^"]*)"', script), ["${DATA}\\data-folder.txt"])


if __name__ == "__main__":
    unittest.main()

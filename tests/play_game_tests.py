# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Game launcher policy tests. No engine or PS4 program is executed."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import play_game
import psf


def self_file(flags=(0x110004, 0x2804), elf=play_game.ELF_MAGIC):
    header = bytearray(32)
    header[:4] = play_game.SELF_MAGIC
    struct.pack_into("<H", header, 24, len(flags))
    return bytes(header) + b"".join(struct.pack("<QQQQ", value, 0, 0, 0) for value in flags) + elf + b"\2" * 60


class PlayGameTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.state = self.root / "state with spaces"
        self.engine = self.root / "shadPS4.exe"
        self.engine.write_bytes(b"engine")

    def game(self, name="CUSA01715", program=None, title_id="CUSA01715"):
        folder = self.root / name
        (folder / "sce_sys").mkdir(parents=True)
        (folder / "eboot.bin").write_bytes(self_file() if program is None else program)
        (folder / "sce_sys/param.sfo").write_bytes(
            psf.write({"TITLE_ID": title_id, "TITLE": "Test\u00ae", "APP_VER": "01.02"}))
        return folder

    def test_reads_title_and_accepts_folder_or_program_path(self):
        folder = self.game()
        info = play_game.inspect_game(folder)
        self.assertEqual((info["title_id"], info["version"], info["update"]), ("CUSA01715", "01.02", None))
        self.assertEqual(play_game.inspect_game(folder / "eboot.bin"), info)
        self.assertEqual(play_game.inspect_game(self.game("plain", b"\x7fELF" + b"\0" * 64))["title_id"], "CUSA01715")

    def test_refuses_encrypted_damaged_and_incomplete_games(self):
        for name, program, message in (("enc", self_file((0x110006,)), "encrypted"),
                                       ("noelf", self_file(elf=b"????"), "encrypted"),
                                       ("empty", b"", "not a PlayStation program"),
                                       ("nosegments", self_file(()), "damaged")):
            with self.subTest(name), self.assertRaisesRegex(play_game.PlayError, message):
                play_game.inspect_game(self.game(name, program))
        with self.assertRaisesRegex(play_game.PlayError, "missing"):
            play_game.inspect_game(self.root)
        with self.assertRaisesRegex(play_game.PlayError, "title ID"):
            play_game.inspect_game(self.game("escape", title_id="../../x"))

    def test_update_folder_is_reported_and_checked(self):
        folder = self.game()
        update = self.root / "CUSA01715-patch"
        update.mkdir()
        (update / "eboot.bin").write_bytes(self_file())
        self.assertEqual(play_game.inspect_game(folder)["update"], str(update))
        (update / "eboot.bin").write_bytes(self_file((2,)))
        with self.assertRaisesRegex(play_game.PlayError, "encrypted"):
            play_game.inspect_game(folder)

    def test_settings_apply_once_and_user_edits_and_saves_survive(self):
        work = play_game.prepare(self.state, "CUSA01715")
        config = work / "user/config.json"
        self.assertEqual(json.loads(config.read_text())["GPU"]["readbacks_mode"], 1)
        self.assertNotIn("readbacks_mode", play_game.default_config("CUSA00001")["GPU"])
        save = work / "user/home/save.bin"
        save.parent.mkdir()
        save.write_bytes(b"save")
        config.write_text("{}")
        play_game.prepare(self.state, "CUSA01715")
        self.assertEqual(config.read_text(), "{}")
        play_game.prepare(self.state, "CUSA01715", reset=True)
        self.assertEqual(json.loads(config.read_text()), play_game.default_config("CUSA01715"))
        self.assertEqual((work / "user/config.previous.json").read_text(), "{}")
        self.assertEqual(save.read_bytes(), b"save")

    def test_run_has_no_strict_audit_and_reports_a_crash(self):
        game = play_game.inspect_game(self.game())
        calls = []

        def runner(command, cwd):
            calls.append((command, cwd))
            log = cwd / "user/log/shad_log.txt"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("[Core] <Error> (Game:Main) stubs.cpp:34 CommonStub: Stub: sceFoo (nid: abc) called, returning zero to 0x1\n"
                           "[Debug] <Critical> (GPU) assert.cpp:35 assert_fail_debug_msg: Assertion Failed!\n"
                           "Device lost during submit\n"
                           "[Loader] <Info> (Game:Main) sysmodule_internal.cpp:291 loadModuleInternal: No HLE available for libSceUlt.sprx module\n", encoding="utf-8")
            return SimpleNamespace(returncode=-1073741819)

        path, report = play_game.play(game, self.engine, self.state, runner=runner)
        command, cwd = calls[0]
        self.assertEqual(command[:3], [str(self.engine), "--game", str(Path(game["folder"]) / "eboot.bin")])
        self.assertNotIn("--startup-audit", command)
        self.assertNotIn("--ignore-game-patch", command)
        self.assertEqual(cwd, self.state / "CUSA01715")
        self.assertEqual((report["exit_code"], report["crashed"]), (0xC0000005, True))
        self.assertEqual(report["stubs_called"], ["sceFoo"])
        self.assertEqual(report["missing_modules"], ["libSceUlt.sprx"])
        self.assertIn("Device lost during submit", report["errors"][0])
        self.assertTrue(any("driver" in hint for hint in report["hints"]))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), report)
        # An old log must never be reported as this run's result.
        _, second = play_game.play(game, self.engine, self.state, runner=lambda *a, **k: SimpleNamespace(returncode=0))
        self.assertFalse(second["log_found"])

    def fork(self, version="01.02"):
        folder = self.root / "fork"
        folder.mkdir()
        engine = folder / play_game.GOW3_ENGINE
        engine.write_bytes(b"fork")
        names = [play_game.TEXTURE_FIX, play_game.FAST, *play_game.SKIPS, "Resolution Patch 720p"]
        (folder / play_game.PATCH_FILE).write_text('<?xml version="1.0"?><Patch>' + "".join(
            f'<Metadata Name="{name}" AppVer="{version}" isEnabled="true"><PatchList>'
            '<Line Type="bytes" Address="0x1" Value="90"/></PatchList></Metadata>' for name in names) + "</Patch>")
        return engine

    def test_fork_gets_its_settings_patches_cache_and_a_save_backup(self):
        game = play_game.inspect_game(self.game())
        done = lambda *a, **k: SimpleNamespace(returncode=0)
        play_game.play(game, self.engine, self.state, runner=done)
        work = self.state / "CUSA01715"
        config = work / "user/config.json"
        value = json.loads(config.read_text())
        value["General"]["volume_slider"] = 40
        config.write_text(json.dumps(value))
        for name in ("home/save.bin", "cache/old.bin"):
            (work / "user" / name).parent.mkdir()
            (work / "user" / name).write_bytes(b"x")
        commands = []

        def runner(command, cwd):
            commands.append(command)
            return SimpleNamespace(returncode=0)

        engine = self.fork()
        _, report = play_game.play(game, engine, self.state, runner=runner)
        self.assertEqual(report["profile"], "eltutz")
        self.assertEqual(set(report["patches"]), {play_game.TEXTURE_FIX, play_game.FAST, *play_game.SKIPS})
        self.assertEqual(commands[0][-2:], ["--patch", str(work / "patches.xml")])
        patches = play_game.ElementTree.parse(work / "patches.xml").getroot()
        self.assertEqual({item.get("Name"): item.get("isEnabled") for item in patches}["Resolution Patch 720p"], "false")
        value = json.loads(config.read_text())
        self.assertEqual((value["General"]["extra_dmem_in_mbytes"], value["GPU"]["readbacks_mode"],
                          value["GPU"]["vblank_frequency"], value["General"]["volume_slider"]), (2048, 0, 120, 40))
        self.assertEqual(len(list(work.glob("save-backup-*/save.bin"))), 1)
        self.assertTrue((work / "user/cache.standard/old.bin").is_file())
        self.assertEqual((work / "user/home/save.bin").read_bytes(), b"x")
        play_game.play(game, engine, self.state, fps=60, runner=runner)
        value = json.loads(config.read_text())
        self.assertEqual((value["GPU"]["vblank_frequency"], value["Log"]["type"]), (60, "wincolor"))
        self.assertEqual(len(list(work.glob("save-backup-*"))), 1)
        # Back to the project's engine: its settings and shader cache return.
        play_game.play(game, self.engine, self.state, runner=runner)
        value = json.loads(config.read_text())
        self.assertEqual((value["General"]["extra_dmem_in_mbytes"], value["GPU"]["readbacks_mode"],
                          value["GPU"]["vblank_frequency"]), (0, 1, 60))
        self.assertTrue((work / "user/cache/old.bin").is_file())
        self.assertNotIn("--patch", commands[-1])

    def test_fork_refuses_missing_or_wrong_patches_before_starting(self):
        game = play_game.inspect_game(self.game())
        engine = self.fork(version="01.00")
        with self.assertRaisesRegex(play_game.PlayError, "version 01.02"):
            play_game.play(game, engine, self.state, runner=self.fail)
        (engine.parent / play_game.PATCH_FILE).write_text("<html><br></html>")
        with self.assertRaisesRegex(play_game.PlayError, "raw file"):
            play_game.play(game, engine, self.state, runner=self.fail)
        (engine.parent / play_game.PATCH_FILE).unlink()
        with self.assertRaisesRegex(play_game.PlayError, "eltutz release"):
            play_game.play(game, engine, self.state, runner=self.fail)

    def test_own_uses_only_the_new_build_and_refuses_when_it_is_missing(self):
        own = self.root / "own/shadPS4.exe"
        with mock.patch.object(play_game, "ENGINES", (self.engine,)), mock.patch.object(play_game, "OWN_ENGINE", own):
            with self.assertRaisesRegex(play_game.PlayError, "not built yet"):
                play_game.find_engine(own=True)
            own.parent.mkdir()
            own.write_bytes(b"engine")
            self.assertEqual(play_game.find_engine(own=True), own)
            self.assertEqual(play_game.find_engine(), self.engine)

    def ps5_game(self, name="PPSA00000", magic=play_game.PS5_SELF_MAGIC, **changes):
        folder = self.root / name
        (folder / "sce_sys").mkdir(parents=True)
        (folder / "eboot.bin").write_bytes(magic + self_file()[4:])
        info = {"titleId": "PPSA00000", "contentVersion": "01.000.000", "localizedParameters": {
            "defaultLanguage": "en-US", "en-US": {"titleName": "Test\u00ae"}}, **changes}
        (folder / "sce_sys/param.json").write_text(json.dumps(info), encoding="utf-8")
        return folder

    def test_ps5_games_are_detected_and_never_reach_a_ps4_engine(self):
        game = play_game.inspect_game(self.ps5_game())
        self.assertEqual((game["platform"], game["title_id"], game["title"]), ("PS5", "PPSA00000", "Test\u00ae"))
        self.assertEqual(play_game.inspect_game(self.game())["platform"], "PS4")
        self.assertEqual(play_game.inspect_game(self.ps5_game("other", play_game.SELF_MAGIC))["platform"], "PS5")
        self.assertEqual(play_game.inspect_game(self.ps5_game("bare", localizedParameters=None))["title"], "PPSA00000")
        with self.assertRaisesRegex(play_game.PlayError, "title ID"):
            play_game.inspect_game(self.ps5_game("escape", titleId="../../x"))
        locked = self.ps5_game("locked")
        (locked / "eboot.bin").write_bytes(play_game.PS5_SELF_MAGIC + self_file((2,))[4:])
        with self.assertRaisesRegex(play_game.PlayError, "encrypted"):
            play_game.inspect_game(locked)
        ps5 = self.root / "kyty_emulator.exe"
        with mock.patch.object(play_game, "ENGINES", (self.engine,)), mock.patch.object(play_game, "PS5_ENGINE", ps5):
            with self.assertRaisesRegex(play_game.PlayError, "build-ps5-engine.bat"):
                play_game.find_engine(platform="PS5")
            ps5.write_bytes(b"engine")
            self.assertEqual(play_game.find_engine(own=True, platform="PS5"), ps5)
            self.assertEqual(play_game.find_engine(), self.engine)

    def test_ps5_run_keeps_its_own_folder_and_reports_the_last_error(self):
        game = play_game.inspect_game(self.ps5_game())
        calls = []

        def runner(command, cwd, stdout, stderr):
            calls.append((command, cwd))
            stdout.write(b"start\n--- Error ---\nallocate failed: ErrorOutOfDeviceMemory (-2)\nNot implemented (x)\nlast\n")
            (cwd / "ps5-frames.csv").write_text("1000000,20000\n1020000,20000\n1040000,20000\n12040000,1000000\n12")
            return SimpleNamespace(returncode=1)

        path, report = play_game.play_ps5(game, self.engine, self.state, runner=runner)
        command, cwd = calls[0]
        self.assertEqual(command[-2:], ["--game", game["folder"]])
        self.assertEqual(cwd, self.state / "PPSA00000")
        self.assertEqual((report["crashed"], report["errors"], report["last_lines"][-1]),
                         (True, ["--- Error --- allocate failed: ErrorOutOfDeviceMemory (-2)",
                                 "Not implemented (x)"], "last"))
        self.assertEqual(report["hints"], ["The graphics card ran out of memory."])
        rate = report["frame_rate"]
        self.assertEqual((rate["average"], rate["worst_10_seconds"], rate["freezes"], rate["longest_frame_ms"]),
                         (3.8, 1.0, 1, 1000))
        self.assertEqual([row["at_seconds"] for row in rate["timeline"]], [10, 20])
        self.assertEqual(play_game.session(report)["fps"], 3.8)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), report)
        _, second = play_game.play_ps5(game, self.engine, self.state, fps=60,
                                       runner=lambda *a, **k: SimpleNamespace(returncode=0))
        self.assertEqual((second["last_lines"], second["frame_rate"], second["hints"]), ([], None, []))
        self.assertIn("--vblank-frequency", second["command"])

    def test_ps5_settings_come_from_the_engine_then_the_game_then_the_player(self):
        game, seen = play_game.inspect_game(self.ps5_game()), []
        lazy = "KYTY_GUEST_BACKING_LAZY_COMMIT"

        def runner(command, cwd, **output):
            seen.append({name: value for name, value in os.environ.items() if name.startswith("KYTY_")})
            return SimpleNamespace(returncode=0)

        def write(path, **values):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(values), encoding="utf-8")

        folder = self.engine.parent
        card = mock.Mock(return_value=4096)
        with mock.patch.dict(os.environ, {"KYTY_LEFT_OVER": "1"}), \
                mock.patch.object(play_game, "graphics_memory_mb", card):
            play_game.play_ps5(game, self.engine, self.state, runner=runner)
            write(folder / "u59-preset.json", KYTY_A="engine", KYTY_B="engine", KYTY_C="engine")
            play_game.play_ps5(game, self.engine, self.state, runner=runner)
            card.return_value = 8192
            write(folder / "u59-preset.PPSA00000.json", KYTY_B="game", KYTY_C="game")
            write(self.state / "PPSA00000/ps5-settings.json", KYTY_C="player", **{lazy: "0"})
            _, report = play_game.play_ps5(game, self.engine, self.state, runner=runner)
            self.assertEqual(os.environ["KYTY_LEFT_OVER"], "1")
            self.assertNotIn("KYTY_A", os.environ)
            write(self.state / "PPSA00000/ps5-settings.json", PATH="x")
            with self.assertRaisesRegex(play_game.PlayError, "may only hold KYTY_"):
                play_game.play_ps5(game, self.engine, self.state, runner=runner)
        self.assertEqual(seen[0], {})
        self.assertEqual((seen[1]["KYTY_TEXTURE_REDUCE"], seen[2].get("KYTY_TEXTURE_REDUCE")), ("2", None))
        self.assertEqual((seen[1]["KYTY_B"], seen[1][lazy], seen[1]["KYTY_TITLE_PRESET"]), ("engine", "1", "none"))
        self.assertEqual([seen[2][name] for name in ("KYTY_A", "KYTY_B", "KYTY_C", lazy, "KYTY_TITLE_PRESET")],
                         ["engine", "game", "player", "0", "u59-preset.PPSA00000.json"])
        self.assertEqual(report["settings"], seen[2])
        self.assertEqual(len(seen), 3)

    def test_ps5_speed_test_compares_each_way_with_its_neighbours(self):
        game, work = play_game.inspect_game(self.ps5_game()), self.state / "PPSA00000"
        work.mkdir(parents=True)
        ways = {"fast": {"KYTY_A": "2"}, "slow": {"KYTY_B": "1"}}
        (work / "ps5-speed-test.json").write_text(json.dumps(dict(seconds=0.02, ways=ways)))
        (work / "ps5-settings.json").write_text(json.dumps(dict(KYTY_A="1")))
        seen = []

        def runner(command, cwd, stdout, stderr):
            live = Path(os.environ["KYTY_LIVE_FILE"])
            while len(seen) < 5:
                text = live.read_text()
                if text.endswith("\n") and text not in seen:
                    seen.append(text)
            frames, now = [], 0
            for number, took in enumerate((20_000, 10_000, 20_000, 40_000, 20_000, 10_000)):
                stdout.write(f"Live: seq {number} applied at CP flip 5 (t_ms 1, t_us {now}, cp_busy_us {now // 2}): x\n".encode())
                for _ in range(8_000_000 // took):
                    now += took
                    frames.append(f"{now},{took}")
            (cwd / "ps5-frames.csv").write_text("\n".join(frames))
            return SimpleNamespace(returncode=0)

        _, report = play_game.play_ps5(game, self.engine, self.state, runner=runner)
        settings = [dict(line.split("=") for line in text.split()) for text in seen]
        by_turn = {int(item["KYTY_LIVE_SEQ"]) % 4: (item["KYTY_A"], item["KYTY_B"]) for item in settings}
        self.assertTrue(by_turn.items() <= {0: ("1", ""), 1: ("2", ""), 2: ("1", ""), 3: ("1", "1")}.items())
        self.assertNotIn("KYTY_LIVE_FILE", os.environ)
        result = report["speed_test"]
        self.assertEqual({name: (row["gain_percent"], row["usual_fps"]) for name, row in result.items()},
                         {"fast": (100.0, 50.0), "slow": (-50.0, 50.0)})
        self.assertEqual(result["slow"]["engine_thread_busy_percent"], 50)

    def test_ps5_speed_test_can_wait_and_set_things_for_the_whole_run(self):
        game, work = play_game.inspect_game(self.ps5_game()), self.state / "PPSA00000"
        work.mkdir(parents=True)
        test, seen = dict(after=60, seconds=0.01, always={"KYTY_A": "3", "KYTY_C": "1"}), []

        def runner(command, cwd, **output):
            time.sleep(0.1)
            live = os.environ.get("KYTY_LIVE_FILE")
            seen.append((os.environ["KYTY_A"], os.environ["KYTY_C"], live and Path(live).read_text().split()))
            return SimpleNamespace(returncode=0)

        for ways in ({}, {"fast": {"KYTY_A": "2"}}):
            (work / "ps5-speed-test.json").write_text(json.dumps({**test, "ways": ways}))
            _, report = play_game.play_ps5(game, self.engine, self.state, runner=runner)
            self.assertEqual(report["settings"]["KYTY_C"], "1")
        self.assertEqual(seen, [("3", "1", None), ("3", "1", ["KYTY_A=3", "KYTY_LIVE_SEQ=0"])])
        self.assertNotIn("KYTY_A", os.environ)
        (work / "ps5-speed-test.json").write_text(json.dumps(dict(always={"PATH": "x"})))
        with self.assertRaises(play_game.PlayError):
            play_game.play_ps5(game, self.engine, self.state, runner=runner)

    def test_ps5_speed_test_can_end_with_one_way(self):
        game, work = play_game.inspect_game(self.ps5_game()), self.state / "PPSA00000"
        work.mkdir(parents=True)
        test = dict(seconds=0.01, until=0.1, last="best", ways={"fast": {"KYTY_A": "2"}, "best": {"KYTY_A": "9"}})
        (work / "ps5-speed-test.json").write_text(json.dumps(test))
        seen = []

        def runner(command, cwd, **output):
            time.sleep(0.5)
            for _ in range(2):  # It stays after the turns are over.
                seen.append(Path(os.environ["KYTY_LIVE_FILE"]).read_text().split())
                time.sleep(0.1)
            return SimpleNamespace(returncode=0)

        play_game.play_ps5(game, self.engine, self.state, runner=runner)
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[0][0], "KYTY_A=9")

    def test_ps5_speed_test_can_switch_the_extra_frames(self):
        game, work = play_game.inspect_game(self.ps5_game()), self.state / "PPSA00000"
        work.mkdir(parents=True)
        (work / "ps5-speed-test.json").write_text(json.dumps(dict(seconds=0.05, ways={"none": {"EXTRA_FRAMES": "0"}})))
        seen = []

        def runner(command, cwd, **output):
            until = time.monotonic() + 5
            while len(seen) < 3 and time.monotonic() < until:
                switch = (cwd / "frame-generation-switch.txt").read_text()
                if switch and switch not in seen[-1:]:
                    seen.append(switch)
            self.assertNotIn("EXTRA_FRAMES", Path(os.environ["KYTY_LIVE_FILE"]).read_text())
            return SimpleNamespace(returncode=0)

        play_game.play_ps5(game, self.engine, self.state, runner=runner)
        self.assertEqual(seen, ["1", "0", "1"])

    def test_ps5_patches_are_for_one_version_and_small_cards(self):
        game, seen = play_game.inspect_game(self.ps5_game()), []

        def runner(command, cwd, **output):
            seen.append(("--game-patch" in command, os.environ.get("KYTY_GAME_MODS_OFF"),
                         os.environ.get("KYTY_OF_THE_GAME")))
            return SimpleNamespace(returncode=0)

        patches = self.root / "patches"
        patches.mkdir()
        mods = [{}, dict(start="off"), {}, dict(start="off")]
        (patches / "PPSA00000-01.000.000.json").write_text(json.dumps(dict(settings=dict(KYTY_OF_THE_GAME="1"), mods=mods)))
        with mock.patch.object(play_game, "PS5_PATCHES", patches), \
                mock.patch.object(play_game, "graphics_memory_mb", return_value=4096) as card:
            play_game.play_ps5(game, self.engine, self.state, runner=runner)
            play_game.play_ps5({**game, "version": "01.001.000"}, self.engine, self.state, runner=runner)
            card.return_value = 8192
            play_game.play_ps5(game, self.engine, self.state, runner=runner)
        # The second and the fourth change wait for a test; the engine's switch has a bit for each.
        self.assertEqual(seen, [(True, "10", "1"), (False, None, None), (False, None, None)])

    def test_upscaling_gives_the_engine_only_the_changes_of_that_choice(self):
        game, seen = {**play_game.inspect_game(self.ps5_game()), "title_id": "PPSA21567", "version": "01.019.000"}, []

        def runner(command, cwd, **output):
            path = command[command.index("--game-patch") + 1] if "--game-patch" in command else None
            names = [mod["name"] for mod in json.loads(Path(path).read_text(encoding="utf-8"))["mods"]] if path else []
            seen.append((names, os.environ.get("KYTY_PRESENT_SHARPEN"), int(os.environ.get("KYTY_GAME_MODS_OFF") or 0)))
            return SimpleNamespace(returncode=0)

        sizes = play_game.picture_sizes(game)
        self.assertEqual(tuple(sizes), play_game.UPSCALING)
        with mock.patch.object(play_game, "graphics_memory_mb", return_value=4096) as card:
            for choice in (None, *play_game.UPSCALING):
                _, report = play_game.play_ps5(game, self.engine, self.state, runner=runner, upscaling=choice)
                names, sharpen, off = seen[-1]
                made = [name.split()[-1] for name in names if name.startswith("Lowest picture size")]
                self.assertEqual(made, [] if choice == "off" else [sizes[choice or "balanced"]])
                self.assertEqual(sharpen, None if choice == "off" else play_game.SHARPEN)
                self.assertEqual("Game speed follows real time" in names, True)
                self.assertEqual("Models as detailed as 1280x720 can show" in names, choice != "off")
                self.assertEqual([name for bit, name in enumerate(names) if off >> bit & 1], ["At most two shadow layers"])
                self.assertEqual(report["upscaling"]["size"], sizes[choice or "balanced"])
            play_game.play_ps5(game, self.engine, self.state, runner=runner, sharpening=False)
            self.assertIsNone(seen[-1][1])
            card.return_value = 8192  # Nothing is changed for a larger card unless its owner chooses it.
            play_game.play_ps5(game, self.engine, self.state, runner=runner)
            self.assertEqual(seen[-1], ([], None, 0))
            play_game.play_ps5(game, self.engine, self.state, runner=runner, upscaling="quality")
            self.assertEqual(seen[-1][0][0], "Lowest picture size 1280x720")

    def test_game_changes_are_well_formed(self):
        for path in play_game.PS5_PATCHES.glob("*.json"):
            plan = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(path.stem, f"{plan['id']}-{plan['version']}")
            for change in (change for mod in plan["mods"] for change in mod["memory"]):
                off, on = bytes.fromhex(change["off"]), bytes.fromhex(change["on"])
                self.assertEqual(len(off), len(on))
                self.assertNotEqual(off, on)
                self.assertGreater(int(change["offset"], 16), 0)

    def test_astro_bot_calls_the_clock_code_that_is_there(self):
        plan = json.loads((play_game.PS5_PATCHES / "PPSA21567-01.019.000.json").read_text(encoding="utf-8"))
        code, call = (mod["memory"][0] for mod in plan["mods"][-2:])
        site, jump, body = int(call["offset"], 16), bytes.fromhex(call["on"]), bytes.fromhex(code["on"])
        self.assertEqual((jump[0], site + 5 + int.from_bytes(jump[1:], "little", signed=True)), (0xE8, int(code["offset"], 16)))
        # Only the call's address changes, inside one aligned 8-byte word, so it can be switched while the game runs.
        self.assertEqual((site + 1) // 8, (site + 4) // 8)
        self.assertEqual((body[-1], set(bytes.fromhex(code["off"]))), (0xC3, {0}))

    def test_astro_bot_jumps_to_the_code_for_its_physics_and_back(self):
        plan = json.loads((play_game.PS5_PATCHES / "PPSA21567-01.019.000.json").read_text(encoding="utf-8"))
        code, jump = next(mod["memory"] for mod in plan["mods"] if mod["name"].startswith("A lost object"))
        start, body = int(code["offset"], 16), bytes.fromhex(code["on"])

        def target(at, length, data):
            return at + length + int.from_bytes(data[length - 4:length], "little", signed=True)

        self.assertEqual(target(0x86D94B, 6, bytes.fromhex(jump["off"])), 0x86DA8B)
        self.assertEqual(target(int(jump["offset"], 16), 6, bytes.fromhex(jump["on"])), start)
        self.assertEqual([target(start + 0x0F, 6, body[0x0F:]), target(start + 0x15, 5, body[0x15:]),
                          target(start + 0x54, 5, body[0x54:])], [0x86D951, 0x86DA8B, 0x86D951])
        clock = next(mod["memory"][0] for mod in plan["mods"] if mod["name"].startswith("Code for"))
        self.assertLessEqual(int(clock["offset"], 16) + len(clock["on"]) // 2, start)
        code, jump = next(mod["memory"] for mod in plan["mods"] if mod["name"].startswith("Physics keeps"))
        body, start = bytes.fromhex(code["on"]), int(code["offset"], 16)
        self.assertEqual(target(int(jump["offset"], 16), 5, bytes.fromhex(jump["on"])), start)
        self.assertEqual(target(start + 0x0D, 5, body[0x0D:]), 0x10C2F3A)

    def test_frame_generation_reaches_both_engines_and_nothing_else(self):
        layer = self.root / "framegen"
        layer.mkdir()
        seen = []

        def runner(command, cwd, **output):
            seen.append({name: os.environ.get(name) for name in ("VK_LAYER_PATH", "VK_INSTANCE_LAYERS")})
            if os.environ.get("PS4_RUNTIME_FRAMEGEN_LOG"):
                Path(os.environ["PS4_RUNTIME_FRAMEGEN_LOG"]).write_text(self.notes)
            return SimpleNamespace(returncode=0)

        self.notes = ("Frame generation is on: 1920x1080, format 44, 8 frames\n"
                      "60.0 frames a second from the game, 120.0 shown, 600 made, 2.00 ms each, 1 new scenes, in 10.0 s\n"
                      "30.0 frames a second from the game, 60.0 shown, 300 made, 5.00 ms each, 0 new scenes, in 10.0 s\n")
        ps4, ps5 = play_game.inspect_game(self.game()), play_game.inspect_game(self.ps5_game())
        with mock.patch.object(play_game, "FRAME_GENERATION", layer), \
                mock.patch.dict(os.environ, {"VK_INSTANCE_LAYERS": "VK_LAYER_other"}):
            before = dict(os.environ)
            with self.assertRaisesRegex(play_game.PlayError, "files are missing"):
                play_game.play_ps5(ps5, self.engine, self.state, runner=runner, extra_frames=True)
            self.assertEqual(seen, [])
            for name in ("frame_generation.dll", "frame_generation.json"):
                (layer / name).write_bytes(b"x")
            reports = [play(game, self.engine, self.state, runner=runner, extra_frames=True)[1]
                       for play, game in ((play_game.play_ps5, ps5), (play_game.play, ps4))]
            for report in reports:
                extra = report["frame_generation"]
                self.assertEqual((extra["game_fps"], extra["shown_fps"], extra["made"], extra["milliseconds"],
                                  extra["new_scenes"], extra["hint"]), (45.0, 90.0, 900, 3.0, 1, None))
                self.assertEqual(play_game.session(report)["shown"], 90.0)
            wanted = {"VK_LAYER_PATH": str(layer),
                      "VK_INSTANCE_LAYERS": os.pathsep.join((play_game.FRAME_GENERATION_LAYER, "VK_LAYER_other"))}
            self.assertEqual(seen, [wanted, wanted])
            self.assertEqual(dict(os.environ), before)
            _, report = play_game.play_ps5(ps5, self.engine, self.state, runner=runner)
            self.assertIsNone(report["frame_generation"])
            self.assertEqual(seen[2], {"VK_LAYER_PATH": None, "VK_INSTANCE_LAYERS": "VK_LAYER_other"})

    def test_a_start_without_memory_blames_nothing_else(self):
        layer = self.root / "framegen"
        layer.mkdir()
        for name in ("frame_generation.dll", "frame_generation.json"):
            (layer / name).write_bytes(b"x")

        def runner(command, cwd):
            log = cwd / "user/log/shad_log.txt"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("[Debug] <Critical> (shadPS4:Main) address_space.cpp:204 Impl: Assertion Failed!\n"
                           "Insufficient system resources exist to complete the requested service.\n")
            return SimpleNamespace(returncode=0xC0000005)

        with mock.patch.object(play_game, "FRAME_GENERATION", layer), \
                mock.patch.object(play_game, "memory", return_value=dict(limit_free=6.1)), \
                mock.patch.object(play_game, "biggest_programs", return_value=[("chrome", 3.2)]):
            _, report = play_game.play(play_game.inspect_game(self.game()), self.engine, self.state, runner=runner,
                                       extra_frames=True)
        self.assertEqual(len(report["hints"]), 1)
        self.assertIn("6.1 GB were free before the start. The most is used by chrome (3.2 GB).", report["hints"][0])
        self.assertIsNone(report["frame_generation"])

    def test_biggest_programs(self):
        lines = "chrome|3435973837\nidle|0\nweird name|5368709120\nerror: x\n"
        self.assertEqual(play_game.biggest_programs([sys.executable, "-c", f"print({lines!r})"]),
                         [("weird name", 5.0), ("chrome", 3.2)])
        self.assertEqual(play_game.biggest_programs([str(self.root / "missing")]), [])

    def test_logs_of_the_last_runs_are_kept(self):
        log = self.root / "shad_log.txt"
        for number in range(8):
            log.write_text(str(number))
            play_game.keep_log(log)
        self.assertEqual([(self.root / f"shad_log.previous-{i}.txt").read_text() for i in range(1, 6)], list("76543"))
        self.assertEqual(len(list(self.root.glob("shad_log*"))), 5)

    def test_frame_generation_that_did_nothing_is_explained(self):
        log = self.root / play_game.FRAME_GENERATION_LOG
        note = "120.0 frames a second from the game, 120.0 shown, 0 made, 0.00 ms each, 0 new scenes, in 90.0 s\n"
        for text, hint in ((None, "administrator"), (note, "does not fit your display"),
                           ("Frame generation is off: 40x30\n", "could not work"), (note.replace("90.0 s", "9.0 s"), None)):
            with self.subTest(text):
                log.unlink(missing_ok=True)
                if text:
                    log.write_text(text)
                found = play_game.summarize_frame_generation(self.root, True)["hint"]
                self.assertIn(hint, found) if hint else self.assertIsNone(found)

    def test_report_counts_alias_copies(self):
        log = self.root / "log.txt"
        log.write_text("[Render.Vulkan] <Info> x: Alias copy 1: address=0x1, a\n"
                       "[Render.Vulkan] <Info> x: Alias copy 2: address=0x1, a\n")
        self.assertEqual(play_game.summarize(log)["alias_copies"], 2)

    def test_graphics_card_is_sampled_only_while_the_game_runs(self):
        path = self.root / "gpu.csv"
        self.assertIsNone(play_game.summarize_gpu(path))
        script = ("import time\nfor row in ('50, 3000, 4096, 1500, 60', '[N/A], 1, 1, 1, 1', '98, 3900, 4096, 1700, 71'):"
                  "\n    print(row, flush=True)\ntime.sleep(60)")
        with play_game.record_gpu(path, [sys.executable, "-c", script]):
            deadline = time.monotonic() + 10
            while path.read_text().count("\n") < 3 and time.monotonic() < deadline:
                time.sleep(0.05)
        card = play_game.summarize_gpu(path)
        self.assertEqual((card["samples"], card["average_percent"], card["highest_percent"]), (2, 74, 98))
        self.assertEqual((card["samples_over_95_percent"], card["memory_used_mb"], card["memory_total_mb"],
                          card["highest_temperature_c"]), (1, 3900, 4096, 71))
        with play_game.record_gpu(path, [str(self.root / "missing-tool")]):
            pass  # A tool that cannot start must not stop the game.
        self.assertIsNone(play_game.summarize_gpu(path))

    def test_transfers_to_the_card_are_read_from_the_driver_tools_table(self):
        path = self.root / "gpu-transfers.txt"
        self.assertIsNone(play_game.summarize_transfers(path))
        path.write_text("# gpu  rxpci  txpci \n# Idx   MB/s   MB/s \n    0    100     20 \n    0      -      - \n    0   3000     40 \n    0 5")
        self.assertEqual(play_game.summarize_transfers(path), dict(
            samples=2, to_card_average=1550, to_card_highest=3000, from_card_average=30, from_card_highest=40))

    def test_processor_speed_is_sampled_while_the_game_runs(self):
        path, rows = self.root / "cpu.csv", [[100.0, 90.0, 50.0, 100.0, 2688.0], None, [150.0, 60.0, 70.0, 80.0, 2688.0]]
        with play_game.record_cpu(path, lambda: lambda: rows.pop(0) if rows else None, every=0.01):
            deadline = time.monotonic() + 10
            while rows and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(play_game.summarize_cpu(path), dict(
            samples=2, rated_mhz=2688, average_clock_mhz=3360, lowest_clock_mhz=2688, engine_core_average_clock_mhz=2016,
            engine_core_lowest_clock_mhz=1613, average_percent=60, lowest_limit_percent=80))
        with play_game.record_cpu(path, lambda: None):
            pass  # Without the counters the game still starts, and an old file is not taken for new.
        self.assertIsNone(play_game.summarize_cpu(path))

    def test_report_totals_the_logged_frame_rate(self):
        log = self.root / "log.txt"
        log.write_text("x: old engine\n")
        self.assertIsNone(play_game.summarize(log)["frame_rate"])
        log.write_text(
            "x: Frame rate: 60.0 average, 50.0 1% low, longest 20 ms, 0 slow; 600 frames in 10.0 s, at 10 s\n"
            "x: Frame freeze: no new frame for 250 ms, at 12 s\n"
            "x: Frame freeze: no new frame for 900 ms, at 14 s\n"
            "x: Frame rate: 30.0 average, 5.0 1% low, longest 900 ms, 9 slow; 300 frames in 10.0 s, at 20 s\n")
        with log.open("a") as stream:
            stream.write("x: Graphics thread: 20% busy, waited 60% for the game, 0% for the graphics card, "
                         "20% for the display, at 10 s\n"
                         "x: Graphics thread: 90% busy, waited 4% for the game, 6% for the graphics card, "
                         "0% for the display, at 20 s\n")
        thread = play_game.summarize(log)["graphics_thread"]
        self.assertEqual((thread["windows"], thread["slow_windows"]), (2, 1))
        self.assertEqual(thread["slow_percent"], dict(busy=90, waiting_for_game=4, waiting_for_graphics_card=6,
                                                      waiting_for_display=0))
        rate = play_game.summarize(log)["frame_rate"]
        self.assertEqual((rate["average"], rate["worst_10_seconds"], rate["longest_frame_ms"], rate["freezes"]),
                         (45.0, 30.0, 900, 2))
        self.assertEqual(rate["worst_freezes"][0], dict(at_seconds=14, ms=900))
        self.assertEqual([row["at_seconds"] for row in rate["timeline"]], [10, 20])

    def test_saves_are_copied_once_per_change_and_old_copies_go(self):
        work = self.state / "CUSA01715"
        self.assertIsNone(play_game.copy_saves(work))
        save = work / "user/home/1000/save.bin"
        save.parent.mkdir(parents=True)
        self.assertIsNone(play_game.copy_saves(work))  # nothing saved yet
        save.write_bytes(b"0")
        kept = work / "save-backup-20200101-000000-000000"
        kept.mkdir()
        first = play_game.copy_saves(work)
        self.assertEqual((first / "1000/save.bin").read_bytes(), b"0")
        self.assertIsNone(play_game.copy_saves(work))
        for number in range(play_game.KEEP_SAVE_COPIES + 2):
            save.write_bytes(b"%d" % (number + 100))
            self.assertIsNotNone(play_game.copy_saves(work))
        copies = play_game.save_copies(work)
        self.assertEqual((len(copies), copies[-1], first.exists()), (play_game.KEEP_SAVE_COPIES + 1, kept, False))

    def test_restoring_can_be_undone_and_survives_an_interruption(self):
        work = self.state / "CUSA01715"
        save = work / "user/home/save.bin"
        save.parent.mkdir(parents=True)
        save.write_bytes(b"early")
        early = play_game.copy_saves(work).name
        save.write_bytes(b"late")
        play_game.restore_saves(work, early)
        self.assertEqual(save.read_bytes(), b"early")
        late = play_game.save_copies(work)[0]
        self.assertEqual((late / "save.bin").read_bytes(), b"late")
        real = play_game.os.replace

        def stop_at_the_last_step(source, target):
            if Path(source).name == "home.incoming":
                raise PermissionError("in use")
            real(source, target)

        with mock.patch.object(play_game.os, "replace", stop_at_the_last_step), self.assertRaises(PermissionError):
            play_game.restore_saves(work, late.name)
        self.assertEqual(save.read_bytes(), b"early")
        real(work / "user/home", work / "user/home.outgoing")  # as if the PC went off in between
        play_game.restore_saves(work, late.name)
        self.assertEqual((save.read_bytes(), (work / "user/home.outgoing").exists()), (b"late", False))

    def test_every_run_joins_the_history(self):
        work = self.state / "CUSA01715"
        work.mkdir(parents=True)
        run = dict(started_at="2026-12-27T10:00:00+00:00", seconds=60, engine="a", crashed=False,
                   frame_rate=dict(average=58.1, worst_10_seconds=51.2, freezes=1, timeline=[1] * 50))
        play_game.write_json(work / "last-run.json", run)
        play_game.finish(work, run | dict(started_at="2026-12-28T10:00:00+00:00", frame_rate=None, crashed=True))
        with (work / play_game.HISTORY).open("a") as stream:
            stream.write('{"started_at": "2026')
        found = play_game.sessions(work)
        self.assertEqual([(item["fps"], item["freezes"], item["crashed"]) for item in found],
                         [(58.1, 1, False), (None, None, True)])

    def test_own_engine_gets_the_texture_patch_and_keeps_the_shader_cache(self):
        game = play_game.inspect_game(self.game())
        fork = self.fork()
        own = self.root / "own/shadPS4.exe"
        own.parent.mkdir()
        own.write_bytes(b"engine")
        commands, profiled = [], []

        def runner(command, cwd):
            commands.append(command)
            profiled.append(play_game.os.environ.get(play_game.PROFILE))
            log = cwd / "user/log/shad_log.txt"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("x: Stall: shader 0x1 took 40 ms\nx: Stall: compute pipeline 0x2 took 25 ms\n")
            return SimpleNamespace(returncode=0)

        with mock.patch.object(play_game, "ENGINES", (fork,)), mock.patch.object(play_game, "OWN_ENGINE", own):
            play_game.play(game, self.engine, self.state, runner=runner)
            work = self.state / "CUSA01715"
            for name in ("cache/old.bin", "home/save.bin"):
                (work / "user" / name).parent.mkdir()
                (work / "user" / name).write_bytes(b"x")
            _, report = play_game.play(game, own, self.state, runner=runner)
            self.assertEqual((report["profile"], set(report["patches"])),
                             ("own", {play_game.TEXTURE_FIX, *play_game.SKIPS}))
            self.assertEqual(report["stalls"], dict(count=2, total_ms=65, longest_ms=40))
            self.assertEqual(profiled, [None, "1"])
            self.assertEqual(commands[-1][-2:], ["--patch", str(work / "patches.xml")])
            value = json.loads((work / "user/config.json").read_text())
            self.assertEqual((value["General"]["extra_dmem_in_mbytes"], value["GPU"]["readbacks_mode"],
                              value["GPU"]["vblank_frequency"], value["Log"]["type"]), (2048, 0, 60, "msvc"))
            self.assertTrue((work / "user/cache/old.bin").is_file())
            self.assertEqual(len(list(work.glob("save-backup-*/save.bin"))), 1)
            # The fork's cache stays separate, and this one comes back afterwards.
            play_game.play(game, fork, self.state, runner=runner)
            self.assertFalse((work / "user/cache/old.bin").exists())
            play_game.play(game, own, self.state, runner=runner)
            self.assertTrue((work / "user/cache/old.bin").is_file())
            (fork.parent / play_game.PATCH_FILE).unlink()
            with self.assertRaisesRegex(play_game.PlayError, "eltutz release"):
                play_game.play(game, own, self.state, runner=self.fail)

    def test_check_mode_and_missing_first_game(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(play_game.main([str(self.game()), "--engine", str(self.engine), "--check"], self.state), 0)
            self.assertEqual(play_game.main([], self.state), 2)
        self.assertIn("not started", out.getvalue())
        self.assertIn("first time", err.getvalue())
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""App window tests over real local HTTP. No engine, browser or PS4 program is executed."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import game_app
import play_game
import psf


class GameAppTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.state, self.games = self.root / "state", self.root / "games"
        engines = {name: self.root / name for name in ("own.exe", play_game.GOW3_ENGINE)}
        for engine in engines.values():
            engine.write_bytes(b"engine")
        for name, value in (("OWN_ENGINE", engines["own.exe"]), ("ENGINES", (engines[play_game.GOW3_ENGINE],)),
                            ("PS5_ENGINE", self.root / "missing.exe")):
            patch = mock.patch.object(play_game, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.evidence = self.root / "evidence.json"
        builds = {kind: (script, self.evidence, status) for kind, (script, _, status) in game_app.BUILDS.items()}
        patch = mock.patch.object(game_app, "BUILDS", builds)
        patch.start()
        self.addCleanup(patch.stop)
        self.build_done, self.build_calls = threading.Event(), []
        self.addCleanup(self.build_done.set)
        self.folder = self.game(self.games / "CUSA01715")
        self.builder = game_app.Builder(self.state, self.start_build)
        self.app = game_app.App(game_app.Library(self.state, self.games), self.state, self.builder)
        server = ThreadingHTTPServer(("127.0.0.1", 0), game_app.handler_for(self.app))
        server.daemon_threads = True
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def game(self, folder, title_id="CUSA01715"):
        (folder / "sce_sys").mkdir(parents=True)
        (folder / "eboot.bin").write_bytes(play_game.ELF_MAGIC + bytes(64))
        (folder / "sce_sys/param.sfo").write_bytes(psf.write({"TITLE_ID": title_id, "TITLE": "Test", "APP_VER": "01.02"}))
        (folder / "sce_sys/icon0.png").write_bytes(b"picture")
        return folder

    def start_build(self, command, **options):
        self.build_calls.append(command)
        options["stdout"].write(b"noise\n[1/3] one\n[12/34] two\n")
        options["stdout"].flush()
        return SimpleNamespace(pid=1, wait=lambda: self.build_done.wait(10))

    def post(self, path, **body):
        response, value = self.request("POST", path, body)
        return response.status, json.loads(value)

    def keys(self, text):
        path = self.state / "CUSA01715/user/input_config/default.ini"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def request(self, method, path, body=None, **headers):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        headers = {"Cookie": f"key={self.app.key}", "Content-Type": "application/json",
                   **{key.replace("_", "-"): value for key, value in headers.items()}}
        connection.request(method, path, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        return response, response.read()

    def state_now(self):
        return json.loads(self.request("GET", "/api/state")[1])

    def finish(self):
        deadline = time.monotonic() + 10
        while self.app.running and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNone(self.app.running)

    def test_only_the_window_with_the_key_is_answered(self):
        for path in ("/", "/api/state", "/art/CUSA01715/icon", "/open/wrong"):
            with self.subTest(path):
                self.assertEqual(self.request("GET", path, Cookie="key=wrong")[0].status, 403)
        self.assertEqual(self.request("GET", "/api/state", Host="evil.example")[0].status, 403)
        self.assertEqual(self.request("GET", f"/open/{self.app.key}", Host="evil.example")[0].status, 403)
        for headers in (dict(Cookie=""), dict(Content_Type="text/plain"), dict(Host="evil.example")):
            with self.subTest(headers), mock.patch.object(self.app, "play") as play:
                self.assertEqual(self.request("POST", "/api/play", {"id": "CUSA01715"}, **headers)[0].status, 403)
                play.assert_not_called()
        opened, _ = self.request("GET", f"/open/{self.app.key}", Cookie="")
        self.assertEqual((opened.status, opened.getheader("Location")), (303, "/"))
        for flag in ("HttpOnly", "SameSite=Strict"):
            self.assertIn(flag, opened.getheader("Set-Cookie"))

    def test_serves_the_page_and_only_known_pictures(self):
        for path in game_app.FILES:
            self.assertEqual(self.request("GET", path)[0].status, 200)
        self.assertEqual(self.request("GET", "/art/CUSA01715/icon")[1], b"picture")
        for path in ("/art/CUSA01715/back", "/art/CUSA99999/icon", "/art/../../eboot.bin", "/../play_game.py"):
            self.assertEqual(self.request("GET", path)[0].status, 404)

    def test_lists_games_and_says_why_a_folder_cannot_be_played(self):
        (self.games / "Broken").mkdir()
        state = self.state_now()
        self.assertEqual([(game["id"], game["title"], game["engine"]) for game in state["games"]],
                         [("CUSA01715", "Test", "cuesta4's engine")])
        self.assertEqual(state["skipped"][0]["name"], "Broken")
        self.assertIn("eboot.bin", state["skipped"][0]["reason"])

    def test_added_and_removed_games_are_remembered_and_files_stay(self):
        other = self.game(self.root / "elsewhere", "CUSA00002")
        self.assertEqual(self.app.library.add(str(other)), "CUSA00002")
        self.request("POST", "/api/remove", {"id": "CUSA01715"})
        again = game_app.Library(self.state, self.games)
        self.assertEqual(list(again.list()), ["CUSA00002"])
        self.assertTrue((self.folder / "eboot.bin").is_file())
        again.add(str(self.folder))
        self.assertEqual(set(again.list()), {"CUSA00002", "CUSA01715"})
        with self.assertRaises(play_game.PlayError):
            again.add(str(self.root))

    def test_options_are_kept_and_bad_values_ignored(self):
        self.request("POST", "/api/options", {"id": "CUSA01715", "options": {"engine": "own", "fps": 60, "fullscreen": True,
                                                                              "frame_generation": True}})
        game = self.state_now()["games"][0]
        self.assertEqual(game["options"], dict(engine="own", fps=60, fullscreen=True, frame_generation=True,
                                               upscaling=None, sharpening=True))
        self.assertEqual(game["picture_sizes"], {})  # A PS4 game has no choice of upscaling yet.
        self.request("POST", "/api/options", {"id": "CUSA01715", "options": {"upscaling": "quality", "sharpening": False}})
        options = self.app.options("CUSA01715")
        self.assertEqual((options["upscaling"], options["sharpening"]), ("quality", False))
        self.assertEqual(game["engine"], "This project's engine")
        self.request("POST", "/api/options", {"id": "CUSA01715", "options": {"engine": "calc.exe", "fps": 999, "fullscreen": 1, "upscaling": "8K",
                                                                              "frame_generation": "yes"}})
        self.assertEqual(self.app.options("CUSA01715"), game_app.DEFAULT_OPTIONS)

    def test_play_uses_the_options_once_and_reports_a_crash(self):
        self.app.set_options("CUSA01715", dict(engine="own", fps=60, fullscreen=True, frame_generation=True))
        gate, calls = threading.Event(), []

        def play(game, engine, state, fullscreen, fps, runner, extra_frames):
            calls.append((engine, fullscreen, fps, extra_frames))
            gate.wait(10)
            return None, dict(crashed=True, hints=["Close other programs."])

        with mock.patch.object(play_game, "play", play):
            self.assertEqual(self.request("POST", "/api/play", {"id": "CUSA01715"})[0].status, 200)
            self.assertEqual(self.state_now()["running"], "CUSA01715")
            second, body = self.request("POST", "/api/play", {"id": "CUSA01715"})
            self.assertEqual((second.status, "already running" in json.loads(body)["error"]), (400, True))
            gate.set()
            self.finish()
        self.assertEqual(calls, [(play_game.OWN_ENGINE, True, 60, True)])
        state = self.state_now()
        self.assertEqual(state["message"], "The game stopped with an error. Close other programs.")
        self.assertEqual(state["last_folder"], str(self.folder))

    def test_a_missing_engine_is_explained_not_replaced(self):
        play_game.OWN_ENGINE.unlink()
        self.app.set_options("CUSA01715", dict(engine="own"))
        self.assertTrue(self.state_now()["games"][0]["problem"])
        self.assertEqual(self.request("POST", "/api/play", {"id": "CUSA01715"})[0].status, 400)
        self.assertIsNone(self.app.running)

    def test_engine_starts_without_a_console(self):
        with (mock.patch.object(play_game.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run,
              mock.patch.object(play_game, "play", lambda *args, runner, **_: (
                  None, dict(crashed=bool(runner(["engine"], cwd=".").returncode), hints=[])))):
            self.app.play("CUSA01715")
            self.finish()
        self.assertIn("creationflags", run.call_args.kwargs)
        self.assertIsNone(self.app.message)

    def test_reads_keys_and_play_time(self):
        config = self.root / "default.ini"
        config.write_text("cross = kp2\ncross = n # spare\ncross = cross\noptions = enter\ntouchpad_center = back\n")
        self.assertEqual(game_app.keyboard(config), [dict(id="cross", button="Cross", keys=["kp2", "n"]),
                                                     dict(id="options", button="Options", keys=["enter"])])
        times = self.root / "play_time.txt"
        times.write_text("CUSA00001 9:00:00\nCUSA01715 1:32:20 1798439014\n")
        self.assertEqual(game_app.play_minutes(times, "CUSA01715"), 92)
        self.assertIsNone(game_app.play_minutes(self.root / "none", "CUSA01715"))

    def test_changing_a_key_swaps_with_the_button_that_had_it(self):
        text = "# notes\ncross = kp2\ncross = n # spare\ncircle = b\nl2 = e\nr2 = b\nr2 = o\ncross = cross\nmouse_to_joystick = right\n"
        path = self.keys(text)
        status, value = self.post("/api/key", id="CUSA01715", button="cross", key="b")
        self.assertEqual((status, value["id"]["moved"]), (200, ["Circle", "R2"]))
        self.assertEqual(path.read_text().splitlines(), ["# notes", "cross = b", "circle = kp2", "l2 = e", "r2 = o",
                                                         "cross = cross", "mouse_to_joystick = right"])
        self.assertEqual({item["id"]: item["keys"] for item in game_app.keyboard(path)},
                         dict(l2=["e"], r2=["o"], circle=["kp2"], cross=["b"]))
        self.assertEqual(self.post("/api/key", id="CUSA01715", button="options", key="tab")[0], 200)
        self.assertIn("options = tab", path.read_text())
        self.assertTrue(self.state_now()["games"][0]["keys_changed"])
        self.post("/api/reset-keys", id="CUSA01715")
        self.assertEqual(path.read_text(), text)
        self.assertFalse(self.state_now()["games"][0]["keys_changed"])

    def test_only_known_keys_and_buttons_reach_the_settings_file(self):
        path = self.keys("cross = n\n")
        for button, key in (("cross", "f12"), ("cross", "x\nmouse_to_joystick = left"), ("cross", None),
                            ("hotkey_quit", "a"), ([], "a"), ("cross", {})):
            with self.subTest(button=button, key=key):
                self.assertEqual(self.post("/api/key", id="CUSA01715", button=button, key=key)[0], 400)
        self.assertEqual(path.read_text(), "cross = n\n")
        path.unlink()
        self.assertIn("Start the game once", self.post("/api/key", id="CUSA01715", button="cross", key="a")[1]["error"])

    def test_every_offered_key_is_one_the_engine_knows(self):
        page = (ROOT / "tools/app/app.js").read_text(encoding="utf-8")
        table = page[page.index("const ENGINE_KEYS"):page.index("const keyName")]
        offered = set(game_app.re.findall(r': "(\w+)"', table))
        self.assertGreater(len(offered), 30)
        self.assertLessEqual(offered, game_app.KEYS)

    def test_saves_and_keys_are_left_alone_while_a_game_runs(self):
        path = self.keys("cross = n\n")
        self.app.running = "CUSA01715"
        for request in (dict(path="/api/key", button="cross", key="a"), dict(path="/api/reset-keys"),
                        dict(path="/api/restore", name="x"), dict(path="/api/build", kind="ps4")):
            with self.subTest(request["path"]):
                self.assertEqual(self.post(request.pop("path"), id="CUSA01715", **request)[0], 400)
        self.assertEqual((path.read_text(), self.build_calls), ("cross = n\n", []))

    def test_restoring_a_copy_of_the_saves(self):
        work = self.state / "CUSA01715"
        save = work / "user/home/1000/save.bin"
        save.parent.mkdir(parents=True)
        save.write_bytes(b"old")
        name = play_game.copy_saves(work).name
        save.write_bytes(b"new")
        copies = self.state_now()["games"][0]["copies"]
        self.assertEqual([(copy["name"], copy["time"][:4]) for copy in copies], [(name, name[:4])])
        self.assertEqual(self.post("/api/restore", id="CUSA01715", name=name)[0], 200)
        self.assertEqual(save.read_bytes(), b"old")
        for wrong in ("../../elsewhere", "", None):
            self.assertEqual(self.post("/api/restore", id="CUSA01715", name=wrong)[0], 400)

    def test_building_an_engine_shows_progress_and_its_result(self):
        wanted = json.loads((ROOT / "config/image-aliasing.json").read_text(encoding="utf-8"))["expected_tree"]
        self.assertEqual(self.state_now()["build"]["engines"]["ps4"], dict(built=True, current=False))
        self.assertEqual(self.post("/api/build", kind="ps4")[0], 200)
        self.assertTrue(self.build_calls[0][-1].endswith("build-engine.bat"))
        build = self.state_now()["build"]
        self.assertEqual((build["running"], build["step"]), ("ps4", [12, 34]))
        self.assertIn("already being built", self.post("/api/build", kind="ps5")[1]["error"])
        self.assertIn("being built", self.post("/api/play", id="CUSA01715")[1]["error"])
        play_game.write_json(self.evidence, dict(status="aliasing_engine_built", patched_tree=wanted))
        self.build_done.set()
        build = self.finished_build()
        self.assertEqual((build["result"]["ok"], build["engines"]["ps4"]["current"]), (True, True))
        self.post("/api/dismiss")
        self.assertIsNone(self.state_now()["build"]["result"])
        self.assertEqual(self.post("/api/build", kind="calc")[0], 400)

    def finished_build(self):
        deadline = time.monotonic() + 10
        while self.builder.kind and time.monotonic() < deadline:
            time.sleep(0.01)
        return self.state_now()["build"]

    def test_a_failed_or_stopped_build_says_so(self):
        play_game.write_json(self.evidence, dict(status="aliasing_engine_built", patched_tree="older"))
        self.post("/api/build", kind="ps4")
        with self.builder.log("ps4").open("ab") as log:
            log.write(b"C:/x/file.cpp(3): error: something is wrong\nThe build stopped.\n")
        self.build_done.set()
        result = self.finished_build()["result"]
        self.assertFalse(result["ok"])
        self.assertIn("something is wrong", result["text"])
        self.build_done.clear()
        self.post("/api/build", kind="ps4")
        with mock.patch.object(game_app.subprocess, "run", side_effect=lambda *_, **__: self.build_done.set()) as run:
            self.assertEqual(self.post("/api/stop-build")[0], 200)
        self.assertEqual(run.call_args.args[0][:3], ["taskkill", "/PID", "1"])
        self.assertIn("was stopped", self.finished_build()["result"]["text"])

    def test_second_start_finds_the_open_app(self):
        (self.state).mkdir(exist_ok=True)
        address = f"http://127.0.0.1:{self.port}/open/{self.app.key}"
        play_game.write_json(self.state / "app.json", dict(url=address, code=self.app.code))
        self.assertEqual(game_app.already_open(self.state), address)
        # A copy from before an update is not used again, unless a game runs in it.
        play_game.write_json(self.state / "app.json", dict(url=address))
        self.assertIsNone(game_app.already_open(self.state))
        self.app.running = "CUSA01715"
        self.assertEqual(game_app.already_open(self.state), address)
        self.app.running = None
        self.app.code = "older"
        self.assertIn("app was updated", self.post("/api/play", id="CUSA01715")[1]["error"])
        for url in ("http://evil.example/open/x", f"http://127.0.0.1:{self.port}/open/old", None):
            play_game.write_json(self.state / "app.json", dict(url=url))
            self.assertIsNone(game_app.already_open(self.state))


if __name__ == "__main__":
    unittest.main()

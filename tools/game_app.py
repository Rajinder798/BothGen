# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""The app window: pick a game, press Play. play_game.py picks the engine and runs it.

The window is a page in Microsoft Edge's app mode, which Windows already has, served
by this program to this computer only. Every request needs a random key that only the
window gets, so other programs' web pages cannot start games or read anything.
"""
import argparse
import contextlib
from datetime import datetime
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import play_game

PAGE = Path(__file__).resolve().parent / "app"
STATE = play_game.STATE
GAMES = play_game.GAMES
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.css": ("app.css", "text/css; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/icon.svg": ("icon.svg", "image/svg+xml")}
ART = {"icon": ("icon0.png",), "back": ("pic1.png", "pic0.png")}
ENGINE_CHOICES = ("auto", "own", "fork")
DEFAULT_OPTIONS = dict(engine="auto", fps=None, fullscreen=False, frame_generation=False, upscaling=None,
                       sharpening=True)
IDLE_SECONDS = 180
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BUTTONS = dict(axis_left_y_minus="Left stick up", axis_left_y_plus="Left stick down", axis_left_x_minus="Left stick left",
               axis_left_x_plus="Left stick right", axis_right_y_minus="Right stick up",
               axis_right_y_plus="Right stick down", axis_right_x_minus="Right stick left",
               axis_right_x_plus="Right stick right", square="Square", triangle="Triangle", circle="Circle",
               cross="Cross", l1="L1", r1="R1", l2="L2", r2="R2", l3="L3", r3="R3", pad_up="D-pad up",
               pad_down="D-pad down", pad_left="D-pad left", pad_right="D-pad right", options="Options",
               touchpad_center="Touchpad")


# Key names of the engine's settings file that make sense for playing. Escape, F keys and the Windows
# keys keep their own meaning.
KEYS = {*"abcdefghijklmnopqrstuvwxyz0123456789", *(f"kp{n}" for n in range(10)), "kpperiod", "kpslash", "kpasterisk",
        "kpminus", "kpplus", "kpenter", "grave", "minus", "equals", "lbracket", "rbracket", "backslash", "semicolon",
        "apostrophe", "comma", "period", "slash", "backspace", "delete", "insert", "home", "end", "pgup", "pgdown",
        "tab", "capslock", "enter", "lshift", "rshift", "lctrl", "rctrl", "lalt", "ralt", "space", "up", "down",
        "left", "right"}
BUILDS = {"ps4": ("build-engine.bat", play_game.ENGINE_BUILD, "aliasing_engine_built"),
          "ps5": ("build-ps5-engine.bat", play_game.ROOT / "build/upstream/ps5-evidence/ps5-build.json",
                  "ps5_engine_built")}
if play_game.INSTALLED:
    BUILDS = {}  # The installed app brings its engine; there is no source here to build.


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Library:
    """Games in the project's games folder, and folders the owner added. Never changes a game."""

    def __init__(self, state=STATE, games=GAMES):
        self.state, self.games, self.file = state, games, state / "library.json"
        self.lock, self.cache, self.skipped = threading.Lock(), {}, []

    def saved(self):
        value = read_json(self.file, {})
        value = value if isinstance(value, dict) else {}
        return {key: [item for item in value.get(key) or [] if isinstance(item, str)] for key in ("added", "hidden")}

    def save(self, value):
        self.state.mkdir(parents=True, exist_ok=True)
        play_game.write_json(self.file, value)

    def folders(self):
        saved = self.saved()
        found = sorted(str(path) for path in self.games.iterdir() if path.is_dir()) if self.games.is_dir() else []
        return [folder for folder in dict.fromkeys(found + saved["added"]) if folder not in saved["hidden"]]

    def list(self):
        """One entry per title. Folders that cannot be played go in skipped, with the reason."""
        games, skipped = {}, []
        with self.lock:
            for folder in self.folders():
                with contextlib.suppress(OSError):
                    if folder not in self.cache:
                        try:
                            self.cache[folder] = play_game.inspect_game(Path(folder))
                        except play_game.PlayError as error:
                            skipped.append(dict(name=Path(folder).name, reason=str(error)))
                            continue
                    if Path(folder, "eboot.bin").is_file():
                        games.setdefault(self.cache[folder]["title_id"], self.cache[folder])
            self.skipped = skipped
        return games

    def add(self, folder):
        game = play_game.inspect_game(Path(folder))
        with self.lock:
            saved = self.saved()
            saved["hidden"] = [item for item in saved["hidden"] if item != game["folder"]]
            if game["folder"] not in saved["added"]:
                saved["added"].append(game["folder"])
            self.save(saved)
            self.cache[game["folder"]] = game
        return game["title_id"]

    def remove(self, game):
        with self.lock:
            saved = self.saved()
            saved["added"] = [item for item in saved["added"] if item != game["folder"]]
            saved["hidden"] = [*(item for item in saved["hidden"] if item != game["folder"]), game["folder"]]
            self.save(saved)


def engine_name(path):
    path = Path(path)
    if path == play_game.OWN_ENGINE:
        return "This project's engine"
    if path == play_game.PS5_ENGINE:
        return "KytyPS5"
    return "cuesta4's engine" if path.name.lower() == play_game.GOW3_ENGINE else "Standard shadPS4"


def choose_engine(game, choice):
    if game["platform"] == "PS4" and choice == "fork":
        return play_game.find_engine(str(play_game.ENGINES[0]))
    return play_game.find_engine(own=choice == "own", platform=game["platform"])


def key_binding(line):
    """The (button, key) of a line that binds one key; controller lines map a button to itself."""
    match = re.fullmatch(r"\s*(\w+)\s*=\s*(\w+)\s*", line.split("#")[0])
    if match and match[1] in BUTTONS and match[2] not in BUTTONS and match[2] != "back":
        return match[1], match[2]
    return None


def keyboard(path):
    """Keyboard bindings from the engine's own settings file."""
    keys = {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else ()
    for name, key in filter(None, map(key_binding, lines)):
        keys.setdefault(name, []).append(key)
    return [dict(id=name, button=BUTTONS[name], keys=keys[name]) for name in BUTTONS if name in keys]


def change_key(path, button, key):
    """Give a button one key. A button that loses its only key to it gets the old key in return."""
    if button not in BUTTONS or key not in KEYS:
        raise play_game.PlayError("That key cannot be used. Choose another one.")
    if not path.is_file():
        raise play_game.PlayError("Start the game once first. The engine then makes its list of keys.")
    original = path.with_name("default.original.ini")
    if not original.exists():
        shutil.copyfile(path, original)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    bindings = [key_binding(line) for line in lines]
    current = [bound for name, bound in filter(None, bindings) if name == button]
    others = {name for name, bound in filter(None, bindings) if bound == key and name != button}
    kept, placed = [], False
    for line, binding in zip(lines, bindings):
        if binding and binding[0] == button:
            if not placed:
                kept.append(f"{button} = {key}")
                placed = True
        elif not (binding and binding[1] == key):
            kept.append(line)
        elif sum(1 for item in bindings if item and item[0] == binding[0]) == 1 and current:
            kept.append(f"{binding[0]} = {current[0]}")
    if not placed:
        kept.append(f"{button} = {key}")
    temporary = path.with_name("default.new.ini")
    temporary.write_text("\n".join(kept) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return [BUTTONS[name] for name in BUTTONS if name in others]


def keys_changed(path):
    try:
        return path.read_bytes() != path.with_name("default.original.ini").read_bytes()
    except OSError:
        return False


def reset_keys(path):
    original = path.with_name("default.original.ini")
    if original.is_file():
        shutil.copyfile(original, path)


def copy_time(path):
    """When a copy of the saves was made, from its folder name."""
    try:
        return datetime.strptime(path.name.removeprefix("save-backup-")[:15], "%Y%m%d-%H%M%S").isoformat()
    except ValueError:
        return None


class Builder:
    """Builds an engine in the background with the same script as a double-click on its .bat file."""

    def __init__(self, state=STATE, start=subprocess.Popen):
        self.state, self.start = state, start
        self.lock, self.process, self.kind, self.stopped, self.result = threading.Lock(), None, None, False, None

    def log(self, kind):
        return self.state / f"build-{kind}.txt"

    def status(self, kind):
        """Whether an engine is built, and whether this project's source has moved on since."""
        value = read_json(BUILDS[kind][1], {})
        built = isinstance(value, dict) and value.get("status") == BUILDS[kind][2]
        if kind == "ps5":
            wanted = play_game.ps5_identity(read_json(play_game.ROOT / "config/ps5-engine.json", {}))
            return dict(built=play_game.PS5_ENGINE.is_file(), current=built and value.get("identity") == wanted)
        wanted = read_json(play_game.ROOT / "config/image-aliasing.json", {}).get("expected_tree")
        return dict(built=play_game.OWN_ENGINE.is_file(), current=built and value.get("patched_tree") == wanted)

    def snapshot(self):
        with self.lock:
            kind, result = self.kind, self.result
        step = None
        if kind:
            with contextlib.suppress(OSError), self.log(kind).open("rb") as stream:
                stream.seek(max(0, self.log(kind).stat().st_size - 4096))
                steps = re.findall(rb"^\[(\d+)/(\d+)\]", stream.read(), re.MULTILINE)
                step = [int(number) for number in steps[-1]] if steps else None
        return dict(running=kind, step=step, result=result,
                    engines={name: self.status(name) for name in BUILDS})

    def build(self, kind):
        if kind not in BUILDS:
            raise play_game.PlayError("Unknown engine.")
        script = play_game.ROOT / BUILDS[kind][0]
        with self.lock:
            if self.kind:
                raise play_game.PlayError("An engine is already being built.")
            self.state.mkdir(parents=True, exist_ok=True)
            with self.log(kind).open("wb") as output:
                # The script ends with "press any key"; without an input it goes on by itself.
                self.process = self.start(["cmd", "/c", str(script)], cwd=play_game.ROOT, stdin=subprocess.DEVNULL,
                                          stdout=output, stderr=subprocess.STDOUT,
                                          creationflags=NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            self.kind, self.stopped, self.result = kind, False, None
        threading.Thread(target=self.wait, args=(kind, self.process), daemon=True).start()

    def wait(self, kind, process):
        process.wait()
        with self.lock:
            stopped = self.stopped
        # The script always ends with success because of its last line, so ask the build's own record.
        if stopped:
            result = dict(kind=kind, ok=False, text="The build was stopped. Start it again to go on from there.")
        elif self.status(kind)["current"]:
            result = dict(kind=kind, ok=True, text="The engine is ready.")
        else:
            result = dict(kind=kind, ok=False, text=self.reason(kind))
        with self.lock:
            self.kind, self.process, self.result = None, None, result

    def reason(self, kind):
        lines = self.log(kind).read_text(encoding="utf-8", errors="replace").splitlines()
        errors = [line.strip() for line in lines if re.search(r"error[ :]|Error:|were not found|Missing ", line)]
        return " ".join(["The build did not finish.", *(line[:300] for line in errors[-1:]),
                         f"Details are in {self.log(kind)}."])

    def stop(self):
        with self.lock:
            process, self.stopped = self.process, True
        if process:
            # The compilers are children of children, so the whole tree has to go.
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)

    def dismiss(self):
        with self.lock:
            self.result = None


def last_played(state):
    try:
        return play_game.last_game(state)
    except play_game.PlayError:
        return None


def play_minutes(path, title_id):
    try:
        match = re.search(rf"^{title_id} (\d+):(\d\d):\d\d", path.read_text(encoding="utf-8"), re.MULTILINE)
    except OSError:
        return None
    return int(match[1]) * 60 + int(match[2]) if match else None


class App:
    def __init__(self, library=None, state=STATE, builder=None):
        self.library, self.state, self.builder = library or Library(state), state, builder or Builder(state)
        self.lock, self.running, self.message = threading.Lock(), None, None
        self.key, self.last_request, self.code = secrets.token_urlsafe(24), time.monotonic(), code_version()

    def options(self, title_id):
        saved = read_json(self.state / title_id / "app-options.json", {})
        saved = saved if isinstance(saved, dict) else {}
        return self.clean({**DEFAULT_OPTIONS, **{key: saved[key] for key in DEFAULT_OPTIONS if key in saved}})

    @staticmethod
    def clean(value):
        return dict(engine=value.get("engine") if value.get("engine") in ENGINE_CHOICES else "auto",
                    fps=value.get("fps") if value.get("fps") in (60, 120) else None,
                    fullscreen=value.get("fullscreen") is True,
                    frame_generation=value.get("frame_generation") is True,
                    upscaling=value.get("upscaling") if value.get("upscaling") in play_game.UPSCALING else None,
                    sharpening=value.get("sharpening") is not False)

    def describe(self, game):
        work, options = self.state / game["title_id"], self.options(game["title_id"])
        try:
            engine, problem = engine_name(choose_engine(game, options["engine"])), None
        except play_game.PlayError as error:
            engine, problem = None, str(error)
        run = read_json(work / "last-run.json", None)
        last = None
        if isinstance(run, dict) and "started_at" in run:
            last = {key: run.get(key) for key in ("started_at", "seconds", "crashed", "frame_rate", "gpu", "hints",
                                                  "frame_generation")}
            last["engine"] = engine_name(run.get("engine", ""))
        art = {name: any(Path(game["folder"], "sce_sys", item).is_file() for item in items) for name, items in ART.items()}
        choices = [dict(value="auto", label="Automatic")]
        if game["platform"] == "PS4":
            if play_game.OWN_ENGINE.is_file():
                choices.append(dict(value="own", label="This project's engine"))
            if play_game.ENGINES[0].is_file():
                choices.append(dict(value="fork", label="cuesta4's engine"))
        return dict(id=game["title_id"], title=game["title"], platform=game["platform"], version=game["version"],
                    folder=game["folder"], art=art, engine=engine, problem=problem, options=options,
                    engine_choices=choices, high_fps=game["title_id"] in play_game.GOW3_TITLES,
                    picture_sizes=play_game.picture_sizes(game), usual_upscaling=play_game.default_upscaling(),
                    minutes=play_minutes(work / "user/play_time.txt", game["title_id"]), last=last,
                    sessions=[{**item, "engine": engine_name(item.get("engine") or "")}
                              for item in play_game.sessions(work)[-50:]],
                    copies=[dict(name=path.name, time=copy_time(path)) for path in play_game.save_copies(work)],
                    keys_changed=keys_changed(work / "user/input_config/default.ini"),
                    controls=keyboard(work / "user/input_config/default.ini"))

    def snapshot(self):
        with self.lock:
            running, message = self.running, self.message
        games = [self.describe(game) for game in self.library.list().values()]
        return dict(games=games, skipped=self.library.skipped, running=running, message=message,
                    build=self.builder.snapshot(),
                    last_folder=last_played(self.state))

    def game(self, title_id):
        game = self.library.list().get(title_id)
        if game is None:
            raise play_game.PlayError("That game is no longer in the list.")
        return game

    def set_options(self, title_id, value):
        self.game(title_id)
        work = self.state / title_id
        work.mkdir(parents=True, exist_ok=True)
        play_game.write_json(work / "app-options.json", self.clean(value))

    def play(self, title_id):
        if code_version() != self.code:
            raise play_game.PlayError("The app was updated. Close this window and open the app again.")
        game = self.game(title_id)
        options = self.options(title_id)
        engine = choose_engine(game, options["engine"])
        with self.lock:
            if self.running:
                raise play_game.PlayError("A game is already running. Close it first.")
            if self.builder.kind:
                raise play_game.PlayError("An engine is being built. Wait until it is ready, or stop it.")
            self.running, self.message = title_id, None
        threading.Thread(target=self.run, args=(game, engine, options), daemon=True).start()

    def run(self, game, engine, options):
        def runner(command, **options):
            # Without a console of our own, Windows would open one for the engine.
            return subprocess.run(command, creationflags=NO_WINDOW, **options)

        message = None
        try:
            play_game.remember(self.state, game["folder"])
            if game["platform"] == "PS5":
                _, report = play_game.play_ps5(game, engine, self.state, options["fullscreen"], options["fps"], runner,
                                               extra_frames=options["frame_generation"],
                                               upscaling=options["upscaling"], sharpening=options["sharpening"])
            else:
                fps = options["fps"] if game["title_id"] in play_game.GOW3_TITLES else None
                _, report = play_game.play(game, engine, self.state, options["fullscreen"], fps=fps, runner=runner,
                                           extra_frames=options["frame_generation"])
            if report["crashed"]:
                message = " ".join(["The game stopped with an error.", *report["hints"]])
        except (play_game.PlayError, OSError, ValueError) as error:
            message = str(error)
        finally:
            with self.lock:
                self.running, self.message = None, message

    def open(self, title_id, what):
        places = dict(screenshots=self.state / title_id / "user/screenshots", report=self.state / title_id)
        self.game(title_id)
        if what not in places:
            raise play_game.PlayError("Unknown folder.")
        if not places[what].is_dir():
            raise play_game.PlayError("There is nothing there yet. Play the game first.")
        os.startfile(places[what])  # Opens the folder in Explorer.

    def pick(self):
        """Ask Windows for a folder in a separate process, because its dialog needs a main thread."""
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--pick-folder"], capture_output=True,
                                text=True, encoding="utf-8", creationflags=NO_WINDOW)
        if result.returncode:
            raise play_game.PlayError("Windows could not open the folder window. Put the game in the games folder instead.")
        folder = result.stdout.strip()
        return self.library.add(folder) if folder else None

    def dismiss(self):
        with self.lock:
            self.message = None
        self.builder.dismiss()

    def build(self, kind):
        with self.lock:
            if self.running:
                raise play_game.PlayError("Close the game first. Building needs the whole PC.")
            self.builder.build(kind)

    def change(self, title_id, action, *arguments):
        """Change files that the game reads or writes, which is only safe while no game runs."""
        self.game(title_id)
        with self.lock:
            if self.running:
                raise play_game.PlayError("Close the game first.")
            return action(self.state / title_id, *arguments)

    def set_key(self, title_id, button, key):
        moved = self.change(title_id, lambda work: change_key(work / "user/input_config/default.ini", button, key))
        return dict(moved=moved)

    def reset_keys(self, title_id):
        self.change(title_id, lambda work: reset_keys(work / "user/input_config/default.ini"))


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "ps4-runtime", ""

        def log_message(self, *_):
            pass

        def send(self, status, body=b"", kind="application/json; charset=utf-8", **headers):
            self.send_response(status)
            for name, value in {"Content-Type": kind, "Content-Length": len(body), "Cache-Control": "no-store",
                                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
                                **{key.replace("_", "-"): item for key, item in headers.items()}}.items():
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(body)

        def reply(self, value, status=HTTPStatus.OK):
            self.send(status, json.dumps(value).encode())

        def allowed(self):
            """Only this window: the right address, which stops DNS rebinding, and the key."""
            port = self.server.server_address[1]
            cookies = dict(item.strip().partition("=")[::2] for item in self.headers.get("Cookie", "").split(";"))
            return (self.headers.get("Host") == f"127.0.0.1:{port}" and
                    secrets.compare_digest(cookies.get("key", "").encode(), app.key.encode()))

        def do_GET(self):
            path = self.path
            if (path.startswith("/open/") and self.headers.get("Host") == f"127.0.0.1:{self.server.server_address[1]}" and
                    secrets.compare_digest(path[6:].encode(), app.key.encode())):
                return self.send(HTTPStatus.SEE_OTHER, Location="/",
                                 Set_Cookie=f"key={app.key}; Path=/; HttpOnly; SameSite=Strict")
            if not self.allowed():
                return self.send(HTTPStatus.FORBIDDEN)
            app.last_request = time.monotonic()
            if path in FILES:
                name, kind = FILES[path]
                return self.send(HTTPStatus.OK, (PAGE / name).read_bytes(), kind)
            if path == "/api/state":
                return self.reply(app.snapshot())
            match = re.fullmatch(r"/art/([A-Z]{4}\d{5})/(icon|back)", path)
            game = app.library.list().get(match[1]) if match else None
            for name in ART[match[2]] if game else ():
                file = Path(game["folder"], "sce_sys", name)
                if file.is_file():
                    return self.send(HTTPStatus.OK, file.read_bytes(), "image/png", Cache_Control="max-age=3600")
            return self.send(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            # A page elsewhere cannot send this content type without permission, which is never given.
            if not self.allowed() or self.headers.get("Content-Type") != "application/json":
                return self.send(HTTPStatus.FORBIDDEN)
            app.last_request = time.monotonic()
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= 10_000:
                    raise ValueError("Request is too large.")
                value = json.loads(self.rfile.read(length) or b"{}")
                title_id = value.get("id", "")
                result = {"/api/play": lambda: app.play(title_id),
                          "/api/options": lambda: app.set_options(title_id, value.get("options") or {}),
                          "/api/open": lambda: app.open(title_id, value.get("what")),
                          "/api/remove": lambda: app.library.remove(app.game(title_id)),
                          "/api/build": lambda: app.build(value.get("kind")), "/api/stop-build": app.builder.stop,
                          "/api/key": lambda: app.set_key(title_id, value.get("button"), value.get("key")),
                          "/api/reset-keys": lambda: app.reset_keys(title_id),
                          "/api/restore": lambda: app.change(title_id, play_game.restore_saves, value.get("name")),
                          "/api/dismiss": app.dismiss, "/api/add": app.pick}[self.path]()
                self.reply(dict(ok=True, id=result))
            except KeyError:
                self.reply(dict(ok=False, error="Unknown action."), HTTPStatus.NOT_FOUND)
            except (play_game.PlayError, OSError, ValueError, AttributeError, TypeError) as error:
                self.reply(dict(ok=False, error=str(error)), HTTPStatus.BAD_REQUEST)

    return Handler


def find_browser():
    folders = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    for product in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
        for folder in filter(None, folders):
            if (Path(folder) / product).is_file():
                return str(Path(folder) / product)
    return None


def open_window(url, state=STATE):
    browser = find_browser()
    if not browser:
        webbrowser.open(url)
        return None
    # A profile of its own keeps the window apart from the owner's tabs, sign-ins and history.
    # Drawing it without the graphics card leaves all video memory to the game.
    return subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={state / 'app-window'}",
                             "--window-size=1240,820", "--disable-gpu", "--no-first-run", "--no-default-browser-check"])


def pick_folder():
    import folder_dialog
    sys.stdout.reconfigure(encoding="utf-8")
    print(folder_dialog.choose("Choose a PS4 or PS5 game folder") or "")


def code_version():
    """Changes with the app's own files. A copy that is still running from before would keep using old ones."""
    digest = hashlib.sha256()
    for path in (Path(__file__), Path(play_game.__file__), *sorted(PAGE.iterdir())):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def already_open(state):
    """The address of an app that is still running, so a second start shows its window."""
    saved = read_json(state / "app.json", {})
    url = saved.get("url")
    if not isinstance(url, str) or not re.fullmatch(r"http://127\.0\.0\.1:\d+/open/[\w-]+", url):
        return None
    with contextlib.suppress(OSError):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())
        with opener.open(url, timeout=2) as response:
            if response.status != 200:
                return None
        if saved.get("code") == code_version():
            return url
        # An older copy: leave it alone only while it runs a game or builds an engine.
        with opener.open(url.split("/open/")[0] + "/api/state", timeout=10) as response:
            now = json.loads(response.read())
        if now.get("running") or (now.get("build") or {}).get("running"):
            return url
    return None


def main():
    parser = argparse.ArgumentParser(description="Open the BothGen app window.")
    parser.add_argument("--pick-folder", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-window", action="store_true", help="only print the address, for development")
    args = parser.parse_args()
    if args.pick_folder:
        return pick_folder()
    if play_game.LINKED and not play_game.LINKED.is_dir():
        raise play_game.PlayError(f"Your games and saves should be in {play_game.LINKED}, but that folder is not there. "
                                  "Put it back, or run the BothGen setup again to choose another place.")
    STATE.mkdir(parents=True, exist_ok=True)
    if url := already_open(STATE):
        open_window(url)
        return None
    app = App()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(app))
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_address[1]}/open/{app.key}"
    play_game.write_json(STATE / "app.json", dict(url=url, code=app.code))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if args.no_window:
        print(url, flush=True)
        window = None
    else:
        window = open_window(url)
    opened = time.monotonic()
    while True:
        time.sleep(1)
        closed = window is not None and window.poll() is not None
        if closed and time.monotonic() - opened < 10:
            window = None  # It handed the page to a browser that was already running.
            continue
        # The page asks for news every 2 seconds, less often while it is minimised.
        quiet = time.monotonic() - app.last_request
        if not app.running and not app.builder.kind and not args.no_window and quiet > (10 if closed else IDLE_SECONDS):
            break
    server.shutdown()
    return None


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # Started without a console, so a failure must be shown.
        import traceback
        # A linked data folder that is gone must not be made again, empty.
        place = Path(os.environ["LOCALAPPDATA"], "ps4-runtime") if play_game.INSTALLED else STATE
        place.mkdir(parents=True, exist_ok=True)
        (place / "app-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"The app could not start:\n{error}\n\nDetails: {place / 'app-error.txt'}",
                                             "BothGen", 0x10)
        raise

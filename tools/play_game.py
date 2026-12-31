# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Run a real PS4 or PS5 game folder on a locally built engine.

The game's own metadata decides: param.sfo is PS4 and runs on shadPS4, param.json
is PS5 and runs on KytyPS5, a separate program. The engines share nothing.

Separate from ps4_launch.py, which only runs reviewed homebrew under a strict
import audit. That audit stops a program at its first unimplemented import, so
no commercial game can pass it. This command starts the same engine without the
audit: missing functions become logged stubs, as in ordinary shadPS4.

It never decrypts, downloads or changes game files, and it proves nothing about
compatibility: read the run report and judge the game on screen.
"""
import argparse
import contextlib
import ctypes
from datetime import datetime, timezone
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import statistics
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ElementTree

import code_samples
import psf



def installed_places(root, local):
    """Where the installed app keeps games and saves: apart from the program, so removing it keeps them.

    data-folder.txt, written by the installer, points to a project folder that already has them.
    """
    data = Path(local) / "ps4-runtime"
    try:
        project = Path((data / "data-folder.txt").read_text(encoding="utf-16").strip())
    except (OSError, UnicodeError):
        return data / "play", data / "games", None
    return project / "build/play", project / "games", project


ROOT = Path(__file__).resolve().parents[1]
INSTALLED = (ROOT / "installed.json").is_file()  # Made by tools/build_installer.py.
if INSTALLED:
    STATE, GAMES, LINKED = installed_places(ROOT, os.environ["LOCALAPPDATA"])
else:
    STATE, GAMES, LINKED = ROOT / "build/play", ROOT / "games", None
LAST_GAME = "last-game.json"
PROFILE = "PS4_RUNTIME_PROFILE"
ENGINE_BUILD = ROOT / ("engine/aliasing-build.json" if INSTALLED else "build/upstream/aliasing-evidence/aliasing-build.json")
HISTORY, SAVE_COPIES = "history.jsonl", "save-copies"
KEEP_SAVE_COPIES = 20
KEEP_LOGS = 5
# An engine dropped into build/play/engine wins over the project's builds.
GOW3_ENGINE = "shadps4-eltutz.exe"
# For --own. Never replaced by another engine: a comparison must use the one asked for.
OWN_ENGINE = ROOT / ("engine/shadPS4.exe" if INSTALLED else "build/upstream/windows-x64-aliasing/shadPS4.exe")
PS5_ENGINE = ROOT / ("engine-ps5/kyty_emulator.exe" if INSTALLED else "build/upstream/windows-x64-ps5/kyty_emulator.exe")
ENGINES = (STATE / "engine" / GOW3_ENGINE,
           STATE / "engine/shadPS4.exe",
           *([OWN_ENGINE] if INSTALLED else
             [ROOT / "build/upstream/windows-x64-strict/shadPS4.exe",
              ROOT / "build/upstream/windows-x64-release-candidate/shadPS4.exe"]))
SELF_MAGIC, ELF_MAGIC = b"\x4f\x15\x3d\x1d", b"\x7fELF"
PS5_SELF_MAGIC = b"\x54\x14\xf5\xee"
PS5_BUILD = ROOT / ("engine-ps5/ps5-build.json" if INSTALLED else "build/upstream/ps5-evidence/ps5-build.json")
# The PS5 engine's own settings, next to it, and the player's, which win, in the game's folder.
PS5_PRESET, PS5_OWN_SETTINGS = "u59-preset.json", "ps5-settings.json"
# Take the console's memory as the game uses it, not all at once: a 16 GB PC may not have it to give.
PS5_MEMORY = {"KYTY_GUEST_BACKING_LAZY_COMMIT": "1", "KYTY_GUEST_BACKING_LAZY_ZERO": "1"}
# For cards with less memory than this. Astro Bot filled 4 GB in its first cutscene and stopped. These leave
# out the two largest sizes of big textures and keep upload space and spare memory small.
PS5_SMALL_CARD_MB = 7000
PS5_SMALL_CARD = {"KYTY_TEXTURE_REDUCE": "2", "KYTY_VMA_BLOCK_MB": "64", "KYTY_TEXTURE_STAGING_REBAR": "0",
                  "KYTY_NATIVE_IMAGE_POOL_MB": "128", "KYTY_TILER_SCRATCH_POOL_MB": "64",
                  # In Astro Bot 700 MB of pictures the game had stopped using stayed on the card.
                  # Most of them had lost a part of their memory to newer ones: this project's patch frees those too.
                  "KYTY_VRAM_GC_FIX": "1", "KYTY_VRAM_GC_PARTIAL": "1"}
# Changes to one version of a game in memory, for the same cards. The game's files stay as they are.
PS5_PATCHES = ROOT / "config/ps5-patches"
PS5_CHANGES = "ps5-game-changes.json"  # The changes for the chosen upscaling, as the engine gets them
UPSCALING = ("off", "quality", "balanced", "performance")
SHARPEN = "50"  # Percent. In pictures of Astro Bot made smaller and enlarged again, the closest to the original.
PS5_FRAMES, PS5_VIDEO_MEMORY = "ps5-frames.csv", "ps5-video-memory.txt"
# For development: ways to set the engine that take turns while the game runs, to find the fastest.
PS5_SPEED_TEST, PS5_LIVE = "ps5-speed-test.json", "ps5-live.txt"
EXTRA_FRAMES = "EXTRA_FRAMES"  # In a way of the speed test: 0 for none from frame generation

BASE_CONFIG = {
    "General": {"show_fps_counter": True},
    "Log": {"filter": "*:info", "sync": True},
    "GPU": {"window_width": 1280, "window_height": 720},
    "Vulkan": {"pipeline_cache_enabled": True},
}
# God of War III needs GPU results copied back or its textures corrupt. Reported
# in shadps4-game-compatibility issue 691; 1 is the engine's "Relaxed" mode.
GOW3 = {"General": {"extra_dmem_in_mbytes": 0},
        "GPU": {"readbacks_mode": 1, "readback_linear_images_enabled": True, "vblank_frequency": 60}}
# cuesta4's shadPS4-eltutz fork syncs the images behind the game's exposure, which
# ordinary shadPS4 leaves blown out. These are its README's God of War III values.
GOW3_FORK = {"General": {"extra_dmem_in_mbytes": 2048},
             "GPU": {"readbacks_mode": 0, "readback_linear_images_enabled": True, "vblank_frequency": 60,
                     "present_mode": "Mailbox", "enable_reflex": True},
             "Vulkan": {"async_shader_recompiling": True, "gpu_frames_ahead": 2}}
# This project's engine with both layers. The texture patch replaces readbacks, which
# stop the game; it needs the extra memory.
GOW3_OWN = {"General": {"extra_dmem_in_mbytes": 2048},
            "GPU": {"readbacks_mode": 0, "readback_linear_images_enabled": True, "vblank_frequency": 60,
                    "present_mode": "Mailbox"}}
GOW3_TITLES = ("CUSA01715", "CUSA01623")
PATCH_FILE = "God_of_War_III_Remastered.xml"
TEXTURE_FIX, FAST = "Bug Fix - Texture Corruption Fix", "Frame Rate Patch - 120 FPS"
SKIPS = ("Skip Intro", "Skip Any Video With X Button")

# This project's engine takes memory when the game uses it, about 6 GB for God of War III. The others ask for all of
# the console's memory at once: 7936 + 512 MB, and 2048 MB more with cuesta4's settings.
NO_MEMORY = re.compile("Insufficient system resources|No memory for the game")
MEMORY_GB = dict(own=6, eltutz=10.3, standard=8.3)
PROBLEMS = (
    ("Device lost", "The graphics driver reset. Update the NVIDIA driver, then try --reset-config."),
    ("Failed to load game's eboot.bin", "The engine could not read the game's main program."),
    ("out of memory", "Memory ran out. Close other programs and raise the Windows page file size."),
    ("OutOfDeviceMemory", "Video memory ran out. Close other programs that use the GPU."),
    ("Assertion Failed", "The engine hit something it does not support yet."),
    ("Unreachable code", "The engine hit something it does not support yet."),
)


class PlayError(Exception):
    pass


def check_executable(path, magics=(SELF_MAGIC,)):
    """Refuse retail-encrypted or damaged programs before the engine crashes on them."""
    with path.open("rb") as stream:
        head = stream.read(8192)
    if head[:4] == ELF_MAGIC:
        return "elf"
    if len(head) < 32 or head[:4] not in magics:
        raise PlayError(f"{path.name} is not a PlayStation program.")
    count = struct.unpack_from("<H", head, 24)[0]
    elf = 32 + 32 * count
    if not count or elf + 4 > len(head):
        raise PlayError(f"{path.name} has a damaged header.")
    flags = [struct.unpack_from("<Q", head, 32 + 32 * i)[0] for i in range(count)]
    if any(value & 2 for value in flags) or head[elf:elf + 4] != ELF_MAGIC:
        raise PlayError(f"{path.name} is still encrypted. The engine needs a decrypted dump of your own copy.")
    return "self"


def inspect_ps5(folder):
    program = folder / "eboot.bin"
    if not program.is_file():
        raise PlayError(f"{folder} is not a complete game folder; missing: eboot.bin")
    try:
        info = json.loads((folder / "sce_sys/param.json").read_text(encoding="utf-8-sig"))
        title_id = info["titleId"]
    except (ValueError, KeyError, TypeError) as error:
        raise PlayError(f"param.json cannot be read: {error}") from error
    if not isinstance(title_id, str) or not re.fullmatch(r"[A-Z]{4}[0-9]{5}", title_id):
        raise PlayError("param.json has no valid title ID.")
    names = info.get("localizedParameters")
    names = names if isinstance(names, dict) else {}
    local = names.get(names.get("defaultLanguage"))
    title = local.get("titleName") if isinstance(local, dict) else None
    check_executable(program, (SELF_MAGIC, PS5_SELF_MAGIC))
    return dict(platform="PS5", folder=str(folder), title_id=title_id, title=str(title or title_id),
                version=str(info.get("contentVersion", "?")), update=None)


def inspect_game(folder):
    folder = Path(folder).expanduser().resolve()
    if folder.name.lower() == "eboot.bin":
        folder = folder.parent
    if (folder / "sce_sys/param.json").is_file():
        return inspect_ps5(folder)
    program, metadata = folder / "eboot.bin", folder / "sce_sys/param.sfo"
    missing = [str(item.relative_to(folder)) for item in (program, metadata) if not item.is_file()]
    if missing:
        raise PlayError(f"{folder} is not a complete game folder; missing: {', '.join(missing)}")
    try:
        info = psf.read(metadata.read_bytes())
    except (ValueError, UnicodeDecodeError) as error:
        raise PlayError(f"param.sfo cannot be read: {error}") from error
    title_id = info.get("TITLE_ID", "")
    if not isinstance(title_id, str) or not re.fullmatch(r"[A-Z]{4}[0-9]{5}", title_id):
        raise PlayError("param.sfo has no valid title ID.")
    # The engine overlays a sibling -UPDATE or -patch folder and runs its eboot.
    update = next((folder.with_name(folder.name + suffix) for suffix in ("-UPDATE", "-patch")
                   if folder.with_name(folder.name + suffix).is_dir()), None)
    check_executable(program)
    if update and (update / "eboot.bin").is_file():
        check_executable(update / "eboot.bin")
    return dict(platform="PS4", folder=str(folder), title_id=title_id, title=str(info.get("TITLE", title_id)),
                version=str(info.get("APP_VER", "?")), update=str(update) if update else None)


def find_engine(chosen=None, own=False, platform="PS4"):
    if chosen:
        engine = Path(chosen).expanduser().resolve()
        if not engine.is_file():
            raise PlayError(f"Engine not found: {engine}")
        return engine
    if platform == "PS5":
        if INSTALLED and not PS5_ENGINE.is_file():
            raise PlayError("This is a PS5 game, and this version of the app cannot play those yet.")
        if not PS5_ENGINE.is_file():
            raise PlayError("This is a PS5 game and the PS5 engine is not built yet. Run build-ps5-engine.bat "
                            "and wait for 'PS5 engine built', then try again.")
        return PS5_ENGINE
    if own:
        if INSTALLED and not OWN_ENGINE.is_file():
            raise PlayError("The engine is missing. Run the BothGen setup again.")
        if not OWN_ENGINE.is_file():
            raise PlayError("The new engine is not built yet. Run build-engine.bat and wait for "
                            "'Engine built', then try again.")
        return OWN_ENGINE
    for engine in ENGINES:
        if engine.is_file():
            return engine
    if INSTALLED:
        raise PlayError("The engine is missing. Run the BothGen setup again.")
    raise PlayError("No engine found. Build it with build-engine.bat, or put shadPS4.exe "
                    f"(with any files it came with) in {STATE / 'engine'}")


def profile_for(engine, title_id):
    if title_id not in GOW3_TITLES:
        return "standard"
    if engine.name.lower() == GOW3_ENGINE:
        return "eltutz"
    return "own" if engine.resolve() == OWN_ENGINE.resolve() else "standard"


def cache_owner(profile):
    # Both are builds of the same engine revision, so compiled shaders carry over.
    return "standard" if profile == "own" else profile


def merge(config, changes):
    for section, values in changes.items():
        if not isinstance(config.get(section), dict):
            config[section] = {}
        config[section].update(values)
    return config


def tuned(title_id, profile):
    if title_id not in GOW3_TITLES:
        return {}
    return {"eltutz": GOW3_FORK, "own": GOW3_OWN}.get(profile, GOW3)


def default_config(title_id, profile="standard"):
    return merge(merge({}, BASE_CONFIG), tuned(title_id, profile))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def same_files(first, second):
    """Whether two folders hold the same files with the same contents."""
    compared = filecmp.dircmp(first, second, ignore=[])
    if compared.left_only or compared.right_only or compared.funny_files:
        return False
    _, different, unreadable = filecmp.cmpfiles(first, second, compared.common_files, shallow=False)
    return not different and not unreadable and all(
        same_files(Path(first) / name, Path(second) / name) for name in compared.common_dirs)


def save_copies(work):
    """Copies of the saves, newest first: those made before a session and before an engine change."""
    found = [*(work / SAVE_COPIES).glob("20*"), *work.glob("save-backup-20*")]
    return sorted((path for path in found if path.is_dir()), key=lambda path: path.name.removeprefix("save-backup-"),
                  reverse=True)


def copy_saves(work):
    """Copy the saves unless the newest copy already holds the same. Old session copies are removed."""
    recover_saves(work)
    saves = work / "user/home"
    if not saves.is_dir() or not any(path.is_file() for path in saves.rglob("*")):
        return None
    copies = save_copies(work)
    if copies and same_files(saves, copies[0]):
        return None
    folder = work / SAVE_COPIES
    folder.mkdir(exist_ok=True)
    target = folder / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    partial = folder / f"partial-{target.name}"
    shutil.copytree(saves, partial)
    os.replace(partial, target)  # A copy that was interrupted never looks complete.
    for old in sorted(folder.glob("20*"), reverse=True)[KEEP_SAVE_COPIES:]:
        shutil.rmtree(old, ignore_errors=True)
    return target


def restore_saves(work, name):
    """Put a copy back. The saves of right now are copied first, so this can be undone."""
    source = next((path for path in save_copies(work) if path.name == name), None)
    if source is None:
        raise PlayError("That copy of your saves is no longer there.")
    recover_saves(work)
    saves, incoming, outgoing = (work / "user" / name for name in ("home", "home.incoming", "home.outgoing"))
    for leftover in (incoming, outgoing):
        if leftover.exists():
            shutil.rmtree(leftover)
    # Copy the wanted one before making room for a new copy, which could remove it.
    shutil.copytree(source, incoming)
    copy_saves(work)
    if saves.exists():
        os.replace(saves, outgoing)
    try:
        os.replace(incoming, saves)
    finally:
        recover_saves(work)
    shutil.rmtree(outgoing, ignore_errors=True)


def recover_saves(work):
    """Undo a restore that stopped halfway, for example because the PC went off."""
    saves, outgoing = work / "user/home", work / "user/home.outgoing"
    if outgoing.is_dir() and not saves.exists():
        os.replace(outgoing, saves)


def engine_build():
    """The source version of this project's engine that is built, or None."""
    try:
        value = json.loads(ENGINE_BUILD.read_text(encoding="utf-8"))
        return value["patched_tree"] if value["status"] == "aliasing_engine_built" and OWN_ENGINE.is_file() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ps5_identity(contract):
    """What a PS5 engine is made from; a change means that a newer one can be built."""
    parts = {key: contract.get(key) for key in ("revision", "patches", "cmake_options", "compiler", "profile")}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def ps5_build():
    """The source version of the PS5 engine that is built, or None."""
    try:
        value = json.loads(PS5_BUILD.read_text(encoding="utf-8"))
        if value["status"] != "ps5_engine_built" or not PS5_ENGINE.is_file():
            return None
        return f"{value['revision']}+{value['identity'][:12]}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


def session(report):
    """The few numbers of a run that are worth keeping."""
    rate = report.get("frame_rate") or {}
    return dict(started_at=report["started_at"], seconds=report["seconds"], engine=report["engine"],
                build=report.get("build"), fps=rate.get("average"), slowest=rate.get("worst_10_seconds"),
                freezes=rate.get("freezes"), crashed=report["crashed"],
                shown=(report.get("frame_generation") or {}).get("shown_fps"))


def sessions(work):
    """Every finished run, oldest first."""
    try:
        lines = (work / HISTORY).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    found = []
    for line in lines:
        with contextlib.suppress(ValueError):  # A line cut short by a power loss is skipped.
            value = json.loads(line)
            if isinstance(value, dict) and "started_at" in value:
                found.append(value)
    return found


def finish(work, report):
    """Write the report of a run and add it to the history."""
    hint = (report.get("frame_generation") or {}).get("hint")
    if hint:
        report["hints"] = [*report["hints"], hint]
    if not (work / HISTORY).exists():
        with contextlib.suppress(OSError, ValueError, KeyError):  # Keep the run from before there was a history.
            before = json.loads((work / "last-run.json").read_text(encoding="utf-8"))
            (work / HISTORY).write_text(json.dumps(session(before)) + "\n", encoding="utf-8")
    write_json(work / "last-run.json", report)
    with (work / HISTORY).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(session(report)) + "\n")
    return work / "last-run.json", report


def prepare(state, title_id, reset=False, profile="standard"):
    """One persistent folder per title, so saves and compiled shaders survive."""
    work = state / title_id
    user = work / "user"
    user.mkdir(parents=True, exist_ok=True)
    config, marker = user / "config.json", work / "profile.txt"
    previous = marker.read_text(encoding="utf-8").strip() if marker.is_file() else "standard"
    if reset and config.exists():
        os.replace(config, user / "config.previous.json")
    if previous != profile:
        # Another engine: keep a copy of the saves, give it its own shader cache,
        # and change only the settings this launcher owns.
        saves = user / "home"
        if saves.is_dir():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            shutil.copytree(saves, work / f"save-backup-{stamp}")
        old, new = cache_owner(previous), cache_owner(profile)
        cache, parked = user / "cache", user / f"cache.{old}"
        if old != new and cache.is_dir() and not parked.exists():
            os.replace(cache, parked)
        if (user / f"cache.{new}").is_dir() and not cache.exists():
            os.replace(user / f"cache.{new}", cache)
        if config.exists():
            try:
                current = json.loads(config.read_text(encoding="utf-8"))
                if not isinstance(current, dict):
                    raise ValueError("not an object")
            except ValueError as error:
                raise PlayError("user/config.json is damaged; run again with --reset-config") from error
            shutil.copyfile(config, user / "config.previous.json")
            write_json(config, merge(current, tuned(title_id, profile)))
        marker.write_text(profile + "\n", encoding="utf-8")
    if not config.exists():
        write_json(config, default_config(title_id, profile))
    return work


def enable_patches(source, destination, version, fps):
    """Write a copy of the fork's patch file with only the wanted patches enabled."""
    if source.stat().st_size > 4 << 20:
        raise PlayError(f"{source.name} is too large to be the patch file.")
    try:
        tree = ElementTree.parse(source)
    except ElementTree.ParseError as error:
        raise PlayError(f"{source.name} cannot be read. Download it again as a raw file.") from error
    wanted = {TEXTURE_FIX, *SKIPS} | ({FAST} if fps == 120 else set())
    enabled = []
    for item in tree.getroot().iter("Metadata"):
        match = item.get("Name") in wanted and item.get("AppVer") == version
        item.set("isEnabled", "true" if match else "false")
        if match:
            enabled.append(item.get("Name"))
    if TEXTURE_FIX not in enabled or (fps == 120 and FAST not in enabled):
        raise PlayError(f"{source.name} has no texture or 120 FPS patch for version {version}.")
    tree.write(destination, encoding="utf-8", xml_declaration=True)
    return enabled


FRAME_RATE = re.compile(r"Frame rate: ([\d.]+) average, ([\d.]+) 1% low, longest (\d+) ms, (\d+) slow; "
                        r"(\d+) frames in ([\d.]+) s, at (\d+) s")


GRAPHICS_THREAD = re.compile(r"Graphics thread: (\d+)% busy, waited (\d+)% for the game, (\d+)% for the "
                             r"graphics card, (\d+)% for the display, at (\d+) s")


def graphics_thread(text, timeline):
    """What the graphics thread did in the slow windows: the next thing to speed up."""
    fps = {row["at_seconds"]: row["average"] for row in timeline}
    rows = [tuple(map(int, row)) for row in GRAPHICS_THREAD.findall(text)]
    slow = [row for row in rows if fps.get(row[4], 60) < 55]
    names = ("busy", "waiting_for_game", "waiting_for_graphics_card", "waiting_for_display")
    return dict(windows=len(rows), slow_windows=len(slow),
                slow_percent={name: round(statistics.mean(row[i] for row in slow)) for i, name in enumerate(names)}
                if slow else None)


def frame_rate(text):
    """Totals from the engine's 10-second lines; None for an engine that does not write them."""
    rows = [tuple(map(float, row)) for row in FRAME_RATE.findall(text)]
    if not rows:
        return None
    freezes = [(int(at), int(ms)) for ms, at in
               re.findall(r"Frame freeze: no new frame for (\d+) ms, at (\d+) s", text)]
    return dict(average=round(sum(row[4] for row in rows) / sum(row[5] for row in rows), 1),
                worst_10_seconds=min(row[0] for row in rows),
                median_1_percent_low=round(statistics.median(row[1] for row in rows), 1),
                longest_frame_ms=int(max(row[2] for row in rows)),
                freezes=len(freezes), worst_freezes=[dict(at_seconds=at, ms=ms) for at, ms in
                                                     sorted(freezes, key=lambda item: -item[1])[:10]],
                timeline=[dict(at_seconds=int(row[6]), average=row[0], low=row[1], longest_ms=int(row[2]))
                          for row in rows])


def summarize(log_path):
    """Reduce an engine log to what a bug report needs."""
    result = dict(log=str(log_path), log_found=log_path.is_file(), hints=[], errors=[],
                  stubs_called=[], alias_copies=0, stalls={}, frame_rate=None, missing_modules=[], last_lines=[])
    if not result["log_found"]:
        return result
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    result["hints"] = list(dict.fromkeys(hint for needle, hint in PROBLEMS if needle.lower() in text.lower()))
    critical = [i for i, line in enumerate(lines) if "<Critical>" in line]
    # Assertion text is on the lines after its header.
    result["no_memory"] = bool(NO_MEMORY.search(text))
    used = re.findall(r"Game memory in use: (\d+) MB", text)
    result["game_memory_mb"] = int(used[-1]) if used else None
    result["errors"] = [" | ".join(part.strip() for part in lines[i:i + 3]) for i in critical[-10:]]
    result["stubs_called"] = sorted(set(re.findall(r"Stub: (\S+) \(nid", text)))
    # Logged by the image-aliasing engine, at most 32 times per run.
    result["alias_copies"] = len(re.findall(r"Alias copy \d+: address=", text))
    # Logged by the background-pipeline layer: shader work the game had to wait for.
    stalls = [int(value) for value in re.findall(r"Stall: .* took (\d+) ms", text)]
    result["stalls"] = dict(count=len(stalls), total_ms=sum(stalls), longest_ms=max(stalls, default=0))
    result["frame_rate"] = frame_rate(text)
    if result["frame_rate"]:
        result["graphics_thread"] = graphics_thread(text, result["frame_rate"]["timeline"])
    result["missing_modules"] = sorted(set(re.findall(r"No HLE available for (\S+) module", text)))
    result["last_lines"] = lines[-25:]
    return result


def memory():
    """What Windows can still give to programs, in GB; None elsewhere."""
    if sys.platform != "win32":
        return None

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                    *((name, ctypes.c_ulonglong) for name in ("memory", "memory_free", "limit", "limit_free",
                                                              "address", "address_free", "extended"))]

    status = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return {name: round(getattr(status, name) / 2**30, 1) for name in ("memory", "memory_free", "limit", "limit_free")}


def biggest_programs(command=None):
    """The programs that hold the most memory, largest first, as (name, GB)."""
    script = ("Get-Process | Group-Object ProcessName | ForEach-Object { $_.Name + '|' + "
              # A virtual machine shows its memory only in the second figure.
              "($_.Group | ForEach-Object { [Math]::Max($_.PrivateMemorySize64, $_.WorkingSet64) } | "
              "Measure-Object -Sum).Sum }")
    try:
        text = subprocess.run(command or ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = [(name, round(int(size) / 2**30, 1)) for name, size in re.findall(r"^(.+)\|(\d+)\s*$", text, re.MULTILINE)]
    return sorted((item for item in found if item[1] >= 0.3), key=lambda item: -item[1])[:5]


def explain_no_memory(needed, seconds, free, programs):
    if seconds > 60:
        parts = ["The game stopped, because Windows had no memory left for it."]
    else:
        parts = [f"The game did not start, because Windows could not give it the memory it needs, about {needed:g} GB."]
    if free:
        parts.append(f"{free['limit_free']:g} GB were free before the start.")
    if programs:
        parts.append("The most is used by " + ", ".join(f"{name} ({size:g} GB)" for name, size in programs) + ".")
    parts.append("Close what you do not need and press Play again. If it stays, restart the PC.")
    return " ".join(parts)


# A Vulkan layer from tools/build_framegen.py. The Vulkan loader puts it between an engine and the
# graphics driver, so it works the same for the PS4 and the PS5 engine.
FRAME_GENERATION = ROOT / ("framegen" if INSTALLED else "build/framegen")
FRAME_GENERATION_LAYER = "VK_LAYER_PS4RUNTIME_frame_generation"
FRAME_GENERATION_LOG = "frame-generation.txt"
FRAME_GENERATION_SWITCH = "frame-generation-switch.txt"  # 0 stops the extra frames while a game runs
GENERATED = re.compile(r"([\d.]+) frames a second from the game, ([\d.]+) shown, (\d+) made, ([\d.]+) ms each, "
                       r"(\d+) new scenes, in ([\d.]+) s")


@contextlib.contextmanager
def environment(changes):
    """Variables for the program started inside, None for none; the ones from before come back after it."""
    before = {name: os.environ.get(name) for name in changes}

    def apply(values):
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    try:
        apply(changes)
        yield
    finally:
        apply(before)


@contextlib.contextmanager
def frame_generation(work, wanted):
    """Settings for the engine started inside; the ones from before come back after it."""
    log = work / FRAME_GENERATION_LOG
    log.unlink(missing_ok=True)
    if not wanted:
        yield
        return
    if not all((FRAME_GENERATION / name).is_file() for name in ("frame_generation.dll", "frame_generation.json")):
        raise PlayError("The frame generation files are missing. Turn it off in the game's settings, or run "
                        "tools/build_framegen.py.")

    def together(name, value):
        return value + os.pathsep + os.environ[name] if os.environ.get(name) else value

    with environment(dict(VK_LAYER_PATH=together("VK_LAYER_PATH", str(FRAME_GENERATION)),
                          VK_INSTANCE_LAYERS=together("VK_INSTANCE_LAYERS", FRAME_GENERATION_LAYER),
                          PS4_RUNTIME_FRAMEGEN_LOG=str(log),
                          PS4_RUNTIME_FRAMEGEN_SWITCH=str(work / FRAME_GENERATION_SWITCH))):
        yield


def summarize_frame_generation(work, wanted):
    """What the layer noted, and one sentence if the player got nothing from it."""
    if not wanted:
        return None
    try:
        text = (work / FRAME_GENERATION_LOG).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return dict(loaded=False, hint="Frame generation did not start. Windows ignores it when the app runs as "
                                       "administrator, so open the app normally.")
    rows = [tuple(map(float, row)) for row in GENERATED.findall(text)]
    seconds, made = sum(row[5] for row in rows), int(sum(row[2] for row in rows))
    result = dict(loaded=True, made=made, new_scenes=int(sum(row[4] for row in rows)), hint=None,
                  notes=[line for line in text.splitlines() if not GENERATED.match(line)][:20])
    if seconds:
        result.update(game_fps=round(sum(row[0] * row[5] for row in rows) / seconds, 1),
                      shown_fps=round(sum(row[1] * row[5] for row in rows) / seconds, 1))
    if made:
        result["milliseconds"] = round(sum(row[2] * row[3] for row in rows) / made, 2)
    elif re.search(r"Frame generation (is off|stopped)", text):
        result["hint"] = "Frame generation could not work with this game's window. The report has the reason."
    elif seconds >= 60:
        result["hint"] = ("Frame generation added nothing: twice the game's frame rate does not fit your display. "
                          "Choose 60 FPS, or a display mode with a higher refresh rate in Windows.")
    return result


GPU_LOG = "gpu.csv"
GPU_QUERY = ("--query-gpu=utilization.gpu,memory.used,memory.total,clocks.gr,temperature.gpu",
             "--format=csv,noheader,nounits", "--loop=2")


@contextlib.contextmanager
def record_gpu(path, command=None):
    """Sample an NVIDIA card every two seconds while the game runs, with the driver's own tool."""
    tool = shutil.which("nvidia-smi")
    command = command or ([tool, *GPU_QUERY] if tool else None)
    if command is None:
        yield
        return
    with path.open("w", encoding="utf-8") as output:
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            process = None  # The game matters more than the figures.
        try:
            yield
        finally:
            if process:
                process.terminate()
                process.wait()


def summarize_gpu(path):
    """None without samples; a card can report a field as [N/A], which skips that line."""
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else ():
        try:
            row = [float(value) for value in line.split(",")]
        except ValueError:
            continue
        if len(row) == 5:
            rows.append(row)
    if not rows:
        return None
    busy, used, total, clock, heat = zip(*rows)
    return dict(samples=len(rows), average_percent=round(statistics.mean(busy)), highest_percent=round(max(busy)),
                samples_over_95_percent=sum(value > 95 for value in busy), memory_used_mb=round(max(used)),
                memory_total_mb=round(total[0]), average_clock_mhz=round(statistics.mean(clock)),
                highest_temperature_c=round(max(heat)))


# What goes between the PC's memory and the card: a lot of it means the game's data does not fit on the card.
TRANSFER_LOG, TRANSFER_QUERY = "gpu-transfers.txt", ("dmon", "-s", "t", "-d", "2")


def record_transfers(path):
    tool = shutil.which("nvidia-smi")
    return record_gpu(path, [tool, *TRANSFER_QUERY] if tool else None)


def summarize_transfers(path):
    """MB a second to and from the card, from lines of its number and both; None without samples."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else ()
    rows = [[int(value) for value in line.split()[1:3]] for line in lines if re.fullmatch(r"\s*\d+\s+\d+\s+\d+\s*", line)]
    if not rows:
        return None
    to_card, from_card = zip(*rows)
    return dict(samples=len(rows), to_card_average=round(statistics.mean(to_card)), to_card_highest=max(to_card),
                from_card_average=round(statistics.mean(from_card)), from_card_highest=max(from_card))


CPU_LOG = "cpu.csv"
# The first is the speed now against the processor's rated speed, which the last one gives in MHz. The PS5
# engine keeps the core of logical processors 2 and 3 for its busiest thread.
CPU_COUNTERS = (r"\Processor Information(_Total)\% Processor Performance", r"\Processor Information(0,2)\% Processor Performance",
                r"\Processor Information(_Total)\% Processor Time", r"\Processor Information(_Total)\% Performance Limit",
                r"\Processor Information(_Total)\Processor Frequency")
# Without a mode of its own Windows follows the power plan, such as High performance, which hides the modes.
POWER_MODES = {"00000000": "as the power plan", "961cc777": "best power efficiency", "3af9b8d9": "better performance",
               "ded574b5": "best performance"}


def processor_counters():
    """A function that reads CPU_COUNTERS from Windows, or None."""
    if sys.platform != "win32":
        return None

    class Value(ctypes.Structure):
        _fields_ = [("status", ctypes.c_ulong), ("number", ctypes.c_double)]

    library, query, counters = ctypes.WinDLL("pdh"), ctypes.c_void_p(), []
    if library.PdhOpenQueryW(None, ctypes.c_void_p(), ctypes.byref(query)):
        return None
    for name in CPU_COUNTERS:
        counter = ctypes.c_void_p()
        if library.PdhAddEnglishCounterW(query, name, ctypes.c_void_p(), ctypes.byref(counter)):
            return None
        counters.append(counter)
    library.PdhCollectQueryData(query)

    def read():
        library.PdhCollectQueryData(query)
        numbers = []
        for counter in counters:
            value = Value()
            # A number with fractions, also above 100: a processor often runs faster than its rated speed.
            if library.PdhGetFormattedCounterValue(counter, 0x8200, None, ctypes.byref(value)):
                return None
            numbers.append(value.number)
        return numbers

    return read


def power():
    """Whether the PC is plugged in, and the power mode from Windows' settings."""
    if sys.platform != "win32":
        return None
    status, mode = (ctypes.c_ubyte * 12)(), (ctypes.c_ulong * 4)()
    plugged_in = bool(ctypes.windll.kernel32.GetSystemPowerStatus(status)) and status[0] == 1
    try:
        failed = ctypes.WinDLL("powrprof").PowerGetEffectiveOverlayScheme(mode)
    except (OSError, AttributeError):
        failed = True
    return dict(plugged_in=plugged_in, mode=None if failed else POWER_MODES.get(f"{mode[0]:08x}", f"{mode[0]:08x}"))


@contextlib.contextmanager
def record_cpu(path, counters=processor_counters, every=2):
    """Sample the processor's speed while the game runs: a hot laptop lowers it."""
    path.unlink(missing_ok=True)
    try:
        read = counters()
    except (OSError, AttributeError):
        read = None  # The game matters more than the figures.
    if read is None:
        yield
        return
    stop = threading.Event()

    def sample():
        with path.open("w", encoding="ascii") as output:
            while not stop.wait(every):
                numbers = read()
                if numbers:
                    output.write(",".join(f"{number:.1f}" for number in numbers) + "\n")
                    output.flush()

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def summarize_cpu(path):
    rows = [[float(value) for value in line.split(",")] for line in
            (path.read_text(encoding="ascii").splitlines() if path.is_file() else ())]
    if not rows:
        return None
    speed, core, busy, limit, rated = zip(*rows)
    clocks, core_clocks = ([share * mhz / 100 for share, mhz in zip(shares, rated)] for shares in (speed, core))
    return dict(samples=len(rows), rated_mhz=round(rated[0]), average_clock_mhz=round(statistics.mean(clocks)),
                lowest_clock_mhz=round(min(clocks)), engine_core_average_clock_mhz=round(statistics.mean(core_clocks)),
                engine_core_lowest_clock_mhz=round(min(core_clocks)), average_percent=round(statistics.mean(busy)),
                lowest_limit_percent=round(min(limit)))


def keep_log(log):
    """Runs that end at once must not push out the log of the last long one."""
    if log.exists():
        for number in range(KEEP_LOGS, 1, -1):
            with contextlib.suppress(FileNotFoundError):
                os.replace(log.with_name(f"shad_log.previous-{number - 1}.txt"),
                           log.with_name(f"shad_log.previous-{number}.txt"))
        os.replace(log, log.with_name("shad_log.previous-1.txt"))


def play(game, engine, state, fullscreen=False, reset=False, fps=None, runner=subprocess.run, extra_frames=False):
    profile = profile_for(engine, game["title_id"])
    source, patches = (engine.parent if profile == "eltutz" else ENGINES[0].parent) / PATCH_FILE, []
    if profile != "standard" and not source.is_file():
        raise PlayError(f"Put {PATCH_FILE} from the eltutz release in {source.parent}.")
    fps = fps or (120 if profile == "eltutz" and not extra_frames else 60)
    copy_saves(state / game["title_id"])
    work = prepare(state, game["title_id"], reset, profile)
    log = work / "user/log/shad_log.txt"
    keep_log(log)
    command = [str(engine), "--game", str(Path(game["folder"]) / "eboot.bin"),
               "--fullscreen", "true" if fullscreen else "false", "--show-fps"]
    if profile != "standard":
        patches = enable_patches(source, work / "patches.xml", game["version"], fps)
        command += ["--patch", str(work / "patches.xml")]
        # The 120 FPS patch needs a 120 Hz console clock; 60 without it.
        config = work / "user/config.json"
        # Nobody sees this console, and writing to it costs time while a new effect is prepared.
        # Any other value sends the messages to a debugger if there is one. The log file stays.
        console = "msvc" if profile == "own" else "wincolor"
        write_json(config, merge(json.loads(config.read_text(encoding="utf-8")),
                                 {"GPU": {"vblank_frequency": fps}, "Log": {"type": console}}))
    # This project's engine then notes what its graphics thread is busy with.
    os.environ.pop(PROFILE, None)
    if profile == "own":
        os.environ[PROFILE] = "1"
    started, began = datetime.now(timezone.utc).isoformat(), time.monotonic()
    (work / GPU_LOG).unlink(missing_ok=True)
    free = memory()
    with record_gpu(work / GPU_LOG), frame_generation(work, extra_frames):
        code = runner(command, cwd=work).returncode
    report = dict(schema_version=1, game=game, engine=str(engine), profile=profile, memory_before=free,
                  build=engine_build() if profile == "own" else None, patches=patches,
                  frame_generation=summarize_frame_generation(work, extra_frames), command=command, started_at=started,
                  seconds=round(time.monotonic() - began, 1), exit_code=code & 0xFFFFFFFF,
                  crashed=code != 0, gpu=summarize_gpu(work / GPU_LOG), **summarize(log))
    if report["crashed"] and report["no_memory"]:
        # It stopped before it got to anything else, so nothing else is to blame.
        report["memory_users"] = biggest_programs()
        report["hints"], report["frame_generation"] = [explain_no_memory(MEMORY_GB[profile], report["seconds"], free,
                                                                          report["memory_users"])], None
    return finish(work, report)


def ps5_frames(path):
    """When each frame came and how long it took, in microseconds."""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else ():
        try:
            at, took = map(int, line.split(","))
        except ValueError:
            continue  # A run that stops at once can leave half a line.
        yield at, took


@contextlib.contextmanager
def ps5_speed_test(work, settings):
    """Between every two ways the usual settings run, so each way is compared with what is next to it."""
    test = json.loads((work / PS5_SPEED_TEST).read_text(encoding="utf-8")) if (work / PS5_SPEED_TEST).is_file() else {}
    ways, always, stop = list(test.get("ways", {}).values()), test.get("always", {}), threading.Event()
    names = sorted({name for way in ways for name in way})
    if not all(re.fullmatch(r"KYTY_[A-Z0-9_]+", name) for name in [*names, *always] if name != EXTRA_FRAMES):
        raise PlayError(f"{PS5_SPEED_TEST} may only hold KYTY_ settings and {EXTRA_FRAMES}.")
    (work / FRAME_GENERATION_SWITCH).write_text("1", encoding="ascii")
    if not ways:
        yield always
        return
    settings = {**settings, **always}

    def write(number, way=None):
        if way is None:
            way = ways[number // 2 % len(ways)] if number % 2 else {}
        lines = [f"{name}={way.get(name, settings.get(name) or '')}" for name in names if name != EXTRA_FRAMES]
        with contextlib.suppress(OSError):  # The engine may be reading it; the next turn comes soon.
            (work / FRAME_GENERATION_SWITCH).write_text(way.get(EXTRA_FRAMES, "1"), encoding="ascii")
        with contextlib.suppress(OSError):
            (work / PS5_LIVE).write_text("\n".join([*lines, f"KYTY_LIVE_SEQ={number}", ""]), encoding="ascii")

    def turns():
        number, began = 0, time.monotonic()
        if stop.wait(test.get("after", 0)):
            return
        while not stop.wait(test["seconds"]):
            number += 1
            if "until" in test and time.monotonic() - began > test["until"]:
                write(number, test["ways"][test["last"]] if "last" in test else {})
                return
            write(number)

    write(0)
    thread = threading.Thread(target=turns, daemon=True)
    thread.start()
    try:
        yield {**always, "KYTY_LIVE_FILE": str(work / PS5_LIVE)}
    finally:
        stop.set()
        thread.join()


def summarize_speed_test(work, log_path):
    if not (work / PS5_SPEED_TEST).is_file():
        return None
    names = list(json.loads((work / PS5_SPEED_TEST).read_text(encoding="utf-8")).get("ways", ()))
    if not names:
        return None
    turns = [tuple(map(int, row)) for row in re.findall(
        r"Live: seq (\d+) applied at CP flip \d+ \(t_ms \d+, t_us (\d+), cp_busy_us (\d+)\)",
        log_path.read_text(encoding="utf-8", errors="replace"))]
    frames, rates = list(ps5_frames(work / PS5_FRAMES)), {}
    for (number, start, busy), (_, end, busy_after) in zip(turns, turns[1:]):
        # The first second still shows work from before. A turn with a freeze says nothing about the way.
        took = [value for at, value in frames if start + 1_000_000 + value <= at <= end]
        if len(took) >= 10 and max(took) < 500_000:
            rates[number] = 1e6 * len(took) / sum(took), (busy_after - busy) / (end - start)
    result = {}
    for index, name in enumerate(names):
        pairs = [(rates[number], (rates[number - 1][0] + rates[number + 1][0]) / 2) for number in rates
                 if number % 2 and number // 2 % len(names) == index and {number - 1, number + 1} <= rates.keys()]
        if pairs:
            gains = [100 * (rate / usual - 1) for (rate, _), usual in pairs]
            result[name] = dict(turns=len(pairs), gain_percent=round(statistics.median(gains), 1),
                                every_gain=[round(gain, 1) for gain in gains],
                                usual_fps=round(statistics.mean(usual for _, usual in pairs), 1),
                                engine_thread_busy_percent=round(100 * statistics.mean(busy for (_, busy), _ in pairs)))
    return result


def ps5_frame_rate(path):
    """The same totals as frame_rate(), from the engine's own list."""
    windows, freezes, first = {}, [], None
    for at, took in ps5_frames(path):
        first = at - took if first is None else first
        second = (at - first) // 1_000_000
        windows.setdefault(second // 10, []).append(took / 1000)
        if took >= 500_000:
            freezes.append(dict(at_seconds=second, ms=took // 1000))
    if not windows:
        return None
    timeline = [dict(at_seconds=(number + 1) * 10, average=round(1000 * len(times) / sum(times), 1),
                     low=round(1000 / sorted(times)[int(len(times) * 0.99)], 1), longest_ms=round(max(times)))
                for number, times in sorted(windows.items())]
    times = [value for row in windows.values() for value in row]
    return dict(average=round(1000 * len(times) / sum(times), 1),
                worst_10_seconds=min(row["average"] for row in timeline),
                median_1_percent_low=round(statistics.median(row["low"] for row in timeline), 1),
                longest_frame_ms=round(max(times)), freezes=len(freezes),
                worst_freezes=sorted(freezes, key=lambda item: -item["ms"])[:10], timeline=timeline)


def summarize_ps5(log_path):
    """KytyPS5 prints its last message to this log; keep that and anything that looks fatal."""
    result = dict(log=str(log_path), log_found=log_path.is_file(), hints=[], errors=[], last_lines=[],
                  frame_rate=ps5_frame_rate(log_path.with_name(PS5_FRAMES)))
    if result["log_found"]:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        fatal = re.compile(r"not implemented|exit\(|fatal|assert|device.?lost|device loss|out of.*memory|--- error|"
                           r"unhandled|validation failed|unsupported", re.IGNORECASE)
        # The reason stands on the line after "--- Error ---".
        result["errors"] = [" ".join(part.strip() for part in lines[i:i + 1 + line.startswith("---")])[:400]
                            for i, line in enumerate(lines) if fatal.search(line)][-10:]
        if any("ErrorOutOfDeviceMemory" in line for line in result["errors"]):
            result["hints"].append("The graphics card ran out of memory.")
        result["last_lines"] = lines[-40:]
    return result


def read_ps5_settings(path):
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise PlayError(f"{path} cannot be read: {error}") from error
    if not isinstance(values, dict) or not all(re.fullmatch(r"(KYTY|TRACY)_[A-Z0-9_]+", name) and isinstance(value, str)
                                               for name, value in values.items()):
        raise PlayError(f"{path} may only hold KYTY_ and TRACY_ settings with text values.")
    return values


def graphics_memory_mb():
    """The NVIDIA card's memory, or None."""
    tool = shutil.which("nvidia-smi")
    try:
        text = subprocess.run([tool, "--query-gpu=memory.total", "--format=csv,noheader,nounits"], timeout=10,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout if tool else ""
        return max(int(line) for line in text.split())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def small_card():
    return (graphics_memory_mb() or PS5_SMALL_CARD_MB) < PS5_SMALL_CARD_MB


def ps5_settings(engine, title_id, work):
    """The engine's settings, as its own launcher gives them, then those for this PC and for this game."""
    folder = Path(engine).parent
    settings = read_ps5_settings(folder / PS5_PRESET)
    title = folder / PS5_PRESET.replace(".json", f".{title_id}.json")
    if settings:
        settings.update(PS5_MEMORY)
        settings.update(KYTY_FRAME_TIMES_LOG=str(work / PS5_FRAMES), KYTY_VRAM_STATS="1",
                        KYTY_VRAM_STATS_FILE=str(work / PS5_VIDEO_MEMORY))
        if small_card():
            settings.update(PS5_SMALL_CARD)
        settings.update(read_ps5_settings(title))
        settings["KYTY_TITLE_PRESET"] = title.name if title.is_file() else "none"
    settings.update(read_ps5_settings(work / PS5_OWN_SETTINGS))
    inherited = {name: None for name in os.environ if name.startswith(("KYTY_", "TRACY_"))}
    return {**inherited, **settings}


def game_plan(game):
    """This project's changes to this version of a game, or None."""
    path = PS5_PATCHES / f"{game['title_id']}-{game['version']}.json"
    return json.loads(path.read_text(encoding="utf-8")) if game["platform"] == "PS5" and path.is_file() else None


def picture_sizes(game):
    """The size a game makes its picture at with each choice of upscaling, or nothing if it has no choice."""
    return (game_plan(game) or {}).get("picture_sizes", {})


def default_upscaling():
    return "balanced" if small_card() else "off"


def game_changes(game, work, upscaling, sharpening):
    """Writes the changes that belong to this choice of upscaling. Gives that file and the settings to go with it."""
    plan = game_plan(game)
    if plan is None or not (small_card() or upscaling != "off"):
        return None, {}
    mods = [mod for mod in plan["mods"] if upscaling in mod.get("upscaling", UPSCALING)]
    write_json(work / PS5_CHANGES, {**plan, "mods": mods})
    # A bit for each change that starts switched off, the first is 1.
    off = sum(1 << number for number, mod in enumerate(mods) if mod.get("start") == "off")
    sharpen = {"KYTY_PRESENT_SHARPEN": SHARPEN} if sharpening and upscaling != "off" else {}
    return work / PS5_CHANGES, {**plan.get("settings", {}), **sharpen, "KYTY_GAME_MODS_OFF": str(off)}


def play_ps5(game, engine, state, fullscreen=False, fps=None, runner=subprocess.run, extra_frames=False,
             upscaling=None, sharpening=True):
    """One persistent folder per title: KytyPS5 keeps saves and shaders in its working folder."""
    work = state / game["title_id"]
    work.mkdir(parents=True, exist_ok=True)
    log = work / "ps5-log.txt"
    if log.exists():
        os.replace(log, work / "ps5-log.previous.txt")
    # Its full log is 20 MB a minute and slows the game. What it prints without one has the errors.
    command = [str(engine), "--shader-cache", "--printf-direction", "Silent"]
    if fullscreen:
        command.append("--fullscreen")
    if fps:
        command += ["--vblank-frequency", str(fps)]
    sizes, upscaling = picture_sizes(game), upscaling or default_upscaling()
    patches, changes = game_changes(game, work, upscaling if sizes else "off", sharpening)
    if patches:
        command += ["--game-patch", str(patches)]
    command += ["--game", game["folder"]]
    started, began = datetime.now(timezone.utc).isoformat(), time.monotonic()
    for name in (GPU_LOG, PS5_FRAMES, PS5_VIDEO_MEMORY):
        (work / name).unlink(missing_ok=True)
    settings, free = {**changes, **ps5_settings(engine, game["title_id"], work)}, memory()
    with record_gpu(work / GPU_LOG), record_transfers(work / TRANSFER_LOG), record_cpu(work / CPU_LOG), \
            ps5_speed_test(work, settings) as live, \
            environment({**settings, **live}), frame_generation(work, extra_frames), \
            code_samples.record_code(work, Path(engine)), log.open("wb") as output:
        code = runner(command, cwd=work, stdout=output, stderr=subprocess.STDOUT).returncode
    report = dict(schema_version=1, game=game, engine=str(engine), profile="ps5", command=command, started_at=started,
                  build=ps5_build(), memory_before=free,
                  settings={k: v for k, v in {**settings, **live}.items() if v is not None},
                  frame_generation=summarize_frame_generation(work, extra_frames),
                  upscaling=dict(choice=upscaling, size=sizes[upscaling], sharpening="KYTY_PRESENT_SHARPEN" in changes)
                  if sizes else None,
                  seconds=round(time.monotonic() - began, 1), exit_code=code & 0xFFFFFFFF,
                  crashed=code != 0, gpu=summarize_gpu(work / GPU_LOG),
                  transfers=summarize_transfers(work / TRANSFER_LOG), cpu=summarize_cpu(work / CPU_LOG),
                  power=power(), speed_test=summarize_speed_test(work, log),
                  **summarize_ps5(log))
    return finish(work, report)


def remember(state, folder):
    state.mkdir(parents=True, exist_ok=True)
    (state / LAST_GAME).write_text(json.dumps(dict(folder=folder)) + "\n", encoding="utf-8")


def last_game(state):
    try:
        return json.loads((state / LAST_GAME).read_text(encoding="utf-8"))["folder"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise PlayError("Give a game folder the first time, for example: play-game.bat \"C:\\Games\\CUSA00000\"") from error


def main(argv=None, state=STATE):
    parser = argparse.ArgumentParser(description="Run a PS4 or PS5 game folder on a locally built engine.")
    parser.add_argument("game", nargs="?", help="folder with eboot.bin and sce_sys; default: the last game")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--engine", help="use this engine program")
    which.add_argument("--own", action="store_true", help="PS4: use the engine from build-engine.bat")
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--fps", type=int, choices=(60, 120), help="God of War III: default 120 on shadps4-eltutz, 60 with --own; PS5: default 60")
    parser.add_argument("--frame-generation", action="store_true",
                        help="show an extra frame between every two; needs twice the game's frame rate from the display")
    parser.add_argument("--upscaling", choices=UPSCALING,
                        help="PS5 games that have it: make the picture smaller and enlarge it, which is faster")
    parser.add_argument("--no-sharpening", action="store_true", help="leave an enlarged picture as soft as it is")
    parser.add_argument("--reset-config", action="store_true", help="restore default settings; saves are kept")
    parser.add_argument("--check", action="store_true", help="check the game and engine without starting them")
    args = parser.parse_args(argv)
    try:
        game = inspect_game(args.game or last_game(state))
        engine = find_engine(args.engine, args.own, game["platform"])
        print(f"Game:   {game['title']} ({game['platform']}, {game['title_id']}, version {game['version']})")
        print(f"Engine: {engine}")
        if args.check:
            print("Check passed. The game was not started.")
            return 0
        if sys.platform != "win32":
            raise PlayError("This engine build runs on Windows only.")
        remember(state, game["folder"])
        print("Starting. The first run compiles shaders, so expect stutter. Close the game window to stop.", flush=True)
        if game["platform"] == "PS5":
            path, report = play_ps5(game, engine, state, args.fullscreen, args.fps,
                                    extra_frames=args.frame_generation, upscaling=args.upscaling,
                                    sharpening=not args.no_sharpening)
        else:
            path, report = play(game, engine, state, args.fullscreen, args.reset_config, args.fps,
                                extra_frames=args.frame_generation)
    except (PlayError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"\nRan for {report['seconds']} seconds, exit code {report['exit_code']:#x}.")
    if report.get("frame_rate"):
        rate = report["frame_rate"]
        print(f"FPS: {rate['average']} average, {rate['worst_10_seconds']} in the worst 10 seconds. "
              f"Freezes of 0.2 seconds or more, loading included: {rate['freezes']}.")
    extra = report.get("frame_generation") or {}
    if extra.get("made"):
        print(f"Frame generation: {extra['shown_fps']} frames a second shown, {extra['game_fps']} from the game, "
              f"{extra['milliseconds']} ms to make one.")
    if report.get("gpu"):
        card = report["gpu"]
        print(f"Graphics card: {card['average_percent']}% busy on average, {card['highest_percent']}% at most. "
              f"Memory: {card['memory_used_mb']} of {card['memory_total_mb']} MB. "
              f"Hottest: {card['highest_temperature_c']} C.")
    for hint in report["hints"]:
        print("- " + hint)
    print(f"Report: {path}\nLog:    {report['log']}")
    return 1 if report["crashed"] else 0


if __name__ == "__main__":
    sys.exit(main())

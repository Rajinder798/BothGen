# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Build the pinned third-party PS5 engine (a fork of KytyPS5) from its public source.

It stays a separate program in its own folders under build/upstream. Its
command-line engine is built without its Qt window, after a small shader compiler
that its build needs. Running this again continues an interrupted download or build.
"""
import argparse
import json
from pathlib import Path
import platform
import shutil

from build_aliasing_engine import remove_tree
import play_game
import upstream_baseline as baseline

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/upstream/kytyps5"
BINARY = ROOT / "build/upstream/windows-x64-ps5"
GLSLANG_SOURCE = ROOT / "build/upstream/glslang"
GLSLANG_BINARY = ROOT / "build/upstream/windows-x64-glslang"
EVIDENCE = ROOT / "build/upstream/ps5-evidence"
COMPILERS = ("-G", "Ninja", "-DCMAKE_C_COMPILER=clang-cl", "-DCMAKE_CXX_COMPILER=clang-cl")


def load_contract():
    contract = json.loads((ROOT / "config/ps5-engine.json").read_text(encoding="utf-8"))
    if not all(len(patch["sha256"]) == 64 and len(patch["expected_tree"]) == 40 for patch in contract["patches"]):
        raise ValueError("Patches must be pinned by hash and result")
    for item in (contract, contract["shader_compiler"]):
        if len(item["revision"]) != 40 or not item["repository"].startswith("https://"):
            raise ValueError("Sources must be pinned to a full revision over HTTPS")
    return contract


def fetch(source, item):
    if not (source / ".git").exists():
        baseline.command("git", "init", "--quiet", source)
        # Keep the project's own line endings, so the check below sees an unchanged tree.
        for key, value in (("core.longpaths", "true"), ("core.autocrlf", "false")):
            baseline.command("git", "config", key, value, cwd=source)
    if (source / ".git/HEAD").read_text(encoding="utf-8").strip() != item["revision"]:
        baseline.command("git", "fetch", "--depth=1", item["repository"], item["revision"], cwd=source)
        baseline.command("git", "checkout", "--quiet", "--detach", item["revision"], cwd=source)
    baseline.command("git", "-c", "core.longpaths=true", "-c", "core.autocrlf=false", "submodule", "update",
                     "--init", "--recursive", "--depth=1", "--jobs=4", cwd=source)
    if baseline.command("git", "rev-parse", "HEAD", cwd=source, capture=True) != item["revision"]:
        raise RuntimeError(f"{source.name} is not at the pinned revision")
    apply_patches(source, item.get("patches", ()))


def apply_patches(source, patches):
    """This project's changes, kept in the checkout's index, so any other change is noticed."""
    def git(*arguments):
        return baseline.command("git", "-c", "core.autocrlf=false", *arguments, cwd=source, capture=True)

    trees = [git("rev-parse", "HEAD^{tree}"), *(patch["expected_tree"] for patch in patches)]
    current = git("write-tree")
    if git("diff", "--name-only") or git("ls-files", "--others", "--exclude-standard") or current not in trees:
        raise RuntimeError(f"{source.name} has local changes; refusing to build it as the pinned version")
    for patch in patches[trees.index(current):]:
        path = ROOT / patch["path"]
        if baseline.digest(path) != patch["sha256"]:
            raise RuntimeError(f"{path.name} is not the pinned patch")
        git("apply", "--index", path)
        if git("write-tree") != patch["expected_tree"]:
            raise RuntimeError(f"{path.name} did not give the expected source")


def copy_presets(pattern, output=None):
    """The engine's own settings, some of them per game, that play_game.py gives it. Files of an older
    version must not stay."""
    output = output or BINARY
    found = sorted(SOURCE.glob(pattern))
    if not any(path.name == play_game.PS5_PRESET for path in found):
        raise RuntimeError(f"The PS5 engine's settings are missing: {pattern}")
    for old in output.glob(Path(pattern).name):
        old.unlink()
    for path in found:
        shutil.copyfile(path, output / path.name)


def build_shader_compiler(jobs):
    baseline.command("cmake", "-S", ROOT / "research/ps5/glslang", "-B", GLSLANG_BINARY, *COMPILERS,
                     "-DCMAKE_BUILD_TYPE=Release", f"-DKYTY_THIRD_PARTY={(SOURCE / '3rdparty').as_posix()}",
                     f"-DGLSLANG_SOURCE={GLSLANG_SOURCE.as_posix()}")
    baseline.command("cmake", "--build", GLSLANG_BINARY, "--target", "glslang-standalone", "--parallel", jobs)
    return GLSLANG_BINARY / "glslang/StandAlone/glslang.exe"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if platform.system() != "Windows":
        parser.error("Requires the Windows x64 Visual Studio/clang-cl developer environment")
    for tool in ("cmake", "ninja", "clang-cl", "git"):
        if not shutil.which(tool):
            parser.error(f"Missing {tool}; use build-ps5-engine.bat or the Visual Studio x64 developer environment")
    contract = load_contract()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    report = dict(status="preparing", engine=contract["name"], repository=contract["repository"],
                  revision=contract["revision"], patches=[patch["sha256"] for patch in contract["patches"]],
                  game_tested=False, redistribution_approved=False)
    try:
        fetch(SOURCE, contract)
        fetch(GLSLANG_SOURCE, contract["shader_compiler"])
        report["tools"] = {name: baseline.command(name, "--version", capture=True).splitlines()[0]
                           for name in ("cmake", "ninja", "clang-cl", "git")}
        glslang = build_shader_compiler(args.jobs)
        if not (BINARY / "build.ninja").exists():
            # An interrupted configure can leave this dependency patched but not marked as done.
            for leftover in (BINARY / "_deps").glob("zarchive_source-*"):
                remove_tree(leftover)
        baseline.command("cmake", "-S", SOURCE, "-B", BINARY, *COMPILERS,
                         f"-DKYTY_GLSLANG_VALIDATOR={glslang.as_posix()}",
                         *[f"-D{key}={value}" for key, value in contract["cmake_options"].items()])
        baseline.command("cmake", "--build", BINARY, "--target", "kyty_emulator", "--parallel", args.jobs)
        executable = BINARY / "kyty_emulator.exe"
        if "--game" not in baseline.command(executable, "--help", capture=True):
            raise RuntimeError("The built PS5 engine does not start")
        copy_presets(contract["presets"])
        report.update(status="ps5_engine_built", executable_sha256=baseline.digest(executable))
        print(f"\nPS5 engine built: {executable}")
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        (EVIDENCE / "ps5-build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

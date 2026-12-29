# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Build the pinned third-party PS5 engine (a fork of KytyPS5) from its public source.

It stays a separate program in its own folders under build/upstream. Its
command-line engine is built without its Qt window, after a small shader compiler
that its build needs. It is built as the fork builds its releases: with the LLVM version
that made the fork's recorded profile of Astro Bot, so the code that game uses most is fast.
Running this again continues an interrupted download or build. The engine that is there
stays until the new one starts.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tarfile

from build_aliasing_engine import remove_tree
import play_game
import upstream_baseline as baseline

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/upstream/kytyps5"
BINARY = ROOT / "build/upstream/windows-x64-ps5"
BUILD = ROOT / "build/upstream/windows-x64-ps5-build"
LLVM = ROOT / "build/tools/llvm-22.1.3"
LLVM_FILES = re.compile(r"[^/]+/(bin/(?:clang-cl|lld-link|llvm-lib|llvm-mt|llvm-rc)\.exe|"
                        r"lib/clang/22/(?:include/.+|lib/windows/clang_rt\.builtins-x86_64\.lib))")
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


def prepare_compiler(item):
    """The parts of the LLVM release that the build uses. The archive goes once they are unpacked."""
    if (LLVM / "bin/clang-cl.exe").is_file():
        return
    archive, partial = LLVM.with_name(LLVM.name + ".tar.xz"), LLVM.with_name(LLVM.name + ".part")
    baseline.download(item["url"], archive, item["sha256"], progress=True)
    if partial.exists():
        remove_tree(partial)
    print(f"Unpacking {item['name']}...", flush=True)
    with tarfile.open(archive, "r:xz") as source:
        for member in source:
            match = LLVM_FILES.fullmatch(member.name)
            if match and member.isfile():
                member.name = match[1]
                source.extract(member, partial, filter="data")
    os.replace(partial, LLVM)
    archive.unlink()


def link_source(path):
    """The profile knows functions by the path they were compiled from, so the source is also given that path."""
    if not path.exists():
        baseline.command("cmd", "/c", "mklink", "/J", str(path).replace("/", "\\"), SOURCE)
    if not os.path.samefile(path, SOURCE):
        raise RuntimeError(f"{path} is something else on this PC. Move it away and build again.")


def install():
    """Replace the engine that is in use only now that the new one is known to start."""
    BINARY.mkdir(parents=True, exist_ok=True)
    if (BINARY / "kyty_emulator.exe").exists():
        os.replace(BINARY / "kyty_emulator.exe", BINARY / "kyty_emulator.previous.exe")
    for path in (*BUILD.glob("*.dll"), BUILD / "kyty_emulator.exe"):
        shutil.copy2(path, BINARY / path.name)
    if (BUILD / "assets").is_dir():
        shutil.copytree(BUILD / "assets", BINARY / "assets", dirs_exist_ok=True)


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
                  identity=play_game.ps5_identity(contract), game_tested=False, redistribution_approved=False)
    try:
        fetch(SOURCE, contract)
        fetch(GLSLANG_SOURCE, contract["shader_compiler"])
        report["tools"] = {name: baseline.command(name, "--version", capture=True).splitlines()[0]
                           for name in ("cmake", "ninja", "clang-cl", "git")}
        glslang = build_shader_compiler(args.jobs)
        prepare_compiler(contract["compiler"])
        source = Path(contract["profile_source_path"])
        link_source(source)
        if not (BUILD / "build.ninja").exists():
            # An interrupted configure can leave this dependency patched but not marked as done.
            for leftover in (BUILD / "_deps").glob("zarchive_source-*"):
                remove_tree(leftover)
        tools = {"C_COMPILER": "clang-cl", "CXX_COMPILER": "clang-cl", "LINKER": "lld-link", "AR": "llvm-lib"}
        baseline.command("cmake", "-S", source.as_posix(), "-B", BUILD, "-G", "Ninja",
                         *[f"-DCMAKE_{key}={(LLVM / 'bin' / name).as_posix()}.exe" for key, name in tools.items()],
                         f"-DKYTY_PGO_USE={(source / contract['profile']).as_posix()}",
                         f"-DKYTY_GLSLANG_VALIDATOR={glslang.as_posix()}",
                         *[f"-D{key}={value}" for key, value in contract["cmake_options"].items()])
        if "kyty-src19\\src\\emulator.cpp" not in (BUILD / "build.ninja").read_text(encoding="utf-8", errors="replace"):
            raise RuntimeError("The build does not use the path that the profile was recorded from")
        baseline.command("cmake", "--build", BUILD, "--target", "kyty_emulator", "--parallel", args.jobs)
        if "--game" not in baseline.command(BUILD / "kyty_emulator.exe", "--help", capture=True):
            raise RuntimeError("The built PS5 engine does not start")
        install()
        copy_presets(contract["presets"])
        executable = BINARY / "kyty_emulator.exe"
        report.update(status="ps5_engine_built", executable_sha256=baseline.digest(executable))
        print(f"\nPS5 engine built: {executable}")
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        (EVIDENCE / "ps5-build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

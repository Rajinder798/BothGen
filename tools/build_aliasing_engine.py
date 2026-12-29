# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Build the image-aliasing engine: the strict research patch plus the layers in
config/image-aliasing.json, which God of War III Remastered needs.

Uses its own checkout, build and evidence directories; the strict engine and its
evidence are never touched. A checkout with only the earlier layers is brought up
to date, so a new layer rebuilds only the files it changes.

With --seed-from, a missing checkout is copied from a local checkout of the same
pinned revision, so nothing is fetched. An interrupted build continues when run
again. This builds a research engine only; it approves no redistribution and
proves nothing about how a game runs.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import stat

import build_release_variant as variant
import research_contract
import upstream_baseline as baseline

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/upstream/shadps4-aliasing"
BINARY = ROOT / "build/upstream/windows-x64-aliasing"
EVIDENCE = ROOT / "build/upstream/aliasing-evidence"
CHANGED = ("video_core/texture_cache/texture_cache", "video_core/renderer_vulkan/vk_runtime",
           "video_core/renderer_vulkan/vk_rasterizer", "video_core/renderer_vulkan/vk_pipeline_cache",
           "video_core/renderer_vulkan/vk_graphics_pipeline", "core/libraries/videoout/driver",
           "video_core/amdgpu/liverpool", "video_core/renderer_vulkan/vk_presenter")


def load_contract():
    contract = json.loads((ROOT / "config/image-aliasing.json").read_text(encoding="utf-8"))
    strict = json.loads((ROOT / "config/startup-research.json").read_text(encoding="utf-8"))
    base = contract["base"]
    if (any(base[key] != strict[key] for key in ("upstream_revision", "patch_sha256", "expected_patched_tree")) or
            any(base[f"{key}_sha256"] != strict[f"{key}_sha256"] for key, _ in research_contract.HEADERS)):
        raise ValueError("Image-aliasing base differs from the strict research contract")
    for layer in contract["layers"]:
        for key in ("patch", "header"):
            if f"{key}_path" in layer and baseline.digest(ROOT / layer[f"{key}_path"]) != layer[f"{key}_sha256"]:
                raise ValueError(f"Image-aliasing layer checksum mismatch: {layer[f'{key}_path']}")
    if contract["layers"][-1]["expected_tree"] != contract["expected_tree"]:
        raise ValueError("Image-aliasing contract does not end at its last layer")
    return contract, strict


def remove_tree(path):
    def retry(function, target, _):
        os.chmod(target, stat.S_IWRITE)  # git objects are read-only on Windows
        function(target)
    shutil.rmtree(path, onerror=retry)


def seed(origin, revision):
    """Copy beside the checkout and rename, so an interrupted copy is never mistaken for a checkout."""
    partial = SOURCE.with_name(SOURCE.name + ".part")
    if partial.exists():
        remove_tree(partial)
    variant.SOURCE = partial
    variant.seed(origin, revision)
    os.replace(partial, SOURCE)


def tree():
    return baseline.command("git", "write-tree", cwd=SOURCE, capture=True)


def apply_layers(lock, contract, strict):
    trees = [strict["expected_patched_tree"], *(layer["expected_tree"] for layer in contract["layers"])]
    if not SOURCE.exists() or tree() not in trees:
        baseline.prepare(lock)
        baseline.command("git", "apply", "--index", ROOT / strict["patch_path"], cwd=SOURCE)
        for key, name in research_contract.HEADERS:
            shutil.copyfile(ROOT / strict[f"{key}_path"], SOURCE / "src/core" / name)
            baseline.command("git", "add", f"src/core/{name}", cwd=SOURCE)
    current = tree()
    # Also rejects edits made to a checkout from an earlier run.
    research_contract.verify(SOURCE, current if current in trees else trees[0])
    for layer in contract["layers"][trees.index(current):]:
        baseline.command("git", "apply", "--index", ROOT / layer["patch_path"], cwd=SOURCE)
        if "header_path" in layer:
            shutil.copyfile(ROOT / layer["header_path"], SOURCE / layer["header_target"])
            baseline.command("git", "add", layer["header_target"], cwd=SOURCE)
        research_contract.verify(SOURCE, layer["expected_tree"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--seed-from", type=Path, help="local checkout of the pinned upstream revision to copy")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if platform.system() != "Windows":
        parser.error("Requires the Windows x64 Visual Studio/clang-cl developer environment")
    for tool in ("cmake", "ninja", "clang-cl", "git"):
        if not shutil.which(tool):
            parser.error(f"Missing {tool}; use build-engine.bat or the Visual Studio x64 developer environment")
    lock = json.loads((ROOT / "config/upstream-lock.json").read_text())["shadps4"]
    contract, strict = load_contract()
    baseline.SOURCE = SOURCE
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    report = dict(status="preparing", upstream_revision=lock["revision"], strict_patch_sha256=strict["patch_sha256"],
                  layers=[layer["patch_sha256"] for layer in contract["layers"]],
                  guest_execution_tested=False, upstream_redistribution_approved=False)
    try:
        if not SOURCE.exists() and args.seed_from:
            print("Copying the engine source...", flush=True)
            seed(args.seed_from.resolve(), lock["revision"])
        apply_layers(lock, contract, strict)
        report["patched_tree"] = contract["expected_tree"]
        ffmpeg = lock["ffmpeg"]
        archive = BINARY / "externals" / f"ffmpeg-{ffmpeg['release_tag']}.zip"
        cached = ROOT / "build/upstream/windows-x64-strict/externals" / archive.name
        if not archive.exists() and cached.exists():
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cached, archive)  # download() still verifies the pinned hash
        baseline.download(ffmpeg["url"], archive, ffmpeg["sha256"])
        report["tools"] = {name: baseline.command(name, "--version", capture=True)
                           for name in ("cmake", "ninja", "clang-cl", "git")}
        baseline.command("cmake", "-S", SOURCE, "-B", BINARY, "-G", "Ninja",
                         "-DCMAKE_C_COMPILER=clang-cl", "-DCMAKE_CXX_COMPILER=clang-cl",
                         *[f"-D{k}={v}" for k, v in lock["cmake_options"].items()])
        # The changed files first, so an error surfaces before the full build.
        baseline.command("cmake", "--build", BINARY, "--target",
                         *[f"CMakeFiles/shadps4.dir/src/{name}.cpp.obj" for name in CHANGED],
                         "--parallel", args.jobs)
        baseline.command("cmake", "--build", BINARY, "--target", "shadps4", "--parallel", args.jobs)
        executable = BINARY / "shadPS4.exe"
        if "--startup-audit" not in baseline.command(executable, "--help", capture=True):
            raise RuntimeError("Engine is missing the strict startup option")
        research_contract.verify(SOURCE, contract["expected_tree"])
        report.update(status="aliasing_engine_built", executable_sha256=baseline.digest(executable))
        print(f"\nEngine built: {executable}")
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        (EVIDENCE / "aliasing-build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

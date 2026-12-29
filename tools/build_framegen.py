# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Build the frame generation add-on, a Vulkan layer that both engines can load.

Writes frame_generation.dll, its description for the Vulkan loader and a record of the sources to
build/framegen. A compiler that takes the command line of Clang and makes Windows programs is
needed: clang++ on Windows, or "python -m ziglang c++ -target x86_64-windows-gnu" anywhere.

--shaders writes framegen/shaders.h from the GLSL files with glslangValidator. That file is kept in
the repository, so building needs no shader compiler.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "framegen"
OUTPUT = ROOT / "build/framegen"
SHADERS = ("brightness", "shrink", "motion", "smooth", "between")
CODE = ("layer.cpp", "generator.cpp", "generator.h", "counter.h", "pace.h", "shaders.h", "vulkan_calls.h",
        "frame_generation.json")
LIBRARY = "frame_generation.dll"
MANIFEST = "frame_generation.json"
RECORD = "source.json"
HEADERS = "build/upstream/shadps4-aliasing/externals/vulkan-headers/include"


def source_digest():
    """Changes with anything that goes into the add-on, whatever line endings the checkout uses."""
    value = hashlib.sha256()
    for name in CODE:
        value.update((SOURCE / name).read_text(encoding="utf-8").encode())
    return value.hexdigest()


def build(compiler, headers, output=OUTPUT):
    if not (headers / "vulkan/vk_layer.h").is_file():
        raise SystemExit(f"No Vulkan headers in {headers}: build an engine first or use --headers")
    output.mkdir(parents=True, exist_ok=True)
    library = output / LIBRARY
    subprocess.run([*compiler, "-std=c++20", "-O2", "-DNDEBUG", "-shared", "-s",
                    "-Wno-dll-attribute-on-redeclaration", f"-I{SOURCE}", f"-I{headers}",
                    str(SOURCE / "layer.cpp"), str(SOURCE / "generator.cpp"), "-luser32", "-o", str(library)], check=True)
    for left in (*output.glob("*.lib"), *output.glob("*.pdb")):
        left.unlink()
    shutil.copyfile(SOURCE / MANIFEST, output / MANIFEST)
    record = {"sources": source_digest(), "library": hashlib.sha256(library.read_bytes()).hexdigest()}
    (output / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return library


def shader_digest():
    """Changes with any shader, whatever line endings the checkout uses."""
    value = hashlib.sha256()
    for name in SHADERS:
        value.update((SOURCE / f"shaders/{name}.comp").read_text(encoding="utf-8").encode())
    return value.hexdigest()


def check(output=OUTPUT):
    """The built files, if they belong together and to the present source."""
    try:
        record = json.loads((output / RECORD).read_text(encoding="utf-8"))
        library = hashlib.sha256((output / LIBRARY).read_bytes()).hexdigest()
        current = (output / MANIFEST).read_text(encoding="utf-8") == (SOURCE / MANIFEST).read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ValueError(f"Frame generation is not built: {error}. Run tools/build_framegen.py.") from error
    if not current or record != {"sources": source_digest(), "library": library}:
        raise ValueError("Frame generation is older than its source. Run tools/build_framegen.py again.")
    return [output / name for name in (LIBRARY, MANIFEST, RECORD)]


def write_shaders(compiler):
    text = ["// Made from framegen/shaders by tools/build_framegen.py --shaders. Do not edit.",
            f"// Sources: {shader_digest()}", "#pragma once", "", "#include <cstdint>", "",
            "namespace framegen::shaders {", ""]
    for name in SHADERS:
        target = OUTPUT / f"shaders/{name}.spv"
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([compiler, "-V", "-Os", "--target-env", "vulkan1.0", str(SOURCE / f"shaders/{name}.comp"),
                        "-o", str(target)], check=True, stdout=subprocess.DEVNULL)
        data = target.read_bytes()
        words = [f"0x{word:08x}," for word in struct.unpack(f"<{len(data) // 4}I", data)]
        text.append(f"inline constexpr std::uint32_t {name}[] = {{")
        text += ["    " + " ".join(words[i:i + 8]) for i in range(0, len(words), 8)]
        text += ["};", ""]
    text.append("} // namespace framegen::shaders")
    (SOURCE / "shaders.h").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shaders", action="store_true", help="make framegen/shaders.h again")
    parser.add_argument("--compiler", default="clang++", help="command that compiles C++ for Windows")
    parser.add_argument("--headers", type=Path, default=ROOT / HEADERS, help="folder with vulkan/vulkan.h")
    args = parser.parse_args()
    if args.shaders:
        write_shaders(shutil.which("glslangValidator") or "glslangValidator")
    else:
        print(build(shlex.split(args.compiler), args.headers))
    return 0


if __name__ == "__main__":
    sys.exit(main())

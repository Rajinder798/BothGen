# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Pack the app, the built engine and a private copy of Python into one Windows setup program.

For this owner's own computers only. The engine and its libraries have not passed the
release audit (docs/release-audit.md), so the result must not be given to others.
Runs on Windows or Linux and needs NSIS 3 (makensis).
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

import build_framegen

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/installer.json"
ENGINE = ROOT / "build/upstream/windows-x64-aliasing/shadPS4.exe"
EVIDENCE = ROOT / "build/upstream/aliasing-evidence/aliasing-build.json"
WORK = ROOT / "build/installer"
PROGRAM = ("tools/play_game.py", "tools/code_samples.py", "tools/game_app.py", "tools/folder_dialog.py", "tools/psf.py",
           "tools/app/index.html", "tools/app/app.css", "tools/app/app.js", "tools/app/icon.svg")
# With this file present Python ignores the PC's own Python settings and looks only here.
SEARCH_PATH = "{library}\n.\n..\\tools\n"


class InstallerError(Exception):
    pass


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1 << 20):
            value.update(block)
    return value.hexdigest()


def fetch(url, sha256, folder):
    """Download once; a file with another content than expected is never used."""
    target = folder / url.rsplit("/", 1)[1]
    if not target.is_file() or digest(target) != sha256:
        folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        with urllib.request.urlopen(url, timeout=60) as source, partial.open("wb") as output:
            shutil.copyfileobj(source, output)
        if digest(partial) != sha256:
            raise InstallerError(f"{target.name} is not the expected file.")
        partial.replace(target)
    return target


def check_engine(engine, evidence):
    """Only pack an engine that belongs to its build record and to the present source."""
    if not engine.is_file():
        raise InstallerError(f"No built engine at {engine}. Run build-engine.bat first.")
    try:
        record = json.loads(evidence.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InstallerError(f"The engine's build record cannot be read: {error}") from error
    wanted = json.loads((ROOT / "config/image-aliasing.json").read_text(encoding="utf-8"))["expected_tree"]
    if record.get("status") != "aliasing_engine_built" or record.get("patched_tree") != wanted:
        raise InstallerError("The built engine is older than the source. Run build-engine.bat first.")
    if record.get("executable_sha256") != digest(engine):
        raise InstallerError("The engine is not the one in its build record. Run build-engine.bat again.")
    return record


def assemble(stage, engine, evidence, python, version, frame_generation=build_framegen.OUTPUT):
    """Lay out the files exactly as they will be installed."""
    record = check_engine(engine, evidence)
    try:
        extra = build_framegen.check(frame_generation)
    except ValueError as error:
        raise InstallerError(str(error)) from error
    if stage.exists():
        shutil.rmtree(stage)
    for name in PROGRAM:
        (stage / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, stage / name)
    for source, name in ((engine, "engine/shadPS4.exe"), (evidence, "engine/aliasing-build.json"),
                         (ROOT / "LICENSE", "LICENSE.txt"), (ROOT / "installer/about.txt", "about.txt"),
                         (ROOT / "installer/app.ico", "app.ico"),
                         *((path, f"framegen/{path.name}") for path in extra)):
        (stage / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, stage / name)
    with zipfile.ZipFile(python) as archive:
        archive.extractall(stage / "python")
    settings = next((stage / "python").glob("python*._pth"))
    library = settings.name.replace("._pth", ".zip")
    if not (stage / "python" / library).is_file():
        raise InstallerError("The Python package has an unknown layout.")
    settings.write_text(SEARCH_PATH.format(library=library), encoding="utf-8")
    (stage / "installed.json").write_text(json.dumps(dict(
        version=version, engine_tree=record["patched_tree"], packed_at=datetime.now(timezone.utc).isoformat(),
        redistribution_approved=False), indent=2) + "\n", encoding="utf-8")
    return sum(path.stat().st_size for path in stage.rglob("*") if path.is_file())


def main():
    parser = argparse.ArgumentParser(description="Build the BothGen setup program for your own computer.")
    parser.add_argument("--engine", type=Path, default=ENGINE)
    parser.add_argument("--engine-record", type=Path, default=EVIDENCE)
    parser.add_argument("--work", type=Path, default=WORK)
    parser.add_argument("--makensis", default=shutil.which("makensis"))
    args = parser.parse_args()
    try:
        if not args.makensis:
            raise InstallerError("NSIS was not found. Install NSIS 3 or give --makensis.")
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        python = fetch(contract["python"]["url"], contract["python"]["sha256"], args.work / "downloads")
        stage, setup = args.work / "stage", args.work / "BothGen-setup.exe"
        size = assemble(stage, args.engine, args.engine_record, python, contract["version"])
        subprocess.run([args.makensis, "-V2", "-WX", f"-DVERSION={contract['version']}", f"-DSTAGE={stage.resolve()}",
                        f"-DOUTPUT={setup.resolve()}", f"-DSIZE_KB={size // 1024}",
                        str(ROOT / "installer/ps4-runtime.nsi")], check=True)
    except (InstallerError, OSError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"{setup}\n{setup.stat().st_size} bytes, sha256 {digest(setup)}\nFor your own computer only: do not share it yet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

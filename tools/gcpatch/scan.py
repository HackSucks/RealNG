#!/usr/bin/env python3
"""RealNG engine-patch scan: do the Linux preload patches match this BeamNG.drive build?

The Linux patches (grass/gcpatch, texkeep, terfast, dtsmooth, cloudctl) locate engine functions by
byte signatures. A game update can move or change them, and then a patch reports "not applied:
another game build". This tool runs the same locators offline against a game binary, prints the
build id and every function's match result, and (with --json) a machine-readable report.

    python3 tools/gcpatch/scan.py
    python3 tools/gcpatch/scan.py --game-bin ~/.steam/steam/steamapps/common/BeamNG.drive/BinLinux/BeamNG.drive.x64
    python3 tools/gcpatch/scan.py --json > scan.json

It needs a C compiler (gcc or cc) and readelf. Nothing in the game or the repo is modified.
The result is what to attach to a "patch not applied" report: the failing function and its match
count tell whether the signatures need a new game build entry.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_SIGS = os.path.join(HERE, "test_sigs.c")
PATCHES = ("terfast", "texkeep")


def find_game_bin():
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".steam/steam/steamapps/common/BeamNG.drive/BinLinux/BeamNG.drive.x64"),
        os.path.join(home, ".local/share/Steam/steamapps/common/BeamNG.drive/BinLinux/BeamNG.drive.x64"),
        os.path.join(home, ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/"
                           "BeamNG.drive/BinLinux/BeamNG.drive.x64"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def build_id(path):
    try:
        out = subprocess.run(["readelf", "-n", path], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (out.stdout or "").splitlines():
        line = line.strip()
        if "Build ID:" in line:
            return line.split("Build ID:", 1)[1].strip()
    return None


def scan(binary, patch, cc, workdir):
    exe = os.path.join(workdir, "test_sigs_" + patch)
    build = subprocess.run([cc, "-O2", "-o", exe, TEST_SIGS, "-DPATCH_" + patch.upper(), "-lm", "-pthread"],
                           capture_output=True, text=True)
    if build.returncode != 0:
        return {"patch": patch, "ok": False, "error": (build.stderr or build.stdout).strip()[-2000:]}
    run = subprocess.run([exe, binary], capture_output=True, text=True, timeout=120)
    text = (run.stdout or "") + (run.stderr or "")
    return {"patch": patch, "ok": run.returncode == 0, "returncode": run.returncode,
            "output": text.strip()[-8000:]}


def main():
    ap = argparse.ArgumentParser(description="Check the Linux engine patches against a BeamNG.drive binary.")
    ap.add_argument("--game-bin", default=None, help="BinLinux/BeamNG.drive.x64 (default: find the Steam copy)")
    ap.add_argument("--cc", default=os.environ.get("CC") or shutil.which("gcc") or shutil.which("cc"),
                    help="C compiler (default: gcc or cc)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    binary = os.path.abspath(os.path.expanduser(args.game_bin or find_game_bin() or ""))
    if not binary or not os.path.isfile(binary):
        sys.exit("game binary not found; pass --game-bin /path/to/BinLinux/BeamNG.drive.x64")
    if not args.cc:
        sys.exit("no C compiler found; install gcc or pass --cc")
    report = {"game_bin": binary, "build_id": build_id(binary), "patches": []}
    with tempfile.TemporaryDirectory(prefix="realng-scan-") as workdir:
        for patch in PATCHES:
            report["patches"].append(scan(binary, patch, args.cc, workdir))
    if args.json:
        json.dump(report, sys.stdout, indent=1, sort_keys=True)
        print()
        return
    print(f"game     {report['game_bin']}")
    print(f"build id {report['build_id'] or '(not readable)'}")
    for got in report["patches"]:
        print(f"\n=== {got['patch']} ===")
        if got.get("error"):
            print("compile failed:\n" + got["error"])
        else:
            print(got.get("output", "(no output)"))
    print("\nReference build the shipped signatures were made from: 0.40.6 "
          "(build id 1ec1c227b48210ede9094f925c42793bffe35aef).")
    print("A different build id with '0 matches' means the patch needs a signature set for that build.")


if __name__ == "__main__":
    main()
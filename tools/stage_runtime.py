#!/usr/bin/env python3
"""Prepare a fresh local source layout; never install services or contact APIs."""
import argparse
from pathlib import Path
import shutil
import tempfile
import os

ROOT = Path(__file__).resolve().parent.parent

def stage(destination):
    destination = Path(destination).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Destination must not exist")
    if not destination.parent.is_dir():
        raise ValueError("Destination parent must exist")
    files = {}
    for directory in ("calendar-sync", "hvac-controller"):
        for source in sorted((ROOT / directory).glob("*.py")):
            if source.name in files:
                raise ValueError("Duplicate module: " + source.name)
            files[source.name] = source
    if not {"calendar_reader.py", "calendar_sync.py", "hvac_calendar_multi.py"} <= files.keys():
        raise ValueError("Incomplete source tree")
    files["requirements.txt"] = ROOT / "requirements.txt"
    # Exclusive creation prevents overwriting any existing installation.
    destination.mkdir(mode=0o700)
    try:
        for name, source in files.items():
            target = destination / name
            with source.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            target.chmod(0o600)
    except Exception:
        # Leave partial output for inspection; never delete an existing tree.
        raise
    return destination

def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "stage"
        stage(dest)
        assert (dest / "calendar_sync.py").is_file()
        assert (dest / "hvac_calendar_multi.py").is_file()
        assert (dest / "requirements.txt").is_file()
        assert not (dest / "churchcrm-api-key.txt").exists()
        assert not (dest / "sync-production").exists()
        assert dest.stat().st_mode & 0o077 == 0
        try:
            stage(dest)
        except FileExistsError:
            pass
        else:
            raise AssertionError("Existing destination accepted")
    print("Source staging self-test passed")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--destination", type=Path)
    group.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    else:
        print("Prepared:", stage(args.destination))
        print("No services, credentials, state or API calls created.")

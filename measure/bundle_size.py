"""Compare the contents of two Apple Silicon application ZIP files."""

import argparse
import hashlib
import json
import plistlib
import stat
import struct
from pathlib import Path
from zipfile import ZipFile


def measure(path, bundle, identifier):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    with ZipFile(path) as archive:
        entries = {}
        for entry in archive.infolist():
            name = entry.filename
            if not name.startswith(bundle + "/") or entry.is_dir():
                continue
            if name in entries or ".." in name.split("/"):
                raise ValueError(f"Ambiguous ZIP member: {name}")
            if not stat.S_ISLNK(entry.external_attr >> 16):
                entries[name] = entry
        contents = bundle + "/Contents/"
        info = plistlib.loads(archive.read(entries[contents + "Info.plist"]))
        if info["CFBundleIdentifier"] != identifier:
            raise ValueError(f"Unexpected application in {path}")
        executable = entries[contents + "MacOS/" + info["CFBundleExecutable"]]
        with archive.open(executable) as stream:
            if stream.read(8) != struct.pack("<II", 0xFEEDFACF, 0x0100000C):
                raise ValueError(f"Expected a single arm64 executable in {path}")
        if archive.testzip() is not None:
            raise ValueError(f"Corrupt ZIP: {path}")
        return {
            "identifier": identifier,
            "version": info["CFBundleShortVersionString"],
            "build": info["CFBundleVersion"],
            "archive_sha256": digest.hexdigest(),
            "files": len(entries),
            "bundle_bytes": sum(entry.file_size for entry in entries.values()),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blood", type=Path)
    parser.add_argument("electron", type=Path)
    args = parser.parse_args()
    blood = measure(args.blood, "Blood Mail/Blood Mail.app", "dev.bloodmail.desktop")
    electron = measure(args.electron, "Inbox Zero.app", "com.getinboxzero.desktop")
    print(json.dumps({
        "blood": blood,
        "electron": electron,
        "percent_smaller": round(100 * (1 - blood["bundle_bytes"] / electron["bundle_bytes"]), 2),
    }, indent=2))

"""Compare the ordered conversations and render output of two offline Blood builds."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from headless import require
from offline_fixture import APP, ROOT, seeded_mailbox


def capture(binary, seed, folder, stage, keys, count):
    png = folder / f"{stage}.png"
    with seeded_mailbox(seed, folder, 10000) as env:
        result = subprocess.run(
            [binary, "--headless-render", png, "--frames", "2"],
            env={**env, "BLOOD_MAIL_KEYS": keys}, capture_output=True,
            text=True, timeout=35, check=True,
        )
    log = result.stderr + result.stdout
    png.with_suffix(".log").write_text(log)
    require("offline=true cached=true" in log, stage)
    values = {}
    for field in ("Rows", "Counts"):
        line = next(line for line in log.splitlines() if line.startswith(field + " "))
        values[field] = json.loads(line.split(" ", 1)[1])
    require(len(values["Rows"]) == count, stage)
    replay = next(line for line in log.splitlines() if line.startswith("Replay events="))
    values["selected"] = int(replay.split("selected_count=")[1].split()[0])
    values["png"] = hashlib.sha256(png.read_bytes()).hexdigest()
    return values


def main(seed, previous, app=APP):
    folder = Path(tempfile.mkdtemp(dir=ROOT / ".build", prefix="thread-rows-"))
    print(folder, flush=True)
    hashes = {}
    for stage, keys, count in [
        ("inbox", "down,x,shift-down", 4500),
        ("unread", "2,down", 1500),
        ("search", "/,type:receipt,enter", 100),
        ("empty", "d", 0),
        ("return", "2,/,type:receipt,escape,1,down", 4500),
    ]:
        before = capture(previous, seed, folder, stage + "-before", keys, count)
        after = capture(app, seed, folder, stage + "-after", keys, count)
        require(before == after, f"{stage} row data or pixels changed")
        if stage == "inbox":
            require(after["selected"] == 2, "Range selection failed")
        hashes[stage] = after["png"]
        print(stage, count, "matched", flush=True)
    report = {
        "before": hashlib.sha256(previous.read_bytes()).hexdigest(),
        "after": hashlib.sha256(app.read_bytes()).hexdigest(),
        "frames": hashes,
    }
    (folder / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("previous", type=Path)
    parser.add_argument("--app", type=Path, default=APP, help="Path to the packaged BloodMail executable")
    args = parser.parse_args()
    main(args.seed.resolve(), args.previous.resolve(), args.app.resolve())

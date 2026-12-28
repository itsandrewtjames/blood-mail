"""Compare two Blood Mail executables on identical offline focus transitions."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from headless import require
from offline_fixture import seeded_mailbox
from retention import NAVIGATION

SEARCH = "click:430:32,type:receipt,"
TABLE = (
    "c,click:720:168,type:mira@example.com,click:720:210,type:Print costs,"
    "click:747:656,type:Paper,enter,type:Price,enter,type:Ivory,enter,type:£24,"
    "click:809:691,cmd-z,cmd-shift-z,type:Stone,enter,type:£32"
)
CASES = {
    "Commit search": (SEARCH + "enter,j,j", ["cursor=2", "rows=100", "search_bytes=7"]),
    "Cancel search": (SEARCH + "escape,j,j", ["cursor=2", "rows=4500", "search_bytes=0"]),
    "Ten cancellations": (",".join([SEARCH + "escape,j,k"] * 10), ["cursor=0", "rows=4500", "search_bytes=0"]),
    "Mailbox cycle": (NAVIGATION + "click:1100:120,down,enter", ["writing=false", "rows=4500"]),
    "Command palette": ("cmd-k,type:unread", ["panel=commands"]),
    "Advanced search": ("cmd-shift-f,type:receipt", ["panel=advanced-search"]),
    "Undo and redo": ("c,click:720:247,type:Hi,enter,type:Two,enter,type:Three,cmd-z,cmd-shift-z", ["writing=true", "body_bytes=12"]),
    "Table editing": (TABLE, ["writing=true", "body_bytes=33"]),
    "Scroll to caret": ("c,click:720:247," + "".join(f"type:L{i},enter," for i in range(15)) + "type:End", ["writing=true", "body_bytes=53"]),
}


def capture(app, seed, image, keys, expected):
    with seeded_mailbox(seed, image.parent, 10000) as env:
        result = subprocess.run(
            [app, "--headless-render", image, "--frames", "2"],
            env={**env, "BLOOD_MAIL_KEYS": keys}, text=True, capture_output=True,
            check=True, timeout=30,
        )
    log = result.stdout + "\n" + result.stderr
    replay, = re.findall(r"^Replay events=.*$", log, re.M)
    frames, = re.findall(r"^\s*Metal submit: n=(\d+)", log, re.M)
    require(set(expected + ["offline=true", "cached=true"]) <= set(replay.split()), replay)
    require(int(frames) > 0 and image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), image)
    return int(frames), replay


def compare(seed, before, after, out):
    out.mkdir()
    records = {}
    html = ['<!doctype html><meta charset=utf-8><title>Blood Mail · Focus</title>',
            '<style>body{max-width:960px;margin:auto;padding:3vw;background:#191a1c;color:#eee;font:16px system-ui}img{width:100%}summary{padding:14px;cursor:pointer;border-bottom:1px solid #555}</style>',
            '<h1>Blood Mail · Keyboard focus</h1><p>Metal submissions before and after the change. Both apps used the same 10,000-message fixture. Each pair produced identical PNGs and replay state. Expand a row to view its final frame.</p>']
    for index, (title, (keys, expected)) in enumerate(CASES.items()):
        first = out / f"before-{index}.png"
        second = out / f"after-{index}.png"
        old, previous = capture(before, seed, first, keys, expected)
        new, current = capture(after, seed, second, keys, expected)
        require(previous == current and first.read_bytes() == second.read_bytes(), title)
        records[title] = {"before": old, "after": new, "replay": current,
                          "png_sha256": hashlib.sha256(second.read_bytes()).hexdigest()}
        html.append(f'<details><summary>{title} · {old} → {new}</summary><img src="{second.name}" alt="{title}"></details>')
        print(title, old, new)
    hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in
              [("before", before), ("after", after), ("seed", seed)]}
    (out / "frames.json").write_text(json.dumps({"sha256": hashes, "cases": records}, indent=2))
    (out / "index.html").write_text("".join(html))
    case = records["Ten cancellations"]
    require(case["after"] <= case["before"] - 10, "Expected one fewer submission per cancellation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("seed", "before", "after", "out"):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    compare(args.seed.resolve(), args.before.resolve(), args.after.resolve(), args.out.resolve())

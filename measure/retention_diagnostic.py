"""Compare two --breakdown runs, checking binaries and frame hashes against thread_rows.py."""

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

from headless import require
from retention import CYCLES, MIB, WARMUP, checkpoint_delta, retention_issues, thread_counts
from retention_report import chart, graphics_report


def load_run(path, digest, *, require_graphics=True):
    data = json.loads((path / "retention.json").read_text())
    require(re.fullmatch("[a-f0-9]{64}", digest), "Invalid build hash")
    require(data["binary"] == digest, "Replay and diagnostic builds differ")
    require(not data.get("popout"), "Expected the single-window workload")
    marks = data["checkpoints"]
    require(data["warmup"] == WARMUP and len(marks) == CYCLES + 1, "Incomplete checkpoints")
    require(data["cooldown"], "Missing cooldown")
    breakdown = "categories" in marks[0]
    require(breakdown or not require_graphics, "Run retention.py with --breakdown")
    for point in marks + data["cooldown"]:
        require(("categories" in point) == breakdown, "Incomplete graphics samples")
        require(0 <= point["workqueue_threads"] <= point["threads"], "Invalid workqueue count")
    require(data["delta"] == checkpoint_delta(marks), "Invalid delta")
    return data


def summary(data, issues=None):
    marks = data["checkpoints"]
    if issues is None:
        issues = retention_issues(data["delta"], thread_counts(marks))
    status = "Failed" if issues else "Passed"
    rows = []
    for label, point in [("Baseline", marks[0]), ("Cycle 30", marks[-1]), ("Cooldown", data["cooldown"][-1])]:
        graphics = point["categories"]["unmapped_graphics"]
        physical = point["categories"]["physical"]
        queue = point["workqueue_threads"]
        rows.append(
            f'<tr><th>{label}</th><td>{point["footprint"]/MIB:.2f}</td>'
            f'<td>{point["rss"]/MIB:.2f}</td><td>{physical/MIB:.2f}</td><td>{graphics/MIB:.2f}</td>'
            f'<td>{queue}</td><td>{point["threads"] - queue}</td><td>{point["descriptors"]}</td></tr>'
        )
    return f"""<h2>{data['binary'][:12]} · {status}</h2><p>{" ".join(issues)}</p>
    <table><tr><th>Checkpoint</th><th>Footprint</th><th>RSS</th><th>Later total</th><th>Graphics</th>
    <th>Workqueue</th><th>Other threads</th><th>Open files</th></tr>{''.join(rows)}</table>
    <p>Largest absolute difference between the first and later footprint measurements across all 31 checkpoints was
    {max(abs(m["categories"]["physical"] - m["footprint"]) for m in marks)/MIB:.2f} MiB.</p>
    {chart(marks, 'Physical footprint', 'Baseline', 'Cycle 30')}
    {graphics_report(marks)}"""


def export(folder, before, after):
    diff = json.loads((folder / "comparison.json").read_text())
    runs = [load_run(before, diff["before"]), load_run(after, diff["after"])]
    require(runs[0]["idle_seconds"] == runs[1]["idle_seconds"], "Different idle periods")
    require((before / "end.png").read_bytes() == (after / "end.png").read_bytes(), "Final frames differ")
    frames = []
    for name in ["inbox", "unread", "search", "empty", "return"]:
        for revision in ["before", "after"]:
            image = (folder / f"{name}-{revision}.png").read_bytes()
            require(hashlib.sha256(image).hexdigest() == diff["frames"][name], "Screenshot mismatch")
        url = base64.b64encode(image).decode()
        frames.append(f'<figure><figcaption>{name.title()}</figcaption><img src="data:image/png;base64,{url}" alt="{name}"></figure>')
    report = f"""<!doctype html><meta charset="utf-8"><title>Blood Mail · Memory diagnostics</title>
    <style>body{{margin:4vw auto;padding:0 3vw;max-width:1040px;background:#15171b;color:#e2e7ef;font:16px/1.55 system-ui}}
    table,img,svg{{width:100%}}th,td{{text-align:right;padding:8px;border-bottom:1px solid #353944}}
    th:first-child{{text-align:left}}svg{{margin:20px 0}}p{{max-width:85ch;color:#b7c1d2}}
    figure{{margin:1em 0}}figcaption{{margin-bottom:8px}}h2{{color:#94c7ff}}</style>
    <h1>Blood Mail · Memory diagnostics</h1>
    <p>10,000 synthetic messages on macOS. Each process idled for {runs[0]['idle_seconds']} seconds,
    warmed up for three cycles and repeated the same 30 cycles offscreen. Each cycle scrolls,
    opens a thread, searches, changes splits and discards a draft.</p>
    <p>Memory in MiB. Charts show physical footprint with independent scales. Later total and Graphics are from the same subsequent macOS footprint observation. Graphics includes only owned unmapped graphics. Compare it with Later total because allocations can change between calls. Thread counts include system workqueues.
    The cycle 30 check allows up to 10 MiB growth and no additional threads or file descriptors.
    Cooldown is informational. These instrumented runs do not establish release performance.</p>
    <h3>Before</h3>{summary(runs[0])}<h3>After</h3>{summary(runs[1])}
    <h2>Matching screenshots</h2><p>Separate replays produced byte-identical PNGs before and after the change.</p>
    {''.join(frames)}"""
    (folder / "diagnostic.html").write_text(report)


if __name__ == "__main__":
    export(*(Path(arg) for arg in sys.argv[1:]))

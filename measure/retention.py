"""Sample only the spawned headless Blood process on macOS."""

import argparse
import ctypes as c
import hashlib
import json
import os
import re
import selectors
import subprocess
import tempfile
import time
from pathlib import Path

from headless import require
from offline_fixture import APP, ROOT, seeded_mailbox

NAVIGATION = "down," * 24 + (
    "probe,enter,probe,escape,click:430:32,type:receipt,probe,escape,click:96:124,"
    "2,probe,1,c,click:720:247,type:Notes,"
)
DISCARD = "click:1100:120,down,enter,settle,settle,settle,settle"
CYCLE = NAVIGATION + "probe," + DISCARD
POPOUT_CYCLE = (
    NAVIGATION + "cmd-shift-o,mailbox-j,mailbox-enter,probe,"
    "mailbox-escape,mailbox-k,cmd-shift-o," + DISCARD
)
WARMUP = 3
CYCLES = 30
COOLDOWN = 40
LONG_COOLDOWN = 600
LIB = c.CDLL("/usr/lib/libproc.dylib")
MIB = 1024**2
RETENTION_LIMIT = 10 * MIB
TIMEBASE = (c.c_uint32 * 2)()
require(c.CDLL(None).mach_timebase_info(c.byref(TIMEBASE)) == 0, "Missing timebase")


def sample(pid, start):
    # Darwin rusage_info_v2, proc_taskinfo and proc_fdinfo from the macOS SDK.
    usage = (c.c_uint64 * 20)()
    task = (c.c_uint32 * 24)()
    descriptors = (c.c_uint64 * 4096)()
    require(LIB.proc_pid_rusage(pid, 2, c.byref(usage)) == 0, "Missing process usage")
    require(
        LIB.proc_pidinfo(pid, 4, 0, c.byref(task), c.sizeof(task)) == c.sizeof(task),
        "Missing task counters",
    )
    # Track the macOS workqueue separately to identify OS worker-pool changes.
    queue = (c.c_uint32 * 4)()
    queue_bytes = LIB.proc_pidinfo(pid, 12, 0, c.byref(queue), c.sizeof(queue))
    size = LIB.proc_pidinfo(pid, 1, 0, c.byref(descriptors), c.sizeof(descriptors))
    require(
        0 < size < c.sizeof(descriptors) and size % 8 == 0, "Invalid descriptor list"
    )
    return {
        "seconds": time.monotonic() - start,
        "interrupt_wakeups": usage[5],
        "context_switches": task[20],
        "disk_read_bytes": usage[18],
        "disk_written_bytes": usage[19],
        "rss": usage[8],
        "footprint": usage[9],
        "threads": task[21],
        "workqueue_threads": queue[0] if queue_bytes == c.sizeof(queue) else None,
        "descriptors": size // 8,
        "cpu_ns": (usage[2] + usage[3]) * TIMEBASE[0] // TIMEBASE[1],
    }


def verify(line, step, popout=False, *, settled=False):
    fields = dict(item.split("=") for item in line.split()[1:])
    expected = {
        "rows": 4500,
        "cursor": 0,
        "reader": "false",
        "writing": "false",
        "body": 0,
        "minimized": "false",
        "split": 0,
        "search": 0,
        "settled": "true" if settled else "false",
    }
    if step in (0, 1):
        expected.update(cursor=24, reader="true" if step else "false")
        require(int(fields["offset"]) > 0, "List did not scroll")
    elif step == 2:
        expected.update(rows=100, search=7)
    elif step == 3:
        expected.update(rows=1500, split=1)
    elif step == 4:
        expected.update(writing="true", body=5)
        if popout:
            expected.update(cursor=1, reader="true")
    else:
        expected.update(settled="true", offset=0)
    require(all(fields[k] == str(v) for k, v in expected.items()), line)


def footprint_breakdown(pid):
    result = subprocess.run(
        ["/usr/bin/footprint", "-f", "bytes", str(pid)],
        check=True, text=True, capture_output=True, timeout=3,
    )
    physical = re.findall(r"phys_footprint:\s+(\d+)", result.stdout)
    graphics = re.findall(
        r"^\s*(\d+) B.*Owned physical footprint \(unmapped\) \(graphics\)\s*$",
        result.stdout, re.MULTILINE,
    )
    require(len(physical) == len(graphics) == 1, "Missing macOS graphics counters")
    return {"physical": int(physical[0]), "unmapped_graphics": int(graphics[0])}


def verify_probe(line, index, idle, popout):
    step = index - 2 * idle
    cycle = 0 <= step < (WARMUP + CYCLES) * 9
    verify(line, step % 9 if cycle else 5, popout)
    return step, cycle


def expected_probes(idle, cooldown=COOLDOWN):
    return idle * 2 + (WARMUP + CYCLES) * 9 + cooldown


def monitor(proc, out, idle, breakdown, popout, cooldown):
    start = time.monotonic()
    next_sample = start + 0.25
    marks, trace, stages = [], [], []
    buffer = b""
    probes = 0
    with selectors.DefaultSelector() as events, (out / "run.log").open("wb") as log:
        events.register(proc.stderr, selectors.EVENT_READ)
        while True:
            now = time.monotonic()
            require(now - start < idle + 210 + (cooldown - COOLDOWN) * 0.6, "Replay timed out")
            if events.select(max(0, next_sample - now)):
                chunk = os.read(proc.stderr.fileno(), 65536)
                if not chunk:
                    break
                log.write(chunk)
                buffer += chunk
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    if not raw.startswith(b"Probe "):
                        continue
                    step, cycle = verify_probe(raw.decode(), probes, idle, popout)
                    mark = sample(proc.pid, start)
                    if cycle:
                        stages.append(mark)
                    if not cycle or step % 9 == 8:
                        if breakdown and (cycle or step >= 0 or step == -1):
                            mark["categories"] = footprint_breakdown(proc.pid)
                        if breakdown and cycle:
                            mark["after_breakdown"] = sample(proc.pid, start)
                            proc.stdin.write(b"\x01")
                            proc.stdin.flush()
                        marks.append(mark)
                    probes += 1
                    if probes % 120 == 0:
                        log.flush()
            if time.monotonic() >= next_sample:
                if proc.poll() is None:
                    trace.append(sample(proc.pid, start))
                next_sample += 0.25
    require(proc.wait(timeout=10) == 0, "Client failed")
    require(probes == expected_probes(idle, cooldown), "Incomplete replay")
    return marks, trace, stages


def checkpoint_delta(marks):
    require(len(marks) == CYCLES + 1, "Incomplete checkpoints")
    return {key: marks[-1][key] - marks[0][key]
            for key in ("footprint", "rss", "threads", "descriptors")}


def thread_series(marks):
    queue = [point.get("workqueue_threads") for point in marks]
    if None in queue:
        return None
    other = [point["threads"] - count for point, count in zip(marks, queue)]
    require(min(queue + other) >= 0, "Invalid macOS workqueue thread count")

    return {"workqueue": queue, "other": other}


def thread_counts(marks):
    groups = thread_series(marks)
    if groups is None:
        return None

    def counts(series):
        baseline = series[0]
        last_normal = max(i for i, value in enumerate(series) if value <= baseline)
        return {
            "baseline": baseline,
            "peak": max(series),
            "final": series[-1],
            "above_baseline_since": last_normal + 1 if series[-1] > baseline else None,
        }

    return {key: counts(values) for key, values in groups.items()}


def retention_issues(delta, counts):
    issues = []
    if delta["footprint"] > RETENTION_LIMIT:
        issues.append("Physical footprint grew by more than 10 MiB.")
    for resource in ("threads", "descriptors"):
        if delta[resource] > 0:
            issues.append(f"Additional {resource} at cycle {CYCLES}: {delta[resource]}.")
    if counts and counts["other"]["above_baseline_since"] is not None:
        extra = counts["other"]["final"] - counts["other"]["baseline"]
        issues.append(f"Additional threads outside the macOS workqueue at cycle {CYCLES}: {extra}.")
    return issues


def main(seed, idle, breakdown, popout=False, app=APP, cooldown=COOLDOWN):
    out = Path(tempfile.mkdtemp(dir=ROOT / ".build", prefix="retention-"))
    print(out, flush=True)
    binary = hashlib.sha256(app.read_bytes()).hexdigest()
    fixture = hashlib.sha256(seed.read_bytes()).hexdigest()
    with seeded_mailbox(seed, out, 10000) as env:
        cycle = POPOUT_CYCLE if popout else CYCLE
        if breakdown:
            cycle = cycle.removesuffix("settle") + "checkpoint"
        env["BLOOD_MAIL_KEYS"] = (
            "down,up,"
            + "settle," * (2 * idle)
            + ",".join([cycle] * (WARMUP + CYCLES))
            + ",settle" * cooldown
        )
        with subprocess.Popen(
            [app, "--headless-render", out / "end.png", "--frames", "2"],
            env=env,
            stdin=subprocess.PIPE if breakdown else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        ) as proc:
            try:
                marks, trace, stages = monitor(proc, out, idle, breakdown, popout, cooldown)
            finally:
                if proc.poll() is None:
                    proc.kill()
    checkpoints = marks[idle * 2 + WARMUP - 1 : -cooldown]
    totals = checkpoint_delta(checkpoints)
    require(hashlib.sha256(app.read_bytes()).hexdigest() == binary, "Build changed")
    require(hashlib.sha256(seed.read_bytes()).hexdigest() == fixture, "Fixture changed")
    data = {
        "binary": binary,
        "popout": popout,
        "seed": fixture,
        "idle_seconds": idle,
        "warmup": WARMUP,
        "cycles": CYCLES,
        "delta": totals,
        "checkpoints": checkpoints,
        "trace": trace,
        "stages": stages,
        "cooldown_samples": cooldown,
        "cooldown": marks[-cooldown:],
        "idle": marks[: idle * 2],
    }
    (out / "retention.json").write_text(json.dumps(data, indent=2) + "\n")
    print(totals)
    issues = retention_issues(totals, thread_counts(checkpoints))
    require(not issues, " ".join(issues))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("idle", type=int, nargs="?", default=300)
    parser.add_argument(
        "--breakdown", action="store_true",
        help="Sample macOS footprint categories separately at each cycle endpoint.",
    )
    parser.add_argument(
        "--popout", action="store_true",
        help="Detach the composer and operate the mailbox in a second offscreen window each cycle.",
    )
    parser.add_argument("--app", type=Path, default=APP, help="Path to the connected BloodMail executable.")
    parser.add_argument("--long-cooldown", action="store_true",
                        help="Observe five minutes after cycle 30 without moving its checkpoint.")
    args = parser.parse_args()
    if args.idle <= 0:
        parser.error("Idle time must be positive")
    main(args.seed.resolve(), args.idle, args.breakdown, args.popout, args.app.resolve(),
         LONG_COOLDOWN if args.long_cooldown else COOLDOWN)

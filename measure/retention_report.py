"""Export checked macOS resource samples and separate native replay screenshots."""

import argparse
import hashlib
import json
import math
import shutil
import statistics
import subprocess
from pathlib import Path

from headless import require
from offline_fixture import APP, seeded_mailbox
from reader_memory_report import view_section
from retention import (
    COOLDOWN, LONG_COOLDOWN, CYCLE, CYCLES, MIB, RETENTION_LIMIT, POPOUT_CYCLE, WARMUP,
    checkpoint_delta, expected_probes, retention_issues, thread_counts, thread_series, verify, verify_probe,
)

STAGES = [
    "Scroll inbox",
    "Open thread",
    "Search for receipt",
    "Switch to Unread",
    "Compose",
]


def screenshots(folder, seed, popout=False, app=APP):
    # Separate processes keep PNG encoding and writes outside the measurement.
    prefix = ""
    cycle = POPOUT_CYCLE if popout else CYCLE
    for i, keys in enumerate(cycle.split("probe,")[:-1]):
        prefix += keys + "probe,"
        image = folder / f"step-{i}.png"
        with seeded_mailbox(seed, folder, 10000) as env:
            if popout and i == 4:
                reference = folder / "mailbox.png"
                reference.unlink(missing_ok=True)
                env["BLOOD_MAIL_REFERENCE_PNG"] = str(reference)
                env["BLOOD_MAIL_MODE"] = "verify"
            p = subprocess.run(
                [app, "--headless-render", image, "--frames", "2"],
                env={**env, "BLOOD_MAIL_KEYS": prefix[:-1]},
                timeout=20,
                capture_output=True,
                text=True,
                check=True,
            )
        probes = [line for line in p.stderr.splitlines() if line.startswith("Probe ")]
        require(len(probes) == i + 1 and image.stat().st_size > 0, image)
        verify(probes[-1], i, popout)
        if popout and i == 4:
            require(reference.stat().st_size > 0 and "Composer detached=true" in p.stderr,
                    "Detached composer or reference window missing")


def chart(samples, label, start, end):
    values = [row["footprint"] / MIB for row in samples]
    lo = math.floor(min(values)) - 1
    hi = math.ceil(max(values)) + 1
    points = " ".join(
        f"{60 + 805 * i / (len(values) - 1):.1f},{20 + 160 * (hi - v) / (hi - lo):.1f}"
        for i, v in enumerate(values)
    )
    return f"""<svg role="img" aria-label="{label}" viewBox="0 0 880 216">
      <path d="M60 20H865 M60 100H865 M60 180H865" stroke="#363d48" fill="none"/>
      <g fill="#b9c4d9" font-size="13"><text x="0" y="25">{hi} MiB</text><text x="0" y="185">{lo} MiB</text>
      <text x="60" y="207">{start}</text><text x="865" y="207" text-anchor="end">{end}</text></g>
      <polyline points="{points}" fill="none" stroke="#66d5ba" stroke-width="2"/></svg>"""


def verify_samples(data, seconds):
    marks = data["checkpoints"]
    idle = data["idle"]
    trace = data["trace"]
    require(data["cycles"] == CYCLES and data["warmup"] == WARMUP, "Incomplete cycles")
    require(data["delta"] == checkpoint_delta(marks), "Reported growth differs from the sampled endpoints")
    cooldown = data.get("cooldown_samples", COOLDOWN)
    require(cooldown in (COOLDOWN, LONG_COOLDOWN) and len(data["cooldown"]) == cooldown,
            "Incomplete cooldown")
    require(data["cooldown"][-1]["seconds"] - marks[-1]["seconds"] >= cooldown / 2,
            "Cooldown too short")
    require(len(idle) == seconds * 2 and idle[-1]["seconds"] >= seconds, f"Expected {seconds} seconds idle")
    require(len(trace) >= seconds * 4 and trace[0]["seconds"] <= 1
            and trace[-1]["seconds"] >= data["cooldown"][-1]["seconds"] - 0.5,
            "Trace does not cover the full workload")
    for series in (idle + marks + data.get("cooldown", []), trace):
        for prev, row in zip(series, series[1:]):
            require(prev["seconds"] < row["seconds"], "Unordered resource samples")
            require(prev["cpu_ns"] <= row["cpu_ns"], "CPU counter decreased")

def over_limit_cycles(values):
    return [i for i, value in enumerate(values) if value - values[0] > RETENTION_LIMIT]


def summarize(data):
    marks = data["checkpoints"]
    idle = data["idle"]
    trace = data["trace"]
    verify_samples(data, 300)
    delta = data["delta"]
    settled = idle[9:]
    seconds = settled[-1]["seconds"] - settled[0]["seconds"]
    footprints = sorted(m["footprint"] for m in settled)
    first = statistics.median(m["footprint"] for m in marks[1:6])
    last = statistics.median(m["footprint"] for m in marks[-5:])
    cpu = (settled[-1]["cpu_ns"] - settled[0]["cpu_ns"]) / 1e7 / seconds
    idle_issues = []
    if footprints[-1] > 200 * MIB:
        idle_issues.append("Settled list exceeded 200 MiB.")
    if cpu > 1:
        idle_issues.append("Average idle CPU exceeded 1% of one core.")
    counts = thread_counts(marks)
    stats = {
        "idle_seconds_after_settle": seconds,
        "one_core_percent": cpu,
        "idle_issues": idle_issues,
        "over_limit_cycles": over_limit_cycles([m["footprint"] for m in marks]),
        "retained_mib": delta["footprint"] / MIB,
        "thread_counts": counts,
        "worker_history": {
            "idle": worker_history(settled),
            "checkpoints": worker_history(marks),
            "cooldown": worker_history(data["cooldown"]),
        },
        "retention_issues": retention_issues(delta, counts),
        "max_trace_gap_seconds": max(b["seconds"] - a["seconds"] for a, b in zip(trace, trace[1:])),
        "idle_median_mib": statistics.median(footprints) / MIB,
        "idle_p95_mib": footprints[math.ceil(len(footprints) * 0.95) - 1] / MIB,
        "idle_max_mib": footprints[-1] / MIB,
        "first_five_median_mib": first / MIB,
        "last_five_median_mib": last / MIB,
        "trace_peak_mib": max(row["footprint"] for row in trace) / MIB,
    }
    if all("categories" in m for m in marks):
        # Use the physical total measured by the same footprint call as graphics.
        # The earlier process sample can precede the release of a render target.
        readings = [point["categories"] for point in marks]
        physical = [r["physical"] for r in readings]
        graphics = [r["unmapped_graphics"] for r in readings]
        remainder = [total - gpu for total, gpu in zip(physical, graphics)]
        require(min(graphics + remainder) >= 0, "Invalid graphics categories")
        stats["paired_over_limit_cycles"] = over_limit_cycles(physical)
        stats["remainder_over_limit_cycles"] = over_limit_cycles(remainder)
        stats["graphics_crossings"] = sorted(
            set(stats["paired_over_limit_cycles"]) - set(stats["remainder_over_limit_cycles"])
        )
        for name, values in (("graphics", graphics), ("remainder", remainder)):
            stats[f"{name}_medians_mib"] = [
                statistics.median(window) / MIB for window in (values[1:6], values[-5:])
            ]
    if "stages" in data:
        stats["stages"] = stage_metrics(data["stages"], marks)
        stats["discard_probes"] = discard_metrics(data["stages"])
    return stats


def stage_metrics(stages, checkpoints):
    # Each cycle ends with four half-second settle probes. Treat discard and
    # the entire settling period as one interval so every byte is counted once.
    require(len(stages) == (WARMUP + CYCLES) * 9, "Incomplete stage samples")
    require(stages[WARMUP * 9 - 1::9] == checkpoints, "Stage and cycle checkpoints differ")
    for start, end in zip(stages, stages[1:]):
        require(start["seconds"] < end["seconds"], "Unordered stage samples")
        for key in ("cpu_ns", "disk_read_bytes", "disk_written_bytes"):
            require(start[key] <= end[key], f"Stage counter decreased: {key}")
    results = []
    for i, label in enumerate([*STAGES, "Discard and settle"]):
        intervals = [
            (stages[base + i - 1], stages[base + (8 if i == 5 else i)])
            for base in range(WARMUP * 9, len(stages), 9)
        ]

        def changes(key):
            return [end[key] - start[key] for start, end in intervals]

        results.append(dict(
            stage=label,
            median_cpu_ms=statistics.median(changes("cpu_ns")) / 1e6,
            median_footprint_delta_mib=statistics.median(changes("footprint")) / MIB,
            median_rss_delta_mib=statistics.median(changes("rss")) / MIB,
            read_bytes=sum(changes("disk_read_bytes")),
            written_bytes=sum(changes("disk_written_bytes")),
        ))
    return results


def discard_metrics(stages):
    rows = []
    compose = stages[WARMUP * 9 + 4::9]
    for offset in range(5, 9):
        baseline, *samples = stages[(WARMUP - 1) * 9 + offset::9]
        elapsed = [end["seconds"] - start["seconds"] for start, end in zip(compose, samples)]
        footprints = [point["footprint"] for point in samples]
        rows.append(dict(
            median_elapsed_ms=statistics.median(elapsed) * 1000,
            baseline_mib=baseline["footprint"] / MIB,
            median_mib=statistics.median(footprints) / MIB,
            final_mib=footprints[-1] / MIB,
            growth_mib=(footprints[-1] - baseline["footprint"]) / MIB,
            rss_growth_mib=(samples[-1]["rss"] - baseline["rss"]) / MIB,
        ))
    return rows


def discard_table(rows):
    if not rows:
        return ""
    cells = "".join(
        f'<tr><td>{i}</td><td>{r["median_elapsed_ms"]:.0f} ms</td>'
        f'<td>{r["baseline_mib"]:.2f}</td><td>{r["median_mib"]:.2f}</td>'
        f'<td>{r["final_mib"]:.2f}</td><td>{r["growth_mib"]:+.2f}</td>'
        f'<td>{r["rss_growth_mib"]:+.2f}</td></tr>'
        for i, r in enumerate(rows, 1)
    )
    return f"""<h2>After discarding a draft</h2>
<p>Each row compares the same probe in the last warmup and cycle 30. Time is the median
since the compose probe across 30 cycles, including dismissal. Memory is in MiB.
Only probe 4 determines the retention result.</p>
<div style="overflow:auto"><table><tr><th>Probe</th><th>Elapsed</th><th>Warmup</th>
<th>Median footprint</th><th>Cycle 30</th><th>Footprint change</th><th>RSS change</th></tr>
{cells}</table></div>"""


def stage_table(rows):
    if not rows:
        return ""
    cells = "".join(
        f'<tr><td>{row["stage"]}</td><td>{row["median_cpu_ms"]:.2f}</td>'
        f'<td>{row["median_footprint_delta_mib"]:+.2f}</td><td>{row["median_rss_delta_mib"]:+.2f}</td>'
        f'<td>{row["read_bytes"] / MIB:.2f}</td><td>{row["written_bytes"] / MIB:.2f}</td></tr>'
        for row in rows
    )
    return f"""<h2>Between workflow probes</h2>
<p>Median process CPU time and memory changes per interval. Disk counters total all 30 cycles.
These intervals include background work. macOS may account for writes after the originating action.</p>
<div style="overflow:auto"><table><tr><th>Through step</th><th>CPU ms</th><th>Footprint Δ MiB</th>
<th>RSS Δ MiB</th><th>Read MiB</th><th>Written MiB</th></tr>{cells}</table></div>"""


def worker_history(points):
    groups = thread_series(points)
    if groups is None:
        return None

    def changes(values):
        pairs = list(zip(values, values[1:]))
        return dict(low=min(values), high=max(values), final=values[-1],
                    increases=sum(a < b for a, b in pairs),
                    decreases=sum(a > b for a, b in pairs))

    return {key: changes(values) for key, values in groups.items()}


def worker_table(history):
    rows = []
    for phase, name in (("idle", "Settled inbox"), ("checkpoints", "Cycle endpoints"), ("cooldown", "Cooldown")):
        counts = history[phase]
        if counts is None:
            continue
        for key, group in (("workqueue", "macOS workqueue"), ("other", "Other threads")):
            point = counts[key]
            rows.append(f"<tr><td>{name} · {group}</td><td>{point['low']}–{point['high']}</td>"
                        f"<td>{point['increases']}</td><td>{point['decreases']}</td><td>{point['final']}</td></tr>")
    if not rows:
        return ""
    return ("<h2>Thread counts by phase</h2>"
            "<p>Rises and falls count changes between consecutive observations within each phase. "
            "Counts do not identify individual threads. A net increase at cycle 30 still fails the check.</p>"
            "<table><tr><th>Phase and group</th><th>Range</th><th>Rises</th><th>Falls</th><th>Final</th></tr>"
            + "".join(rows) + "</table>")


def component_chart(label, values):
    delta = (values[-1] - values[0]) / MIB
    samples = [{"footprint": value} for value in values]
    return f"""<h3>{label}</h3>
<p>Range {min(values)/MIB:.2f} to {max(values)/MIB:.2f} MiB. Change since warmup {delta:+.2f} MiB.</p>
{chart(samples, label, "Warmup", f"Cycle {len(values)-1}")}"""


def graphics_report(marks):
    if not any("after_breakdown" in m for m in marks):
        return ""
    rows = []
    graphics_samples, remainder = [], []
    for index, point in enumerate(marks):
        after = point["after_breakdown"]
        detail = point["categories"]
        seconds = after["seconds"] - point["seconds"]
        require(0 < seconds < 4, "Missing or delayed graphics sample")
        graphics = detail["unmapped_graphics"]
        require(0 <= graphics <= detail["physical"], "Invalid graphics footprint")
        graphics_samples.append(graphics)
        remainder.append(detail["physical"] - graphics)
        values = [
            "Warmup" if index == 0 else str(index),
            f"{point['footprint']/MIB:.2f}",
            f"{detail['physical']/MIB:.2f}",
            f"{graphics/MIB:.2f}",
            f"{(detail['physical'] - graphics)/MIB:.2f}",
            f"{after['footprint']/MIB:.2f}",
            f"{seconds*1000:.0f}",
        ]
        rows.append("<tr>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>")
    return f"""<h2>Graphics during quiet checkpoints</h2>
<p>The first footprint sample determines the pass or fail result. The replay then pauses input while macOS measures the total and unmapped graphics together. The remainder includes all other memory. The final sample is taken before input resumes. All sizes are in MiB. The charts use independent vertical scales.</p>
{component_chart("Unmapped graphics", graphics_samples)}
{component_chart("Remaining physical footprint", remainder)}
<div style="overflow:auto"><table><tr><th>Cycle</th><th>First</th><th>macOS total</th><th>Graphics</th>
<th>Remainder</th><th>Final</th><th>Pause (ms)</th></tr>{''.join(rows)}</table></div>"""


def export(run, seed, views=None, app=APP):
    data = json.loads((run / "retention.json").read_text())
    require(
        hashlib.sha256(app.read_bytes()).hexdigest() == data["binary"],
        "Different Blood executable",
    )
    fixture = hashlib.sha256(seed.read_bytes()).hexdigest()
    if "seed" in data:
        require(data["seed"] == fixture, "Different fixture executable")
    marks = data["checkpoints"]
    idle = data["idle"]
    stats = summarize(data)
    stats["binary"] = data["binary"]
    stats["replay_seed"] = fixture
    require((run / "end.png").stat().st_size > 0, "Missing final screenshot")
    report = run / "report"
    report.mkdir(exist_ok=True)
    view_html = ""
    if views is not None:
        view_html, stats["views"] = view_section(views, report, data["binary"], fixture)
    popout = data.get("popout", False)
    idle_seconds = data["idle_seconds"]
    require(idle_seconds == 300, "Unexpected idle duration")
    probes = [line for line in (run / "run.log").read_text().splitlines() if line.startswith("Probe ")]
    require(len(probes) == expected_probes(idle_seconds, len(data["cooldown"])), "Incomplete measured workflow")
    for index, line in enumerate(probes):
        verify_probe(line, index, idle_seconds, popout)
    stats["popout"] = popout
    stats["verified_probes"] = len(probes)
    (report / "probes.txt").write_text("\n".join(probes) + "\n")
    screenshots(report, seed, popout, app)
    for name in ["retention.json", "end.png"]:
        shutil.copyfile(run / name, report / name)
    settled = idle[9:]
    cpu = stats["one_core_percent"]
    floor = stats["idle_median_mib"]
    (report / "summary.json").write_text(json.dumps(stats, indent=2) + "\n")
    delta = stats["retained_mib"]
    issues = stats["retention_issues"].copy()
    idle_result = " ".join(stats["idle_issues"]) or "Within the 200 MiB list and 1% idle CPU targets."
    for resource in ("threads", "descriptors"):
        if data["delta"][resource] > 0:
            first = next(
                i for i, m in enumerate(marks) if m[resource] > marks[0][resource]
            )
            issues.append(
                f"The first increase in {resource} was at cycle {first}. The final count remained above baseline."
            )
    outcome = (
        "Retention check failed. " + " ".join(issues)
        if issues
        else "Retention checks passed."
    )
    counts = stats["thread_counts"]
    if counts:
        for key, label in [("workqueue", "macOS workqueue"), ("other", "non-workqueue")]:
            start = counts[key]["above_baseline_since"]
            if start is not None:
                outcome += f" The {label} count exceeded baseline at every checkpoint from cycle {start} through cycle {CYCLES}."
    else:
        outcome += " The macOS workqueue breakdown was unavailable."
    trends = f"""<p>At {len(stats['over_limit_cycles'])} of {CYCLES} checkpoints the footprint was
more than {RETENTION_LIMIT // MIB} MiB above warmup. Only cycle {CYCLES} determines the retention result.</p>"""
    if "graphics_medians_mib" in stats:
        graphics = stats["graphics_medians_mib"]
        remainder = stats["remainder_medians_mib"]
        trends += f"""<p>In the separate macOS samples, {len(stats['paired_over_limit_cycles'])}
checkpoints exceeded the same growth limit. At {len(stats['graphics_crossings'])} of those checkpoints,
growth excluding unmapped graphics stayed within the limit. Each measure uses its own warmup baseline.</p>
<p>Across those same five-cycle windows, median unmapped graphics changed from
{graphics[0]:.2f} to {graphics[1]:.2f} MiB. Median remaining footprint changed from
{remainder[0]:.2f} to {remainder[1]:.2f} MiB. Each component comes from the separate macOS
breakdown below. The retention limit applies to the full endpoint measurements.</p>"""
    cooldown = ""
    if data.get("cooldown"):
        last = data["cooldown"][-1]
        seconds = last["seconds"] - marks[-1]["seconds"]
        cooldown = "<h2>Cooldown after cycle 30</h2><p>The retention check uses the cycle endpoint. Later idle samples show how the footprint settles.</p>"
        cooldown += chart([marks[-1], *data["cooldown"]], "Physical footprint during cooldown", "Cycle 30", f"{seconds:.1f} seconds")
        outcome += f" After another {last['seconds'] - marks[-1]['seconds']:.1f} seconds idle, the app used {last['footprint'] / MIB:.2f} MiB ({(last['footprint'] - marks[0]['footprint']) / MIB:+.2f} MiB from baseline) with {last['threads']} threads and {last['descriptors']} open file descriptors."
    rows = ""
    for key, label in [
        ("footprint", "Physical footprint"),
        ("rss", "Resident memory"),
        ("threads", "Threads"),
        ("descriptors", "File descriptors"),
    ]:
        values = [mark[key] for mark in marks]
        cells = [values[0], max(values), values[-1], values[-1] - values[0]]
        display = [
            f"{x / MIB:.2f} MiB" if key in ("footprint", "rss") else str(x)
            for x in cells
        ]
        rows += (
            f"<tr><td>{label}</td>"
            + "".join(f"<td>{x}</td>" for x in display)
            + "</tr>"
        )
    if counts:
        for key, label in [("workqueue", "macOS workqueue threads"), ("other", "Other threads")]:
            entry = counts[key]
            rows += (
                f"<tr><td>{label}</td><td>{entry['baseline']}</td><td>{entry['peak']}</td>"
                f"<td>{entry['final']}</td><td>{entry['final'] - entry['baseline']:+d}</td></tr>"
            )
    stages = "".join(
        f'<figure><img alt="{name}" src="step-{i}.png"><figcaption>{name}</figcaption></figure>'
        for i, name in enumerate(STAGES)
    )
    windows = "one offscreen window"
    workflow = "The composer stays in the mailbox window."
    if popout:
        windows = "a mailbox and a temporary offscreen compose window"
        stages += '<figure><img src="mailbox.png" alt="Second window"><figcaption>Read alongside the draft</figcaption></figure>'
        workflow = ("Each cycle detaches the draft, opens the second conversation in the mailbox, "
                    "closes the reader and returns the draft to the mailbox before discard.")
    page = f"""<!doctype html><meta charset="utf-8"><title>Blood Mail · Memory over time</title>
<style>body{{margin:4vw auto;padding:18px;max-width:980px;background:#13161b;color:#f4f6fa;font:16px/1.5 system-ui}}
h1{{font-size:38px;letter-spacing:-.04em}}h2{{margin-top:42px}}strong,a{{color:#66d5ba}}p,figcaption{{color:#c0c9d8}}table{{width:100%;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;padding:8px;border-bottom:1px solid #363d48}}th:first-child,td:first-child{{text-align:left}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(390px,100%),1fr));gap:20px}}figure{{margin:0}}img{{width:100%;border-radius:8px}}</style>
<h1>Blood Mail · Memory over time</h1>
<p>Build {data["binary"][:12]} · macOS · Synthetic offline workload</p>
<p>One native process, {windows} and 10,000 synthetic messages. The mailbox is offline. <a href="retention.json">Download raw samples</a> · <a href="summary.json">Summary</a> · <a href="probes.txt">{len(probes)} verified workflow states</a></p>
<h2>Five minutes in the inbox</h2>
<p>{idle_result} The longest gap between process samples was {stats["max_trace_gap_seconds"]*1000:.0f} ms.</p>
<p>Median physical footprint <strong>{floor:.2f} MiB</strong> · p95 {stats["idle_p95_mib"]:.2f} MiB · Maximum {stats["idle_max_mib"]:.2f} MiB · Average CPU <strong>{cpu:.3f}% of one core</strong> over {stats["idle_seconds_after_settle"]:.1f} seconds after settling.</p>
{chart(settled, "Settled inbox footprint", "5 seconds", "5 minutes")}
<h2>30 cycles after three warmups</h2>
<p><b>{outcome}</b></p>
<p>Footprint change <strong>{delta:+.2f} MiB</strong>. Each checkpoint follows two seconds of quiet after closing the composer. The peak column covers these checkpoints only.</p>
<p>Median footprint for cycles 1–5 was {stats["first_five_median_mib"]:.2f} MiB. For cycles 26–30 it was {stats["last_five_median_mib"]:.2f} MiB. The highest sample across the entire 250 ms trace was {stats["trace_peak_mib"]:.2f} MiB.</p>
{trends}
{chart(marks, "Footprint after each cycle", "After warmup", "Cycle 30")}
<table><tr><th>Resource</th><th>Baseline</th><th>Peak</th><th>Final</th><th>Change</th></tr>{rows}</table>
{stage_table(stats.get("stages"))}
{discard_table(stats.get("discard_probes"))}
{worker_table(stats["worker_history"])}
{cooldown}
{graphics_report(marks)}
{view_html}
<h2>Verified workflow</h2>
<p>Each cycle moves down 24 conversations, opens and closes the selected thread, finds 100 receipt conversations, switches to 1,500 unread conversations, returns to All, types a draft and discards it. {workflow} Workflow screenshots replay the steps separately. The last frame comes from the measured run.</p>
<section>{stages}<figure><img src="end.png" alt="Inbox"><figcaption>After cycle 30</figcaption></figure></section>
<p>macOS process counters sampled every 250 ms, with extra samples at idle and cycle boundaries. GPU allocation lifetimes can affect physical footprint. This run does not measure live sync or Electron.</p>"""
    (report / "index.html").write_text(page)
    shutil.make_archive(str(report), "zip", report)
    print(f"Idle {floor:.2f} MiB, {cpu:.3f}% CPU. Retained {delta:+.2f} MiB.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("seed", type=Path)
    parser.add_argument("--views", type=Path)
    parser.add_argument("--app", type=Path, default=APP, help="Path to the connected BloodMail executable.")
    args = parser.parse_args()
    export(args.run.resolve(), args.seed.resolve(), args.views, args.app.resolve())

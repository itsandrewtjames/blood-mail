"""Compare repeated single-window retention runs of one packaged executable."""

import argparse
import csv
import hashlib
import json
import shutil
from pathlib import Path

from headless import require
from retention import COOLDOWN, MIB, expected_probes, retention_issues, thread_counts, verify_probe
from retention_diagnostic import load_run, summary
from retention_report import STAGES, chart, screenshots, summarize, verify_samples


def measurements(paths, binary, fixture):
    require(len(paths) >= 3, "Supply at least three independent runs")
    seen = set()
    records = []
    for path in paths:
        data = load_run(path, binary, require_graphics=False)
        idle = data["idle_seconds"]
        require(idle in (6, 300) and len(data["idle"]) == idle * 2, "Unexpected idle samples")
        require(data["seed"] == fixture, "Different fixture")
        require(len(data["cooldown"]) == COOLDOWN, "Different workload")
        if records:
            require(idle == records[0]["idle_seconds"], "Different idle periods")
        signature = hashlib.sha256(json.dumps(data["trace"], sort_keys=True).encode()).digest()
        require(signature not in seen, "Repeated trace")
        seen.add(signature)
        marks = data["checkpoints"]
        end = data["cooldown"][-1]
        breakdown = "categories" in marks[0]
        if records:
            require(breakdown == (records[0]["graphics_change_mib"] is not None), "Different sampling methods")
        if idle == 6:
            verify_samples(data, idle)
        probes = [line for line in (path / "run.log").read_text().splitlines() if line.startswith("Probe ")]
        require(len(probes) == expected_probes(idle), "Missing probes")
        for index, line in enumerate(probes):
            verify_probe(line, index, idle, False)
        frame = (path / "end.png").read_bytes()
        require(frame.startswith(b"\x89PNG\r\n\x1a\n"), "Missing final frame")
        require(frame == (paths[0] / "end.png").read_bytes(), "Different final frames")
        delta = data["delta"]
        counts = thread_counts(marks)
        issues = retention_issues(delta, counts)
        idle_metrics = {}
        if idle == 300:
            stats = summarize(data)
            issues += stats["idle_issues"]
            idle_metrics = {k: stats[k] for k in (
                "idle_median_mib", "idle_p95_mib", "idle_max_mib", "one_core_percent",
            )}
        records.append({
            **idle_metrics, "idle_seconds": idle, "probes": len(probes), "issues": issues,
            "baseline_mib": marks[0]["footprint"] / MIB,
            "cycle_30_mib": marks[-1]["footprint"] / MIB,
            "growth_mib": delta["footprint"] / MIB, "rss_change_mib": delta["rss"] / MIB,
            "graphics_change_mib": (marks[-1]["categories"]["unmapped_graphics"] -
                                    marks[0]["categories"]["unmapped_graphics"]) / MIB if breakdown else None,
            "cooldown_growth_mib": (end["footprint"] - marks[0]["footprint"]) / MIB,
            "thread_counts": counts, "descriptor_change": delta["descriptors"],
            "frame_sha256": hashlib.sha256(frame).hexdigest(),
        })
    return records


def export(paths, app, seed, out):
    binary = hashlib.sha256(app.read_bytes()).hexdigest()
    fixture = hashlib.sha256(seed.read_bytes()).hexdigest()
    runs = measurements(paths, binary, fixture)
    out = out.resolve()
    out.mkdir()
    screenshots(out, seed, app=app)
    require(hashlib.sha256(app.read_bytes()).hexdigest() == binary and
            hashlib.sha256(seed.read_bytes()).hexdigest() == fixture, "Build changed")
    passed = sum(not r["issues"] for r in runs)
    (out / "results.json").write_text(json.dumps({
        "binary": binary, "seed": fixture, "passed": passed, "runs": runs,
    }, indent=2) + "\n")
    idle = runs[0]["idle_seconds"]
    rows, details, checkpoints = [], [], []
    for i, (path, run) in enumerate(zip(paths, runs), 1):
        shutil.copyfile(path / "retention.json", out / f"run-{i}.json")
        data = load_run(path, binary, require_graphics=False)
        for cycle, point in enumerate(data["checkpoints"]):
            checkpoints.append({
                "run": i, "cycle": cycle, "seconds": point["seconds"],
                "footprint_bytes": point["footprint"], "rss_bytes": point["rss"],
                "later_footprint_bytes": point.get("categories", {}).get("physical"),
                "later_graphics_bytes": point.get("categories", {}).get("unmapped_graphics"),
                "threads": point["threads"], "workqueue": point["workqueue_threads"],
                "descriptors": point["descriptors"],
            })
        status = "Failed" if run["issues"] else "Passed"
        graphics = run["graphics_change_mib"]
        graphics_text = "—" if graphics is None else f"{graphics:+.2f}"
        detail = summary(data, run["issues"]) if graphics is not None else (
            "<p>" + " ".join(run["issues"]) + "</p>" +
            chart(data["checkpoints"], "Physical footprint", "Baseline", "Cycle 30")
        )
        rows.append(f"""<tr><th><a href="run-{i}.json">Run {i}</a></th>
            <td>{status}</td><td>{run['baseline_mib']:.2f}</td><td>{run['cycle_30_mib']:.2f}</td>
            <td>{run['growth_mib']:+.2f}</td><td>{run['rss_change_mib']:+.2f}</td>
            <td>{graphics_text}</td><td>{run['cooldown_growth_mib']:+.2f}</td></tr>""")
        details.append(f"<details><summary>Run {i} · {status}</summary>{detail}</details>")
    with (out / "checkpoints.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=checkpoints[0])
        writer.writeheader()
        writer.writerows(checkpoints)
    shutil.copyfile(paths[0] / "end.png", out / "end.png")
    gallery = "".join(f'<a href="step-{i}.png"><img src="step-{i}.png">{title}</a>'
                      for i, title in enumerate(STAGES))
    idle_table = ""
    if idle == 300:
        idle_rows = "".join(
            f"<tr><th>Run {index}</th><td>{r['idle_median_mib']:.2f}</td>"
            f"<td>{r['idle_p95_mib']:.2f}</td><td>{r['idle_max_mib']:.2f}</td>"
            f"<td>{r['one_core_percent']:.3f}%</td></tr>" for index, r in enumerate(runs, 1)
        )
        idle_table = f"""<h2>Settled inbox</h2><p>Physical footprint in MiB and average CPU as a percentage of one core.
        Each run checks the 200 MiB maximum and 1% CPU limits after the first five seconds.</p>
        <table><tr><th>Sample</th><th>Median</th><th>p95</th><th>Max</th><th>CPU</th></tr>{idle_rows}</table>"""
    (out / "index.html").write_text(f"""<!doctype html><meta charset=utf-8>
    <title>Blood Mail · Memory across launches</title>
    <style>body{{background:#14151a;color:#eef0f4;font:17px/1.5 system-ui;max-width:1120px;margin:4% auto;padding:0 3%}}
    a{{color:#89c4ff}}table{{width:100%;text-align:right;border-collapse:collapse}}
    td,th{{border-bottom:1px solid #363946;padding:10px}}details{{margin:20px 0;overflow:auto}}
    summary{{cursor:pointer}}section{{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}}
    img,svg{{width:100%}}p{{max-width:83ch}}</style>
    <h1>Blood Mail · {passed} of {len(runs)} runs passed</h1>
    <p>Build {binary[:12]} · 10,000 cached messages · {idle} seconds idle per launch · 30 cycles.
    {"Short diagnostic only. The five-minute idle gate was not tested." if idle == 6 else "Includes five minutes idle."}</p>
    {idle_table}<h2>Memory retained</h2>
    <p>Baseline and cycle 30 show physical footprint in MiB. Changes are relative to baseline. The 10 MiB limit applies to physical footprint at cycle 30.
    The checks also flag extra threads or open descriptors. A dash means the run omitted the separate graphics sampler.
    Cooldown is informational. <a href="results.json">All results</a> · <a href="checkpoints.csv">Checkpoint CSV</a></p>
    <table><tr><th>Sample</th><th>Result</th><th>Baseline</th><th>Cycle 30</th><th>Δ total</th><th>Δ RSS</th><th>Δ graphics</th><th>Δ cooled</th></tr>
    {''.join(rows)}</table>{''.join(details)}
    <h2>Offscreen workflow</h2><p>Each run verified {runs[0]['probes']} states and ended on the same frame.
    Separate replays captured the intermediate steps.</p>
    <section>{gallery}<a href="end.png"><img src="end.png">Final frame</a></section>""")
    print(f"{passed}/{len(runs)} passed · {out / 'index.html'}")
    return passed == len(runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("app", "seed", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if export(args.runs, args.app, args.seed, args.out) else 1)

"""Publish the checked memory series and their corresponding screenshots."""

import hashlib
import json
import shutil
import statistics
import sys
from pathlib import Path

from headless import require

MIB = 1024**2


def view_metrics(samples):
    require(len(samples) == 41, "Missing 250 ms samples")
    for j, point in enumerate(samples):
        require(0 <= point["seconds"] - (5 + j / 4) < 0.25, "Sampling drift")
        require(point["footprint"] > 0 and point["cpu_ns"] >= 0, "Invalid counters")
        if j:
            require(point["cpu_ns"] >= samples[j-1]["cpu_ns"], "CPU counter decreased")
    values = [p["footprint"] / MIB for p in samples]
    seconds = samples[-1]["seconds"] - samples[0]["seconds"]
    cpu = (samples[-1]["cpu_ns"] - samples[0]["cpu_ns"]) / 1e7 / seconds
    return dict(median_mib=statistics.median(values), max_mib=max(values),
                one_core_percent=cpu)


def checked_views(source, build, seed=None):
    data = json.loads((source / "measurements.json").read_text())
    if seed is not None:
        require(seed == data["seed"], "Different reader fixture build")
    require(data["binary"] == build, "Launch and reader builds differ")
    order = ["inbox", "reader", "reader", "inbox", "inbox", "reader"]
    require([r["name"] for r in data["runs"]] == order, "Missing or reordered runs")
    views = []
    for i, run in enumerate(data["runs"]):
        name = run["name"]
        pair = i // 2
        require(run["pair"] == pair, "Invalid pair")
        metrics = view_metrics(run["samples"])
        require(all(run[k] == metrics[k] for k in ("median_mib", "max_mib")),
                "Memory summary differs from samples")
        png = source / str(pair) / f"{name}.png"
        require(hashlib.sha256(png.read_bytes()).hexdigest() == run["png_sha256"],
                "Frame and memory samples do not match")
        views.append(dict(pair=pair, name=name, png=png, **metrics))
    return views


def view_section(source, report, build, seed=None):
    names = {"reader": "HTML conversation", "inbox": "Inbox"}
    rows = []
    views = checked_views(source, build, seed)
    for view in views:
        name, pair, png = view["name"], view["pair"], view["png"]
        median = view["median_mib"]
        export = f"{name}-{pair}.png"
        shutil.copyfile(png, report / export)
        rows.append(f'<tr><td>{pair+1}</td><td><a href="{export}">{names[name]}</a></td>'
                    f'<td>{median:.2f}</td><td>{view["max_mib"]:.2f}</td>'
                    f'<td>{view["one_core_percent"]:.3f}%</td></tr>')
    shutil.copyfile(source / "measurements.json", report / "reader-memory.json")
    summary = {}
    issues = []
    for name, limit in (("inbox", 200), ("reader", 350)):
        runs = [v for v in views if v["name"] == name]
        maximum = max(v["max_mib"] for v in runs)
        if maximum > limit:
            issues.append(f"{names[name]} exceeded {limit} MiB.")
        if any(v["one_core_percent"] > 1 for v in runs):
            issues.append(f"{names[name]} exceeded 1% of one CPU core.")
        summary[name] = dict(median_mib=statistics.median(r["median_mib"] for r in runs), maximum_mib=maximum,
                             max_one_core_percent=max(v["one_core_percent"] for v in runs))
    summary["issues"] = issues
    outcome = " ".join(issues) or "All samples were within the memory limits. Average CPU stayed within 1% of one core in each observation window."
    inbox, reader = summary["inbox"]["median_mib"], summary["reader"]["median_mib"]
    section = f"""<div id="memory">
<h2>Settled physical memory on macOS</h2>
<p>Across three launches per view, the median of the run medians was <strong>{inbox:.2f} MiB</strong> in the inbox
and <strong>{reader:.2f} MiB</strong> with the HTML conversation open.</p>
<p>Each process loaded an encrypted local cache of 10,000 synthetic messages with 4,500 inbox conversations.
The reader opened a two-message thread with 50 cached HTML blocks including headings, links and ordered lists.
Sampling ran every 250 ms from seconds 5 through 15 after the first view marker. No child processes were observed.
The client exported its screenshot after sampling. Launch peaks and Electron comparisons are separate measurements.</p>
<p>{outcome} The limits are 200 MiB for the list and 350 MiB for the reader.</p>
<div style="overflow:auto"><table><thead><tr><th>Pair</th><th>View and screenshot</th><th>Median MiB</th><th>Max MiB</th><th>One core</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<p><a href="reader-memory.json">246 samples and frame hashes</a></p>
<a href="reader-0.png"><img alt="Order summary in the native mail reader" src="reader-0.png"></a>
</div>"""
    return section, summary


def publish(source, report):
    metrics = json.loads((report / "metrics.json").read_text())
    build = metrics["executable_sha256"]
    section, summary = view_section(source, report, build)
    inbox, reader = summary["inbox"]["median_mib"], summary["reader"]["median_mib"]
    section += '<p><a href="card.html">Performance card</a></p>'

    page = report / "index.html"
    text = page.read_text()
    require('id="memory"' not in text and "<h2>" in text, "Unexpected report layout")
    page.write_text(text.replace("<h2>", section + "\n<h2>", 1))
    inputs = json.loads((report / "input.json").read_text())
    require(inputs["binary_sha256"] == build, "Input and memory builds differ")
    search = metrics["in_memory_100000_messages_ns"]["search"]["p50"] / 1e6
    switch = inputs["workloads_ns"]["100000"]["threads"]["p50"] / 1e6
    tweet = (
        "We built Blood Mail in Blood.\n\n"
        f"• {metrics['app_bytes'] / 1e6:.2f} MB Mac app, no Chromium\n"
        f"• {inbox:.0f} MiB settled inbox with 10k emails\n"
        f"• {search:.1f} ms to search 100k emails in RAM\n"
        f"• {switch:.2f} ms to switch cached threads at 100k\n\n"
        f"Medians on {metrics['chip']}, synthetic mail. Switch timing ends at offscreen frame submission."
    )
    require(len(tweet) <= 280, "Tweet length")
    (report / "tweet.txt").write_text(tweet + "\n")
    print(f"Median of medians, inbox {inbox:.2f} MiB, reader {reader:.2f} MiB")


if __name__ == "__main__":
    publish(Path(sys.argv[1]), Path(sys.argv[2]))

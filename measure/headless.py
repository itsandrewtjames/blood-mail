"""Validate a local benchmark and export portable samples without machine paths."""

import html
import json
import math
import re
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def distribution(samples, count):
    require(len(samples) == count, f"Expected {count} measurements")
    require(all(isinstance(v, int) and v > 0 for v in samples), "Invalid sample")
    ordered = sorted(samples)
    return {
        "p50": ordered[math.ceil(count * 0.50) - 1],
        "p95": ordered[math.ceil(count * 0.95) - 1],
        "samples": samples,
    }


def in_memory(bench, name, messages, rows):
    prefix = "contacts-" if name.startswith("contact_") else ""
    if name == "sender_groups":
        prefix = "groups-"
    lines = (bench / f"{prefix}{messages}.log").read_text().splitlines()
    return validate_operation(lines, name, messages, rows)


def validate_operation(lines, name, messages, rows):
    raw = [line.split(" ", 2)[2] for line in lines if line.startswith(f"raw_ns {name} ")]
    require(len(raw) == 1, f"Missing or duplicate {name} series")
    result = distribution(json.loads(raw[0]), 100)
    expected = (
        f"messages={messages} operation={name} verified_rows={rows} samples=100 "
        f"p50_ns={result['p50']} p95_ns={result['p95']}"
    )
    require(lines.count(expected) == 1, f"Unexpected {name} results")
    return result


def launches(bench, filename="native-10000.log"):
    series = {"wall_ms": [], "cpu_ms": [], "rss_bytes": [], "footprint_bytes": []}
    raw = (bench / filename).read_text()
    runs = raw.split("Loaded 10000 messages in 4500 conversations\n")
    require(len(runs) == 31 and not runs[0], "Incomplete launch series")
    for run in runs[1:]:
        require("inbox-10000.png (ok)" in run, "Missing render")
        timings = re.findall(r"([\d.]+) real\s+([\d.]+) user\s+([\d.]+) sys", run)
        require(len(timings) == 1, "Missing launch timing")
        real, user, system = map(float, timings[0])
        series["wall_ms"].append(round(real * 1000))
        series["cpu_ms"].append(round((user + system) * 1000))
        for key, label in [("rss_bytes", "maximum resident set size"),
                           ("footprint_bytes", "peak memory footprint")]:
            values = re.findall(r"(\d+)\s+" + label, run)
            require(len(values) == 1, f"Missing {label}")
            series[key].append(int(values[0]))
    return {key: distribution(samples, 30) for key, samples in series.items()}


def export(bench, folder):
    env = (bench / "environment.txt").read_text().splitlines()
    binary = env[-1].split()[0]
    require(re.fullmatch("[a-f0-9]{64}", binary), "Missing executable hash")
    size = int((bench / "bundle-bytes.txt").read_text())
    require(size > 0, "Invalid bundle size")
    chip = env[3].split(": ", 1)[1]
    timings = launches(bench)
    operations = {
        "inbox": in_memory(bench, "inbox", 100000, 45000),
        "search": in_memory(bench, "search", 100000, 1000),
        "sender_groups": in_memory(bench, "sender_groups", 100000, 137),
        "contacts": in_memory(bench, "contact_first", 100000, 6),
    }
    data = {
        "app_bytes": size,
        "executable_sha256": binary,
        "blood": env[0],
        "chip": chip,
        "macOS": env[2],
        "headless_launch_10000_messages": timings,
        "in_memory_100000_messages_ns": operations,
    }
    (folder / "metrics.json").write_text(json.dumps(data, indent=2) + "\n")
    tweet = (
        "We built a native Mac email client in Blood.\n\n"
        f"• {size / 1e6:.2f} MB app, no Chromium\n"
        f"• Search 100k synthetic emails in RAM in {operations['search']['p50'] / 1e6:.1f} ms\n"
        f"• Launch, decrypt 10k cached emails, render offscreen, save PNG and exit in {timings['wall_ms']['p50']} ms "
        f"({timings['rss_bytes']['p50'] / 2**20:.0f} MiB peak RSS)\n\n"
        "Medians on "
        f"{chip}, warm file cache."
    )
    require(len(tweet) <= 280, "Check tweet length")
    (folder / "tweet.txt").write_text(tweet + "\n")
    print("<h2>Performance on " + html.escape(chip) + "</h2>")
    print(f"<p>{size / 1e6:.2f} MB ad hoc signed app · macOS {html.escape(env[2])} · "
          '<a href="metrics.json">Raw samples and build hash</a> · <a href="tweet.txt">Tweet draft</a></p>')
    print("<table><thead><tr><th>Workload</th><th>Median</th><th>p95</th></tr></thead><tbody>")
    for label, result, scale, unit in [
        ("Launch through PNG export and exit", timings["wall_ms"], 1, "ms"),
        ("Process CPU time", timings["cpu_ms"], 1, "ms"),
        ("Peak resident memory", timings["rss_bytes"], 2**20, "MiB"),
        ("Peak macOS footprint", timings["footprint_bytes"], 2**20, "MiB"),
        ("Group inbox conversations", operations["inbox"], 1e6, "ms"),
        ("Build inbox with sender grouping", operations["sender_groups"], 1e6, "ms"),
        ("Search and group matches", operations["search"], 1e6, "ms"),
        ("Build recipient index and suggest", operations["contacts"], 1e6, "ms"),
    ]:
        print(f"<tr><td>{label}</td><td>{result['p50']/scale:.2f} {unit}</td>"
              f"<td>{result['p95']/scale:.2f} {unit}</td></tr>")
    print("</tbody></table><p>First four rows cover 30 fresh processes opening 10,000 synthetic "
          "messages from encrypted local storage with a warm file cache. Each process renders "
          "offscreen. Timing resolution is 10 ms. Peak memory includes rendering and PNG encoding.</p>"
          "<p>Last four rows cover 100 iterations after three warmups over 100,000 synthetic "
          "messages and 137 correspondents in memory. The sender grouping run replaces sent replies with incoming mail and removes stars, folding 45,000 inbox conversations into 137 rows. Search returned 1,000 conversations. "
          "These timings exclude network, disk and rendering.</p>")


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))

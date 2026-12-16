import csv
import json
import math
from collections import defaultdict

from demo import save


def percentiles(values):
    ordered = sorted(values)
    return [ordered[math.ceil(len(values)*p/100)-1] for p in (50, 99)] if values else ["", ""]


def summarize(out):
    info = json.loads((out / "run.json").read_text())
    k6 = json.loads((out / "k6.json").read_text())
    bins = defaultdict(list)
    latencies = []
    raw = (out / "requests.txt").read_text().splitlines()
    epoch = int(next(row for row in raw if row.startswith("measured,")).split(",")[1])
    cutoff = epoch + info["seconds"] * 1000
    starts = set()
    errors = started = 0
    for line in raw:
        if line.startswith("start,"):
            _, timestamp, request = line.split(",")
            starts.add(request)
            started += epoch <= int(timestamp) < cutoff
            continue
        if not line.split(",")[0].isdigit():
            continue
        request, start, end, status, duration = line.split(",")
        if not info["open_queue"]:
            starts.add(request)
            started += epoch <= int(start) < cutoff
        if not epoch <= int(start) <= int(end) < cutoff:
            continue
        if status != "200":
            errors += 1
            continue
        second = (int(end) - epoch) // 1000
        latencies.append(float(duration))
        bins[second].append(float(duration))
    assert len(starts) == k6["arrivals"]
    completed = len(latencies)
    finished = completed + errors
    assert finished <= started
    waits = defaultdict(int)
    releases = samples = 0
    held = 0.0
    for line in (out / "app.txt").read_text().splitlines():
        if "sample " in line:
            second, count, total, n, elapsed = line.split("sample ")[1].split()
            if 0 <= int(second) < info["seconds"]:
                waits[int(second)] += int(count)
                releases += int(n)
                held += float(elapsed)
                samples += 1
    assert samples == info["seconds"] * info["copies"], samples
    timeline = []
    for second in range(info["seconds"]):
        timeline.append([second, len(bins[second]), *percentiles(bins[second]), waits.get(second, "")])
    with (out / "timeline.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["second", "successes", "p50_ms", "p99_ms", "waitingCount"])
        writer.writerows(timeline)
    p50, p99 = percentiles(latencies)
    crossings = {str(n): next((s for s, count, _, high, _ in timeline if count and high > n), None)
                 for n in [1000, 2000, 4000]}
    if info["proxy"]:
        cpu = (out / "cpu.txt").read_text().splitlines()
        info["proxy_cpu_percent"] = [float(line.split()[1].rstrip("%"))
                                     for line in cpu if "-proxy-" in line]
    info.update(
        dropped=k6["dropped"], errors=errors, p50_ms=p50, p99_ms=p99,
        peak_waiting=max(waits.values()), load_epoch_ms=epoch,
        hold_count=releases, hold_sum_ms=held, hold_mean_ms=held/releases,
        completed_in_window=completed, success_rps=completed/info["seconds"],
        started_rps=started/info["seconds"], started=started, unfinished=started-finished,
        first_above_ms=crossings, slow_entries=len((out / "slow.txt").read_text().splitlines()),
    )
    save(out / "summary.json", info)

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
    starts = set()
    errors = completed = cancelled = late = 0
    window = info["seconds"] * 1000
    for line in (out / "requests.txt").read_text().splitlines():
        if line.startswith("start,"):
            starts.add(line.split(",")[-1])
            continue
        if not line.split(",")[0].isdigit():
            continue
        epoch, start, end, status, duration, *request = line.split(",")
        epoch = int(epoch)
        if request and int(end)-epoch >= window:
            cancelled += status == "0"
            late += status != "0"
            continue
        errors += status != "200"
        completed += status == "200" and int(end)-epoch < window
        if status == "200":
            latencies.append(float(duration))
            bins[(int(end)-epoch)//1000].append(float(duration))
    finished = len(latencies) + errors
    if starts:
        assert finished + cancelled + late <= len(starts)
    else:
        assert finished == k6["requests"] == k6["iterations"]
    started = len(starts) or finished
    waits = defaultdict(int)
    for line in (out / "app.txt").read_text().splitlines():
        if "sample " in line:
            stamp, count, total = map(int, line.split("sample ")[1].split())
            if not starts or epoch <= stamp < epoch+window:
                waits[(stamp-epoch)//1000] += count
    timeline = []
    for second in range(max(info["seconds"], max(bins)+1)):
        timeline.append([second, len(bins[second]), *percentiles(bins[second]), waits.get(second, "")])
    with (out / "timeline.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["second", "successes", "p50_ms", "p99_ms", "waitingCount"])
        writer.writerows(timeline)
    p50, p99 = percentiles(latencies)
    crossings = {str(n): next((s for s, count, _, high, _ in timeline if count and high > n), None)
                 for n in [1000, 2000, 4000]}
    save(out / "summary.json", dict(**info, **k6, errors=errors, p50_ms=p50, p99_ms=p99,
         peak_waiting=max(waits.values()), epoch_ms=epoch, completed_in_window=completed,
         success_rps=completed/info["seconds"], started_rps=started/info["seconds"],
         started=started, unfinished=started-finished,
         cancelled_after_cutoff=cancelled, responses_after_cutoff=late,
         first_above_ms=crossings, slow_entries=len((out/"slow.txt").read_text().splitlines())))

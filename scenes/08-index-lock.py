import csv
import json
import os
from collections import Counter
from statistics import median

from demo import call, root, save, save_database_log, sql, start
from report import percentiles


def table(path, columns, rows):
    with path.open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build(trial, mode, size, errors):
    out = root / f"{trial}-{mode}"
    out.mkdir(parents=True, exist_ok=True)
    sql(f"""DROP TABLE IF EXISTS users;
        CREATE TABLE users (email text, duplicate boolean DEFAULT false);
        INSERT INTO users SELECT md5(i::text) || '@example.org', false
        FROM generate_series(1,{size}) i;
        INSERT INTO users VALUES ('duplicate@example.org',true), ('duplicate@example.org',true);
        ALTER TABLE users OWNER TO app""")
    result = json.loads(call("exec", "-T", "app", "node", "src/index.mjs", mode,
                             "errors" if errors else "build"))
    inserts = result.pop("inserts")
    samples = result.pop("samples")
    table(out / "inserts.csv", ["start", "checkout", "end", "pid"], inserts)
    table(out / "waits.csv", ["ms", "pid", "wait_event_type", "wait_event"], samples)
    begin, end = result["start"], result["end"]
    during = [i for i in inserts if begin <= i["start"] < end]
    latency = [i["end"]-i["start"] for i in during]
    worst = max(during, key=lambda i: i["end"]-i["start"])
    waits = Counter(s["wait_event"] or "no_wait" for s in samples
                    if begin <= int(s["ms"]) < end)
    worst_waits = Counter(s["wait_event"] or "no_wait" for s in samples
                          if s["pid"] == worst["pid"] and worst["checkout"] <= int(s["ms"]) < worst["end"])
    p50, p99 = percentiles(latency)
    result.update(round=trial, duration_ms=end-begin, submitted=len(during),
                  completed=sum(i["end"] < end for i in during),
                  p50_ms=p50, p99_ms=p99, max_ms=max(latency),
                  worst_pool_ms=worst["checkout"]-worst["start"],
                  waits=waits, worst_waits=worst_waits)
    with (out / "timeline.csv").open("w") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["second", "submitted", "completed", "p50_ms", "p99_ms"])
        for second in range(-1, (max(i["end"] for i in inserts)-begin)//1000+1):
            times = [i["end"]-i["start"] for i in inserts if (i["start"]-begin)//1000 == second]
            completed = sum((i["end"]-begin)//1000 == second for i in inserts)
            writer.writerow([second, len(times), completed, *percentiles(times)])
    save(out / "summary.json", result)
    return result


start()
rows = int(os.getenv("USER_ROWS", "12000000"))
sql("GRANT CREATE ON SCHEMA public TO app")
builds = []
for trial in range(1, 4):
    order = ["plain", "concurrent"] if trial % 2 else ["concurrent", "plain"]
    for mode in order:
        builds.append(build(trial, mode, rows, trial == 3 and mode == order[-1]))
description = call("exec", "-T", "db", "psql", "-X", "-U", "postgres", "-c", r"\d users")
assert "INVALID" in description
(root / "describe.txt").write_text("\n".join(line.rstrip() for line in description.splitlines()) + "\n")
save_database_log()
medians = {}
for mode in ["plain", "concurrent"]:
    medians[mode] = {field: median(b[field] for b in builds if b["mode"] == mode)
                     for field in ["duration_ms", "p50_ms", "p99_ms", "max_ms"]}
save(root / "summary.json", dict(seed_rows=rows+2, builds=builds, medians=medians))

import csv
import json
import os
from demo import call, root, save, save_database_log, sql, start
from report import percentiles

start()
rows = int(os.getenv("USER_ROWS", "6500000"))
sql(f"""CREATE TABLE users (email text, duplicate boolean DEFAULT false);
        INSERT INTO users SELECT md5(i::text) || '@example.org', false
        FROM generate_series(1,{rows}) i;
        INSERT INTO users VALUES ('duplicate@example.org',true), ('duplicate@example.org',true);
        GRANT CREATE ON SCHEMA public TO app;
        ALTER TABLE users OWNER TO app""")
result = json.loads(call("exec", "-T", "app", "node", "src/index.mjs"))
attempts = result.pop("attempts")
description = call("exec", "-T", "db", "psql", "-X", "-U", "postgres", "-c", r"\d users")
assert "INVALID" in description
(root / "describe.txt").write_text("\n".join(line.rstrip() for line in description.splitlines()) + "\n")
save_database_log()
with (root / "inserts.csv").open("w") as f:
    writer = csv.DictWriter(f, fieldnames=["mode", "start", "end"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(attempts)
with (root / "timeline.csv").open("w") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(["mode", "second", "submitted", "completed", "p50_ms", "p99_ms"])
    for build in result["builds"]:
        mode, start, end = build["mode"], build["start"], build["end"]
        events = [a for a in attempts if a["mode"] == mode]
        during = [a["end"]-a["start"] for a in events if start <= a["start"] < end]
        build.update(duration_ms=end-start, submitted=len(during),
                     completed=sum(start <= a["end"] < end for a in events),
                     p50_ms=percentiles(during)[0], p99_ms=percentiles(during)[1],
                     max_ms=max(during))
        for second in range(-1, (events[-1]["end"]-start)//1000+1):
            times = [a["end"]-a["start"] for a in events if (a["start"]-start)//1000 == second]
            completed = sum((a["end"]-start)//1000 == second for a in events)
            writer.writerow([mode, second, len(times), completed, *percentiles(times)])
save(root / "summary.json", dict(seed_rows=rows+2, **result))

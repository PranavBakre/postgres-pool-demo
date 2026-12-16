import csv
import json
import os
import shutil
import subprocess as sp
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median

scene = Path(sys.argv[0]).stem
root = Path("results") / scene
compose = ["docker", "compose"]


def call(*args, **kwargs):
    return sp.check_output([*compose, *args], text=True, **kwargs).strip()


def sql(query, proxy=False):
    host = ["-h", "proxy", "-U", "app", "-d", "pgbouncer"] if proxy else ["-U", "postgres"]
    return call("exec", "-T", "-e", "PGPASSWORD=disposable", "db", "psql",
                "-XAt", "-v", "ON_ERROR_STOP=1", *host, "-c", query)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    print(path, data, flush=True)


def save_database_log():
    lines = call("logs", "--no-color", "db").splitlines()
    (root / "postgres.txt").write_text("".join(line.rstrip()+"\n" for line in lines))


def start(copies=1, hold=False, proxy=False, limit=100, ttl=86400000):
    root.mkdir(parents=True, exist_ok=True)
    os.environ.update(LIMIT=str(limit), ROUTE="proxy" if proxy else "db",
                      HOLD_DURING_PAYMENT=str(hold).lower(), TTL_MS=str(ttl),
                      POOL_SIZE="50" if copies > 1 else "20",
                      WARM=str(copies > 1).lower())
    call("down", "-v", "--remove-orphans", "--timeout", "1")
    call("up", "-d", "--wait", "db")
    if proxy:
        call("up", "-d", "proxy")
        for _ in range(30):
            try:
                sql("SHOW VERSION", True)
                break
            except sp.CalledProcessError:
                time.sleep(.25)
        else:
            raise RuntimeError("proxy failed")
    call("up", "-d", "--scale", f"app={copies}", "--scale", f"payments={4 if copies > 1 else 1}",
         "payments", "app")
    for _ in range(100):
        if call("logs", "--no-color", "app").count("ready ") == copies:
            return
        time.sleep(.25)
    raise RuntimeError(call("logs", "app")[-2000:])


def memory(out):
    rows = call("exec", "-T", "-u", "postgres", "db", "sh", "-c", """
        for pid in $(psql -U postgres -Atc "select pid from pg_stat_activity where usename='app'"); do
          awk -v pid=$pid '/^Rss:/ {rss=$2} /^Pss:/ {print pid,rss,$2}' /proc/$pid/smaps_rollup
        done""")
    (out / "smaps.txt").write_text(rows + "\n")
    totals = list(zip(*(map(int, line.split()) for line in rows.splitlines())))
    stats = sp.check_output(["docker", "stats", "--no-stream", "--format",
                             "{{.MemUsage}}", call("ps", "-q", "db")], text=True).strip()
    assert len(set(totals[0])) == len(totals[0]) == 500
    return dict(backends=len(totals[0]), rss_kib=sum(totals[1]), pss_kib=sum(totals[2]),
                docker_stats=stats)


def sleep_until(ms):
    time.sleep(max(0, ms / 1000 - time.time()))


def observer(out, epoch, seconds):
    query = """SELECT floor(extract(epoch from clock_timestamp())*1000)::bigint,
        pg_backend_pid(), count(*) FILTER (WHERE state='active'),
        count(*) FILTER (WHERE state='idle in transaction'),
        count(*) FILTER (WHERE state='idle'), count(*),
        (SELECT coalesce(sum(calls),0) FROM pg_stat_statements
           WHERE query LIKE 'SELECT sum(amount) FROM orders%'),
        (SELECT coalesce(sum(total_exec_time),0) FROM pg_stat_statements
           WHERE query LIKE 'SELECT sum(amount) FROM orders%')
        FROM pg_stat_activity WHERE usename='app'"""
    rows = []
    with sp.Popen([*compose, "exec", "-T", "db", "psql", "-U", "postgres", "-XqAt",
                   "-v", "ON_ERROR_STOP=1"], stdin=sp.PIPE, stdout=sp.PIPE, text=True) as proc:
        try:
            for second in range(seconds+1):
                # Vary the phase to avoid sampling the same point in a regular arrival cycle.
                offset = (second * 17) % 50 if second < seconds else 0
                sleep_until(epoch + second*1000 + offset)
                proc.stdin.write(query + ";\n")
                proc.stdin.flush()
                rows.append(proc.stdout.readline().strip().split("|"))
        finally:
            proc.stdin.close()
    with (out / "activity.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["ms", "pid", "active", "idle_in_transaction", "idle", "clients",
                         "calls", "total_exec_ms"])
        writer.writerows(rows)
    assert len({r[1] for r in rows}) == 1
    info = {}
    for index, state in [(2, "active"), (3, "idle_in_transaction")]:
        values = [int(row[index]) for row in rows[:-1]]
        info[state] = dict(mean=mean(values), median=median(values), max=max(values))
    calls = int(rows[-1][6]) - int(rows[0][6])
    total = float(rows[-1][7]) - float(rows[0][7])
    elapsed = int(rows[-1][0]) - int(rows[0][0])
    info.update(calls=calls, total_exec_ms=total, mean_ms=total/calls,
                observer_ms=elapsed, query_concurrency=total/elapsed)
    return info


def snapshot(out, proxy, limit):
    info = {}
    if scene.startswith("04"):
        states = "SELECT state,count(*) FROM pg_stat_activity WHERE usename='app' GROUP BY state"
        info["before_probe"] = sql(states)
        probe = sp.run([*compose, "exec", "-T", "-e", "PGPASSWORD=disposable", "db",
                        "psql", "-U", "app", "-h", "db", "-d", "postgres", "-c", "SELECT 1"],
                       capture_output=True, text=True)
        info["probe"] = probe.stderr.strip().split("FATAL:")[-1].strip()
        info["after_probe"] = sql(states)
    if limit == 600:
        info.update(memory(out))
    if proxy:
        for name in ["pools", "servers"]:
            rows = sql("SHOW " + name.upper(), True)
            (out / f"{name}.txt").write_text(rows + "\n")
            if name == "servers":
                info["servers"] = len(rows.splitlines())
        ids = sp.check_output(["docker", "ps", "-q", "--filter",
                               "label=com.docker.compose.project=pool-demo"], text=True)
        with (out / "cpu.txt").open("w") as log:
            for _ in range(5):
                sp.run(["docker", "stats", "--no-stream", "--format",
                        "{{.Name}} {{.CPUPerc}}", *ids.split()], stdout=log, check=True)
                time.sleep(3)
    return info


def load(out, info):
    warm = info["warmup_seconds"]
    settings = dict(RATE=info["rate"], VUS=info["vus"], SECONDS_RUN=info["seconds"],
                    WARM_SECONDS=warm, RAMP="yes" if info["ramp"] else "no",
                    OPEN="yes" if info["open_queue"] else "no")
    args = [arg for key, value in settings.items() for arg in ("-e", f"{key}={value}")]
    command = [*compose, "run", "--rm", "-T", "load", "run", "-q", "--log-format", "raw",
               *args, "/load.js"]
    with (out / "requests.txt").open("w") as raw, (out / "k6.json").open("w") as totals:
        with sp.Popen(command, stdout=totals, stderr=raw) as proc, ThreadPoolExecutor() as workers:
            with (out / "requests.txt").open() as stream:
                while proc.poll() is None:
                    line = stream.readline()
                    if line.startswith("warmup,"):
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError(raw.name)
            epoch = int(line.split(",")[1]) + warm*1000
            info["epoch_ms"] = epoch
            samples = workers.submit(observer, out, epoch, info["seconds"])
            sleep_until(epoch + 10000)
            info.update(snapshot(out, info["proxy"], info["max_connections"]))
            info.update(samples.result())
            if proc.wait():
                raise RuntimeError(raw.name)


def run_load(rate, seconds=60, hold=False, copies=1, proxy=False, limit=100,
             variant="", ramp=False, full_arrivals=False):
    from chart import render
    from report import summarize
    target = root / variant
    out = Path(".runs") / "load" / scene / (variant or "single")
    out.mkdir(parents=True, exist_ok=True)
    start(copies, hold, proxy, limit)
    vus = 4000 if rate > 500 else min(500, rate * 3)
    if full_arrivals:
        vus = 15000 if ramp else 26500
    info = dict(rate=rate, seconds=seconds, ramp=ramp, vus=vus, copies=copies,
                hold=hold, proxy=proxy, max_connections=int(sql("SHOW max_connections")),
                reserved=int(sql("SHOW superuser_reserved_connections")),
                warmup_seconds=10 if full_arrivals else 20, open_queue=full_arrivals,
                db_cpus=os.getenv("DB_CPUS", ""), client_cpus=os.getenv("CLIENT_CPUS", ""))
    load(out, info)
    sleep_until(info["epoch_ms"] + seconds*1000 + 500)
    app = call("logs", "--no-color", "app")
    if copies > 1 and not scene.startswith("04"):
        assert app.count("ready 50") == copies
    (out / "app.txt").write_text(app + "\n")
    logs = call("logs", "--no-color", "db").splitlines()
    if scene.startswith("04"):
        (out / "refusals.txt").write_text("".join(line+"\n" for line in logs if "FATAL:" in line))
    start_time = datetime.fromtimestamp(info["epoch_ms"]/1000, timezone.utc)
    end_time = datetime.fromtimestamp(info["epoch_ms"]/1000 + seconds, timezone.utc)
    slow = call("logs", "--no-color", "--since", start_time.isoformat(),
                "--until", end_time.isoformat(), "db")
    (out / "slow.txt").write_text("".join(line+"\n" for line in slow.splitlines() if "duration:" in line))
    save(out / "run.json", info)
    summarize(out)
    render(out, scene)
    target.mkdir(parents=True, exist_ok=True)
    for file in out.iterdir():
        shutil.copyfile(file, target / file.name)
    if variant:
        save(root / "summary.json", {p.parent.name: json.loads(p.read_text())
                                    for p in sorted(root.glob("*/summary.json"))})

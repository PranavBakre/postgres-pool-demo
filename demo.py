import json
import os
import shutil
import subprocess as sp
import sys
import time
from pathlib import Path

scene = Path(sys.argv[0]).stem
root = Path("results") / scene
compose = ["docker", "compose"]
states = """SELECT state,count(*) FROM pg_stat_activity
            WHERE usename='app' GROUP BY state ORDER BY state"""
statement = """SELECT calls,mean_exec_time,query FROM pg_stat_statements
               WHERE query LIKE 'SELECT sum(amount) FROM orders%'"""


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
    call("up", "-d", "--scale", f"app={copies}", "payments", "app")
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


def run_load(rate, seconds=60, hold=False, copies=1, proxy=False, limit=100,
             variant="", ramp=False, full_arrivals=False):
    from chart import render
    from report import summarize
    target = root / variant
    out = Path(".runs") / scene / (variant or "single")
    out.mkdir(parents=True, exist_ok=True)
    start(copies, hold, proxy, limit)
    vus = 3000 if rate > 500 or (rate == 500 and hold) else min(500, rate * 3)
    if full_arrivals:
        vus = 15000 if ramp else 26500
    info = dict(rate=rate, seconds=seconds, ramp=ramp, vus=vus, copies=copies,
                hold=hold, proxy=proxy, max_connections=int(sql("SHOW max_connections")),
                reserved=int(sql("SHOW superuser_reserved_connections")))
    sql("SELECT pg_stat_statements_reset()")
    with (out / "requests.txt").open("w") as raw, (out / "k6.json").open("w") as totals:
        proc = sp.Popen([*compose, "run", "--rm", "-T", "load", "run", "-q",
                         "--log-format", "raw", "-e", f"RATE={rate}", "-e", f"VUS={vus}",
                         "-e", f"SECONDS_RUN={seconds}", "-e", "RAMP=" + ("yes" if ramp else "no"),
                         "-e", "OPEN=" + ("yes" if full_arrivals else "no"), "/load.js"],
                        stdout=totals, stderr=raw)
        while proc.poll() is None:
            with (out / "requests.txt").open() as stream:
                if any(line.startswith("start,") or line[:1].isdigit() for line in stream):
                    break
            time.sleep(.25)
        time.sleep(min(seconds // 3, 12))
        info["snapshot_ms"] = int(time.time()*1000)
        info["activity"] = dict((s, int(n)) for s, n in
                                (line.split("|") for line in sql(states).splitlines()))
        if scene.startswith("04"):
            probe = sp.run([*compose, "exec", "-T", "-e", "PGPASSWORD=disposable", "db",
                            "psql", "-U", "app", "-h", "db", "-d", "postgres", "-c", "SELECT 1"],
                           capture_output=True, text=True)
            info["probe"] = probe.stderr.strip()
            info["after_probe"] = sql(states)
            info["before_clients"] = sum(info["activity"].values())
            info["after_clients"] = sum(int(row.split("|")[1]) for row in info["after_probe"].splitlines())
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
            cpu = sp.check_output(["docker", "stats", "--no-stream", "--format",
                                   "{{.Name}} {{.CPUPerc}}", *ids.split()], text=True)
            (out / "cpu.txt").write_text(cpu)
        info["during"] = sql(statement)
        if proc.wait():
            raise RuntimeError(raw.name)
    app = call("logs", "--no-color", "app")
    if copies > 1 and not scene.startswith("04"):
        assert app.count("ready 50") == copies
    (out / "app.txt").write_text(app + "\n")
    logs = call("logs", "--no-color", "db")
    if scene.startswith("04"):
        (out / "refusals.txt").write_text("".join(line+"\n" for line in logs.splitlines()
                                                   if "FATAL:" in line))
    (out / "slow.txt").write_text("".join(line+"\n" for line in logs.splitlines()
                                              if "duration:" in line))
    calls, mean, query = sql(statement).split("|")
    info.update(calls=int(calls), mean_ms=float(mean), query=query)
    save(out / "run.json", info)
    summarize(out)
    render(out, scene)
    target.mkdir(parents=True, exist_ok=True)
    for file in out.iterdir():
        shutil.copyfile(file, target / file.name)
    if variant:
        save(root / "summary.json", {p.parent.name: json.loads(p.read_text())
                                    for p in sorted(root.glob("*/summary.json"))})

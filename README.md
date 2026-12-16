# Where do the four seconds go?

At 500 arrivals a second, 20 connections spent most of their time waiting for a payment reply. The orders query averaged 7.91 ms at the live snapshot. The slow log was empty. By the fifth second, p99 had already passed four seconds. It kept climbing.

## Measurements from 16 December 2026

One run per row on the same GCP e2-standard-8. Rates in the first column are targets. The latency columns show milliseconds for successful responses. Links lead to the recordings.

| Scene and target | p50 | p99 | What happened |
| --- | ---: | ---: | --- |
| [01 · 20/s](results/01-3am/chart.html) | 208.91 | 214.05 | 1,201 successes. Peak queue 0. |
| [02 · 500/s](results/02-8pm/constant/chart.html) | 24,872.15 | 48,258.73 | 5,633 of 30,001 starts finished in 60 s. Peak queue 24,262. |
| [02 · 100 to 500/s](results/02-8pm/ramp/chart.html) | 12,278.32 | 30,423.10 | 5,675 of 17,853 starts finished in 60 s. Peak queue 11,819. |
| [03 · release early at 500/s](results/03-fix/chart.html) | 213.03 | 741.44 | 30,001 successes including drain. Peak queue 238. |
| [04 · ten copies at 500/s](results/04-ten-copies-refused/summary.json) | 210.07 | 215.49 | 3,939 successes and 11,062 HTTP 503s over 30 s. |
| [05 · limit 600 at 500/s](results/05-raise-limit/summary.json) | 215.40 | 480.12 | 15,001 successes over 30 s including drain. 18 active and 482 idle at the snapshot. |
| [06 · PgBouncer at 500/s](results/06-pgbouncer/500/chart.html) | 214.44 | 443.62 | 498.23 successes/s inside the minute. 30 servers, 7 active at Postgres. Zero drops or errors. |
| [06 · PgBouncer at 5,000/s](results/06-pgbouncer/5000/chart.html) | 5,075.63 | 5,743.87 | 578.63 successes/s inside the minute. 30 servers, 24 active at Postgres. 262,282 drops and zero HTTP errors. |
| [06 · PgBouncer at 600/s](results/06-pgbouncer/600/chart.html) | 2,052.33 | 2,583.40 | 588.38 successes/s. 30 servers, 23 active at Postgres. Zero drops or errors. |
| [06 · PgBouncer at 700/s](results/06-pgbouncer/700/chart.html) | 4,748.13 | 5,334.92 | 588.75 successes/s. 30 servers, 20 active at Postgres. 3,677 drops and zero HTTP errors. |
| [07 · session timeout](results/07-timeout-leak/summary.json) | | | Original 60,002.83 ms. Neighbour cancelled at 2,001.63 ms. SET LOCAL cancelled both in 2,001.51 and 2,002.11 ms. Role default took 2,002.26 and 2,002.20 ms. |
| [08 · plain index](results/08-index-lock/summary.json) | 14,616 | 28,409 | 28.703 s build. 1 of 1,418 sign-ups completed during the build. |
| [08 · concurrent index](results/08-index-lock/timeline.csv) | 3 | 2,836 | 25.559 s build. All 1,263 sign-ups completed during the build. |
| [09 · payment retries](results/09-charged-twice/summary.json) | | | New keys 2 charges. Saved key 1. Expired key 2. Search first 1. |

For 08 the latency columns measure inserts submitted during each build. The concurrent build was faster here, but its worst insert still took 3,067 ms. In second 19 only six inserts finished. The [lock snapshot](results/08-index-lock/locks.txt) shows all six writer sessions waiting on the table during the plain build.

At 600/s every scheduled request eventually succeeded. That was the highest tested rate with zero dropped arrivals and zero errors. The 500/s run had much lower tail latency. The 700/s run lost arrivals. Reproduce the extra checks with `./run 06-pgbouncer 600` and `./run 06-pgbouncer 700`. The lock snapshot and the additional host CPU snapshot were collected manually during these experiments.

## Reproduce a scene

Use a dedicated Linux host with Bash, Python 3.10+, Docker and Compose v2. The reference machine ran Ubuntu 24.04 on 8 vCPUs with 32 GB RAM. Allow memory for thousands of k6 virtual users and disk space for millions of users and the index sort. Everything shares this machine. Keep other jobs off it during a run.

```sh
./run 01-3am
./run 02-8pm constant
./run 02-8pm ramp
./run 03-fix
./run 04-ten-copies-refused
./run 05-raise-limit
./run 06-pgbouncer 500
./run 06-pgbouncer 5000
./run 07-timeout-leak
./run 08-index-lock
./run 09-charged-twice
docker compose down -v
```

Run one command at a time. Each starts by removing the previous `pool-demo` Compose stack and its disposable volume. Each variant gets its own run. Omit the argument for 02 or 06 to run both sequentially. Image pulls and first builds add setup time. The last stack stays up for inspection until cleanup. All passwords are throwaways on a private Docker network. The app role has no Postgres superuser privileges. It can read the PgBouncer admin console for this demo.

## Read the recordings

Each scene has a `results/<scene>/summary.json`. For 02 and 06 this collects the latest result for each recorded variant. Check `epoch_ms` for the individual run. Each load directory keeps the full k6 text stream, its counters, app logs, statements over the 100 ms log threshold, a CSV timeline and a standalone SVG chart in HTML. An empty `slow.txt` means no matching duration lines. Run `python3 chart.py` to redraw the charts.

* `requests.txt` completion rows contain scenario epoch, start and finish in Unix milliseconds, HTTP status and k6 HTTP duration in ms. Duration covers sending, waiting and receiving. Connection setup is excluded. The uncapped 02 runs add an iteration ID and separate `start,epoch,start,id` records. A start with no response at cutoff has an unknown final latency.
* `timeline.csv` groups HTTP 200 responses by completion second, starting at zero. Percentiles use nearest rank. Each app logs its pool once per second. The CSV sums samples in each bucket. A blank means no sample. Charts include drain time where applicable.
* `success_rps` counts successes completed within the load window divided by the window length. `started_rps` includes attempts still in flight at cutoff. k6 can schedule one extra iteration at the boundary. A dropped iteration never reached the app. HTTP errors and interrupted work have separate counts.
* `run.json` records observations during the run. State counts include only the app role. The observer disconnects between snapshots. `during` gives calls, mean execution time in ms and SQL from pg_stat_statements. The later `mean_ms` covers calls recorded through collection. These snapshots occur in sequence.

## What the app does

Node 22 uses pg 8.16.3. Each GET /orders runs BEGIN, sums order amounts for one customer and commits. The query scans 65,000 seeded rows. It averaged 5.02 ms in the baseline. Execution time changes with contention. Only the timeout experiment uses pg_sleep.

The payments service delays its HTTP reply by PAYMENT_MS (default 200). With HOLD_DURING_PAYMENT=true, the app waits for that reply inside the transaction. With false, the app commits and releases the connection before calling payments. POOL_SIZE defaults to 20.

For 04 to 06, each of ten replicas checks out 50 clients together at startup and releases every successful checkout. pg-pool supports min but uses it to retain existing clients. The explicit warmup creates them. k6 connects via Compose DNS and reuses sockets. Requests can land unevenly across replicas.

## What the recordings show

### 01 to 03 · Waiting for the pool

In [the constant run](results/02-8pm/constant/timeline.csv), p99 rose from 557 ms in the first second to 48,726 ms in the last. The snapshot found 17 idle in transaction and 3 active. The ramp found 20 idle in transaction. Neither slow log had an entry. The [ramp timeline](results/02-8pm/ramp/timeline.csv) first exceeds 1 s at 5–6 s, 2 s at 8–9 s and 4 s at 13–14 s.

Those runs stop observing at 60 seconds. The latency distribution excludes the 24,368 constant and 12,178 ramp requests still unfinished then. The app can keep working after the caller disconnects. k6's counters can include work during shutdown. For those two runs use the raw start IDs and completions before cutoff. A status of zero during shutdown records a cancellation.

The first attempt used 3,000 virtual users. [Constant](results/02-8pm/constant-capped/chart.html) dropped 21,299 arrivals and [ramp](results/02-8pm/ramp-capped/chart.html) dropped 9,270. The constant run levelled near 31 seconds because k6 ran out of workers. Reproduce those runs with `constant-capped` or `ramp-capped` as the second argument. These let outstanding work drain.

After early release the query averaged 11.24 ms over 30,001 calls. The queue reached 238 in the 4–5 s bucket. Three statements exceeded 100 ms. Check [the timeline](results/03-fix/timeline.csv) before describing the fix as eliminating waits.

### 04 and 05 · What 500 clients cost

The ten pools raced for 97 ordinary slots. Some startup attempts hit `sorry, too many clients already`. Replicas that opened only part of their pool return 503 when no client is idle. This keeps repeated connection attempts from also locking out the observer. The error rate depends on how many clients each replica won.

The separate app probe found 97 connected on both sides of the attempt. There were 2 active and 95 idle before it, 1 active and 96 idle after. The 98th slot returned `remaining connection slots are reserved for roles with the SUPERUSER attribute`. See [the server log](results/04-ten-copies-refused/refusals.txt).

With max_connections raised to 600, [500 backend samples](results/05-raise-limit/smaps.txt) gave 8,126,648 KiB RSS and 662,463 KiB PSS. Columns are PID, RSS and PSS in KiB. RSS counts shared pages once per mapping. PSS apportions them across processes, so use the sum for the backends' share. Docker stats reported 805 MiB for the whole database container, including background processes. Each reading has a different scope and sample time.

### 06 · A queue behind another queue

PgBouncer 1.26.1 uses transaction pooling with 30 server slots. See [SHOW POOLS](results/06-pgbouncer/5000/pools.txt) and [SHOW SERVERS](results/06-pgbouncer/5000/servers.txt). On the postgres row, fields 3 and 4 are active and waiting clients. Field 7 counts active server connections. An active server at the proxy can be between statements at Postgres.

At 5,000/s, 37,718 of 300,000 scheduled requests started. 34,718 completed inside 60 seconds. All 30 servers were busy, and 469 clients waited at the proxy. The [CPU sample](results/06-pgbouncer/5000/host.txt) put Postgres at 590% of one core, k6 at 33% and PgBouncer at 14%. The query averaged 38.09 ms. The evidence points to CPU pressure from database scans on a shared machine. Once 3,000 virtual users were busy, k6 dropped new work. The one sample cannot isolate the capacity of any one component.

### 07 · A timeout on the wrong connection

The [app experiment](src/timeout.mjs) sets a session timeout in the pool's connect event. Another client pins the just-used server in a transaction. The first client then runs its report on a second backend. The two backend PIDs and effective settings are in [the results](results/07-timeout-leak/summary.json). The cancellation message was `canceling statement due to statement timeout` (57014).

For the first fix both transactions run `SET LOCAL statement_timeout = '2s'`. The setting resets on rollback. For the second, `ALTER ROLE app SET statement_timeout = '2s'` applies to new sessions. The demo reconnects the proxy's server connections between cases. The role default stays at 2 s after rollback.

### 08 · Sign-ups while the index builds

A timer submits an insert every 20 ms to a six-client pool. Latency includes time waiting for a client and the database lock. [The CSV](results/08-index-lock/timeline.csv) groups latencies by submission second and counts completions independently. Negative time is the warmup. Both builds use the same table successively. The second sees the first run's inserts and cache state. Set USER_ROWS to change the seed size for different hardware.

The transaction test returns `CREATE INDEX CONCURRENTLY cannot run inside a transaction block`. A partial unique index scans for the two marked duplicate rows. The failure leaves [an INVALID index](results/08-index-lock/describe.txt).

### 09 · A lost response after a charge

The gateway stores synthetic charges in memory. POST /charges accepts an optional Idempotency-Key. X-Timeout: yes leaves the response open after charging. The caller aborts after 500 ms. The default key lifetime is 24 hours. The scene uses TTL_MS=2000. Expiry affects replay. Charges remain searchable at GET /charges?order_id=… .

Compare [the saved order keys](results/09-charged-twice/orders.txt), [caller log](results/09-charged-twice/app.txt) and [gateway log](results/09-charged-twice/gateway.txt). The saved key is committed before the first call. The late retry searches metadata and skips a second POST when it finds a charge. This demonstration assumes immediate search visibility and one retry worker. Concurrent callers could both search before either charge appears.

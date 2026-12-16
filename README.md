# Where do the four seconds go?

At 500 arrivals a second, p99 crossed four seconds in the fifth second. Postgres spent 5.92 ms on the query. The app held a connection for 207.32 ms because it waited for a payment reply before committing. Moving the payment call after release brought p99 down to 206.78 ms.

## One 96 vCPU machine, one run per load

Latency is in milliseconds. The last column counts HTTP 200 responses completed within the window out of requests started in that window.

| Scene | What it shows | p50 | p99 | Completed / started |
| --- | --- | ---: | ---: | ---: |
| [01 · 20/s](results/01-3am/chart.html) | Holding through payment works at low traffic | 206.48 | 208.22 | 1,196 / 1,200 |
| [02 · 500/s](results/02-8pm/constant/chart.html) | The pool queue reached 24,233 | 24,500 | 48,017 | 5,747 / 30,000 |
| [02 · ramp](results/02-8pm/ramp/chart.html) | p99 passed 1, 2 and 4 s at seconds 5, 8 and 14 | 11,986 | 30,184 | 5,779 / 17,925 |
| [03 · 500/s](results/03-fix/chart.html) | Release before payment, 0 sampled waiters at peak | 205.39 | 206.78 | 29,897 / 30,000 |
| [04 · 500/s](results/04-ten-copies-refused/summary.json) | Ten eager pools, 11,056 HTTP 503s | 206.23 | 207.48 | 3,917 / 15,000 |
| [05 · 500/s](results/05-raise-limit/summary.json) | Limit 600, all 500 clients connected | 206.09 | 207.60 | 14,897 / 15,000 |
| [06 · 500/s](results/06-pgbouncer/500/chart.html) | 13 PgBouncer server connections at the snapshot | 205.82 | 207.17 | 29,897 / 30,000 |
| [06 · 5,000/s](results/06-pgbouncer/5000/chart.html) | 50 server connections, zero drops or errors | 206.78 | 220.96 | 298,963 / 299,999 |

[07 · Session timeout](results/07-timeout-leak/summary.json) sets a two-second timeout when the pool opens a client. A second client takes that backend. Its report fails after 2.001 s. The original client gets another backend and runs for 60.001 s. SET LOCAL in each transaction and ALTER ROLE with recycled server sessions both cancel both reports in about two seconds. This test uses pg_sleep.

[08 · Index builds](results/08-index-lock/summary.json) submits a sign-up every 20 ms from a six-client pool. Each build starts on a freshly seeded table of 12,000,002 rows. The order alternates over three rounds. Median plain build time was 20.302 s with insert p99 of 20,089 ms. Concurrent builds took 23.389 s with insert p99 of 856 ms. Plain writes waited for a table lock. The longest concurrent stalls showed WALWrite and WalSync waits as Postgres wrote and flushed its write-ahead log. Some of that delay also queued later sign-ups behind six occupied clients. The failed unique build leaves an [INVALID index](results/08-index-lock/describe.txt).

[09 · Lost payment response](results/09-charged-twice/summary.json) uses a fake in-memory gateway. A fresh key per attempt produced two charges. A key saved on the order before calling produced one. A late retry after expiry produced two. Searching metadata by order ID first kept it at one. The key lifetime here is two seconds, down from 24 hours. This assumes immediate search visibility and one retry worker.

## How busy was Postgres?

Hold and query times are means in ms. Active and idle in transaction show mean, median and maximum session counts. Concurrent scans are a time average.

| Scene | Hold | Query | Active | Idle in transaction | Concurrent scans |
| --- | ---: | ---: | --- | --- | ---: |
| 01 | 206.16 | 4.79 | 0.15 / 0 / 1 | 4.02 / 4 / 5 | 0.10 |
| 02 constant | 207.32 | 5.92 | 0.52 / 0 / 4 | 19.17 / 20 / 20 | 0.57 |
| 02 ramp | 206.33 | 5.12 | 0.57 / 0 / 3 | 19.17 / 20 / 20 | 0.49 |
| 03 | 4.91 | 4.43 | 2.25 / 2 / 3 | 0.13 / 0 / 1 | 2.21 |
| 04 | 5.49 | 4.90 | 0.53 / 0.5 / 2 | 0.03 / 0 / 1 | 0.64 |
| 05 | 5.41 | 4.83 | 2.47 / 2.5 / 3 | 0.13 / 0 / 1 | 2.41 |
| 06 at 500/s | 5.12 | 4.39 | 2.18 / 2 / 3 | 0.20 / 0 / 1 | 2.19 |
| 06 at 5,000/s | 7.16 | 5.86 | 29.45 / 30 / 44 | 2.83 / 2 / 9 | 29.32 |

**Twenty connections.** In 02 the slow log was empty while the last second's p99 reached 48.50 s. Only 5,747 responses finished. The remaining 24,253 have unknown final latencies. In 03, dividing 20 by the measured hold time gives 4,071 requests/s at that cost. A pool's hold time changes with load.

**Ten copies.** Each replica checks out 50 clients at startup. Setting min to 50 retains them. In 04 the startup race left 96 app sessions. The observer occupied one more slot. The next connection failed with `remaining connection slots are reserved for roles with the SUPERUSER attribute`. A partially opened pool returns 503 when all its clients are busy. Traffic splits unevenly across replicas.

**Memory.** With the higher limit, summed RSS was 7,253,488 KiB. Summed PSS was 639,422 KiB. Use PSS for the backends' share because it divides shared pages across processes. Docker reported 797.9 MiB for the whole database container. [Per-backend PID, RSS and PSS](results/05-raise-limit/smaps.txt)

**Transaction pooling.** At 5,000/s and 5 ms per scan the workload needs about 25 simultaneous scans. PgBouncer 1.26.1 allows 50 server connections for transaction overhead and bursts. One process reached 78.53% of one core at most across five samples. The 500/s and 5,000/s runs completed 498.28 and 4,982.72 successes/s within their windows. All measured starts eventually succeeded.

## Run it

Use a dedicated Linux host with Bash, Python 3.10+, Docker and Compose v2. Run one command at a time. Each scene resets its disposable Compose volume. Leave room for 26,500 k6 virtual users and the index builds. Scene 08 runs three pairs of builds sequentially. The last stack stays up until cleanup.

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

Optional CPU pinning uses `DB_CPUS` and `CLIENT_CPUS`. Check `lscpu -e=CPU,CORE,SOCKET` first. Keep sibling threads on the same side. On this 96 vCPU host the database had 32 physical cores and the other containers shared 16. Docker used a 200 GB SSD.

## What the measurements cover

Node 22 and pg 8.16.3 run a real aggregate over 99,000 seeded orders. The app logs in without superuser privileges. The payment stub delays its HTTP reply by 200 ms. Scenes 04 through 06 use four payment replicas. Postgres 17 starts with 100 slots including three reserved for superusers. The statement log threshold is 100 ms.

Every load run warms at the target rate for 20 seconds. Scene 02 warms at 20/s for 10 seconds so the queue starts empty. The measured window lasts 60 seconds for 01, 02, 03 and 06, and 30 seconds for 04 and 05. The 02 ramp starts at 100/s and ends at 500/s. Each rate has its own run.

* k6 schedules arrivals independently of completion. A drop means the request never started. Unfinished requests had no response by cutoff. Each success rate divides HTTP 200 responses from measured arrivals completed by cutoff by the window length. The last requests can still be in flight even at a sustainable rate.
* HTTP percentiles use nearest rank on those successes. k6 measures sending through receiving and excludes connection setup. Charts group responses by completion second. Read `requests.txt` as iteration ID, start and end in Unix milliseconds, HTTP status and duration in ms. Scene 02 also records starts by ID.
* One persistent observer samples app sessions once per second. The phase shifts slightly to avoid synchronising with regular arrivals. The final row in `activity.csv` closes the counter interval. Subtract the first pg_stat_statements total execution time from the last and divide by elapsed time for mean concurrent scans. This counts query execution only.
* Each replica logs second, waiting clients, total clients, releases and summed hold time in ms. Hold starts after checkout and ends at release. It includes BEGIN and COMMIT. Queue time precedes checkout. The sample includes measured requests released within the window.
* Each scene keeps its summary and raw text under `results/`. Load scenes include `timeline.csv` and a standalone `chart.html`. Empty `slow.txt` means no logged statement met the threshold during measurement.

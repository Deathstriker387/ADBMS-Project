# Design, Build, and Break a Distributed Database

CS7-2 · Advanced DBMS · Riphah International University · Fall 2026
Hanzalah Jamal (55257) · Shoaib Farooq (55720) · Ammad Kiyani (55642) · M. Talal (55876)

A MongoDB 7.0 database for Riphah's Main (50%), Lahore (30%) and Faisalabad (20%) campuses:
a single-node baseline (Part A), a zone-sharded, replicated cluster (Part B) and failure tests (Part C).

## Folders

| Folder | Contents |
|---|---|
| `compose.yaml`, `docker/` | Part A single-node baseline and its seed data |
| `benchmark/` | Q1–Q6 load test, used for both the baseline and the cluster |
| `cluster/` | Part B: 3 config servers, 3 shards (rsM, rsL, rsF) × 3 members, 3 routers, setup and seed scripts |
| `cluster/inspect/` | Distribution, replication and `explain()` checks |
| `tests/` | Part C tests T1–T4 |
| `results/` | Raw benchmark CSVs and logs from our runs |
| `docs/` | Combined report, slides and reflections template |

Part A baseline details are at the end of this file.

> **Windows:** `.gitattributes` keeps `*.sh` files at LF line endings. If you cloned before it existed and
> `cluster-init` exits with `set: pipefail: invalid option name`, delete `cluster/init/init-cluster.sh`,
> run `git checkout -- cluster/init/init-cluster.sh`, then `docker compose -f cluster/compose.yaml up -d init`.

## Part A: baseline

```
docker compose up -d
docker compose run --build --rm benchmark --overwrite      # writes results/baseline.csv
docker compose down
```

## Part B: cluster

```
docker compose -f cluster/compose.yaml up -d --build       # 18 containers; init seeds 272,100 documents
docker compose -f cluster/compose.yaml ps
docker exec mongos-m mongosh --quiet /inspect/distribution.js
docker exec mongos-m mongosh --quiet /inspect/replication.js
docker exec mongos-m mongosh --quiet /inspect/explain.js
docker compose -f cluster/compose.yaml run --no-deps --build --rm benchmark --overwrite   # results/cluster.csv
```

## Part C: tests (cluster running)

```
docker compose -f cluster/compose.yaml build tester
```

- **T1, primary failure:** start a writer for the chosen campus, then kill that shard's primary after about 15 s.
  ```
  docker compose -f cluster/compose.yaml run -d --name t1-writer tester python t1_primary_failure.py --campus L --run-id t1-demo
  docker compose -f cluster/compose.yaml kill rsl1
  docker logs -f t1-writer
  docker compose -f cluster/compose.yaml start rsl1
  ```
- **T2, partition:** a writer writes straight to rsL's primary (`t2_partition.py write --host rsl1:27018 --w 1` or `--w majority`)
  while the primary is disconnected from `university-clusternet` for 35 s; then `t2_partition.py verify --shard rsL --run-id <id>` counts survivors.
- **T3, concurrency:** `docker compose -f cluster/compose.yaml run --rm tester python t3_concurrency.py --clients 20`
- **T4, router failure:** start `t4_router_failure.py` with `run -d`, then `docker compose -f cluster/compose.yaml kill mongos-m`.

Every test writes a log and a JSON summary to `results/part_c/`.

To write a benchmark run to a different file without replacing the committed one, add
`-e RESULTS_CSV=/results/<name>.csv` after `run`.

## Results: the `courses.CID` index

Q2 (68% of the workload) joins each enrollment to `courses` on `CID`, which had no index, so every
lookup scanned the courses collection (about 7,200 documents per Q2; in the cluster the lookup is
sent to all three shards and each one scanned its courses). Both seed scripts now create
`courses.createIndex({ CID: 1 })`, and a Q2 lookup examines 8 documents.

| Clients | Cluster ops/s before | Cluster ops/s with index | p95 ms before → with index |
|---|---:|---:|---:|
| 1 | 22.2 | 40.2 | 51.6 → 29.6 |
| 4 | 50.6 | 108.6 | 133.1 → 41.8 |
| 8 | 59.8 | 126.2 | 189.5 → 70.8 |
| 16 | 71.7 | 152.7 | 263.0 → 114.8 |

Files: `results/cluster.csv` (before), `results/cluster_cid_index.csv` (with index),
`results/baseline.csv` (baseline before), `results/baseline_cid_index.csv` (baseline with index).
Part C re-runs with the index are the `results/part_c/*-20261214-*` files; their conclusions match
the earlier runs (T1 and T2 `w: majority` lose no acknowledged write, T2 `w: 1` loses 556 of 1,496,
T3's safeguard holds, T4 has no failed reads).

**Benchmark limit on the baseline:** from about 8 clients, the single-process Python benchmark is
the bottleneck, not MongoDB (benchmark container ~120% CPU, `mongod` ~2 of 12 cores). Baseline
throughput at 8 and 16 clients therefore measures the client; that is why it plateaus near 600 ops/s
and why `baseline_cid_index.csv` is lower there even though, timed server-side with 8 parallel
`mongosh` loops, the index makes Q2 3.2× faster (1,074 vs 332 Q2/s). The cluster runs (≤ 153 ops/s)
are not client-bound.

## Stop

```
docker compose -f cluster/compose.yaml stop       # keeps data
docker compose -f cluster/compose.yaml down -v    # deletes data
```

---

## Part A details: Centralized University Database

This Compose setup runs one local MongoDB instance and seeds the centralized
university database on its first start.

### Start

From this folder, run:

```powershell
docker compose up -d
docker compose ps
docker compose logs mongo
```

MongoDB is exposed only on this computer at `localhost:27017`. The seeded
database is named `university` and contains:

| Collection | Documents |
|---|---:|
| `students` | 30,000 |
| `courses` | 900 |
| `enrollments` | 240,000 |
| `faculty` | 1,200 |

Seed data is deterministic and intended for development and benchmarking, not
real university records. Enrollment records include a 5% cross-campus course
share, matching the scenario.

Indexes: `students {Campus, CGPA}` (Q1), `students {Status, Program}` (Q6),
`enrollments {SID, Semester}` (Q2), `enrollments {CID}` (Q3),
`courses {CID}` (Q2's `$lookup`) and `faculty {Campus, Dept}`.

### Connect

If `mongosh` is installed on the host:

```powershell
mongosh "mongodb://localhost:27017/university"
```

Or open a shell inside the container:

```powershell
docker compose exec mongo mongosh university
```

Example checks:

```javascript
show collections
db.students.countDocuments()
db.enrollments.countDocuments()
db.students.findOne()
```

### Run the centralized baseline

The benchmark replays the Q1-Q6 read workload in proportion to the scenario's
daily query counts (40, 5,000, 300, 2,000, 2, and 5). It warms up for 5 seconds,
then measures each requested client count for 60 seconds. Both warm-up and
measurement errors are reported. This is a read-only workload because the
scenario's stated workload contains reads only.

Run all four required concurrency levels and write actual results to
`results/baseline.csv`:

```powershell
docker compose run --build --rm benchmark --overwrite
```

For a quick smoke test, use shorter timings:

```powershell
docker compose run --build --rm benchmark --clients 1 4 --warmup-seconds 1 --duration-seconds 5 --overwrite
```

The CSV records throughput, average latency, p95 latency, operation counts by
query, and errors. `results/baseline.csv` contains the measured baseline from
the current development environment; results can vary on other hardware.
Running with `--overwrite` replaces the table, while omitting it appends rows.
The same script can be reused against a future deployment by setting a
different `MONGODB_URI`; keep its workload and options the same for a fair
comparison.

### Stop and reset

Stop MongoDB while retaining its data:

```powershell
docker compose down
```

The initialization script only runs when MongoDB's data volume is empty. To
recreate the database from the seed, remove this project's volume and start
again:

```powershell
docker compose down -v
docker compose up -d
```

`docker compose down -v` deletes the database data stored in the Compose
volume.

A volume seeded before the `courses.CID` index was added does not get it
automatically; add it without reseeding:

```powershell
docker compose exec mongo mongosh university --eval "db.courses.createIndex({CID: 1})"
```

For the cluster, run the same command through a router:
`docker exec mongos-m mongosh university --eval "db.courses.createIndex({CID: 1})"`.

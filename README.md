# Centralized University Database

This Compose setup runs one local MongoDB instance and seeds the centralized
university database on its first start.

## Start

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

## Connect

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

## Run the centralized baseline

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

## Stop and reset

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

import argparse
import csv
import math
import os
import random
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from pymongo import MongoClient


WORKLOAD = {
    "Q1": 40,
    "Q2": 5000,
    "Q3": 300,
    "Q4": 2000,
    "Q5": 2,
    "Q6": 5,
}
CAMPUS_CODES = ("M", "L", "F")
# "baseline": the single-node layout (one faculty collection, enrollments without Campus).
# "cluster": the Deliverable 1 design (Campus on enrollments, FACULTY split into
# university.faculty_public and hr.faculty_payroll). The queries, their weights and the
# random draws are identical in both; only the collection names and Q2's extra Campus
# filter (needed for a targeted query) differ.
SCHEMA = os.environ.get("WORKLOAD_SCHEMA", "baseline")
RESULT_FIELDS = [
    "run_timestamp_utc",
    "database_version",
    "clients",
    "warmup_seconds",
    "measurement_seconds",
    "completed_operations",
    "throughput_ops_per_sec",
    "average_latency_ms",
    "p95_latency_ms",
    "errors",
    "warmup_errors",
    *(f"{query_id}_operations" for query_id in WORKLOAD),
]


def consume(cursor):
    count = 0
    for _ in cursor:
        count += 1
    return count


def campus_for_sid(sid):
    """Home campus of a student, from the same 50/30/20 split as the seed script."""
    index = int(sid[1:]) - 1
    if index < 15000:
        return "M"
    if index < 24000:
        return "L"
    return "F"


def execute_query(database, query_id, rng):
    if query_id == "Q1":
        campus = rng.choice(CAMPUS_CODES)
        return consume(
            database.students.find(
                {"Campus": campus, "CGPA": {"$lt": 2.0}},
                {"_id": 0, "SID": 1, "Name": 1, "Program": 1, "CGPA": 1},
            )
        )

    if query_id == "Q2":
        sid = f"S{rng.randint(1, 30000):05d}"
        match = {"SID": sid} if SCHEMA == "baseline" else {"Campus": campus_for_sid(sid), "SID": sid}
        return consume(
            database.enrollments.aggregate(
                [
                    {"$match": match},
                    {
                        "$lookup": {
                            "from": "courses",
                            "localField": "CID",
                            "foreignField": "CID",
                            "as": "course",
                        }
                    },
                    {"$unwind": "$course"},
                    {
                        "$project": {
                            "_id": 0,
                            "CID": 1,
                            "Semester": 1,
                            "Grade": 1,
                            "Title": "$course.Title",
                            "Credits": "$course.Credits",
                        }
                    },
                ]
            )
        )

    if query_id == "Q3":
        cid = f"C{rng.randint(1, 900):04d}"
        return consume(
            database.enrollments.aggregate(
                [
                    {"$match": {"CID": cid}},
                    {
                        "$lookup": {
                            "from": "students",
                            "localField": "SID",
                            "foreignField": "_id",
                            "as": "student",
                        }
                    },
                    {"$unwind": "$student"},
                    {
                        "$project": {
                            "_id": 0,
                            "SID": 1,
                            "Name": "$student.Name",
                            "Grade": 1,
                            "Semester": 1,
                        }
                    },
                ]
            )
        )

    if query_id == "Q4":
        faculty = database.faculty if SCHEMA == "baseline" else database.faculty_public
        return consume(
            faculty.find(
                {},
                {"_id": 0, "Name": 1, "Dept": 1, "Email": 1},
            )
        )

    if query_id == "Q5":
        payroll = database.faculty if SCHEMA == "baseline" else database.client["hr"].faculty_payroll
        return consume(
            payroll.find(
                {},
                {"_id": 0, "Name": 1, "Salary": 1, "BankAccount": 1},
            )
        )

    if query_id == "Q6":
        return consume(
            database.students.aggregate(
                [
                    {"$match": {"Status": "Active"}},
                    {"$group": {"_id": "$Program", "count": {"$sum": 1}}},
                ]
            )
        )

    raise ValueError(f"Unknown workload query: {query_id}")


def run_phase(database, clients, seconds, seed):
    barrier = threading.Barrier(clients + 1)
    worker_results = [
        {"latencies": [], "counts": Counter(), "errors": []}
        for _ in range(clients)
    ]
    deadline = time.perf_counter() + seconds

    def worker(worker_id):
        rng = random.Random(seed + worker_id)
        result = worker_results[worker_id]
        barrier.wait()

        while time.perf_counter() < deadline:
            query_id = rng.choices(
                tuple(WORKLOAD),
                weights=tuple(WORKLOAD.values()),
                k=1,
            )[0]
            started = time.perf_counter()
            try:
                execute_query(database, query_id, rng)
            except Exception as error:
                result["errors"].append(f"{query_id}: {type(error).__name__}: {error}")
            finally:
                result["counts"][query_id] += 1
                result["latencies"].append((time.perf_counter() - started) * 1000)

    threads = [
        threading.Thread(target=worker, args=(worker_id,), daemon=True)
        for worker_id in range(clients)
    ]
    for thread in threads:
        thread.start()

    started = time.perf_counter()
    deadline = started + seconds
    barrier.wait()
    time.sleep(seconds)
    for thread in threads:
        thread.join()

    latencies = [
        latency
        for result in worker_results
        for latency in result["latencies"]
    ]
    counts = Counter()
    errors = []
    for result in worker_results:
        counts.update(result["counts"])
        errors.extend(result["errors"])

    return latencies, counts, errors


def percentile_95(latencies):
    ordered = sorted(latencies)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def append_result(path, row, overwrite=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = overwrite or not path.exists() or path.stat().st_size == 0
    mode = "w" if overwrite else "a"
    with path.open(mode, newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=RESULT_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Benchmark the university MongoDB (single node or cluster) using Q1-Q6."
    )
    parser.add_argument(
        "--schema",
        choices=("baseline", "cluster"),
        default=os.environ.get("WORKLOAD_SCHEMA", "baseline"),
    )
    parser.add_argument("--clients", nargs="+", type=int, default=[1, 4, 8, 16])
    parser.add_argument("--duration-seconds", type=int, default=60)
    parser.add_argument("--warmup-seconds", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261206)
    parser.add_argument(
        "--results",
        default=os.environ.get("RESULTS_CSV", "results/baseline.csv"),
    )
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def main():
    args = parse_args()
    global SCHEMA
    SCHEMA = args.schema
    if any(clients < 1 for clients in args.clients):
        raise ValueError("Client counts must be positive integers.")
    if args.duration_seconds < 1 or args.warmup_seconds < 0:
        raise ValueError("Duration must be positive and warm-up cannot be negative.")

    uri = os.environ.get("MONGODB_URI", "mongodb://localhost:27017/university")
    results_path = Path(args.results)
    client = MongoClient(uri, maxPoolSize=max(args.clients), serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
        database = client.get_database()
        version = client.server_info()["version"]
        print(f"Connected to MongoDB {version} ({SCHEMA} layout); workload weights: {WORKLOAD}")
        had_errors = False

        for index, concurrency in enumerate(args.clients):
            if args.warmup_seconds:
                _, _, warmup_errors = run_phase(
                    database,
                    concurrency,
                    args.warmup_seconds,
                    args.seed + index * 1000,
                )
            else:
                warmup_errors = []
            if warmup_errors:
                had_errors = True

            latencies, counts, errors = run_phase(
                database,
                concurrency,
                args.duration_seconds,
                args.seed + index * 1000 + 1,
            )
            if errors:
                had_errors = True
            completed = len(latencies)
            if completed == 0:
                raise RuntimeError(f"No operations completed with {concurrency} clients.")

            row = {
                "run_timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "database_version": version,
                "clients": concurrency,
                "warmup_seconds": args.warmup_seconds,
                "measurement_seconds": args.duration_seconds,
                "completed_operations": completed,
                "throughput_ops_per_sec": f"{completed / args.duration_seconds:.2f}",
                "average_latency_ms": f"{sum(latencies) / completed:.2f}",
                "p95_latency_ms": f"{percentile_95(latencies):.2f}",
                "errors": len(errors),
                "warmup_errors": len(warmup_errors),
                **{f"{query_id}_operations": counts[query_id] for query_id in WORKLOAD},
            }
            append_result(results_path, row, overwrite=args.overwrite and index == 0)

            print(
                f"{concurrency} clients: {completed} operations, "
                f"{row['throughput_ops_per_sec']} ops/s, "
                f"avg {row['average_latency_ms']} ms, "
                f"p95 {row['p95_latency_ms']} ms, "
                f"errors {len(errors)} (warm-up {len(warmup_errors)}); "
                f"saved to {results_path}"
            )
            for message in (warmup_errors + errors)[:5]:
                print(f"  ERROR: {message}", file=sys.stderr)

        if had_errors:
            return 1
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())

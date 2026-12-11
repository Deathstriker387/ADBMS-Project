"""T4 bonus: the router as a single point of failure.

Runs the Q2 read (the most frequent query) in a loop through a connection string that
lists all three mongos routers. The runner script kills mongos-m meanwhile. If the client
keeps working through mongos-l and mongos-f, a single router is not a single point of
failure for a client that knows several routers.
"""
import argparse
import json
import os
import random
import time
from collections import Counter

from pymongo import MongoClient


def campus_for(n):
    return "M" if n <= 15000 else ("L" if n <= 24000 else "F")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=40)
    parser.add_argument("--run-id", default=f"t4-{int(time.time())}")
    parser.add_argument("--out", default="/results/part_c")
    args = parser.parse_args()

    uri = os.environ.get("ROUTER_URI", "mongodb://mongos-m:27017/university")
    client = MongoClient(uri, retryReads=True, serverSelectionTimeoutMS=10000, appname="t4-reader")
    db = client.get_database()
    rng = random.Random(4)
    ok = Counter()
    bad = Counter()
    errors = Counter()
    longest = 0.0
    start = time.time()
    last_ok = start
    print(f"T4 reader: Q2 through {uri} for {args.seconds}s", flush=True)
    while time.time() - start < args.seconds:
        n = rng.randint(1, 30000)
        try:
            list(db.enrollments.find({"Campus": campus_for(n), "SID": f"S{n:05d}"}, {"_id": 0, "CID": 1}))
            now = time.time()
            longest = max(longest, now - last_ok)
            last_ok = now
            ok[int(now - start)] += 1
        except Exception as error:  # noqa: BLE001
            errors[type(error).__name__] += 1
            bad[int(time.time() - start)] += 1
            time.sleep(0.05)
    total = sum(ok.values())
    summary = {"test": "T4 router failure (bonus)", "run_id": args.run_id, "successful_reads": total,
               "failed_reads": sum(bad.values()), "error_types": dict(errors),
               "longest_pause_s": round(longest, 2),
               "reads_per_second": [ok[s] for s in range(args.seconds)]}
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, f"{args.run_id}_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print("\n===== T4 RESULT =====")
    print(f"successful reads   : {total}")
    print(f"failed reads       : {sum(bad.values())} {dict(errors)}")
    print(f"longest pause      : {longest:.2f} s")
    print("reads per second   : " + " ".join(str(ok[s]) for s in range(args.seconds)))


if __name__ == "__main__":
    main()

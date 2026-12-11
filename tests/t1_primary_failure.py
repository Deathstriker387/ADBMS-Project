"""T1: primary failure under load.

Writes registration records continuously through the routers to one shard (chosen by
campus) with w: "majority". The runner script kills that shard's primary meanwhile.
Afterwards it reports the longest pause between acknowledged writes, the number of
acknowledged writes versus the number actually stored, and any acknowledged write lost.
"""
import argparse
import csv
import json
import os
import random
import time
from collections import Counter
from datetime import datetime, timezone

from pymongo import MongoClient
from pymongo.read_concern import ReadConcern

CAMPUS_STUDENTS = {"M": (1, 15000), "L": (15001, 24000), "F": (24001, 30000)}
CAMPUS_COURSES = {"M": (1, 450), "L": (451, 720), "F": (721, 900)}


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%M:%S.%f")[:-3]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--campus", default="L", choices=("M", "L", "F"))
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--run-id", default=f"t1-{int(time.time())}")
    parser.add_argument("--out", default="/results/part_c")
    args = parser.parse_args()

    uri = os.environ.get("ROUTER_URI", "mongodb://mongos-m:27017/university")
    client = MongoClient(
        uri,
        w="majority",
        wtimeoutMS=10000,
        retryWrites=True,
        serverSelectionTimeoutMS=30000,
        appname="t1-writer",
    )
    coll = client.get_database().registrations
    rng = random.Random(1)
    lo, hi = CAMPUS_STUDENTS[args.campus]
    clo, chi = CAMPUS_COURSES[args.campus]

    acked = []
    errors = Counter()
    per_second = Counter()
    errors_per_second = Counter()
    first_error = None
    longest_gap = (0.0, None, None)

    start = time.time()
    last_ack = start
    seq = 0
    print(f"[{utc(start)}] T1 writer started: run {args.run_id}, campus {args.campus}, "
          f"{args.seconds}s, w=majority, retryWrites=true", flush=True)

    while time.time() - start < args.seconds:
        seq += 1
        sid = f"S{rng.randint(lo, hi):05d}"
        doc = {
            "_id": f"{args.run_id}:{seq:06d}",
            "run": args.run_id,
            "seq": seq,
            "Campus": args.campus,
            "SID": sid,
            "CID": f"C{rng.randint(clo, chi):04d}",
            "Semester": "Spring 2027",
            "created": datetime.now(timezone.utc),
        }
        t0 = time.time()
        try:
            coll.insert_one(doc)
            now = time.time()
            gap = now - last_ack
            if gap > longest_gap[0]:
                longest_gap = (gap, last_ack, now)
            last_ack = now
            acked.append(doc["_id"])
            per_second[int(now - start)] += 1
        except Exception as error:  # noqa: BLE001 - every failure is recorded
            now = time.time()
            name = type(error).__name__
            errors[name] += 1
            errors_per_second[int(now - start)] += 1
            if first_error is None:
                first_error = now
                print(f"[{utc(now)}] first write error: {name}: {str(error)[:160]}", flush=True)
            time.sleep(0.05)

    end = time.time()
    print(f"[{utc(end)}] writing finished: {len(acked)} acknowledged, "
          f"{sum(errors.values())} failed attempts", flush=True)

    # Verify through the routers with majority reads, retrying until the cluster answers.
    stored = None
    for _ in range(60):
        try:
            rc_coll = coll.with_options(read_concern=ReadConcern("majority"))
            stored = {d["_id"] for d in rc_coll.find({"run": args.run_id}, {"_id": 1})}
            break
        except Exception as error:  # noqa: BLE001
            print(f"verify waiting: {type(error).__name__}", flush=True)
            time.sleep(2)
    if stored is None:
        raise SystemExit("could not read back the results")

    acked_set = set(acked)
    lost = sorted(acked_set - stored)
    unacked_but_stored = sorted(stored - acked_set)

    summary = {
        "test": "T1 primary failure under load",
        "run_id": args.run_id,
        "campus": args.campus,
        "write_concern": "majority",
        "duration_s": round(end - start, 1),
        "attempts": seq,
        "acknowledged": len(acked),
        "failed_attempts": sum(errors.values()),
        "error_types": dict(errors),
        "stored": len(stored),
        "acknowledged_but_lost": len(lost),
        "stored_but_not_acknowledged": len(unacked_but_stored),
        "longest_pause_s": round(longest_gap[0], 2),
        "longest_pause_from_utc": utc(longest_gap[1]) if longest_gap[1] else None,
        "longest_pause_to_utc": utc(longest_gap[2]) if longest_gap[2] else None,
        "lost_ids": lost[:20],
    }

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, f"{args.run_id}_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    with open(os.path.join(args.out, f"{args.run_id}_timeline.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["second", "acknowledged_writes", "failed_attempts"])
        for s in range(int(end - start) + 1):
            w.writerow([s, per_second[s], errors_per_second[s]])

    print("\n===== T1 RESULT =====")
    print(f"acknowledged writes          : {len(acked)}")
    print(f"documents actually stored    : {len(stored)}")
    print(f"acknowledged but LOST        : {len(lost)}")
    print(f"stored but not acknowledged  : {len(unacked_but_stored)}  (write applied, reply lost in the failover)")
    print(f"failed attempts              : {sum(errors.values())}  {dict(errors)}")
    print(f"longest pause between acks   : {longest_gap[0]:.2f} s  "
          f"({summary['longest_pause_from_utc']} -> {summary['longest_pause_to_utc']} UTC)")
    print("verdict                      : " + ("NO acknowledged write lost" if not lost else "ACKNOWLEDGED WRITES LOST"))


if __name__ == "__main__":
    main()

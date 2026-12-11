"""T3: correctness under concurrency for the critical operation (course registration).

Rules the registration must protect:
  R1  a course section is never oversold (enrolled <= capacity)
  R2  a student is never enrolled twice in the same course and semester

Phase A  WITHOUT safeguard: read the seat count, then write it back (read-modify-write).
Phase B  WITH safeguard: one transaction doing a conditional atomic $inc
         ({enrolled: {$lt: capacity}}) plus the registration insert, write concern majority.
Phase C  R2: many clients register the SAME student in the SAME course at the same moment;
         the unique _id SID:CID:Semester lets exactly one succeed.
All clients start together behind a barrier, so they really race.
"""
import argparse
import json
import os
import threading
import time
from datetime import datetime, timezone

from pymongo import MongoClient, WriteConcern
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern

SECTION = "C0451:Spring 2027"   # a Lahore course
CID, SEMESTER, CAMPUS = "C0451", "Spring 2027", "L"
CAPACITY = 30


def race(n, fn):
    barrier = threading.Barrier(n)
    results = [None] * n

    def run(i):
        barrier.wait()
        try:
            results[i] = fn(i)
        except Exception as error:  # noqa: BLE001
            results[i] = f"error: {type(error).__name__}"

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clients", type=int, default=20)
    parser.add_argument("--think-ms", type=int, default=5,
                        help="application time between reading and writing in the unsafe version")
    parser.add_argument("--run-id", default=f"t3-{int(time.time())}")
    parser.add_argument("--out", default="/results/part_c")
    args = parser.parse_args()

    uri = os.environ.get("ROUTER_URI", "mongodb://mongos-m:27017/university")
    client = MongoClient(uri, w="majority", maxPoolSize=args.clients + 5, appname="t3")
    db = client.get_database()
    sections = db.sections
    regs = db.registrations
    run = args.run_id
    report = {"test": "T3 concurrency", "run_id": run, "clients": args.clients, "capacity": CAPACITY}

    def reset_section():
        sections.replace_one({"_id": SECTION},
                             {"_id": SECTION, "CID": CID, "Semester": SEMESTER,
                              "capacity": CAPACITY, "enrolled": CAPACITY - 1},
                             upsert=True)

    def reg_doc(sid, phase):
        return {"_id": f"{sid}:{CID}:{SEMESTER}:{run}:{phase}", "run": run, "phase": phase,
                "Campus": CAMPUS, "SID": sid, "CID": CID, "Semester": SEMESTER,
                "created": datetime.now(timezone.utc)}

    print(f"T3 run {run}: {args.clients} clients race for the LAST seat of {SECTION} "
          f"(capacity {CAPACITY}, {CAPACITY - 1} already taken)\n")

    # ---------------- Phase A: no safeguard ----------------
    reset_section()

    def unsafe(i):
        sid = f"S{15001 + i:05d}"
        doc = sections.find_one({"_id": SECTION})
        if doc["enrolled"] < doc["capacity"]:
            time.sleep(args.think_ms / 1000)
            sections.update_one({"_id": SECTION}, {"$set": {"enrolled": doc["enrolled"] + 1}})
            regs.insert_one(reg_doc(sid, "A-unsafe"))
            return "registered"
        return "full"

    a = race(args.clients, unsafe)
    a_regs = regs.count_documents({"run": run, "phase": "A-unsafe"})
    a_enrolled = sections.find_one({"_id": SECTION})["enrolled"]
    report["phase_A_without_safeguard"] = {
        "think_ms": args.think_ms,
        "clients_told_registered": a.count("registered"),
        "registrations_stored": a_regs,
        "seat_counter_after": a_enrolled,
        "true_enrolled": CAPACITY - 1 + a_regs,
        "rule_R1_oversold": CAPACITY - 1 + a_regs > CAPACITY,
    }
    print("Phase A  WITHOUT safeguard (read seats, then write seats+1)")
    print(f"  clients told 'registered' : {a.count('registered')}")
    print(f"  registrations stored      : {a_regs}  for 1 free seat")
    print(f"  seat counter afterwards   : {a_enrolled}  (counter is wrong: lost updates)")
    print("  R1 never oversold         : " + ("BROKEN - section oversold" if CAPACITY - 1 + a_regs > CAPACITY else "held this time"))

    # ---------------- Phase B: safeguard ----------------
    reset_section()

    def safe(i):
        sid = f"S{15101 + i:05d}"

        def txn(session):
            r = sections.update_one({"_id": SECTION, "enrolled": {"$lt": CAPACITY}},
                                    {"$inc": {"enrolled": 1}}, session=session)
            if r.modified_count == 0:
                return "full"
            regs.insert_one(reg_doc(sid, "B-safe"), session=session)
            return "registered"

        with client.start_session() as session:
            return session.with_transaction(
                txn,
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority"),
            )

    b = race(args.clients, safe)
    b_regs = regs.count_documents({"run": run, "phase": "B-safe"})
    b_enrolled = sections.find_one({"_id": SECTION})["enrolled"]
    report["phase_B_with_safeguard"] = {
        "clients_told_registered": b.count("registered"),
        "clients_told_full": b.count("full"),
        "errors": [x for x in b if isinstance(x, str) and x.startswith("error")],
        "registrations_stored": b_regs,
        "seat_counter_after": b_enrolled,
        "rule_R1_holds": b_regs <= 1 and b_enrolled <= CAPACITY,
    }
    print("\nPhase B  WITH safeguard (transaction: conditional $inc where enrolled < capacity, w: majority)")
    print(f"  clients told 'registered' : {b.count('registered')}")
    print(f"  clients told 'full'       : {b.count('full')}")
    print(f"  registrations stored      : {b_regs}")
    print(f"  seat counter afterwards   : {b_enrolled} / {CAPACITY}")
    print("  R1 never oversold         : " + ("HOLDS" if b_regs <= 1 and b_enrolled <= CAPACITY else "BROKEN"))

    # ---------------- Phase C: double enrollment ----------------
    same_id = f"S15050:{CID}:{SEMESTER}:{run}:C-double"

    def double(i):
        doc = reg_doc("S15050", "C-double")
        doc["_id"] = same_id
        doc["client"] = i
        try:
            regs.insert_one(doc)
            return "registered"
        except DuplicateKeyError:
            return "duplicate rejected"

    c = race(args.clients, double)
    c_regs = regs.count_documents({"run": run, "phase": "C-double"})
    report["phase_C_double_enrollment"] = {
        "clients_told_registered": c.count("registered"),
        "duplicates_rejected": c.count("duplicate rejected"),
        "registrations_stored": c_regs,
        "rule_R2_holds": c_regs == 1,
    }
    print(f"\nPhase C  {args.clients} clients register student S15050 in {CID} {SEMESTER} at once")
    print(f"  succeeded                 : {c.count('registered')}")
    print(f"  rejected as duplicate     : {c.count('duplicate rejected')}")
    print(f"  registrations stored      : {c_regs}")
    print("  R2 never double-enrolled  : " + ("HOLDS" if c_regs == 1 else "BROKEN"))

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, f"{run}_summary.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()

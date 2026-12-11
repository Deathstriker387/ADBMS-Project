"""T2: network partition, w: 1 versus w: "majority".

"write"  connects DIRECTLY to one replica-set member (the current primary of a shard) and
         keeps inserting registration records with the chosen write setting. The runner
         script cuts that member off from the cluster network for 30+ seconds while this
         writer can still reach it over a separate network, so the isolated primary keeps
         receiving writes until it notices it has lost its majority.
"verify" reads the records back from the replica set after the network is reconnected
         (majority read) and reports how many acknowledged writes survived.
"""
import argparse
import json
import os
import time
from datetime import datetime, timezone

from pymongo import MongoClient
from pymongo.read_concern import ReadConcern


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%M:%S.%f")[:-3]


def write(args):
    w = 1 if args.w == "1" else "majority"
    extra = {"wtimeoutMS": 3000} if w == "majority" else {}
    client = MongoClient(
        f"mongodb://{args.host}/?directConnection=true",
        w=w,
        **extra,
        retryWrites=False,
        serverSelectionTimeoutMS=2000,
        connectTimeoutMS=2000,
        socketTimeoutMS=6000,
        appname=f"t2-writer-w{args.w}",
    )
    coll = client["t2_partition"]["registrations"]
    acked = []
    ack_times = []
    errors = 0
    first_error = None
    seq = 0
    start = time.time()
    print(f"[{utc(start)}] T2 writer: run {args.run_id}, target {args.host}, w={args.w}, {args.seconds}s", flush=True)
    while time.time() - start < args.seconds:
        seq += 1
        _id = f"{args.run_id}:{seq:06d}"
        try:
            coll.insert_one({"_id": _id, "run": args.run_id, "seq": seq, "SID": f"S{15001 + seq % 9000:05d}",
                             "CID": "C0451", "Semester": "Spring 2027", "w": args.w,
                             "created": datetime.now(timezone.utc)})
            acked.append(_id)
            ack_times.append(time.time() - start)
        except Exception as error:  # noqa: BLE001
            errors += 1
            if first_error is None:
                first_error = time.time()
                print(f"[{utc(first_error)}] first error: {type(error).__name__}: {str(error)[:150]}", flush=True)
            time.sleep(0.1)
        time.sleep(0.01)
    end = time.time()
    last_ack = ack_times[-1] if ack_times else None
    print(f"[{utc(end)}] done: {len(acked)} acknowledged, {errors} failed attempts; "
          f"last acknowledgement at +{last_ack:.1f}s" if last_ack is not None else "no acknowledgements", flush=True)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, f"{args.run_id}_writer.json"), "w", encoding="utf-8") as f:
        json.dump({"run_id": args.run_id, "w": args.w, "host": args.host, "acked": acked,
                   "ack_times": [round(t, 2) for t in ack_times], "failed_attempts": errors,
                   "started_utc": utc(start), "ended_utc": utc(end)}, f)


def verify(args):
    p = args.shard.lower()
    uri = f"mongodb://{p}1:27018,{p}2:27018,{p}3:27018/?replicaSet={args.shard}"
    client = MongoClient(uri, serverSelectionTimeoutMS=60000)
    coll = client["t2_partition"]["registrations"].with_options(read_concern=ReadConcern("majority"))
    with open(os.path.join(args.out, f"{args.run_id}_writer.json"), encoding="utf-8") as f:
        writer = json.load(f)
    stored = None
    for _ in range(60):
        try:
            stored = {d["_id"] for d in coll.find({"run": args.run_id}, {"_id": 1})}
            break
        except Exception as error:  # noqa: BLE001
            print(f"verify waiting: {type(error).__name__}", flush=True)
            time.sleep(2)
    acked = set(writer["acked"])
    survived = acked & stored
    lost = sorted(acked - stored)
    primary = client.admin.command("hello").get("primary")
    summary = {
        "test": "T2 network partition",
        "run_id": args.run_id,
        "write_concern": "w:1" if writer["w"] == "1" else "w:majority",
        "isolated_member": writer["host"],
        "acknowledged": len(acked),
        "survived_after_reconnect": len(survived),
        "acknowledged_but_lost": len(lost),
        "failed_attempts": writer["failed_attempts"],
        "current_primary": primary,
        "lost_ids_sample": lost[:10],
    }
    with open(os.path.join(args.out, f"{args.run_id}_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"\n===== T2 RESULT ({summary['write_concern']}) =====")
    print(f"isolated member              : {writer['host']}")
    print(f"acknowledged writes          : {len(acked)}")
    print(f"survived after reconnect     : {len(survived)}")
    print(f"acknowledged but LOST        : {len(lost)}  (rolled back when the old primary rejoined)")
    print(f"failed / timed-out attempts  : {writer['failed_attempts']}")
    print(f"primary now                  : {primary}")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    pw = sub.add_parser("write")
    pw.add_argument("--host", required=True)
    pw.add_argument("--w", choices=("1", "majority"), required=True)
    pw.add_argument("--seconds", type=int, default=60)
    pw.add_argument("--run-id", required=True)
    pw.add_argument("--out", default="/results/part_c")
    pv = sub.add_parser("verify")
    pv.add_argument("--shard", default="rsL")
    pv.add_argument("--run-id", required=True)
    pv.add_argument("--out", default="/results/part_c")
    args = parser.parse_args()
    write(args) if args.cmd == "write" else verify(args)


if __name__ == "__main__":
    main()

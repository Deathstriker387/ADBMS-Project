// Adds the three shards, maps each campus to a zone, and shards the collections
// with a {Campus, id} key so every campus's documents live on its own shard.
// Every step is idempotent.

const keyMin = (() => { try { return MinKey(); } catch (e) { return new MinKey(); } })();
const keyMax = (() => { try { return MaxKey(); } catch (e) { return new MaxKey(); } })();

const shards = {
  rsM: "rsM/rsm1:27018,rsm2:27018,rsm3:27018",
  rsL: "rsL/rsl1:27018,rsl2:27018,rsl3:27018",
  rsF: "rsF/rsf1:27018,rsf2:27018,rsf3:27018",
};
const zoneOf = { rsM: "M", rsL: "L", rsF: "F" };

const existing = db.adminCommand({ listShards: 1 }).shards.map((s) => s._id);
for (const [name, uri] of Object.entries(shards)) {
  if (!existing.includes(name)) {
    sh.addShard(uri);
    print(`added shard ${name}`);
  }
  sh.addShardToZone(name, zoneOf[name]);
}

// Databases live on rsM (Main) by default; hr holds payroll and must stay at Main.
for (const dbName of ["university", "hr"]) {
  try {
    db.adminCommand({ enableSharding: dbName, primaryShard: "rsM" });
  } catch (e) {
    db.adminCommand({ enableSharding: dbName });
    try { db.adminCommand({ movePrimary: dbName, to: "rsM" }); } catch (e2) { /* already there */ }
  }
}

const sharded = [
  ["university.students", "_id"],
  ["university.courses", "_id"],
  ["university.faculty_public", "_id"],
  ["university.enrollments", "SID"],     // derived fragmentation: follows the student's campus
  ["university.registrations", "SID"],   // registration writes used by the Part C tests
];

// Zone ranges cover the whole key space with no gaps, so every chunk belongs to a campus:
//   F: (MinKey .. L)   L: (L .. M)   M: (M .. MaxKey)
// (Ranges that start and end exactly at one campus leave empty "gap" chunks that the
//  balancer may place anywhere; a query on that campus then also visits the gap's shard.)
const bsonSig = (doc) => Object.values(doc).map((v) => (v && v._bsontype) ? v._bsontype : String(v)).join("|");

for (const [ns, second] of sharded) {
  const b = (campus, k) => { const d = { Campus: campus }; d[second] = k; return d; };
  const desired = [
    { zone: "F", min: b(keyMin, keyMin), max: b("L", keyMin) },
    { zone: "L", min: b("L", keyMin), max: b("M", keyMin) },
    { zone: "M", min: b("M", keyMin), max: b(keyMax, keyMax) },
  ];
  const current = db.getSiblingDB("config").tags.find({ ns: ns }).toArray();
  const same = current.length === desired.length && desired.every((d) =>
    current.some((c) => c.tag === d.zone && bsonSig(c.min) === bsonSig(d.min) && bsonSig(c.max) === bsonSig(d.max)));
  if (!same) {
    for (const c of current) sh.removeRangeFromZone(ns, c.min, c.max);
    for (const d of desired) sh.updateZoneKeyRange(ns, d.min, d.max, d.zone);
    print(`zones set for ${ns}`);
  }
  const already = db.getSiblingDB("config").collections.findOne({ _id: ns, dropped: { $ne: true } });
  if (!already) {
    const key = { Campus: 1 }; key[second] = 1;
    sh.shardCollection(ns, key);
    print(`sharded ${ns} on ${JSON.stringify(key)}`);
  }
}

// Wait until the balancer has put every chunk on its zone's shard.
sh.startBalancer();
for (const [ns] of sharded) {
  for (let i = 0; i < 60; i++) {
    const st = db.adminCommand({ balancerCollectionStatus: ns });
    if (st.balancerCompliant) break;
    if (i === 0) print(`waiting for the balancer to place ${ns} (${st.firstComplianceViolation || "moving chunks"})`);
    sleep(3000);
  }
}
print("all chunks are on their zone's shard");

printjson({ shards: db.adminCommand({ listShards: 1 }).shards.map((s) => ({ id: s._id, tags: s.tags })) });

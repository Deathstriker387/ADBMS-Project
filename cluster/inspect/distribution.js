// Part B item 1: distribution of each sharded collection across the shards.
const u = db.getSiblingDB("university");
const collections = ["students", "enrollments", "courses", "faculty_public"];

for (const name of collections) {
  print(`\n==================== university.${name} ====================`);
  print(u[name].getShardDistribution());
}

print("\n==================== Summary: documents per shard ====================");
print("collection".padEnd(16) + "rsM (Main)".padStart(12) + "rsL (Lahore)".padStart(14) +
      "rsF (Fsd)".padStart(12) + "total".padStart(10));
for (const name of collections) {
  const perShard = { rsM: 0, rsL: 0, rsF: 0 };
  u[name].aggregate([{ $collStats: { count: {} } }]).forEach((s) => { perShard[s.shard] = s.count; });
  const total = perShard.rsM + perShard.rsL + perShard.rsF;
  const pct = (n) => `${n} (${total ? Math.round((n / total) * 100) : 0}%)`;
  print(name.padEnd(16) + pct(perShard.rsM).padStart(12) + pct(perShard.rsL).padStart(14) +
        pct(perShard.rsF).padStart(12) + String(total).padStart(10));
}
const payroll = db.getSiblingDB("hr").faculty_payroll;
print(`hr.faculty_payroll: ${payroll.countDocuments()} documents, unsharded, primary shard ` +
      `${db.getSiblingDB("config").databases.findOne({ _id: "hr" }).primary}`);

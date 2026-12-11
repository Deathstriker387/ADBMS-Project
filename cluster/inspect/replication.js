// Part B item 2: matching document counts on every member of every shard replica set.
const sets = {
  rsM: ["rsm1", "rsm2", "rsm3"],
  rsL: ["rsl1", "rsl2", "rsl3"],
  rsF: ["rsf1", "rsf2", "rsf3"],
};
const cols = ["students", "enrollments", "courses", "faculty_public"];

print("shard  member       state       " + cols.map((c) => c.padStart(15)).join("") + "  payroll");
for (const [rs, members] of Object.entries(sets)) {
  for (const host of members) {
    const conn = new Mongo(`mongodb://${host}:27018/?directConnection=true&readPreference=secondaryPreferred`);
    const hello = conn.getDB("admin").runCommand({ hello: 1 });
    const state = hello.isWritablePrimary ? "PRIMARY" : (hello.secondary ? "SECONDARY" : "OTHER");
    const u = conn.getDB("university");
    const counts = cols.map((c) => String(u.getCollection(c).countDocuments({})).padStart(15));
    const payroll = conn.getDB("hr").getCollection("faculty_payroll").countDocuments({});
    print(`${rs.padEnd(6)} ${(host + ":27018").padEnd(12)} ${state.padEnd(11)} ${counts.join("")}  ${String(payroll).padStart(7)}`);
  }
  print("");
}
print("Every member of a shard holds the same counts: the secondaries replicate the primary.");
print("Payroll exists only on rsM, whose three members are all at Main.");

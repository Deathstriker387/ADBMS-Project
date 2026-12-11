// Part B item 4: query routing. Which shards does mongos send each workload query to?
const u = db.getSiblingDB("university");

function findSummary(label, why, cursor) {
  const exp = cursor.explain("executionStats");
  const plan = exp.queryPlanner.winningPlan;
  const shards = (plan.shards || []).map((s) => s.shardName);
  const stats = exp.executionStats || {};
  const kind = shards.length === 1 ? "TARGETED (one shard)"
    : shards.length < 3 ? `PARTLY TARGETED (${shards.length} of 3 shards)` : "SCATTER-GATHER (all shards)";
  print(`\n${label}`);
  print(`  ${why}`);
  print(`  mongos stage : ${plan.stage}  ->  ${kind}`);
  print(`  shards used  : ${shards.join(", ")}`);
  print(`  returned ${stats.nReturned} docs, examined ${stats.totalDocsExamined} docs, ${stats.executionTimeMillis} ms`);
}

function aggSummary(label, why, coll, pipeline) {
  const exp = coll.explain("executionStats").aggregate(pipeline);
  const shards = Object.keys(exp.shards || {});
  const kind = shards.length === 1 ? "TARGETED (one shard)" : "SCATTER-GATHER (all shards)";
  print(`\n${label}`);
  print(`  ${why}`);
  print(`  shards used  : ${shards.join(", ")}  ->  ${kind}`);
}

print("Routing analysis through mongos (explain executionStats)");

findSummary(
  "Q2  enrollments.find({Campus: 'L', SID: 'S20000'})   [68% of the workload]",
  "Filter contains the full shard key prefix {Campus, SID}, so mongos routes to one shard.",
  u.enrollments.find({ Campus: "L", SID: "S20000" }));

aggSummary(
  "Q2  as the benchmark runs it: aggregate $match {Campus, SID} + $lookup courses",
  "The $match stage is routed to one shard; the $lookup into courses runs from that shard.",
  u.enrollments,
  [{ $match: { Campus: "L", SID: "S20000" } },
   { $lookup: { from: "courses", localField: "CID", foreignField: "CID", as: "course" } }]);

findSummary(
  "Q2's $lookup step: courses.find({CID: 'C0009'})   [runs once per enrollment, ~8 times per Q2]",
  "courses is sharded on {Campus, _id}; the lookup matches on CID, which is not a shard-key prefix,\n  so every course lookup inside Q2 is sent to all three shards.",
  u.courses.find({ CID: "C0009" }));

findSummary(
  "Q1  students.find({Campus: 'F', CGPA: {$lt: 2.0}})",
  "Campus is the first shard-key field, so mongos routes to the Faisalabad shard only.",
  u.students.find({ Campus: "F", CGPA: { $lt: 2.0 } }, { _id: 0, SID: 1, Name: 1, CGPA: 1 }));

findSummary(
  "Q4  faculty_public.find({}, {Name, Dept, Email})   [27% of the workload]",
  "No filter at all: the directory needs every campus, so all three shards answer.",
  u.faculty_public.find({}, { _id: 0, Name: 1, Dept: 1, Email: 1 }));

findSummary(
  "Q3  enrollments.find({CID: 'C0451'})",
  "CID is not in the shard key; cross-campus electives may sit on any shard.",
  u.enrollments.find({ CID: "C0451" }));

findSummary(
  "Q2 without Campus: enrollments.find({SID: 'S20000'})",
  "Same query as the baseline used. SID alone is not a shard-key prefix, so it is scattered.",
  u.enrollments.find({ SID: "S20000" }));

print("\nConclusion: the shard key serves the most frequent query (Q2) as a targeted query,");
print("provided the application passes the student's campus. Q4 and Q3 are scatter-gather.");

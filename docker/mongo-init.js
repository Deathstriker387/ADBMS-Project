const university = db.getSiblingDB("university");

const campusFor = (index, total) => {
  const mainEnd = Math.floor(total * 0.5);
  const lahoreEnd = Math.floor(total * 0.8);
  if (index < mainEnd) return "M";
  if (index < lahoreEnd) return "L";
  return "F";
};

const campusCodes = ["M", "L", "F"];
const departments = ["Computer Science", "Business", "Engineering", "Social Sciences"];
const grades = ["A", "A-", "B+", "B", "B-", "C+", "C"];
const semesters = ["Fall 2025", "Spring 2026"];
const batchSize = 1000;

function insertInBatches(collection, documents) {
  for (let start = 0; start < documents.length; start += batchSize) {
    collection.insertMany(documents.slice(start, start + batchSize), { ordered: true });
  }
}

const students = [];
for (let index = 0; index < 30000; index++) {
  const number = index + 1;
  students.push({
    _id: `S${String(number).padStart(5, "0")}`,
    SID: `S${String(number).padStart(5, "0")}`,
    Name: `Student ${String(number).padStart(5, "0")}`,
    Program: ["BSCS", "BBA", "BSE", "BS Psychology"][index % 4],
    Campus: campusFor(index, 30000),
    CGPA: Number((((index * 37) % 401) / 100).toFixed(2)),
    Status: ["Active", "Graduated", "Suspended"][index % 20 === 0 ? 1 : index % 37 === 0 ? 2 : 0],
  });
}
insertInBatches(university.students, students);

const coursesByCampus = { M: [], L: [], F: [] };
const courses = [];
for (let index = 0; index < 900; index++) {
  const number = index + 1;
  const campus = campusFor(index, 900);
  const course = {
    _id: `C${String(number).padStart(4, "0")}`,
    CID: `C${String(number).padStart(4, "0")}`,
    Title: `Course ${String(number).padStart(4, "0")}`,
    Credits: [2, 3, 4][index % 3],
    Dept: departments[index % departments.length],
    Campus: campus,
  };
  courses.push(course);
  coursesByCampus[campus].push(course.CID);
}
insertInBatches(university.courses, courses);

const faculty = [];
for (let index = 0; index < 1200; index++) {
  const number = index + 1;
  const fid = `F${String(number).padStart(4, "0")}`;
  faculty.push({
    _id: fid,
    FID: fid,
    Name: `Faculty ${String(number).padStart(4, "0")}`,
    Dept: departments[index % departments.length],
    Campus: campusFor(index, 1200),
    Phone: `+92-300-${String(number).padStart(7, "0")}`,
    Email: `faculty${number}@riphah.example`,
    Salary: 100000 + (index % 20) * 10000,
    BankAccount: `AC${String(number).padStart(12, "0")}`,
  });
}
insertInBatches(university.faculty, faculty);

const enrollments = [];
for (let studentIndex = 0; studentIndex < 30000; studentIndex++) {
  const sid = `S${String(studentIndex + 1).padStart(5, "0")}`;
  const studentCampus = campusFor(studentIndex, 30000);

  for (let courseIndex = 0; courseIndex < 8; courseIndex++) {
    const sequence = studentIndex * 8 + courseIndex;
    const isCrossCampusElective = sequence % 20 === 0;
    let courseCampus = studentCampus;

    if (isCrossCampusElective) {
      courseCampus = campusCodes[(campusCodes.indexOf(studentCampus) + 1) % campusCodes.length];
    }

    const campusCourses = coursesByCampus[courseCampus];
    const courseId = campusCourses[(studentIndex * 8 + courseIndex) % campusCourses.length];
    const semester = semesters[Math.floor(courseIndex / 4)];

    enrollments.push({
      _id: `${sid}:${courseId}:${semester}`,
      SID: sid,
      CID: courseId,
      Semester: semester,
      Grade: grades[(studentIndex + courseIndex) % grades.length],
    });

    if (enrollments.length === batchSize) {
      insertInBatches(university.enrollments, enrollments);
      enrollments.length = 0;
    }
  }
}
if (enrollments.length > 0) {
  insertInBatches(university.enrollments, enrollments);
}

university.students.createIndex({ Campus: 1, CGPA: 1 });
university.students.createIndex({ Status: 1, Program: 1 });
university.enrollments.createIndex({ SID: 1, Semester: 1 });
university.enrollments.createIndex({ CID: 1 });
university.courses.createIndex({ CID: 1 }); // Q2's $lookup matches courses on CID
university.faculty.createIndex({ Campus: 1, Dept: 1 });

print("Seeded centralized university database:");
printjson({
  students: university.students.countDocuments(),
  courses: university.courses.countDocuments(),
  enrollments: university.enrollments.countDocuments(),
  faculty: university.faculty.countDocuments(),
});

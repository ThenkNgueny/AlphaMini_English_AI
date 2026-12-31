const fs = require("fs"), assert = require("assert");
const renderer = require("../src/web/static/js/qa-markdown.js");
let count=0;
for (const f of ["coursework_index_v1","curriculum_sections_v1"]) {
  const r=JSON.parse(fs.readFileSync("data/reports/qa/"+f+".json","utf8"));
  for (const x of r.live || r.tests) {
    const h=renderer.render(x.answer);
    assert(h.includes('qa-coursework') && h.includes('<h2>'),x.question);
    count++;
  }
}
assert(!renderer.render("<script>alert(1)</script>").includes("<script>"));
assert(!renderer.render("**book**").includes("qa-coursework"));
console.log("HTML render PASS",count,"+ escaping and scope");

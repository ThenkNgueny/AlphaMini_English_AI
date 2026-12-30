const vm = require("node:vm");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const js = fs.readFileSync("src/web/static/js/chat.js","utf8");
const get = (a,b)=>js.slice(js.indexOf(a),js.indexOf(b));
const settings = get("  const unitKey =", "  const kbToggle");
const sync = get("  function applyConversationalScope", "  function analysisModeForTurn");
const ctx = vm.createContext({
  gradeSelect:{value:""}, unitTag:{textContent:"",hidden:true}, input:{},
  localStorage:new Map()
});
ctx.localStorage.setItem=ctx.localStorage.set.bind(ctx.localStorage);
ctx.localStorage.getItem=ctx.localStorage.get.bind(ctx.localStorage);
ctx.localStorage.removeItem=ctx.localStorage.delete.bind(ctx.localStorage);
vm.runInContext('let gradeScope=""; const GRADE_KEY="grade";\n'+settings+sync+
  '\nthis.apply=applyConversationalScope;this.unitFor=unitFor;',ctx);
const sid="session-one";
ctx.apply({route:"learning_scope_selected",coverage:{scope_applied:true},grade_scope:2,unit_scope:null},sid);
assert.equal(ctx.gradeSelect.value,"2");
assert.equal(ctx.unitTag.hidden,true);
ctx.apply({route:"learning_scope_selected",coverage:{scope_applied:true},grade_scope:2,unit_scope:1},sid);
assert.equal(ctx.unitFor(sid,2),1);
assert.equal(ctx.unitFor("other-session",2),null);
assert.equal(ctx.unitFor(sid,3),null);
assert.equal(ctx.unitTag.textContent,"Đang khóa Unit 1");
ctx.apply({route:"learning_scope_prompt",coverage:{scope_applied:false},grade_scope:2,unit_scope:99},sid);
assert.equal(ctx.unitFor(sid,2),1);
ctx.apply({route:"learning_scope_selected",coverage:{scope_applied:true},grade_scope:4,unit_scope:null},sid);
assert.equal(ctx.gradeSelect.value,"4");
assert.equal(ctx.unitFor(sid,2),null);
assert.match(js,/unit_scope:\s*unitForTurn/u);
assert.match(js,/applyConversationalScope\(data, sid\)/u);
console.log("CHAT_CONVERSATIONAL_SCOPE_UI_PASS");

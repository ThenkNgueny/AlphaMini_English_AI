"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const code = fs.readFileSync(path.join(__dirname,"../src/web/static/js/robot-chat.js"),"utf8");
const start = code.indexOf("function submitRobotQuestion(");
assert.ok(start >= 0);
const submit = code.slice(start,code.indexOf("\nasync function init()",start));
const fields = new Map();
const field = id => {
  if (!fields.has(id)) fields.set(id, {value:"", checked:false, querySelector:()=>null, querySelectorAll:()=>[], append(){}, scrollTo(){}});
  return fields.get(id);
};
let finish, failure, sent, shouldFail = true;
const box = {
  $:field, busy:false, listening:false, studyExpired:false, progressState:null, textPending:false, rid:"web", serverOffset:0, window:{},
  turnFeedback:{start(){return {async ready(){},close(){}}}},robotTurnStatus(){},
  fitQuestion(){}, updateButtons(){}, statusText(){}, showSpeechPreview(){},
  make:()=>({append(){},classList:{add(){}}}), document:{createTextNode:s=>s},
  typingBubble(){return {remove(){}}}, requestAnimationFrame(){}, updateProgress(){},
  api:async (_url, data)=>{sent=data; if(shouldFail)throw Error("offline"); return {tts_status:"display_only"};},
  operation: fn => {finish=fn().catch(e=>{failure=e.message;});},
};
vm.runInNewContext(submit, box);
(async ()=>{
  const q = "  Unit 2 lớp 4 học gì?  ";
  field("question").value=q;
  field("compose").onsubmit({preventDefault(){}});
  await finish;
  assert.equal(sent.question,q);
  assert.equal(failure,"offline");
  assert.equal(field("question").value,q,"A failed request restores the exact text");
  shouldFail=false;failure=undefined;
  field("compose").onsubmit({preventDefault(){}});
  await finish;
  assert.equal(failure,undefined);
  assert.equal(field("question").value,"","Successful replies are not resubmitted as drafts");
  console.log("ROBOT_CROSS_GRADE_SEND_DRAFT_RESTORE_PASS");
})().catch(e=>{console.error(e);process.exitCode=1;});

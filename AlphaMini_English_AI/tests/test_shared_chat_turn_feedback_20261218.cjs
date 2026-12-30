"use strict";
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const code=fs.readFileSync("src/web/static/js/chat-turn-feedback.js","utf8");
let ms=0, id=0;
const jobs=new Map();
function step(to){ms=to;for(const [i,job] of jobs)if(job.at<=ms){jobs.delete(i);job.fn()}}
const make=()=>({
  kids:[],dataset:{},isConnected:true,
  append(child){this.kids.push(child)},setAttribute(){},
  addEventListener(_when,action){this.click=action},remove(){this.isConnected=false},
});
const box={window:{},document:{createElement:make},performance:{now:()=>ms},
  setTimeout(fn, delay){jobs.set(++id,{fn,at:ms+delay});return id},
  clearTimeout(i){jobs.delete(i)}};
vm.runInNewContext(code,box);
const feedback=box.window.AlphaMiniChatTurn;
(async()=>{
  const status=make();
  let turn=feedback.start(status);
  assert.equal(status.dataset.state,"pending");
  assert.match(status.textContent,/Đã gửi/);
  let revealed=false;
  const opening=turn.ready().then(()=>{revealed=true});
  step(749);
  await Promise.resolve();
  assert.equal(revealed,false);
  step(750);
  await opening;
  assert.equal(revealed,true);
  turn=feedback.start(status);
  step(4750);
  assert.match(status.textContent,/Chưa cần gửi lại/);
  await turn.ready();
  assert.equal(jobs.size,0,"Slow response needs no extra delay");
  turn.close();
  turn=feedback.start(status);
  turn.close();
  feedback.status(status,"Không kết nối","error");
  step(9000);
  assert.equal(status.textContent,"Không kết nối");
  const parent=make();
  let chosen="",kept=0,active=true;
  const handlers={choose:q=>{chosen=q},keep:n=>{kept=n},isActive:()=>active};
  feedback.scopeChoices(parent,{current_grade:3,requested_grade:99},handlers);
  assert.equal(parent.kids.length,0);
  feedback.scopeChoices(parent,{current_grade:3,requested_grade:4},handlers);
  let group=parent.kids[0];
  active=false;group.kids[0].click();assert.equal(chosen,"");
  active=true;group.kids[1].click();assert.equal(kept,3);
  group.kids[0].click();assert.equal(chosen,"","Dismissed group cannot send");
  feedback.scopeChoices(parent,{current_grade:3,requested_grade:4},handlers);
  group=parent.kids[1];group.kids[0].click();assert.equal(chosen,"Chuyển sang lớp 4");
  console.log("CHAT_SHARED_STATUS_FAST_SLOW_ERROR_AND_GRADE_CHOICES_PASS");
})().catch(error=>{console.error(error);process.exitCode=1});

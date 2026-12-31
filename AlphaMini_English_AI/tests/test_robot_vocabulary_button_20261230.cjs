"use strict";
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../src/web/static/js/robot-chat.js"),"utf8");
const start=source.indexOf("function vocabularyReplayButton("), end=source.indexOf("function robotAnswerContent(",start);
const calls=[],plays=[];
let pending;
const session="scope-current";
const context={busy:false,listening:false,studyExpired:false,selectedConnected:true,rid:"web",sid:session,
 make(tag,text,cls){return {tag,text,cls,dataset:{},setAttribute(k,v){this[k]=v},addEventListener(k,fn){this[k]=fn}}},
 operation(fn){pending=fn()},
 api:async (url,body)=>{calls.push([url,body]);return {session_id:session,word:body.word,spoken_text:body.word,spoken_telemetry:{speech_segments:[{text:body.word,language:"en"}]},delivery:"browser_simulation_only",tts_status:"sdk_ack_confirmed"}},
 window:{AlphaMiniRobotSimulator:{show(...x){plays.push(x)},play(){plays.push("play")}}},
 statusText(){}};
vm.runInNewContext(source.slice(start,end)+"\nthis.button=vocabularyReplayButton",context);
(async()=>{
 const m={id:11,vocabulary_replay_words:["herd","paddy field","well-trained"]};
 assert.equal(context.button(m,"Present Simple"),null);
 const b=context.button(m,"paddy field (danh từ)");
 assert.equal(b.dataset.vocabularyWord,"paddy field");assert.equal(b["aria-label"],"Phát âm: paddy field");
 b.click();await pending;
 assert.equal(calls[0][0],"/api/robot/education/preview-word");
 assert.deepEqual(JSON.parse(JSON.stringify(calls[0][1])),{robot_id:"web",session_id:session,message_id:11,word:"paddy field"});
 assert.equal(plays[0][0],"paddy field");assert.equal(plays[0][1],"en");assert.equal(plays[1],"play");
 context.rid="robot-test";
 const physical=context.button(m,"well-trained (tính từ)");
 physical.click();await pending;
 assert.equal(calls[1][0],"/api/robot/education/speak-word");assert.equal(calls[1][1].word,"well-trained");
 context.listening=true;
 const disabled=context.button(m,"herd (động từ)");assert.equal(disabled.disabled,true);disabled.click();
 assert.equal(calls.length,2);
 console.log("PER-WORD UI CLICK, EXACT TEXT, DEVICE GUARD PASS");
})().catch(e=>{console.error(e);process.exitCode=1;});

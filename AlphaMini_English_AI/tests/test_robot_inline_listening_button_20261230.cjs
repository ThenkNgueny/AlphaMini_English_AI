"use strict";
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const source=fs.readFileSync("src/web/static/js/robot-chat.js","utf8");
const start=source.indexOf("function listeningReplayButton("),end=source.indexOf("function attachInlineListening(",start);
const calls=[],play=[];let pending;
const ctx={rid:"web",sid:"s1",busy:false,listening:false,studyExpired:false,selectedConnected:true,
 make(tag,text,cls){return {tag,text,cls,dataset:{},setAttribute(k,v){this[k]=v},addEventListener(k,fn){this[k]=fn}}},
 operation(fn){pending=fn()},
 api:async(url,body)=>{calls.push([url,body]);return {session_id:"s1",track_id:body.track_id,spoken_text:"B, B, Book",delivery:"browser_simulation_only",tts_status:"sdk_ack_confirmed",spoken_telemetry:{language:"en"}}},
 window:{AlphaMiniRobotSimulator:{show(...x){play.push(x)},play(){play.push("play")}}},
 statusText(){}};
vm.runInNewContext(source.slice(start,end)+"\nthis.btn=listeningReplayButton;",ctx);
(async()=>{
 const t={track_id:"gs01-unit1-track3-56736d08",track_number:3,page:7};
 const b=ctx.btn({id:17},t);
 assert.equal(b["aria-label"],"Nghe Track 3");
 b.click();await pending;
 assert.equal(calls[0][0],"/api/robot/education/preview-track");
 assert.deepEqual(JSON.parse(JSON.stringify(calls[0][1])),{robot_id:"web",session_id:"s1",message_id:17,track_id:t.track_id});
 assert.equal(play[0][0],"B, B, Book");assert.equal(play[0][4].track_id,t.track_id);assert.equal(play[1],"play");
 ctx.rid="robot";ctx.btn({id:17},t).click();await pending;
 assert.equal(calls[1][0],"/api/robot/education/speak-track");
 ctx.listening=true;const disabled=ctx.btn({id:17},t);assert(disabled.disabled);disabled.click();assert.equal(calls.length,2);
 const render=source.slice(source.indexOf("function render(rows,pending"),source.indexOf("function updateProgress("));
 assert(render.includes('content.querySelector(".rb-vocab-play,.rb-track-play")'));
 assert(render.includes("messageHead.append(button)"));
 assert(!render.includes("div.append(actions)"));
 console.log("TRACK CLICK AND NO FOOTER REPLAY PASS");
})().catch(e=>{console.error(e);process.exitCode=1});

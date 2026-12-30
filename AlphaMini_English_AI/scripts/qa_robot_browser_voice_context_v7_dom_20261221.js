"use strict";
const vm=require("node:vm"), fs=require("node:fs"), assert=require("node:assert/strict");
const nodes=new Map(); let activeProcessor=null;
function element(id) {
  if (!nodes.has(id)) {
    const handlers={};
    nodes.set(id,{id,hidden:true,value:"",textContent:"",classList:{add(){},remove(){}},
      addEventListener(event,fn){handlers[event]=fn;},setAttribute(){},focus(){},
      fire(event){handlers[event]?.({});},dispatchEvent(event){handlers[event.type]?.(event);}});
  }
  return nodes.get(id);
}
class Audio {
  sampleRate=32000;destination={};
  createMediaStreamSource(){return {connect(){}};}
  createScriptProcessor(){activeProcessor={connect(){},disconnect(){}};return activeProcessor;}
  createGain(){return {gain:{},connect(){}};}
  close(){return Promise.resolve();}
}
const window={AudioContext:Audio,addEventListener(){}};
const payloads=[],requests=[];
const sandbox={window,AbortController,Event,Float32Array,DataView,ArrayBuffer,
  navigator:{mediaDevices:{getUserMedia:async()=>({getTracks:()=>[{stop(){}}]})}},
  document:{getElementById:element,querySelectorAll:()=>[],addEventListener(){}},
  fetch:async url=>{ requests.push(url);const event=payloads.shift(); assert.ok(event); return {ok:true,json:async()=>event}; },
  setTimeout,clearTimeout,console};
vm.runInNewContext(fs.readFileSync("src/web/static/js/robot-chat-voice-ui.js","utf8"),sandbox);
const pause=()=>new Promise(r=>setImmediate(r));
async function say(button, reply, during) {
  payloads.push(reply);
  // Legacy one-shot preview is now internal; the visible mic button starts
  // the new persistent hands-free conversation and is covered separately.
  if(button==="browserMic")window.AlphaMiniRobotVoiceUI.start();else element(button).fire("click");
  await pause();
  assert.ok(activeProcessor.onaudioprocess);
  activeProcessor.onaudioprocess({inputBuffer:{getChannelData:()=>new Float32Array(6400).fill(.08)}});
  if(during) during();
  element("browserVoiceUse").fire("click");await pause();await pause();
}
(async()=>{
  const ui=window.AlphaMiniRobotVoiceUI,field=element("question");
  const exact={ok:true,text:"Từ đó đọc thế nào ạ?",language:"vi",review_required:true,voice_reference:{
    state:"verified",word:"bike",grade:1,unit:1,volume:1,facet:"pronunciation",
    suggested_text:"Từ bike đọc thế nào trong Unit 1 lớp 1 tập 1?"
  }};
  await say("browserMic",exact);
  assert.equal(field.value,exact.voice_reference.suggested_text);
  assert.match(element("chatError").textContent,/bike.*lớp 1.*Unit 1/u);
  ui.cancelDraftReview();
  assert.equal(field.value,exact.text);
  field.value="";field.dispatchEvent(new Event("input"));
  await say("browserMic",exact);
  field.value="Câu hỏi viết lại của mình";
  field.dispatchEvent(new Event("input"));
  ui.cancelDraftReview();
  assert.equal(field.value,"Câu hỏi viết lại của mình");
  field.value="";field.dispatchEvent(new Event("input"));
  await say("browserMic",{ok:true,text:"Từ ấy có nghĩa gì?",language:"vi",review_required:true,
                         voice_reference:{state:"needs_word",facet:"meaning"}});
  assert.equal(field.value,"Từ ấy có nghĩa gì?");
  assert.match(element("chatError").textContent,/chưa có từ vừa tra/iu);
  assert.equal(element("retryEnglishWord").hidden,false);
  field.value="";field.dispatchEvent(new Event("input"));
  const blurred={...exact,text:"Tụi ấy có nghĩa gì?",voice_reference:{...exact.voice_reference,state:"confirm"}};
  await say("browserMic",blurred);
  assert.equal(field.value,blurred.text);
  assert.equal(element("confirmVoiceReference").hidden,false);
  element("confirmVoiceReference").fire("click");
  assert.equal(field.value,blurred.voice_reference.suggested_text);
  assert.equal(element("confirmVoiceReference").hidden,true);
  ui.cancelDraftReview();
  assert.equal(field.value,blurred.text);
  assert.equal(requests.length,4);
  assert.ok(requests.every(url=>url.startsWith("/api/robot/education/browser-transcript")));
  console.log("PASS: explicit voice-reference preview, no auto-send, context change unwraps generated draft, typed edits preserved");
})().catch(e=>{console.error(e);process.exitCode=1;});

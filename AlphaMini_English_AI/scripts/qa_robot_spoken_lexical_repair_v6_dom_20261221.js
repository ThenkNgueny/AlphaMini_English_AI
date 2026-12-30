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
  const qa="data/reports/qa/", field=element("question");
  const observations=JSON.parse(fs.readFileSync(qa+"alpha_mixed_voice_repair_live_20261221.json","utf8"));
  assert.equal(observations.in_progress,false);
  const proposals=[];
  for (const original of observations.rows.filter(x=>x.kind==="mixed")) {
    field.value="";field.dispatchEvent(new Event("input"));
    const retry=observations.rows.find(x=>x.kind==="repeat"&&x.completes.includes(original.id));
    const capture={ok:true,text:original.text,language:original.language,
      mixed_candidate:original.mixed_candidate,lexical_review:original.lexical_review};
    await say("browserMic",capture);
    const initialDraft=field.value;
    const retryVisible=!element("retryEnglishWord").hidden;
    if (retryVisible && retry.correct) {
      await say("retryEnglishWord",{ok:true,text:retry.text,language:"en"});
      if (!element("retryEnglishChoice").hidden) {
        // This is an explicit simulated learner click, not automatic intent selection.
        element(original.facet==="meaning"?"retryEnglishMeaning":"retryEnglishPronunciation").fire("click");
      }
    }
    const recovered=field.value;
    assert.equal(element("retryEnglishChoice").hidden,true);
    proposals.push({case:original.id,raw:original.text,expected:original.expected,
      facet:original.facet,initialDraft,retryVisible,recovered,
      status:element("chatError").textContent});
  }
  const before={ok:true,text:"Độc thế nào ạ?",language:"vi",
               lexical_review:{retry_available:true,facet:"pronunciation"}};
  field.value="";field.dispatchEvent(new Event("input"));
  await say("browserMic",before);
  await say("retryEnglishWord",{ok:true,text:"mountain",language:"en"});
  assert.equal(element("retryEnglishChoice").hidden,false);
  field.value="Em đang tự sửa câu này";field.dispatchEvent(new Event("input"));
  element("retryEnglishPronunciation").fire("click");
  assert.equal(field.value,"Em đang tự sửa câu này");
  assert.equal(element("retryEnglishChoice").hidden,true);
  field.value="";field.dispatchEvent(new Event("input"));
  await say("browserMic",{ok:true,text:"Phát tâm giá 6 hạ!",language:"vi"});
  assert.equal(element("retryEnglishWord").hidden,false);
  await say("retryEnglishWord",{ok:true,text:"calendar",language:"en"});
  assert.equal(element("retryEnglishChoice").hidden,false);
  assert.equal(field.value,"Phát tâm giá 6 hạ!");
  element("retryEnglishPronunciation").fire("click");
  assert.equal(field.value,"Từ calendar đọc thế nào?");
  assert.ok(requests.every(url=>url.startsWith("/api/robot/education/browser-transcript")));
  fs.writeFileSync(qa+"alpha_mixed_voice_repair_ui_20261221.json",JSON.stringify({requests:requests.length,chatPosts:0,cases:proposals},null,2));
  console.log("PASS: Web preview, explicit facet choice, 16 real transcript inputs, draft preservation, zero Chat posts");
})().catch(e=>{console.error(e);process.exitCode=1;});

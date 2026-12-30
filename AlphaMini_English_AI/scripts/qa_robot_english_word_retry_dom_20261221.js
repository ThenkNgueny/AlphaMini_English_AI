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
  const {substituteEnglishTarget}=window.AlphaMiniRobotVoiceUI;
  assert.equal(substituteEnglishTarget("Cho em hỏi từ gà đừng nghĩa là gì vậy ạ?","garden"),
               "Cho em hỏi từ garden nghĩa là gì vậy ạ?");
  assert.equal(substituteEnglishTarget("Từ có nghĩa là gì?","pencil"),"Từ pencil có nghĩa là gì?");
  assert.equal(substituteEnglishTarget("tư cái chén có nghĩa là gì?","kitchen"),"từ kitchen có nghĩa là gì?");
  assert.equal(substituteEnglishTarget("Gom âm thanh không có khung câu.","garden"),null);
  assert.equal(substituteEnglishTarget("Từ gà đừng là gì? Từ cái chén là gì?","garden"),null);
  assert.equal(substituteEnglishTarget("Từ gà đừng là gì?","<garden>"),null);
  const review={ok:true,text:"Cho em hỏi từ gà đừng nghĩa là gì vậy ạ?",language:"vi",mixed_candidate:"lexical_slot_needs_review"};
  await say("browserMic",review);
  assert.equal(element("retryEnglishWord").hidden,false);
  assert.match(element("question").value,/gà đừng/);
  await say("retryEnglishWord",{ok:true,text:"garden",language:"en"});
  assert.match(element("question").value,/garden/);
  assert.equal(element("retryEnglishWord").hidden,true);
  assert.match(element("chatError").textContent,/chưa có gì được gửi/);
  element("question").value="";
  await say("browserMic",review);
  await say("retryEnglishWord",{ok:true,text:"garden",language:"en"},()=>{
    element("question").value="Bản đang viết tay";
    element("question").dispatchEvent(new Event("input"));
  });
  assert.equal(element("question").value,"Bản đang viết tay");
  assert.equal(requests.length,4);
  assert.ok(requests.every(url=>url.startsWith("/api/robot/education/browser-transcript")));
  assert.equal(requests[1],"/api/robot/education/browser-transcript?mode=english-word");
  const qa="data/reports/qa/";
  const first=JSON.parse(fs.readFileSync(qa+"alpha_mixed_voice_holdout_v5_20261221.json","utf8")).rows;
  const second=JSON.parse(fs.readFileSync(qa+"alpha_mixed_english_word_retry_http_20261221.json","utf8"));
  const pairs=[];
  for(const initial of first.filter(x=>x.mixed)){
    for (const reasked of second.responses.filter(x=>x.expected===initial.fixture)) {
      assert.ok(reasked.correct);
      element("question").value="";
      await say("browserMic",initial);
      assert.equal(element("retryEnglishWord").hidden,false);
      await say("retryEnglishWord",{ok:true,text:reasked.text,language:reasked.language});
      const corrected=element("question").value;
      assert.match(corrected,new RegExp(reasked.expected+" (?:có )?nghĩa là gì","iu"));
      assert.equal(element("retryEnglishWord").hidden,true);
      assert.match(element("chatError").textContent,/chưa có gì được gửi/);
      pairs.push({word:reasked.expected,voice:reasked.voice,first:initial.text,after:corrected,submissions:0});
    }
  }
  assert.equal(pairs.length,8);
  assert.ok(requests.every(url=>url.startsWith("/api/robot/education/browser-transcript")));
  fs.writeFileSync(qa+"alpha_mixed_english_word_retry_ui_integration_20261221.json",JSON.stringify({passed:pairs.length,cases:pairs},null,2));
  console.log("PASS: 8/8 existing holdout recovery combinations, draft preservation, preview only");
})().catch(e=>{console.error(e);process.exitCode=1;});

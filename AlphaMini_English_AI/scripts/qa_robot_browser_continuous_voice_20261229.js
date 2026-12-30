"use strict";
/* Deterministic browser AudioContext/ASR mock. NOT a physical mic test. */
const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
const nodes=new Map();let processor=null,captures=0;
function node(id){
 if(!nodes.has(id)){
  const handlers={};
  nodes.set(id,{id,hidden:true,value:"",textContent:"",classList:{add(){},remove(){},toggle(){}},
   setAttribute(){},focus(){},dispatchEvent(e){handlers[e.type]?.(e)},
   addEventListener(t,fn){handlers[t]=fn},fire(t){handlers[t]?.({})}});
 }
 return nodes.get(id);
}
class Audio {
 sampleRate=32000;destination={};
 createMediaStreamSource(){return {connect(){}}}
 createScriptProcessor(){processor={connect(){},disconnect(){},onaudioprocess:null};captures++;return processor}
 createGain(){return {gain:{},connect(){}}}
 close(){return Promise.resolve()}
}
const raw=[
 "Hello Mini",
 "Chào AlphaMini, em muốn luyện nói tiếng Anh.",
 "I like English.",
 "Cho em meaning của bicycle là gì?",
 "What is your name?",
 "Em muốn hỏi về favourite subject.",
 "I enjoy reading books.",
 "Từ science nghĩa là gì?",
 "Can we practise speaking?",
 "Mẫu câu Why do you like it là gì?",
 "I like my school.",
 "Hãy giải thích từ timetable.",
 "Please speak slowly.",
 "What do you think về bài học này?",
 "I am a student.",
 "Bạn có thể giúp em with English?",
 "My favourite subject is maths.",
 "Em muốn learn more vocabulary.",
 "How do I pronounce this word?",
 "Cho em biết What time is it?",
 "Thank you, AlphaMini."
];
const received=[],urls=[],responses=raw.map(text=>({ok:true,text,automatic_send_safe:true,language:"auto"}));
const normalSetTimeout=setTimeout;
const sandbox={console,Event,Float32Array,DataView,ArrayBuffer,AbortController,clearTimeout,
 setTimeout:(fn,ms)=>normalSetTimeout(fn,ms>=1000?ms:1),
 document:{getElementById:node,querySelectorAll:()=>[],addEventListener(){}},
 navigator:{mediaDevices:{getUserMedia:async()=>({getTracks:()=>[{stop(){}}]})}},
 fetch:async url=>{urls.push(url);let x=responses.shift();assert.ok(x,"Too many ASR calls");return {ok:true,json:async()=>x}},
 window:{AudioContext:Audio,addEventListener(){},AlphaMiniRobotSimulator:{isSpeaking:()=>false,stop(){}}},
};
sandbox.window.AlphaMiniRobotVoiceSubmit=async text=>{received.push(text)};
vm.runInNewContext(fs.readFileSync("src/web/static/js/robot-chat-voice-ui.js","utf8"),sandbox);
const ui=sandbox.window.AlphaMiniRobotVoiceUI;
const sleep=ms=>new Promise(resolve=>normalSetTimeout(resolve,ms));
async function until(f,timeoutMs=3000){let started=Date.now();while(!f()){if(Date.now()-started>timeoutMs)throw Error("Timed out");await sleep(4)}}
async function say(text,i){
 await until(()=>processor&&typeof processor.onaudioprocess==="function");
 const current=processor;
 function frame(level){assert.equal(current,processor);current.onaudioprocess({inputBuffer:{getChannelData:()=>new Float32Array(6400).fill(level)}})}
 frame(.08);
 for(let k=0;k<10&&current.onaudioprocess;k++)frame(0);
 if(i<raw.length-1){let old=captures;await until(()=>captures>old,5000)}
}
(async()=>{
 node("browserMic").fire("click");
 assert.ok(ui.isSessionActive(),"Session must start after mic permission");
 await until(()=>captures>0);
 for(let i=0;i<raw.length;i++){
  await say(raw[i],i);
  assert.equal(ui.isSessionActive(),true,"Voice session expired on turn "+i);
  if(i===0)assert.deepEqual(received,[],"Wake must not be saved as a question");
  else {await until(()=>received.length===i,3500);assert.equal(received.length,i,"Missed voice turn "+i)}
 }
 assert.equal(received.length,20);
 assert.deepEqual(received,raw.slice(1),"Raw Vietnamese-English text must be preserved");
 assert.ok(urls.every(x=>x==="/api/robot/education/browser-transcript?mode=conversation"));
 responses.push({ok:true,text:"Cho em meaning của bike là gì?",automatic_send_safe:false,language:"auto"});
 await until(()=>processor&&typeof processor.onaudioprocess==="function");
 await say("Cho em meaning của bike là gì?",raw.length-1);
 await until(()=>ui.draft()==="Cho em meaning của bike là gì?");
 assert.equal(received.length,20,"Uncertain bilingual transcript must not be auto-sent");
 assert.equal(node("question").value,"Cho em meaning của bike là gì?");
 assert.equal(ui.isSessionActive(),true);
 node("question").value="";  // confirmed in the real UI
 ui.resumeAfterSubmit();
 await until(()=>processor&&typeof processor.onaudioprocess==="function");
 node("browserVoiceStop").fire("click");
 assert.equal(ui.isSessionActive(),false,"Explicit Stop must end the session");
 await sleep(20);
 assert.equal(received.length,20);
 console.log("PASS 20/20 simulated browser voice turns; one Hello Mini; chat submit; Stop; no premature session expiration");
})().catch(err=>{console.error(err);process.exitCode=1;ui.stop()});

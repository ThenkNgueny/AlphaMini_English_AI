/* Learner shell smoke: actual Chrome DOM, mock device and auth responses. */
"use strict";
const {spawn}=require("node:child_process"),fs=require("node:fs"),
  os=require("node:os"),path=require("node:path"),assert=require("node:assert/strict");

const wait=(ms)=>new Promise(resolve=>setTimeout(resolve,ms));
async function poll(test){
 for(let i=0;i<140;i++){try{const out=await test();if(out)return out}catch(_){}await wait(100)}
 throw Error("Timed out waiting for a learner DOM condition");
}
function fakeService(){
 const requests=window.studyRequests=[];
 let authenticated=false, failNext=false, scope={grade_scope:5,unit_scope:null,all_grades:false,library_source:null};
 window.failNextStudyRequest=()=>{failNext=true;};
 window.fetch=async (url,opts)=>{
  const p=String(url).split("?")[0];
  const body=opts?.body?JSON.parse(opts.body):null;
  requests.push({p,body});
  if(failNext&&p==="/api/robot/education/reset"){
   failNext=false;
   return new Response(JSON.stringify({detail:"debug RAG trace at 127.0.0.1:3030"}),{status:502});
  }
  let out;
  if(p.endsWith("/study/session"))out={required:false,authenticated};
  else if(p.endsWith("/study/login")){authenticated=true;out={ok:true};}
  else if(p.endsWith("/study/logout")){sessionStorage.setItem("studyLogoutCalled","yes");out={ok:true};}
  else if(p.endsWith("/robots"))out={robots:[{robot_id:"R-1",name:"Alpha Mini",connected:false,address:"192.168.1.4"}]};
  else if(p.endsWith("/library"))out=[{source_sha256:"c".repeat(64),filename:"D:\\sources\\Sách mẫu.pdf"},{source_sha256:"a".repeat(64)}];
  else if(p.endsWith("/units"))out={units:[{unit:1,title:"All about me!",volume:1}]};
  else if(p.endsWith("/state"))out={session_id:"test-study",scope,server_time:Date.now()/1000,
   assistant:{phase:"idle",asr_diagnostics:{source_verified:true,audio_source:"robot_mic_pcm",language:"vi",source_robot_ip:"192.168.1.4"},ui_state:{label:"debug SDK",hint:"debug Whisper",severity:"ready"}}};
  else if(p.endsWith("/history"))out={session_id:"test-study",messages:[{id:1,role:"assistant",content:"**board**\n- They’re beside the board. (tập 1, Unit 8, PDF trang 59)",speech_available:true}]};
  else if(p.endsWith("/configure")){scope={...scope,...body};out={session_id:"test-study",scope};}
  else if(p.endsWith("/preview-message"))out={session_id:"test-study",delivery:"browser_simulation_only",spoken_text:"board",tts_status:"preview_only"};
  else out={session_id:"test-study",scope};
  return new Response(JSON.stringify(out),{status:200});
 };
}

async function run(){
 const chromium=process.env.CHROME_PATH||"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),"alphamini-study-ui-"));
 const child=spawn(chromium,["--headless=new","--disable-gpu","--disable-background-networking","--no-first-run",
                          "--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],{windowsHide:true,stdio:"ignore"});
 let sock;
 try{
  const port=await poll(()=>fs.readFileSync(path.join(profile,"DevToolsActivePort"),"utf8").split(/\r?\n/)[0]);
  const pages=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
  sock=new WebSocket(pages.find(x=>x.type==="page").webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{sock.addEventListener("open",resolve,{once:true});sock.addEventListener("error",reject,{once:true})});
  let n=0;const pending=new Map(), browserErrors=[];
  sock.addEventListener("message",(msg)=>{
   const data=JSON.parse(msg.data);
   if(data.method==="Runtime.exceptionThrown")browserErrors.push(data.params.exceptionDetails.text);
   if(!data.id||!pending.has(data.id))return;
   const [ok,no]=pending.get(data.id);pending.delete(data.id);
   data.error?no(Error(JSON.stringify(data.error))):ok(data.result);
  });
  function call(method,params={}){return new Promise((resolve,reject)=>{const id=++n;pending.set(id,[resolve,reject]);sock.send(JSON.stringify({id,method,params}))})}
  async function evaluate(expression){const x=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});if(x.exceptionDetails)throw Error(JSON.stringify(x.exceptionDetails));return x.result.value}
  await call("Runtime.enable");await call("Page.enable");
  const live=process.argv.includes("--live");
  await call("Page.addScriptToEvaluateOnNewDocument",{source:live
    ? "if(location.pathname==='/robot/chat')sessionStorage.setItem('alphamini.robot.selected','web');"
    : "("+fakeService.toString()+")()"});
  await call("Page.navigate",{url:"http://127.0.0.1:8000/robot/chat"});
  if(live){
   // Read-only with respect to the shared simulator; user chat is untouched.
   await poll(()=>evaluate("!document.querySelector('#app')?.classList.contains('hidden')&&document.querySelector('#robot')?.value==='web'"));
   const result=await evaluate(`(async () => {
    const auth=await (await fetch("/api/robot/study/session")).json();
    const health=await fetch("/api/robot/health");
    const raw=await fetch("/api/chat");
    const dom={dangerousLinks:[...document.querySelectorAll("a[href]")].map(a=>a.getAttribute("href")),
        hasAdminSettings:!!document.querySelector("#kb,#rag,#llm,#adminNav"),hasVoice:!!document.querySelector("#rbVoiceControls")};
    return {auth,health:health.status,raw:raw.status,dom}
   })()`);
   assert.equal(result.auth.authenticated,true);assert.equal(result.health,403);assert.equal(result.raw,403);
   assert.deepEqual(result.dom.dangerousLinks,[]);assert.equal(result.dom.hasAdminSettings,false);assert.equal(result.dom.hasVoice,true);
   console.log("PASS: live localhost browser enrolled learner session, selected virtual device, and denied robot health and technical Chat API.");
   await evaluate("document.querySelector('#exitRobotStudy').click()");
   await poll(()=>evaluate("location.pathname==='/'"));
   return;
  }
  await poll(()=>evaluate("document.querySelector('#messages')?.innerText.includes('PDF trang 59')"));
  const exposed=await evaluate(`(() => ({text:document.body.textContent,
    nav:!!document.querySelector("#workspaceNav,#adminNav,#fusekiStatus"),
    dangerousLinks:[...document.querySelectorAll("a[href]")].map(a=>a.getAttribute("href")),
    techSettings:!!document.querySelector("#kb,#rag,#llm,#advancedSettings .rb-options"),
    device:document.querySelector("#robot").innerText, label:document.querySelector('label[for="robot"]').innerText,
    voice:document.querySelector("#rbVoiceControls summary").innerText,
    review:document.querySelector("#reviewSpeech").checked,
    mint:studyRequests.some(x=>x.p.endsWith("/study/login")&&x.body?.pin===""),
    lib:[...document.querySelector("#source").options].map(x=>x.textContent)
  }))()`);
  assert.equal(exposed.nav,false);assert.equal(exposed.techSettings,false);
  assert.deepEqual(exposed.dangerousLinks,[]);
  assert(!/\b(?:FUSEKI|RAG|Whisper|SDK|TTS|SourceBlock|SPARQL)\b|192\.168\.1\.4/i.test(exposed.text));
  assert(!exposed.device.includes("192.168.1.4"));
  assert.equal(exposed.label,"Chọn robot");assert.match(exposed.voice,/Luyện nói/);assert(exposed.review&&exposed.mint);
  assert(exposed.lib.includes("Sách mẫu")&&exposed.lib.includes("Tài liệu 2"));
  await evaluate("document.querySelector('#apply').click()");
  const configure=await poll(()=>evaluate("studyRequests.find(x=>x.p.endsWith('/configure'))"));
  assert.deepEqual(Object.keys(configure.body).sort(),["all_grades","grade_scope","library_source","robot_id","unit_scope"]);
  await poll(()=>evaluate("!document.querySelector('#reset').disabled"));
  await evaluate("failNextStudyRequest();document.querySelector('#reset').click()");
  await poll(()=>evaluate("document.querySelector('#sideError').innerText.includes('thử lại')"));
  assert(!/127\.0\.0\.1|debug RAG/i.test(await evaluate("document.body.innerText")));
  const mobile=await call("Emulation.setDeviceMetricsOverride",{width:390,height:800,deviceScaleFactor:1,mobile:true});
  const layout=await evaluate("({width:document.body.scrollWidth, viewport:innerWidth, shown:!!document.querySelector('#robot').getBoundingClientRect().width})");
  assert(layout.width<=layout.viewport+1&&layout.shown,JSON.stringify(layout));
  await poll(()=>evaluate("!document.querySelector('#exitRobotStudy').disabled"));
  await evaluate("document.querySelector('#exitRobotStudy').click()");
  await poll(()=>evaluate("location.pathname==='/'&&sessionStorage.getItem('studyLogoutCalled')==='yes'"));
  assert.deepEqual(browserErrors,[]);
  console.log("PASS: Chrome learner UI, safe labels, grade/device controls, playback button, login, scope payload, safe error, 390px mobile and logout");
 } finally {
  if(sock)sock.close();
  child.kill();
  await wait(350);
  try{fs.rmSync(profile,{recursive:true,force:true,maxRetries:4})}catch(_){}
 }
}
run().catch(e=>{console.error(e);process.exitCode=1});

"use strict";
const assert=require("node:assert/strict"),fs=require("node:fs"),os=require("node:os"),path=require("node:path"),{spawn}=require("node:child_process");
const profile=fs.mkdtempSync(path.join(os.tmpdir(),"alp-session-ui-"));
const chrome=process.env.CHROME_PATH||"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const seed=JSON.parse(fs.readFileSync(".runtime/chat-session-history-smoke.json","utf8"));
const base="http://127.0.0.1:8000",key="alphamini.chat.session_id.AlphaminiEnglishAi.all";
const child=spawn(chrome,["--headless=new","--disable-gpu","--disable-background-networking","--no-first-run","--no-default-browser-check","--remote-debugging-port=0","--user-data-dir="+profile,"--window-size=1000,900","about:blank"],{windowsHide:true,stdio:"ignore"});
let ws,id=0,pending=new Map(),created=null;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function wait(fn,ms=15000,message="timeout"){const end=Date.now()+ms;let err;while(Date.now()<end){try{const val=await fn();if(val)return val}catch(e){err=e}await sleep(150)}throw Error(message+(err?": "+err.message:""))}
function send(method,params={}){return new Promise((resolve,reject)=>{const i=++id,t=setTimeout(()=>{pending.delete(i);reject(Error("CDP timeout "+method))},12000);pending.set(i,{resolve,reject,t});ws.send(JSON.stringify({id:i,method,params}))})}
async function ev(expression){const r=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value}
async function main(){
 const port=await wait(()=>{const p=path.join(profile,"DevToolsActivePort");return fs.existsSync(p)&&fs.readFileSync(p,"utf8").split(/\r?\n/)[0]},15000,"Chrome launch");
 const tabs=await(await fetch("http://127.0.0.1:"+port+"/json/list")).json();ws=new WebSocket(tabs.find(t=>t.type==="page").webSocketDebuggerUrl);
 await new Promise((r,j)=>{ws.addEventListener("open",r,{once:true});ws.addEventListener("error",j,{once:true})});ws.onmessage=e=>{const m=JSON.parse(e.data),p=pending.get(m.id);if(!p)return;pending.delete(m.id);clearTimeout(p.t);m.error?p.reject(Error(m.error.message)):p.resolve(m.result)};
 await send("Page.enable");await send("Runtime.enable");
 await send("Page.addScriptToEvaluateOnNewDocument",{source:`if(location.origin===${JSON.stringify(base)}&&!sessionStorage.getItem("alp_session_test")){localStorage.setItem(${JSON.stringify(key)},${JSON.stringify(seed.session_id)});sessionStorage.setItem("alp_session_test","1")}`});
 await send("Page.navigate",{url:base+"/chat"});
 await wait(()=>ev(`document.getElementById("chatHistory")?.textContent.includes(${JSON.stringify(seed.title)})`),20000,"saved session not restored");
 assert.equal(await ev('document.getElementById("qaGradeScope").value'),"4");
 assert.match(await ev('document.getElementById("qaLearningUnit").textContent'),/Unit 2/);
 console.log("INITIAL_RESTORE_WITH_SCOPE_PASS");
 await ev('document.getElementById("newSessionBtn").click()');
 created=await wait(async ()=>{const x=await ev(`localStorage.getItem(${JSON.stringify(key)})`);return x&&x!==seed.session_id&&x},12000,"new session not created");
 fs.writeFileSync(".runtime/chat-session-history-smoke-created.json",JSON.stringify({id:created}));
 assert.equal(await ev('document.getElementById("confirmNewChatDialog").open'),false);
 assert.equal(await ev(`document.getElementById("chatHistory").textContent.includes(${JSON.stringify(seed.title)})`),false);
 assert.equal((await(await fetch(base+"/api/chat/history?session_id="+encodeURIComponent(seed.session_id))).json()).messages.length,2);
 console.log("NEW_CHAT_DOES_NOT_ERASE_PASS");
 await ev('document.getElementById("historySessionsBtn").click()');
 await wait(()=>ev(`[...document.querySelectorAll("#historySessionsList button")].some(b=>b.textContent.includes(${JSON.stringify(seed.title)}))`),12000,"history not listed");
 await ev(`[...document.querySelectorAll("#historySessionsList button")].find(b=>b.textContent.includes(${JSON.stringify(seed.title)})).click()`);
 await wait(()=>ev(`!document.getElementById("historySessionsDialog").open&&document.getElementById("chatHistory").textContent.includes(${JSON.stringify(seed.title)})`),15000,"history click did not restore");
 assert.equal(await ev('document.getElementById("qaGradeScope").value'),"4");
 assert.match(await ev('document.getElementById("qaLearningUnit").textContent'),/Unit 2/);
 console.log("HISTORY_SWITCH_WITH_SCOPE_PASS");
 await send("Page.reload");
 await wait(()=>ev(`document.readyState==="complete"&&document.getElementById("chatHistory")?.textContent.includes(${JSON.stringify(seed.title)})`),20000,"reload lost history");
 assert.equal(await ev(`localStorage.getItem(${JSON.stringify(key)})`),seed.session_id);
 console.log("RELOAD_HISTORY_PASS");
 console.log("SESSION_HISTORY_BROWSER_PASS");
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{try{await send("Browser.close")}catch{}try{ws?.close()}catch{}try{child.kill()}catch{}await sleep(500);try{fs.rmSync(profile,{recursive:true,force:true})}catch{}});

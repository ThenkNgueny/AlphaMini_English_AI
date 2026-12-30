'use strict';
// Real Web, separate Chrome profile; no hardware or data APIs reach the server.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),{spawn}=require('node:child_process');
const base='http://127.0.0.1:8000';
const calls=[];let physicalConnected=true,running=false,phase='idle',direct=true,failStart=false,scopeLocked=true;
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'alphamini-compact-mic-'));
const chrome=process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const proc=spawn(chrome,['--headless=new','--disable-gpu','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream','--no-first-run','--no-default-browser-check','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:'ignore',windowsHide:true});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));let ws,seq=0;const pending=new Map(),checks=[];
const ok=(v,d)=>{assert.ok(v,d);checks.push(d);console.log('PASS',d)};
(async()=>{try{
 const f=path.join(profile,'DevToolsActivePort');for(let i=0;i<100&&!fs.existsSync(f);i++)await sleep(100);const port=fs.readFileSync(f,'utf8').split(/\r?\n/)[0];const tab=(await (await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(t=>t.type==='page');
 ws=new WebSocket(tab.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject});
 function send(method,params={}){const id=++seq;return new Promise((resolve,reject)=>{pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}))})}
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result)}return}if(m.method==='Fetch.requestPaused'){const q=m.params,u=new URL(q.request.url),method=q.request.method;let payload={};try{payload=JSON.parse(q.request.postData||'{}')}catch{};calls.push({path:u.pathname,method,payload});let body={ok:true},status=200;if(u.pathname.endsWith('/auth/session'))body={required:false,authenticated:true};else if(u.pathname.endsWith('/robots'))body={robots:[{robot_id:'mock-real',name:'Alpha Mini mock',connected:physicalConnected}]};else if(u.pathname.endsWith('/sdk/prepare'))body={ok:true,worker_ready:true,connected:false};else if(u.pathname.endsWith('/education/library'))body=[];else if(u.pathname.endsWith('/education/state'))body={session_id:'mic-test-'+(u.searchParams.get('robot_id')||'web'),scope:{all_grades:scopeLocked,grade_scope:null,unit_scope:null,kb_enabled:true,rag_enabled:true,ollama_enabled:false},assistant:{running,phase},direct_conversation:direct,server_time:Date.now()/1000};else if(u.pathname.endsWith('/education/history'))body={session_id:'mic-test-'+(u.searchParams.get('robot_id')||'web'),messages:[]};else if(u.pathname.endsWith('/assistant/start')){if(failStart){status=503;body={detail:'Mock unavailable'}}else{running=true;phase=payload.start_without_wake?'listening_command':'waiting_wake'}}else if(u.pathname.endsWith('/assistant/listen-once')){running=true;phase='listening_command'}else if(u.pathname.endsWith('/assistant/stop')){running=false;phase='idle'}send('Fetch.fulfillRequest',{requestId:q.requestId,responseCode:status,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify(body)).toString('base64')}).catch(()=>{})}};
 await send('Page.enable');await send('Runtime.enable');await send('Fetch.enable',{patterns:[{urlPattern:'*://127.0.0.1:8000/api/*',requestStage:'Request'}]});
 async function eval_(expression){const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value}
 async function until(expr){for(let i=0;i<100;i++){try{if(await eval_(expr))return}catch{}await sleep(100)}throw Error('Timeout '+expr)}
 async function viewport(w,h){await send('Emulation.setDeviceMetricsOverride',{width:w,height:h,deviceScaleFactor:1,mobile:false});await sleep(100)}

 const visible=id=>eval_('(()=>{const e=document.getElementById('+JSON.stringify(id)+');return !e.hidden&&e.getBoundingClientRect().width>0&&e.getBoundingClientRect().height>0})()');
 async function navigate(){await send('Page.navigate',{url:base+'/robot/chat'});await until('document.readyState==="complete"&&!!document.getElementById("robotMic")&&document.getElementById("grade").value==="all"');await sleep(300)}
 async function click(id){await eval_('document.getElementById('+JSON.stringify(id)+').click()')}
 async function select(id){await eval_('(()=>{const e=document.getElementById("robot");e.value='+JSON.stringify(id)+';e.dispatchEvent(new Event("change",{bubbles:true}))})()')}
 const state=()=>eval_('(()=>{const g=id=>document.getElementById(id),r=id=>{const q=g(id).getBoundingClientRect();return {x:q.x,y:q.y,right:q.right,bottom:q.bottom,w:q.width,h:q.height}};return {view:{w:innerWidth,h:innerHeight},pageWidth:document.documentElement.scrollWidth,header:r("devicePickerToggle"),question:r("question"),send:r("send"),mic:r(g("robotMic").hidden?"browserMic":"robotMic"),panel:r("rbVoiceControls"),picker:r("devicePickerPanel"),list:r("messages")}})()');
 async function bounds(desc,open=false){const x=await state();ok(x.pageWidth<=x.view.w+1&&x.question.w>70&&x.mic.w>=38&&x.send.right<=x.view.w&&x.mic.x>=x.question.right-1&&x.mic.right<=x.send.x+1&&x.header.right<=x.view.w+1&&(!open||(x.panel.x>=0&&x.panel.right<=x.view.w+1&&x.panel.y>=0&&x.panel.bottom<=x.mic.y)),desc+' '+JSON.stringify(x))}
 await viewport(1440,900);await navigate();await until('document.getElementById("robot").value==="mock-real"&&!document.getElementById("robotMic").disabled');
 ok(!(await visible('devicePickerPanel'))&&!(await visible('rbVoiceControls'))&&await visible('robotMic')&&!(await visible('browserMic')),'connected robot initially hides full toolbar and only one mic');
 await bounds('desktop real robot composer fits');
 await click('robotMic');await until('!document.getElementById("rbVoiceControls").hidden');ok(await visible('start')&&await visible('directListen')&&await visible('speak'),'mic opens wake/direct/reading choices');
 await bounds('desktop expanded mic fits',true);
 await click('start');await until('document.getElementById("robotMic").classList.contains("is-listening")');ok(!(await visible('rbVoiceControls'))&&await visible('voiceProgress')&&calls.some(c=>c.path.endsWith('/assistant/start')&&!c.payload.start_without_wake),'wake action triggers only mocked SDK and shows inline status');
 await click('robotMic');await until('!document.getElementById("robotMic").classList.contains("is-listening")');ok(calls.some(c=>c.path.endsWith('/assistant/stop'))&&!(await visible('voiceProgress')),'same mic stops wake session');
 await click('robotMic');await click('directListen');await until('document.getElementById("robotMic").classList.contains("is-listening")');ok(calls.some(c=>c.path.endsWith('/assistant/start')&&c.payload.start_without_wake),'direct conversation starts without wake');
 await click('robotMic');await until('!document.getElementById("robotMic").classList.contains("is-listening")');
 await click('devicePickerToggle');ok(await visible('robot')&&await visible('refresh')&&await visible('whisperStatus'),'compact device button preserves selector refresh and readiness');
 await select('web');await until('document.getElementById("robot").value==="web"&&!document.getElementById("browserMic").disabled');ok(!(await visible('devicePickerPanel'))&&await visible('browserMic')&&!(await visible('robotMic')),'simulator selection auto closes picker with one original browser mic');
 const before=calls.filter(x=>x.path.includes('/assistant/')).length;
 await click('browserMic');await until('!document.getElementById("browserVoiceStage").hidden');ok(await visible('question')&&await visible('browserVoiceStop'),'simulator mic remains inline and retains text input with fake browser audio');
 await click('browserVoiceStop');await until('document.getElementById("browserVoiceStage").hidden');ok(calls.filter(x=>x.path.includes('/assistant/')).length===before,'simulator mic stop never sends physical robot commands');
 await viewport(390,844);await bounds('mobile simulator composer fits');
 await click('devicePickerToggle');await select('mock-real');await until('!document.getElementById("robotMic").disabled');await click('robotMic');await bounds('mobile real mic menu fits',true);
 await eval_('document.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true}))');ok(!(await visible('rbVoiceControls'))&&await visible('question'),'Escape closes mic options and preserves composer');
 await viewport(320,640);await click('robotMic');await bounds('small phone mic fits',true);
 await eval_('document.getElementById("question").click()');ok(!(await visible('rbVoiceControls')),'outside click dismisses mic options');
 await click('devicePickerToggle');physicalConnected=false;await click('refresh');await until('document.getElementById("robotMic").disabled&&document.getElementById("devicePickerToggle").dataset.state==="error"');ok(await visible('devicePickerPanel')&&await visible('refresh'),'disconnected selected robot leaves reconnect options accessible');
 physicalConnected=true;await click('refresh');await until('!document.getElementById("robotMic").disabled');ok(!(await visible('devicePickerPanel')),'successful reconnect collapses picker again');
 ok(calls.filter(c=>c.path.endsWith('/assistant/start')).length===2,'only two explicit fake start actions; no accidental auto-start');

 failStart=true;await click('robotMic');await click('start');await until('document.getElementById("chatError").textContent.length>0&&!document.getElementById("robotMic").disabled');ok(!(await visible('voiceProgress'))&&!(await visible('rbVoiceControls'))&&await visible('question'),'failed SDK command returns inline error and composer remains usable');
 failStart=false;await click('devicePickerToggle');await select('web');await until('!document.getElementById("browserMic").disabled');
 await eval_('Object.defineProperty(navigator.mediaDevices,"getUserMedia",{configurable:true,value:()=>Promise.reject(new DOMException("denied","NotAllowedError"))})');await click('browserMic');await until('document.getElementById("chatError").textContent.includes("micro")&&document.getElementById("browserVoiceStage").hidden');ok(await visible('question')&&await visible('browserMic'),'browser denied microphone permission returns inline error without covering chat');
 scopeLocked=false;await click('devicePickerToggle');await select('mock-real');await until('document.getElementById("grade").value===""&&document.getElementById("robotMic").disabled');ok(!(await visible('rbVoiceControls'))&&await visible('question'),'unlocked grade scope keeps physical voice disabled without hiding chat');
 console.log('TOTAL',checks.length);
}finally{ws?.close();proc.kill();await sleep(400);try{fs.rmSync(profile,{recursive:true,force:true,maxRetries:3})}catch{}}})().catch(e=>{console.error(e.stack);console.error('CHECKS',checks.length);process.exitCode=1});



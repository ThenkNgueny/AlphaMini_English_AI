// Real local Chromium + CDP UI regression. No user browser/profile, no network.
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),{spawn}=require('node:child_process');
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'alp-pron-ui-'));
const chrome=process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const wav=path.resolve('.runtime/pronunciation/smoke/making-models.wav');
const child=spawn(chrome,['--headless=new','--disable-gpu','--disable-background-networking','--no-first-run','--no-default-browser-check','--autoplay-policy=no-user-gesture-required','--remote-debugging-port=0','--user-data-dir='+profile,'--window-size=880,900','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+wav,'about:blank'],{windowsHide:true,stdio:'ignore'});
let ws,id=0,pending=new Map();
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function wait(fn,ms=12000,message='timeout'){
 const stop=Date.now()+ms;let err;
 while(Date.now()<stop){try{const result=await fn();if(result)return result}catch(e){err=e}await sleep(175)}
 throw Error(message+(err?': '+err.message:''));
}
function send(method,params={}){
 return new Promise((resolve,reject)=>{const requestId=++id;const timer=setTimeout(()=>{pending.delete(requestId);reject(Error('CDP timeout '+method))},10000);pending.set(requestId,{resolve,reject,timer});ws.send(JSON.stringify({id:requestId,method,params}))});
}
async function ev(expression){const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text+' '+r.exceptionDetails.exception?.description);return r.result.value}
async function load(url){await send('Page.navigate',{url});await wait(()=>ev('location.href.includes('+JSON.stringify(url)+')&&document.readyState==="complete"'),15000,'page did not load')}
async function setFile(file){const {root}=await send('DOM.getDocument');const {nodeId}=await send('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});await send('DOM.setFileInputFiles',{nodeId,files:[file]})}
async function main(){
 const port=await wait(()=>{const p=path.join(profile,'DevToolsActivePort');return fs.existsSync(p)&&fs.readFileSync(p,'utf8').split(/\r?\n/)[0]},15000,'Chromium did not launch');
 const list=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
 ws=new WebSocket(list.find(t=>t.type==='page').webSocketDebuggerUrl);
 await new Promise((r,j)=>{ws.addEventListener('open',r,{once:true});ws.addEventListener('error',j,{once:true})});
 ws.onmessage=e=>{const m=JSON.parse(e.data);const p=pending.get(m.id);if(!p)return;pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(Error(m.error.message)):p.resolve(m.result)};
 await send('Page.enable');await send('Runtime.enable');
 const base='http://127.0.0.1:8000';
 await load(base+'/pronunciation?word='+encodeURIComponent('making models. think.'));
 await wait(()=>ev('!document.getElementById("start").disabled'),15000,'reference did not load');
 assert.equal(await ev('document.getElementById("partCounter").textContent'),'Phần 1/2 · Đã phân tích 0/2');
 assert.deepEqual(await ev('[...document.querySelectorAll("#referenceTokens .reading-token strong")].map(x=>x.textContent)'),['making','models']);
 assert.equal(await ev('document.querySelectorAll("#referenceTokens small").length'),2);
 await ev('document.getElementById("listenReference").click()');
 await wait(()=>ev('document.getElementById("samplePlayer").getAttribute("src")?.startsWith("blob:")'),15000,'sample not rendered');
 assert.equal(await ev('document.getElementById("samplePlayer").hidden'),false);
 console.log('REFERENCE_IPA_AND_LOCAL_SAMPLE_PASS');
 await setFile(wav);
 await wait(()=>ev('!document.getElementById("assess").disabled'));
 await ev('document.getElementById("assess").click()');
 await wait(()=>ev('!document.getElementById("result").hidden&&document.querySelectorAll("#result .reading-token").length===2'),30000,'assessment did not render');
 assert.deepEqual(await ev('[...document.querySelectorAll("#result .reading-token")].map(x=>[x.querySelector("strong").textContent,x.classList.contains("match")])'),[['making',true],['models',true]]);
 assert.match(await ev('document.getElementById("partCounter").textContent'),/Đã phân tích 1\/2/);
 const health=await (await fetch(base+'/api/pronunciation/health')).json();
 if(health.calibration_available){
   assert.match(await ev('document.querySelector("#result .score-big").textContent'),/^\d{1,3}\/100$/);
   assert.equal(await ev('document.querySelectorAll("#result .word-score").length'),2);
   assert.match(await ev('document.getElementById("partCounter").textContent'),/Điểm các phần đã chấm/);
 }
 await ev('[...document.querySelectorAll("#result .reading-detail button")].find(x=>x.textContent==="Luyện riêng").click()');
 await wait(()=>ev('document.getElementById("partCounter").textContent==="Luyện riêng một từ"&&!document.getElementById("start").disabled'));
 await ev('document.getElementById("practiceFull").click()');
 await wait(()=>ev('document.querySelectorAll("#result .reading-token").length===2&&!document.getElementById("start").disabled'));
 await ev('document.getElementById("next").click()');
 await wait(()=>ev('document.getElementById("partText").textContent==="think"&&!document.getElementById("start").disabled'));
 console.log('ACTUAL_WAV_COLOURS_AND_RETRY_NAV_PASS');
 await ev('document.getElementById("word").value="read";document.getElementById("word").dispatchEvent(new Event("input"));document.getElementById("reference").click()');
 await wait(()=>ev('!document.getElementById("variantPanel").hidden&&document.getElementById("variant").options.length>=3'),12000,'variant selection missing');
 assert.equal(await ev('document.getElementById("start").disabled'),true);
 await ev('document.getElementById("variant").value="0";document.getElementById("variant").dispatchEvent(new Event("change"))');
 await wait(()=>ev('!document.getElementById("start").disabled'));
 await ev('document.getElementById("word").value="one two three four five six seven eight nine ten eleven twelve thirteen fourteen.";document.getElementById("word").dispatchEvent(new Event("input"));document.getElementById("reference").click()');
 await wait(()=>ev('!document.getElementById("start").disabled'));
 assert.equal(await ev('document.getElementById("partText").textContent.split(" ").length'),12);
 assert.match(await ev('document.getElementById("partCounter").textContent'),/Phần 1\/2/);
 await ev('document.getElementById("start").click()');
 await wait(()=>ev('!document.getElementById("stop").disabled'),10000,'fake microphone unavailable');
 await sleep(1500);
 await ev('document.getElementById("stop").click()');
 await wait(()=>ev('!document.getElementById("assess").disabled'));
 assert.equal(await ev('document.getElementById("player").hidden'),false);
 console.log('VARIANT_LONG_TEXT_AND_FAKE_MIC_CAPTURE_PASS');
 await load(base+'/chat');
 await wait(()=>ev('!!window.AlphaMiniPronunciation&&!!document.getElementById("amPronunciationOpen")'),12000,'chat script missing');
 await ev('(()=>{const d=document.createElement("div");d.id="practiceTest";d.textContent="I enjoy making models in my free time.";document.body.append(d);window.AlphaMiniPronunciation.attach(d,d.textContent,{});const range=document.createRange();range.selectNodeContents(d);const sel=getSelection();sel.removeAllRanges();sel.addRange(range);document.getElementById("amPronunciationOpen").click()})()');
 assert.equal(await ev('document.getElementById("amPronunciationDialog").open'),true);
 assert.equal(await ev('new URL(document.getElementById("amPronunciationFrame").src).searchParams.get("word")'),'I enjoy making models in my free time.');
 await ev('document.getElementById("amPronunciationClose").click()');
 await wait(()=>ev('!document.getElementById("amPronunciationDialog").open&&document.getElementById("amPronunciationFrame").getAttribute("src")==="about:blank"'));
 console.log('CHAT_SELECTION_OPEN_CLOSE_PASS');
 await load(base+'/robot/chat');
 await wait(()=>ev('!!window.AlphaMiniPronunciation&&!!document.getElementById("amPronunciationOpen")'),15000,'robot chat script missing');
 assert.equal(await ev('document.getElementById("amPronunciationOpen").disabled'),false);
 console.log('ROBOT_CHAT_SHARED_PRONUNCIATION_PASS');
 console.log('PRONUNCIATION_WEB_BROWSER_PASS');
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{try{await send('Browser.close')}catch{}try{ws?.close()}catch{}try{child.kill()}catch{}await sleep(500);try{fs.rmSync(profile,{recursive:true,force:true})}catch{}});

/**
 * Chrome CDP acceptance for AlphaMini Workbench V4. Localhost-only, read-only
 * except a client-side invalid upload validation (no upload request is sent).
 * Requires Node >= 22, Chrome installed. No npm dependencies.
 */
"use strict";
const fs=require("node:fs"),path=require("node:path"),os=require("node:os");
const {spawn,execFileSync}=require("node:child_process");
const assert=require("node:assert/strict");
const root=path.resolve(__dirname,".."),base="http://127.0.0.1:8000";
const chromePath=fs.existsSync("C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe")
  ?"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
  :"C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe";
const shots=path.join(root,".ai-bridge","ui-qa-v4");
fs.mkdirSync(shots,{recursive:true});
const profile=fs.mkdtempSync(path.join(os.tmpdir(),"alphamini-ui-test-"));
const port=9337,sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let chrome,socket,nextId=1;
const pending=new Map();
async function send(method,params={}){
  const id=nextId++;
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{pending.delete(id);reject(new Error("CDP timeout "+method));},15000);
    pending.set(id,{timer,resolve,reject});
    socket.send(JSON.stringify({id,method,params}));
  });
}
async function evalJs(expression){
  const answer=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
  if(answer.exceptionDetails)throw new Error("Browser JS "+answer.exceptionDetails.text);
  return answer.result?.value;
}
async function go(page){
  await send("Page.navigate",{url:base+page});
  await sleep(1500);
}
async function until(expression,ms=25000){
  for(let t=0;t<ms;t+=350){if(await evalJs(expression))return;await sleep(350);}
  throw new Error("Timeout condition: "+expression);
}
async function shot(name){
  const result=await send("Page.captureScreenshot",{format:"png",captureBeyondViewport:false});
  fs.writeFileSync(path.join(shots,name),Buffer.from(result.data,"base64"));
}
async function main(){
  assert(fs.existsSync(chromePath),"Chrome not found");
  chrome=spawn(chromePath,[
    "--headless=new","--disable-gpu","--no-first-run","--no-default-browser-check",
    "--disable-background-networking","--disable-extensions",
    "--remote-debugging-port="+port,"--remote-debugging-address=127.0.0.1",
    "--remote-allow-origins=*","--user-data-dir="+profile,
    "--window-size=900,880",base+"/chat"
  ],{stdio:"ignore",windowsHide:true});
  let targets;
  for(let t=0;t<40;t++){
    try{
      const resp=await fetch("http://127.0.0.1:"+port+"/json/list",
        {signal:AbortSignal.timeout(1800)});
      targets=await resp.json();break;
    }catch{await sleep(250);}
  }
  assert(targets?.length,"Chrome debugger did not start");
  const page=targets.find(t=>t.type==="page");
  assert(page?.webSocketDebuggerUrl);
  socket=new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{
    socket.addEventListener("open",resolve,{once:true});
    socket.addEventListener("error",reject,{once:true});
  });
  socket.addEventListener("message",event=>{
    const msg=JSON.parse(event.data);
    if(!msg.id)return;
    const req=pending.get(msg.id);
    if(!req)return;
    pending.delete(msg.id);clearTimeout(req.timer);
    if(msg.error)req.reject(Error(JSON.stringify(msg.error)));
    else req.resolve(msg.result);
  });
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setDeviceMetricsOverride",{
    width:390,height:844,deviceScaleFactor:1,mobile:true,screenWidth:390,screenHeight:844
  });
  await go("/chat");
  await until('document.querySelector("#qaDatasetSelect")?.options.length>=1');
  await until('document.querySelector("#qwen3ModeToggle") && !document.querySelector("#qwen3ModeToggle").disabled');
  const analysisPicker=await evalJs('(()=>{const e=document.querySelector("#qaAnalysisMode"),r=e.getBoundingClientRect();return {values:Array.from(e.options).map(o=>o.value),selected:e.value,left:r.left,right:r.right,viewport:innerWidth}})()');
  console.log("HYBRID_NLP_THREE_MODES_MOBILE",JSON.stringify(analysisPicker));
  assert.deepEqual(analysisPicker.values,["kb_only","hybrid_auto","qwen_always"]);
  assert(analysisPicker.selected==="hybrid_auto" && analysisPicker.left>=0 &&
         analysisPicker.right<=analysisPicker.viewport+1,
         "Three-mode NLP control must be visible without horizontal overflow");
  const initialQwen=await evalJs('(()=>{const el=document.querySelector("#qwen3ModeToggle"),r=el.getBoundingClientRect();return {checked:el.getAttribute("aria-checked"),left:r.left,right:r.right,viewport:innerWidth,text:document.querySelector("#qwen3ModeHelp").textContent}})()');
  console.log("QWEN3_MOBILE_SWITCH",JSON.stringify(initialQwen));
  assert(initialQwen.checked==="true"&&initialQwen.left>=0&&initialQwen.right<=initialQwen.viewport+1,
    "The Qwen3 switch must be available and fit on mobile");
  await evalJs('document.querySelector("#qwen3ModeToggle").click()');
  assert(await evalJs('document.querySelector("#qwen3ModeToggle").getAttribute("aria-checked")==="false" && localStorage.getItem("alphamini.chat.qwen3.enabled")==="false"'));
  await go("/chat");
  await until('!document.querySelector("#qwen3ModeToggle").disabled');
  assert(await evalJs('document.querySelector("#qwen3ModeToggle").getAttribute("aria-checked")==="false"'),
    "The Qwen3 OFF preference did not survive reload");
  await shot("chat-mobile-qwen3-off.png");
  const rect=await evalJs('(()=>{const box=selector=>document.querySelector(selector).getBoundingClientRect().toJSON();return {inner:innerWidth,scroll:document.documentElement.scrollWidth,chat:box(".ai-chat-shell"),input:box("#chatInput"),header:box(".ai-chat-header")}})()');
  console.log("MOBILE_390_GEOMETRY",JSON.stringify(rect));
  assert.equal(rect.inner,390);
  assert(rect.scroll<=392,"Horizontal page overflow");
  for(const key of ["input","header"])
    assert(rect[key].left>=-1 && rect[key].right<=391,key+" exceeds viewport");
  await shot("chat-mobile-390-cdp.png");
  assert(await evalJs('(()=>{document.querySelector("#navToggle").click();return document.body.classList.contains("nav-open") && document.querySelector("#navToggle").getAttribute("aria-expanded")==="true"})()'));
  assert(await evalJs('(()=>{document.querySelector("#navBackdrop").click();return !document.body.classList.contains("nav-open")})()'));
  console.log("MOBILE_MENU_PASS");
  const panel=await evalJs('(()=>{const menu=document.querySelector("#qaSourceMenu");menu.open=true;const r=menu.querySelector(".ai-source-panel").getBoundingClientRect();return {left:r.left,right:r.right,width:r.width,open:menu.open}})()');
  console.log("SOURCE_POPOVER",JSON.stringify(panel));
  assert(panel.open && panel.left>=-1 && panel.right<=391,"Popout exceeds mobile viewport");
  await evalJs('document.querySelector("#qaSourceMenu").open=false');
  await until('document.querySelector("#qaSourceStatus")?.dataset.state==="ok"');
  await evalJs('(()=>{const input=document.querySelector("#chatInput");input.value="Lấy 10 từ ngẫu nhiên trong 5 cuốn sách";input.dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("#chatForm").requestSubmit();return true})()');
  await until('Array.from(document.querySelectorAll(".msg-assistant .msg-body")).some(e=>e.textContent.includes("10 từ vựng:"))',35000);
  const chat=await evalJs('(()=>({answer:document.querySelector(".msg-assistant:last-of-type .msg-body")?.textContent?.slice(0,140)||"",sp:!!document.querySelector(".ai-trace summary"),emptyEvidenceRows:Array.from(document.querySelectorAll(".ai-trace tbody tr")).filter(tr=>Array.from(tr.querySelectorAll("td")).every(td=>!td.textContent.trim())).length}))()');
  console.log("LIVE_UI_CHAT",JSON.stringify(chat));
  assert(chat.sp && chat.emptyEvidenceRows===0);
  const offLabel=await evalJs('Array.from(document.querySelectorAll(".ai-qwen-turn-badge")).at(-1)?.textContent || ""');
  assert(offLabel.includes("Qwen3 tắt"),"Chat history did not label the KB-only turn");
  await evalJs('document.querySelector("#qwen3ModeToggle").click()');
  assert(await evalJs('document.querySelector("#qwen3ModeToggle").getAttribute("aria-checked")==="true"'));
  await go("/chat");
  await until('!document.querySelector("#qwen3ModeToggle").disabled');
  assert(await evalJs('document.querySelector("#qwen3ModeToggle").getAttribute("aria-checked")==="true"'),
    "The Qwen3 ON preference did not survive reload");
  await shot("chat-mobile-qwen3-on.png");
  await evalJs('(()=>{const e=document.querySelector("#qaAnalysisMode");e.value="qwen_always";e.dispatchEvent(new Event("change",{bubbles:true}));return e.value})()');
  assert(await evalJs('localStorage.getItem("alphamini.chat.analysis.mode")==="qwen_always"'));
  await go("/chat");
  assert(await evalJs('document.querySelector("#qaAnalysisMode").value==="qwen_always"'));
  await evalJs('(()=>{const e=document.querySelector("#qaAnalysisMode");e.value="hybrid_auto";e.dispatchEvent(new Event("change",{bubbles:true}))})()');
  console.log("THREE_MODE_NLP_SELECTOR_PERSISTENCE_PASS");
  console.log("QWEN3_SWITCH_ON_OFF_PERSISTENCE_AND_KB_BADGE_PASS");
  await go("/upload");
  assert(await evalJs('!!document.querySelector("#uploadForm") && !!document.querySelector("#uploadDropZone")'));
  const validation=await evalJs('(()=>{const file=document.querySelector("#pdfFile"),dt=new DataTransfer();dt.items.add(new File(["%PDF-1.4"],"sample.pdf",{type:"application/pdf"}));file.files=dt.files;file.dispatchEvent(new Event("change",{bubbles:true}));document.querySelector("#pagesFrom").value="10";document.querySelector("#pagesTo").value="2";document.querySelector("#uploadForm").requestSubmit();const msg=document.querySelector("#uploadFeedback");return {text:msg.textContent,visible:!msg.hidden}})()');
  console.log("UPLOAD_VALIDATION",JSON.stringify(validation));
  assert(validation.visible && validation.text.includes("Trang kết thúc"));
  await go("/");
  await until('document.querySelector("#homeDatasetCount")?.textContent!=="—"',20000);
  const metrics=await evalJs('(()=>({fuseki:document.querySelector("#homeFusekiStatus").textContent,datasets:document.querySelector("#homeDatasetCount").textContent,uploads:document.querySelector("#homeUploadCount").textContent}))()');
  console.log("DASHBOARD_API",JSON.stringify(metrics));
  assert(Number(metrics.datasets)>=1);
  await go("/mapping");
  const mapMobile=await evalJs('(()=>{const r=document.querySelector("#contentSearchInput").getBoundingClientRect();return {viewport:innerWidth,scroll:document.documentElement.scrollWidth,inputWidth:r.width,right:r.right}})()');
  console.log("MAPPING_MOBILE_GEOMETRY",JSON.stringify(mapMobile));
  assert(mapMobile.scroll<=mapMobile.viewport+2 && mapMobile.inputWidth>=260 && mapMobile.right<=mapMobile.viewport+1,"Search input mobile layout broken");
  assert(await evalJs('!!document.querySelector("#mapForm")'));
  assert(await evalJs('!!document.querySelector("#contentSearchForm") && !document.querySelector("#mappingAdvanced").open'));
  await evalJs('(()=>{document.querySelector("#contentSearchInput").value="garden";document.querySelector("#contentGrade").value="5";document.querySelector("#contentKind").value="vocabulary";document.querySelector("#contentSearchForm").requestSubmit();return true})()');
  await until('document.querySelector("#contentResults .map-result-card")!==null',30000);
  const mapping=await evalJs('(()=>{const cards=[...document.querySelectorAll("#contentResults .map-result-card")];return {count:cards.length,preview:cards[0]?.innerText?.slice(0,180),legacyVisible:document.querySelector("#mappingAdvanced").open,hasRdfText:cards[0]?.innerText?.includes("urn:alphamini:")||false,status:document.querySelector("#contentSearchStatus").textContent}})()');
  console.log("SIMPLE_MAPPING_LIVE",JSON.stringify(mapping));
  assert(mapping.count>=1 && !mapping.legacyVisible && !mapping.hasRdfText);
  assert(mapping.preview.includes("Lớp 5") && mapping.preview.includes("Trang PDF"));
  await shot("mapping-simple-browser.png");
  await go("/status");
  assert(await evalJs('!!document.querySelector("#graphTable")&&!!document.querySelector("#jobTable")'));
  // Desktop focus mode: expand chat across the full workspace without a
  // page reload; toggle back without losing the selected source/session.
  await send("Emulation.setDeviceMetricsOverride",{
    width:1366,height:900,deviceScaleFactor:1,mobile:false,
    screenWidth:1366,screenHeight:900
  });
  await go("/chat");
  const before=await evalJs('(()=>({sidebar:document.querySelector("#workspaceSidebar").getBoundingClientRect().width,chat:document.querySelector(".ai-chat-shell").getBoundingClientRect().width,scroll:document.documentElement.scrollWidth}))()');
  assert(before.sidebar>=200 && before.chat<1366,"Desktop sidebar absent before collapse");
  await evalJs('document.querySelector("#navToggle").click()');
  const focused=await evalJs('(()=>({sidebar:document.querySelector("#workspaceSidebar").getBoundingClientRect().width,chat:document.querySelector(".ai-chat-shell").getBoundingClientRect().width,collapsed:document.body.classList.contains("sidebar-collapsed"),scroll:document.documentElement.scrollWidth}))()');
  console.log("DESKTOP_FOCUS_GEOMETRY",JSON.stringify({before,focused}));
  assert(focused.collapsed && focused.sidebar===0 && focused.chat>before.chat+150,"Desktop sidebar collapse failed");
  assert(focused.scroll<=1366,"Desktop horizontal overflow");
  await shot("chat-desktop-focus-cdp.png");
  const longHistory=await evalJs('(()=>{const thread=document.querySelector("#chatHistory");document.querySelector("#chatWelcome").hidden=true;for(let i=0;i<110;i++){const msg=document.createElement("article");msg.className="msg msg-assistant";msg.textContent="Unit 5 — Example sentence · ".repeat(16);thread.appendChild(msg);}thread.scrollTop=thread.scrollHeight;const input=document.querySelector("#chatInput").getBoundingClientRect();const bottom=document.querySelector(".ai-chat-bottom").getBoundingClientRect();return {viewport:innerHeight,bodyScroll:document.documentElement.scrollHeight,threadHeight:thread.clientHeight,threadScroll:thread.scrollHeight,composerTop:bottom.top,composerBottom:bottom.bottom,inputBottom:input.bottom}})()');
  console.log("LONG_HISTORY_CHAT_GEOMETRY",JSON.stringify(longHistory));
  assert(longHistory.threadScroll>longHistory.threadHeight*3,"History did not become scrollable");
  assert(longHistory.bodyScroll<=longHistory.viewport+2,"Long chat incorrectly scrolls the entire page");
  assert(longHistory.composerTop>85 && longHistory.composerBottom<=longHistory.viewport+2 && longHistory.inputBottom<=longHistory.viewport,"Chat composer disappeared under long history");
  await shot("chat-long-history-fixed-cdp.png");
  await evalJs('document.querySelector("#navToggle").click()');
  assert(await evalJs('!document.body.classList.contains("sidebar-collapsed")'));
  console.log("WORKBENCH_V4_BROWSER_ACCEPTANCE_PASS");
}
main().catch(error=>{console.error("BROWSER_ACCEPTANCE_FAILED",error.stack||error);process.exitCode=1;}).finally(async()=>{
  for(const req of pending.values()){clearTimeout(req.timer);}
  if(socket){try{socket.close()}catch{}}
  if(chrome?.pid){
    try{execFileSync("taskkill",["/PID",String(chrome.pid),"/T","/F"],{stdio:"ignore",timeout:10000});}catch{}
  }
  try{fs.rmSync(profile,{recursive:true,force:true,maxRetries:4,retryDelay:300});}catch{}
});

// Mobile viewport regression check for the AlphaMini control page.
// Uses Chrome DevTools Protocol without third-party npm dependencies.
const fs = require("fs");
const path = require("path");
const os = require("os");
const {spawn} = require("child_process");
const chrome = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "alphamini-mobile-qa-"));
const browser = spawn(chrome, [
  "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
  "--disable-extensions", "--remote-debugging-port=0", "--remote-allow-origins=*",
  "--user-data-dir=" + profile, "--no-sandbox", "about:blank"
], {stdio:"ignore", windowsHide:true});
function sleep(ms) { return new Promise(resolve=>setTimeout(resolve,ms)); }
async function main() {
  let port;
  for (let i=0;i<70;i++) {
    const p=path.join(profile,"DevToolsActivePort");
    if(fs.existsSync(p)) {port=+fs.readFileSync(p,"utf8").split(/\r?\n/)[0];break;}
    await sleep(100);
  }
  if(!port) throw Error("Chrome CDP did not start");
  const tabs=await (await fetch("http://127.0.0.1:"+port+"/json")).json();
  const tab=tabs.find(x=>x.type==="page");
  if(!tab) throw Error("No browser tab");
  const ws=new WebSocket(tab.webSocketDebuggerUrl);
  const requests=new Map(); let seq=0;
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
  ws.onmessage=event=>{
    const data=JSON.parse(event.data);
    if(data.id && requests.has(data.id)) {
      const {resolve,reject}=requests.get(data.id);requests.delete(data.id);
      data.error?reject(Error(JSON.stringify(data.error))):resolve(data.result);
    }
  };
  const send=(method,params={})=>new Promise((resolve,reject)=>{
    const id=++seq;requests.set(id,{resolve,reject});
    ws.send(JSON.stringify({id,method,params}));
  });
  await send("Page.enable");
  await send("Runtime.enable");
  let pass=true;
  const results=[];
  for(const [width,height] of [[320,700],[375,812],[390,844],[430,932],[760,844],[1024,768]]) {
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:width<=760});
    await send("Page.navigate",{url:"http://127.0.0.1:8765/control.html"});
    await sleep(850);
    const data=await send("Runtime.evaluate",{returnByValue:true,expression:`(() => {
      const auth=document.querySelector('.auth-gate');if(auth)auth.style.display='none';
      const camera=document.querySelector('.camera-launch');
      const queue=document.querySelector('#queueBox');
      const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};
      const a=rect(camera),b=rect(queue);
      const overlap=a.x<b.right && a.right>b.x && a.y<b.bottom && a.bottom>b.y;
      return {viewport:window.innerWidth,documentWidth:document.documentElement.scrollWidth,
        cameraPosition:getComputedStyle(camera).position,camera:a,queue:b,overlap,
        cameraVisible:a.w>0&&a.h>0,queueVisible:b.w>0&&b.h>0,
        queueScrollable:queue.querySelector('.queue-fab-body').scrollHeight>=queue.querySelector('.queue-fab-body').clientHeight};
    })()`});
    const v=data.result.value;
    const ok=v.viewport===width && v.documentWidth<=width+1 && !v.overlap && v.cameraVisible && v.queueVisible && v.cameraPosition!=="fixed";
    results.push({width,height,pass:ok,...v});
    if(!ok)pass=false;
    if(width===390) {
      const shot=await send("Page.captureScreenshot",{format:"png",captureBeyondViewport:false});
      fs.writeFileSync(path.join(__dirname,"../../archive/qa-mobile-cdp-390.png"),Buffer.from(shot.data,"base64"));
    }
  }
  console.log(JSON.stringify({pass,results},null,2));
  ws.close();
  if(!pass)process.exitCode=2;
}
main().catch(e=>{console.error(e.stack||e);process.exitCode=1;}).finally(async()=>{
  browser.kill();
  await sleep(250);
  try {fs.rmSync(profile,{recursive:true,force:true,maxRetries:3,retryDelay:200})}catch(e){}
});

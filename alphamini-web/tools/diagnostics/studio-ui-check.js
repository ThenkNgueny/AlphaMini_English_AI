// Visual/UI regression across all AlphaMini Studio screens. No robot actions are sent.
const fs=require('fs'),path=require('path'),os=require('os'),{spawn}=require('child_process');
const chrome="C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'mini-studio-qa-'));
const browser=spawn(chrome,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-extensions','--remote-debugging-port=0','--remote-allow-origins=*','--user-data-dir='+profile,'--no-sandbox','about:blank'],{stdio:'ignore',windowsHide:true});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function run(){
 let port;for(let i=0;i<80;i++){let p=path.join(profile,'DevToolsActivePort');if(fs.existsSync(p)){port=+fs.readFileSync(p,'utf8').split(/\r?\n/)[0];break;}await sleep(100)}
 if(!port)throw Error('no Chrome DevTools port');
 const tabs=await (await fetch('http://127.0.0.1:'+port+'/json')).json(),tab=tabs.find(x=>x.type==='page');
 const ws=new WebSocket(tab.webSocketDebuggerUrl),pending=new Map();let seq=0;const exceptions=[];
 await new Promise((r,j)=>{ws.onopen=r;ws.onerror=j});
 ws.onmessage=e=>{const msg=JSON.parse(e.data);if(msg.method==='Runtime.exceptionThrown')exceptions.push(String(msg.params?.exceptionDetails?.text||''));if(msg.id&&pending.has(msg.id)){const {resolve,reject}=pending.get(msg.id);pending.delete(msg.id);msg.error?reject(Error(JSON.stringify(msg.error))):resolve(msg.result)}};
 const send=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}))});
 await send('Page.enable');await send('Runtime.enable');
 const pages=['index','control','assistant','camera','listening'],res=[];
 for(let width of [390,1440]){
  const height=width===390?844:900;
  await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<800});
  for(const page of pages){
   const start=exceptions.length;
   await send('Page.navigate',{url:'http://127.0.0.1:8765/'+page+'.html'});
   await sleep(650);
   const q=await send('Runtime.evaluate',{expression:`(()=>{
      for(const a of document.querySelectorAll('.auth-gate,.auth'))a.style.display='none';
      const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height}};
      const nav=document.querySelector('.premium-nav'),hero=document.querySelector('.hero,.listening-intro');
      const queue=document.getElementById('queueBox'), camera=document.querySelector('.camera-launch');
      const dup=[...document.querySelectorAll('[id]')].map(e=>e.id).filter((id,i,arr)=>arr.indexOf(id)!==i);
      return {title:document.title,viewport:innerWidth,docWidth:document.documentElement.scrollWidth,
        navLinks:nav?.querySelectorAll('a').length,hero:hero?rect(hero):null,
        queue:queue?{position:getComputedStyle(queue).position,rect:rect(queue)}:null,
        camera:camera?{position:getComputedStyle(camera).position,rect:rect(camera)}:null,
        floating:[...document.querySelectorAll('a')].filter(a=>getComputedStyle(a).position==='fixed').length,
        duplicates:dup};
    })()`,returnByValue:true});
   const d=q.result.value,ok=d.viewport===width&&d.docWidth<=width+1&&d.navLinks===5&&d.hero&&d.duplicates.length===0&&(!d.queue||width!==390||d.queue.position==='relative')&&d.floating===0;
   res.push({page,width,pass:!!ok,...d,exceptions:exceptions.slice(start)});
   const shot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
   const output=path.join(__dirname,'../../archive/ui-studio-'+page+'-'+width+'.png');
   fs.writeFileSync(output,Buffer.from(shot.data,'base64'));
  }
 }
 const passed=res.every(x=>x.pass);console.log(JSON.stringify({pass:passed,results:res},null,2));
 ws.close();if(!passed)process.exitCode=2;
}
run().catch(e=>{console.error(e.stack||e);process.exitCode=1}).finally(async()=>{browser.kill();await sleep(250);try{fs.rmSync(profile,{recursive:true,force:true,maxRetries:3,retryDelay:200})}catch(e){}});

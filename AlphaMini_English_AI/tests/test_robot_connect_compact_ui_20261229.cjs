'use strict';
// Real Chromium DOM/layout test against local web; all robot hardware API requests are intercepted.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),{spawn}=require('node:child_process');
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'alphamini-connect-ui-'));
const chrome=process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const proc=spawn(chrome,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:'ignore',windowsHide:true});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
let ws; let seq=0, pending=new Map(), errs=[],seen=[],rejectBle=false,failDiscover=false,failRobots=false;const checks=[];
const ok=(v,desc)=>{assert.ok(v,desc);checks.push(desc);console.log('PASS',desc)};
(async()=>{
try{
 const portFile=path.join(profile,'DevToolsActivePort');for(let i=0;i<100&&!fs.existsSync(portFile);i++)await sleep(100);
 const port=fs.readFileSync(portFile,'utf8').split(/\r?\n/)[0]; const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();const tab=tabs.find(x=>x.type==='page');
 ws=new WebSocket(tab.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject});
 function send(method,params={}){const id=++seq;return new Promise((resolve,reject)=>{pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});}
 const robots=Array.from({length:16},(_,i)=>({robot_id:'mock-'+i,name:'Alpha '+i,address:'192.168.0.'+(i+10),connected:i===0,online:true,sdk_ready:true}));
 const ble=Array.from({length:20},(_,i)=>({name:'EDU '+i,address:'AA:BB:CC:DD:EE:'+i.toString(16).padStart(2,'0'),alpha_mini_candidate:true,rssi:-35-i}));
 const networks=Array.from({length:25},(_,i)=>({ssid:'Classroom '+i,bssid:'CC:BB:AA:00:00:'+i.toString(16).padStart(2,'0'),level:-35-i}));
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result)}return}
 if(m.method==='Runtime.exceptionThrown')errs.push(JSON.stringify(m.params.exceptionDetails));
 if(m.method==='Fetch.requestPaused'){
 const q=m.params, u=new URL(q.request.url),p=u.pathname.replace('/api/robot','');seen.push({p,method:q.request.method,body:q.request.postData});let body,status=200;
 if(p==='/auth/session')body={required:false,authenticated:true};
 else if(p==='/sdk/prepare')body={ok:true,worker_ready:true,connected:false,robot_sdk_port:8800};
 else if(p==='/sdk/probe')body={ok:true,worker_ready:true,sdk_ready:true,connected:false,ip:JSON.parse(q.request.postData).ip,port:8800,message:"SDK robot đã phản hồi"};
 else if(p==='/robots'){body=failRobots?{error:'Test list failure'}:{robots};if(failRobots)status=503}
 else if(p==='/discover'){body=failDiscover?{error:'Test LAN failure'}:{robots:robots.map((x,i)=>({...x,connected:false,sdk_ready:i!==0}))};if(failDiscover)status=503}
 else if(p==='/bluetooth/scan'){body=rejectBle?{error:'Test Bluetooth failure'}:{devices:[...ble,{name:'Headphones',address:'00:11:22:33:44:55',alpha_mini_candidate:false}]};if(rejectBle)status=503}
 else if(p==='/bluetooth/wifi/scan')body={ok:true,networks};
 else if(p==='/bluetooth/wifi/config')body={ok:true,wifi_link_connected:true,ip:'192.168.0.10'};
 else if(p==='/connect')body={connected:true};
 else if(p.startsWith('/robots/')&&p.endsWith('/disconnect'))body={ok:true};
 else body={ok:true};
 send('Fetch.fulfillRequest',{requestId:q.requestId,responseCode:status,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify(body)).toString('base64')}).catch(x=>errs.push(String(x)));}};
 await send('Page.enable');await send('Runtime.enable');await send('Fetch.enable',{patterns:[{urlPattern:'*://127.0.0.1:8000/api/robot/*',requestStage:'Request'}]});
 async function eval_(expression){const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value}
 async function until(expr){for(let i=0;i<150;i++){try{if(await eval_(expr))return;}catch{} await sleep(100)}throw Error('Timeout '+expr)}
 const click=async(sel)=>{await eval_('document.querySelector('+JSON.stringify(sel)+').click()');};
 const visibleRows=id=>eval_(`document.querySelectorAll("#${id} > .robot-item:not([hidden])").length`);
 const noInnerScroll=id=>eval_(`(()=>{const e=document.getElementById("${id}");return getComputedStyle(e).overflowY==="visible"&&e.scrollHeight<=e.clientHeight+1})()`);
 const pager=(id,button)=>`#${id} + .rb-list-pages button:${button}-child`;
 const idle=()=>until('!document.querySelector(".native-robot").hasAttribute("aria-busy")');
 const visible=(id)=>eval_('!document.getElementById('+JSON.stringify(id)+').hidden');
 const bounds=()=>eval_('(()=>{const a=document.querySelector(".rb-connect-card"),l=document.getElementById("robotList"),n=document.querySelector(".rb-connect-notice");return {w:innerWidth,scrollW:document.documentElement.scrollWidth,cardBottom:a.getBoundingClientRect().bottom,listHeight:l.clientHeight,listScroll:l.scrollHeight,noticeTop:n.getBoundingClientRect().top,viewport:innerHeight,bodyH:document.documentElement.scrollHeight}})()');
 await send('Emulation.setDeviceMetricsOverride',{width:1653,height:902,deviceScaleFactor:1,mobile:false});
 await send('Page.navigate',{url:'http://127.0.0.1:8000/robot'});await until('document.querySelectorAll("#robotList .robot-item").length===16');
 await until('document.getElementById("sdkLocalStatus").dataset.state==="ready"');ok(seen.some(x=>x.p==='/sdk/prepare')&&!seen.some(x=>x.p==='/connect'),'enter connection page automatically prepares local SDK, never connects robot');
 ok((await visible('connectPaneBle'))&&!(await visible('connectPaneLan'))&&!(await visible('connectPaneManual'))&&await eval_('[...document.querySelectorAll(".rb-connect-tabs button")].map(x=>x.id).join(",")==="connectTabBle,connectTabLan,connectTabManual"'),'Bluetooth/Wi-Fi first and default, LAN second, manual third');
 let b=await bounds();console.log('DESKTOP',JSON.stringify(b));ok(await visibleRows('robotList')===5&&await noInnerScroll('robotList')&&b.scrollW<=b.w,'16 robots paginated without nested scroll');await click(pager('robotList','last'));ok(await eval_('document.querySelector("#robotList .robot-item:not([hidden]) strong").textContent')==='Alpha 5','next page reaches later device');await click(pager('robotList','first'));ok(await eval_('document.querySelector("#robotList .robot-item:not([hidden]) strong").textContent')==='Alpha 0','previous page returns to first device');
 ok(b.cardBottom<b.viewport,'default form fits desktop viewport');
 const search=async text=>eval_(`(()=>{const e=document.getElementById("robotSearch");e.value=${JSON.stringify(text)};e.dispatchEvent(new Event("input",{bubbles:true}));return true})()`);
 const beforeSearch=seen.length;
 await search('ALPHA 15');ok(await visibleRows('robotList')===1&&await eval_('document.querySelector("#robotList .robot-item:not([hidden]) strong").textContent')==='Alpha 15','name search includes devices outside first page, case-insensitive');
 await search('192.168.0.25');ok(await visibleRows('robotList')===1&&await eval_('document.querySelector("#robotList .robot-item:not([hidden]) strong").textContent')==='Alpha 15','IP search matches exact device');
 await search('mock-12');ok(await visibleRows('robotList')===1&&await eval_('document.querySelector("#robotList .robot-item:not([hidden]) strong").textContent')==='Alpha 12','device ID search finds correct device');
 await search('not-a-robot');ok(await visibleRows('robotList')===0&&await eval_('!document.querySelector("[data-search-empty]").hidden'),'no-match message visible');
 await click('#robotSearchClear');ok(await visibleRows('robotList')===5&&await eval_('document.getElementById("robotSearch").value===""'),'clear restores unfiltered first page');
 ok(seen.length===beforeSearch,'search is local and sends no connection or discovery requests');

 await click('#connectTabLan');await click('#discover');await until('document.querySelectorAll("#lanDevices .robot-item").length===16');await idle();ok(await visibleRows('lanDevices')===3&&await noInnerScroll('lanDevices'),'LAN results paginated without scroll');await click(pager('lanDevices','last'));ok(await eval_('document.querySelector("#lanDevices .robot-item:not([hidden]) strong").textContent')==='Alpha 3','LAN next page works');await click(pager('lanDevices','first'));ok(await eval_('document.querySelector("#lanDevices .robot-item:not([hidden]) button").textContent==="Thử lại SDK"'),'pending remote SDK shows explicit retry');await click('#lanDevices .robot-item:not([hidden]) button');await idle();ok(await eval_('document.querySelector("#lanDevices .robot-item:not([hidden]) button").textContent==="Kết nối SDK"')&&seen.some(x=>x.p==='/sdk/probe')&&!seen.some(x=>x.p==='/connect'),'probe detects SDK readiness without connecting');
 b=await bounds();console.log('DESKTOP LAN',JSON.stringify(b));ok(b.cardBottom<=b.viewport,'LAN results fit desktop without page overflow');
 await click('#connectTabBle');ok((await visible('bleDiscovery'))&&!(await visible('wifiSetup')),'BLE step 1 only');
 await click('#bleScan');await until('document.querySelectorAll("#bleDevices .robot-item").length===20');await idle();ok(await visibleRows('bleDevices')===3&&await noInnerScroll('bleDevices'),'20 BLE candidates paginated, non-robot excluded');await click(pager('bleDevices','last'));ok(await eval_('document.querySelector("#bleDevices .robot-item:not([hidden]) strong").textContent')==='EDU 3','BLE next page works');await click(pager('bleDevices','first'));
 b=await bounds();console.log('DESKTOP BLE',JSON.stringify(b));ok(b.cardBottom<=b.viewport,'BLE results fit desktop without page overflow');
 await click('#bleDevices button:last-child');await idle();ok(!(await visible('bleDiscovery'))&&(await visible('wifiSetup')),'select device advances step 2');
 await click('#bleBack');await idle();ok((await visible('bleDiscovery'))&&!(await visible('wifiSetup')),'back restores BLE result list');
 await click('#bleDevices button:last-child');await idle();await click('#robotWifiScan');await until('document.querySelectorAll("#robotWifiNetwork option").length===26');await idle();ok(await visible('robotWifiForm'),'25 Wi-Fi choices shown without long list');
 b=await bounds();console.log('DESKTOP WIFI',JSON.stringify(b));ok(b.cardBottom<=b.viewport,'Wi-Fi form fits desktop without page overflow');
 await eval_('document.getElementById("robotWifiNetwork").value="0";document.getElementById("robotWifiPassword").value="mock-secret"');
 await click('#robotWifiForm button');await until('document.querySelector("#connectTabLan").getAttribute("aria-selected")==="true"');await idle();ok((await visible('connectPaneLan'))&&(await visible('bleLanReady'))&&await eval_('document.getElementById("robotWifiPassword").value===""'),'Wi-Fi success leads to LAN, password cleared');
 ok(seen.filter(x=>x.p==='/sdk/probe').length===2&&!seen.some(x=>x.p==='/connect'),'BLE Wi-Fi success retries only identified robot SDK, never connects automatically');
 ok(seen.some(x=>x.p==='/bluetooth/wifi/config'&&JSON.parse(x.body).password==='mock-secret'),'existing configuration endpoint contract preserved');
 await click('#lanDevices .robot-item button');await idle();ok(seen.some(x=>x.p==='/connect'),'LAN connect endpoint preserved');
 await click('#connectTabManual');await eval_('document.getElementById("robotIp").value="192.168.0.99"');await click('#connectForm button');await idle();ok(seen.some(x=>x.p==='/connect'&&JSON.parse(x.body).ip==='192.168.0.99'),'manual IP endpoint preserved');
 await click('#connectTabBle');await click('#bleStartOver');await idle();rejectBle=true;await click('#bleScan');await idle();ok(await eval_('document.querySelector(".rb-connect-notice").dataset.state==="error"&&document.getElementById("bleDevices").innerText.includes("Không quét")'),'BLE error visible, retry possible');
 rejectBle=false;await click('#bleScan');await idle();ok(await eval_('document.querySelectorAll("#bleDevices .robot-item").length===20'),'BLE retry works');
 await click('#connectTabLan');failDiscover=true;await click('#discover');await idle();ok(await eval_('document.querySelector(".rb-connect-notice").dataset.state==="error"&&document.getElementById("lanDevices").innerText.includes("Không quét")'),'LAN error visible');
 failDiscover=false;await click('#discover');await idle();
 await send('Emulation.setDeviceMetricsOverride',{width:768,height:780,deviceScaleFactor:1,mobile:false});await sleep(250);b=await bounds();console.log('TABLET',JSON.stringify(b));ok(b.scrollW<=b.w+1&&b.bodyH<=b.viewport+1,'tablet no horizontal or vertical overflow');
 await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});await sleep(250);b=await bounds();console.log('MOBILE',JSON.stringify(b));ok(b.scrollW<=b.w+1&&b.bodyH<=b.viewport+1,'mobile no horizontal or vertical overflow');
 await click('#connectTabBle');await click('#bleDevices button:last-child');await idle();await click('#robotWifiScan');await idle();b=await bounds();console.log('MOBILE WIFI',JSON.stringify(b));ok(b.scrollW<=b.w+1&&b.bodyH<=b.viewport+1&&await visible('robotWifiForm'),'Wi-Fi form fits narrow layout');
 await click('[data-connect-panel=list]');await sleep(150);ok(await noInnerScroll('robotList')&&await eval_('getComputedStyle(document.getElementById("robotAddCard")).display==="none"'),'mobile one panel, robot list not nested scroll');
 robots.splice(5);robots.forEach((r,i)=>r.name=i===1?"Alpha Mini":"Edu_EAA007UBT1000029"+i);await send('Emulation.setDeviceMetricsOverride',{width:860,height:947,deviceScaleFactor:1,mobile:false});await send('Page.navigate',{url:'http://127.0.0.1:8000/robot'});await until('document.querySelectorAll("#robotList .robot-item").length===5');await click('[data-connect-panel=list]');await sleep(300);b=await bounds();console.log('860x947 FIVE',JSON.stringify(b));ok(await visibleRows('robotList')===5&&await noInnerScroll('robotList')&&await eval_('document.querySelector("#robotList + .rb-list-pages").hidden'),'five saved devices all shown, no pager or nested scrollbar');ok(b.scrollW<=b.w+1&&b.bodyH<=b.viewport+1,'860x947 fits one layout without outer scroll');
 ok(errs.length===0,'No uncaught browser JS exceptions');
 console.log('TOTAL',checks.length);
}finally{ws?.close();proc.kill();await sleep(300); try{fs.rmSync(profile,{recursive:true,force:true,maxRetries:2})}catch{}}
})().catch(e=>{console.error(e.stack);console.error('CHECKS',checks.length,errs);process.exitCode=1});


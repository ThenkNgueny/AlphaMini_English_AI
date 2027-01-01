(() => {
"use strict";
const root=document.querySelector("[data-robot-page]");if(!root)return;
const page=root.dataset.robotPage,$=id=>document.getElementById(id),auth=root.querySelector(".robot-auth"),content=root.querySelector(".robot-content"),notice=root.querySelector(".robot-error");
let busy=false,trackData=[],lastRows=[];
async function api(path,body){const r=await fetch("/api/robot"+path,body===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});let j;try{j=await r.json()}catch{throw Error("Phản hồi không hợp lệ")};if(!r.ok)throw Error(typeof j.error==="string"?j.error:typeof j.detail==="string"?j.detail:"HTTP "+r.status);return j}
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e}
function button(label,fn,cls="secondary"){const b=node("button",label,cls);b.type="button";b.onclick=()=>run(fn);return b}
function chip(label,state){const e=node("span",label,"rb-chip");e.dataset.state=state;return e}
function stat(label,value){const e=node("div",undefined,"rb-stat");e.append(node("span",label),node("strong",String(value)));return e}
function message(text,state="success"){notice.textContent=text;notice.dataset.state=state}
function bind(id,fn){if($(id))$(id).onclick=()=>run(fn)}
 function setConnectMode(mode,focus=false){
  if(page!=="connect")return;
  const tabs=[...root.querySelectorAll("[data-connect-mode]")];
  if(!tabs.some(t=>t.dataset.connectMode===mode))return;
  tabs.forEach(t=>{const active=t.dataset.connectMode===mode;t.setAttribute("aria-selected",String(active));t.tabIndex=active?0:-1;if(active&&focus)t.focus()});
  root.querySelectorAll("[data-connect-pane]").forEach(p=>p.hidden=p.dataset.connectPane!==mode);
 }
 function setBleStage(stage){
  if(page!=="connect")return;
  root.querySelectorAll("[data-ble-stage]").forEach(el=>{const n=Number(el.dataset.bleStage);el.dataset.state=n===stage?"active":n<stage?"done":"pending";if(n===stage)el.setAttribute("aria-current","step");else el.removeAttribute("aria-current")});
  $("bleDiscovery").hidden=stage!==1;$("wifiSetup").hidden=stage!==2;$("bleLanReady").hidden=stage!==3;
 }
 if(page==="connect"){
  const panels=[...root.querySelectorAll("[data-connect-panel]")],grid=root.querySelector(".rb-connect-grid");
  panels.forEach(panel=>panel.onclick=()=>{grid.dataset.activePanel=panel.dataset.connectPanel;panels.forEach(p=>p.setAttribute("aria-pressed",String(p===panel)))});
  const tabs=[...root.querySelectorAll("[data-connect-mode]")];
  tabs.forEach((tab,i)=>{tab.onclick=()=>setConnectMode(tab.dataset.connectMode);tab.onkeydown=e=>{let n=e.key==="ArrowRight"?(i+1)%tabs.length:e.key==="ArrowLeft"?(i+tabs.length-1)%tabs.length:e.key==="Home"?0:e.key==="End"?tabs.length-1:-1;if(n>=0){e.preventDefault();setConnectMode(tabs[n].dataset.connectMode,true)}}});
  setConnectMode("ble");setBleStage(1);
 }
function form(id,fn){if($(id))$(id).onsubmit=e=>{e.preventDefault();run(fn)}}
async function run(fn){if(busy)return;busy=true;root.setAttribute("aria-busy","true");message("Đang xử lý…","busy");try{const msg=await fn();message(typeof msg==="string"?msg:"Đã cập nhật.")}catch(e){message(e.message,"error");if(e.message.includes("PIN"))try{await init()}catch{}}finally{busy=false;root.removeAttribute("aria-busy");updateControls()}}
function targets(){return [...root.querySelectorAll("[name=robotTarget]:checked")].map(x=>x.value)}
function selected(){const ids=targets();if(!ids.length)throw Error("Chọn ít nhất một robot đã kết nối");return ids}
function updateControls(){const none=!targets().length;root.querySelectorAll("[data-direction],#stopMove,#stopTts,#ttsForm button,#actionForm button,#volumeForm button,[data-play-track]").forEach(b=>b.disabled=busy||none)}
function deviceInfo(r){const connected=r.connected===true,info=node("div",undefined,"rb-item-info");info.append(node("strong",r.name||"Alpha Mini"),node("span",r.address||r.ip||"Chưa có IP","robot-muted"));return {connected,info}}
// Paginate devices without a nested scrolling viewport.
const connectPagers=new Map();
function searchKey(value){return String(value||"").normalize("NFD").replace(/\p{M}/gu,"").toLowerCase().replace(/đ/g,"d").trim()}
function robotSearchTerms(){return searchKey($("robotSearch")?.value).split(/\s+/).filter(Boolean)}
function connectPageSize(id){const compact=innerHeight<=800||innerWidth<600;return id==="robotList"?(compact?3:5):(compact?2:3)}
function refreshConnectPager(id,reset=false){
 if(page!=="connect")return;
 const list=$(id);if(!list)return;
 let state=connectPagers.get(id);
 if(!state){
  const nav=node("nav",undefined,"rb-list-pages"),prev=node("button","‹ Trước","secondary"),next=node("button","Sau ›","secondary"),label=node("span",undefined,"robot-muted");
  nav.setAttribute("aria-label",id==="robotList"?"Trang danh sách robot":id==="lanDevices"?"Trang kết quả LAN":"Trang kết quả Bluetooth");
  prev.type=next.type="button";prev.setAttribute("aria-controls",id);next.setAttribute("aria-controls",id);label.setAttribute("aria-live","polite");
  nav.append(prev,label,next);list.after(nav);state={index:0,nav,prev,next,label,size:0};connectPagers.set(id,state);
  prev.onclick=()=>{state.index--;refreshConnectPager(id)};next.onclick=()=>{state.index++;refreshConnectPager(id)};
 }
 const allRows=[...list.querySelectorAll(":scope > .robot-item")];
 const terms=id==="robotList"?robotSearchTerms():[];
 const rows=terms.length?allRows.filter(row=>String(row.dataset.searchKey||"").includes(terms.join(" "))):allRows;
 const size=connectPageSize(id),count=rows.length,total=Math.max(1,Math.ceil(count/size));
 if(id==="robotList"){
  const countLabel=$("robotSearchCount"),clear=$("robotSearchClear");
  if(countLabel){countLabel.hidden=!terms.length;countLabel.textContent=terms.length?`${count} / ${allRows.length} robot`:""}
  if(clear)clear.hidden=!$("robotSearch")?.value;
  let empty=list.querySelector("[data-search-empty]");
  if(terms.length&&!count&&allRows.length){if(!empty){empty=node("p","Không tìm thấy robot phù hợp.","rb-empty");empty.dataset.searchEmpty="true";list.append(empty)}empty.hidden=false}
  else if(empty)empty.hidden=true;
 }
 if(reset)state.index=0;else if(state.size&&state.size!==size)state.index=Math.floor(state.index*state.size/size);
 state.size=size;state.index=Math.max(0,Math.min(state.index,total-1));
 allRows.forEach(row=>row.hidden=true);rows.slice(state.index*size,(state.index+1)*size).forEach(row=>row.hidden=false);
 state.nav.hidden=count<=size;state.prev.disabled=state.index===0;state.next.disabled=state.index===total-1;
 state.label.textContent=count?`${state.index*size+1}–${Math.min(count,(state.index+1)*size)} / ${count}`:"";
}
if(page==="connect"){
 window.addEventListener("resize",()=>["robotList","lanDevices","bleDevices"].forEach(id=>refreshConnectPager(id)));
 $("robotSearch")?.addEventListener("input",()=>refreshConnectPager("robotList",true));
 $("robotSearchClear")?.addEventListener("click",()=>{$("robotSearch").value="";refreshConnectPager("robotList",true);$("robotSearch").focus()});
}
function renderRobots(rows){lastRows=rows;const list=$("robotList"),target=$("robotTargets"),prior=new Set(targets());if(list)list.replaceChildren();if(target)target.replaceChildren();
 const summary=$("connectionSummary");if(summary){const count=rows.filter(r=>r.connected===true).length;summary.replaceChildren(stat("Thiết bị",rows.length),stat("Đã kết nối",count),stat("Chưa kết nối",rows.length-count))}
 for(const r of rows){const id=r.robot_id;if(!id)continue;
 if(list){const {connected,info}=deviceInfo(r),row=node("div",undefined,"robot-item");row.dataset.searchKey=searchKey([r.name||"Alpha Mini",r.address||r.ip||"",id].join(" "));row.append(info,chip(connected?"Đã kết nối SDK":r.online===false?"Đã lưu · chưa thấy online":r.sdk_ready?"LAN sẵn sàng":"Chưa kết nối",connected?"ready":"standby"),button(connected?"Ngắt kết nối":"Kết nối",async()=>{if(connected)await api("/robots/"+encodeURIComponent(id)+"/disconnect",{});else {message("Đang khởi động SDK Worker và kết nối robot...","busy");await api("/connect",{ip:r.address||r.ip,name:r.name||"Alpha Mini"});}await refresh();return connected?"Đã gửi yêu cầu ngắt kết nối.":"Đã cập nhật kết nối."},connected?"secondary":""));list.append(row)}
 if(target){const {connected,info}=deviceInfo(r),l=node("label",undefined,"robot-item rb-target"),input=node("input");input.type="checkbox";input.name="robotTarget";input.value=id;input.disabled=!connected;input.checked=connected&&prior.has(id);input.addEventListener("change",updateControls);l.append(input,info,chip(connected?"Đã kết nối":"Chưa kết nối",connected?"ready":"standby"));target.append(l)}}
 if(!rows.length){if(list)list.append(node("p","Chưa phát hiện robot. Quét LAN hoặc nhập địa chỉ IP.","rb-empty"));if(target)target.append(node("p","Chưa có robot. Vào Kết nối Robot trước.","rb-empty"))}if(list)refreshConnectPager("robotList");updateControls()}
async function refresh(){let j;try{j=await api("/robots")}catch(e){if(page==="connect"&&$("robotList")&&!lastRows.length)$("robotList").replaceChildren(node("p","Không tải được danh sách robot. Bấm Làm mới để thử lại.","rb-empty"));throw e}renderRobots(j.robots||[]);if(page==="control"){const a=await api("/actions"),select=$("actionName"),prior=select.value;select.replaceChildren(new Option("Chọn hành động SDK",""));for(const x of a.actions||[]){const v=typeof x==="string"?x:x.name||x.action_name;if(v)select.add(new Option(v,v))}if([...select.options].some(o=>o.value===prior))select.value=prior}}
async function cmd(data){const result=await api("/command",{robot_ids:selected(),...data});if(!result.ok)throw Error("Robot chưa xác nhận lệnh");await queue();return "Đã gửi lệnh điều khiển."}
async function queue(){if(!$("queueRows"))return;const q=await api("/queue"),div=$("queueRows");div.replaceChildren(chip((q.paused?"Đang tạm dừng":"Sẵn sàng")+" · "+(q.pending_count||0)+" lệnh chờ",q.paused?"degraded":"ready"));if(q.running)div.append(node("p","Đang chạy: "+(q.running.action_name||""),"rb-detail"));for(const x of q.pending||[]){const r=node("div",undefined,"robot-item");r.append(node("strong",x.action_name||"Hành động","rb-item-info"),button("Xóa",async()=>{await api("/queue/remove",{sequence:x.sequence});await queue()}));div.append(r)}if(!q.running&&!(q.pending||[]).length)div.append(node("p","Không có hành động đang chờ.","rb-empty"))}
function renderTracks(){if(!$("trackGrade")||!$("trackRows")||!$("trackSummary"))return;const grade=$("trackGrade").value,items=trackData.filter(t=>!grade||String(t.grade)===grade),div=$("trackRows");div.replaceChildren();$("trackSummary").textContent=items.filter(t=>t.available).length+"/"+items.length+" bài có file âm thanh.";for(const t of items){const row=node("article",undefined,"rb-track");row.append(chip("Lớp "+t.grade,"standby"),node("h3",t.name),chip(t.available?"Sẵn sàng phát":"Chưa có MP3",t.available?"ready":"standby"));if(t.available){const a=node("audio");a.controls=true;a.preload="none";a.src="/api/robot/listening/preview/"+encodeURIComponent(t.track_id);const b=button("Phát trên robot",async()=>{for(const id of selected())await api("/robots/"+encodeURIComponent(id)+"/listening/play",{track_id:t.track_id});return "Đã gửi yêu cầu phát audio."},"");b.dataset.playTrack="true";row.append(a,b)}else row.append(node("p","Chưa có tệp âm thanh trong thư viện.","robot-muted"));div.append(row)}if(!items.length)div.append(node("p","Không có bài nghe trong phạm vi này.","rb-empty"));updateControls()}
async function tracks(){const select=$("trackGrade");if(!select)return;const j=await api("/listening/tracks");trackData=j.tracks||[];const prior=select.value;select.replaceChildren(new Option("Tất cả",""));for(const grade of [...new Set(trackData.map(t=>Number(t.grade)))].filter(Number.isFinite).sort((a,b)=>a-b))select.add(new Option("Lớp "+grade,String(grade)));if([...select.options].some(o=>o.value===prior))select.value=prior;renderTracks()}
async function health(){const j=await api("/health");$("healthJson").textContent=JSON.stringify(j,null,2);const div=$("healthRows"),s=j.summary||{};$("healthSummary").replaceChildren(stat("Sẵn sàng",s.ready??0),stat("Đang chờ",s.standby??0),stat("Cần kiểm tra",s.degraded??0),stat("Robot kết nối",s.connected_robots??0));div.replaceChildren();for(const c of j.components||[]){const row=node("article",undefined,"rb-health-card");row.append(node("h3",c.label||c.name||c.id),chip(({ready:"Sẵn sàng",standby:"Đang chờ",degraded:"Cần kiểm tra"})[c.state]||c.state,c.state),node("p",c.detail||c.message||"","robot-muted"));if(Number.isFinite(c.latency_ms))row.append(node("p",c.latency_ms+" ms","robot-muted"));if(c.action)row.append(node("p",c.action,"rb-detail"));div.append(row)}}
let sdkPreparePending=null;
function prepareLocalSdk(){
 if(sdkPreparePending)return sdkPreparePending;
 const status=$("sdkLocalStatus");if(!status)return Promise.resolve(false);
 sdkPreparePending=(async()=>{
  status.textContent="Đang chuẩn bị SDK máy tính…";status.dataset.state="busy";
  for(let i=0;i<3;i++){
   try{const j=await api("/sdk/prepare",{});if(!j.worker_ready)throw Error("SDK chưa sẵn sàng");status.textContent="SDK máy tính sẵn sàng · chọn cách kết nối.";status.dataset.state="ready";return true}
   catch(e){if(i<2){status.textContent="Đang tự thử lại SDK…";await new Promise(resolve=>setTimeout(resolve,1000*(i+1)))}}
  }
  status.textContent="SDK máy tính chưa sẵn sàng. Kiểm tra Trạng thái Robot.";status.dataset.state="error";return false;
 })().finally(()=>{sdkPreparePending=null});return sdkPreparePending;
}
async function init(){const state=await api("/auth/session");auth.replaceChildren();content.hidden=!state.authenticated;if(state.required&&!state.authenticated){const f=node("form",undefined,"robot-row"),p=node("input");p.type="password";p.placeholder="PIN điều khiển";p.setAttribute("aria-label","PIN điều khiển");p.autocomplete="off";p.required=true;const b=node("button","Mở khóa");f.append(p,b);f.onsubmit=async e=>{e.preventDefault();try{await api("/auth/login",{pin:p.value});p.value="";await init()}catch(e){message(e.message,"error")}};auth.append(node("h2","Xác thực điều khiển"),f);return}
 if(state.required)auth.append(button("Đăng xuất",async()=>{await api("/auth/logout",{});await init()}));if(page==="system")await health();else if(page==="connect")await Promise.all([refresh(),prepareLocalSdk()]);else await refresh();if(page==="control")await queue();if(page==="listening"&&$("trackGrade"))await tracks();updateControls()}
form("connectForm",async()=>{message("Đang khởi động SDK Worker và kết nối robot...","busy");await api("/connect",{ip:$("robotIp").value.trim(),name:$("robotName").value.trim()});await refresh();return "Đã cập nhật kết nối."});
let selectedBLE=null,wifiNetworks=[];
function fillLanRow(row,r){
 const {info}=deviceInfo(r);const state=r.connected?"Đã kết nối SDK":r.sdk_ready?(r.verified?"Đã xác minh SDK":"SDK robot sẵn sàng"):"Đã thấy robot · SDK chưa phản hồi";
 row.replaceChildren(info,chip(state,r.connected?"ready":r.sdk_ready?"ready":"standby"));
 if(!r.connected&&r.sdk_ready)row.append(button("Kết nối SDK",async()=>{message("Đang kết nối qua Alpha Mini SDK…","busy");const result=await api("/connect",{ip:r.address||r.ip,name:r.name||"Alpha Mini"});if(!result.connected)throw Error("SDK chưa xác nhận kết nối.");await refresh();return "Đã kết nối SDK với "+(r.name||r.ip)+"."},""));
 else if(!r.connected&&(r.address||r.ip))row.append(button("Thử lại SDK",async()=>{
  const checked=await api("/sdk/probe",{ip:r.address||r.ip});const updated={...r,sdk_ready:checked.sdk_ready===true,connected:checked.connected===true,verified:checked.connected===true};fillLanRow(row,updated);
  if(updated.connected)await refresh();return checked.message||(updated.sdk_ready?"SDK robot đã phản hồi. Chọn Kết nối SDK.":"Robot đã có mạng nhưng SDK chưa phản hồi. Mở chế độ SDK trên robot rồi thử lại.");
 }));
}
async function scanLAN(preferred=null){
 message("Đang tìm robot trên mạng LAN…","busy");
 const div=$("lanDevices");if(div){div.replaceChildren(node("p","Đang tìm robot trên mạng…","rb-empty"));refreshConnectPager("lanDevices",true)}let j;try{j=await api("/discover",{})}catch(e){if(div)div.replaceChildren(node("p","Không quét được mạng. Thử lại hoặc nhập IP.","rb-empty"));throw e}const rows=j.robots||[];
 if(div){
  div.replaceChildren();
  for(const r of rows){
   const row=node("div",undefined,"robot-item");fillLanRow(row,r);div.append(row);
  }
  if(!rows.length)div.append(node("p","Không phát hiện robot trực tuyến. Kiểm tra cùng Wi-Fi, chế độ robot hoặc nhập IP thủ công.","rb-empty"));
 }
 refreshConnectPager("lanDevices",true);
  if(preferred&&div){
   const matches=preferred.ip?rows.filter(r=>(r.address||r.ip)===preferred.ip):preferred.name?rows.filter(r=>String(r.name||"").toLowerCase()===String(preferred.name).toLowerCase()):[];
   if(matches.length===1&&!matches[0].sdk_ready&&!matches[0].connected){const r=matches[0],row=div.querySelectorAll(":scope > .robot-item")[rows.indexOf(r)];try{const checked=await api("/sdk/probe",{ip:r.address||r.ip});fillLanRow(row,{...r,sdk_ready:checked.sdk_ready===true,connected:checked.connected===true,verified:checked.connected===true});}catch(e){/* Explicit retry remains available. */}}
  }
  await refresh();return rows.length?"Phát hiện "+rows.length+" ứng viên robot trên LAN.":"Không phát hiện robot trên LAN.";
}
bind("discover",scanLAN);
function selectBLE(d){
 selectedBLE=d;wifiNetworks=[];setBleStage(2);$("bleSelected").textContent=(d.name||"Alpha Mini")+" · "+d.address;
 $("robotWifiForm").hidden=true;$("robotWifiPassword").value="";$("wifiResult").textContent="Quét mạng Wi-Fi mà robot nhìn thấy.";
 return "Đã chọn robot "+d.name+".";
}
bind("bleScan",async()=>{
 message("Đang quét quảng bá BLE…","busy");
 selectedBLE=null;wifiNetworks=[];setBleStage(1);$("robotWifiForm").hidden=true;$("robotWifiPassword").value="";$("bleDevices").replaceChildren(node("p","Đang tìm thiết bị…","rb-empty"));refreshConnectPager("bleDevices",true);
 const div=$("bleDevices");let j;try{j=await api("/bluetooth/scan",{})}catch(e){div.replaceChildren(node("p","Không quét được Bluetooth. Kiểm tra thiết bị và thử lại.","rb-empty"));throw e}const rows=(j.devices||[]).filter(d=>d.alpha_mini_candidate&&d.address);
 div.replaceChildren(node("p",rows.length?rows.length+" ứng viên Alpha Mini":"Không thấy Alpha Mini qua BLE. Bật chế độ thiết lập mạng trên robot và thử lại."));
 for(const d of rows){const row=node("div",undefined,"robot-item"),info=node("div",undefined,"rb-item-info");info.append(node("strong",d.name||"Alpha Mini"),node("span",d.address+(Number.isFinite(d.rssi)?" · "+d.rssi+" dBm":""),"robot-muted"));row.append(info,button("Chọn robot",()=>selectBLE(d)));div.append(row)}
 refreshConnectPager("bleDevices",true);return rows.length?"Đã tìm thấy "+rows.length+" ứng viên Alpha Mini.":"Không tìm thấy Alpha Mini qua BLE.";
});
bind("robotWifiScan",async()=>{
 if(!selectedBLE)throw Error("Chọn robot BLE trước.");
 $("robotWifiForm").hidden=true;$("robotWifiPassword").value="";$("wifiResult").textContent="Đang yêu cầu robot quét Wi-Fi…";
 message("Đang thiết lập phiên BLE và lấy danh sách Wi-Fi từ robot…","busy");
 let j;try{j=await api("/bluetooth/wifi/scan",{address:selectedBLE.address})}catch(e){$("wifiResult").textContent="Không quét được Wi-Fi. Thử lại.";throw e}
 if(!j.ok){$("wifiResult").textContent=j.error||"Không quét được Wi-Fi.";throw Error($("wifiResult").textContent)}
 wifiNetworks=j.networks||[];const select=$("robotWifiNetwork");select.replaceChildren(new Option("Chọn mạng Wi-Fi",""));
 wifiNetworks.forEach((n,i)=>select.add(new Option(n.ssid+(n.current?" (đang kết nối)":"")+" · "+n.bssid+(n.level!=null?" · "+n.level+" dBm":""),String(i))));
 $("robotWifiForm").hidden=false;$("wifiResult").textContent="Chọn Wi-Fi cùng mạng với máy tính.";
 return "Robot tìm thấy "+wifiNetworks.length+" điểm truy cập Wi-Fi.";
});
form("robotWifiForm",async()=>{
 if(!selectedBLE||$("robotWifiNetwork").value==="")throw Error("Chọn Wi-Fi trước.");
 const n=wifiNetworks[Number($("robotWifiNetwork").value)];if(!n)throw Error("Mạng Wi-Fi không hợp lệ.");
 const p=$("robotWifiPassword"),password=p.value;p.value="";
 message("Đang gửi cấu hình qua BLE và chờ robot xác nhận Wi-Fi…","busy");
 $("wifiResult").textContent="Đang thiết lập Wi-Fi cho robot. Có thể mất vài phút.";
 let j;try{j=await api("/bluetooth/wifi/config",{address:selectedBLE.address,ssid:n.ssid,bssid:n.bssid,password})}catch(e){$("wifiResult").textContent="Chưa xác nhận thiết lập Wi-Fi. Kiểm tra lại rồi thử.";throw e}
 if(!j.ok){$("wifiResult").textContent=j.error||"Robot chưa xác nhận Wi-Fi.";throw Error($("wifiResult").textContent)}
 $("wifiResult").textContent=j.wifi_link_connected===true?"Robot đã xác nhận kết nối Wi-Fi.":j.verified_by_lan?"Đã tìm thấy robot trên mạng Wi-Fi.":"Robot đã nhận cấu hình; cần quét LAN để xác minh.";
 if(j.ip){$("robotIp").value=j.ip;$("robotName").value=selectedBLE.name||"Alpha Mini"}
 $("bleLanStatus").textContent=$("wifiResult").textContent;setBleStage(3);setConnectMode("lan");await scanLAN({ip:j.ip||"",name:selectedBLE.name||""});return "Đã xử lý Wi-Fi. Kiểm tra trạng thái SDK ở kết quả LAN.";
});
bind("bleBack",()=>{selectedBLE=null;wifiNetworks=[];$("robotWifiPassword").value="";$("robotWifiForm").hidden=true;setBleStage(1);return "Chọn lại robot Bluetooth."});
 bind("bleStartOver",()=>{selectedBLE=null;wifiNetworks=[];$("robotWifiPassword").value="";$("robotWifiForm").hidden=true;$("bleDevices").replaceChildren();refreshConnectPager("bleDevices",true);setBleStage(1);return "Sẵn sàng thiết lập robot khác."});
 bind("bleGoLan",()=>{setConnectMode("lan",true);return "Kiểm tra danh sách robot trên LAN."});
 bind("refreshRobots",async()=>{if(page==="connect")await Promise.all([refresh(),prepareLocalSdk()]);else await refresh();if(page==="listening"&&$("trackGrade"))await tracks()});bind("healthRefresh",health);

for(const [id,path,label] of [
 ["systemFuseki","/dependencies/fuseki/prepare","Fuseki"],
 ["systemOllama","/dependencies/ollama/prepare","Ollama"],
]){
 bind(id,async()=>{await api(path,{});await health();return label+" sẵn sàng."});
}
root.querySelectorAll("[data-direction]").forEach(b=>b.onclick=()=>run(()=>cmd({direction:b.dataset.direction,step:1})));
form("ttsForm",()=>cmd({text:$("ttsText").value.trim()}));bind("stopTts",()=>cmd({command:"stop_tts"}));bind("stopMove",()=>cmd({command:"stop"}));form("actionForm",()=>cmd({action:$("actionName").value}));
form("volumeForm",async()=>{for(const id of selected())await api("/robots/"+encodeURIComponent(id)+"/volume",{volume:Number($("volumeValue").value)});return "Đã gửi yêu cầu chỉnh âm lượng."});
if($("volumeValue"))$("volumeValue").oninput=()=>{$("volumeOutput").textContent=$("volumeValue").value+"%"};if($("trackGrade"))$("trackGrade").onchange=renderTracks;
bind("queueRefresh",queue);bind("queuePause",async()=>{await api("/queue/pause",{});await queue()});bind("queueResume",async()=>{await api("/queue/resume",{});await queue()});
init().catch(e=>message(e.message,"error"));
})();

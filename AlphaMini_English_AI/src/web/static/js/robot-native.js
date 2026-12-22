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
function form(id,fn){if($(id))$(id).onsubmit=e=>{e.preventDefault();run(fn)}}
async function run(fn){if(busy)return;busy=true;root.setAttribute("aria-busy","true");message("Đang xử lý…","busy");try{const msg=await fn();message(typeof msg==="string"?msg:"Đã cập nhật.")}catch(e){message(e.message,"error");if(e.message.includes("PIN"))try{await init()}catch{}}finally{busy=false;root.removeAttribute("aria-busy");updateControls()}}
function targets(){return [...root.querySelectorAll("[name=robotTarget]:checked")].map(x=>x.value)}
function selected(){const ids=targets();if(!ids.length)throw Error("Chọn ít nhất một robot đã kết nối");return ids}
function updateControls(){const none=!targets().length;root.querySelectorAll("[data-direction],#stopMove,#stopTts,#ttsForm button,#actionForm button,#volumeForm button,[data-play-track]").forEach(b=>b.disabled=busy||none)}
function deviceInfo(r){const connected=r.connected===true,info=node("div",undefined,"rb-item-info");info.append(node("strong",r.name||"Alpha Mini"),node("span",r.address||r.ip||"Chưa có IP","robot-muted"));return {connected,info}}
function renderRobots(rows){lastRows=rows;const list=$("robotList"),target=$("robotTargets"),prior=new Set(targets());if(list)list.replaceChildren();if(target)target.replaceChildren();
 const summary=$("connectionSummary");if(summary){const count=rows.filter(r=>r.connected===true).length;summary.replaceChildren(stat("Thiết bị",rows.length),stat("Đã kết nối",count),stat("Chưa kết nối",rows.length-count))}
 for(const r of rows){const id=r.robot_id;if(!id)continue;
 if(list){const {connected,info}=deviceInfo(r),row=node("div",undefined,"robot-item");row.append(info,chip(connected?"Đã kết nối SDK":r.online===false?"Đã lưu · chưa thấy online":r.sdk_ready?"LAN sẵn sàng":"Chưa kết nối",connected?"ready":"standby"),button(connected?"Ngắt kết nối":"Kết nối",async()=>{if(connected)await api("/robots/"+encodeURIComponent(id)+"/disconnect",{});else {message("Đang khởi động SDK Worker và kết nối robot...","busy");await api("/connect",{ip:r.address||r.ip,name:r.name||"Alpha Mini"});}await refresh();return connected?"Đã gửi yêu cầu ngắt kết nối.":"Đã cập nhật kết nối."},connected?"secondary":""));list.append(row)}
 if(target){const {connected,info}=deviceInfo(r),l=node("label",undefined,"robot-item rb-target"),input=node("input");input.type="checkbox";input.name="robotTarget";input.value=id;input.disabled=!connected;input.checked=connected&&prior.has(id);input.addEventListener("change",updateControls);l.append(input,info,chip(connected?"Đã kết nối":"Chưa kết nối",connected?"ready":"standby"));target.append(l)}}
 if(!rows.length){if(list)list.append(node("p","Chưa phát hiện robot. Quét LAN hoặc nhập địa chỉ IP.","rb-empty"));if(target)target.append(node("p","Chưa có robot. Vào Kết nối Robot trước.","rb-empty"))}updateControls()}
async function refresh(){const j=await api("/robots");renderRobots(j.robots||[]);if(page==="control"){const a=await api("/actions"),select=$("actionName"),prior=select.value;select.replaceChildren(new Option("Chọn hành động SDK",""));for(const x of a.actions||[]){const v=typeof x==="string"?x:x.name||x.action_name;if(v)select.add(new Option(v,v))}if([...select.options].some(o=>o.value===prior))select.value=prior}}
async function cmd(data){const result=await api("/command",{robot_ids:selected(),...data});if(!result.ok)throw Error("Robot chưa xác nhận lệnh");await queue();return "Đã gửi lệnh điều khiển."}
async function queue(){if(!$("queueRows"))return;const q=await api("/queue"),div=$("queueRows");div.replaceChildren(chip((q.paused?"Đang tạm dừng":"Sẵn sàng")+" · "+(q.pending_count||0)+" lệnh chờ",q.paused?"degraded":"ready"));if(q.running)div.append(node("p","Đang chạy: "+(q.running.action_name||""),"rb-detail"));for(const x of q.pending||[]){const r=node("div",undefined,"robot-item");r.append(node("strong",x.action_name||"Hành động","rb-item-info"),button("Xóa",async()=>{await api("/queue/remove",{sequence:x.sequence});await queue()}));div.append(r)}if(!q.running&&!(q.pending||[]).length)div.append(node("p","Không có hành động đang chờ.","rb-empty"))}
function renderTracks(){const grade=$("trackGrade").value,items=trackData.filter(t=>!grade||String(t.grade)===grade),div=$("trackRows");div.replaceChildren();$("trackSummary").textContent=items.filter(t=>t.available).length+"/"+items.length+" bài có file âm thanh.";for(const t of items){const row=node("article",undefined,"rb-track");row.append(chip("Lớp "+t.grade,"standby"),node("h3",t.name),chip(t.available?"Sẵn sàng phát":"Chưa có MP3",t.available?"ready":"standby"));if(t.available){const a=node("audio");a.controls=true;a.preload="none";a.src="/api/robot/listening/preview/"+encodeURIComponent(t.track_id);const b=button("Phát trên robot",async()=>{for(const id of selected())await api("/robots/"+encodeURIComponent(id)+"/listening/play",{track_id:t.track_id});return "Đã gửi yêu cầu phát audio."},"");b.dataset.playTrack="true";row.append(a,b)}else row.append(node("p","Chưa có tệp âm thanh trong thư viện.","robot-muted"));div.append(row)}if(!items.length)div.append(node("p","Không có bài nghe trong phạm vi này.","rb-empty"));updateControls()}
async function tracks(){const j=await api("/listening/tracks");trackData=j.tracks||[];const select=$("trackGrade"),prior=select.value;select.replaceChildren(new Option("Tất cả",""));for(const grade of [...new Set(trackData.map(t=>Number(t.grade)))].filter(Number.isFinite).sort((a,b)=>a-b))select.add(new Option("Lớp "+grade,String(grade)));if([...select.options].some(o=>o.value===prior))select.value=prior;renderTracks()}
async function health(){const j=await api("/health");$("healthJson").textContent=JSON.stringify(j,null,2);const div=$("healthRows"),s=j.summary||{};$("healthSummary").replaceChildren(stat("Sẵn sàng",s.ready??0),stat("Đang chờ",s.standby??0),stat("Cần kiểm tra",s.degraded??0),stat("Robot kết nối",s.connected_robots??0));div.replaceChildren();for(const c of j.components||[]){const row=node("article",undefined,"rb-health-card");row.append(node("h3",c.label||c.name||c.id),chip(({ready:"Sẵn sàng",standby:"Đang chờ",degraded:"Cần kiểm tra"})[c.state]||c.state,c.state),node("p",c.detail||c.message||"","robot-muted"));if(Number.isFinite(c.latency_ms))row.append(node("p",c.latency_ms+" ms","robot-muted"));if(c.action)row.append(node("p",c.action,"rb-detail"));div.append(row)}}
async function init(){const state=await api("/auth/session");auth.replaceChildren();content.hidden=!state.authenticated;if(state.required&&!state.authenticated){const f=node("form",undefined,"robot-row"),p=node("input");p.type="password";p.placeholder="PIN điều khiển";p.setAttribute("aria-label","PIN điều khiển");p.autocomplete="off";p.required=true;const b=node("button","Mở khóa");f.append(p,b);f.onsubmit=async e=>{e.preventDefault();try{await api("/auth/login",{pin:p.value});p.value="";await init()}catch(e){message(e.message,"error")}};auth.append(node("h2","Xác thực điều khiển"),f);return}
 if(state.required)auth.append(button("Đăng xuất",async()=>{await api("/auth/logout",{});await init()}));if(page==="system")await health();else await refresh();if(page==="control")await queue();if(page==="listening")await tracks();updateControls()}
form("connectForm",async()=>{message("Đang khởi động SDK Worker và kết nối robot...","busy");await api("/connect",{ip:$("robotIp").value.trim(),name:$("robotName").value.trim()});await refresh();return "Đã cập nhật kết nối."});
let selectedBLE=null,wifiNetworks=[];
async function scanLAN(){
 message("Đang tìm robot trên mạng LAN…","busy");
 const j=await api("/discover",{}),rows=j.robots||[],div=$("lanDevices");
 if(div){
  div.replaceChildren();
  for(const r of rows){
   const {info}=deviceInfo(r),row=node("div",undefined,"robot-item");
   const state=r.connected?"Đã kết nối SDK":r.sdk_ready?(r.verified?"Đã xác minh SDK":"TCP 8800 sẵn sàng"):"Chưa mở cổng SDK";
   row.append(info,chip(state,r.connected?"ready":"standby"));
   if(!r.connected&&r.sdk_ready)row.append(button("Kết nối SDK",async()=>{message("Đang kết nối qua Alpha Mini SDK…","busy");const result=await api("/connect",{ip:r.address||r.ip,name:r.name||"Alpha Mini"});if(!result.connected)throw Error("SDK chưa xác nhận kết nối.");await refresh();return "Đã kết nối SDK với "+(r.name||r.ip)+"."},""));
   div.append(row);
  }
  if(!rows.length)div.append(node("p","Không phát hiện robot trực tuyến. Kiểm tra cùng Wi-Fi, chế độ robot hoặc nhập IP thủ công.","rb-empty"));
 }
 await refresh();return rows.length?"Phát hiện "+rows.length+" ứng viên robot trên LAN.":"Không phát hiện robot trên LAN.";
}
bind("discover",scanLAN);
function selectBLE(d){
 selectedBLE=d;wifiNetworks=[];$("wifiSetup").hidden=false;$("bleSelected").textContent=(d.name||"Alpha Mini")+" · "+d.address;
 $("robotWifiForm").hidden=true;$("robotWifiPassword").value="";$("wifiResult").textContent="Quét mạng Wi-Fi mà robot nhìn thấy.";
 return "Đã chọn robot "+d.name+".";
}
bind("bleScan",async()=>{
 message("Đang quét quảng bá BLE…","busy");
 selectedBLE=null;wifiNetworks=[];$("wifiSetup").hidden=true;$("robotWifiForm").hidden=true;$("robotWifiPassword").value="";
 const j=await api("/bluetooth/scan",{}),div=$("bleDevices"),rows=(j.devices||[]).filter(d=>d.alpha_mini_candidate&&d.address);
 div.replaceChildren(node("p",rows.length?rows.length+" ứng viên Alpha Mini":"Không thấy Alpha Mini qua BLE. Bật chế độ thiết lập mạng trên robot và thử lại."));
 for(const d of rows){const row=node("div",undefined,"robot-item"),info=node("div",undefined,"rb-item-info");info.append(node("strong",d.name||"Alpha Mini"),node("span",d.address+(Number.isFinite(d.rssi)?" · "+d.rssi+" dBm":""),"robot-muted"));row.append(info,button("Chọn robot",()=>selectBLE(d)));div.append(row)}
 return rows.length?"Đã tìm thấy "+rows.length+" ứng viên Alpha Mini.":"Không tìm thấy Alpha Mini qua BLE.";
});
bind("robotWifiScan",async()=>{
 if(!selectedBLE)throw Error("Chọn robot BLE trước.");
 $("robotWifiForm").hidden=true;$("robotWifiPassword").value="";$("wifiResult").textContent="Đang yêu cầu robot quét Wi-Fi…";
 message("Đang thiết lập phiên BLE và lấy danh sách Wi-Fi từ robot…","busy");
 const j=await api("/bluetooth/wifi/scan",{address:selectedBLE.address});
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
 const j=await api("/bluetooth/wifi/config",{address:selectedBLE.address,ssid:n.ssid,bssid:n.bssid,password});
 if(!j.ok){$("wifiResult").textContent=j.error||"Robot chưa xác nhận Wi-Fi.";throw Error($("wifiResult").textContent)}
 $("wifiResult").textContent=j.wifi_link_connected===true?"Robot đã xác nhận kết nối Wi-Fi.":j.verified_by_lan?"Đã tìm thấy robot trên mạng Wi-Fi.":"Robot đã nhận cấu hình; cần quét LAN để xác minh.";
 if(j.ip){$("robotIp").value=j.ip;$("robotName").value=selectedBLE.name||"Alpha Mini"}
 await scanLAN();return "Đã xử lý thiết lập Wi-Fi. Chọn Kết nối SDK ở kết quả LAN.";
});
bind("refreshRobots",async()=>{await refresh();if(page==="listening")await tracks()});bind("healthRefresh",health);
root.querySelectorAll("[data-direction]").forEach(b=>b.onclick=()=>run(()=>cmd({direction:b.dataset.direction,step:1})));
form("ttsForm",()=>cmd({text:$("ttsText").value.trim()}));bind("stopTts",()=>cmd({command:"stop_tts"}));bind("stopMove",()=>cmd({command:"stop"}));form("actionForm",()=>cmd({action:$("actionName").value}));
form("volumeForm",async()=>{for(const id of selected())await api("/robots/"+encodeURIComponent(id)+"/volume",{volume:Number($("volumeValue").value)});return "Đã gửi yêu cầu chỉnh âm lượng."});
if($("volumeValue"))$("volumeValue").oninput=()=>{$("volumeOutput").textContent=$("volumeValue").value+"%"};if($("trackGrade"))$("trackGrade").onchange=renderTracks;
bind("queueRefresh",queue);bind("queuePause",async()=>{await api("/queue/pause",{});await queue()});bind("queueResume",async()=>{await api("/queue/resume",{});await queue()});
init().catch(e=>message(e.message,"error"));
})();
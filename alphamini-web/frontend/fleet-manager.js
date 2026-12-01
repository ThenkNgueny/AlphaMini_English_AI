/* Fleet Manager V4 — running in the existing index.html script scope.
 * All SDK actions use existing authenticated Bridge routes.
 * Never sends commands without user action. Two concurrent worker requests max.
 * This module is injected by tools/apply_premium_ui.py; it replaces the
 * legacy render/scan/connect/bulk functions without duplicating handlers.
 */
const fleetOp = {
  filter: "all",
  query: "",
  inProgress: false,
  scanning: false,
  perRobot: new Map(),
  scanned: new Map(),
  results: [],
  lastSync: null,
  lastError: "",
  progress: {completed: 0, total: 0, ok: 0, failed: 0},
};
const fleetOperationConcurrency = 2;
const fleetScanCacheMs = 75000;

function fleetAddress(r) {
  return String(r?.ip || r?.address || "").trim().slice(0, 255);
}
function fleetKey(r) {
  return String(r?.robot_id || "ip:" + fleetAddress(r));
}
function fleetCanonical(raw) {
  const byIp = new Map();
  for (const item of Array.isArray(raw) ? raw : []) {
    if (!item || typeof item !== "object") continue;
    const ip = fleetAddress(item);
    if (!ip) continue;
    const row = {...item, ip, alpha_mini: item.alpha_mini === true};
    if (!isOnlineFleetRobot(row)) continue;
    const previous = byIp.get(ip);
    if (!previous || (!!row.connected && !previous.connected)
      || (!!row.robot_id && !previous.robot_id)
      || (row.connected === previous.connected && !previous.robot_id && row.robot_id)) {
      byIp.set(ip, row);
    }
  }
  return [...byIp.values()].sort((a,b)=>
    Number(!!b.connected)-Number(!!a.connected) ||
    String(a.name||a.ip).localeCompare(String(b.name||b.ip),"vi") ||
    a.ip.localeCompare(b.ip));
}
function fleetCurrentRows() {
  return fleetCanonical(fleet);
}
function fleetVisibleRows() {
  return fleetCurrentRows().filter(r => {
    if (fleetOp.filter === "connected" && !r.connected) return false;
    if (fleetOp.filter === "available" && !!r.connected) return false;
    const term = fleetOp.query.trim().toLocaleLowerCase("vi");
    if (!term) return true;
    return [r.name,r.ip,r.address,r.robot_id].some(v=>
      String(v||"").toLocaleLowerCase("vi").includes(term));
  });
}
function fleetNode(tag, className, value) {
  const el = document.createElement(tag);
  if (className) el.className=className;
  if (value !== undefined) el.textContent=String(value);
  return el;
}
function fleetSet(id,value) {
  const element = $(id);
  if (element) element.textContent=String(value);
}
function fleetReport(text,kind="") {
  const el=$("fleetOperationStatus");
  if (el) {
    el.textContent=String(text || "");
    el.className=kind==="error"?"fleet-v4-error":"";
  }
}
function fleetDrawResults() {
  const container=$("fleetBatchResult");
  if (!container) return;
  const results=fleetOp.results.slice(-18);
  container.hidden=results.length===0;
  container.replaceChildren();
  for (const result of results) {
    container.append(fleetNode("div",
      "fleet-v4-result-row "+(result.ok?"success":"error"),
      (result.ok?"✓ ":"✕ ")+String(result.name||"AlphaMini").slice(0,100)+
      " — "+String(result.message||"").slice(0,180)));
  }
}
function fleetUpdateToolbar() {
  const visible=fleetVisibleRows();
  const canonical=fleetCurrentRows();
  const valid=new Set(canonical.map(fleetKey));
  selectedIds=new Set([...selectedIds].filter(id=>valid.has(id)));
  fleetSet("fleetVisibleCount",canonical.length);
  fleetSet("fleetConnectedCount",canonical.filter(r=>r.connected===true).length);
  fleetSet("fleetAvailableCount",canonical.filter(r=>!r.connected).length);
  fleetSet("selectedCount",selectedIds.size);
  fleetSet("fleetLastSync",fleetOp.lastSync ?
    "Đồng bộ "+new Date(fleetOp.lastSync).toLocaleTimeString("vi-VN") :
    "Chưa xác minh danh sách robot");
  const selected=canonical.filter(r=>selectedIds.has(fleetKey(r)));
  const waiting=selected.filter(r=>!r.connected).length;
  const connected=selected.length-waiting;
  const isBusy=fleetOp.inProgress||fleetOp.scanning;
  const connect=$("connectSelected"),disconnect=$("disconnectSelected");
  if (connect) {
    connect.disabled=isBusy||!waiting;
    if (!connect.classList.contains("loading"))
      connect.textContent=waiting?"Kết nối "+waiting+" robot":"Kết nối đã chọn";
  }
  if (disconnect) {
    disconnect.disabled=isBusy||!connected;
    if (!disconnect.classList.contains("loading"))
      disconnect.textContent=connected?"Ngắt "+connected+" robot":"Ngắt kết nối đã chọn";
  }
  for (const key of ["selectAll","clear","wifiScan","connectIp"]) {
    const button=$(key);
    if (button) button.disabled=isBusy ||
      (key==="selectAll"&&!visible.length) ||
      (key==="clear"&&!selectedIds.size);
  }
  $("fleetFilterGroup")?.querySelectorAll("[data-fleet-filter]").forEach(button=>{
    const active=button.dataset.fleetFilter===fleetOp.filter;
    button.classList.toggle("active",active);
    button.setAttribute("aria-pressed",String(active));
  });
}
function fleetSetProgress() {
  const wrapper=$("fleetProgressWrap");
  if (!wrapper) return;
  const state=fleetOp.progress;
  wrapper.hidden=!fleetOp.inProgress && state.total===0;
  fleetSet("fleetProgressTitle",fleetOp.inProgress?"Đang xử lý kết nối SDK…":
    "Hoàn tất thao tác hàng loạt");
  fleetSet("fleetProgressCount",state.completed+"/"+state.total+
    " · "+state.ok+" thành công · "+state.failed+" lỗi");
  const bar=$("fleetProgress");
  if (bar) {bar.max=Math.max(1,state.total);bar.value=state.completed}
}
function fleetHealth(r) {
  const state=String(r?.health_state||"").toUpperCase();
  if (state==="RECONNECTING") return {kind:"lost",label:"Đang khôi phục"};
  if (state==="DEGRADED") return {kind:"lost",label:"Kết nối hạn chế"};
  if (r.connected) return {kind:"ok",label:"SDK đã kết nối"};
  if (r.online||r.sdk_ready) return {kind:"",label:"Trên LAN"};
  return {kind:"",label:"Đã phát hiện"};
}
function renderFleet() {
  const all=fleetCurrentRows();
  fleet=all;
  const rows=fleetVisibleRows();
  const container=$("fleet");
  if (!container) return;
  container.replaceChildren();
  if (!rows.length) {
    const empty=fleetNode("div","empty");
    empty.append(
      fleetNode("strong","",all.length?"Không có robot khớp bộ lọc":
        "Chưa phát hiện AlphaMini nào đang online"),
      fleetNode("span","",all.length?
        "Thử xóa tìm kiếm hoặc chuyển về bộ lọc Tất cả.":
        "Nhấn Quét lại LAN để tìm robot đang bật và cùng mạng Wi-Fi. Thiết bị offline không hiển thị.")
    );
    container.append(empty);
    fleetUpdateToolbar();
    return;
  }
  for (const r of rows) {
    const id=fleetKey(r);
    const action=fleetOp.perRobot.get(id);
    const pending=action?.state==="pending";
    const row=fleetNode("div","robot"+
      (selectedIds.has(id)?" selected":"")+(pending?" fleet-pending":""));
    const checkboxLabel=fleetNode("label","");
    const checkbox=document.createElement("input");
    checkbox.type="checkbox";
    checkbox.checked=selectedIds.has(id);
    checkbox.disabled=fleetOp.inProgress;
    checkbox.setAttribute("aria-label","Chọn "+String(r.name||r.ip).slice(0,100));
    checkbox.addEventListener("change",()=>{
      checkbox.checked?selectedIds.add(id):selectedIds.delete(id);
      row.classList.toggle("selected",checkbox.checked);
      fleetUpdateToolbar();
    });
    checkboxLabel.append(checkbox);
    const avatar=fleetNode("div","roboticon","◈");
    avatar.setAttribute("aria-hidden","true");
    const core=fleetNode("div","robotmain");
    core.append(fleetNode("strong","",String(r.name||"AlphaMini").slice(0,100)));
    const methods=Array.isArray(r.discovery_method)?r.discovery_method.filter(x=>
      String(x).toLowerCase()!=="ble").slice(0,3):[];
    const transport=methods.join(" · ")||String(r.discovery||"LAN");
    const info=[r.ip,transport];
    if (r.connected && r.worker_port) info.push("SDK Worker "+r.worker_port);
    const latency=Number(r.latency_ms);
    if (r.connected && Number.isFinite(latency) && latency>=0)
      info.push(Math.round(latency)+" ms");
    core.append(fleetNode("span","",info.filter(Boolean).join(" · ")));
    const state=fleetHealth(r);
    const chip=fleetNode("span","chip "+(pending?"":state.kind),
      pending?(action.connect?"Đang kết nối…":"Đang ngắt…"):state.label);
    const button=fleetNode("button","btn "+(r.connected?"":"primary"),
      pending?"Đang xử lý…":r.connected?"Ngắt kết nối":"Kết nối");
    button.type="button";
    button.disabled=fleetOp.inProgress || fleetOp.scanning || pending ||
      (r.connected&&!r.robot_id);
    button.setAttribute("aria-label",
      (r.connected?"Ngắt kết nối ":"Kết nối ")+String(r.name||r.ip).slice(0,100));
    button.addEventListener("click",()=>fleetOperateOne(r));
    row.append(checkboxLabel,avatar,core,chip,button);
    if (action && (action.state==="error" || action.state==="success")) {
      row.append(fleetNode("div","fleet-row-note "+(action.state==="error"?"error":""),
        action.message));
    }
    container.append(row);
  }
  fleetUpdateToolbar();
}
async function refreshFleetState() {
  if (fleetSyncInFlight || fleetOp.inProgress) return fleet;
  fleetSyncInFlight=true;
  try {
    const response=await api("/api/robots",{},6500);
    if (!Array.isArray(response.robots)) throw Error("API trả danh sách robot không hợp lệ");
    const server=response.robots.map(r=>({
      ...r,ip:fleetAddress(r),alpha_mini:r.alpha_mini===true
    }));
    const serverIps=new Set(server.map(fleetAddress));
    const now=Date.now();
    const cached=[];
    for (const [ip,entry] of fleetOp.scanned) {
      if (now-entry.time>fleetScanCacheMs || serverIps.has(ip)) {
        fleetOp.scanned.delete(ip);continue;
      }
      if (isOnlineFleetRobot(entry.robot)) cached.push(entry.robot);
    }
    fleet=fleetCanonical([...server,...cached]);
    fleetOp.lastSync=Date.now();
    fleetOp.lastError="";
    renderFleet();
    updateConnectionBadge();
    // Preserve the verified per-robot batch result until the next user action.
    // Otherwise the automatic 15-second poll hides partial failures instantly.
    if (!fleetOp.scanning && fleetOp.results.length===0)
      fleetReport(fleet.length?
        "Phát hiện "+fleet.length+" robot đang online; "+
        fleet.filter(r=>r.connected).length+" robot đã kết nối SDK.":
        "Chưa có robot online. Nhấn Quét lại LAN hoặc kiểm tra Wi-Fi của robot.");
    return fleet;
  } catch(error) {
    fleetOp.lastError=String(error.message||error).slice(0,160);
    fleetReport("Không thể đồng bộ trạng thái robot: "+fleetOp.lastError+
      ". Danh sách hiển thị có thể đã cũ.","error");
    fleetUpdateToolbar();
    return fleet;
  } finally {
    fleetSyncInFlight=false;
  }
}
async function scanWifi() {
  if (fleetOp.scanning || fleetOp.inProgress) return;
  fleetOp.scanning=true;
  busy("wifiScan",true,"Đang quét LAN…");
  fleetReport("Đang tìm AlphaMini trên LAN. Chỉ robot đang online mới được hiển thị.");
  $("error").textContent="";
  fleetUpdateToolbar();
  try {
    let response;
    try {response=await api("/api/discovery/combined",post({}),60000)}
    catch(error) {
      if (!String(error.message||"").includes("404")) throw error;
      const lan=await api("/api/lan/scan",post({}),60000);
      response={devices:(lan.devices||[]).filter(x=>x.alpha_mini===true)};
    }
    const scanned=Array.isArray(response.devices)?response.devices:[];
    const now=Date.now();
    let count=0;
    for (const raw of scanned) {
      if (!raw || raw.alpha_mini!==true || !fleetAddress(raw)) continue;
      const methods=Array.isArray(raw.discovery_method)?raw.discovery_method:["lan"];
      const robot={...raw,ip:fleetAddress(raw),alpha_mini:true,
        status:raw.status||"discovered",discovery_method:methods};
      if (!isOnlineFleetRobot(robot)) continue;
      fleetOp.scanned.set(robot.ip,{robot,time:now});
      count++;
    }
    await refreshFleetState();
    const actual=fleetCurrentRows().length;
    const message=actual?
      "Đã tìm thấy "+actual+" AlphaMini trên LAN ("+count+" phản hồi trong lần quét). Chọn robot để kết nối SDK.":
      "Không phát hiện AlphaMini online. Kiểm tra robot đã bật, cùng Wi-Fi và mạng không chặn mDNS/TCP.";
    fleetReport(message);
    $("error").className="error success";
    $("error").textContent=message;
  } catch(error) {
    const message=error.name==="AbortError"?
      "Quét LAN quá thời gian cho phép.":
      "Không thể quét LAN: "+String(error.message||error).slice(0,140);
    fleetReport(message,"error");
    $("error").className="error";
    $("error").textContent=message;
  } finally {
    fleetOp.scanning=false;
    busy("wifiScan",false);
    renderFleet();
  }
}
function fleetPath(id,command) {
  const segment=String(id||"");
  // Backend currently identifies robots by the literal path segment, so do
  // not percent-encode ':'; reject slashes or other unsafe delimiters.
  if (!/^[a-zA-Z0-9._:-]{1,150}$/.test(segment))
    throw Error("ID robot không hợp lệ, hãy quét lại LAN.");
  return "/api/robots/"+segment+"/"+command;
}
async function fleetCommand(r,connect) {
  const ip=fleetAddress(r);
  if (!ip) throw Error("Thiếu địa chỉ IP robot.");
  let response;
  if (connect && !r.robot_id) {
    response=await api("/api/robots/connect-ip",post({
      ip,port:r.port||8800,name:r.name||"AlphaMini"
    }),100000);
  } else {
    if (!r.robot_id) throw Error("Chưa nhận được ID robot để ngắt kết nối.");
    response=await api(fleetPath(r.robot_id,connect?"connect":"disconnect"),
      post({}),connect?100000:30000);
  }
  if (connect && response.connected!==true)
    throw Error(String(response.error||"SDK không xác nhận kết nối.").slice(0,180));
  if (!connect && response.ok!==true)
    throw Error(String(response.error||"SDK chưa xác nhận ngắt kết nối.").slice(0,180));
  return response;
}
async function fleetOperateOne(r) {
  if (fleetOp.inProgress || fleetOp.scanning) return;
  const connect=!r.connected;
  const id=fleetKey(r);
  fleetOp.inProgress=true;
  fleetOp.perRobot.set(id,{state:"pending",connect,message:""});
  fleetOp.results=[];
  fleetDrawResults();
  renderFleet();
  try {
    await fleetCommand(r,connect);
    const message=connect?
      "SDK đã xác nhận kết nối.":"Đã ngắt phiên SDK.";
    fleetOp.perRobot.set(id,{state:"success",connect,message});
    fleetOp.results.push({name:r.name||r.ip,ok:true,message});
    selectedIds.delete(id);
    notifyFleetChanged();
    fleetReport((r.name||r.ip)+": "+message);
  } catch(error) {
    const message=String(error.message||error).slice(0,180);
    fleetOp.perRobot.set(id,{state:"error",connect,message});
    fleetOp.results.push({name:r.name||r.ip,ok:false,message});
    fleetReport((r.name||r.ip)+": "+message,"error");
    $("error").textContent=(r.name||r.ip)+": "+message;
  } finally {
    fleetOp.inProgress=false;
    fleetDrawResults();
    await refreshFleetState();
    renderFleet();
  }
}
async function connectByIpAddress(ip,port) {
  const existing=fleetCurrentRows().find(r=>fleetAddress(r)===ip);
  if (existing && existing.connected) {
    fleetReport("Robot "+ip+" đã kết nối SDK.");
    return;
  }
  return fleetOperateOne(existing||{ip,port,alpha_mini:true,name:"AlphaMini"});
}
async function connectByIp() {
  if (fleetOp.inProgress || fleetOp.scanning) return;
  const ip=String($("manualIp")?.value||"").trim();
  const portText=String($("manualPort")?.value||"").trim();
  const octets=ip.split(".");
  if (octets.length!==4 || octets.some(x=>!/^(0|[1-9][0-9]{0,2})$/.test(x) ||
      Number(x)>255)) {
    const message="Hãy nhập địa chỉ IPv4 hợp lệ của AlphaMini.";
    fleetReport(message,"error");
    $("error").textContent=message;
    return;
  }
  if (portText && (!/^[0-9]+$/.test(portText) ||
      Number(portText)<1 || Number(portText)>65535)) {
    const message="Port TCP phải nằm trong khoảng 1–65535.";
    fleetReport(message,"error");
    $("error").textContent=message;
    return;
  }
  $("error").textContent="";
  await connectByIpAddress(ip,portText?Number(portText):undefined);
}
async function toggleRobot(id) {
  const robot=fleetCurrentRows().find(r=>r.robot_id===id);
  if (!robot) {
    fleetReport("Robot không còn online; hãy quét lại LAN.","error");
    return;
  }
  return fleetOperateOne(robot);
}
async function bulk(connect) {
  if (fleetOp.inProgress || fleetOp.scanning) return;
  const targets=fleetCurrentRows().filter(r=>
    selectedIds.has(fleetKey(r)) && !!r.ip && !!r.connected!==connect);
  if (!targets.length) {
    fleetReport(connect?
      "Không có robot chưa kết nối trong danh sách đã chọn.":
      "Không có robot đang kết nối trong danh sách đã chọn.");
    return;
  }
  if (!connect && targets.length>1 &&
      !window.confirm("Ngắt kết nối SDK của "+targets.length+
        " robot đã chọn? Các tác vụ đang chạy có thể bị gián đoạn.")) return;
  fleetOp.inProgress=true;
  fleetOp.progress={completed:0,total:targets.length,ok:0,failed:0};
  fleetOp.results=[];
  fleetDrawResults();
  fleetSetProgress();
  fleetReport((connect?"Kết nối":"Ngắt kết nối")+" "+targets.length+
    " robot, tối đa "+fleetOperationConcurrency+" kết nối xử lý cùng lúc.");
  renderFleet();
  let next=0;
  const worker=async()=>{
    while (next<targets.length) {
      const r=targets[next++];
      const id=fleetKey(r);
      fleetOp.perRobot.set(id,{state:"pending",connect,message:""});
      renderFleet();
      try {
        await fleetCommand(r,connect);
        const message=connect?"SDK xác nhận kết nối":"SDK xác nhận ngắt kết nối";
        fleetOp.perRobot.set(id,{state:"success",connect,message});
        fleetOp.results.push({name:r.name||r.ip,ok:true,message});
        fleetOp.progress.ok++;
        selectedIds.delete(id);
      } catch(error) {
        const message=String(error.message||error).slice(0,180);
        fleetOp.perRobot.set(id,{state:"error",connect,message});
        fleetOp.results.push({name:r.name||r.ip,ok:false,message});
        fleetOp.progress.failed++;
        selectedIds.add(id);
      } finally {
        fleetOp.progress.completed++;
        fleetSetProgress();
        fleetDrawResults();
        renderFleet();
      }
    }
  };
  try {
    await Promise.all(Array.from({length:Math.min(fleetOperationConcurrency,targets.length)},
      ()=>worker()));
    notifyFleetChanged();
    const results=fleetOp.progress;
    fleetReport("Hoàn tất "+results.completed+"/"+results.total+" robot: "+
      results.ok+" thành công, "+results.failed+
      " lỗi. Robot lỗi vẫn được chọn để thử lại.",results.failed?"error":"");
    $("error").className=results.failed?"error warn":"error success";
    $("error").textContent=results.failed?
      results.failed+" robot kết nối thất bại; xem chi tiết ngay bên trên.":"";
  } finally {
    fleetOp.inProgress=false;
    fleetSetProgress();
    await refreshFleetState();
    renderFleet();
  }
}
// Only the visible, online subset is selected by "Chọn tất cả".
(function initializeFleetFilters(){
  const query=$("fleetSearch");
  if (query) query.addEventListener("input",()=>{
    fleetOp.query=String(query.value||"").slice(0,120);
    renderFleet();
  });
  $("fleetFilterGroup")?.querySelectorAll("[data-fleet-filter]").forEach(button=>{
    button.addEventListener("click",()=>{
      fleetOp.filter=button.dataset.fleetFilter||"all";
      renderFleet();
    });
  });
  fleetUpdateToolbar();
})();

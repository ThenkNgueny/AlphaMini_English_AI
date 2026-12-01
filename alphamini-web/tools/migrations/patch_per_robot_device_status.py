from pathlib import Path
import shutil, time
root=Path(r'D:\KB\english-robot-rag\alphamini-web')
archive=root/'archive'/'snapshots'/'per-robot-device-status-20261001'
archive.mkdir(parents=True,exist_ok=True)
for rel in ['frontend/control.html','backend/bridge.py','backend/workers/windows_alpha_worker.py']:
    src=root/rel; dst=archive/rel; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,dst)

# Worker: unknown volume must stay unknown until restored/set for this worker/robot.
wp=root/'backend/workers/windows_alpha_worker.py'
w=wp.read_text(encoding='utf-8')
old='    "volume": 50,\n'
if old not in w: old='    "volume": 50,\r\n'
if old not in w: raise SystemExit('worker volume init marker missing')
w=w.replace(old, old.replace('50','None'),1)
wp.write_text(w,encoding='utf-8',newline='')

# Bridge: per-robot battery cache + strict BLE association, richer status payload.
bp=root/'backend/bridge.py'
b=bp.read_text(encoding='utf-8')
b=b.replace('''                volume = robot.get("volume")\n                battery = None\n                battery_source = None\n                battery_status = None\n''','''                volume = robot.get("volume")\n                battery = robot.get("battery")\n                battery_source = robot.get("battery_source")\n                battery_status = robot.get("battery_status")\n                battery_updated_at = robot.get("battery_updated_at")\n''',1)
old_scan='''                    if not ble_address:\n                        try:\n                            ble_scan = worker_ble_request("/api/scan", "POST", {}, timeout=6)\n                            candidates = [d for d in (ble_scan.get("devices") or []) if d.get("alpha_mini_candidate")]\n                            if len(candidates) == 1:\n                                ble_address = str(candidates[0].get("address") or candidates[0].get("mac") or "").strip()\n                                if ble_address:\n                                    with _state_lock:\n                                        if rid in robots: robots[rid]["ble_address"] = ble_address\n                        except Exception:\n                            pass\n'''
if old_scan not in b: raise SystemExit('BLE scan fallback marker missing')
b=b.replace(old_scan,'''                    # Never guess a BLE identity when multiple LAN robots exist.\n                    # A battery fallback is allowed only when this robot already has an\n                    # explicit BLE/MAC identity bound to its own fleet record.\n''',1)
b=b.replace('''                            robots[rid]["battery_updated_at"] = time.time()\n                return self._json(200, {"ok": True, "robot_id": rid, "volume": volume, "battery": battery, "battery_source": battery_source, "battery_status": battery_status})\n''','''                            battery_updated_at = time.time()\n                            robots[rid]["battery_updated_at"] = battery_updated_at\n                return self._json(200, {\n                    "ok": True,\n                    "robot_id": rid,\n                    "name": robot.get("name") or "Alpha Mini",\n                    "ip": robot.get("ip") or robot.get("address"),\n                    "worker_port": slot.get("port") if slot else robot.get("worker_port"),\n                    "volume": volume,\n                    "volume_known": volume is not None,\n                    "battery": battery,\n                    "battery_source": battery_source,\n                    "battery_status": battery_status,\n                    "battery_updated_at": battery_updated_at,\n                })\n''',1)
bp.write_text(b,encoding='utf-8',newline='')

# Frontend: replace shared device control with per-robot cards.
fp=root/'frontend/control.html'
h=fp.read_text(encoding='utf-8')
start=h.find('<div id="deviceStatusCard"')
if start < 0: raise SystemExit('deviceStatusCard start missing')
lang=h.find('Robot language',start)
if lang < 0: raise SystemExit('Robot language marker missing')
next_block=h.rfind('<div style="margin-top:14px',start,lang)
if next_block < 0: raise SystemExit('next settings block missing')
new_block='''<div class="device-fleet-wrap"><div class="device-fleet-head"><div><b>Pin & âm lượng từng robot</b><small>Mỗi robot dùng đúng worker/session riêng</small></div><button id="refreshDeviceFleet" class="btn" type="button">Làm mới pin</button></div><div id="deviceFleetStatus" class="device-fleet"><div class="device-empty">Chưa có robot kết nối.</div></div></div>'''
h=h[:start]+new_block+h[next_block:]

css='''\n<style>\n.device-fleet-wrap{margin-top:14px;padding:13px;border:1px solid var(--line);border-radius:14px;background:var(--surface2)}\n.device-fleet-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}.device-fleet-head b{display:block;font-size:11px}.device-fleet-head small{display:block;margin-top:2px;color:var(--muted);font-size:8px}.device-fleet{display:grid;gap:9px}.device-card{padding:11px;border:1px solid #dfe6ef;border-radius:13px;background:#fff}.device-card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}.device-card-name{min-width:0}.device-card-name b{display:block;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.device-card-name small{display:block;margin-top:2px;color:var(--muted);font-size:8px}.battery-pill{flex:0 0 auto;min-width:52px;text-align:center;border:1px solid #cfe7dc;border-radius:999px;padding:5px 8px;background:#f2fbf7;color:var(--green);font-size:10px;font-weight:850}.battery-pill.low{border-color:#f0d4ad;background:#fff8ed;color:var(--amber)}.battery-pill.empty{border-color:var(--line);background:#f7f9fc;color:var(--muted)}.battery-track{height:5px;margin-top:8px;border-radius:99px;background:#edf1f5;overflow:hidden}.battery-track i{display:block;height:100%;width:0;border-radius:inherit;background:var(--green);transition:width .25s ease}.device-volume{display:grid;grid-template-columns:34px minmax(0,1fr) 34px 42px;align-items:center;gap:7px;margin-top:10px}.device-volume .btn{padding:7px 0}.device-volume input{width:100%;accent-color:var(--blue)}.device-volume-value{text-align:right;color:var(--blue2);font-size:9px;font-weight:850}.device-meta{display:flex;justify-content:space-between;gap:10px;margin-top:7px;color:var(--muted);font-size:8px}.device-meta span:last-child{text-align:right}.device-empty{padding:14px;text-align:center;border:1px dashed #d5dde8;border-radius:11px;color:var(--muted);font-size:9px}.device-card.busy{opacity:.72}.device-card.error{border-color:#f0c8d0}.device-status-ok{color:var(--green)}.device-status-error{color:var(--red)}@media(max-width:600px){.device-volume{grid-template-columns:32px minmax(0,1fr) 32px}.device-volume-value{grid-column:2;text-align:center}.device-meta{display:block}.device-meta span{display:block;margin-top:3px}.device-meta span:last-child{text-align:left}}\n</style>\n'''
if '</head>' not in h: raise SystemExit('head end missing')
h=h.replace('</head>',css+'</head>',1)

lines=h.splitlines(keepends=True)
# Insert state vars after main let line.
for i,line in enumerate(lines):
    if line.startswith('let connectedRobots='):
        lines.insert(i+1,'const deviceStatusByRobot=new Map();let deviceStatusRefreshInFlight=false;\n')
        break
else: raise SystemExit('main state line missing')
# loadRobots: render cards and refresh all, independent of selected broadcast targets.
for i,line in enumerate(lines):
    if line.startswith('async function loadRobots()'):
        line=line.replace('renderTargets();setState(connectedRobots.length,bleOnline);refreshDeviceStatus().catch(()=>{});','renderTargets();renderDeviceFleet();setState(connectedRobots.length,bleOnline);refreshDeviceStatus().catch(()=>{});')
        lines[i]=line
        break
else: raise SystemExit('loadRobots missing')

fleet_js='''function deviceBatteryValue(value){if(value===null||value===undefined||value===""||!Number.isFinite(Number(value)))return null;return Math.max(0,Math.min(100,Math.round(Number(value))))}\nfunction deviceVolumeValue(value){if(value===null||value===undefined||value===""||!Number.isFinite(Number(value)))return null;return Math.max(0,Math.min(100,Math.round(Number(value))))}\nfunction renderDeviceFleet(){const el=$("deviceFleetStatus");if(!el)return;if(!connectedRobots.length){el.innerHTML='<div class="device-empty">Chưa có robot kết nối.</div>';return}el.innerHTML=connectedRobots.map(robot=>{const state=deviceStatusByRobot.get(robot.robot_id)||{};const battery=deviceBatteryValue(state.battery??robot.battery);const volume=deviceVolumeValue(state.volume??robot.volume);const busy=!!state.busy;const err=state.error||'';const batteryText=battery==null?'--%':battery+'%';const volumeText=volume==null?'--':volume+'%';const sliderValue=volume==null?50:volume;const statusText=busy?'Đang đọc trạng thái…':err?err:(state.loaded?'Đã đồng bộ riêng robot này':'Chờ đồng bộ');const source=state.battery_source||robot.battery_source||'';return `<div class="device-card ${busy?'busy':''} ${err?'error':''}" data-device-card="${esc(robot.robot_id)}"><div class="device-card-top"><div class="device-card-name"><b>${esc(robot.name||'Alpha Mini')}</b><small>${esc(robot.ip||robot.address||'')} · worker ${esc(state.worker_port??robot.worker_port??'-')}</small></div><span class="battery-pill ${battery==null?'empty':battery<=20?'low':''}">${batteryText}</span></div><div class="battery-track"><i style="width:${battery==null?0:battery}%"></i></div><div class="device-volume"><button class="btn" type="button" data-volume-step="-5" data-robot-id="${esc(robot.robot_id)}">−</button><input type="range" min="0" max="100" step="5" value="${sliderValue}" data-volume-range="${esc(robot.robot_id)}" aria-label="Âm lượng ${esc(robot.name||'Alpha Mini')}"><button class="btn" type="button" data-volume-step="5" data-robot-id="${esc(robot.robot_id)}">+</button><span class="device-volume-value" data-volume-label="${esc(robot.robot_id)}">${volumeText}</span></div><div class="device-meta"><span>Pin${state.battery_status?' · '+esc(state.battery_status):''}${source?' · '+esc(source):''}</span><span class="${err?'device-status-error':'device-status-ok'}">${esc(statusText)}</span></div></div>`}).join('')}\nasync function refreshDeviceStatus(force=false){if(deviceStatusRefreshInFlight&&!force)return;deviceStatusRefreshInFlight=true;const current=[...connectedRobots];current.forEach(robot=>deviceStatusByRobot.set(robot.robot_id,{...(deviceStatusByRobot.get(robot.robot_id)||{}),busy:true,error:''}));renderDeviceFleet();try{await Promise.allSettled(current.map(async robot=>{try{const d=await api(`/api/robots/${encodeURIComponent(robot.robot_id)}/device-status`,{},30000);const next={...d,busy:false,loaded:true,error:''};deviceStatusByRobot.set(robot.robot_id,next);if(d.battery!=null)robot.battery=d.battery;if(d.battery_source)robot.battery_source=d.battery_source;if(d.volume!=null)robot.volume=d.volume}catch(e){deviceStatusByRobot.set(robot.robot_id,{...(deviceStatusByRobot.get(robot.robot_id)||{}),busy:false,loaded:true,error:e.message||'Không đọc được trạng thái'})}}))}finally{const live=new Set(connectedRobots.map(r=>r.robot_id));for(const id of [...deviceStatusByRobot.keys()])if(!live.has(id))deviceStatusByRobot.delete(id);deviceStatusRefreshInFlight=false;renderDeviceFleet()}}\nasync function setRobotVolumeFor(robotId,value){const robot=connectedRobots.find(r=>r.robot_id===robotId);if(!robot)return;const v=Math.max(0,Math.min(100,Math.round(Number(value))));const previous=deviceStatusByRobot.get(robotId)||{};deviceStatusByRobot.set(robotId,{...previous,volume:v,busy:true,error:''});robot.volume=v;renderDeviceFleet();try{const d=await api(`/api/robots/${encodeURIComponent(robotId)}/volume`,post({volume:v}),12000);if(!d.ok)throw Error(d.error||'Đặt âm lượng thất bại');deviceStatusByRobot.set(robotId,{...deviceStatusByRobot.get(robotId),volume:v,busy:false,loaded:true,error:''})}catch(e){deviceStatusByRobot.set(robotId,{...deviceStatusByRobot.get(robotId),busy:false,error:e.message||'Đặt âm lượng thất bại'})}finally{renderDeviceFleet()}}\nfunction bindDeviceFleetControls(){const el=$("deviceFleetStatus");if(!el)return;el.addEventListener('input',e=>{const id=e.target?.dataset?.volumeRange;if(!id)return;const label=el.querySelector(`[data-volume-label="${CSS.escape(id)}"]`);if(label)label.textContent=Math.round(Number(e.target.value))+'%'});el.addEventListener('change',e=>{const id=e.target?.dataset?.volumeRange;if(id)setRobotVolumeFor(id,e.target.value)});el.addEventListener('click',e=>{const b=e.target.closest('[data-volume-step]');if(!b)return;const id=b.dataset.robotId;const robot=connectedRobots.find(r=>r.robot_id===id);const state=deviceStatusByRobot.get(id)||{};const current=deviceVolumeValue(state.volume??robot?.volume);setRobotVolumeFor(id,(current==null?50:current)+Number(b.dataset.volumeStep||0))});$("refreshDeviceFleet")?.addEventListener('click',()=>refreshDeviceStatus(true))}\n'''
# Replace old two one-line functions with new multi-function block.
ri=next(i for i,l in enumerate(lines) if l.startswith('async function refreshDeviceStatus()'))
si=next(i for i,l in enumerate(lines) if l.startswith('async function setRobotVolume(value)'))
if si!=ri+1: raise SystemExit('unexpected old device function layout')
lines[ri:si+1]=[fleet_js]
# Remove legacy fixed-control event bindings and insert new binding.
for i,line in enumerate(lines):
    if "$(\"robotVolume\").addEventListener" in line:
        start_token='$("robotVolume").addEventListener("input",e=>$("volumeValue").textContent=e.target.value+"%");'
        end_token='$("volumeUp").onclick=()=>setRobotVolume(Number($("robotVolume").value)+5);'
        if start_token not in line or end_token not in line: raise SystemExit('legacy volume binding tokens missing')
        before,rest=line.split(start_token,1)
        _,after=rest.split(end_token,1)
        lines[i]=before+'bindDeviceFleetControls();'+after
        break
else: raise SystemExit('legacy event line missing')
h=''.join(lines)
fp.write_text(h,encoding='utf-8',newline='')
print('per-robot battery/volume patch applied')

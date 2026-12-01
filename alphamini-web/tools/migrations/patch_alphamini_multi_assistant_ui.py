from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend\assistant.html')
bak=p.with_name('assistant.pre-multi-robot.html')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# CSS additions.
css_anchor='.robot-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
css_add='''.robot-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.fleet-toolbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px}.fleet-toolbar .left,.fleet-toolbar .right{display:flex;align-items:center;gap:7px;flex-wrap:wrap}.fleet-summary{font-size:9px;color:var(--muted);font-weight:750}.robot-card.target{border-color:#b8a9ff;background:#f7f5ff}.robot-card.active{border-color:#91bfff;background:#eef5ff;box-shadow:0 0 0 3px rgba(22,119,255,.07)}.robot-check{width:17px;height:17px;accent-color:var(--violet);flex:0 0 auto;cursor:pointer}.robot-assistant-state{font-size:8px;font-weight:850;border:1px solid var(--line);border-radius:999px;padding:3px 6px;color:var(--muted);background:#fff;white-space:nowrap}.robot-assistant-state.running{color:var(--green);border-color:#bfe7d4;background:#f2fbf7}.robot-assistant-state.listen{color:var(--blue2);border-color:#c8dcff;background:#f2f7ff}'''
if '.fleet-toolbar{' not in s:
    if css_anchor not in s: raise SystemExit('CSS anchor missing')
    s=s.replace(css_anchor,css_add,1)

# Robot section toolbar + wording.
old='''<section class="panel"><div class="head"><div><h2>Robot giao tiếp</h2><p>Chọn đúng một Alpha Mini để chạy vòng lặp trợ lý.</p></div><span id="robotCount" class="tag">0 ONLINE</span></div><div class="body"><div id="robotList" class="robot-list"><div class="empty">Đang tải robot…</div></div></div></section>'''
# Encoding may differ, replace structurally by markers.
start=s.find('<section class="panel"><div class="head"><div><h2>Robot giao')
if start<0: raise SystemExit('robot section start missing')
end=s.find('</section>',start)+len('</section>')
new='''<section class="panel"><div class="head"><div><h2>Robot giao tiếp</h2><p>Chọn nhiều Alpha Mini để chạy trợ lý đồng thời. Robot viền xanh là robot đang focus để xem chi tiết.</p></div><span id="robotCount" class="tag">0 ONLINE</span></div><div class="body"><div class="fleet-toolbar"><div class="left"><span id="fleetSelected" class="fleet-summary">0 selected</span></div><div class="right"><button id="selectAllRobots" class="btn">Select all</button><button id="clearRobotSelection" class="btn">Clear</button></div></div><div id="robotList" class="robot-list"><div class="empty">Đang tải robot…</div></div></div></section>'''
s=s[:start]+new+s[end:]

# Assistant buttons become multi-robot controls.
old_actions='''<div class="assistant-actions"><button id="startAssistant" class="btn primary">Start Mini Assistant</button><button id="stopAssistant" class="btn danger">Stop</button><button id="refreshStatus" class="btn">Refresh</button></div>'''
new_actions='''<div class="assistant-actions"><button id="startAssistant" class="btn primary">Start selected</button><button id="stopAssistant" class="btn danger">Stop selected</button><button id="startAllAssistant" class="btn secondary">Start all</button><button id="stopAllAssistant" class="btn danger">Stop all</button><button id="refreshStatus" class="btn">Refresh</button></div>'''
if old_actions not in s: raise SystemExit('assistant actions marker missing')
s=s.replace(old_actions,new_actions,1)

# Replace state/robot rendering block.
old_start="let robots=[],selectedRobotId=localStorage.getItem('alpha-mini-assistant-robot')||'',config={},providers={},lastStatus={},lastTurnSeen=new Map(),transcripts=new Map(),statusInFlight=false;"
new_start="let robots=[],selectedRobotId=localStorage.getItem('alpha-mini-assistant-robot')||'',selectedRobotIds=new Set(JSON.parse(localStorage.getItem('alpha-mini-assistant-selected')||'[]')),fleetStatuses=new Map(),config={},providers={},lastStatus={},lastTurnSeen=new Map(),transcripts=new Map(),statusInFlight=false,fleetStatusInFlight=false;"
if old_start not in s: raise SystemExit('state declaration missing')
s=s.replace(old_start,new_start,1)

start=s.index('function selectedRobot(){')
end=s.index('\n\nfunction applyProvider', start)
new_block=r'''function selectedRobot(){return robots.find(r=>String(r.robot_id)===String(selectedRobotId))||null}
function selectedIds(){const valid=new Set(robots.map(r=>String(r.robot_id)));return [...selectedRobotIds].filter(id=>valid.has(String(id)))}
function persistRobotSelection(){localStorage.setItem('alpha-mini-assistant-selected',JSON.stringify(selectedIds()))}
function updateSelectionUi(){const ids=selectedIds();$('fleetSelected').textContent=ids.length+' selected / '+robots.length+' online';$('startAssistant').disabled=!ids.length;$('stopAssistant').disabled=!ids.length;$('startAllAssistant').disabled=!robots.length;$('stopAllAssistant').disabled=!robots.length}
function assistantBadge(id){const s=fleetStatuses.get(String(id))||{};const phase=String((s.assistant||{}).phase||'idle'),running=!!(s.assistant||{}).running;if(!running)return '<span class="robot-assistant-state">OFF</span>';if(phase==='waiting_wake')return '<span class="robot-assistant-state listen">LISTENING</span>';return '<span class="robot-assistant-state running">'+esc(phase.replaceAll('_',' ').toUpperCase())+'</span>'}
function renderRobots(){const el=$('robotList');$('robotCount').textContent=robots.length+' ONLINE';const valid=new Set(robots.map(r=>String(r.robot_id)));for(const id of [...selectedRobotIds])if(!valid.has(String(id)))selectedRobotIds.delete(id);if(!robots.length){el.innerHTML='<div class="empty">Chưa có Alpha Mini nào kết nối qua LAN. Hãy quay về Connection để kết nối robot.</div>';selectedRobotIds.clear();updateSelectionUi();return}if(!selectedRobot()&&robots.length){selectedRobotId=String(robots[0].robot_id);localStorage.setItem('alpha-mini-assistant-robot',selectedRobotId)}if(!selectedRobotIds.size&&selectedRobotId)selectedRobotIds.add(String(selectedRobotId));persistRobotSelection();el.innerHTML=robots.map(r=>{const rid=String(r.robot_id),focus=rid===String(selectedRobotId),target=selectedRobotIds.has(rid);return '<div class="robot-card '+(focus?'active ':'')+(target?'target':'')+'" data-robot="'+esc(rid)+'"><input class="robot-check" type="checkbox" data-robot-check="'+esc(rid)+'" '+(target?'checked':'')+' aria-label="Select '+esc(r.name||'Alpha Mini')+'"><div class="robot-icon">🤖</div><div class="robot-main"><b>'+esc(r.name||'Alpha Mini')+'</b><small>'+esc(r.ip||r.address||'')+' · worker '+esc(r.worker_port??'-')+'</small></div>'+assistantBadge(rid)+'<i class="online-dot"></i></div>'}).join('');el.querySelectorAll('[data-robot]').forEach(card=>card.onclick=e=>{if(e.target&&e.target.matches('[data-robot-check]'))return;selectedRobotId=card.dataset.robot;localStorage.setItem('alpha-mini-assistant-robot',selectedRobotId);lastStatus={};renderRobots();renderStatus({phase:'idle',running:false});refreshStatus(true)});el.querySelectorAll('[data-robot-check]').forEach(box=>box.onchange=()=>{const id=String(box.dataset.robotCheck);if(box.checked)selectedRobotIds.add(id);else selectedRobotIds.delete(id);persistRobotSelection();renderRobots()});updateSelectionUi()}
async function loadRobots(){const d=await api('/api/robots',{},7000);robots=(d.robots||[]).filter(r=>r.connected&&r.robot_id);renderRobots();await refreshFleetStatus();return robots}
async function refreshFleetStatus(){if(fleetStatusInFlight)return;fleetStatusInFlight=true;try{const d=await api('/api/assistant/fleet/status',{},7000);fleetStatuses=new Map((d.robots||[]).map(row=>[String(row.robot_id),row]));renderRobots();$('robotCount').textContent=(d.connected_count??robots.length)+' ONLINE · '+(d.running_count??0)+' AI'}catch{}finally{fleetStatusInFlight=false}}
'''
s=s[:start]+new_block+s[end:]

# renderStatus button disabling should use target selection, not focused running state.
old="$('startAssistant').disabled=running||!selectedRobot();$('stopAssistant').disabled=!running||!selectedRobot();renderConversation(s)"
new="updateSelectionUi();renderConversation(s)"
if old not in s: raise SystemExit('renderStatus buttons marker missing')
s=s.replace(old,new,1)

# Replace single-start/stop functions with fleet operations.
start=s.index('async function startAssistant(){')
end=s.index('\nfunction startEvents()', start)
new_ops=r'''async function startAssistant(){const ids=selectedIds();if(!ids.length)return;setBusy('startAssistant',true,'Starting…');$('assistantError').textContent='';try{await saveConfig();const d=await api('/api/assistant/fleet/start',post({robot_ids:ids}),30000);const failed=(d.results||[]).filter(x=>!x.ok);$('assistantError').textContent=failed.length?failed.length+' robot failed: '+failed.map(x=>x.error||x.robot_id).join(' | '):'';await refreshFleetStatus();await refreshStatus(true)}catch(e){$('assistantError').textContent=e.message}finally{setBusy('startAssistant',false);updateSelectionUi()}}
async function stopAssistant(){const ids=selectedIds();if(!ids.length)return;setBusy('stopAssistant',true,'Stopping…');try{const d=await api('/api/assistant/fleet/stop',post({robot_ids:ids}),30000);const failed=(d.results||[]).filter(x=>!x.ok);$('assistantError').textContent=failed.length?failed.length+' robot failed: '+failed.map(x=>x.error||x.robot_id).join(' | '):'';await refreshFleetStatus();await refreshStatus(true)}catch(e){$('assistantError').textContent=e.message}finally{setBusy('stopAssistant',false);updateSelectionUi()}}
async function startAllAssistant(){if(!robots.length)return;selectedRobotIds=new Set(robots.map(r=>String(r.robot_id)));persistRobotSelection();renderRobots();setBusy('startAllAssistant',true,'Starting all…');try{await saveConfig();const d=await api('/api/assistant/fleet/start',post({}),30000);const failed=(d.results||[]).filter(x=>!x.ok);$('assistantError').textContent=failed.length?failed.length+' robot failed: '+failed.map(x=>x.error||x.robot_id).join(' | '):'';await refreshFleetStatus();await refreshStatus(true)}catch(e){$('assistantError').textContent=e.message}finally{setBusy('startAllAssistant',false);updateSelectionUi()}}
async function stopAllAssistant(){setBusy('stopAllAssistant',true,'Stopping all…');try{const d=await api('/api/assistant/fleet/stop',post({}),30000);const failed=(d.results||[]).filter(x=>!x.ok);$('assistantError').textContent=failed.length?failed.length+' robot failed: '+failed.map(x=>x.error||x.robot_id).join(' | '):'';await refreshFleetStatus();await refreshStatus(true)}catch(e){$('assistantError').textContent=e.message}finally{setBusy('stopAllAssistant',false);updateSelectionUi()}}
'''
s=s[:start]+new_ops+s[end:]

# Event stream updates fleet badges and focused detail.
old="function startEvents(){try{const es=new EventSource('/api/events');es.onmessage=e=>{try{const ev=JSON.parse(e.data||'{}');if(ev.type==='assistant'&&String(ev.robot_id)===String(selectedRobotId))refreshStatus()}catch{}};window._assistantEvents=es}catch{}}"
new="function startEvents(){try{const es=new EventSource('/api/events');es.onmessage=e=>{try{const ev=JSON.parse(e.data||'{}');if(ev.type==='assistant'){refreshFleetStatus();if(String(ev.robot_id)===String(selectedRobotId))refreshStatus()}else if(ev.type==='robots'){loadRobots().catch(()=>{})}}catch{}};window._assistantEvents=es}catch{}}"
if old not in s: raise SystemExit('event stream marker missing')
s=s.replace(old,new,1)

# Button handlers + selection handlers.
old_handlers="$('startAssistant').onclick=startAssistant;\n$('stopAssistant').onclick=stopAssistant;\n$('refreshStatus').onclick=()=>refreshStatus(true);"
new_handlers="$('startAssistant').onclick=startAssistant;\n$('stopAssistant').onclick=stopAssistant;\n$('startAllAssistant').onclick=startAllAssistant;\n$('stopAllAssistant').onclick=stopAllAssistant;\n$('selectAllRobots').onclick=()=>{selectedRobotIds=new Set(robots.map(r=>String(r.robot_id)));persistRobotSelection();renderRobots()};\n$('clearRobotSelection').onclick=()=>{selectedRobotIds.clear();persistRobotSelection();renderRobots()};\n$('refreshStatus').onclick=()=>{refreshFleetStatus();refreshStatus(true)};"
if old_handlers not in s: raise SystemExit('button handlers marker missing')
s=s.replace(old_handlers,new_handlers,1)

# Refresh fleet status frequently enough for multiple robots.
s=s.replace("setInterval(()=>{if(lastStatus.running)refreshStatus();else if(selectedRobot())refreshStatus()},1400);","setInterval(()=>{if(lastStatus.running)refreshStatus();else if(selectedRobot())refreshStatus();refreshFleetStatus()},1800);",1)

p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)

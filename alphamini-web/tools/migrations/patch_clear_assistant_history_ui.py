from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\frontend\assistant.html')
bak=p.with_name('assistant.pre-clear-history.html')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Header tools styling.
old='.head h2{font-size:14px;margin:0}.head p{color:var(--muted);font-size:10px;margin:3px 0 0}.tag{'
new='.head h2{font-size:14px;margin:0}.head p{color:var(--muted);font-size:10px;margin:3px 0 0}.head-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}.head-tools .btn{padding:7px 10px;font-size:9px}.tag{'
if old not in s: raise SystemExit('head css marker missing')
s=s.replace(old,new,1)

# Conversation panel: add clear button next to TURN badge.
old='<span id="turnCount" class="tag">0 TURN</span></div><div class="body"><div id="conversation" class="monitor">'
new='<div class="head-tools"><span id="turnCount" class="tag">0 TURN</span><button id="clearHistory" class="btn danger" type="button">X&#243;a l&#7883;ch s&#7917;</button></div></div><div class="body"><div id="conversation" class="monitor">'
if old not in s: raise SystemExit('turnCount markup marker missing')
s=s.replace(old,new,1)

# Disable clear when no focused robot.
old="function updateSelectionUi(){const ids=selectedIds();$('fleetSelected').textContent=ids.length+' selected / '+robots.length+' online';$('startAssistant').disabled=!ids.length;$('stopAssistant').disabled=!ids.length;$('startAllAssistant').disabled=!robots.length;$('stopAllAssistant').disabled=!robots.length}"
new="function updateSelectionUi(){const ids=selectedIds();$('fleetSelected').textContent=ids.length+' selected / '+robots.length+' online';$('startAssistant').disabled=!ids.length;$('stopAssistant').disabled=!ids.length;$('startAllAssistant').disabled=!robots.length;$('stopAllAssistant').disabled=!robots.length;if($('clearHistory'))$('clearHistory').disabled=!selectedRobot()}"
if old not in s: raise SystemExit('updateSelectionUi marker missing')
s=s.replace(old,new,1)

# Add clear function before startAssistant.
marker='async function startAssistant(){'
if 'async function clearAssistantHistory()' not in s:
    helper=r'''async function clearAssistantHistory(){
    const robot=selectedRobot();
    if(!robot)return;
    const rid=String(robot.robot_id);
    if(!confirm('\u0058\u00f3\u0061 \u0074\u006f\u00e0\u006e \u0062\u1ed9 \u006c\u1ecb\u0063\u0068 \u0073\u1eed \u0068\u1ed9\u0069 \u0074\u0068\u006f\u1ea1\u0069 \u0063\u1ee7\u0061 \u0072\u006f\u0062\u006f\u0074 \u0111\u0061\u006e\u0067 \u0063\u0068\u1ecd\u006e\u003f'))return;
    setBusy('clearHistory',true,'Clearing...');
    try{
        const d=await api('/api/robots/'+encodeURIComponent(rid)+'/assistant/history/clear',post({}),10000);
        transcripts.delete(rid);
        lastTurnSeen.set(rid,0);
        lastStatus=d.assistant||{...lastStatus,turn_count:0,last_user_text:'',last_reply:'',last_heard:''};
        renderStatus(lastStatus);
    }catch(e){
        $('assistantError').textContent=e.message;
    }finally{
        setBusy('clearHistory',false);
        updateSelectionUi();
    }
}

'''
    if marker not in s: raise SystemExit('startAssistant marker missing')
    s=s.replace(marker,helper+marker,1)

# Bind button.
marker="$('refreshStatus').onclick=()=>{refreshFleetStatus();refreshStatus(true)};"
if "$('clearHistory').onclick=clearAssistantHistory;" not in s:
    repl="$('clearHistory').onclick=clearAssistantHistory;\n"+marker
    if marker not in s: raise SystemExit('refreshStatus bind marker missing')
    s=s.replace(marker,repl,1)

p.write_text(s,encoding='utf-8',newline='\n')
print('FRONTEND_PATCHED',p)
print('BACKUP',bak)

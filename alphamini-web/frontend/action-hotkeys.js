/* AlphaMini Studio — user-assigned action shortcuts.
 * Keyboard shortcuts are OFF until explicitly enabled. Keys only activate
 * actions on the connected robot IDs currently selected in Control.
 * No robot actions on loading, capture, form editing, dialog, or hidden tabs.
 */
(() => {
  "use strict";
  const $hk = id => document.getElementById(id);
  if (!$hk("hkManager")) return;
  const storageKey = "alphamini:action-hotkeys:v1";
  const maxBindings = 40;
  const reserved = new Set(["KeyW","KeyA","KeyS","KeyD"]);
  const validCode = code =>
    /^(Key[A-Z]|Digit[0-9]|Numpad[0-9])$/.test(String(code||""))
      && !reserved.has(code);
  const normalCode = code => String(code||"").replace(/^Numpad([0-9])$/,"Digit$1");
  const keyLabel = code => normalCode(code).replace(/^Key/,"").replace(/^Digit/,"");
  // Remote desktops sometimes omit physical code. Only fall back if code is
  // missing: physical WASD must remain reserved on every keyboard layout.
  const keyCode = event => {
    const code=normalCode(event.code);
    if(code && code!=="Unidentified")return code;
    const key=String(event.key||"");
    if(/^[a-z]$/i.test(key))return "Key"+key.toUpperCase();
    if(/^[0-9]$/.test(key))return "Digit"+key;
    return code;
  };
  const state = {
    enabled:false, bindings:[], capturing:false,
    busy:false, lastSent:0, catalogCount:0,
  };
  const status=(message,kind="")=>{
    const el=$hk("hkMessage");
    if(el) {el.textContent=String(message);el.className="hk-message "+kind}
  };
  const make=(tag,className,text)=>{
    const el=document.createElement(tag);
    if(className)el.className=className;
    if(text!==undefined)el.textContent=String(text);
    return el;
  };
  const liveActions=()=>{
    try{
      if(typeof mergedActions!=="function")return [];
      const acts=mergedActions();
      return Array.isArray(acts)?acts.filter(a=>a&&typeof a.command==="string"&&a.command.length<180):[];
    }catch(_){return []}
  };
  const knownCommand=command=>liveActions().find(a=>a.command===command);
  const previewActions=()=>{
    const items=liveActions();
    const found=new Set(items.map(a=>a.command));
    // The built-in quick-action list is known to the Control screen but
    // still must be confirmed by the robot action catalog before dispatch.
    if(typeof quickActions!=="undefined" && Array.isArray(quickActions)){
      for(const command of quickActions){
        if(typeof command!=="string"||found.has(command))continue;
        items.push({command,display_name:
          (typeof quickActionLabels!=="undefined" && quickActionLabels[command])||command,
          category:"Thông dụng · cần robot xác minh",unverified:true});
        found.add(command);
      }
    }
    return items;
  };
  function validateBindings(raw){
    const assigned=new Set(),actions=new Set(),out=[];
    if(!Array.isArray(raw))return out;
    for(const item of raw.slice(0,160)){
      if(!item||typeof item.command!=="string"||item.command.length>150||
          !item.command.trim()||!validCode(item.key))continue;
      const code=normalCode(item.key);
      if(assigned.has(code)||actions.has(item.command))continue;
      out.push({command:item.command,key:code});
      assigned.add(code);actions.add(item.command);
      if(out.length>=maxBindings)break;
    }
    return out;
  }
  function load(){
    try{
      const raw=JSON.parse(localStorage.getItem(storageKey)||"null");
      if(raw&&raw.version===1){
        state.enabled=raw.enabled===true;
        state.bindings=validateBindings(raw.bindings);
      }
    }catch(_){state.enabled=false;state.bindings=[]}
  }
  function persist(){
    try{
      localStorage.setItem(storageKey,JSON.stringify({
        version:1,enabled:state.enabled,bindings:state.bindings
      }));
      return true;
    }catch(_){
      status("Trình duyệt chặn bộ nhớ cục bộ: phím sẽ chỉ tồn tại đến khi tải lại trang.","error");
      return false;
    }
  }
  function renderBadges(){
    const grid=$hk("actionGrid");
    if(!grid)return;
    for(const button of grid.querySelectorAll("button[data-action]")){
      const command=button.dataset.action;
      const binding=state.bindings.find(entry=>entry.command===command);
      let badge=button.querySelector(".hk-shortcut-tag");
      if(binding){
        const label=keyLabel(binding.key);
        if(!badge){
          badge=make("kbd","hk-shortcut-tag",label);
          badge.setAttribute("aria-label","Phím tắt "+label);
          button.append(badge);
        }else if(badge.textContent!==label)badge.textContent=label;
      } else if(badge)badge.remove();
    }
  }
  function updateSelection(){
    const selected=$hk("hkActionSelect").value;
    $hk("hkCapture").disabled=!selected;
    if(state.capturing){
      $hk("hkCapture").textContent="Nhấn phím… (Esc để hủy)";
      return;
    }
    const current=state.bindings.find(x=>x.command===selected);
    $hk("hkCapture").textContent=current?
      "Đổi phím "+keyLabel(current.key):"⌨ Nhấn để gán phím";
  }
  function refreshCatalog(){
    const select=$hk("hkActionSelect"),filter=$hk("hkActionFilter");
    if(!select)return;
    const previous=select.value;
    const search=String(filter?.value||"").trim().toLocaleLowerCase("vi");
    const actions=previewActions().filter(a=>
      !search||[a.command,a.display_name,a.category].some(x=>
        String(x||"").toLocaleLowerCase("vi").includes(search)));
    const fragment=document.createDocumentFragment();
    if(!actions.length){
      const option=make("option","",
        search?"Không tìm thấy action tương ứng":"Chưa tải được danh sách hành động");
      option.value="";fragment.append(option);
    }else{
      for(const action of actions.slice(0,550)){
        const option=make("option","",
          String(action.display_name||action.command).slice(0,90)+
          (action.unverified?" (chưa xác minh)":"")+
          " · "+String(action.command).slice(0,80));
        option.value=action.command;
        fragment.append(option);
      }
    }
    select.replaceChildren(fragment);
    const choices=[...select.options].map(x=>x.value);
    if(choices.includes(previous))select.value=previous;
    else if(choices.includes(state.lastChoice))select.value=state.lastChoice;
    state.catalogCount=actions.length;
    updateSelection();
  }
  function renderList(){
    const box=$hk("hkBindingList"),count=$hk("hkSummaryCount");
    count.textContent=state.bindings.length+" phím đã gán · "+(state.enabled?"ĐANG BẬT":"ĐANG TẮT");
    $hk("hkEnabled").checked=state.enabled;
    $hk("hkEnabledLabel").textContent=state.enabled?"Đang bật":"Đang tắt";
    $hk("hkClearAll").disabled=!state.bindings.length;
    box.replaceChildren();
    if(!state.bindings.length){
      box.append(make("div","hk-empty",
        "Chưa có phím tắt. Chọn hành động rồi nhấn “Gán phím”."));
    }else{
      for(const binding of state.bindings){
        const known=previewActions().find(a=>a.command===binding.command);
        const row=make("div","hk-binding");
        const key=make("kbd","hk-key",keyLabel(binding.key));
        const details=make("span","hk-binding-copy");
        details.append(make("strong","",known?.display_name||binding.command),
          make("small","",known?.unverified?
            "Chưa xác minh trên robot · "+binding.command:
            binding.command));
        const button=make("button","hk-binding-remove","×");
        button.type="button";
        button.setAttribute("aria-label","Gỡ phím tắt "+keyLabel(binding.key)+
          " khỏi "+String(known?.display_name||binding.command).slice(0,100));
        button.addEventListener("click",()=>{
          if(state.capturing)finishCapture();
          state.bindings=state.bindings.filter(x=>x.command!==binding.command);
          persist();renderList();renderBadges();
          status("Đã bỏ phím "+keyLabel(binding.key)+".","success");
        });
        row.append(key,details,button);
        box.append(row);
      }
    }
    updateSelection();
  }
  function bind(command,code){
    const value=normalCode(code);
    if(!validCode(value)){
      status("Chỉ gán chữ A–Z (trừ WASD) hoặc phím số 0–9. Không chiếm phím hệ thống.","error");
      return false;
    }
    const another=state.bindings.find(x=>x.key===value&&x.command!==command);
    if(another){
      const action=previewActions().find(x=>x.command===another.command);
      status("Phím "+keyLabel(value)+" đã gán cho “"+
        (action?.display_name||another.command)+"”. Hãy gỡ phím đó trước.","error");
      return false;
    }
    if(!state.bindings.some(x=>x.command===command)&&
        state.bindings.length>=maxBindings){
      status("Tối đa "+maxBindings+" phím. Hãy xóa một phím cũ trước.","error");
      return false;
    }
    state.bindings=state.bindings.filter(x=>x.command!==command);
    state.bindings.push({command,key:value});
    state.bindings.sort((a,b)=>a.key.localeCompare(b.key,"en"));
    // Recording a key is explicit operator intent; arm without sending any command.
    state.enabled=true;
    persist();renderList();renderBadges();
    const action=previewActions().find(x=>x.command===command);
    status("Đã gán phím "+keyLabel(value)+" → "+
      (action?.display_name||command)+". Phím tắt đã BẬT; bấm "+keyLabel(value)+" để chạy khi không gõ vào ô nhập.","success");
    return true;
  }
  function finishCapture(){
    if(!state.capturing)return;
    state.capturing=false;
    document.removeEventListener("keydown",captureKey,true);
    $hk("hkCapture").classList.remove("capturing");
    updateSelection();
  }
  function captureKey(event){
    // Authentication/dialog input has priority even if a PIN prompt appears
    // after recording started: never record digits typed into that prompt.
    if(document.hidden || document.querySelector('[aria-modal="true"]:not(.hidden)')){
      finishCapture();
      return;
    }
    // Do not steal Ctrl+L, Alt+Tab, Shift shortcuts or OS/browser bindings.
    if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey){
      status("Không dùng tổ hợp Ctrl, Alt, Shift hoặc Windows.","error");return;
    }
    // While capturing, intercept plain keys before old WASD movement handlers.
    event.preventDefault();
    event.stopImmediatePropagation?.();
    if(event.key==="Escape"){
      finishCapture();status("Đã hủy thao tác gán phím.");return;
    }
    if(event.repeat||event.isComposing)return;
    const code=keyCode(event);
    if(!validCode(code)){
      status("Phím đó được dành cho di chuyển/hệ thống. Chọn một chữ khác hoặc phím số 0–9.","error");
      return;
    }
    const command=$hk("hkActionSelect").value;
    if(!command){finishCapture();status("Chưa chọn hành động để gán.","error");return}
    if(bind(command,code))finishCapture();
  }
  function startCapture(){
    if(state.capturing){finishCapture();status("Đã hủy thao tác gán phím.");return}
    const command=$hk("hkActionSelect").value;
    if(!command){status("Chọn hành động trước khi gán phím.","error");return}
    state.lastChoice=command;
    state.capturing=true;
    $hk("hkCapture").classList.add("capturing");
    updateSelection();
    status("Nhấn một chữ cái A–Z (trừ W/A/S/D) hoặc số 0–9. Esc để hủy.");
    document.addEventListener("keydown",captureKey,true);
    $hk("hkCapture").focus();
  }
  function blocked(event){
    if(document.hidden||event.repeat||event.isComposing||state.capturing||
       !state.enabled||event.defaultPrevented||event.ctrlKey||event.altKey||
       event.metaKey||event.shiftKey)return true;
    if(document.body?.classList?.contains("studio-sidebar-open"))return true;
    const modal=document.querySelector('[aria-modal="true"]:not(.hidden)');
    if(modal)return true;
    const active=document.activeElement||event.target;
    const element=event.target;
    const isEditable=node=>{
      if(!node)return false;
      const tag=String(node.tagName||"").toUpperCase();
      // Selecting target checkboxes or clicking command buttons must not
      // disable hotkeys. Text-entry widgets and dialogs always take priority.
      if(tag==="INPUT"){
        const type=String(node.type||"text").toLowerCase();
        if(!["checkbox","radio","button"].includes(type))return true;
      }
      if(tag==="TEXTAREA"||tag==="SELECT"||node.isContentEditable)return true;
      return !!node.closest?.('[contenteditable="true"],[role="dialog"],[role="textbox"]');
    };
    return isEditable(active)||isEditable(element);
  }
  async function shortcutKey(event){
    if(blocked(event)){
      // Explain why a mapped key did not run, without intercepting input.
      const matching=state.bindings.find(x=>x.key===keyCode(event));
      if(matching&&!state.capturing&&!document.hidden&&
          !document.querySelector('[aria-modal="true"]:not(.hidden)')){
        if(!state.enabled){
          status("Phím "+keyLabel(matching.key)+" đã gán nhưng đang TẮT. Bật công tắc điều khiển phím tắt.","error");
        }else if(!event.ctrlKey&&!event.altKey&&!event.metaKey&&!event.shiftKey){
          const focused=document.activeElement||event.target;
          if(["INPUT","TEXTAREA","SELECT"].includes(String(focused?.tagName||"").toUpperCase())&&
              !["checkbox","radio","button"].includes(String(focused.type||"").toLowerCase())){
            status("Phím "+keyLabel(matching.key)+" đang bị ô nhập liệu giữ. Click ra ngoài ô tìm kiếm rồi nhấn lại.","error");
          }
        }
      }
      return;
    }
    const code=keyCode(event);
    const binding=state.bindings.find(x=>x.key===code);
    if(!binding)return;
    event.preventDefault();
    event.stopPropagation?.();
    if(state.busy||Date.now()-state.lastSent<1000)return;
    const action=knownCommand(binding.command);
    if(!action){
      status("Hành động “"+binding.command+
        "” chưa được SDK xác minh. Kết nối robot và nhấn Làm mới hành động.","error");
      return;
    }
    const targets=typeof selected==="function"?selected():[];
    if(!Array.isArray(targets)||!targets.length){
      status("Chưa chọn robot kết nối SDK. Chọn một hoặc nhiều Mini tại Fleet targets.","error");
      return;
    }
    if(typeof playAction!=="function"){
      status("Không có hàm điều khiển hành động trên trang này.","error");return;
    }
    state.busy=true;state.lastSent=Date.now();
    status("Phím "+keyLabel(code)+": đang gửi “"+
      String(action.display_name||binding.command)+"” đến "+targets.length+" robot…");
    try{
      const result=await playAction(binding.command,action.display_name||binding.command);
      // HTTP 200 is not success when /broadcast reports sent=0.
      if(!result||!Number.isFinite(Number(result.sent))||Number(result.sent)<1){
        const rejected=Error("SDK chưa xác nhận đã nhận action. Kiểm tra kết nối robot và hàng chờ.");
        rejected.notSent=true;
        throw rejected;
      }
      const sent=Number(result.sent),total=Number(result.targets)||targets.length;
      const allSent=result.ok!==false && sent>=total;
      status("Phím "+keyLabel(code)+": đã xếp “"+
        String(action.display_name||binding.command)+"” cho "+sent+"/"+total+
        " robot vào hàng chờ."+(allSent?"":" Một số robot không nhận lệnh; xem trạng thái SDK."),
        allSent?"success":"error");
    }catch(error){
      // Only retry immediately when SDK explicitly reports that nothing was sent.
      // For a network timeout, keep the cooldown: delivery may be uncertain.
      if(error.notSent===true)state.lastSent=0;
      status("Không gửi được action: "+String(error.message||error).slice(0,200),"error");
    }finally{state.busy=false}
  }
  function init(){
    load();
    refreshCatalog();
    renderList();
    renderBadges();
    $hk("hkActionSelect").addEventListener("change",()=>{
      state.lastChoice=$hk("hkActionSelect").value;
      updateSelection();
      // A focused SELECT consumes letter/number keys, preventing shortcuts.
      // Focus a non-editable control after choosing an action.
      if(state.lastChoice&&!state.capturing)$hk("hkCapture").focus();
    });
    $hk("hkActionFilter").addEventListener("input",refreshCatalog);
    $hk("hkEnabled").addEventListener("change",()=>{
      state.enabled=$hk("hkEnabled").checked;
      persist();renderList();
      status(state.enabled?"Phím tắt ĐANG BẬT: chọn robot và nhấn phím trong trang Control, bên ngoài ô nhập liệu.":
        "Phím tắt ĐANG TẮT: bật công tắc để sử dụng.",state.enabled?"success":"error");
    });
    $hk("hkCapture").addEventListener("click",startCapture);
    $hk("hkClearAll").addEventListener("click",()=>{
      if(!state.bindings.length)return;
      if(!window.confirm("Xóa tất cả "+state.bindings.length+
        " phím tắt đã gán trên trình duyệt này?"))return;
      finishCapture();state.bindings=[];
      persist();renderList();renderBadges();
      status("Đã xóa toàn bộ phím tắt.","success");
    });
    // Observe action catalog updates. The observer changes badges only when
    // necessary, so the mutation caused by a newly inserted kbd is finite.
    const grid=$hk("actionGrid");
    if(grid&&typeof MutationObserver!=="undefined"){
      const observer=new MutationObserver(()=>{
        refreshCatalog();renderBadges();
      });
      observer.observe(grid,{childList:true,subtree:true});
    }
    document.addEventListener("keydown",shortcutKey,true);
    document.addEventListener("visibilitychange",()=>{
      if(document.hidden&&state.capturing)finishCapture();
    });
    $hk("hkManager").addEventListener("toggle",()=>{
      if(!$hk("hkManager").open&&state.capturing)finishCapture();
    });
    window.AlphaHotkeys={
      refresh:()=>{refreshCatalog();renderList();renderBadges()},
      snapshot:()=>({enabled:state.enabled,
        bindings:state.bindings.map(x=>({...x})),capturing:state.capturing})
    };
  }
  init();
})();

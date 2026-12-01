/* Contract-level browser DOM simulation for action shortcut assignment.
 * Does not connect to LAN, Bluetooth, SDK, serial or physical robot.
 */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");

const els=new Map(),documentEvents=[],storage=new Map();
let fakeNow=2_000_000,targets=["robot-1","robot-2"],openModal=false;
let dispatchResponse={ok:true,sent:2,targets:2};
const invoked=[],actions=[
  {command:"say_hello_avatar",display_name:"Vẫy chào",category:"Phổ biến"},
  {command:"handshake_avatar",display_name:"Bắt tay",category:"Phổ biến"},
  {command:"bow_avatar",display_name:"Cúi chào",category:"Phổ biến"},
];
function el(tag="div") {
  const node={
    tagName:tag.toUpperCase(),className:"",textContent:"",value:"",
    type:tag==="input"?"text":"",checked:false,disabled:false,hidden:false,
    dataset:{},children:[],attrs:{},listeners:new Map(),
    classList:{
      contains(){return false},add(){},remove(){},toggle(){}
    },
    append(...children){
      for(const child of children){
        if(child.tagName==="FRAGMENT")this.children.push(...child.children);
        else this.children.push(child);
      }
    },
    replaceChildren(...children){
      this.children=[];this.append(...children);
      if(this.tagName==="SELECT")this.value=this.children.find(x=>x.value!==undefined)?.value||"";
    },
    get options(){return this.children},
    setAttribute(name,value){this.attrs[name]=String(value)},
    addEventListener(name,fn){this.listeners.set(name,fn)},
    dispatch(name,extra={}){return this.listeners.get(name)?.({target:this,...extra})},
    focus(){doc.activeElement=this},
    closest(){return null},
    querySelector(selector){
      if(selector===".hk-shortcut-tag")
        return this.children.find(x=>x.className==="hk-shortcut-tag")||null;
      return null;
    },
    querySelectorAll(selector){
      if(selector==="button[data-action]")return this.children.filter(x=>x.tagName==="BUTTON"&&x.dataset.action);
      return [];
    },
    remove(){this.removed=true}
  };
  return node;
}
const names=[
  "hkManager","hkMessage","hkActionSelect","hkActionFilter","hkCapture",
  "hkBindingList","hkSummaryCount","hkEnabled","hkEnabledLabel",
  "hkClearAll","actionGrid"
];
names.forEach(name=>els.set(name,el(
  name==="hkActionSelect"?"select":
  name==="hkActionFilter"||name==="hkEnabled"?"input":
  name==="hkCapture"||name==="hkClearAll"?"button":"div"
)));
const tile=el("button");tile.dataset.action="say_hello_avatar";
els.get("actionGrid").append(tile);
const body=el("body");
body.classList.contains=key=>false;
const doc={
  hidden:false,body,activeElement:body,
  getElementById:id=>els.get(id)||null,
  createElement:el,createDocumentFragment:()=>el("fragment"),
  querySelector:selector=>openModal?el("dialog"):null,
  addEventListener(name,fn,capture){
    documentEvents.push({name,fn,capture:!!capture});
  },
  removeEventListener(name,fn,capture){
    const at=documentEvents.findIndex(x=>x.name===name&&x.fn===fn&&x.capture===!!capture);
    if(at>=0)documentEvents.splice(at,1);
  }
};
function key(code,options={}){
  const event={
    code,key:code.startsWith("Key")?code.slice(3).toLowerCase():code,
    isComposing:false,repeat:false,ctrlKey:false,altKey:false,
    metaKey:false,shiftKey:false,target:doc.activeElement,
    defaultPrevented:false,stopped:false,
    preventDefault(){this.defaultPrevented=true},
    stopPropagation(){this.stopped=true},
    stopImmediatePropagation(){this.stopped=true},
    ...options
  };
  for(const listener of [...documentEvents]
      .filter(x=>x.name==="keydown"&&x.capture)){
    listener.fn(event);
    if(event.stopped)return event;
  }
  if(event.blockBubble)return event; // Target component consumed bubbling; capture must still work.
  for(const listener of [...documentEvents]
      .filter(x=>x.name==="keydown"&&!x.capture)){
    listener.fn(event);
    if(event.stopped)break;
  }
  return event;
}
class FakeDate extends Date{static now(){return fakeNow}}
class FakeMutationObserver{
  constructor(callback){this.callback=callback}
  observe(){}
  disconnect(){}
}
const ctx={
  console,document:doc,window:{confirm(){return true}},
  localStorage:{
    getItem:k=>storage.get(k)??null,
    setItem(k,v){storage.set(k,v)}
  },
  MutationObserver:FakeMutationObserver,Date:FakeDate,
  Map,Set,Array,Number,String,JSON,Object,
  mergedActions:()=>actions,
  quickActions:["say_hello_avatar","handshake_avatar","bow_avatar"],
  quickActionLabels:{
    say_hello_avatar:"Vẫy chào",handshake_avatar:"Bắt tay",
    bow_avatar:"Cúi chào"
  },
  selected:()=>targets.slice(),
  async playAction(command,label){
    invoked.push({command,label,targets:targets.slice()});
    if(dispatchResponse instanceof Error)throw dispatchResponse;
    return dispatchResponse;
  }
};
vm.createContext(ctx);
const js=fs.readFileSync(path.join(__dirname,"../../frontend/action-hotkeys.js"),"utf8");
vm.runInContext(js,ctx,{filename:"action-hotkeys.js"});
const ctl=ctx.window.AlphaHotkeys;
const state=()=>ctl.snapshot();
const select=els.get("hkActionSelect");
function choose(command){select.value=command;select.dispatch("change")}
const sleep=()=>new Promise(resolve=>setTimeout(resolve,0));
async function run(){
  assert.equal(state().enabled,false,"Fail closed default");
  assert.equal(state().bindings.length,0,"No actions assigned by default");
  assert.equal(select.options.length,3,"Action catalog accessible");
  choose("say_hello_avatar");
  assert.equal(doc.activeElement,els.get("hkCapture"),"Selecting an action releases dropdown focus");
  els.get("hkCapture").dispatch("click");
  assert.equal(state().capturing,true);
  key("KeyW",{key:"w"});
  assert.equal(state().bindings.length,0,"Cannot override WASD movement");
  key("KeyQ",{key:"q"});
  assert.equal(state().capturing,false);
  assert.equal(state().bindings.length,1);
  assert.equal(state().bindings[0].key,"KeyQ");
  assert.equal(tile.querySelector(".hk-shortcut-tag").textContent,"Q");
  // Assignment explicitly arms shortcuts, but should never dispatch by itself.
  assert.equal(state().enabled,true,"New binding automatically arms keyboard control");
  assert.equal(invoked.length,0,"Assigning alone never sends robot movement");
  els.get("hkEnabled").checked=false;els.get("hkEnabled").dispatch("change");
  key("KeyQ");await sleep();
  assert.equal(invoked.length,0);
  assert.match(els.get("hkMessage").textContent,/đang TẮT/,"Disabled binding must explain why it does not run");
  els.get("hkEnabled").checked=true;els.get("hkEnabled").dispatch("change");
  assert.equal(state().enabled,true);
  key("KeyQ");await sleep();
  assert.equal(invoked.length,1);
  assert.equal(invoked[0].command,"say_hello_avatar");
  assert.deepEqual(invoked[0].targets,["robot-1","robot-2"]);

  fakeNow+=1500;
  key("KeyQ",{repeat:true});await sleep();
  assert.equal(invoked.length,1,"Key held down cannot enqueue repeated actions");
  doc.activeElement=el("input");doc.activeElement.type="search";
  key("KeyQ");await sleep();
  assert.equal(invoked.length,1,"Typing in search must not trigger robot");
  assert.match(els.get("hkMessage").textContent,/ô nhập liệu/,"Explain edit-focus guard");
  doc.activeElement=el("input");doc.activeElement.type="checkbox";
  key("KeyQ");await sleep();
  assert.equal(invoked.length,2,"Target checkbox should not block shortcuts");
  fakeNow+=1500;doc.activeElement=body;
  key("KeyQ",{ctrlKey:true});await sleep();
  assert.equal(invoked.length,2,"Ctrl+Q should not send robot action");
  openModal=true;
  key("KeyQ");await sleep();openModal=false;
  assert.equal(invoked.length,2,"PIN and other modals block robot actions");
  targets=[];fakeNow+=1500;
  key("KeyQ");await sleep();
  assert.equal(invoked.length,2,"No connected target -> no command");
  targets=["robot-1","robot-2"];

  choose("handshake_avatar");
  els.get("hkCapture").dispatch("click");
  key("KeyQ");
  assert.equal(state().bindings.length,1,"Duplicate key must be rejected");
  assert.equal(state().capturing,true,"Remain capturing after collision");
  key("KeyR");
  assert.equal(state().capturing,false);
  assert.equal(state().bindings.length,2);
  assert.deepEqual(Array.from(state().bindings,x=>x.key),["KeyQ","KeyR"]);

  choose("say_hello_avatar");
  els.get("hkCapture").dispatch("click");
  key("Escape",{key:"Escape"});
  assert.equal(state().capturing,false,"ESC cancels assign");
  assert.equal(state().bindings.length,2);
  choose("bow_avatar");
  els.get("hkCapture").dispatch("click");
  openModal=true;key("Digit9",{key:"9"});openModal=false;
  assert.equal(state().capturing,false,
    "If PIN modal appears, cancel capture before recording any typed PIN digit");
  assert.equal(state().bindings.length,2);

  // Uploaded payload/unknown catalog action must not be executed.
  const saved=JSON.parse(storage.get("alphamini:action-hotkeys:v1"));
  assert.equal(saved.enabled,true);
  assert.equal(saved.version,1);
  assert.equal(saved.bindings.length,2);
  assert.ok(!js.includes(".innerHTML"),"Untrusted names render via textContent");

  fakeNow+=1500;
  dispatchResponse={ok:false,sent:0,targets:2};
  key("KeyQ");await sleep();
  assert.equal(invoked.length,3,"HTTP 200 with sent=0 is failure");
  assert.match(els.get("hkMessage").textContent,/Không gửi được action/);
  assert.ok(els.get("hkMessage").className.includes("error"));
  dispatchResponse={ok:true,sent:2,targets:2};
  key("",{key:"q"});await sleep();
  assert.equal(invoked.length,4,"Immediately retry after failure, including missing event.code");
  assert.ok(els.get("hkMessage").className.includes("success"));
  dispatchResponse=new Error("SDK offline");
  fakeNow+=1500;
  key("KeyQ");await sleep();
  assert.match(els.get("hkMessage").textContent,/SDK offline/);
  dispatchResponse={ok:false,sent:1,targets:2};
  fakeNow+=1500;
  key("KeyQ");await sleep();
  assert.match(els.get("hkMessage").textContent,/1\/2/,"Partial SDK delivery must be visible");
  assert.ok(els.get("hkMessage").className.includes("error"));
  dispatchResponse={ok:true,sent:2,targets:2};
  fakeNow+=1500;
  const beforeCapturedDispatch=invoked.length;
  key("KeyR",{blockBubble:true});await sleep();
  assert.equal(invoked.length,beforeCapturedDispatch+1,
    "Shortcut must dispatch on capture phase even when a child widget consumes bubbling");

  const buttons=els.get("hkBindingList").children.map(x=>x.children[2]);
  buttons[0].dispatch("click");
  assert.equal(state().bindings.length,1,"Single binding deletion");
  els.get("hkClearAll").dispatch("click");
  assert.equal(state().bindings.length,0,"Reset all shortcuts");

  els.get("hkEnabled").checked=false;
  els.get("hkEnabled").dispatch("change");
  assert.equal(state().enabled,false);
  await verifyMainActionBridge();
  console.log("ACTION_HOTKEYS_BEHAVIOR_PASS",{
    assigned:true,reserved:true,collision:true,offlineGuard:true,
    modalGuard:true,textGuard:true,repeatGuard:true,selectedRobots:2,persist:true
  });
}
// Exercise the REAL Control page bridge function without sending any network
// requests. This catches silent playAction failures hidden by older mock tests.
async function verifyMainActionBridge(){
  const page=fs.readFileSync(path.join(__dirname,"../../frontend/control.html"),"utf8");
  const start=page.indexOf("async function playAction(action,label=action){");
  const end=page.indexOf("async function toggleActionQueuePause()",start);
  assert.ok(start>=0&&end>start,"Control action bridge must exist");
  const elements={error:{textContent:""},actionStatus:{textContent:""}};
  let outcome={ok:true,sent:2,targets:2},queueLoads=0;
  const runtime={
    flash(){},$:(id)=>elements[id],selected:()=>["robot-1","robot-2"],
    broadcast:async()=>outcome,loadActionQueues:async()=>{queueLoads++}
  };
  vm.runInNewContext(page.slice(start,end)+"; globalThis.invokePlayAction=playAction;",runtime);
  const success=await runtime.invokePlayAction("say_hello_avatar","Vẫy chào");
  assert.equal(success.sent,2);
  assert.equal(queueLoads,1);
  outcome={ok:false,sent:0,targets:2,results:[{ok:false,error:"Worker offline"}]};
  await assert.rejects(runtime.invokePlayAction("say_hello_avatar"),/Worker offline/);
  assert.match(elements.actionStatus.textContent,/Worker offline/);
  assert.match(elements.error.textContent,/Worker offline/);
  assert.equal(queueLoads,1,"A rejected command must not refresh queue as if sent");
  outcome={ok:false,sent:1,targets:2};
  const partial=await runtime.invokePlayAction("say_hello_avatar");
  assert.equal(partial.sent,1,"Partially successful broadcasts must report actual SDK count");
  assert.equal(queueLoads,2);
}
run().catch(e=>{console.error(e);process.exitCode=1});

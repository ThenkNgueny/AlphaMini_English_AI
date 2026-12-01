/* Node-only behavior tests for the real multi-robot UI runtime.
 * No TCP socket, robot SDK, BLE scan or local network call is made.
 */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");

const elements=new Map();
const filters=["all","connected","available"].map(value=>({
  dataset:{fleetFilter:value},classList:{toggle(){}},
  setAttribute(){},addEventListener(name,fn){this[name]=fn}
}));
const pending={};
function element(tag="div") {
  return {
    tagName:tag,children:[],dataset:{},style:{},textContent:"",
    className:"",disabled:false,hidden:false,value:"",checked:false,
    classList:{toggle(){},add(){},contains(){return false}},
    append(...nodes){this.children.push(...nodes)},
    replaceChildren(...nodes){this.children=[...nodes]},
    setAttribute(name,value){(this.attrs??={})[name]=value},
    addEventListener(name,fn){(this.handlers??={})[name]=fn},
    querySelectorAll(sel){
      return sel==="[data-fleet-filter]"?filters:[];
    }
  };
}
for(const id of [
 "fleetFilterGroup","fleetSearch","fleetOperationStatus","fleetLastSync",
 "fleetBatchResult","fleetProgressWrap","fleetProgressTitle","fleetProgressCount",
 "fleetProgress","fleetVisibleCount","fleetConnectedCount","fleetAvailableCount",
 "selectedCount","connectSelected","disconnectSelected","wifiScan",
 "selectAll","clear","connectIp","fleet","error","status","dot",
]){elements.set(id,element())}

const server=[
 {robot_id:"r1",ip:"192.168.1.101",alpha_mini:true,online:true,
  connected:false,name:"Mini One",health_state:"DISCOVERED"},
 {robot_id:"r2",ip:"192.168.1.102",alpha_mini:true,online:true,
  connected:false,name:"Mini Two",health_state:"DISCOVERED"},
 {robot_id:"r3",ip:"192.168.1.103",alpha_mini:true,online:true,
  connected:false,name:"Mini Three",health_state:"DISCOVERED"},
 {robot_id:"r4",ip:"192.168.1.104",alpha_mini:true,online:true,
  connected:false,name:"Mini Four",health_state:"DISCOVERED"},
 {robot_id:"r5",ip:"192.168.1.105",alpha_mini:true,online:false,
  connected:false,name:"Offline Mini",health_state:"OFFLINE"},
 // Alias for a physical robot: frontend must deduplicate by IPv4.
 {robot_id:"r1-alias",ip:"192.168.1.101",alpha_mini:true,online:true,
  connected:false,name:"Mini One alias"},
];
let active=0,maxActive=0,confirmResponse=true;
const commands=[],shared={server};
async function api(url,options,timeout){
  commands.push(url);
  if(url==="/api/robots"){
    return {robots:server.map(r=>({...r}))};
  }
  if(url==="/api/discovery/combined")
    return {devices:[]};
  if(url.includes("/connect")||url.includes("/disconnect")){
    active++;maxActive=Math.max(active,maxActive);
    await new Promise(resolve=>setTimeout(resolve,8));
    active--;
    if(url==="/api/robots/r2/connect")throw Error("SDK 2 timeout");
    if(url==="/api/robots/r3/connect")return {connected:false,error:"SDK 3 rejected"};
    if(url.endsWith("/connect")){
      const id=url.split("/")[3];
      const row=server.find(r=>r.robot_id===id);
      if(row)row.connected=true;
      return {connected:true};
    }
    if(url.endsWith("/disconnect")){
      const id=url.split("/")[3];
      const row=server.find(r=>r.robot_id===id);
      if(row)row.connected=false;
      return {ok:true,connected:false};
    }
  }
  if(url==="/api/robots/connect-ip")return {connected:true};
  throw Error("Unexpected route: "+url);
}
const ctx={
  console,Date,Promise,Map,Set,Array,Object,Number,String,Math,Error,
  setTimeout,clearTimeout,
  document:{
    createElement:element,
    getElementById:id=>elements.get(id)||null
  },
  window:{confirm(){return confirmResponse}},
  $:id=>elements.get(id)||null,
  api,
  post:obj=>obj,
  busy(){},
  notifyFleetChanged(){},
  updateConnectionBadge(){},
  isOnlineFleetRobot(r){
    if(!r||r.alpha_mini!==true||!String(r.ip||r.address||"").trim())return false;
    if(r.connected)return true;
    if(r.online===false||r.health_state==="OFFLINE"||r.status==="lost")return false;
    return r.online===true ||
      (r.status==="discovered" && (r.discovery_method||[]).includes("lan"));
  },
  fleet:[],selectedIds:new Set(),fleetSyncInFlight:false,
};
vm.createContext(ctx);
const src=fs.readFileSync(path.join(__dirname,"../../frontend/fleet-manager.js"),"utf8");
vm.runInContext(src,ctx,{filename:"fleet-manager.js"});
const evaluate=code=>vm.runInContext(code,ctx);
async function run(){
  await evaluate("refreshFleetState()");
  assert.equal(evaluate("fleet.length"),4,
    "Offline robot filtered and duplicate physical IP excluded");
  assert.equal(elements.get("fleet").children.length,4);
  assert.equal(elements.get("fleetVisibleCount").textContent,"4");
  assert.equal(elements.get("fleetConnectedCount").textContent,"0");

  // Search and tabs keep selection safe and never change hardware.
  evaluate("fleetOp.query='mini three';renderFleet()");
  assert.equal(evaluate("fleetVisibleRows().length"),1);
  evaluate("fleetOp.query='';fleetOp.filter='connected';renderFleet()");
  assert.equal(evaluate("fleetVisibleRows().length"),0);
  evaluate("fleetOp.filter='all';renderFleet()");

  evaluate("selectedIds=new Set(fleet.map(fleetKey))");
  await evaluate("bulk(true)");
  const stats=evaluate("fleetOp.progress");
  assert.equal(stats.total,4);
  assert.equal(stats.ok,2);
  assert.equal(stats.failed,2);
  assert.equal(stats.completed,4);
  assert.equal(maxActive<=2,true,"Bounded concurrent SDK requests");
  assert.equal(elements.get("fleetBatchResult").children.length,4);
  assert.equal(evaluate("selectedIds.size"),2,
    "Only failed robot identities remain selected for retry");
  assert.equal(elements.get("fleetConnectedCount").textContent,"2");
  assert.equal(evaluate("fleetCurrentRows().length"),4);
  assert.ok(!commands.some(path=>path==="/api/robots/connect-ip"),
    "Known IDs use canonical robot-scoped route, not duplicate IP alias");

  // Verify individual disconnect and update.
  const r1=evaluate("fleet.find(r=>r.robot_id==='r1')");
  assert.equal(r1.connected,true);
  await evaluate("fleetOperateOne(fleet.find(r=>r.robot_id==='r1'))");
  assert.equal(server[0].connected,false);
  assert.equal(elements.get("fleetConnectedCount").textContent,"1");

  // Protect batch disconnect from unintentional clicks.
  evaluate("selectedIds=new Set(['r4'])");
  confirmResponse=false;
  // One robot does not require confirmation. Two connected robots do.
  server[0].connected=true;
  await evaluate("refreshFleetState()");
  evaluate("selectedIds=new Set(['r1','r4'])");
  const before=commands.length;
  await evaluate("bulk(false)");
  assert.equal(commands.length,before,
    "Cancellation never issues a disconnect request");
  confirmResponse=true;
  await evaluate("bulk(false)");
  assert.equal(server[0].connected,false);
  assert.equal(server[3].connected,false);

  assert.throws(()=>evaluate("fleetPath('../escape','connect')"),
    /ID robot/);
  // Inject a payload via a robot name; it must end up as textContent.
  server[0].name="<img src=x onerror=alert(1)>";
  await evaluate("refreshFleetState()");
  const first=elements.get("fleet").children[0];
  assert.equal(first.children[2].children[0].textContent,
    "<img src=x onerror=alert(1)>");
  assert.ok(!src.includes(".innerHTML"),"Never inject untrusted robot markup");
  console.log("MULTI_ROBOT_FLEET_BEHAVIOR_PASS",{
    dedup:4,success:2,failure:2,maxConcurrent:maxActive,
    perRobotDisconnect:true,confirmProtected:true
  });
}
run().catch(error=>{console.error(error);process.exitCode=1});

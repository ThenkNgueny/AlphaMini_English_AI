/* Test the same local WAV browser path without audio hardware. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const code=fs.readFileSync(path.join(__dirname,"../src/web/static/js/robot-tts-simulator.js"),"utf8");
const nodes=new Map();
function element(id){if(!nodes.has(id))nodes.set(id,{textContent:"",value:id==="simulatorRate"?"0.9":"",disabled:false,dataset:{},options:[],addEventListener(){},replaceChildren(...o){this.options=o;},add(o){this.options.push(o);}});return nodes.get(id);}
const calls=[],audio=[],revoked=[];
class Audio{constructor(url){this.url=url;audio.push(this);}play(){calls.push("play");return Promise.resolve();}pause(){calls.push("pause");}}
const window={Audio,fetch:(url,opts)=>{calls.push({url,body:JSON.parse(opts.body)});return Promise.resolve({ok:true,blob:()=>Promise.resolve({size:100})});},URL:{createObjectURL:()=>"blob:speech",revokeObjectURL:url=>revoked.push(url)},addEventListener(){}};
vm.runInNewContext(code,{window,document:{getElementById:element,addEventListener(){},hidden:false},Option:class{constructor(text,value){this.text=text;this.value=value;}}});
(async()=>{
 const sim=window.AlphaMiniRobotSimulator;
 const parts=[{text:"Em luyện câu hỏi.",language:"vi"},{text:"What time is it?",language:"en"}];
 sim.show(parts.map(p=>p.text).join(" "),"mixed",parts,11);
 assert.equal(sim.play(),true);
 await new Promise(r=>setImmediate(r));
 assert.equal(calls[0].url,"/api/robot/education/preview-audio");
 assert.deepEqual(calls[0].body,{robot_id:"web",message_id:11});
 assert.equal(audio[0].url,"blob:speech");
 assert.equal(audio[0].playbackRate,.9);
 assert.equal(sim.isSpeaking(),true);
 audio[0].onended();
 assert.equal(sim.isSpeaking(),false);
 assert.deepEqual(revoked,["blob:speech"]);
 console.log("LOCAL_BILINGUAL_WAV_BROWSER_PASS");
})().catch(e=>{console.error(e);process.exit(1);});

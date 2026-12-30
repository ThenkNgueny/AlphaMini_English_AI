// Offline, one ordered bilingual audio stream. No web/API calls.
import fs from "node:fs";
import {pathToFileURL} from "node:url";
const plan=JSON.parse(fs.readFileSync(0,"utf8"));
if (!Array.isArray(plan)||!plan.length||plan.length>24) throw Error("invalid speech plan");
const create=(await import(pathToFileURL(process.argv[2]).href)).default;
const lib=await create();
const voice=new lib.eSpeakNGWorker();
const sampleRate=voice.get_samplerate();
const parts=[];
let last="";
let total=0;
for (const segment of plan) {
  if (!segment||!["vi","en"].includes(segment.language)||typeof segment.text!=="string"||!segment.text.trim()||segment.text.length>320) throw Error("invalid segment");
  total+=segment.text.length;
  if(total>900) throw Error("speech exceeds budget");
  const locale=segment.language==="vi"?"vi":"en-gb";
  if(voice.set_voice("",locale)!==0) throw Error("voice unavailable");
  voice.set_rate(segment.language==="vi"?150:145);
  voice.set_volume(85);
  if(last&&last!==locale) parts.push(Buffer.alloc(Math.round(sampleRate*0.12)*2));
  let n=0;
  voice.synthesize(segment.text,(samples)=>{
    if(samples.length){parts.push(Buffer.from(new Uint8Array(samples.buffer,samples.byteOffset,samples.byteLength)));n+=samples.length;}
    return false;
  });
  if(!n) throw Error("no synthesized samples");
  last=locale;
}
const data=Buffer.concat(parts);
const header=Buffer.alloc(44);
header.write("RIFF",0);header.writeUInt32LE(data.length+36,4);header.write("WAVEfmt ",8);
header.writeUInt32LE(16,16);header.writeUInt16LE(1,20);header.writeUInt16LE(1,22);
header.writeUInt32LE(sampleRate,24);header.writeUInt32LE(sampleRate*2,28);
header.writeUInt16LE(2,32);header.writeUInt16LE(16,34);header.write("data",36);header.writeUInt32LE(data.length,40);
process.stdout.write(Buffer.concat([header,data]));

/* Shared playback + source projection. URLs always derived from validated track ID. */
(() => {
 "use strict";
 const id=/^gs-\d{2}-(?:unit|review|starter)-\d+-track-\d+$/;
 let active=null;
 function el(tag,text,cls){const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;}
 function sourceCard(trackId,initialOpen){
   const details=el("details",null,"am-listening-source");
   details.style.cssText="margin:12px 0;padding:10px;border:1px solid #dce3ec;border-radius:10px;";
   const heading=el("summary","Lời thoại bài nghe");heading.style.cursor="pointer";
   const body=el("div",null,"am-listening-source-body");
   body.style.cssText="padding-top:10px;font-size:0.95em;";
   details.append(heading,body);
   let loaded=false,loading=false;
   async function load(){
     if(loaded||loading)return;loading=true;
     body.replaceChildren(el("p","Đang tải lời thoại…"));
     try{
       const response=await fetch("/api/robot/listening/transcripts/"+encodeURIComponent(trackId),{cache:"no-store",credentials:"same-origin"});
       if(!response.ok)throw Error("HTTP "+response.status);
       const data=await response.json();
       if(data.track_id!==trackId||data.transcript_integrity_verified!==true||typeof data.transcript!=="string"||!data.transcript.trim())throw Error("Transcript không hợp lệ");
       const meta=el("div",null,"am-listening-provenance");
       const section={unit:"Unit",review:"Review",starter:"Starter"}[data.section_kind];
       if(!section||!Number.isInteger(data.grade)||!Number.isInteger(data.track_number))throw Error("Invalid source identity");
       const sectionLabel=section+(data.section_number!=null?" "+data.section_number:"");
       meta.append(el("p","Nguồn: Track "+data.track_number+" · "+sectionLabel+" · Lớp "+data.grade));
       const title=el("h4","Lời thoại");
       const transcript=el("div",data.transcript,"am-listening-transcript");
       transcript.style.cssText="white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.65;padding:10px;border-left:3px solid #93add1;";
       body.replaceChildren(meta,title,transcript);loaded=true;
     }catch(e){
       const retry=el("button","Tải lại lời thoại");retry.type="button";retry.onclick=()=>load();
       body.replaceChildren(el("p","Chưa mở được lời thoại. Em thử lại nhé."),retry);
     }finally{loading=false;}
   }
   details.addEventListener("toggle",()=>{if(details.open)void load();});
   if(initialOpen){details.open=true;void load();}
   return details;
 }
 function attach(holder,descriptor,autoplay=false){
   if(!holder||!descriptor||descriptor.status!=="ready"||descriptor.action!=="play_audio"||
      typeof descriptor.track_id!=="string"||!id.test(descriptor.track_id))return null;
   const block=el("div",null,"am-listening-player");block.style.cssText="margin:10px 0;max-width:100%;";
   const label=el("p",typeof descriptor.label==="string"?descriptor.label:"Bài nghe đã xác minh");
   const audio=el("audio");audio.controls=true;audio.preload="metadata";
   audio.style.cssText="width:100%;max-width:420px";
   audio.src="/api/robot/listening/preview/"+encodeURIComponent(descriptor.track_id);
   const notice=el("small","Bản thu bài nghe.");
   audio.addEventListener("play",()=>{if(active&&active!==audio)active.pause();active=audio;});
   audio.addEventListener("error",()=>{notice.textContent="Chưa mở được bài nghe. Em thử lại nhé.";});
   block.append(label,audio,notice,sourceCard(descriptor.track_id,autoplay));holder.append(block);
   if(autoplay)queueMicrotask(()=>audio.play().catch(()=>{notice.textContent="Nhấn nút phát để nghe bài."; }));
   return audio;
 }
 window.AlphaMiniListening={attach,stop(){if(active)active.pause();active=null;}};
})();

/* Listening TXT library. Each click resolves an id from the catalog; no
 * user-supplied file paths, page claims, or arbitrary TTS content cross APIs.
 * No MP3 is invented. Browser TTS uses the exact SHA-checked TXT. */
(() => {
"use strict";
const root=document.querySelector('[data-robot-page="listening"]');
if (!root) return;
const $=id=>document.getElementById(id);
const content=root.querySelector(".robot-content");
// Source URLs were observed in the publisher's Global Success catalog for
// each grade; these open the official player, not a copied MP3.
const officialAudioIds=Object.freeze({1:1,2:75,3:90,4:32,5:192,6:14,7:22,8:36,9:207,10:53,11:64,12:218});
function officialAudioLink(grade) {
  const id=officialAudioIds[Number(grade)];
  if(!id)return null;
  const a=document.createElement("a");
  a.href="https://hoclieu.vn/hop-phan-bo-tro/audio-bank/"+id;
  a.target="_blank";a.rel="noopener noreferrer";
  a.textContent="Nghe trên Học Liệu (bản gốc)";
  a.className="robot-muted";
  return a;
}
const previewOfficial=document.createElement("div");
previewOfficial.hidden=true;

const previewAudio=document.createElement("audio");
previewAudio.controls=true;previewAudio.preload="none";previewAudio.hidden=true;
const previewDetails=document.createElement("p");previewDetails.className="robot-muted";
previewDetails.hidden=true;
const previewText=$("txtText");
if(previewText){previewText.before(previewAudio,previewDetails,previewOfficial);}
function setRecording(item){
  previewAudio.pause();previewAudio.removeAttribute("src");previewAudio.load();
  previewAudio.hidden=true;previewDetails.hidden=true;
  previewOfficial.replaceChildren();previewOfficial.hidden=true;
  if(item){
    const link=officialAudioLink(item.grade);
    if(link){previewOfficial.append(link,document.createTextNode(" · Chọn "+(kinds[item.section_kind]||item.section_kind)+(item.section_number==null?"":" "+item.section_number)+", Track "+item.track_number+" trên trang chính thức."));previewOfficial.hidden=false;}
  }
  if(item?.audio_available===true && typeof item.track_id==="string"){
    previewAudio.src="/api/robot/listening/preview/"+encodeURIComponent(item.track_id);
    previewAudio.hidden=false;previewDetails.hidden=false;
    previewDetails.textContent="Bản thu của bài nghe.";
  }
}
let selectedTrack=null,page=1,pages=0,total=0,loading=false;
let speechSerial=0,ttsBusy=false;
const kinds={unit:"Unit",review:"Review",starter:"Starter"};
const node=(tag,text,cls)=>{
  const element=document.createElement(tag);
  if (text!==undefined) element.textContent=text;
  if (cls) element.className=cls;
  return element;
};
async function req(path,body) {
  const options=body===undefined
    ?{cache:"no-store",credentials:"same-origin"}
    :{method:"POST",headers:{"Content-Type":"application/json"},
      credentials:"same-origin",body:JSON.stringify(body)};
  const response=await fetch("/api/robot"+path,options);
  let result;
  try {result=await response.json();}
  catch {throw Error("Chưa mở được bài nghe");}
  if (!response.ok) throw Error(result.detail||result.error||"HTTP "+response.status);
  return result;
}
const show=(text)=>{const element=$("txtSummary");if(element)element.textContent=text;};
function label(item) {
  return "Lớp "+item.grade+" · "+(kinds[item.section_kind]||item.section_kind)+
    (item.section_number==null?"":" "+item.section_number)+
    " · Track "+item.track_number;
}
function pdfLabel(item) {
  return "Nguồn: "+label(item);
}
function fields() {
  const integer=id=>{
    const val=$(id).value.trim();
    return val?Number(val):null;
  };
  return {grade:integer("txtGrade"),volume:integer("txtVolume"),
          section_kind:$("txtKind").value||null,
          section_number:integer("txtSection"),track_no:integer("txtTrack")};
}
function pageInfo() {
  $("txtPage").textContent=total
    ?"Trang "+page+"/"+pages:"Không có Track";
  $("txtPrev").disabled=loading||page<=1;
  $("txtNext").disabled=loading||page>=pages;
}
async function renderListing() {
  if (content.hidden || loading) return;
  loading=true;pageInfo();show("Đang tìm bài nghe…");
  try {
    const query=new URLSearchParams({page:String(page),page_size:"24"});
    for (const [key,value] of Object.entries(fields()))
      if (value!==null) query.set(key,String(value));
    const result=await req("/listening/transcripts?"+query);
    total=result.total;pages=result.pages;
    const holder=$("txtRows");
    holder.replaceChildren();
    for (const item of result.tracks) {
      const card=node("article",undefined,"rb-track");
      const title=node("h3",label(item));
      const details=node("p",item.audio_available?"Có bản thu và lời thoại":"Có lời thoại · chưa có bản thu","robot-muted");
      const btn=node("button","Xem lời thoại","secondary");
      btn.type="button";
      btn.onclick=()=>loadTrack(item);
      const listen=node("button",item.audio_available?"▶ Nghe bài":"▶ Nghe máy đọc","secondary");
      listen.type="button";
      listen.onclick=()=>loadTrack(item,true);
      const online=officialAudioLink(item.grade);
      card.append(title,details,listen,btn);
      if(online)card.append(online);
      holder.append(card);
    }
    if (!result.tracks.length) holder.append(node("p","Chưa tìm thấy bài nghe. Em thử chọn lại lớp hoặc Unit nhé.","rb-empty"));
    show("Tìm thấy "+total+" bài có lời thoại · "+String(result.audio_binary_count||0)+" bài có bản thu sẵn.");
    pageInfo();
  } catch (e) {
    show("Chưa tải được bài nghe. Em thử lại nhé.");
  } finally {
    loading=false;
    pageInfo();
  }
}
async function loadTrack(row,listenNow=false) {
  $("txtPreview").hidden=false;
  $("txtPreviewTitle").textContent=label(row);
  $("txtSource").textContent="Đang tải lời thoại…";
  $("txtText").textContent="";
  $("txtBrowserSpeak").disabled=true;
  selectedTrack=null;
  setRecording(null);
  stopSpeech();
  try {
    const item=await req("/listening/transcripts/"+encodeURIComponent(row.track_id));
    selectedTrack=item;
    setRecording(item);
    $("txtPreviewTitle").textContent=label(item);
    $("txtText").textContent=item.transcript;
    const proof=item.pdf_evidence||{};
    $("txtSource").textContent=pdfLabel({...item,...proof});
    $("txtBrowserSpeak").disabled=false;
    syncRobotButton();
    $("txtPreview").scrollIntoView({block:"nearest",behavior:"smooth"});
    if(listenNow){
      if(item.audio_available){
        try{await previewAudio.play();}catch(e){show("Bài nghe đã sẵn sàng. Nhấn nút phát để nghe.");}
      }else{browserSpeak();}
    }
  } catch (e) {
    $("txtSource").textContent="Chưa mở được lời thoại. Em thử lại nhé.";
    syncRobotButton();
  }
}
function stopSpeech() {
  speechSerial++;
  previewAudio.pause();
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}
function englishVoice(){
  const voices=window.speechSynthesis.getVoices();
  return voices.find(x=>/^en[-_]/i.test(x.lang))||null;
}
function splitSpeech(text) {
  const chunks=[];
  // Preserve ALL text and natural punctuation, never silently cut it off.
  const words=String(text).trim().split(/\s+/u);
  let part="";
  for(const word of words) {
    if(part.length+word.length+1>180 && part) {
      chunks.push(part);part="";
    }
    part+=(part?" ":"")+word;
  }
  if(part)chunks.push(part);
  return chunks;
}
function browserSpeak() {
  if(!selectedTrack || !("speechSynthesis" in window) ||
     typeof window.SpeechSynthesisUtterance!=="function") {
    show("Máy tính chưa hỗ trợ đọc lời thoại.");
    return;
  }
  stopSpeech();
  const serial=speechSerial;
  const chunks=splitSpeech(selectedTrack.transcript);
  let index=0;
  const voice=englishVoice();
  function next() {
    if(serial!==speechSerial)return;
    if(index>=chunks.length){
      show("Đã đọc xong "+label(selectedTrack)+" bằng giọng máy tính.");return;
    }
    const phrase=new SpeechSynthesisUtterance(chunks[index++]);
    phrase.lang="en-US";phrase.rate=0.9;
    if(voice)phrase.voice=voice;
    phrase.onend=next;
    phrase.onerror=event=>{
      if(serial===speechSerial)
        show("Không thể tiếp tục đọc bằng trình duyệt: "+event.error);
    };
    window.speechSynthesis.speak(phrase);
  }
  show("Máy tính đang đọc lời thoại: "+label(selectedTrack)+" (giọng đọc của máy).");
  next();
}
function robotIds() {
  return [...root.querySelectorAll('[name="robotTarget"]:checked')]
    .filter(e=>!e.disabled).map(e=>e.value);
}
function syncRobotButton() {
  $("txtRobotSpeak").disabled=ttsBusy || !selectedTrack || !robotIds().length;
  if($("txtRobotPlay"))$("txtRobotPlay").disabled=ttsBusy || selectedTrack?.audio_available!==true || robotIds().length!==1;
}
async function robotSpeak() {
  if (!selectedTrack) return;
  const ids=robotIds();
  if(!ids.length){show("Chưa chọn robot AlphaMini đã kết nối.");return;}
  ttsBusy=true;syncRobotButton();
  show("Đang nhờ "+ids.length+" robot đọc lời thoại…");
  try {
    const statuses=[];
    for (const id of ids) {
      const result=await req("/robots/"+encodeURIComponent(id)+"/listening/speak-transcript",
                             {track_id:selectedTrack.track_id});
      statuses.push(result.tts_status||"no_ack");
    }
    show(statuses.every(s=>s==="sdk_ack_confirmed")
        ?"Robot đã nhận lệnh đọc "+label(selectedTrack)+"."
        :"Đã gửi lời đọc, nhưng chưa xác nhận robot đọc xong.");
  } catch(e) {show("Robot chưa đọc được lời thoại. Em thử lại nhé.");}
  finally {ttsBusy=false;syncRobotButton();}
}
async function robotPlayMp3(){
  const ids=robotIds();if(ids.length!==1||!selectedTrack?.audio_available){show("Chọn một robot đã kết nối và bài có bản thu.");return;}
  try{const result=await req("/robots/"+encodeURIComponent(ids[0])+"/listening/play",{track_id:selectedTrack.track_id});show(result.status==="queued"?"Đã gửi bài nghe cho robot. Hãy chờ robot phát.":String(result.message||result.status));}catch(e){show("Chưa phát được bài nghe trên robot. Em thử lại nhé.");}
}
async function robotStopMp3(){const ids=robotIds();if(ids.length!==1){show("Chọn một robot để dừng.");return;}try{await req("/robots/"+encodeURIComponent(ids[0])+"/listening/stop",{});show("Đã gửi yêu cầu dừng bài nghe.");}catch(e){show(e.message);}}
$("txtRobotPlay")?.addEventListener("click",robotPlayMp3);$("txtRobotStop")?.addEventListener("click",robotStopMp3);
function filterChanged() {
  stopSpeech();
  selectedTrack=null;
  $("txtPreview").hidden=true;
  $("txtBrowserSpeak").disabled=true;
  syncRobotButton();
  page=1;
  renderListing();
}
for(const id of ["txtGrade","txtVolume","txtKind"])
  $(id).addEventListener("change",filterChanged);
for(const id of ["txtSection","txtTrack"])
  $(id).addEventListener("change",filterChanged);
$("txtPrev").addEventListener("click",()=>{if(page>1){page--;renderListing();}});
$("txtNext").addEventListener("click",()=>{if(page<pages){page++;renderListing();}});
$("txtBrowserSpeak").addEventListener("click",browserSpeak);
$("txtStopSpeak").addEventListener("click",()=>{
  stopSpeech();show("Đã dừng giọng đọc trên máy tính.");
});
$("txtRobotSpeak").addEventListener("click",robotSpeak);
for(let grade=1;grade<=12;grade++)
  $("txtGrade").add(new Option("Lớp "+grade,String(grade)));
const targets=$("robotTargets");
if(targets) {
  new MutationObserver(syncRobotButton).observe(targets,{
    childList:true,subtree:true,attributes:true,attributeFilter:["checked","disabled"]
  });
  // HTML input.checked is a JS property, not necessarily an attribute.
  targets.addEventListener("change",syncRobotButton);
}
const tryStart=()=>{
  if(!content.hidden)renderListing();
};
if(content)
  new MutationObserver(tryStart).observe(content,{attributes:true,attributeFilter:["hidden"]});
tryStart();
})();

/* Listening TXT library. Each click resolves an id from the catalog; no
 * user-supplied file paths, page claims, or arbitrary TTS content cross APIs.
 * No MP3 is invented. Browser TTS uses the exact SHA-checked TXT. */
(() => {
"use strict";
const root=document.querySelector('[data-robot-page="listening"]');
if (!root) return;
const $=id=>document.getElementById(id);
const content=root.querySelector(".robot-content");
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
  catch {throw Error("API trả về dữ liệu không hợp lệ");}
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
  if(item.pdf_status==="PDF_TRACK_AND_SECTION_ANCHORED")
    return "Đã đối chiếu nhãn và số Track trong Dataset PDF: tập "+item.volume+
      ", trang "+item.pdf_page+", SourceBlock "+item.source_block_id+
      ". Chưa kiểm tra lời thoại với âm thanh gốc.";
  if(item.pdf_status==="PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED" ||
     item.pdf_status==="PDF_TRACK_NUMBER_CONTEXT_ANCHORED")
    return "Đã đối chiếu đoạn bài tập với SourceBlock thuộc tập "+item.volume+
      ", PDF trang "+item.pdf_page+", "+item.source_block_id+
      ". Số Track/chất lượng bản chép chưa được xác minh độc lập.";
  if(item.section_correction?.review_heading_pdf_page)
    return "Đã xác định mục Review trong tập "+item.section_correction.volume+", PDF trang "+item.section_correction.review_heading_pdf_page+". Chưa xác minh số Track hoặc lời thoại với bản ghi âm gốc.";
  return "Chưa xác minh vị trí Track trong PDF. Chỉ có TXT từ commit nguồn; không gán trang/tập giả.";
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
  loading=true;pageInfo();show("Đang tải danh mục bài nghe...");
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
      const status=item.pdf_status==="PDF_TRACK_AND_SECTION_ANCHORED";
      const aligned=item.pdf_page!==null && item.source_block_id!==null;
      const title=node("h3",label(item));
      const details=node("p",item.filename,"robot-muted");
      const proof=node("p",status
        ?"Đã xác minh nhãn Track · tập "+item.volume+", trang "+item.pdf_page
        :aligned
          ?"Đã đối chiếu bài tập · tập "+item.volume+", trang "+item.pdf_page+
            " (số Track chưa xác minh)"
          :item.section_heading_pdf_page
            ?"Đã xác định mục Review · tập "+item.volume+", trang "+item.section_heading_pdf_page+" (chưa xác minh số Track)"
            :"Chưa định vị được Track trong PDF","robot-muted");
      const btn=node("button","Xem TXT","secondary");
      btn.type="button";
      btn.onclick=()=>loadTrack(item);
      card.append(title,details,proof);
      if(item.duplicate_content_refs?.length){
        const labels=item.duplicate_content_refs.map(x=>(kinds[x.section_kind]||x.section_kind)+" "+(x.section_number??"")+" · Track "+x.track_number);
        card.append(node("p","Trùng nội dung TXT với "+labels.join(", ")+"; giữ riêng mã Track theo nguồn.","robot-muted"));
      }
      card.append(btn);
      holder.append(card);
    }
    if (!result.tracks.length) holder.append(node("p","Không có bài nghe đúng bộ lọc. Nếu chọn tập, chỉ hiện bài đã xác định được tập sách.","rb-empty"));
    show("Tìm thấy "+total+" bài nghe · "+result.pdf_track_anchor_count+
        " nhãn Track đúng PDF · "+
        (result.pdf_source_alignment_count-result.pdf_track_anchor_count)+
        " có đoạn bài tập trùng PDF (chưa xác minh số Track) · "+
        "Chọn bài để nghe bằng giọng tổng hợp.");
    pageInfo();
  } catch (e) {
    show("Lỗi danh mục TXT: "+e.message);
  } finally {
    loading=false;
    pageInfo();
  }
}
async function loadTrack(row) {
  $("txtPreview").hidden=false;
  $("txtPreviewTitle").textContent=label(row);
  $("txtSource").textContent="Đang kiểm tra SHA-256 của TXT...";
  $("txtText").textContent="";
  $("txtBrowserSpeak").disabled=true;
  selectedTrack=null;
  stopSpeech();
  try {
    const item=await req("/listening/transcripts/"+encodeURIComponent(row.track_id));
    selectedTrack=item;
    $("txtPreviewTitle").textContent=label(item);
    $("txtText").textContent=item.transcript;
    const proof=item.pdf_evidence||{};
    $("txtSource").textContent=pdfLabel({...item,...proof});
    $("txtBrowserSpeak").disabled=false;
    syncRobotButton();
    $("txtPreview").scrollIntoView({block:"nearest",behavior:"smooth"});
  } catch (e) {
    $("txtSource").textContent="Không đọc được TXT: "+e.message;
    syncRobotButton();
  }
}
function stopSpeech() {
  speechSerial++;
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
    show("Trình duyệt chưa hỗ trợ đọc văn bản TTS.");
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
  show("Máy tính đang đọc bản TXT: "+label(selectedTrack)+" (TTS, không phải MP3 gốc).");
  next();
}
function robotIds() {
  return [...root.querySelectorAll('[name="robotTarget"]:checked')]
    .filter(e=>!e.disabled).map(e=>e.value);
}
function syncRobotButton() {
  $("txtRobotSpeak").disabled=ttsBusy || !selectedTrack || !robotIds().length;
}
async function robotSpeak() {
  if (!selectedTrack) return;
  const ids=robotIds();
  if(!ids.length){show("Chưa chọn robot AlphaMini đã kết nối.");return;}
  ttsBusy=true;syncRobotButton();
  show("Đang gửi bản TXT đã kiểm tra SHA-256 đến "+ids.length+" robot...");
  try {
    const statuses=[];
    for (const id of ids) {
      const result=await req("/robots/"+encodeURIComponent(id)+"/listening/speak-transcript",
                             {track_id:selectedTrack.track_id});
      statuses.push(result.tts_status||"no_ack");
    }
    show(statuses.every(s=>s==="sdk_ack_confirmed")
        ?"SDK đã xác nhận hoàn tất từng đoạn TTS của "+label(selectedTrack)+"."
        :"Lệnh đã gửi, nhưng không phải mọi robot đều xác nhận hoàn tất: "+statuses.join(", "));
  } catch(e) {show("Robot chưa đọc được TXT: "+e.message);}
  finally {ttsBusy=false;syncRobotButton();}
}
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

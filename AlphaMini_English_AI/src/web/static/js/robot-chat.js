
"use strict";
const $=id=>document.getElementById(id);
let reviewRequestedFor="",textPending=false,progressState={},serverOffset=0,lastPollAt=0;
let studyExpired=false,pollTimer=null;
const turnFeedback = window.AlphaMiniChatTurn;
const robotTurnStatus = (text, state) => turnFeedback.status($("amTurnStatus"), text, state);
let dismissedGradeChoice = null;
let lastSpeechText="", scopeApplied=false, unitOptionsVersion=0, reviewedTranscriptKey="";
let rid="web", sid="", busy=false, listening=false, polling=false, lastSignature="", selectedConnected=false, stateVersion=0, forcePollPending=false, hasDevicePreference=false;
for(let i=1;i<=12;i++){$("grade").add(new Option("Lớp "+i,String(i)));}
let reconnectRobotChat=null;
// Chat is always available without a temporary study login. Physical robot
// control continues to use the separate, existing robot authentication.
async function robotFetch(path, options) { return fetch(path, options); }
window.AlphaMiniRobotFetch=robotFetch;
async function api(path,body){
 const headers={};
 if(body!==undefined)headers["Content-Type"]="application/json";
 const response=await robotFetch(path,body===undefined?{cache:"no-store",headers}:{method:"POST",headers,body:JSON.stringify(body)});
 if(!response.ok){
  const messages={400:"Lựa chọn chưa hợp lệ. Bạn thử lại nhé.",401:path==="/api/robot/study/login"?"Mã truy cập chưa đúng.":"Chưa kết nối được với Robot Chat.",403:"Không thể thực hiện thao tác này trong Robot Chat.",404:"Không tìm thấy nội dung.",409:"Chưa thực hiện được. Nếu robot đang nghe, hãy dừng nghe trước.",429:"Bạn thử lại sau một chút nhé."};
  throw Error(messages[response.status]||"AlphaMini chưa phản hồi được. Bạn thử lại nhé.");
 }
 try{return await response.json()}catch{throw Error("AlphaMini chưa phản hồi được. Bạn thử lại nhé.")}
}
function robotPath(action){return "/api/robot/robots/"+encodeURIComponent(rid)+"/assistant/"+action}
function route(name){return "/api/robot/education/"+name+"?robot_id="+encodeURIComponent(rid)}
function scopedReady(){return scopeApplied&&($("source").value!=="official"||!!$("grade").value);}
function updateMessageReplayButtons(){
  // Message DOM nodes survive many poll/update cycles when history is unchanged.
  // Never freeze the disabled state at the moment the answer first renders.
  for(const button of document.querySelectorAll("#messages .rb-msg-play")){
    const id=Number(button.dataset.messageId||0);
    const hasId=Number.isSafeInteger(id)&&id>0;
    const offline=rid!=="web"&&!selectedConnected;
    const speechAvailable=button.dataset.speechAvailable!=="false";
    const disabled=busy||listening||studyExpired||!hasId||offline||!speechAvailable;
    button.disabled=disabled;
    button.setAttribute("aria-disabled",String(disabled));
    button.title=!speechAvailable?"Chỉ xem trên màn hình: chưa có lời đọc phù hợp cho câu trả lời này.":
      !hasId?"Không tìm thấy mã tin nhắn để phát lại.":
      listening?"Robot đang nghe. Nhấn Dừng nghe trước khi đọc lại.":
      busy?"AlphaMini đang xử lý. Hãy thử lại sau khi có câu trả lời.":
      offline?"Robot chưa kết nối. Hãy chọn hoặc kết nối lại thiết bị.":
      button.dataset.vocabularyWord?"Phát âm: "+button.dataset.vocabularyWord:
      button.dataset.trackNumber?"Nghe Track "+button.dataset.trackNumber:
      rid==="web"?"Nghe thử lời nói qua loa máy tính.":
      "Robot đọc lại lời nói đã xác minh của câu trả lời này.";
  }
}
function updateButtons(){const reviewing=rid!=="web"&&listening&&progressState?.phase==="needs_review";const disabled=busy||listening||studyExpired;$("asrLanguage").disabled=disabled||rid==="web";$("reviewSpeech").disabled=disabled||rid==="web";$("send").disabled=disabled;$("apply").disabled=disabled;$("reset").disabled=disabled;$("robot").disabled=busy||listening;$("start").disabled=busy||listening||studyExpired||rid==="web"||!selectedConnected||!scopedReady();$("directListen").disabled=$("start").disabled;$("stop").hidden=!listening;$("stop").disabled=busy||!listening;$("speak").disabled=rid==="web"||!selectedConnected;if($("speak").disabled)$("speak").checked=false;$("repeatSpeech").disabled=disabled||!lastSpeechText||(rid!=="web"&&!selectedConnected);$("browserMic").disabled=disabled||rid!=="web"||!scopedReady();$("send").disabled=(disabled&&!reviewing)||(rid!=="web"&&!scopedReady())||!$("question").value.trim();$("question").readOnly=busy;$("refresh").disabled=disabled;$("source").disabled=disabled;$("grade").disabled=disabled;$("unit").disabled=disabled||$("source").value!=="official"||!$("grade").value||$("grade").value==="all";updateMessageReplayButtons();showDevice()}
function statusText(id,text,state="standby"){const el=$(id);el.textContent=text;el.dataset.state=state}
function err(e){statusText("sideError",e.message||String(e),"error")}
const whisperRequests=new Map(), whisperRetryAfter=new Map();
let whisperReadyFor="",whisperReadyAt=0;
async function prepareWhisper(){
 const status=$("whisperStatus");if(!status)return;
 const target=rid;
 if(target!=="web"&&!selectedConnected){
  if(whisperReadyFor===target)whisperReadyFor="";
  status.textContent="Whisper tự chuẩn bị khi robot kết nối.";return;
 }
 if(whisperReadyFor===target&&Date.now()-whisperReadyAt<60000){status.textContent="Whisper sẵn sàng.";return}
 if(Date.now()<(whisperRetryAfter.get(target)||0))return;
 if(!whisperRequests.has(target)){
  status.textContent="Đang tự chuẩn bị Whisper…";
  const request=(async()=>{
   for(let i=0;i<3;i++){
    try{const response=await robotFetch("/api/robot/asr/prepare",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({robot_id:target})});if(!response.ok)throw Error("Whisper startup failed");return true}
    catch(e){if(i<2)await new Promise(resolve=>setTimeout(resolve,1000*(i+1)))}
   }return false;
  })().finally(()=>whisperRequests.delete(target));whisperRequests.set(target,request);
 }
 const ready=await whisperRequests.get(target);
 if(!ready)whisperRetryAfter.set(target,Date.now()+15000);else whisperRetryAfter.delete(target);
 if(rid===target&&(target==="web"||selectedConnected)){
  if(ready){whisperReadyFor=target;whisperReadyAt=Date.now();status.textContent="Whisper sẵn sàng.";}
  else{whisperReadyFor="";status.textContent="Whisper chưa sẵn sàng. Hệ thống sẽ tự thử lại.";}
 }
}
function setDevicePicker(open, focus=false){
 const panel=$("devicePickerPanel"),button=$("devicePickerToggle");
 panel.hidden=!open;button.setAttribute("aria-expanded",String(open));
 if(focus)(open?$("robot"):button).focus();
}
function setVoicePicker(open, focus=false){
 const panel=$("rbVoiceControls"),button=$("robotMic");
 panel.hidden=!open;button.setAttribute("aria-expanded",String(open));
 if(focus)(open?($("directListen").disabled?$("speak"):$("directListen")):button).focus();
}
let previousDeviceAvailable=null;
function updateCompactDevice(){
 const available=rid==="web"||selectedConnected;
 const button=$("devicePickerToggle");
 const name=rid==="web"?"Mô phỏng":$("robot").selectedOptions[0]?.text.split(" · ")[0]||"Alpha Mini";
 $("currentDeviceName").textContent=name;
 button.dataset.state=rid==="web"?"simulation":available?"ready":"error";
 button.title=(rid==="web"?"Mô phỏng":available?name+" đã kết nối":name+" chưa kết nối")+" · Đổi thiết bị";
 button.setAttribute("aria-label",button.title);
 button.disabled=busy||listening;
 if(!available&&previousDeviceAvailable!==false)setDevicePicker(true);
 if(available&&previousDeviceAvailable===false)setDevicePicker(false);
 previousDeviceAvailable=available;
 const mic=$("robotMic");
 mic.hidden=rid==="web";
 mic.disabled=busy||studyExpired||!selectedConnected||!scopedReady();
 mic.classList.toggle("is-listening",listening);
 mic.title=listening?"Dừng nghe":!selectedConnected?"Robot chưa kết nối":!scopedReady()?"Chọn và khóa phạm vi bài học trước":"Luyện nói với Robot";
 mic.setAttribute("aria-label",mic.title);
 if(mic.hidden||mic.disabled||listening)setVoicePicker(false);
}
function showDevice(){
 updateCompactDevice();
 window.AlphaMiniRobotVoiceUI?.setDevice(rid==="web");
 const text=rid==="web"?"Mô phỏng Alpha Mini · loa máy tính":selectedConnected?"Robot đã kết nối":"Robot chưa kết nối";
 if($("simulatorPanel"))$("simulatorPanel").hidden=rid!=="web";
 statusText("robotStatus",text,selectedConnected?"ready":rid==="web"?"standby":"error");
 const phase=progressState?.phase||"idle";
 let hint="",state="standby";
 if(rid==="web")hint="Mô phỏng: nhập câu hỏi và nghe thử lời nói dự kiến qua loa máy tính, không cần robot.";
 else if(!selectedConnected){hint="Robot chưa kết nối. Bạn có thể dùng chế độ mô phỏng hoặc nhờ giáo viên kết nối.";state="error";}
 else if(listening){
  hint=phase==="waiting_wake"?"Đang chờ “Hello Mini” liên tục. Nói từ khóa để bắt đầu.":phase==="listening_command"?"Robot đang chờ câu hỏi từ micro tích hợp.":phase==="speaking"?"Robot đang đọc câu trả lời.":phase==="thinking"?"Đang tìm câu trả lời từ bài học.":"Đang nghe và xử lý giọng nói…";
  state="busy";
 }else{hint="Robot sẵn sàng. Bấm Nghe ngay để trò chuyện, hoặc bật Hello Mini để gọi robot bằng giọng nói.";state="ready";}
 const element=$("voiceHint");
 if(element){element.textContent=hint;element.dataset.state=state;}
}
function rememberDevice(){hasDevicePreference=true;try{sessionStorage.setItem("alphamini.robot.selected",rid)}catch{}}
function restoreDevice(){try{const stored=sessionStorage.getItem("alphamini.robot.selected");hasDevicePreference=stored!==null;rid=stored||"web"}catch{}}
function showSpeechPreview(text,status,telemetry,messageId){
 lastSpeechText=String(text||"").trim();
 const label=({sdk_ack_confirmed:"Robot đã nhận lời đọc:",delivery_unconfirmed:"Đã gửi lời nói tới robot, chưa xác minh đã phát:",completion_unconfirmed:"Chưa phát thành công — lời nói dự kiến:",error:"Lỗi phát âm thanh — lời nói dự kiến:",not_requested:"Lời nói dự kiến (chưa gửi tới robot):",preview_only:"Lời mô phỏng (không gửi robot):",pending:"Đang gửi lời nói tới robot:"})[status]||"Lời nói dự kiến:";
 $("spokenPreview").textContent=lastSpeechText?label+" "+lastSpeechText:"Chưa có nội dung để robot đọc.";
 if(rid==="web")window.AlphaMiniRobotSimulator?.show(lastSpeechText,telemetry?.language,telemetry?.speech_segments,messageId);
 updateButtons();
}
function make(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e}
function typingBubble(){
 const bubble=make("div",undefined,"rb-typing");
 bubble.id="thinkingBubble";
 bubble.setAttribute("role","status");
 bubble.setAttribute("aria-label","AlphaMini đang xử lý câu hỏi");
 const dots=make("span",undefined,"rb-typing-dots");
 dots.setAttribute("aria-hidden","true");
 for(let i=0;i<3;i++)dots.append(make("span"));
 bubble.append(dots,make("span","AlphaMini đang xử lý câu hỏi…"));
 return bubble;
}
async function robots(){
 const value=await api("/api/robot/robots");
 const rows=Array.isArray(value)?value:value.robots||[];
 const select=$("robot");
 select.replaceChildren(new Option("Mô phỏng Alpha Mini · không cần robot","web"));
 for(const device of rows){
  const id=String(device.robot_id||device.id||"");
  if(!id)continue;
  const connected=device.connected===true;
  const title=String(device.name||"Alpha Mini");
  const displayName=title.startsWith("Edu_")||/\b(?:\d{1,3}\.){3}\d{1,3}\b|https?:|urn:|[a-f0-9]{16,}/i.test(title)?"Alpha Mini":title.slice(0,80);
  const opt=new Option(displayName+(connected?" · Sẵn sàng":" · Ngoại tuyến"),id);
  opt.dataset.connected=String(connected);
  select.add(opt);
 }
 // First visit: prefer a connected robot; never override a user's saved
 // explicit choice of text-only chat on this browser session.
 if(!hasDevicePreference&&rid==="web"){
  const first=rows.find(device=>device.connected===true);
  if(first){rid=String(first.robot_id||first.id||"web");rememberDevice();}
 }
 if(![...select.options].some(option=>option.value===rid))rid="web";
 select.value=rid;
 selectedConnected=select.selectedOptions[0]?.dataset.connected==="true";
 void prepareWhisper();
 updateButtons();
}
async function library(){
 const rows=await api("/api/robot/education/library");
 let number=0;
 for(const r of Array.isArray(rows)?rows:[]){
  const id=r.source_sha256;
  if(typeof id!=="string"||!(/^[a-f0-9]{64}$/).test(id))continue;
  number++;
  const filename=String(r.filename||r.source_filename||"").split(/[\\\\/]/).pop().replace(/\.pdf$/i,"").slice(0,80);
  const name=filename&&!(/^[a-f0-9]{12,}$|https?:|urn:/i).test(filename)?filename:"Tài liệu "+number;
  $("source").add(new Option(name,id));
 }
}
function scopedLabel(){
 const isLibrary=$("source").value!=="official";
 if(!scopeApplied)return "Chọn bài học để hỏi nội dung sách. Trong mô phỏng, em có thể chào hoặc luyện hội thoại ngay.";
 if(isLibrary)return "Đã chọn: tài liệu thư viện.";
 if($("grade").value==="all")return "Đã chọn: Tất cả các lớp (1–12) · tất cả các Unit trong kho.";
 return "Đã chọn: Lớp "+$("grade").value+($("unit").value?", Unit "+$("unit").value:" — tất cả Unit thuộc lớp này")+".";
}
function updateScopeNotice(){
 const node=$("scopeNotice");
 node.textContent=scopedLabel();
 node.dataset.state=scopeApplied?"ready":"warning";
 updateButtons();
}
async function loadUnits(grade,selected=""){
 const epoch=++unitOptionsVersion;
 const input=$("unit");
 input.replaceChildren(new Option("Toàn bộ Unit trong lớp đã chọn",""));
 if(!grade||grade==="all"){input.value="";scopeVisibility();updateButtons();return;}
 try{
  const res=await api("/api/robot/education/units?grade="+encodeURIComponent(grade));
  if(epoch!==unitOptionsVersion||$("grade").value!==String(grade))return;
  for(const row of res.units||[]){
   if(Number.isInteger(row.unit)&&row.unit>=1&&row.unit<=30){
    input.add(new Option("Unit "+row.unit+" — "+String(row.title||"Bài học")+" · Tập "+row.volume,String(row.unit)));
   }
  }
  input.value=[...input.options].some(item=>item.value===String(selected))?String(selected):"";
 }catch(error){
  if(epoch===unitOptionsVersion)statusText("sideError","Không đọc được danh mục Unit: "+error.message,"error");
 }finally{if(epoch===unitOptionsVersion){scopeVisibility();updateButtons();}}
}
function scopeUI(s){
 $("source").value=s.library_source||"official";
 $("grade").value=s.all_grades?"all":s.grade_scope??"";
 scopeApplied=!!(s.library_source||s.grade_scope||s.all_grades);
 scopeVisibility();
 void loadUnits(s.all_grades?"all":s.grade_scope||"",s.unit_scope??"");
 updateScopeNotice();
}
function scopeVisibility(){
 const isLibrary=$("source").value!=="official";
 const allGrades=$("grade").value==="all";
 $("gradeLabel").classList.toggle("hidden",isLibrary);
 $("unitLabel").classList.toggle("hidden",isLibrary);
 if(allGrades)$("unit").value="";
 $("unit").disabled=isLibrary||allGrades||!$("grade").value;
}
function markScopeDirty(){
 scopeApplied=false;
 $("session").textContent="Chưa áp dụng phạm vi mới";
 updateScopeNotice();
}

function groupLegacyTenseAnswer(raw){
  // Previously saved 12-tense answers used chronological ordering.
  // Reorder only this exact 12-item reference catalog in the VISUAL layer.
  // This does not mutate cached answers, citations, or robot speech.
  if(!raw.includes("**Công thức các thì tiếng Anh — kiến thức tham khảo đã chuẩn hóa**")
      || /^\*\*(?:I|II|III|IV)\.\s+Nhóm thì\s+/imu.test(raw)){
    return raw;
  }
  const lines=raw.replace(/\r\n?/gu,"\n").split("\n");
  const headers=[];
  for(let index=0;index<lines.length;index++){
    const heading=lines[index].trim().match(
      /^\*\*(\d{1,2})\.\s+[^*\n]+\((Present|Past|Future)\s+(Simple|Continuous|Perfect Continuous|Perfect)\)\*\*$/iu
    );
    if(heading)headers.push({index,period:heading[2].toLowerCase(),
      family:heading[3].toLowerCase().replace(" ","-")});
  }
  if(headers.length!==12||new Set(headers.map(h=>h.period+":"+h.family)).size!==12){
    return raw;
  }
  const tailStart=lines.findIndex((line,index)=>index>headers[11].index
    && /^\*\*(?:Ký hiệu|Xuất xứ):\*\*/iu.test(line.trim()));
  if(tailStart<0)return raw;
  const families=[
    ["simple","Nhóm thì đơn (Simple)"],
    ["continuous","Nhóm thì tiếp diễn (Continuous)"],
    ["perfect","Nhóm thì hoàn thành (Perfect)"],
    ["perfect-continuous","Nhóm thì hoàn thành tiếp diễn (Perfect Continuous)"]
  ];
  const periods=["present","past","future"];
  const groups=[];
  let number=0;
  for(const [family,label] of families){
    const segments=[];
    for(const period of periods){
      const record=headers.find(h=>h.family===family&&h.period===period);
      if(!record)return raw;
      const next=headers.find(h=>h.index>record.index);
      const block=lines.slice(record.index,next?next.index:tailStart).join("\n").trim();
      segments.push(block.replace(/^\*\*\d{1,2}\.\s+/u,"**"+(++number)+". "));
    }
    groups.push("**"+label+"**\n\n"+segments.join("\n\n"));
  }
  return [lines.slice(0,headers[0].index).join("\n").trim(),
          ...groups,lines.slice(tailStart).join("\n").trim()]
         .filter(Boolean).join("\n\n");
}

/* Workbench Chat and Robot Chat now share the same safe QA Markdown
 * renderer. Only this DISPLAY projection reflows source-backed textbook
 * data; it never alters stored Core responses or signed robot TTS.
 */
function robotOmitUnavailableSections(raw){
  // Source-grounded CONTENT stays untouched. Only known no-data placeholders
  // and their now-empty headings are omitted from the student display.
  // This also cleans older messages already stored in chat history.
  const unavailable=/^(?:Sách tập trung vào nghe, đọc và nói từ\/câu ngắn;|chưa thấy mẫu cấu trúc đủ rõ|Chưa đọc được danh sách từ riêng|Chưa tìm được đoạn văn hoặc hội thoại đủ liền mạch|Chưa tìm được đoạn đọc liền mạch|Chưa lấy được mẫu câu hoàn chỉnh|Chưa xác định được danh sách từ vựng|Chưa xác minh được tên điểm ngữ pháp|Bài học hiện có một phần đọc đủ rõ|Unit này chủ yếu có \*\*bài đọc theo nhịp|Chưa tìm thấy mẫu cấu trúc|Em hãy xem phần Reading của bài học trong sách|Hãy mở phần Reading trong sách để đọc nguyên văn|Từ vựng:\*\* Không tìm được mục từ)/iu;
  const unknownRole=/^\*\*(?:Người đọc|Người hát):\*\*\s*(?:Bài luyện đọc theo nhịp, sách không chỉ định|Lời bài hát không phân vai)/iu;
  const heading=/^#{2,4}\s+(?:\d{1,2}\.\s+)?(?:Từ vựng(?: cần học)?|Mẫu câu và ngữ pháp thực hành|Ngữ pháp|Luyện đọc|Một đến hai đoạn luyện đọc từ sách|Bài đọc và luyện đọc)\s*$/iu;
  const out=[];
  let section=null;
  let sectionCount=0;
  const flush=()=>{
    if(!section)return;
    const meaningful=section.lines.filter(line=>line.trim()
      && !unavailable.test(line.trim()) && !unknownRole.test(line.trim()));
    if(meaningful.length){
      sectionCount++;
      const cleanHeading=section.heading.replace(
        /^(#{2,4}\s+)\d{1,2}\.\s+/u,
        (_,prefix)=>prefix+sectionCount+". "
      );
      out.push(cleanHeading,...section.lines.filter(line=>
        !unavailable.test(line.trim())&&!unknownRole.test(line.trim())));
    }
    section=null;
  };
  let compact=String(raw||"").replace(/\r\n?/gu,"\n");
  // Compact generated exercise annotations in all saved Unit/Review
  // messages, including questions that did not request answer keys.
  const exerciseMarkup=/^(?:#{2,4}\s+(?:Bài\s+\d+\s*[–-]|(?:\d+\.\s*)?Bài tập(?:\s|$)|Ôn tập và thực hành)|\*\*Bài \d+ · PDF trang)/mu;
  if(exerciseMarkup.test(compact)){
    compact=compact.split(/(?=^### Bài \d+\s*[–-])/gmu).map(chunk=>{
      if(!/^### Bài \d+\s*[–-]/u.test(chunk))return chunk;
      const header=chunk.match(/^### Bài [^\n]+/u)?.[0];
      if(!header)return chunk;
      const scope=chunk.match(/^\*Unit \d+ · PDF trang ([\d,– -]+)\*$/mu);
      const source=chunk.match(/^\*Nguồn: Global Success[^\n]*?trang PDF ([\d,– -]+)\.\*$/mu);
      const location=scope?.[1]||source?.[1];
      if(location&&!header.includes("PDF trang"))chunk=chunk.replace(header,header+" (PDF trang "+location.trim()+")");
      if(location){
        if(scope)chunk=chunk.replace(scope[0],"");
        if(source)chunk=chunk.replace(source[0],"");
      }
      return chunk;
    }).join("");
    const redundant=/^\*(?:Hai cột là (?:danh sách|các lựa chọn) độc lập|Dấu ____ là vị trí trống nhận diện|Dấu · phân cách các ô chữ cùng hàng|Các ô trống là vị trí chưa có chữ OCR|Nếu bài có tranh hoặc biểu tượng|Không gán đáp án dựa vào vị trí|Câu chữ lấy từ SourceBlock|Nội dung từ sách \(OCR\)|Một số đoạn được hiệu chỉnh|Một số khoảng trắng được chuẩn hóa|Đề bài và các lựa chọn đã đối chiếu|Có thể luyện bằng văn bản; bố cục PDF|Bố cục\/nội dung được AI đối chiếu|Không phải đáp án chính thức của nhà xuất bản)[^\n]*\*\n?/gmu;
    compact=compact.replace(redundant,"")
      .replace(/^Lời giải biên soạn từ câu hỏi[^\n]*\n?/gmu,"")
      .replace(/^\*\*Phạm vi bài tập:\*\*[^\n]*\n?/gmu,"")
      .replace(/^\*\*Giới hạn:\*\* Toàn bộ mục được nhận diện theo sách[^\n]*\n?/gmu,"")
      .replace(/^\*\*Dẫn chứng cuối phần:\*\* PDF trang [\d, –-]+\.\n?/gmu,"")
      .replace(/^\*Căn cứ: trang PDF [\d, –-]+\.\*\n?/gmu,"")
      .replace(/^\*Chưa nhận diện đủ lựa chọn của câu này từ OCR\.\*$/gmu,"Câu này chưa đủ lựa chọn.")
      .replace(/^\*(?:Bố cục OCR chưa đủ để dựng bài tập này|Có đoạn OCR rời)[^\n]*\*$/gmu,"Chưa đủ nội dung đề bài.")
      .replace(/^\*Cần bản ghi âm để xác định phương án đúng[^\n]*\*$/gmu,"Cần nghe bài để chọn đáp án.")
      .replace(/^\*{1,2}Lưu ý:\*{0,2}\s*([^\n]+)$/gmu,(_,note)=>{
        const clean=note.replace(/\*+$/u,"");const needed=[];
        if(/Cần (?:audio|âm thanh|bản ghi âm)/iu.test(clean))needed.push("Cần nghe bài để trả lời.");
        if(/(?:Cần|Có thể cần) hình/iu.test(clean))needed.push("Cần xem hình trong sách.");
        if(/chưa nhận diện đủ nội dung|chỉ dẫn OCR có thể bị cắt|không khớp RDF/iu.test(clean))needed.push("Chưa đủ nội dung đề bài.");
        if(/được đề bài dẫn chiếu/iu.test(clean))needed.push("Cần văn bản được đề bài dẫn chiếu.");
        if(/định dạng gốc/iu.test(clean))needed.push("Cần xem phần đánh dấu trong sách.");
        return needed.join(" ");
      });
  }
  for(const row of compact.split("\n")){
    let line=row;
    // Administrative OCR/IPA caveats belong in evidence metadata, not in a
    // children's lesson. Preserve the actual source citation before them.
    if(/\b(?:Những nghĩa chỉ có bản OCR|Một số nghĩa được đối chiếu|Một số phiên âm tham khảo)\b/u.test(line)){
      line=line.split(/\s+(?=Những nghĩa chỉ có bản OCR|Một số nghĩa được đối chiếu|Một số phiên âm tham khảo)/u)[0];
    }
    if(/^(?:\*\*)?Nguồn(?: sách)?:/iu.test(line.trim())){
      flush(); out.push(line); continue;
    }
    if(heading.test(line.trim())){
      flush(); section={heading:line,lines:[]};continue;
    }
    if(/^#{1,6}\s/u.test(line.trim())){
      flush();
      out.push(line); continue;
    }
    if(unavailable.test(line.trim())||unknownRole.test(line.trim()))continue;
    if(section)section.lines.push(line);
    else out.push(line);
  }
  flush();
  return out.join("\n").replace(/\n{3,}/gu,"\n\n").trim();
}

function robotWorkspaceMarkdown(raw){
  let content=String(raw||"").replace(/\r\n?/gu,"\n");
  const curated=/\*\*Công thức (?:các thì tiếng Anh|thì (?:Hiện tại|Quá khứ|Tương lai))/iu.test(content);
  if(curated){
    content=content.replace(
      "KB chưa xác minh được câu trả lời trong lượt này. Đây chỉ là nội dung đối chiếu từ Dataset sách:",""
    );
  }
  content=groupLegacyTenseAnswer(content);
  content=robotOmitUnavailableSections(content);
  if(curated){
    content=content.replace(/^\*\*(?:I|II|III|IV)\.\s+(Nhóm thì )/gmu,"**$1")
      .replace(/^\*\*\d{1,2}\.\s+(?=(?:Hiện tại|Quá khứ|Tương lai))/gmu,"**")
      .replace(/^\s*[-•]\s+\*\*(Khẳng định|Phủ định|Nghi vấn)\s*\((?:\+|−|-|\?)\):\*\*/gmu,"**$1:**")
      .replace(/^\*\*Ký hiệu:\*\*/gmu,"**Cách hiểu công thức:**");
  }
  const out=[];
  let section="other";
  let missingMeanings=0,missingIpa=0;
  const endVocabulary=()=>{
    // Unknown IPA/meaning fields are absent from the lesson, not rendered
    // as placeholders or a repeated warning. Verification stays in Core.
    missingMeanings=0;missingIpa=0;
  };
  for(const input of content.split("\n")){
    const text=input.trim();
    if(!text){out.push("");continue;}
    if(/^[-•]$/u.test(text))continue; // OCR layout noise, never content.
    const heading=text.match(/^#{1,6}\s+(.+)$/u);
    if(heading){
      endVocabulary();
      const headingText=heading[1];
      section=/từ vựng|vocabulary|wordlist/iu.test(headingText)?"vocab":
        /luyện đọc|bài đọc|bài hát|reading|dialogue/iu.test(headingText)?"reading":"other";
      out.push("","## "+headingText,"");
      continue;
    }
    if(/^\*\*Unit\s+\d{1,2}\s*[—–-][^*]+\*\*/iu.test(text)){
      endVocabulary();
      out.push("","## "+text,"");
      continue;
    }
    if(/^\*\*Từ vựng trong Wordlist[^*]*\*\*:?\s*$/iu.test(text)){
      endVocabulary();
      section="vocab";
      out.push("","### "+text,"");
      continue;
    }
    if(/^\*\*(?:Đoạn\s+\d+|Bài đọc|Lời bài hát)\b[^*]+\*\*$/iu.test(text)){
      endVocabulary();
      section="reading";
      out.push("","### "+text,"");
      continue;
    }
    if(section==="vocab"){
      const entry=text.match(/^[-•]\s+\*\*([a-z][^*\n]{0,79})\*\*\s*(?:[—–-]\s*(.*))?$/iu);
      if(entry){
        const word=entry[1].trim();
        const fields=String(entry[2]||"").split(/\s+[—–]\s+/u).map(x=>x.trim()).filter(Boolean);
        let ipa="",meaning="",noIpa=false,noMeaning=false;
        for(const field of fields){
          if(/^IPA:\s*chưa có nguồn đối chiếu/iu.test(field))noIpa=true;
          else if(/^\/[^/\n]+\/$/u.test(field))ipa=field;
          else if(/^Nghĩa:\s*OCR chưa đối chiếu/iu.test(field)
                  ||/^chưa có nghĩa đối chiếu từ nguồn/iu.test(field))noMeaning=true;
          else if(/^Nghĩa:\s*/iu.test(field))meaning=field.replace(/^Nghĩa:\s*/iu,"").trim();
          else if(field)meaning=field;
        }
        if(!ipa||noIpa)missingIpa++;
        if(!meaning||noMeaning)missingMeanings++;
        out.push("- **"+word+"**"+(ipa?" · "+ipa:"")+(meaning?" — "+meaning:""));
        continue;
      }
    }
    const lyric=text.match(/^[-•]\s+\*\*Dòng\s*(\d+):\*\*\s*(.+)$/iu);
    if(lyric){
      endVocabulary();
      section="reading";
      out.push(lyric[1]+". "+lyric[2]);
      continue;
    }
    if(section==="vocab"&&/^(?:\*\*)?Nguồn\s*:/iu.test(text)){
      endVocabulary();
      section="other";
    }

    const family=/^\*\*(?:(?:I|II|III|IV)\.\s+)?Nhóm thì\s+[^*]+\*\*$/iu.test(text);
    const tense=/^\*\*(?:\d{1,2}\.\s+)?(?:Hiện tại|Quá khứ|Tương lai)\s+[^*]*\*\*$/iu.test(text);
    const standalone=/^\*\*[^*]{3,140}\*\*:?\s*$/u.test(text)
      && !/^\*\*(?:Lưu ý|Ký hiệu|Cách hiểu công thức|Nguồn|Phạm vi tra cứu|Xuất xứ|Người đọc|Người hát|Người nói|Bài nghe)\s*:/iu.test(text);
    if(family){
      out.push("","## "+text,"");
    }else if(tense||standalone){
      out.push("","### "+text,"");
    }else{
      out.push(text);
    }
  }
  endVocabulary();
  return out.join("\n").replace(/\n{3,}/gu,"\n\n").trim();
}

function vocabularyReplayButton(message,title){
  const head=String(title||"").replace(/\s+\([^()]*\)\s*$/u,"").trim();
  const word=(message.vocabulary_replay_words||[]).find(w=>w.toLowerCase()===head.toLowerCase());
  const id=Number(message.id??message.message_id);
  if(!word||!Number.isSafeInteger(id)||id<1)return null;
  const button=make("button",undefined,"rb-msg-play rb-vocab-play");
  button.type="button";
  button.dataset.messageId=String(id);
  button.dataset.vocabularyWord=word;
  button.dataset.speechAvailable="true";
  button.setAttribute("aria-label","Phát âm: "+word);
  button.title="Phát âm: "+word;
  button.textContent="🔊";
  button.disabled=busy||listening||studyExpired||(rid!=="web"&&!selectedConnected);
  button.addEventListener("click",()=>{
    if(button.disabled||busy||listening||studyExpired)return;
    const session=sid,device=rid;
    operation(async()=>{
      const request={robot_id:device,session_id:session,message_id:id,word};
      const reply=await api("/api/robot/education/"+(device==="web"?"preview-word":"speak-word"),request);
      if(reply.session_id!==sid||reply.word!==word||reply.spoken_text!==word||rid!==device)
        throw Error("Lượt phát âm đã thay đổi.");
      if(device==="web"){
        if(reply.delivery!=="browser_simulation_only")throw Error("Không thể nghe thử.");
        window.AlphaMiniRobotSimulator?.show(word,"en",reply.spoken_telemetry?.speech_segments,id,{word,session_id:session});
        window.AlphaMiniRobotSimulator?.play();
      }else{
        statusText("chatError",reply.tts_status==="sdk_ack_confirmed"?
          "Robot đã nhận yêu cầu phát âm: "+word:"Chưa xác nhận robot đã đọc từ này.",
          reply.tts_status==="sdk_ack_confirmed"?"success":"warning");
      }
    });
  });
  return button;
}
function listeningReplayButton(message,track){
  const id=Number(message.id??message.message_id);
  if(!Number.isSafeInteger(id)||id<1||!track?.track_id)return null;
  const button=make("button","🔊","rb-msg-play rb-inline-listen rb-track-play");
  button.type="button";button.dataset.messageId=String(id);button.dataset.trackNumber=String(track.track_number);
  button.dataset.speechAvailable="true";
  button.setAttribute("aria-label","Nghe Track "+track.track_number);button.title="Nghe Track "+track.track_number;
  button.disabled=busy||listening||studyExpired||(rid!=="web"&&!selectedConnected);
  button.addEventListener("click",()=>{
    if(button.disabled||busy||listening||studyExpired)return;
    const session=sid,device=rid;
    operation(async()=>{
      const request={robot_id:device,session_id:session,message_id:id,track_id:track.track_id};
      const reply=await api("/api/robot/education/"+(device==="web"?"preview-track":"speak-track"),request);
      if(reply.session_id!==sid||reply.track_id!==track.track_id||rid!==device)throw Error("Lượt nghe đã thay đổi.");
      if(device==="web"){
        if(reply.delivery!=="browser_simulation_only"||!reply.spoken_text)throw Error("Không thể nghe thử.");
        window.AlphaMiniRobotSimulator?.show(reply.spoken_text,"en",reply.spoken_telemetry?.speech_segments,id,{track_id:track.track_id,session_id:session});
        window.AlphaMiniRobotSimulator?.play();
      }else statusText("chatError",reply.tts_status==="sdk_ack_confirmed"?"Robot đã nhận bài nghe.":"Chưa xác nhận robot đã đọc xong.",reply.tts_status==="sdk_ack_confirmed"?"success":"warning");
    });
  });
  return button;
}
function attachInlineListening(content,message){
  const tracks=message.listening_replay_tracks||[];
  const candidates=Array.from(content.querySelectorAll(".qa-markdown p,.qa-markdown h1,.qa-markdown h2,.qa-markdown h3,.qa-markdown h4,.qa-markdown li"));
  const used=new Set();
  for(const node of candidates){
    const text=String(node.textContent||"").trim();
    const direct=/^Bản TXT bài nghe[^\n]*\bTrack\s+(\d+)\b/iu.exec(text);
    const link=/Bản nghe bằng văn bản:\s*Track(?: gợi ý)?\s+(\d+)\s*\(PDF(?: trang)?\s+(\d+)/iu.exec(text);
    if(!direct&&!link)continue;
    const track=tracks.find(t=>t.direct===Boolean(direct)&&Number(t.track_number)===Number((direct||link)[1])&&(direct||Number(t.page)===Number(link[2])));
    if(!track||used.has(track.track_id))continue;
    const button=listeningReplayButton(message,track);
    if(button){node.append(" ",button);used.add(track.track_id);}
  }
  // Plain lexical bullets also receive a speaker where the exact term is
  // source-bound, even when the card renderer does not recognize the layout.
  for(const li of content.querySelectorAll(".qa-markdown li")){
    if(li.querySelector(".rb-vocab-play"))continue;
    const term=li.querySelector("strong");
    if(!term)continue;
    const button=vocabularyReplayButton(message,term.textContent);
    if(button){button.classList.add("rb-inline-listen");term.after(" ",button);}
  }
}
function robotAnswerContent(raw,message){
  const renderer=(typeof window!=="undefined"&&window.AlphaMiniQAMarkdown)
    ? window.AlphaMiniQAMarkdown:null;
  if(renderer&&typeof renderer.render==="function"){
    const block=make("div",undefined,"rb-msg-text rb-workspace-answer");
    // The shared renderer HTML is a fixed safe subset: every raw KB value
    // passes through escapeHtml BEFORE Markdown tags are generated.
    block.insertAdjacentHTML("beforeend",renderer.render(robotWorkspaceMarkdown(raw)));
    // A single presentation layer for lists, vocabulary, evidence, grammar
    // and comparisons; the original KB response/history stays untouched.
    window.AlphaMiniAnswerLayout?.enhance(block,title=>vocabularyReplayButton(message,title));
    attachInlineListening(block,message);
    return block;
  }
  return robotLegacyAnswerContent(raw);
}

function robotLegacyAnswerContent(raw){
  // Render source-complete lesson answers as compact, readable text.
  // IMPORTANT: this is presentation ONLY; signed English vocabulary TTS is
  // independently generated from Core evidence and is never changed here.
  const wrap=make("div",undefined,"rb-msg-text rb-readable-answer");
  let content=robotOmitUnavailableSections(String(raw||""));
  // Legacy graph answer carried a misleading text-book Dataset banner.
  if(content.includes("**Công thức các thì tiếng Anh — kiến thức tham khảo đã chuẩn hóa**")){
    content=content.replace(
      "KB chưa xác minh được câu trả lời trong lượt này. Đây chỉ là nội dung đối chi từ Dataset sách:",""
    ).replace(
      "KB chưa xác minh được câu trả lời trong lượt này. Đây chỉ là nội dung đối chiếu từ Dataset sách:",""
    );
  }
  content=groupLegacyTenseAnswer(content);
  const curatedFormula=/\*\*Công thức (?:các thì tiếng Anh|thì (?:Hiện tại|Quá khứ|Tương lai))/iu.test(content);
  if(curatedFormula){
    content=content.replace(/^\*\*(?:I|II|III|IV)\.\s+(Nhóm thì )/gmu,"**$1")
      .replace(/^\*\*\d{1,2}\.\s+(?=(?:Hiện tại|Quá khứ|Tương lai))/gmu,"**")
      .replace(/^\s*[-•]\s+\*\*(Khẳng định|Phủ định|Nghi vấn)\s*\((?:\+|−|-|\?)\):\*\*/gmu,"**$1:**")
      .replace(/^\*\*Ký hiệu:\*\*/gmu,"**Cách hiểu công thức:**");
  }

  // A real <strong> is safe, but global robot CSS gives ALL strong elements
  // display:block. The scoped CSS below explicitly restores inline flow.
  function appendEmphasis(parent,source){
    const text=String(source||"");
    let pos=0;
    for(const mark of text.matchAll(/\*\*([^*\n]+)\*\*/gu)){
      if(mark.index>pos)parent.append(make("span",text.slice(pos,mark.index)));
      parent.append(make("strong",mark[1],"rb-chat-bold"));
      pos=mark.index+mark[0].length;
    }
    if(pos<text.length)parent.append(make("span",text.slice(pos)));
  }
  function appendLine(text,css){
    const element=make("div",undefined,"rb-chat-line "+css);
    appendEmphasis(element,text);
    wrap.append(element);
    return element;
  }

  const lines=content.replace(/\r\n?/gu,"\n").split("\n");
  let section="other";
  let pendingGap=false;
  let lastKind="";
  let missingGloss=0,missingIpa=0;

  function glossaryStatus(){
    // Legacy fallback still omits absent fields, never repeats missing-data
    // diagnostics as lesson prose.
    missingGloss=0;missingIpa=0;
  }
  function paragraphGap(kind){
    // Source has blank separators, but each vocabulary/reading line is NOT
    // a separate paragraph and must not receive large vertical blank spaces.
    if(pendingGap&&lastKind&&
       !["vocab","reading","formula"].includes(lastKind)&&
       !["vocab","reading","formula"].includes(kind)){
      wrap.append(make("div",undefined,"rb-chat-line rb-chat-gap"));
    }
    pendingGap=false;
    lastKind=kind;
  }

  for(const sourceLine of lines){
    const rawLine=sourceLine.trim();
    if(!rawLine){
      pendingGap=true;
      continue;
    }
    if(/^[-•]$/u.test(rawLine)){
      // OCR/Markdown separator, not a textbook reading or a word.
      continue;
    }
    const headingMatch=rawLine.match(/^#{1,6}\s+(.+)$/u);
    if(headingMatch){
      glossaryStatus();
      const title=headingMatch[1].trim();
      section=/từ vựng|vocabulary|wordlist/iu.test(title)?"vocab":
        /luyện đọc|bài đọc|bài hát|lời bài hát|reading|dialogue/iu.test(title)?"reading":"other";
      paragraphGap("heading");
      appendLine(title,"rb-chat-heading");
      continue;
    }
    const legacyUnit=/^\*\*Unit\s+\d{1,2}\s*[—–-]\s+[^*]+\*\*/iu.test(rawLine);
    const sectionTitle=/^\*\*(?:Đoạn\s+\d+|Bài đọc|Lời bài hát)\b[^*]+\*\*$/iu.test(rawLine);
    const vocabTitle=/^\*\*Từ vựng trong Wordlist[^*]*\*\*:?\s*$/iu.test(rawLine);
    if(legacyUnit||sectionTitle||vocabTitle){
      if(!vocabTitle)glossaryStatus();
      if(vocabTitle)section="vocab";
      if(sectionTitle)section="reading";
      paragraphGap("heading");
      appendLine(rawLine,legacyUnit?"rb-chat-unit-title":
        sectionTitle?"rb-reading-heading":"rb-chat-subheading");
      continue;
    }

    // Provenance-bound vocabulary bullets: never separate '-' from the word
    // or place IPA/meaning on another line. Missing OCR fields are summarised
    // once, NOT shown as ten identical student-facing error messages.
    if(section==="vocab"){
      const vocab=rawLine.match(/^[-•]\s+\*\*([a-z][^*\n]{0,79})\*\*\s*(?:[—–-]\s*(.*))?$/iu);
      if(vocab){
        const word=vocab[1].trim();
        const fields=String(vocab[2]||"").split(/\s+[—–]\s+/u).map(x=>x.trim()).filter(Boolean);
        let ipa="",meaning="",missingM=false,missingP=false;
        for(const field of fields){
          if(/^IPA:\s*chưa có nguồn đối chiếu/iu.test(field)){
            missingP=true;
          }else if(/^\/[^/\n]+\/$/u.test(field)){
            ipa=field;
          }else if(/^Nghĩa:\s*OCR chưa đối chiếu/iu.test(field)
                ||/^chưa có nghĩa đối chiếu từ nguồn/iu.test(field)){
            missingM=true;
          }else if(/^Nghĩa:\s*/iu.test(field)){
            meaning=field.replace(/^Nghĩa:\s*/iu,"").trim();
          }else if(field){
            meaning=field;
          }
        }
        if(!ipa&&!missingP)missingP=true;
        if(!meaning&&!missingM)missingM=true;
        if(missingM)missingGloss++;
        if(missingP)missingIpa++;
        paragraphGap("vocab");
        const line=make("div",undefined,"rb-chat-line rb-vocab-compact-row");
        line.append(make("strong",word==="i"?"I":word,"rb-chat-bold rb-vocab-compact-word"));
        if(ipa)line.append(make("span","  "+ipa,"rb-vocab-compact-ipa"));
        if(meaning)line.append(make("span","— "+meaning,"rb-vocab-compact-meaning"));
        wrap.append(line);
        continue;
      }
    }

    // Preserve who reads/sings: the source metadata line remains intact.
    // One reading/song sentence occupies one compact line, with its line
    // number INLINE rather than as a separate block with a lone dash.
    const reading=rawLine.match(/^[-•]\s+\*\*Dòng\s*(\d+):\*\*\s*(.+)$/iu);
    if(reading){
      if(section==="vocab")glossaryStatus();
      section="reading";
      paragraphGap("reading");
      const line=make("div",undefined,"rb-chat-line rb-reading-compact-row");
      line.append(make("span",reading[1]+". ","rb-reading-index"));
      appendEmphasis(line,reading[2]);
      wrap.append(line);
      continue;
    }

    if(section==="vocab"&&/^(?:\*\*)?Nguồn:/iu.test(rawLine)){
      glossaryStatus();
      section="other";
    }
    const formulaTitle=/^\*\*Công thức (?:các thì tiếng Anh|thì (?:Hiện tại|Quá khứ|Tương lai))/iu.test(rawLine);
    const familyHeading=/^\*\*(?:(?:I|II|III|IV)\.\s+)?Nhóm thì\s+[^*]+\*\*$/iu.test(rawLine);
    const tenseHeading=/^\*\*(?:\d{1,2}\.\s+)?(?:Hiện tại|Quá khứ|Tương lai)\s+[^*]*\*\*$/iu.test(rawLine);
    const variantHeading=/^\*\*Động từ (?:thường|to be):\*\*$/iu.test(rawLine);
    const formulaLine=/^(?:[-•]\s*)?\*\*(?:Khẳng định|Phủ định|Nghi vấn)(?:\s|\(|:)/iu.test(rawLine);
    const lineHeading=/^\*\*[^*]{3,120}\*\*:?\s*$/u.test(rawLine)
      && !/^\*\*Phạm vi tra cứu:/iu.test(rawLine);
    const meta=/^(?:\*\*)?(?:Lưu ý|Ký hiệu|Cách hiểu công thức|Xuất xứ|Nguồn|Phạm vi tra cứu)\s*:/iu.test(rawLine);
    const notice=/^(?:KB chưa xác minh được|Nguồn tham khảo:)/iu.test(rawLine);
    const role=/^\*\*(?:Người đọc|Người hát|Người nói|Bài nghe):/iu.test(rawLine);
    let kind="copy",cls="rb-chat-copy";
    if(formulaTitle){kind="heading";cls="rb-answer-title";}
    else if(familyHeading){kind="heading";cls="rb-grammar-family";}
    else if(tenseHeading){kind="heading";cls="rb-grammar-tense";}
    else if(variantHeading){kind="heading";cls="rb-grammar-variant";}
    else if(formulaLine){kind="formula";cls="rb-grammar-formula";}
    else if(meta){kind="meta";cls="rb-answer-meta";}
    else if(notice){kind="meta";cls="rb-answer-notice";}
    else if(role){kind="reading";cls="rb-reading-attribution";}
    else if(lineHeading){kind="heading";cls="rb-chat-subheading";}
    paragraphGap(kind);
    // Original meaningful source sentences retained; delete only a decorative
    // Markdown bullet prefix when it is not a read-aloud numbered lyric.
    const visible=rawLine.replace(/^\s*[-•]\s+(?=\*\*)/u,"")
      .replace(/^>\s?/u,"");
    appendLine(visible,cls);
  }
  glossaryStatus();
  return wrap;
}

let animatedRobotMessageKeys = new Set();
let robotHistoryInitialized = false;
function pendingVoiceTurn(assistant){
 if(assistant.voice_mode==="text")return {text:null,review:false};
 const review=Boolean(assistant.transcript_pending&&(!assistant.running||assistant.phase==="needs_review"));
 return {text:review?assistant.transcript_pending:assistant.phase==="thinking"&&assistant.running?assistant.last_user_text:null,review};
}

function render(rows,pending,pendingReview=false){
  const newKeys = new Set(rows.map(m => String(m.id ?? m.message_id ?? "") + ":" + m.role + ":" + String(m.content ?? "")));
  const animateKeys = robotHistoryInitialized ? new Set([...newKeys].filter(key => !animatedRobotMessageKeys.has(key))) : new Set();
  animatedRobotMessageKeys = newKeys;
  robotHistoryInitialized = true;
   const signature=JSON.stringify([rows.map(m=>[m.id||m.message_id,m.role,m.content,m.speech_available,m.speech_status,m.scope_choice,m.vocabulary_replay_words,m.listening_replay_tracks]),pending,pendingReview,$("grade").value,$("unit").value,$("source").value]);
  if(signature===lastSignature)return;
  lastSignature=signature;
  const root=$("messages");
  const nearBottom=root.scrollHeight-root.scrollTop-root.clientHeight<100;
  const oldTop=root.scrollTop;
  root.replaceChildren();
  if(!rows.length&&!pending){
    const welcome=make("section",undefined,"rb-welcome");
    const avatar=make("span",undefined,"rb-avatar");
    const image=document.createElement("img");
    image.src="/static/alphamini-robot-64.png";image.alt="";image.width=44;image.height=44;
    avatar.append(image);
    welcome.append(avatar,make("h2","Hôm nay mình học gì cùng AlphaMini?"),
      make("p","Chọn một câu hỏi gợi ý hoặc đặt câu hỏi của riêng bạn. AlphaMini có thể đọc đáp án để bạn nghe và luyện nói!","muted"));
    const suggestions=make("div",undefined,"rb-suggestions");
    for(const q of ["Từ book có nghĩa là gì?","Lấy từ vựng Unit 1 lớp 3",
      "Unit 3 lớp 7 học gì?","Lấy 2 câu mẫu Unit 1 lớp 3"]){
      const button=make("button",q,"secondary");button.type="button";
      button.onclick=()=>{if(busy||listening)return;$("question").value=q;updateButtons();$("question").focus()};
      suggestions.append(button);
    }
    welcome.append(suggestions);root.append(welcome);return;
  }
  for(const message of rows){
    const user=message.role==="user";
    const messageKey = String(message.id ?? message.message_id ?? "") + ":" + message.role + ":" + String(message.content ?? "");
    const div=make("article",undefined,"msg"+(user?" user":"")+(animateKeys.has(messageKey)?" rb-enter":""));
    const label=make("strong",user?"Bạn":"AlphaMini");
    const content=user?make("div",String(message.content||""),"rb-msg-text"):robotAnswerContent(message.content,message);
    const messageHead=make("div",undefined,"rb-message-head");
    if(user)div.append(label,content);
    else{messageHead.append(label);div.append(messageHead,content);}
     const speechLabel=({
       sdk_ack_confirmed:"Robot đã nhận yêu cầu đọc",
       delivery_unconfirmed:"Đã gửi lời đọc · chưa xác nhận phát",
       completion_unconfirmed:"Chưa xác nhận robot đọc xong",
       error:"Gặp lỗi khi gửi lời đọc",
     })[message.speech_status];
     if(!user&&speechLabel)messageHead.append(make("small",speechLabel,"muted"));
    if (!user && message.scope_choice) {
      const info=message.scope_choice;
      const messageId=message.id??message.message_id;
      const scopeSid=sid;
      const sameScope=()=>sid===scopeSid && $("source").value==="official" &&
        Number($("grade").value)===info.current_grade && (Number($("unit").value)||null)===(info.unit??null);
      if (message===rows.at(-1) && messageId!==dismissedGradeChoice && sameScope()) {
        turnFeedback.scopeChoices(div, info, {
          isActive:()=>!busy&&!listening&&sameScope(),
          choose:question=>submitRobotQuestion(question),
          keep:grade=>{dismissedGradeChoice=messageId;robotTurnStatus("Vẫn học lớp "+grade+".","success");$("question").focus();},
        });
      }
    }
    // A granular vocabulary/Track control replaces the all-answer replay.
    // Ordinary conversational messages retain a small speaker at the top.
    const hasInlinePlayback=!user&&!!content.querySelector(".rb-vocab-play,.rb-track-play");
    if(!user&&!hasInlinePlayback&&message.speech_available===true&&String(message.content||"").trim()){
      const button=make("button",undefined,"rb-msg-play rb-inline-listen rb-header-play");
      button.type="button";button.setAttribute("aria-pressed","false");
      const rawId=message.id??message.message_id;
      const id=Number(rawId);
      const hasId=Number.isSafeInteger(id)&&id>0;
      button.dataset.messageId=hasId?String(id):"";
      button.dataset.speechAvailable="true";
      const robotMode=rid!=="web";
      button.disabled=busy||listening||!hasId||(robotMode&&!selectedConnected);
      button.setAttribute("aria-label",robotMode?"Robot đọc lại câu trả lời này":"Mô phỏng chính xác lời robot dự kiến sẽ nói");
      const symbol=make("span","🔊","rb-msg-play-icon");
      symbol.setAttribute("data-read-icon","");
      button.append(symbol);
      button.addEventListener("click",()=>{
        if(busy||listening||message.speech_available===false)return;
        if(rid==="web"){
          if(!hasId)return;
          operation(async()=>{
            const reply=await api("/api/robot/education/preview-message",{
              robot_id:"web",message_id:id
            });
            if(reply.session_id!==sid||reply.delivery!=="browser_simulation_only")
              throw Error("Phiên mô phỏng đã thay đổi.");
            showSpeechPreview(reply.spoken_text,"preview_only",reply.spoken_telemetry,reply.message_id);
            window.AlphaMiniRobotSimulator?.play();
          });
          return;
        }
        if(!selectedConnected||!hasId)return;
        operation(async()=>{
          button.setAttribute("aria-busy","true");
          const reply=await api("/api/robot/education/speak-message",{
            robot_id:rid,message_id:id
          });
          showSpeechPreview(reply.spoken_text,reply.tts_status,reply.spoken_telemetry);
          button.removeAttribute("aria-busy");
          if(reply.tts_status==="sdk_ack_confirmed"){
            statusText("chatError","Robot đã nhận lời đọc. Bạn hãy nghe trực tiếp trên robot.","success");
          }else{
            statusText("chatError","Chưa xác nhận robot đã đọc xong.","error");
          }
        });
      });
      messageHead.append(button);
    }
    root.append(div);
  }
   const latest=rows.at(-1);
   if(pending&&(pendingReview||latest?.role!=="user"||String(latest.content||"")!==String(pending))){
    const div=make("article",undefined,"msg user");
    div.append(make("strong",pendingReview?"Bạn · chờ xác nhận lời nghe":"Bạn"),make("div",String(pending),"rb-msg-text"));
    if(pendingReview)div.append(make("small","Bản nháp từ micro, chưa gửi. Kiểm tra và nhấn Gửi để lưu vào hội thoại.","rb-msg-draft-note"));
    root.append(div);
  }
  if(pending&&!pendingReview)root.append(typingBubble());
  // Recheck playback state even when the answer was rendered while busy.
  updateMessageReplayButtons();
  if(nearBottom||pending)root.scrollTop=root.scrollHeight;
  else root.scrollTop=oldTop;
}

function updateProgress(a,serverTime){
 if(Number.isFinite(serverTime))serverOffset=serverTime-Date.now()/1000;
 progressState=a||{};drawProgress()
}
function drawProgress(){
 const a=progressState,now=Date.now()/1000+serverOffset,phase=a.phase||"idle",mode=a.voice_mode||"",active=!!a.running,hasResult=a.last_qa_seconds!=null;
 const progress=$("voiceProgress");
 progress.hidden=!active;
 progress.dataset.mode=!active?"idle":
   ["waiting_wake","listening_command","wake_ack"].includes(phase)?"listening":
   phase==="speaking"?"speaking":(textPending||phase==="thinking")?"thinking":"working";
 if(progress.hidden)return;
 const continuous=a.capture_mode==="continuous";const capture=active&&a.running&&["waiting_wake","listening_command"].includes(phase)&&a.capture_started_at&&((phase==="waiting_wake"&&a.capture_kind==="wake")||(phase==="listening_command"&&a.capture_kind==="question"));
 const followUp=phase==="listening_command"&&a.follow_up_listening;
 const windowSec=Number(a.capture_window_ms||0)/1000,elapsed=capture?Math.max(0,now-a.capture_started_at):0;
 const decoding=!!capture&&elapsed>=windowSec;
 let step=phase==="waiting_wake"||phase==="wake_ack"?"wake":phase==="listening_command"?(decoding?"asr":"listen"):phase==="thinking"?"qa":phase==="speaking"?"tts":"";
 const steps=["wake","listen","asr","qa","tts"];
 const idx=steps.indexOf(step);
 for(const el of $("progressSteps").children){
  const i=steps.indexOf(el.dataset.step);
  const skip=(mode==="text"&&i<3)||((mode==="direct"||mode==="conversation")&&i===0)||(mode==="text"&&i===4&&a.last_tts_status==="not_requested");
  el.dataset.state=skip?"skipped":i===idx?"active":idx>=0&&i<idx?"done":!active&&hasResult&&i<4?"done":!active&&i===4&&a.last_tts_status==="sdk_ack_confirmed"?"done":"pending";
 }
 $("progressTitle").textContent=textPending?"AlphaMini đang suy nghĩ":phase==="waiting_wake"?"Chờ Hello Mini":phase==="wake_ack"?"Đã nhận từ khóa":phase==="listening_command"?(decoding?"Đang xử lý âm thanh":"Đang nghe câu hỏi"):phase==="thinking"?"AlphaMini đang suy nghĩ":phase==="speaking"?"Robot đang đọc":active?"Đang chuẩn bị":a.last_error?"Chưa hoàn tất":"Lượt gần nhất";
 $("progressClock").textContent=followUp?"Hỏi tiếp":continuous&&["waiting_wake","listening_command"].includes(phase)?"Không giới hạn":active&&a.phase_started_at?Math.max(0,now-a.phase_started_at).toFixed(1)+" s":"";
 $("captureProgress").hidden=!capture||decoding||continuous;
 if(capture&&windowSec>0)$("captureProgress").value=Math.min(100,elapsed/windowSec*100);
 let hint="";
 if(followUp&&a.asr_retrying)hint="Robot chưa nghe rõ. Bạn nói lại câu vừa rồi.";
 else if(decoding)hint="Đã thu âm; đang truyền và nhận dạng. Chờ robot mở lại micro.";
 else if(followUp)hint=mode==="conversation"?"Bạn có thể hỏi tiếp khi micro mở. Nhấn Dừng nghe để kết thúc.":"Bạn có thể hỏi tiếp ngay. Nếu robot trở về chờ, hãy nói Hello Mini.";else if(continuous&&phase==="waiting_wake")hint="Luôn chờ Hello Mini · không giới hạn thời gian · nhấn Dừng nghe để kết thúc.";else if(continuous&&phase==="listening_command")hint="Đang chờ bạn nói câu hỏi · không cần bấm lại hoặc đếm ngược.";else if(capture&&!decoding)hint="Cửa sổ nghe dự kiến còn "+Math.max(0,Math.ceil(windowSec-elapsed))+" s.";
 else if(decoding)hint="Đã hết thời lượng nghe dự kiến; chờ truyền và nhận dạng audio.";
 else if(phase==="speaking")hint=mode==="wake"?"Chờ robot đọc hết, rồi nói tiếp khi robot mở lại micro.":"Chờ robot đọc hết rồi hỏi tiếp.";
 else if(phase==="wake_ack")hint="Chờ robot xác nhận, rồi nói câu hỏi.";
 else if(textPending)hint="Đã gửi câu hỏi. Chờ AlphaMini phản hồi.";
 else if(phase==="thinking")hint="Đang xử lý câu hỏi từ micro.";
 else if(a.last_error)hint="Chưa hoàn tất lượt nói. Bạn thử lại nhé.";
 $("progressDetail").textContent=hint;
}
async function poll(force=false){if(studyExpired)return;if(busy&&!textPending&&!force)return;if(polling){if(force)forcePollPending=true;return;}polling=true;lastPollAt=Date.now();const version=stateVersion;try{const s=await api(route("state"));if(version!==stateVersion)return;const changed=sid!==s.session_id;sid=s.session_id;if(force||changed)scopeUI(s.scope);const a=s.assistant||{};updateProgress(a,s.server_time);if(!textPending&&a.education_session_id===sid&&a.last_spoken_text)showSpeechPreview(a.last_spoken_text,a.last_tts_status,a.spoken_telemetry,a.education_message_id);else if(changed)showSpeechPreview("","not_requested");listening=!!a.running;const phase=a.phase||"idle";const d=a.asr_diagnostics||{};const lang=["acoustic_english_slot","acoustically_verified_gap","corroborated_timed_english_slot","corroborated_vi_decode","corroborated_independent_decoder"].includes(d.mixed_candidate)?"Tiếng Việt + English":({vi:"Tiếng Việt",en:"English"})[d.language]||"";$("asrFeedback").textContent=d.source_verified&&d.audio_source==="robot_mic_pcm"?
    "🎤 Đã nhận câu nói"+(lang?" · "+lang:"")+
    (a.last_user_text&&["direct","wake","conversation"].includes(a.voice_mode)&&d.capture_phase==="question"?
        " · Nghe được: "+String(a.last_user_text).slice(0,250):"")+
    (d.status==="rejected"?" · Chưa nhận dạng đủ rõ":""):
    d.capture_phase==="question"&&d.status==="error"?"⚠ Chưa xác minh được âm thanh từ micro robot.":"";if((!listening||phase==="needs_review")&&a.transcript_pending&&(reviewRequestedFor===rid||a.asr_review_reason)){const key=rid+"|"+String(a.capture_started_at||"")+"|"+a.transcript_pending;if(key!==reviewedTranscriptKey){reviewedTranscriptKey=key;$("question").value=a.transcript_pending;const reviewMessage=lang==="Tiếng Việt + English"&&d.mixed_original?
      "Đã nghe lại từ tiếng Anh. Bản đầu: «"+d.mixed_original+"». Kiểm tra ô nhập rồi nhấn Gửi.":
      (d.mixed_candidate==="lexical_slot_needs_review"||String(a.asr_review_reason||"").includes("cannot confirm the English word"))?
      "Chưa nghe rõ từ tiếng Anh. Sửa từ đó trong ô nhập rồi nhấn Gửi. Câu hỏi chưa được gửi.":
      a.asr_review_reason?"Chưa chắc câu nhận dạng đúng. Sửa trong ô nhập rồi nhấn Gửi.":"Kiểm tra câu nói rồi nhấn Gửi.";
      statusText("chatError",reviewMessage,a.asr_review_reason?"warning":"success");}reviewRequestedFor="";}else if(!listening&&reviewRequestedFor===rid&&a.last_error){reviewRequestedFor=""}showDevice();const phaseLabel=({starting:"Đang chuẩn bị micro",waiting_wake:"Luôn chờ từ khóa Hello Mini",wake_ack:"Đã đánh thức – robot xác nhận",listening_command:"Đang chờ bạn nói câu hỏi",thinking:"Đang suy nghĩ…",speaking:"Robot đang đọc đáp án",waiting_robot:"Đang chờ robot"})[phase]||"Sẵn sàng";const ui=a.ui_state||{};$("state").textContent=rid==="web"?(textPending?"AlphaMini đang suy nghĩ…":"Sẵn sàng"):(a.last_error&&!listening?"Chưa hoàn tất lượt nói":phaseLabel);$("state").dataset.state=rid==="web"?"ready":(ui.severity||"standby");$("session").textContent=s.scope.library_source?"Thư viện":s.scope.all_grades?"Tất cả các lớp (1–12)":s.scope.grade_scope?"Lớp "+s.scope.grade_scope+(s.scope.unit_scope?", Unit "+s.scope.unit_scope:""):"Chưa khóa bài học";updateButtons();const h=await api(route("history"));if(version!==stateVersion||h.session_id!==sid||textPending)return;const pending=pendingVoiceTurn(a);const browserDraft=rid==="web"?window.AlphaMiniRobotVoiceUI?.draft?.():"";render(h.messages||[],browserDraft||pending.text,!!browserDraft||pending.review)}catch(e){err(e)}finally{polling=false;if(forcePollPending){forcePollPending=false;queueMicrotask(()=>poll(true))}}}
async function operation(fn){if(busy||studyExpired)return;stateVersion++;busy=true;updateButtons();statusText("sideError","");statusText("chatError","");try{await fn()}catch(e){err(e);lastSignature="";statusText("chatError","Không hoàn thành yêu cầu.","error")}finally{busy=false;updateButtons();await poll(true)}}
$("source").onchange=()=>{scopeVisibility();markScopeDirty()};
$("grade").onchange=()=>{scopeVisibility();markScopeDirty();void loadUnits($("grade").value)};
$("unit").onchange=()=>{scopeVisibility();markScopeDirty()};
$("robot").onchange=()=>{reviewRequestedFor="";robotTurnStatus("","");window.AlphaMiniRobotVoiceUI?.stop();window.AlphaMiniRobotSimulator?.stop();rid=$("robot").value;scopeApplied=false;updateScopeNotice();showSpeechPreview("","not_requested");updateProgress({},Date.now()/1000);rememberDevice();selectedConnected=$("robot").selectedOptions[0]?.dataset.connected==="true";setDevicePicker(rid!=="web"&&!selectedConnected);setVoicePicker(false);void prepareWhisper();$("speak").checked=selectedConnected;stateVersion++;sid="";lastSignature="";animatedRobotMessageKeys.clear();robotHistoryInitialized=false;$("messages").replaceChildren();updateButtons();poll(true)};
$("devicePickerToggle").onclick=()=>setDevicePicker($("devicePickerPanel").hidden,true);
$("robotMic").onclick=()=>{
 if(listening){if(!$("stop").disabled)$("stop").click();return}
 setVoicePicker($("rbVoiceControls").hidden,true);
};
document.addEventListener("click",event=>{
 if(!$("devicePickerPanel").hidden&&!$("devicePickerPanel").contains(event.target)&&!$("devicePickerToggle").contains(event.target))setDevicePicker(false);
 if(!$("rbVoiceControls").hidden&&!event.target.closest(".rb-voice-picker"))setVoicePicker(false);
});
document.addEventListener("keydown",event=>{
 if(event.key!=="Escape")return;
 if(!$("rbVoiceControls").hidden){event.preventDefault();setVoicePicker(false,true)}
 else if(!$("devicePickerPanel").hidden){event.preventDefault();setDevicePicker(false,true)}
});
$("refresh").onclick=()=>operation(robots);
$("apply").onclick=()=>operation(async()=>{window.AlphaMiniRobotVoiceUI?.cancelDraftReview?.();const before=sid;const applied=await api("/api/robot/education/configure",{robot_id:rid,grade_scope:$("source").value==="official"&&$("grade").value&&$("grade").value!=="all"?Number($("grade").value):null,all_grades:$("source").value==="official"&&$("grade").value==="all",unit_scope:$("source").value==="official"&&$("grade").value!=="all"&&$("unit").value?Number($("unit").value):null,library_source:$("source").value==="official"?null:$("source").value});settingsCollapsed(true);robotTurnStatus(applied.session_id===before?"Đã áp dụng phạm vi học.":"Đã áp dụng phạm vi và mở hội thoại mới.","success");$("question").focus();});
$("reset").onclick=()=>operation(async()=>{window.AlphaMiniRobotVoiceUI?.cancelDraftReview?.();window.AlphaMiniRobotSimulator?.stop();const result=await api("/api/robot/education/reset",{robot_id:rid});robotTurnStatus("","");showSpeechPreview("","not_requested");return result});
$("start").onclick=()=>{setVoicePicker(false);return operation(async()=>{statusText("sideError","Đang chuẩn bị nghe…","busy");await api(robotPath("start"),{language:$("asrLanguage").value});});};
$("directListen").onclick=()=>{setVoicePicker(false);return operation(async()=>{
 const review=$("reviewSpeech").checked;
 const language=$("asrLanguage").value;
 reviewRequestedFor=review?rid:"";
 try{
   statusText("sideError","Đang chuẩn bị nghe…","busy");
   if(review||!(await api(route("state"))).direct_conversation)await api(robotPath("listen-once"),{language,review});
   else await api(robotPath("start"),{language,start_without_wake:true,listen_seconds:5});
 }catch(e){reviewRequestedFor="";throw e}
});};
$("stop").onclick=()=>operation(()=>{reviewRequestedFor="";return api(robotPath("stop"),{})});
$("asrLanguage").value="auto";

function settingsCollapsed(collapsed){$("app").classList.toggle("settings-collapsed",collapsed);$("toggleSettings").setAttribute("aria-expanded",String(!collapsed));$("toggleSettings").textContent=collapsed?"Cài đặt":"Đóng cài đặt"}
$("toggleSettings").onclick=()=>{
 const opening=$("app").classList.contains("settings-collapsed");
 settingsCollapsed(!opening);
 if(opening)$("closeRobotSettings").focus();
};
function closeRobotSettings(){
 settingsCollapsed(true);
 $("toggleSettings").focus();
}
$("closeRobotSettings").onclick=closeRobotSettings;
$("robotSettings").addEventListener("keydown",event=>{
 if(event.key==="Escape"){event.preventDefault();closeRobotSettings();}
});
function fitQuestion(){
 const el=$("question");
 el.style.height="0px";
 el.style.overflowY="hidden";
 const needed=el.scrollHeight+Math.max(0,el.offsetHeight-el.clientHeight);
 el.style.height=Math.min(138,Math.max(48,needed))+"px";
 if(needed>138)el.style.overflowY="auto";
 updateButtons();
}
$("question").oninput=fitQuestion;
$("question").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!$("send").disabled)$("compose").requestSubmit()}};
$("repeatSpeech").onclick=()=>operation(async()=>{
 if(!lastSpeechText)throw Error("Chưa có nội dung trong phiên hiện tại để đọc lại.");
 if(rid==="web"){
  window.AlphaMiniRobotSimulator?.play();
  return;
 }
 const result=await api("/api/robot/education/speak-last",{robot_id:rid});
 showSpeechPreview(result.spoken_text,result.tts_status,result.spoken_telemetry,result.message_id);
 if(result.tts_status==="sdk_ack_confirmed")statusText("chatError","Robot đã nhận yêu cầu đọc lại.","success");
 else statusText("chatError","Chưa xác nhận robot đã đọc lại.","error");
});
function submitRobotQuestion(selectedAction = null, fromVoice = false) {
 const input=$("question"), q=selectedAction??input.value;
 if(!q.trim()||busy||(listening&&!(rid!=="web"&&progressState?.phase==="needs_review"))||studyExpired)return;
 if(!fromVoice){
  if(window.AlphaMiniRobotVoiceUI?.isSessionActive?.())window.AlphaMiniRobotVoiceUI?.pauseForAnswer?.();
  else window.AlphaMiniRobotVoiceUI?.stop();
 }
 if(selectedAction===null)input.value="";
 fitQuestion();
 return operation(async()=>{
  $("state").textContent="Đang xử lý câu hỏi…";
  const feedback=turnFeedback.start($("amTurnStatus"));
  const root=$("messages"), pending=make("article",undefined,"msg user");
  root.querySelector(".rb-welcome")?.remove();
  root.querySelectorAll(".am-grade-choice").forEach(group=>group.remove());
  pending.append(make("strong","Bạn"),document.createTextNode(q));
  pending.classList.add("rb-enter");
  const typing=typingBubble();
  root.append(pending,typing);
  root.scrollTop=root.scrollHeight;
  let result;
  textPending=true;
  updateProgress({phase:"thinking",voice_mode:"text",phase_started_at:Date.now()/1000+serverOffset},Date.now()/1000+serverOffset);
  try {
   result=await api("/api/robot/education/chat",{robot_id:rid,question:q,speak:$("speak").checked});
   await feedback.ready();
  } catch(error) {
   if(!input.value){input.value=q;fitQuestion()}
   robotTurnStatus("Không nhận được phản hồi. Tin nhắn vẫn còn để gửi lại.","error");
   throw error;
  } finally {
   feedback.close();
   textPending=false;
   typing.remove();
  }
  showSpeechPreview(result.spoken_text,result.tts_status,result.spoken_telemetry,result.message_id);
  if(rid==="web"&&result.spoken_text&&(fromVoice||$("simulatorAutoplay").checked))window.AlphaMiniRobotSimulator?.play();
  if(result.route==="learning_grade_conflict")robotTurnStatus("Chưa đổi lớp · Hãy chọn cách tiếp tục.","choice");
  else if(result.route==="learning_scope_selected"){settingsCollapsed(true);robotTurnStatus(result.coverage?.all_grades?"Đã chuyển sang tất cả các lớp (1–12).":"Đã chọn lớp "+result.grade_scope+(result.unit_scope?", Unit "+result.unit_scope:"")+".","success");}
  else if(result.intent==="CLARIFICATION_NEEDED")robotTurnStatus("AlphaMini cần bạn làm rõ câu hỏi.","choice");
  else if(result.error)robotTurnStatus("Chưa có đáp án phù hợp. Xem giải thích trong chat.","choice");
  else robotTurnStatus("","");
  if(result.tts_status==="delivery_unconfirmed")statusText("chatError","Đã gửi lời nói tới robot nhưng chưa xác minh loa đã phát. Bạn có thể xem nội dung trong chat.","warning");
  else if(result.tts_status==="error"||result.tts_status==="completion_unconfirmed")statusText("chatError","Đã có câu trả lời, nhưng chưa xác nhận robot đã đọc.","error");
  else if(result.tts_status==="sdk_ack_confirmed")statusText("chatError","Robot đã nhận yêu cầu đọc. Chưa xác nhận loa đã phát thành tiếng.","success");
  else if(result.tts_status==="display_only"&&$("speak").checked)statusText("chatError","AlphaMini đã trả lời bằng văn bản nhưng chưa có lời đọc được xác minh cho câu này. Bạn vẫn xem được nội dung trong chat.","choice");
 });
}
window.AlphaMiniRobotVoiceSubmit=question=>submitRobotQuestion(question,true);
$("compose").onsubmit=e=>{e.preventDefault();Promise.resolve(submitRobotQuestion()).then(()=>window.AlphaMiniRobotVoiceUI?.resumeAfterSubmit?.())};
async function init(){
 clearInterval(pollTimer);pollTimer=null;
 studyExpired=false;
 $("loginError").textContent="";statusText("chatError","");
 $("source").replaceChildren(new Option("Global Success","official"));
 $("login").classList.add("hidden");$("app").classList.remove("hidden");restoreDevice();$("asrLanguage").value="auto";settingsCollapsed(true);
 try{await robots()}catch(e){
  // A PIN-protected hardware inventory must not block text-only Chat.
  rid="web";selectedConnected=false;
  $("robot").replaceChildren(new Option("Mô phỏng Alpha Mini · không cần robot","web"));
  $("robot").value="web";void prepareWhisper();updateButtons();
 }$("speak").checked=selectedConnected;try{await library()}catch(e){err(e)}
 await poll(true);if(!scopedReady())settingsCollapsed(false);
 if(!studyExpired)pollTimer=setInterval(()=>{if(!document.hidden){drawProgress();if(Date.now()-lastPollAt>(listening||textPending?500:1600))poll()}},250);
}
// Retained hidden elements for compatibility with the existing template.
$("exitRobotStudy").onclick=()=>{};
$("loginForm").onsubmit=e=>{e.preventDefault();};
init().catch(e=>{statusText("chatError",e.message||"Không thể tải Chat. Hãy thử làm mới trang.","error");$("app").classList.remove("hidden")});

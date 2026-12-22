/* Source-verified, server-graded Quizizz-style solo review. Fully offline. */
(() => {
  "use strict";
  const root=document.getElementById("reviewApp");
  if(!root)return;
  const $=id=>document.getElementById(id);
  const STORAGE="alphamini.review.current";
  const letters=["A","B","C","D"];
  let attempt=null,locked=false,feedback=null,clock=null,deadline=0,busy=false,catalogEpoch=0;
  let sourceEpoch=0,subjects=[],canStart=false,activeCatalogKey="";

  function el(tag,text,cls){
    const n=document.createElement(tag);
    if(text!==undefined)n.textContent=String(text);
    if(cls)n.className=cls;
    return n;
  }
  function error(text=""){
    $("reviewError").textContent=text;
    $("reviewError").hidden=!text;
  }
  async function api(path,body){
    const options={cache:"no-store",headers:{"Accept":"application/json"}};
    if(body!==undefined){
      options.method="POST";
      options.headers["Content-Type"]="application/json";
      options.body=JSON.stringify(body);
    }
    const response=await fetch("/api/review"+path,options);
    let data;
    try{data=await response.json()}catch{throw Error("Máy chủ không trả về dữ liệu hợp lệ.");}
    if(!response.ok){
      const detail=data.detail;
      throw Error(typeof detail==="string"?detail:"Yêu cầu thất bại: "+response.status);
    }
    return data;
  }
  function show(name){
    $("reviewSetup").hidden=name!=="setup";
    $("reviewPlay").hidden=name!=="play";
    $("reviewResult").hidden=name!=="result";
    $("reviewHistoryPanel").hidden=name!=="setup";
    error();
  }
  function stopClock(){
    if(clock!==null)clearInterval(clock);
    clock=null;
  }
  function countdown(){
    if(!attempt||!attempt.question||locked||feedback)return;
    const left=Math.max(0,(deadline-performance.now())/1000);
    const display=$("reviewClock");
    display.textContent=Math.ceil(left)+"s";
    display.dataset.urgent=left<=5?"true":"false";
    if(left===0){
      stopClock();
      submit(null);
    }
  }
  function startClock(seconds){
    stopClock();
    deadline=performance.now()+Math.max(0,seconds)*1000;
    countdown();
    clock=setInterval(countdown,150);
  }
  function readQuestion(data){
    attempt=data;
    feedback=null;
    locked=false;
    if(data.complete)return result();
    if(data.awaiting_start){
      nextQuestion();
      return;
    }
    show("play");
    $("reviewFeedback").hidden=true;
    $("reviewNext").hidden=true;
    $("reviewPosition").textContent="Câu "+(data.index+1)+"/"+data.question_count;
    $("reviewScore").textContent=data.score+" điểm";
    $("reviewProgressBar").style.width=Math.round(data.index/data.question_count*100)+"%";
    $("reviewWord").textContent=data.question.word;
    $("reviewQuestionLabel").textContent=data.question.kind==="source_cloze"?
      "ĐIỀN TỪ THEO NGUYÊN VĂN SÁCH":"CHỌN NGHĨA TIẾNG VIỆT ĐÚNG";
    $("reviewQuestionInstruction").textContent=data.question.prompt||
      "Chọn đáp án đúng theo nội dung sách.";
    $("reviewSourcePage").textContent=data.question.source_page?
      "Nguồn: trang PDF "+data.question.source_page:"";
    const choices=$("reviewOptions");
    choices.replaceChildren();
    data.question.options.forEach((choice,index)=>{
      const b=el("button",undefined,"review-choice");
      b.type="button";
      b.dataset.choice=String(index);
      b.append(el("span",letters[index]),el("strong",choice));
      b.onclick=()=>submit(index);
      choices.append(b);
    });
    startClock(data.question.seconds_left);
  }
  async function submit(choice){
    if(locked||!attempt||attempt.complete||busy)return;
    locked=true;
    stopClock();
    [...$("reviewOptions").children].forEach(b=>b.disabled=true);
    $("reviewNext").disabled=true;
    try{
      const response=await api("/answer",{
        attempt_id:attempt.attempt_id,index:attempt.index,choice
      });
      feedback=response.result;
      attempt=response;
      [...$("reviewOptions").children].forEach(b=>{
        const n=Number(b.dataset.choice);
        if(n===feedback.correct_index)b.classList.add("correct");
        else if(n===feedback.selected)b.classList.add("wrong");
      });
      const info=$("reviewFeedback");
      info.hidden=false;
      info.dataset.correct=feedback.correct?"true":"false";
      info.textContent=(feedback.correct?
        "Chính xác! +"+feedback.points+" điểm":
        (feedback.timed_out?"Hết thời gian! ":"Chưa chính xác. ")+
        "Đáp án đúng: "+feedback.correct_answer)+
        (feedback.source_page?" · Trang PDF "+feedback.source_page:"");
      $("reviewScore").textContent=response.score+" điểm";
      const next=$("reviewNext");
      next.hidden=false;
      next.textContent=response.complete?"Xem kết quả →":"Câu tiếp theo →";
      next.disabled=false;
      try{sessionStorage.setItem(STORAGE,response.attempt_id)}catch{}
    }catch(e){
      error(e.message);
      await resume(attempt.attempt_id);
    }
  }
  async function nextQuestion(){
    if(!attempt)return;
    if(attempt.complete){result();return;}
    if(busy)return;
    busy=true;
    $("reviewNext").disabled=true;
    try{
      const state=await api("/next",{attempt_id:attempt.attempt_id,index:attempt.index});
      readQuestion(state);
    }catch(e){
      error(e.message);
    }finally{busy=false}
  }
  function result(){
    stopClock();
    if(!attempt)return;
    show("result");
    $("reviewFinalScore").textContent=attempt.score;
    const right=attempt.feedback.filter(a=>a.correct).length;
    $("reviewCorrect").textContent=right+"/"+attempt.question_count;
    $("reviewAccuracy").textContent=Math.round(100*right/attempt.question_count)+"%";
    const box=$("reviewMistakes");
    box.replaceChildren();
    attempt.feedback.forEach(item=>{
      const row=el("div",undefined,"review-review-row");
      const info=el("div");
      info.append(el("strong",item.word),
        el("small",(item.correct?"Đúng":"Đáp án: "+item.correct_answer)+
             (item.correct?"":" · Bạn chọn: "+(item.selected===null?"Không trả lời":item.options[item.selected]))+
             (item.source_page?" · Trang PDF "+item.source_page:"")));
      const status=el("span",item.correct?"✓ Đúng":"✗ Sai",
                     "review-bullet"+(item.correct?"":" wrong"));
      row.append(info,status);box.append(row);
    });
    try{sessionStorage.removeItem(STORAGE)}catch{}
    refreshHistory();
  }
  async function resume(id){
    try{
      const state=await api("/attempt/"+encodeURIComponent(id));
      if(state.complete)attempt=state,result();
      else readQuestion(state);
    }catch(e){
      try{sessionStorage.removeItem(STORAGE)}catch{}
      error(e.message);
    }
  }
  function currentSubject(){
    return subjects.find(subject=>subject.id===$("reviewSubject").value)||null;
  }
  function currentGrade(){
    const subject=currentSubject();
    return subject?.grades.find(entry=>String(entry.grade)===$("reviewGrade").value)||null;
  }
  function currentBook(){
    const grade=currentGrade();
    return grade?.books.find(book=>book.dataset_id===$("reviewVolume").value)||null;
  }
  function setOptions(select,options,previousValue,emptyText){
    select.replaceChildren();
    for(const option of options)select.add(new Option(option.label,option.value));
    if(!select.options.length)select.add(new Option(emptyText,""));
    const valid=options.some(option=>option.value===previousValue);
    select.value=valid?previousValue:(options[0]?.value||"");
    select.disabled=!options.length;
  }
  function refreshGrades(keepSelection=true){
    const subject=currentSubject(),select=$("reviewGrade");
    const previous=keepSelection?select.value:"";
    setOptions(select,(subject?.grades||[]).map(group=>({
      value:String(group.grade),label:"Lớp "+group.grade
    })),previous,"Chưa có lớp");
    refreshBooks(keepSelection);
  }
  function refreshBooks(keepSelection=true){
    const group=currentGrade(),select=$("reviewVolume");
    const previous=keepSelection?select.value:"";
    setOptions(select,(group?.books||[]).map(book=>({
      value:book.dataset_id,label:book.label
    })),previous,"Chưa có sách");
    refreshCatalog();
  }
  async function refreshSources(){
    const seq=++sourceEpoch;
    ++catalogEpoch;canStart=false;$("reviewStart").disabled=true;
    const previousSubject=$("reviewSubject").value;
    const previousGrade=$("reviewGrade").value;
    const previousBook=$("reviewVolume").value;
    $("reviewAvailability").textContent="Đang đọc danh mục tài liệu đã đăng ký…";
    $("reviewSourcesRefresh").disabled=true;
    try{
      const catalog=await api("/subjects");
      if(seq!==sourceEpoch)return;
      subjects=Array.isArray(catalog.subjects)?catalog.subjects:[];
      setOptions($("reviewSubject"),subjects.map(subject=>({
        value:subject.id,label:subject.label
      })),previousSubject,"Chưa có mảng kiến thức");
      // Keep the same grade and physical book if they still exist.
      // Selection is read before options are replaced.
      const group=currentSubject()?.grades.find(x=>String(x.grade)===previousGrade);
      setOptions($("reviewGrade"),(currentSubject()?.grades||[]).map(x=>({
        value:String(x.grade),label:"Lớp "+x.grade
      })),group?previousGrade:"","Chưa có lớp");
      const books=currentGrade()?.books||[];
      setOptions($("reviewVolume"),books.map(x=>({
        value:x.dataset_id,label:x.label
      })),previousBook,"Chưa có sách");
      refreshCatalog();
      if(!subjects.length){
        $("reviewAvailability").textContent="Chưa có tài liệu đã xuất bản và đăng ký trong KB.";
      }
    }catch(e){
      if(seq!==sourceEpoch)return;
      canStart=false;
      $("reviewStart").disabled=true;
      $("reviewAvailability").textContent="Không thể đọc danh mục: "+e.message;
    }finally{
      if(seq===sourceEpoch)$("reviewSourcesRefresh").disabled=false;
    }
  }
  async function refreshCatalog(){
    const seq=++catalogEpoch;
    canStart=false;$("reviewStart").disabled=true;
    const subject=currentSubject(),group=currentGrade(),book=currentBook();
    const key=book?.dataset_id||"";
    const previousUnit=key&&activeCatalogKey===key?$("reviewUnit").value:"";
    activeCatalogKey=key;
    $("reviewUnit").replaceChildren(new Option("Cả sách",""));
    if(!subject||!group||!book){
      $("reviewAvailability").textContent=subject?.unscoped_documents?.length?
        "Mảng này đã có tài liệu nhưng chưa xác định khối lớp/sách và bộ câu hỏi được kiểm chứng.":
        "Chưa có tài liệu hợp lệ cho lựa chọn này.";
      return;
    }
    $("reviewAvailability").textContent="Đang kiểm tra mục từ đã đối chiếu trong "+book.label+"…";
    try{
      const query=new URLSearchParams({
        subject:subject.id,grade:String(group.grade),
        volume:String(book.volume),source_id:book.dataset_id
      });
      const data=await api("/catalog?"+query.toString());
      if(seq!==catalogEpoch)return;
      if(data.source_id!==book.dataset_id||data.subject!==subject.id){
        throw Error("Danh mục trả về không khớp tài liệu đã chọn.");
      }
      data.units.forEach(({unit,count})=>{
        const option=new Option("Unit "+unit+" ("+count+" câu nguồn)",String(unit));
        option.disabled=count<3;
        $("reviewUnit").add(option);
      });
      if([...$("reviewUnit").options].some(o=>o.value===previousUnit&&!o.disabled)){
        $("reviewUnit").value=previousUnit;
      }
      canStart=Boolean(data.available);
      $("reviewStart").disabled=!canStart;
      $("reviewAvailability").textContent=data.available?
        data.vocabulary_count+" câu nghĩa từ đã đối chiếu + "+
        data.source_cloze_count+" câu điền từ nguyên văn · "+book.label+" · "+
        book.source_filename+". Chọn Unit có ít nhất 3 câu nguồn hoặc kiểm tra cả sách.":
        (data.message||"Tài liệu đã đăng ký nhưng chưa có bộ câu hỏi đủ xác minh.");
    }catch(e){
      if(seq!==catalogEpoch)return;
      $("reviewAvailability").textContent=e.message;
      canStart=false;$("reviewStart").disabled=true;
    }
  }
  async function refreshHistory(){
    const box=$("reviewHistory");
    try{
      const data=await api("/history");
      box.replaceChildren();
      if(!data.attempts.length){
        box.append(el("p","Chưa có bài kiểm tra.","review-note"));return;
      }
      data.attempts.forEach(item=>{
        const row=el("div",undefined,"review-review-row");
        const info=el("div");
        const title=(item.subject_label?item.subject_label+" · ":"")+
          "Lớp "+item.grade+" · "+(item.book_label||"Sách "+item.volume)+
          (item.unit?" · Unit "+item.unit:" · Cả sách");
        info.append(el("strong",title),
          el("small",item.correct+"/"+item.count+" câu đúng · "+item.score+" điểm"+
                        (item.finished_at?"":" · Chưa hoàn thành")));
        row.append(info);
        if(!item.finished_at){
          const btn=el("button","Tiếp tục","review-secondary");
          btn.type="button";btn.onclick=()=>resume(item.attempt_id);row.append(btn);
        }else row.append(el("span","Hoàn thành","review-bullet"));
        box.append(row);
      });
    }catch(e){box.replaceChildren(el("p",e.message,"review-note"));}
  }
  $("reviewForm").onsubmit=async event=>{
    event.preventDefault();
    if(busy||!canStart)return;
    const subject=currentSubject(),grade=currentGrade(),book=currentBook();
    if(!subject||!grade||!book)return;
    busy=true;
    $("reviewStart").disabled=true;
    try{
      const state=await api("/start",{
        subject:subject.id,source_id:book.dataset_id,
        grade:Number(grade.grade),
        volume:Number(book.volume),
        unit:$("reviewUnit").value?Number($("reviewUnit").value):null,
        count:Number($("reviewCount").value),
        time_limit:Number($("reviewTime").value),
      });
      sessionStorage.setItem(STORAGE,state.attempt_id);
      readQuestion(state);
    }catch(e){error(e.message)}
    finally{busy=false;$("reviewStart").disabled=!canStart}
  };
  $("reviewNext").onclick=nextQuestion;
  $("reviewAgain").onclick=()=>{
    stopClock();attempt=null;feedback=null;locked=false;
    try{sessionStorage.removeItem(STORAGE)}catch{}
    show("setup");refreshCatalog();refreshHistory();
  };
  $("reviewExit").onclick=()=>{
    stopClock();attempt=null;feedback=null;locked=false;
    show("setup");refreshCatalog();refreshHistory();
  };
  $("reviewHistoryRefresh").onclick=refreshHistory;
  $("reviewSourcesRefresh").onclick=refreshSources;
  $("reviewSubject").onchange=()=>refreshGrades(false);
  $("reviewGrade").onchange=()=>refreshBooks(false);
  $("reviewVolume").onchange=refreshCatalog;
  refreshSources();
  refreshHistory();
  // New properly published material is discoverable without reloading the page.
  setInterval(()=>{
    if(!document.hidden&&!$("reviewSetup").hidden&&!busy)refreshSources();
  },60000);
  try{
    const saved=sessionStorage.getItem(STORAGE);
    if(saved)resume(saved);
  }catch{}
})();

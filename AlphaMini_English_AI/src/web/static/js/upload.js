// upload.js — upload, verified stage progress, compact ontology management
(function () {
  const form = document.getElementById("uploadForm");
  const btn  = document.getElementById("uploadBtn");
  const jobCard   = document.getElementById("jobCard");
  const jobIdEl   = document.getElementById("jobId");
  const jobStatus = document.getElementById("jobStatus");
  const jobDur    = document.getElementById("jobDuration");
  const timeline  = document.getElementById("timeline");
  const fileInput = document.getElementById("pdfFile");
  const dropZone = document.getElementById("uploadDropZone");
  const fileHint = document.getElementById("uploadFileHint");
  const feedback = document.getElementById("uploadFeedback");
  const pagesFrom = document.getElementById("pagesFrom");
  const pagesTo = document.getElementById("pagesTo");
  function showFeedback(message, error = false) {
    if (!feedback) return;
    feedback.hidden = !message;
    feedback.textContent = message || "";
    feedback.dataset.state = error ? "error" : "ok";
  }
  if (fileInput && fileHint) {
    fileInput.addEventListener("change", () => {
      const file = fileInput.files && fileInput.files[0];
      fileHint.textContent = file
        ? file.name + " · " + fmtSize(file.size)
        : "Có thể kéo thả vào đây · PDF tối đa 200 MB";
      showFeedback("");
    });
  }
  if (dropZone && fileInput) {
    ["dragenter", "dragover"].forEach(type => dropZone.addEventListener(type, event => {
      event.preventDefault();
      dropZone.classList.add("is-dragover");
    }));
    ["dragleave", "drop"].forEach(type => dropZone.addEventListener(type, event => {
      event.preventDefault();
      dropZone.classList.remove("is-dragover");
    }));
    dropZone.addEventListener("drop", event => {
      const files = event.dataTransfer && event.dataTransfer.files;
      if (!files || !files.length) return;
      if (!/\.pdf$/i.test(files[0].name)) {
        showFeedback("Chỉ hỗ trợ tệp PDF.", true);
        return;
      }
      const transfer = new DataTransfer();
      transfer.items.add(files[0]);
      fileInput.files = transfer.files;
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  function fmtSize(n) {
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / 1024 / 1024).toFixed(2) + " MB";
  }
  function fmtDur(ms) {
    if (ms == null) return "—";
    if (ms < 1000) return ms + " ms";
    return (ms / 1000).toFixed(1) + " s";
  }
  function statusClass(s) {
    return ({
      "QUEUED": "muted", "RUNNING": "run", "INGESTING": "run", "KB_PROCESSING": "run",
      "SUCCESS": "ok", "CACHE_HIT": "info",
      "NEEDS_REVIEW": "warn", "FAILED": "err"
    }[s] || "muted");
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;",
      "\"": "&quot;", "'": "&#39;"
    })[c]);
  }
  const steps = Array.from(document.querySelectorAll("#uploadSteps li"));
  const progressBar = document.getElementById("uploadProgressBar");
  const progressText = document.getElementById("uploadProgressText");
  const progressCard = progressBar.closest(".upload-progress");
  const titles = ["Nhận PDF","Trích xuất / OCR","Dataset JSON","Ontology / RDF","Kiểm định","Kết quả"];
  const terminal = new Set(["SUCCESS","FAILED","NEEDS_REVIEW","CACHE_HIT"]);
  let stage = -1, totalPages = null, pageSet = new Set(), cachedPages = 0;
  let activeJob = null, eventSource = null, seenEvents = 0, busy = false;
  const labels = {QUEUED:"Đang chờ",RUNNING:"Đang xử lý",INGESTING:"Trích xuất",KB_PROCESSING:"Xây dựng tri thức",SUCCESS:"Hoàn tất",FAILED:"Có lỗi",NEEDS_REVIEW:"Chờ kiểm tra / duyệt",CACHE_HIT:"Hoàn tất (cache)"};
  function renderProgress(next, message, end = "") {
    if (next >= 0) stage = Math.max(stage,next);
    const success = end === "success", review = end === "review", failed = end === "error";
    progressCard.dataset.state = end || (stage < 0 ? "idle" : "running");
    steps.forEach((step,i)=>{
      const state = success ? "done" : i<stage ? "done" : i===stage ?
        (review ? "review" : failed ? "error" : "active") : "pending";
      step.dataset.state=state;
      step.querySelector(".upload-step-number").textContent=state==="done"?"✓":state==="error"?"!":String(i+1);
      if(i===stage&&!success)step.setAttribute("aria-current","step");else step.removeAttribute("aria-current");
    });
    // Completed milestones, not an estimated elapsed-time percentage.
    progressBar.value=success ? 6 : Math.max(0,stage);
    progressText.textContent=message || (stage<0?"Chờ chọn tài liệu.":"Bước "+(stage+1)+"/6 · "+titles[stage]);
  }
  function resetProgress(){
    stage=-1;totalPages=null;pageSet=new Set();cachedPages=0;seenEvents=0;
    timeline.replaceChildren();jobCard.hidden=true;jobCard.open=false;
    jobIdEl.textContent="";jobDur.textContent="";
    renderProgress(-1,"Chờ chọn tài liệu.");
  }
  function stageEvent(ev){
    const key=String(ev.stage||"").toUpperCase(), kind=String(ev.event||"").toLowerCase();
    const message=String(ev.message||"");
    if(kind==="plan"){
      totalPages=Number(ev.total)||null;renderProgress(1,"Bước 2/6 · Chuẩn bị đọc "+(totalPages||"các")+" trang.");return;
    }
    if(kind==="page_processed"||key==="PAGE"||key==="PAGE_ERROR"){
      if(ev.page_number!=null)pageSet.add(ev.page_number);
      const count=pageSet.size;
      renderProgress(1,"Bước 2/6 · Đã xử lý "+count+(totalPages?"/"+totalPages:"")+" trang. "+message);return;
    }
    if(kind==="resume"||key==="RESUME"){renderProgress(1,message);return;}
    if(kind==="cache_hit"||key==="CACHE_HIT"){
      cachedPages=Number(ev.completed)||0;renderProgress(2,"Tái sử dụng "+cachedPages+" trang đã trích xuất; chuẩn bị Dataset.");return;
    }
    if(["EXTRACT","CLEAN","STRUCTURE","NLP"].includes(key)&&stage<2){renderProgress(1,message);return;}
    if(key==="DATASET_WRITING"){renderProgress(2,"Bước 3/6 · Chuẩn hóa và ghi Dataset JSON.");return;}
    if(key==="DATASET_WRITTEN"){renderProgress(3,"Dataset đã ghi; chuẩn bị xây dựng tri thức.");return;}
    if(["KB_PROCESSING","ONTOLOGY_LEARNING","ONTOLOGY_ALIGNMENT","CATALOGUE","ONTOLOGY"].includes(key)&&stage<4){renderProgress(3,"Bước 4/6 · "+message);return;}
    if(["ONTOLOGY_REASONING","RDF_SHACL","SHACL_VALIDATED","LEXICAL"].includes(key)||/^(SHACL_VALIDATED|FUSEKI_SYNCED|KB_READY)\b/.test(message)){
      renderProgress(4,"Bước 5/6 · "+message);return;
    }
    if(["PRIMARY_VERIFIED","KB_READY","CANDIDATE_READY"].includes(key) || (key==="NEEDS_REVIEW" && message.startsWith("CANDIDATE_REVIEW_REQUIRED;"))){
      renderProgress(5,key==="CANDIDATE_READY"||key==="NEEDS_REVIEW"?"Đã tạo ứng viên; chờ kiểm duyệt.":"Đã kiểm chứng kho; đang kết thúc job.");return;
    }
    if(["ERROR","FAILED","DATASET_ERROR"].includes(key)){renderProgress(Math.max(stage,0),message,"error");}
  }
  function setBusy(value){
    busy=value;btn.disabled=value;btn.textContent=value?"Đang xử lý…":"Bắt đầu nhập dữ liệu ↗";
  }
  function finish(status,duration,error){
    applyStatus(status,duration);
    if(status==="SUCCESS"||status==="CACHE_HIT"){
      renderProgress(5,"6/6 · Hoàn tất quy trình xử lý.", "success");
      showFeedback("Đã hoàn tất job. Xem nhật ký nếu cần.");
    }else if(status==="NEEDS_REVIEW"){
      // The candidate may be valid, blocked, or only partially ingested.
      // Never imply successful publication or a completed validation.
      renderProgress(Math.max(stage,0),"Đã dừng để kiểm tra / duyệt. Xem nhật ký và mục Ontology.", "review");
      showFeedback("Cần kiểm tra hoặc duyệt kết quả; chưa xác nhận phát hành.");
    }else{
      renderProgress(Math.max(stage,0),"Không hoàn tất: "+(error||"Xem nhật ký để biết lỗi."),"error");
      showFeedback("Xử lý không thành công. "+(error||"Xem nhật ký."),true);jobCard.open=true;
    }
    activeJob=null;setBusy(false);
    loadOntologyCandidates();loadOntologyLibrary();loadDomains();
  }

  function appendEvent(ev) {
    if (!ev) return;
    stageEvent(ev);
    const stage = ev.stage || "INFO";
    const cls = ({
      "EXTRACT": "ev-info", "CLEAN": "ev-info",
      "STRUCTURE": "ev-info", "NLP": "ev-info",
      "ONTOLOGY": "ev-info", "UPLOAD_FUSEKI": "ev-info",
      "ONTOLOGY_LEARNING": "ev-info", "ONTOLOGY_ALIGNMENT": "ev-info", "ONTOLOGY_REASONING": "ev-info",
      "CACHE_HIT": "ev-info",
      "PAGE": "ev-info", "RESUME": "ev-info",
      "OK": "ev-ok", "SUCCESS": "ev-ok",
      "WARN": "ev-warn", "NEEDS_REVIEW": "ev-warn",
      "PAGE_ERROR": "ev-warn",
      "ERROR": "ev-err", "FAILED": "ev-err",
      "DATASET_ERROR": "ev-err"
    })[stage] || "";
    const li = document.createElement("li");
    // A row without a message says nothing, so the message column
    // always renders — an empty event falls back to a placeholder
    // instead of collapsing to nothing.
    const message = ev.message ? ev.message : "(không có nội dung)";
    li.innerHTML = `<time class="muted">${escapeHtml(ev.ts || "")}</time>
      <span class="stage mono">${escapeHtml(stage)}</span>
      <span class="msg ${cls}">${escapeHtml(message)}</span>`;
    timeline.appendChild(li);
    timeline.scrollTop = timeline.scrollHeight;
  }

  function applyStatus(s, dur) {
    jobStatus.className = "badge " + statusClass(s);
    jobStatus.textContent = labels[s] || s;
    if (dur != null) jobDur.textContent = fmtDur(dur);
  }

  function startEventSource(jobId) {
    if (!window.EventSource) return false;
    const es = new EventSource("/api/jobs/" + jobId + "/events");eventSource=es;
    const current=()=>activeJob===jobId&&eventSource===es;
    es.addEventListener("progress", e => {
      if(!current())return;
      try { appendEvent(JSON.parse(e.data)); seenEvents++; }
      catch { appendEvent({stage:"INFO",message:e.data}); seenEvents++; }
    });
    es.addEventListener("heartbeat", e => {
      if(!current())return;
      try {
        const h=JSON.parse(e.data);
        // A transient terminal status is not the same as finished_at.
        if(!terminal.has(h.status))applyStatus(h.status,h.duration_ms);
      }catch{}
    });
    es.addEventListener("done",e=>{
      if(!current())return;
      es.close();eventSource=null;
      try{const d=JSON.parse(e.data);finish(d.status,d.duration_ms,d.error);}
      catch{pollJob(jobId);}
    });
    function fallback(){
      if(!current())return;
      es.close();eventSource=null;pollJob(jobId);
    }
    es.addEventListener("closed",fallback);es.onerror=fallback;
    return true;
  }

  async function pollJob(jobId) {
    let failures=0;
    while(activeJob===jobId){
      try{
        const r=await fetch("/api/jobs/"+jobId,{cache:"no-store"});
        if(!r.ok)throw new Error("HTTP "+r.status);
        const j=await r.json();
        if(activeJob!==jobId)return;
        const evs=j.progress_events||[];
        for(let k=seenEvents;k<evs.length;k++)appendEvent(evs[k]);
        seenEvents=evs.length;
        if(terminal.has(j.status)&&j.finished_at){finish(j.status,j.duration_ms,j.error);return;}
        if(!terminal.has(j.status))applyStatus(j.status,j.duration_ms);
        failures=0;
      }catch(err){
        if(activeJob!==jobId)return;
        failures++;
        if(failures>=3){progressText.textContent="Mất kết nối theo dõi; job có thể vẫn chạy. Đang thử kết nối lại…";}
      }
      await new Promise(r=>setTimeout(r,failures?3000:1000));
    }
  }

  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if(busy)return;
      const file = fileInput && fileInput.files && fileInput.files[0];
      if (!file || !/\.pdf$/i.test(file.name)) {
        showFeedback("Vui lòng chọn một tệp PDF.", true); return;
      }
      if (file.size > 200 * 1024 * 1024) {
        showFeedback("Tệp vượt quá 200 MB.", true); return;
      }
      if (pagesFrom && pagesTo && Number(pagesTo.value) > 0 &&
          Number(pagesTo.value) < Number(pagesFrom.value)) {
        showFeedback("Trang kết thúc phải lớn hơn hoặc bằng trang bắt đầu (hoặc đặt 0).", true);
        pagesTo.focus(); return;
      }
      showFeedback("Đang gửi tài liệu và tạo job xử lý…");
      resetProgress();setBusy(true);applyStatus("QUEUED",null);renderProgress(0,"Bước 1/6 · Đang gửi PDF và tạo job.");

      syncDomain();
      const fd = new FormData(form);
      try {
        const r = await fetch("/api/upload", { method: "POST", body: fd });
        const j = await r.json();
        if (!r.ok) {
          showFeedback("Không thể tải lên: " + (typeof j.detail === "string" ? j.detail : r.statusText), true);
          renderProgress(0,"Không thể nhận PDF.","error");applyStatus("FAILED",null);setBusy(false);return;
        }
        showFeedback(j.deduplicated
          ? "Đã có tài liệu trùng SHA-256; sử dụng lại dữ liệu đã lưu."
          : "Đã nhận tệp. Theo dõi thanh tiến độ phía trên.");
        jobCard.hidden=false;
        activeJob=j.job_id;
        renderProgress(1,"Bước 2/6 · PDF đã nhận, đang chờ trích xuất.");
        jobIdEl.textContent = "#" + j.job_id.slice(0, 8);
        applyStatus("QUEUED", null);
        jobDur.textContent = j.deduplicated ? " (dedup)" : "";
        timeline.innerHTML = "";
        appendEvent({
          ts: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
          stage: "INFO",
          message: "Upload accepted — sha=" + j.sha256.slice(0, 12) +
                   " size=" + fmtSize(j.size_bytes) +
                   (j.deduplicated ? " (đã có sẵn)" : "")
        });
        if (!startEventSource(j.job_id)) pollJob(j.job_id);
      } catch (err) {
        showFeedback("Không thể kết nối máy chủ: " + err.message, true);
        renderProgress(Math.max(stage,0),"Không thể xác nhận kết quả gửi PDF.","error");applyStatus("FAILED",null);activeJob=null;setBusy(false);
      }
    });
  }

  let selectedCandidate=null;
  const detailDialog=document.getElementById("ontologyDetailDialog");
  document.getElementById("closeOntologyDetail")?.addEventListener("click",()=>detailDialog.close());
  let detailRequest=0;
  detailDialog.addEventListener("close",()=>{detailRequest++;});
  const reviewPanel=document.getElementById("ontologyReview");
  const reviewAck=document.getElementById("ontologyReviewAck");
  const reviewer=document.getElementById("ontologyReviewer");
  const activateBtn=document.getElementById("ontologyActivate");
  const reviewFeedback=document.getElementById("ontologyReviewFeedback");
  const domainSelect=document.getElementById("domainSelect");
  const domainValue=document.getElementById("domainName");
  const newDomain=document.getElementById("newDomainName");
  function syncDomain(){
    const create=domainSelect.value==="__new__";
    newDomain.hidden=!create;newDomain.required=create;
    domainValue.value=create?newDomain.value.trim():domainSelect.value;
  }
  domainSelect.addEventListener("change",syncDomain);
  newDomain.addEventListener("input",syncDomain);
  async function loadDomains(){
    try{
      const response=await fetch("/api/ontology/domains",{cache:"no-store"});
      if(!response.ok)throw new Error("HTTP "+response.status);
      const selected=domainSelect.value;
      const entries=await response.json();
      domainSelect.replaceChildren(new Option("Tự nhận diện / Chưa phân loại",""));
      for(const item of entries){
        domainSelect.append(new Option(item.name+" · "+item.sources+" nguồn",item.name));
      }
      domainSelect.append(new Option("+ Tạo lĩnh vực mới","__new__"));
      if([...domainSelect.options].some(o=>o.value===selected))domainSelect.value=selected;
      syncDomain();
    }catch(e){console.warn("Không đọc được danh mục lĩnh vực",e);}
  }
  let officialBooks=[];
  let officialPage=0;
  const officialPageSize=3;
  function renderOfficialBooks(){
    const node=document.getElementById("officialBookList");
    const q=document.getElementById("officialBookSearch").value.trim().toLocaleLowerCase("vi");
    const hits=officialBooks.filter(b=>(b.title+" "+b.source_filename+" "+b.series+" lớp "+b.grade).toLocaleLowerCase("vi").includes(q));
    node.replaceChildren();
    const pages=Math.max(1,Math.ceil(hits.length/officialPageSize));
    officialPage=Math.min(Math.max(0,officialPage),pages-1);
    for(const b of hits.slice(officialPage*officialPageSize,(officialPage+1)*officialPageSize)){
      const a=document.createElement("a");a.className="upload-book-link";
      a.href="/mapping?grade="+b.grade+"&volume="+b.volume;
      const title=document.createElement("strong");title.textContent=b.title;
      const icon=document.createElement("span");icon.textContent="›";icon.setAttribute("aria-hidden","true");
      a.append(title,icon);node.append(a);
    }
    if(!hits.length)node.textContent="Không tìm thấy sách.";
    const old=document.getElementById("officialBookPagination");if(old)old.remove();
    if(pages>1){
      const nav=document.createElement("div");nav.id="officialBookPagination";nav.className="upload-book-pagination";
      const button=(label,delta,disabled)=>{const b=document.createElement("button");b.type="button";b.className="upload-small-btn";b.textContent=label;b.disabled=disabled;b.addEventListener("click",()=>{officialPage+=delta;renderOfficialBooks();});return b;};
      const count=document.createElement("span");count.textContent=`Trang ${officialPage+1}/${pages}`;
      nav.append(button("‹",-1,officialPage===0),count,button("›",1,officialPage===pages-1));node.after(nav);
    }
  }
  async function loadOfficialBooks(){
    const node=document.getElementById("officialBookList");
    try{
      const r=await fetch("/api/ontology/official-books",{cache:"no-store"});
      if(!r.ok)throw new Error("HTTP "+r.status);
      officialBooks=await r.json();
      document.getElementById("officialBookCount").textContent=officialBooks.length;
      renderOfficialBooks();
    }catch(e){node.textContent="Không đọc được danh mục sách: "+e.message;}
  }
  document.getElementById("officialBookSearch").addEventListener("input",()=>{officialPage=0;renderOfficialBooks();});
  async function loadOntologyLibrary() {
    const node=document.getElementById("ontologyLibraryList");
    if (!node) return;
    try {
      const r=await fetch("/api/ontology/library");
      if (!r.ok) throw new Error("HTTP "+r.status);
      const entries=await r.json();
      node.replaceChildren();
      document.getElementById("ontologyLibraryCount").textContent=entries.length;
      if (!entries.length) node.textContent="Chưa có sách mở rộng được duyệt.";
      for (const item of entries) {
        const row=document.createElement("div");
        row.className="upload-side-item";
        const label=document.createElement("strong");label.textContent=item.filename;
        const info=document.createElement("small");info.textContent=(item.domain_name||"Chưa phân loại")+" · "+item.blocks+" khối · "+item.processed_pages.length+"/"+item.total_pages+" trang";
        const btn=document.createElement("button");btn.type="button";btn.textContent="Ngừng sử dụng";
        btn.addEventListener("click",async()=>{
          const ok = window.amConfirm ? await window.amConfirm("Ngừng sử dụng sách này trong Chat? File phiên bản vẫn được giữ.", "Ngừng dùng sách?", "Ngừng dùng") : window.confirm("Ngừng sử dụng sách này trong Chat? File phiên bản vẫn được giữ."); if (!ok) return;
          btn.disabled=true;
          try {
            const res=await fetch("/api/ontology/library/"+item.source_sha256+"/deactivate",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({release_id:item.release_id})});
            if(!res.ok) throw new Error("HTTP "+res.status);
            await loadOntologyLibrary();
          } catch(e){if(window.amAlert)window.amAlert("Chưa thể ngừng sử dụng: "+e.message,"Có chút trục trặc");else window.alert("Chưa thể ngừng sử dụng: "+e.message);btn.disabled=false;}
        });
        row.append(label,info,btn);node.append(row);
      }
    }catch(e){node.textContent="Không đọc được kho: "+e.message;}
  }
  activateBtn?.addEventListener("click",async()=>{
    const d=selectedCandidate;
    if(!d||!reviewAck.checked||reviewer.value.trim().length<2){
      reviewFeedback.textContent="Nhập tên và xác nhận đã kiểm duyệt.";return;
    }
    activateBtn.disabled=true;reviewFeedback.textContent="Đang xây dựng RDF và chỉ mục E5; không đóng trang nếu muốn theo dõi.";
    try{
      const r=await fetch("/api/ontology/library/"+d.source_sha256+"/"+d.run_id+"/activate",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({reviewer:reviewer.value.trim(),acknowledged:true,manifest_sha256:d.manifest_sha256})});
      const out=await r.json();
      if(!r.ok)throw new Error(typeof out.detail==="string"?out.detail:"HTTP "+r.status);
      reviewFeedback.textContent="Đã kích hoạt kho riêng: "+out.blocks+" khối. Tải lại Chat để chọn sách.";
      reviewAck.checked=false;await loadOntologyLibrary();
    }catch(e){reviewFeedback.textContent="Chưa kích hoạt: "+e.message;}
    finally{activateBtn.disabled=false;}
  });
  async function loadOntologyCandidates() {
    const container = document.getElementById("ontologyCandidateList");
    const details = document.getElementById("ontologyCandidateDetail");
    if (!container || !details) return;
    container.textContent = "Đang kiểm tra danh sách…";
    try {
      const response = await fetch("/api/ontology/candidates?limit=20");
      if (!response.ok) throw new Error("HTTP " + response.status);
      const entries = await response.json();
      container.replaceChildren();
      document.getElementById("ontologyCandidateCount").textContent=entries.length;
      if (!entries.length) container.textContent = "Chưa có bản ứng viên.";
      for (const item of entries) {
        const row = document.createElement("div");
        row.className="upload-side-item";
        const summary=document.createElement("strong");
        summary.textContent=item.source_filename || item.source_sha256.slice(0,12);
        const info=document.createElement("small");
        info.textContent=(item.domain_name||"Chưa phân loại")+" · "+(item.status==="CANDIDATE_REVIEW_REQUIRED"?"Chờ duyệt":item.status)+" · "+(item.new_classes||0)+" lớp · "+(item.examined_blocks||0)+"/"+(item.eligible_blocks||0)+" khối";
        row.append(summary,info);
        if (item.status !== "INVALID_MANIFEST") {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = "Xem";
          button.addEventListener("click", async () => {
            if(activateBtn.disabled)return;
            const request=++detailRequest;
            if(!detailDialog.open)detailDialog.showModal();
            details.hidden = false; details.textContent = "Đang đọc bản ứng viên…";
            selectedCandidate=null;reviewPanel.hidden=true;reviewAck.checked=false;reviewFeedback.textContent="";
            try {
              const r = await fetch("/api/ontology/candidates/" + item.source_sha256 + "/" + item.run_id);
              if (!r.ok) throw new Error("HTTP " + r.status);
              const d = await r.json();
              if(request!==detailRequest)return;
              const lines = [
                d.source_filename + " | " + d.status,
                "Lĩnh vực: " + (d.domain_name||"Chưa phân loại"),
                "Model: " + d.model,
                "Phạm vi học schema: " + d.examined_blocks + "/" + d.eligible_blocks + " khối đủ điều kiện (không phải toàn bộ sách).",
                "Dữ liệu hiện hành: " + d.dataset_current + " | Ontology gốc hiện hành: " + d.base_current,
                "SHACL: " + d.shacl_conforms + " | Production: " + d.production_integration_gate,
                "HermiT: " + JSON.stringify(d.reasoner_checks),
                "KHÁI NIỆM ỨNG VIÊN (chưa duyệt ngữ nghĩa)"
              ];
              for (const c of d.concepts) lines.push(
                c.label + " | Parent đề xuất: " + c.suggested_parent +
                " | PDF " + c.evidence.page + " | " + c.evidence.block + "\n" + c.evidence.text);
              for(const rel of d.relations)lines.push("Quan hệ: "+rel.subject+" — "+rel.predicate+" — "+rel.object+" | PDF "+rel.evidence.page+" | "+rel.evidence.text);
              selectedCandidate=d;
              reviewPanel.hidden=!(d.dataset_current && d.base_current && d.status==="CANDIDATE_REVIEW_REQUIRED" && d.shacl_conforms && d.reasoner_checks?.candidate?.pass);
              lines.push("Quan hệ ứng viên: " + d.relations.length,
                "E5 (chỉ gợi ý): " + JSON.stringify(d.alignment), "Thư mục: " + d.path);
              details.textContent = lines.join("\n\n");
            } catch (err) { if(request===detailRequest)details.textContent = "Không thể xác minh bản ứng viên: " + err.message; }
          });
          row.append(button);
        }
        container.append(row);
      }
    } catch (err) { container.textContent = "Không đọc được danh mục: " + err.message; }
  }
  document.getElementById("refreshOntologyCandidates")?.addEventListener("click",()=>{loadOntologyCandidates();loadOntologyLibrary();loadDomains();loadOfficialBooks();});
  resetProgress();
  loadOntologyCandidates();
  loadOntologyLibrary();
  loadDomains();
  loadOfficialBooks();
})();

// upload.js — form submit + SSE progress + recent uploads list
(function () {
  const form = document.getElementById("uploadForm");
  const btn  = document.getElementById("uploadBtn");
  const jobCard   = document.getElementById("jobCard");
  const jobIdEl   = document.getElementById("jobId");
  const jobStatus = document.getElementById("jobStatus");
  const jobDur    = document.getElementById("jobDuration");
  const timeline  = document.getElementById("timeline");
  const recentBody= document.querySelector("#recentUploads tbody");
  const uploadsEmpty = document.getElementById("uploadsEmpty");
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
      "QUEUED": "muted", "RUNNING": "run", "INGESTING": "run",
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
  function badge(status) {
    return `<span class="badge ${statusClass(status)}">${escapeHtml(status)}</span>`;
  }

  async function loadRecent() {
    try {
      const r = await fetch("/api/uploads?limit=20");
      if (!r.ok) return;
      const arr = await r.json();
      recentBody.innerHTML = "";
      if (!arr.length) { uploadsEmpty.style.display = ""; return; }
      uploadsEmpty.style.display = "none";
      for (const u of arr) {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono">${u.id}</td>
          <td>${escapeHtml(u.filename)}</td>
          <td>${badge(u.status)}</td>
          <td>${u.page_count ?? "—"}</td>
          <td class="mono">${fmtSize(u.size_bytes)}</td>
          <td class="muted small">${u.created_at}</td>`;
        recentBody.appendChild(tr);
      }
    } catch (err) {
      console.error("loadRecent error", err);
    }
  }

  function appendEvent(ev) {
    if (!ev) return;
    const stage = ev.stage || "INFO";
    const cls = ({
      "EXTRACT": "ev-info", "CLEAN": "ev-info",
      "STRUCTURE": "ev-info", "NLP": "ev-info",
      "ONTOLOGY": "ev-info", "UPLOAD_FUSEKI": "ev-info",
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
    jobStatus.textContent = s;
    if (dur != null) jobDur.textContent = fmtDur(dur);
  }

  function startEventSource(jobId) {
    if (!window.EventSource) return false;
    const es = new EventSource("/api/jobs/" + jobId + "/events");
    es.addEventListener("progress", e => {
      try { appendEvent(JSON.parse(e.data)); }
      catch { appendEvent({ stage: "INFO", message: e.data }); }
    });
    es.addEventListener("heartbeat", e => {
      try {
        const h = JSON.parse(e.data);
        applyStatus(h.status, h.duration_ms);
      } catch {}
    });
    es.addEventListener("done", () => { es.close(); loadRecent(); });
    es.addEventListener("closed", () => es.close());
    es.onerror = () => { es.close(); pollJob(jobId); };
    return true;
  }

  async function pollJob(jobId) {
    let lastEvents = 0;
    for (let i = 0; i < 600; i++) {
      try {
        const r = await fetch("/api/jobs/" + jobId);
        if (!r.ok) break;
        const j = await r.json();
        applyStatus(j.status, j.duration_ms);
        const evs = j.progress_events || [];
        for (let k = lastEvents; k < evs.length; k++) appendEvent(evs[k]);
        lastEvents = evs.length;
        if (j.status === "SUCCESS" || j.status === "FAILED" ||
            j.status === "NEEDS_REVIEW" || j.status === "CACHE_HIT") break;
      } catch (err) { /* transient */ }
      await new Promise(r => setTimeout(r, 1000));
    }
    loadRecent();
  }

  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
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
      btn.disabled = true;
      btn.textContent = "Đang tải lên…";

      const fd = new FormData(form);
      try {
        const r = await fetch("/api/upload", { method: "POST", body: fd });
        const j = await r.json();
        if (!r.ok) {
          showFeedback("Không thể tải lên: " + (typeof j.detail === "string" ? j.detail : r.statusText), true);
          return;
        }
        showFeedback(j.deduplicated
          ? "Đã có tài liệu trùng SHA-256; sử dụng lại dữ liệu đã lưu."
          : "Đã nhận tệp. Theo dõi từng bước xử lý ở timeline bên dưới.");
        jobCard.style.display = "";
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
      } finally {
        btn.disabled = false;
        btn.textContent = "Bắt đầu nhập dữ liệu ↗";
      }
    });
  }

  loadRecent();
})();

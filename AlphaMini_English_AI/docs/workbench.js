/* =============================================================
   AlphaMini KB Workbench — Client logic
   Phase 10 (2026-09-15) — Dashboard + Chat NLP
   ============================================================= */

const API    = "http://localhost:8000";
const POLL_MS = 1000;  // poll /api/state khi worker đang chạy

// ---------- State ----------
const state = {
  file: null,
  bookId: "",
  busy: false,
  chatBusy: false,
  pollTimer: null,
};

// ---------- Helpers ----------
const $  = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function show(el)  { el?.classList.remove("hidden"); }
function hide(el)  { el?.classList.add("hidden"); }
function fmtBytes(b) {
  if (b < 1024) return `${b} B`;
  if (b < 1024*1024) return `${(b/1024).toFixed(1)} KB`;
  return `${(b/1024/1024).toFixed(2)} MB`;
}
function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
// Convert simple markdown (**bold**, *italic*, • bullets, newlines)
function nlToHtml(s) {
  const safe = escapeHtml(s);
  return safe
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>")
    .replace(/\n/g, "<br>");
}

async function api(path, opts = {}) {
  try {
    const res = await fetch(API + path, opts);
    const text = await res.text();
    let data;
    try { data = JSON.parse(text); } catch { data = { raw: text }; }
    if (!res.ok) throw new Error(data.error || data.detail || `${res.status} ${res.statusText}`);
    return data;
  } catch (err) {
    throw new Error(err.message || String(err));
  }
}

// =================================================================
// TABS
// =================================================================
$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    $$(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    $$(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${target}`));
    if (target === "dashboard") refreshDashboard();
  });
});

// =================================================================
// HEALTH + STATS (top bar + dashboard banner)
// =================================================================
async function checkHealth() {
  const pill = $("#health-pill");
  const dot  = $("#health-dot");
  const txt  = $("#health-text");
  try {
    const h = await api("/api/health");
    pill.classList.remove("has-err");
    pill.classList.add("is-ok");
    dot.className = "dot dot-ok";
    txt.textContent = `OK · ${h.triples ?? 0} triples`;
    $("#stat-triples").textContent = h.triples ?? "—";
    return { ok: true, data: h };
  } catch (err) {
    pill.classList.remove("is-ok");
    pill.classList.add("has-err");
    dot.className = "dot dot-err";
    txt.textContent = "Lỗi";
    $("#stat-triples").textContent = "—";
    return { ok: false, err };
  }
}
async function refreshStats() {
  try {
    const g = await api("/api/graphs");
    const list = Array.isArray(g) ? g : (g.graphs ?? []);
    $("#stat-graphs").textContent = list.length;
    return list;
  } catch {
    $("#stat-graphs").textContent = "—";
    return [];
  }
}

// =================================================================
// DASHBOARD: health banner + graphs
// =================================================================
async function refreshDashboard() {
  const banner = $("#health-banner");
  banner.classList.remove("is-ok", "is-err");
  $("#hb-icon").textContent = "●";
  $("#hb-title").textContent = "Đang kiểm tra…";
  $("#hb-sub").textContent = "—";

  const h = await checkHealth();
  if (h.ok) {
    banner.classList.add("is-ok");
    $("#hb-icon").textContent = "✓";
    $("#hb-title").textContent = "Mọi thứ đang chạy tốt";
    $("#hb-sub").textContent = `Backend OK · Fuseki OK · ${h.data.triples} triples`;
  } else {
    banner.classList.add("is-err");
    $("#hb-icon").textContent = "✕";
    $("#hb-title").textContent = "Có lỗi kết nối";
    $("#hb-sub").textContent = h.err?.message || "Không liên lạc được Backend / Fuseki";
  }

  await renderGraphs();
  await renderLogFromState();
}

async function renderGraphs() {
  const wrap = $("#graphs-list");
  wrap.innerHTML = '<div class="muted">Đang tải…</div>';
  try {
    const list = await refreshStats();
    if (!list.length) {
      wrap.innerHTML = '<div class="muted" style="padding:20px">Chưa có named graph nào. Hãy thêm PDF trước.</div>';
      return;
    }
    wrap.innerHTML = list.map((x) => {
      const label = x.uri || x.name || x.id || x.graph || "(no uri)";
      return `
        <div class="graph-row">
          <span class="guri">${escapeHtml(label)}</span>
          <span class="gtriples">${Number(x.triples || 0).toLocaleString("vi-VN")}</span>
        </div>`;
    }).join("");
  } catch (err) {
    wrap.innerHTML = `<div class="muted" style="padding:20px">⚠ Không tải được: ${escapeHtml(err.message)}</div>`;
  }
}
$("#btn-health-refresh")?.addEventListener("click", refreshDashboard);

// =================================================================
// DASHBOARD: Upload + Ingest
// =================================================================
const dz = $("#dropzone");
const fileInput = $("#pdf-file");

function suggestBookId(name) {
  if (!name) return "";
  const m1 = name.match(/(\d+).*?(global|gs).*?(?:b(?:ook)?\s*(\d+))?/i);
  if (m1) return `gs-g${m1[1]}-b${m1[3] || "1"}`;
  const m2 = name.match(/g\s*(\d+).*?b\s*(\d+)/i);
  if (m2) return `gs-g${m2[1]}-b${m2[2]}`;
  return "";
}

function onFileSelected(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    alert("Chỉ chấp nhận file PDF.");
    return;
  }
  state.file = file;
  $("#dz-empty").classList.add("hidden");
  $("#dz-filled").classList.remove("hidden");
  $("#dz-file-name").textContent = file.name;
  $("#dz-file-meta").textContent = fmtBytes(file.size);
  dz.classList.add("has-file");
  const sug = suggestBookId(file.name);
  const hint = $("#book-id-hint");
  if (sug && !$("#book-id").value.trim()) {
    hint.textContent = `Gợi ý: ${sug} (bấm để dùng)`;
    hint.dataset.suggestion = sug;
  } else if (!sug) {
    hint.textContent = "Không tự gợi ý được — gõ tay theo format gs-gX-bY";
    hint.dataset.suggestion = "";
  }
  refreshIngestBtn();
}
function clearFile() {
  state.file = null;
  fileInput.value = "";
  $("#dz-filled").classList.add("hidden");
  $("#dz-empty").classList.remove("hidden");
  dz.classList.remove("has-file");
  $("#book-id-hint").textContent = "Gợi ý sẽ hiện ở đây";
  $("#book-id-hint").dataset.suggestion = "";
  refreshIngestBtn();
}
function refreshIngestBtn() {
  const ok = !!state.file && /^[a-z0-9-]+$/i.test(state.bookId.trim());
  $("#btn-ingest").disabled = !ok;
}

dz?.addEventListener("click", (e) => {
  if (e.target.closest("#dz-remove")) return;
  fileInput.click();
});
fileInput?.addEventListener("change", () => onFileSelected(fileInput.files[0]));
$("#dz-remove")?.addEventListener("click", (e) => {
  e.preventDefault(); e.stopPropagation(); clearFile();
});
["dragenter", "dragover"].forEach((ev) =>
  dz?.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("is-dragging"); })
);
["dragleave", "drop"].forEach((ev) =>
  dz?.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("is-dragging"); })
);
dz?.addEventListener("drop", (e) => {
  const f = e.dataTransfer?.files?.[0];
  if (f) onFileSelected(f);
});
$("#book-id")?.addEventListener("input", () => {
  state.bookId = $("#book-id").value.trim();
  refreshIngestBtn();
});
$("#book-id-hint")?.addEventListener("click", () => {
  const sug = $("#book-id-hint").dataset.suggestion;
  if (sug) {
    $("#book-id").value = sug;
    state.bookId = sug;
    refreshIngestBtn();
  }
});

// Ingest button — Phase 10: posts PDF to /api/ingest (now non-blocking)
$("#btn-ingest")?.addEventListener("click", async () => {
  if (state.busy || !state.file) return;
  state.busy = true;
  const btn = $("#btn-ingest");
  btn.disabled = true;
  const origHtml = btn.innerHTML;
  btn.innerHTML = '<span class="btn-icon">⏳</span><span class="btn-text">Đang upload…</span>';

  const fd = new FormData();
  fd.append("book_id", state.bookId);
  fd.append("pdf", state.file, state.file.name);

  try {
    const res = await fetch(API + "/api/ingest", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    appendLog(`▶ Ingest queued: ${data.book_id} (${state.file.name})`);
    appendLog(`  · poll ${data.poll_url}`);
    // Start polling state
    startPollingState();
  } catch (err) {
    appendLog(`✗ Ingest failed to queue: ${err.message}`);
    setProgress({ status: "FAILED", completed: 0, total: 0, error: err.message });
  } finally {
    state.busy = false;
    btn.innerHTML = origHtml;
    btn.disabled = false;
  }
});

// Mock button — uses /api/ingest-mock (Form book_id)
$("#btn-mock")?.addEventListener("click", async () => {
  if (state.busy) return;
  state.busy = true;
  appendLog(`▶ Mock ingest: book_id=${state.bookId || "gs-g3-b1"}`);
  try {
    const fd = new FormData();
    fd.append("book_id", state.bookId || "gs-g3-b1");
    const res = await fetch(API + "/api/ingest-mock", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    appendLog(`✓ Mock done (returncode=${data.returncode ?? "?"})`);
  } catch (err) {
    appendLog(`✗ Mock failed: ${err.message}`);
  } finally {
    state.busy = false;
    await checkHealth();
    await refreshStats();
  }
});

// =================================================================
// PROGRESS + LOG  (poll /api/state)
// =================================================================
function setProgress({ status, completed, total, error }) {
  const fill = $("#progress-fill");
  const meta = $("#progress-meta");
  const badge = $("#progress-status");
  if (!fill || !meta || !badge) return;
  badge.textContent = status || "IDLE";
  badge.className = `badge ${status === "SUCCESS" ? "badge-green" : status === "FAILED" ? "badge-red" : "badge-blue"}`;
  const pct = total > 0 ? Math.round((completed / total) * 100) : (status === "SUCCESS" ? 100 : 0);
  fill.style.width = `${pct}%`;
  fill.classList.remove("is-failed", "is-done");
  if (status === "FAILED") fill.classList.add("is-failed");
  if (status === "SUCCESS") fill.classList.add("is-done");
  meta.textContent = error
    ? `Lỗi: ${error}`
    : `${completed}/${total} bước · ${pct}%`;
}

function appendLog(line) {
  const tail = $("#log-tail");
  if (!tail) return;
  if (tail.querySelector(".muted")) tail.innerHTML = "";
  const ts = new Date().toLocaleTimeString("vi-VN", { hour12: false });
  const div = document.createElement("div");
  div.textContent = `[${ts}] ${line}`;
  tail.appendChild(div);
  tail.scrollTop = tail.scrollHeight;
}

async function renderLogFromState() {
  try {
    const s = await api("/api/state");
    const tail = $("#log-tail");
    if (tail && Array.isArray(s.logs) && s.logs.length) {
      // Replace logs với snapshot mới nhất (để khỏi duplicate khi refresh)
      tail.innerHTML = s.logs.map((l) => {
        const ts = new Date().toLocaleTimeString("vi-VN", { hour12: false });
        return `<div>[${ts}] ${escapeHtml(l)}</div>`;
      }).join("");
      tail.scrollTop = tail.scrollHeight;
    }
    setProgress({
      status: s.status || "IDLE",
      completed: s.progress?.completed || 0,
      total: s.progress?.total || 0,
      error: s.error,
    });
    return s;
  } catch {
    return null;
  }
}

function startPollingState() {
  stopPollingState();
  state.pollTimer = setInterval(async () => {
    const s = await renderLogFromState();
    if (!s) return;
    // Dừng polling khi job kết thúc
    if (s.status && s.status !== "RUNNING") {
      stopPollingState();
      await checkHealth();
      await refreshStats();
      await renderGraphs();
    }
  }, POLL_MS);
}
function stopPollingState() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}
$("#btn-log-clear")?.addEventListener("click", () => {
  const tail = $("#log-tail");
  if (tail) tail.innerHTML = '<span class="muted">Đã xóa.</span>';
});

// =================================================================
// CHAT NLP
// =================================================================
function addChatMessage(role, text, meta = "") {
  const stream = $("#chat-stream");
  if (!stream) return;
  const div = document.createElement("div");
  div.className = `chat-msg chat-msg-${role}`;  // user | bot | error
  div.innerHTML = `
    <div class="chat-text">${role === "user" ? escapeHtml(text) : nlToHtml(text)}</div>
    ${meta ? `<div class="chat-meta">${escapeHtml(meta)}</div>` : ""}
  `;
  stream.appendChild(div);
  stream.scrollTop = stream.scrollHeight;
}

function setSuggestions(list) {
  const wrap = $("#chat-suggestions");
  if (!wrap) return;
  wrap.innerHTML = "";
  (list || []).forEach((s) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip";
    btn.textContent = s;
    btn.addEventListener("click", () => {
      $("#chat-input").value = s;
      $("#chat-form").requestSubmit();
    });
    wrap.appendChild(btn);
  });
}

async function loadDefaultSuggestions() {
  try {
    const data = await api("/api/chat/examples");
    setSuggestions((data.examples || []).slice(0, 4));
  } catch {
    setSuggestions(["danh sách lớp", "từ vựng lớp 3"]);
  }
}

$("#chat-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (state.chatBusy) return;
  const q = $("#chat-input").value.trim();
  if (!q) return;

  state.chatBusy = true;
  $("#chat-input").value = "";
  addChatMessage("user", q);
  addChatMessage("bot", "⏳ Đang hỏi KB…", "");

  try {
    const r = await fetch(API + "/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    });
    const data = await r.json();
    if (!r.ok || !data.ok) throw new Error(data.error || `HTTP ${r.status}`);

    // Remove "Đang hỏi KB…" placeholder (the last bot msg)
    const stream = $("#chat-stream");
    const lastBot = stream?.querySelector(".chat-msg-bot:last-child");
    if (lastBot && lastBot.textContent.includes("Đang hỏi")) lastBot.remove();

    addChatMessage(
      "bot",
      data.reply || "(không có phản hồi)",
      `${data.pattern || "?"} · ${data.count ?? 0} dòng`
    );
    setSuggestions(data.suggestions || []);
  } catch (err) {
    // Replace placeholder with error
    const stream = $("#chat-stream");
    const lastBot = stream?.querySelector(".chat-msg-bot:last-child");
    if (lastBot) {
      lastBot.classList.remove("chat-msg-bot");
      lastBot.classList.add("chat-msg-error");
      lastBot.innerHTML = `<div class="chat-text">⚠️ ${escapeHtml(err.message)}</div>`;
    }
    setSuggestions(["danh sách lớp", "từ vựng lớp 3"]);
  } finally {
    state.chatBusy = false;
  }
});

// =================================================================
// INIT
// =================================================================
(async function init() {
  await checkHealth();
  await refreshStats();
  await loadDefaultSuggestions();
  await renderLogFromState();
  // Periodic pill refresh
  setInterval(async () => {
    await checkHealth();
    await refreshStats();
  }, 30000);
})();

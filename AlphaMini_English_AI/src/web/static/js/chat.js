/* AlphaMini conversational UI: chat-style turns with inspectable KB provenance.
 * No raw server strings inserted into HTML without escaping.
 * Session history remains in existing /api/chat/history SQLite endpoint.
 */
(function () {
  "use strict";
  const form = document.getElementById("chatForm");
  const input = document.getElementById("chatInput");
  const send = document.getElementById("chatBtn");
  const thread = document.getElementById("chatHistory");
  const welcome = document.getElementById("chatWelcome");
  const newButton = document.getElementById("newSessionBtn");
  const confirmNewChatDialog = document.getElementById("confirmNewChatDialog");
  const cancelNewChatButton = document.getElementById("cancelNewChatBtn");
  const confirmNewChatButton = document.getElementById("confirmNewChatBtn");
  const understandingMode = document.getElementById("qaUnderstandingMode");
  const ollamaStatus = document.getElementById("qaOllamaStatus");
  const ollamaLabel = document.getElementById("qaOllamaLabel");
  const source = document.getElementById("qaSourceStatus");
  const sourceLabel = document.getElementById("qaSourceLabel");
  const sourceDetail = document.getElementById("qaConnectionDetail");
  const sourceMenu = document.getElementById("qaSourceMenu");
  const datasetSelect = document.getElementById("qaDatasetSelect");
  const graphSelect = document.getElementById("qaGraphSelect");
  const refreshButton = document.getElementById("qaRefreshDatasets");
  const librarySelect = document.getElementById("qaLibrarySource");
  const gradeSelect = document.getElementById("qaGradeScope");
  const unitTag = document.getElementById("qaLearningUnit");
  const unitKey = (sid) => "alphamini.chat.selected_unit." + sid;
  let runtimeUnit = null;
  function unitFor(sid, grade) {
    if (!sid || !grade) return null;
    if (runtimeUnit?.sid === sid && runtimeUnit.grade === Number(grade)) return runtimeUnit.unit;
    try {
      const v = JSON.parse(localStorage.getItem(unitKey(sid)) || "null");
      return v && v.grade === Number(grade) && Number.isInteger(v.unit) && v.unit >= 1 && v.unit <= 30 ? v.unit : null;
    } catch (_) { return null; }
  }
  function showUnit(unit) {
    if (!unitTag) return;
    unitTag.hidden = unit === null;
    unitTag.textContent = unit === null ? "" : "Đang khóa Unit " + unit;
  }

  const kbToggle = document.getElementById("qaKbEnabled");
  const ragToggle = document.getElementById("qaRagEnabled");
  const ollamaToggle = document.getElementById("qaOllamaEnabled");
  if (!form || !input || !thread) return;

  const STORAGE_KEY = "alphamini.chat.session_id";
  const SELECTION_KEY = "alphamini.chat.selected_source";
  // KB facts and KB-backed RAG are independent; Ollama only edits language.
  const analysisPreference = "hybrid_auto";
  let currentDataset = "AlphaminiEnglishAi";
  let currentGraph = "";
  let datasetInfos = [];
  const GRADE_KEY = "alphamini.chat.grade_scope";
  let gradeScope = "";
  try {
    const savedGrade = localStorage.getItem(GRADE_KEY) || "";
    if (/^(?:[1-9]|1[0-2])$/.test(savedGrade)) gradeScope = savedGrade;
  } catch (_) {}
  if (gradeSelect) gradeSelect.value = gradeScope;
  let libraryScope = "";
  try {
    const saved = JSON.parse(localStorage.getItem(SELECTION_KEY) || "{}");
    if (typeof saved.dataset === "string" && /^[A-Za-z][A-Za-z0-9_.-]{0,63}$/.test(saved.dataset))
      currentDataset = saved.dataset;
    if (typeof saved.graph === "string" && saved.graph.length < 1024)
      currentGraph = saved.graph;
    if (typeof saved.library === "string" && /^[a-f0-9]{64}$/.test(saved.library))
      libraryScope = saved.library;
  } catch (_) { /* storage disabled or old source format */ }
  let sessionId = "";
  let pending = false;
  let sessionEpoch = 0;
  let sourceCheckEpoch = 0;

  function applyConversationalScope(data, sid) {
  if (data.route === "learning_scope_selected" &&
      data.coverage?.scope_applied === true && data.coverage?.all_grades === true) {
    gradeScope = "";
    runtimeUnit = null;
    if (gradeSelect) gradeSelect.value = "";
    try {
      localStorage.removeItem(GRADE_KEY);
      localStorage.removeItem(unitKey(sid));
    } catch (_) {}
    showUnit(null);
    input.placeholder = "Hỏi kiến thức Global Success từ lớp 1 đến lớp 12…";
    return;
  }
  if (data.route === "learning_scope_selected" && data.coverage?.scope_applied === true &&
      Number.isInteger(data.grade_scope) && data.grade_scope >= 1 && data.grade_scope <= 12) {
    gradeScope = String(data.grade_scope);
    if (gradeSelect) gradeSelect.value = gradeScope;
    const learnedUnit = Number.isInteger(data.unit_scope) ? data.unit_scope : null;
    runtimeUnit = {sid, grade:data.grade_scope, unit:learnedUnit};
    try {
      localStorage.setItem(GRADE_KEY, gradeScope);
      if (learnedUnit === null) localStorage.removeItem(unitKey(sid));
      else localStorage.setItem(unitKey(sid), JSON.stringify({grade:data.grade_scope, unit:learnedUnit}));
    } catch (_) {}
    showUnit(learnedUnit);
    input.placeholder = "Hỏi kiến thức lớp " + gradeScope + (learnedUnit ? ", Unit " + learnedUnit : "") + "…";
  }
  }
  function analysisModeForTurn() { return analysisPreference; }
  function useQwen3() { return false; }
  const SOURCES_KEY = "alphamini.chat.source_switches.v1";
  try {
    const saved = JSON.parse(localStorage.getItem(SOURCES_KEY) || "null");
    if (saved && typeof saved.kb === "boolean" && kbToggle) kbToggle.checked = saved.kb;
    if (saved && typeof saved.rag === "boolean" && ragToggle) ragToggle.checked = saved.rag;
    if (saved && typeof saved.ollama === "boolean" && ollamaToggle)
      ollamaToggle.checked = saved.ollama;
  } catch (_) { /* browser storage disabled */ }
  function updateSourceControls() {
    for (const control of [kbToggle, ragToggle, ollamaToggle]) {
      if (control) control.disabled = pending || (control === ollamaToggle && !!libraryScope);
    }
  }
  for (const control of [kbToggle, ragToggle, ollamaToggle]) {
    if (!control) continue;
    control.addEventListener("change", () => {
      updateSourceControls();
      try { localStorage.setItem(SOURCES_KEY, JSON.stringify({
        kb: kbToggle?.checked === true, rag: ragToggle?.checked === true,
        ollama: ollamaToggle?.checked === true,
      })); } catch (_) { /* non-persistent browser */ }
    });
  }
  updateSourceControls();
  function safe(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));
  }
  function storageKey() {
    if (libraryScope) return STORAGE_KEY + ".library." + encodeURIComponent(libraryScope);
    return STORAGE_KEY + "." + encodeURIComponent(currentDataset) + "." +
      encodeURIComponent(currentGraph || "all");
  }
  function getSid(fresh = false) {
    const key = storageKey();
    if (!fresh) try {
      let existing = localStorage.getItem(key);
      if (!existing && !libraryScope && currentDataset === "AlphaminiEnglishAi" && !currentGraph)
        existing = localStorage.getItem(STORAGE_KEY);
      if (existing && /^[a-zA-Z0-9-]{12,70}$/.test(existing)) {
        localStorage.setItem(key, existing);
        return existing;
      }
    } catch (_) { /* private browsing or storage disabled */ }
    const id = (window.crypto && crypto.randomUUID)
      ? crypto.randomUUID() : "s-" + Date.now().toString(36) + Math.random().toString(36).slice(2);
    try { localStorage.setItem(key, id); } catch (_) {}
    return id;
  }
  function now() { return new Date().toISOString(); }
  function hhmm(time) {
    if (!time) return "";
    const date = new Date(time);
    return Number.isFinite(date.getTime())
      ? date.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" }) : "";
  }
  function setSource(backend, isError, label) {
    if (!source) return;
    source.dataset.state = isError ? "error" : (backend ? "ok" : "unknown");
    if (sourceLabel) sourceLabel.textContent = "Fuseki";
    source.setAttribute("aria-label", isError ? "Fuseki: Mất kết nối. Mở bảng chọn kho" :
      backend ? "Fuseki: Đã kết nối. Mở bảng chọn kho" : "Fuseki: Đang kiểm tra. Mở bảng chọn kho");
  }
  function formatNumber(value) {
    return Number.isFinite(Number(value)) ? Number(value).toLocaleString("vi-VN") : "—";
  }
  function graphTitle(uri) {
    if (uri.includes("kb-v3:grade-catalogue")) return "Danh mục lớp / tập (v3)";
    if (uri.includes("kb-v3:source:")) return "Nguồn PDF · " + uri.slice(-13);
    if (uri.length > 66) return uri.slice(0, 34) + "…" + uri.slice(-24);
    return uri;
  }
  function fillGraphOptions() {
    if (!graphSelect) return;
    const item = datasetInfos.find(entry => entry.name === currentDataset);
    graphSelect.replaceChildren();
    graphSelect.add(new Option("Tất cả graph · Tự động", ""));
    for (const uri of (item && Array.isArray(item.graphs) ? item.graphs : [])) {
      const option = new Option(graphTitle(uri), uri);
      option.title = uri;
      graphSelect.add(option);
    }
    if (!Array.from(graphSelect.options).some(option => option.value === currentGraph))
      currentGraph = "";
    graphSelect.value = currentGraph;
    graphSelect.disabled = pending || !!libraryScope || !item || !item.graph_count;
  }
  function persistSelection() {
    try { localStorage.setItem(SELECTION_KEY, JSON.stringify({
      dataset: currentDataset, graph: currentGraph, library: libraryScope
    })); } catch (_) {}
  }
  function beginSourceSession() {
    // New source, new session. Do not delete the previous SQLite history.
    chatStatus("", "");
    sessionEpoch += 1;
    sourceCheckEpoch += 1;
    persistSelection();
    sessionId = getSid(true);
    thread.querySelectorAll(".msg").forEach(node => node.remove());
    showWelcome();
    input.value = "";
    resizeInput();
    loadHistory();
  }
  function switchSource(dataset, graph) {
    graph = graph || "";
    if (pending || (dataset === currentDataset && graph === currentGraph)) return;
    currentDataset = dataset;
    currentGraph = graph;
    fillGraphOptions();
    if (datasetSelect) datasetSelect.value = currentDataset;
    // The official dataset selector is inactive while a library is selected.
    if (!libraryScope) beginSourceSession();
    else persistSelection();
    refreshSourceStatus();
  }
  async function loadDatasets(refresh = false) {
    if (!datasetSelect || !graphSelect) return;
    if (refreshButton) refreshButton.disabled = true;
    try {
      const response = await fetch("/api/chat/datasets" + (refresh ? "?refresh=true" : ""), {
        cache: "no-store"
      });
      if (!response.ok) throw new Error("Không thể đọc danh sách Dataset.");
      const info = await response.json();
      datasetInfos = Array.isArray(info.datasets) ? info.datasets : [];
      datasetSelect.replaceChildren();
      for (const row of datasetInfos) {
        const option = new Option("/" + row.name +
          (row.triples == null ? " · Đang đếm triple…" : " · " + formatNumber(row.triples) + " triple"), row.name);
        option.disabled = row.connected === false;
        option.title = "/" + row.name + (row.error ? " · " + row.error : "");
        datasetSelect.add(option);
      }
      const available = datasetInfos.some(row =>
        row.name === currentDataset && row.connected !== false);
      const next = available ? currentDataset : (datasetInfos.find(row =>
        row.name === info.default_dataset && row.connected !== false) ||
        datasetInfos.find(row => row.connected !== false) || {}).name;
      if (!next) throw new Error("Fuseki chưa có Dataset khả dụng.");
      if (currentDataset !== next) {
        switchSource(next, "");
      } else {
        const previousGraph = currentGraph;
        fillGraphOptions();
        datasetSelect.value = currentDataset;
        if (previousGraph !== currentGraph) {
          // The graph was deleted or renamed: the old history belongs to a
          // different scope and must not appear under the new graph choice.
          if (!libraryScope) beginSourceSession();
        }
      }
      persistSelection();
      await refreshSourceStatus();
    } catch (error) {
      setSource("", true);
      if (sourceDetail) {
        sourceDetail.textContent = error.message;
        sourceDetail.dataset.state = "error";
      }
    } finally {
      if (refreshButton) refreshButton.disabled = pending;
    }
  }
  async function refreshSourceStatus() {
    if (!source) return;
    const checkId = ++sourceCheckEpoch;
    const dataset = currentDataset;
    const graph = currentGraph;
    const params = new URLSearchParams({ dataset });
    if (graph) params.set("graph", graph);
    try {
      const response = await fetch("/api/chat/source?" + params.toString(), { cache: "no-store" });
      if (!response.ok) throw new Error("Kho được chọn chưa sẵn sàng (HTTP " + response.status + ").");
      const info = await response.json();
      if (checkId !== sourceCheckEpoch || currentDataset !== dataset || currentGraph !== graph) return;
      setSource(info.backend, !info.ready);
      const mode = info.backend === "v3-read-only"
        ? "Chat NLP · Global Success" :
          (info.backend === "empty-read-only" ? "Chưa có dữ liệu RDF" : "Tra cứu chứng cứ RDF");
      const graphScope = graph ? " · 1 graph đã chọn" :
        " · " + formatNumber(info.graph_count) + " named graph";
      const details = "/" + dataset + graphScope +
        (info.triples != null ? " · Tổng Dataset: " + formatNumber(info.triples) + " triple" : "") +
        "\n" + mode + " · Chỉ đọc";
      if (sourceDetail) {
        sourceDetail.textContent = details;
        sourceDetail.dataset.state = info.ready ? "ok" : "error";
      }
      source.title = "Fuseki 127.0.0.1:3030" + details.replace(/\n/g, " · ");
    } catch (error) {
      if (checkId !== sourceCheckEpoch) return;
      setSource("", true);
      if (sourceDetail) {
        sourceDetail.textContent = "Không kết nối được /" + dataset + ": " + error.message;
        sourceDetail.dataset.state = "error";
      }
      source.title = error.message;
    }
  }
  function hideWelcome() { if (welcome) welcome.hidden = true; }
  function showWelcome() { if (welcome) welcome.hidden = false; }
  function toBottom() { thread.scrollTop = thread.scrollHeight; }
  function resizeInput() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 135) + "px";
  }
  function sessionBusy(value) {
    pending = Boolean(value);
    send.disabled = pending;
    if (gradeSelect) gradeSelect.disabled = pending || !!libraryScope;
    if (librarySelect) librarySelect.disabled = pending;
    input.disabled = pending;
    if (datasetSelect) datasetSelect.disabled = pending || !!libraryScope;
    if (graphSelect) graphSelect.disabled = pending || !!libraryScope || !datasetInfos.some(row =>
      row.name === currentDataset && row.graph_count > 0);
    if (refreshButton) refreshButton.disabled = pending;
    if (newButton) newButton.disabled = pending;
    updateSourceControls();
    form.setAttribute("aria-busy", String(pending));
  }

  function traceMarkup(meta) {
    if (!meta || typeof meta !== "object") return "";
    const graphList = Array.isArray(meta.graphs) ? meta.graphs : [];
    const facts = Array.isArray(meta.evidence) ? meta.evidence : [];
    // Evidence can have typed rows with no subject/predicate/object. Avoid
    // an empty three-column table while preserving inspectable raw source text.
    const evidenceRows = facts.map(item => {
      const raw = item && typeof item.raw === "object" && item.raw ? item.raw : {};
      const content = Array.isArray(raw.content) ? raw.content.join("\n") : "";
      return {
        subject: String(item?.subject || raw.block || raw.source_block_id || raw.blockId || ""),
        predicate: String(item?.predicate || raw.kind || raw.source_type || "") +
          (raw.content_review === "raw_ocr_not_content_reviewed"
            ? " · OCR chưa duyệt" :
            raw.content_review === "pdf_image_checked"
              ? " · Đối chiếu ảnh PDF" : ""),
        object: String(item?.object || raw.text || content || raw.word || raw.label || "")
      };
    }).filter(item => item.object.trim().length > 0);
    const entities = meta.entities && typeof meta.entities === "object" ? meta.entities : {};
    const query = typeof meta.sparql_query === "string" ? meta.sparql_query : "";
    const intent = meta.intent || "";
    const backend = meta.qa_backend || "";
    const sections = [];
    sections.push('<div><h4>Phân tích câu hỏi</h4><p>Intent: <strong>' + safe(intent) +
      '</strong>' + (meta.dataset ? ' · Dataset: /' + safe(meta.dataset) : '') +
      (meta.graph ? ' · Graph: ' + safe(meta.graph) : '') +
      (backend ? ' · Nguồn: ' + safe(backend) : '') +
      (meta.duration_ms != null ? ' · ' + safe(meta.duration_ms) + ' ms' : '') + '</p></div>');
    if (meta.router_telemetry && typeof meta.router_telemetry === "object") {
      const telemetry = meta.router_telemetry;
      const modeName = {kb_only: "KB thuần", hybrid_auto: "Hybrid tự động",
        qwen_always: "LLM luôn phân tích"}[meta.analysis_mode] || meta.analysis_mode || "";
      sections.push('<div><h4>Bộ điều phối NLP</h4><p>' +
        safe(modeName) + " · Độ tin cậy: " + safe(telemetry.confidence ?? "—") +
        " · " + safe(telemetry.status || "—") +
        " · LLM: " + safe(telemetry.model_ms ?? 0) +
        ' ms</p><p>' +
        'Đã gọi mô hình: ' + safe(telemetry.model_called === true ? 'Có' : 'Không') +
        ' · JSON được xác minh: ' + safe(telemetry.model_valid === true ? 'Có' : 'Không') +
        ' · Đã dùng kết quả để truy vấn KB: ' + safe(telemetry.model_applied === true ? 'Có' : 'Không') +
        '</p>' +
        (telemetry.validation_error ?
          '<p>Lỗi bộ phân tích: ' + safe(telemetry.validation_error) + '</p>' : '') +
        (telemetry.validated_slots ?
          '<h4>Tham số LLM đã xác minh</h4><pre><code>' +
          safe(JSON.stringify(telemetry.validated_slots, null, 2)) +
          '</code></pre>' : '') +
        '</div>');
    }
    if (meta.source_mode && meta.source_mode !== "legacy") {
      const names = {kb_rag:"KB + RAG", kb_only:"Chỉ KB", rag_only:"Chỉ RAG", off:"Đã tắt nguồn"};
      const l = meta.ollama_telemetry || {};
      const kb = meta.kb_telemetry || {};
      const rag = meta.rag_telemetry || {};
      sections.push('<div><h4>Nguồn tri thức</h4><p>' + safe(names[meta.source_mode] || meta.source_mode) +
        ' · KB: ' + (meta.kb_enabled ? safe(kb.status || 'Đang bật') : 'Tắt') +
        (kb.duration_ms != null ? ' · ' + safe(kb.duration_ms) + ' ms' : '') +
        ' · RAG: ' + (meta.rag_enabled ? safe(rag.status || 'Đang bật') : 'Tắt') +
        (rag.duration_ms != null ? ' · ' + safe(rag.duration_ms) + ' ms' : '') +
        ' · AI: ' + (meta.ollama_enabled ? safe(l.status || 'Đã bật') : 'Tắt') +
        '</p></div>');
    }
    if (meta.rag_telemetry && typeof meta.rag_telemetry === "object") {
      const r = meta.rag_telemetry;
      const names = {retrieved:"Có dẫn chứng RAG từ KB", answered:"Có đoạn sách được truy xuất",
        insufficient_evidence:"Chưa đủ bằng chứng phù hợp",
        unresolved_kb_scope:"Chưa xác định duy nhất lớp/Unit",
        disabled:"Tắt",no_matching_passage:"Không đủ bằng chứng khớp",
        kb_error:"KB chưa xác minh được",unavailable:"Index/model chưa sẵn sàng"};
      const state = names[r.status] || (r.status === "skipped" ? "Không cần truy xuất" : "Chưa có kết quả");
      sections.push('<div><h4>Truy xuất RAG · Dữ liệu KB</h4><p>' + safe(state) +
        ' · Số trích dẫn: ' + safe(r.hits ?? 0) +
        (r.model ? ' · Embedding: ' + safe(r.model) : '') +
        (r.scope ? ' · Lớp ' + safe(r.scope.grade) + ', tập ' + safe(r.scope.volume) +
          ', Unit ' + safe(r.scope.unit) : '') + '</p></div>');
    }
    const scope = meta.coverage || meta.kb_telemetry?.source_scope;
    if (scope?.status) {
      const labels = {
        REGISTERED_SCOPE_COMPLETE:"Các PDF trong phạm vi cấu hình đã được nạp đủ trang",
        REGISTERED_SCOPE_PARTIAL:"Chỉ có một phần nguồn sách được đăng ký",
        SOURCE_NOT_REGISTERED:"Chưa đăng ký PDF cho lớp/tập yêu cầu",
        PAGE_OUTSIDE_SOURCE_PDF:"Trang nằm ngoài phạm vi PDF gốc",
        PAGE_NOT_PROCESSED:"Trang nguồn chưa xử lý",
        PAGE_IN_REGISTERED_DATASET:"Trang có trong Dataset đã đăng ký",
        OUTSIDE_CONFIGURED_VOLUMES:"Tập sách không nằm trong cấu hình hiện tại",
        OUTSIDE_CONFIGURED_GRADES:"Lớp không nằm trong cấu hình hiện tại"
      };
      const missing = (scope.unregistered_volumes || [])
        .map(s => "lớp " + safe(s.grade) + " tập " + safe(s.volume)).join(", ");
      sections.push('<div><h4>Độ bao phủ nguồn sách (khác độ đúng ngữ nghĩa)</h4><p>' +
        safe(labels[scope.status] || scope.status) +
        ' · PDF đã nạp: ' + safe(scope.registered_books ?? 0) +
        '/' + safe(scope.configured_slots ?? 0) +
        (missing ? ' · Chưa đăng ký: ' + missing : '') +
        '</p><p>Không tìm thấy trong dữ liệu đã nạp không đồng nghĩa với ' +
        'không tồn tại trong sách chưa đăng ký hoặc OCR chưa duyệt.</p></div>');
    }
    const assertion = meta.kb_telemetry?.assertion_evidence;
    if (assertion && meta.kb_enabled) {
      const count = assertion.counts || {};
      const state = {
        ALL_DIRECT_SOURCE_IDS_VERIFIED:"Các SourceBlock đã đối chiếu định danh với Dataset",
        MIXED_OR_DERIVED_EVIDENCE:"Có dòng tổng hợp hoặc chưa có SourceBlock trực tiếp",
        SOURCE_IDENTITY_ISSUES:"Có vấn đề định danh nguồn cần kiểm tra",
        NO_ROWS_NO_ABSENCE_PROOF:"Không có dòng KB; không chứng minh sách không chứa nội dung"
      };
      sections.push('<div><h4>Kiểm tra định danh chứng cứ KB</h4><p>' +
        safe(state[assertion.status] || assertion.status) +
        ' · SourceBlock khớp: ' + safe(count.SOURCE_BLOCK_ID_VERIFIED || 0) +
        '/' + safe(assertion.rows_checked || 0) +
        ' · Dòng tổng hợp: ' + safe(count.DERIVED_OR_UNANCHORED || 0) +
        ' · Vấn đề nguồn: ' + safe(count.INVALID_SOURCE_IDENTITY || 0) +
        '</p><p>Khớp SourceBlock không đồng nghĩa với OCR/IPA/nghĩa đã được giáo viên duyệt.</p></div>');
    }
    const entries = Object.entries(entities);
    if (entries.length) {
      sections.push('<div><h4>Thông tin NLP nhận diện</h4><ul>' + entries.map(([key, value]) =>
        '<li>' + safe(key) + ': ' + safe(Array.isArray(value) ? value.join(", ") : value) +
        '</li>').join("") + '</ul></div>');
    }
    if (graphList.length) {
      sections.push('<div><h4>Named graph đã truy vấn (' + graphList.length + ')</h4>' +
        graphList.map(graph => '<span class="ai-trace-graph">' + safe(graph) + '</span>').join("") + '</div>');
    }
    const kb = meta.kb_telemetry || {};
    const coverage = kb.source_coverage || {};
    const queries = Array.isArray(kb.source_queries) ? kb.source_queries
      .filter(item => item && typeof item.sparql === "string" && item.sparql) : [];
    if (meta.kb_enabled && kb.called) {
      const meanings = {
        pdf_image_checked:"Đã đối chiếu ảnh PDF",unverified:"Chưa kiểm chứng nội dung"
      };
      const state = coverage.status === "verified_requested_facets"
        ? "Đủ chứng cứ cho các ý đã hỏi"
        : coverage.status === "partial_source_evidence"
          ? "Đã truy vấn KB, còn thiếu một số ý"
          : (kb.status === "answered" ? "KB đã trả lời" : "KB cần kiểm tra");
      const detail = coverage.wordlist_source_found === undefined ? ""
        : " · Wordlist: " + (coverage.wordlist_source_found ? "có SourceBlock" : "chưa tìm thấy")
        + " · Nghĩa: " + (meanings[coverage.meaning] || safe(coverage.meaning))
        + " · IPA: " + (meanings[coverage.ipa] || safe(coverage.ipa))
        + " · Câu ví dụ: " + safe(coverage.examples_found ?? 0) +
          "/" + safe(coverage.examples_requested ?? 0);
      sections.push('<div><h4>Xác minh KB / Fuseki</h4><p>' +
        safe(state) + ' · ' + (queries.length || (query ? 1 : 0)) +
        ' truy vấn SPARQL có bản ghi' + detail + '</p></div>');
    }
    if (queries.length) {
      sections.push('<div><h4>SPARQL KB đã thực thi (' + queries.length + ' ý)</h4>' +
        queries.map((item, i) => '<div><p><strong>' +
          safe(item.facet === "wordlist" ? "Tra Wordlist / nghĩa / IPA"
            : item.facet === "usage_examples" ? "Tìm câu ví dụ theo lớp"
            : item.facet) + '</strong> · ' +
          safe(item.result_rows ?? 0) + ' dòng · ' +
          safe(item.status || "") +
          '<button class="ai-trace-copy" type="button" data-copy-facet="' + i +
          '">Copy SPARQL</button></p><pre><code>' +
          safe(item.sparql) + '</code></pre></div>').join("") + '</div>');
    } else if (query) {
      sections.push('<div><div style="display:flex;justify-content:space-between;align-items:center">' +
        '<h4>SPARQL thực thi</h4><button class="ai-trace-copy" type="button" data-copy-query>Copy SPARQL</button></div>' +
        '<pre><code>' + safe(query) + '</code></pre></div>');
    } else {
      sections.push('<div><h4>SPARQL</h4><p>' +
        (meta.source_mode === "rag_only"
          ? "Chỉ RAG: đọc Dataset KB, không gọi Fuseki."
          : "Lượt này không có SPARQL được ghi nhận.") + '</p></div>');
    }
    if (evidenceRows.length) {
      // A wide 50-row HTML table becomes a giant blank grid when exported
      // as text by some accessibility/Markdown clients. Source excerpts
      // are content, not tabular measurements: render compact readable
      // evidence entries with explicit page and authenticated SourceBlock.
      const preview = facts.map(item => {
        const raw = item && typeof item.raw === "object" && item.raw ? item.raw : {};
        const excerpt = String(item?.object || raw.excerpt || raw.label || raw.text || "");
        const block = String(raw.block || raw.source_block_id ||
          (Array.isArray(raw.source_block_ids) ? raw.source_block_ids[0] : "") || "");
        const page = raw.pdf_page ?? raw.page;
        const grade = raw.grade;
        const unit = raw.unit_number;
        return {excerpt, block, page, grade, unit};
      }).filter(item => item.excerpt.trim() && item.block);
      const shown = preview.slice(0, 16);
      sections.push('<div class="ai-trace-evidence"><h4>Trích đoạn PDF (' +
        evidenceRows.length + ')</h4>' +
        (shown.length ? '<ol class="ai-evidence-list">' +
          shown.map(item => '<li><div class="ai-evidence-origin">' +
            (item.grade != null ? 'Lớp ' + safe(item.grade) + ' · ' : '') +
            (item.unit != null ? 'Unit ' + safe(item.unit) + ' · ' : '') +
            (item.page != null ? 'PDF trang ' + safe(item.page) : 'Trang nguồn') +
            '</div><p>' + safe(item.excerpt.slice(0, 360)) + '</p>' +
            '<code>' + safe(item.block) + '</code></li>').join("") +
          '</ol>' +
          (preview.length > shown.length ?
            '<p class="ai-evidence-more">Đang hiển thị ' + shown.length +
            ' trong ' + preview.length + ' đoạn; các dẫn chứng còn lại được giữ trong API.</p>' : '')
          : '<p>Chưa có trích đoạn gắn SourceBlock để hiển thị.</p>') +
        '</div>');
    }
    if (meta.error) {
      sections.push('<div role="alert"><h4>Thông tin lỗi</h4><p>' + safe(meta.error) + '</p></div>');
    }
    // Visitors see the actual book passages first. Debugging stays one click
    // deeper for teachers without removing any KB/RDF provenance.
    const excerpts = sections.filter(part => part.includes('class="ai-trace-evidence"'));
    const technical = sections.filter(part => !part.includes('class="ai-trace-evidence"'));
    return '<details class="ai-trace"><summary>📚 Xem nguồn bài học' +
      (evidenceRows.length ? ' · ' + evidenceRows.length + ' trích đoạn' : '') +
      '</summary><div class="ai-trace-body">' +
      (excerpts.length ? excerpts.join("") : '<p>Chưa có đoạn trích riêng để hiển thị.</p>') +
      '<details class="ai-technical-details"><summary>Thông tin kỹ thuật dành cho giáo viên</summary>' +
      '<div>' + technical.join("") + '</div></details></div></details>';
  }

  function unitChoicesMarkup(meta) {
    // Selection controls are generated only from verified Fuseki Unit rows.
    // Never parse source options from arbitrary assistant prose.
    if (meta?.intent !== "CLARIFICATION_NEEDED" || !Array.isArray(meta.evidence))
      return "";
    const sources = meta.evidence
      .map(item => item?.raw)
      .filter(row => row && row.kind === "verified_source_unit_title"
        && row.source_type === "source_pdf_unit_header"
        && /^urn:alphamini:kb-v3:source:[0-9a-f]{64}$/.test(String(row.graph || ""))
        && Number.isInteger(Number(row.grade))
        && Number.isInteger(Number(row.unit_number)));
    if (sources.length < 2 || sources.length > 24) return "";
    const choices = sources.map((row, index) =>
      '<button type="button" class="ai-unit-choice" data-unit-choice="' + (index + 1) + '">' +
        safe((index + 1) + ". Lớp " + row.grade + " · Tập " + row.volume +
             " · Unit " + row.unit_number) +
      '</button>'
    ).join("");
    return '<div class="ai-unit-choices" role="group" aria-label="Chọn sách và Unit">' +
      choices + '<button type="button" class="ai-unit-choice" data-unit-choice="tất cả">' +
      'Xem tất cả ' + sources.length + ' kết quả</button></div>';
  }
  function safeAnswer(value) {
    // QA Markdown must be escaped and rendered as structured content. Never
    // interpolate arbitrary RAG/KB text as raw HTML.
    const renderer = window.AlphaMiniQAMarkdown;
    return renderer && typeof renderer.render === "function"
      ? renderer.render(value)
      : safe(value).replace(/\n/g, "<br>");
  }
  // Presentation only. Never infer meanings, merge distinct senses, or drop
  // qualifiers. Unrecognized response formats retain the safe Markdown view.
  function glossaryMarkup(content){
    const lines=String(content||"").split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    const title=/^Từ “([^”]+)” — nghĩa và cách đọc theo bảng từ vựng Global Success\.$/.exec(lines.shift()||"");
    if(!title||!lines.length)return null;
    const groups=[];let current=null;
    for(const line of lines){
      const src=/^• (Lớp \d+, tập \d+, trang PDF \d+(?: \([^)]*\))?):$/.exec(line);
      if(src){current={source:src[1],fields:[]};groups.push(current);continue;}
      const field=/^(Nghĩa tiếng Việt|Phiên âm IPA|Phiên âm OCR \(chưa đối chiếu PDF\)|Phiên âm|Chú thích cấu trúc):\s*(.+)$/.exec(line);
      if(!current||!field)return null;
      current.fields.push([field[1],field[2]]);
    }
    if(groups.some(g=>!g.fields.length||g.fields[0][0]!=="Nghĩa tiếng Việt"))return null;
    const merged=new Map();
    for(const g of groups){
      const key=JSON.stringify(g.fields);
      if(!merged.has(key))merged.set(key,{fields:g.fields,sources:[]});
      merged.get(key).sources.push(g.source);
    }
    const entries=[...merged.values()];
    const ordered=g=>[...g.fields].sort((a,b)=>{
      const rank=field=>field.startsWith("Phiên âm")?0:field==="Nghĩa tiếng Việt"?1:2;
      return rank(a[0])-rank(b[0]);
    });
    const html='<div class="ai-lexical"><h2 class="ai-lexical-word">'+safe(title[1])+'</h2>'+
      entries.map((g,i)=>'<section class="ai-lexical-entry">'+
        (entries.length>1?'<div class="ai-lexical-sense">Mục '+(i+1)+'</div>':'')+
        ordered(g).map(([label,value])=>'<p class="ai-lexical-line"><strong>'+safe(label)+':</strong> '+safe(value)+'</p>').join("")+
        '</section>').join("")+'</div>';
    const sources='<div class="ai-lexical-sources"><span>Nguồn sách · Global Success</span>'+
      entries.map((g,i)=>(entries.length>1?'<div class="ai-lexical-sense">Mục '+(i+1)+'</div>':'')+
        '<ul>'+g.sources.map(src=>'<li>'+safe(src)+'</li>').join("")+'</ul>').join("")+'</div>';
    return {html,sources};
  }
  function answerPresentation(content,meta){
    let text=String(content||"");
    const scope=/^\*\*Phạm vi tra cứu:\*\*\s*([^\r\n]+)\r?\n(?:\r?\n)?/.exec(text);
    if(scope)text=text.slice(scope[0].length);
    const lexical=!meta?.error?glossaryMarkup(text):null;
    return {scope:scope?'<div class="ai-answer-scope"><span>Phạm vi tra cứu</span><strong>'+safe(scope[1])+'</strong></div>':"",
      html:lexical?lexical.html:safeAnswer(text),sources:lexical?.sources||"",lexical:!!lexical};
  }
  let factcardQueue=Promise.resolve();
  function attachFactcard(item,meta,sid,cacheOnly=false){
    // Only a dedicated single-headword answer may receive an illustration.
    const lines=String(item._answerText||"").split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    if(lines[0]?.startsWith("**Phạm vi tra cứu:**"))lines.shift();
    if(!/^Từ “[^”]+” — nghĩa và cách đọc theo bảng từ vựng Global Success\.$/.test(lines[0]||""))return;
    if(lines.some(line=>/^\*\*(?:Unit |Từ vựng|Mẫu câu)/.test(line)))return;
    if(!meta?.message_id||meta.error||!Array.isArray(meta.evidence)||!meta.evidence.length)return;
    const layout=item.querySelector(".ai-answer-layout");
    if(!layout||item._factcardRequested)return;
    item._factcardRequested=true;
    async function request(){
      if(!item.isConnected)return;
      try{
        const r=await fetch("/api/factcard",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({session_id:sid,message_id:meta.message_id,cache_only:cacheOnly})});
        if(!r.ok)return;
        const d=await r.json();
        if(!item.isConnected||d.status!=="ready"||!/^\/api\/factcard\/image\/[a-f0-9]{64}$/.test(d.image_url))return;
        // Do not insert any UI until the image itself has loaded.
        const slot=document.createElement("div");slot.className="ai-factcard";
        const figure=document.createElement("figure"),img=document.createElement("img"),caption=document.createElement("figcaption");
        img.alt="Hình minh họa bằng biểu tượng được AI lựa chọn";
        caption.textContent="Minh họa AI · Không phải hình gốc trong sách";
        img.addEventListener("load",()=>{
          if(item.isConnected){figure.append(img,caption);slot.append(figure);layout.append(slot);}
        },{once:true});
        img.addEventListener("error",()=>slot.remove(),{once:true});
        img.src=d.image_url;
      }catch(_){/* Optional illustration: leave the text answer unchanged. */}
    }
    if(cacheOnly)request();
    else factcardQueue=factcardQueue.catch(()=>{}).then(request);
  }
  const chatFeedback = window.AlphaMiniChatTurn;
  const chatStatus = (text, state) => chatFeedback.status(document.getElementById("amTurnStatus"), text, state);
  function appendGradeChoices(item, meta, sid) {
    if (meta?.route !== "learning_grade_conflict" || libraryScope) return;
    const grade = meta.grade_scope;
    const unit = meta.unit_scope ?? null;
    const epoch = sessionEpoch;
    const sameScope = () => sid === sessionId && epoch === sessionEpoch && !libraryScope &&
      Number(gradeScope) === grade && unitFor(sid, grade) === unit;
    if (!sameScope()) return;
    chatFeedback.scopeChoices(item.querySelector(".msg-body")?.parentElement || item,
      {current_grade:grade,requested_grade:meta.coverage?.requested_grade}, {
      isActive: () => sameScope() && !pending,
      choose: question => submitQuestion(question),
      keep: current => { chatStatus("Vẫn học lớp " + current + ".", "success"); input.focus(); },
    });
  }
  function makeMessage(role, content, createdAt, meta, { loading = false, animate = true } = {}) {
    const item = document.createElement("article");
    item._answerText=String(content||"");
    item.className = "msg msg-" + (role === "user" ? "user" : "assistant") +
      (loading ? " ai-chat-pending" : "") + (animate ? " ai-chat-enter" : "");
    const isUser = role === "user";
    const badgeData = [];
    const isScopeNotice = ["learning_grade_conflict","learning_scope_prompt","learning_scope_selected"].includes(meta?.route);
    // A toggle being ON does NOT mean Qwen3 was actually called; this
    // annotation distinguishes KB-only, KB-first and actual model requests.
    if (!isScopeNotice && !isUser && !loading && meta?.source_mode && meta.source_mode !== "legacy") {
      const titles = {kb_rag:"KB + RAG",kb_only:"Chỉ KB",rag_only:"Chỉ RAG",off:"Chưa chọn nguồn"};
      badgeData.push('<span class="badge muted">' + safe(titles[meta.source_mode] || meta.source_mode) + '</span>');
      // Old native responses predate the in-answer heading. Show their
      // saved scope without relabelling them when the selector changes.
      if (!String(content || "").startsWith("**Phạm vi tra cứu:**"))
        badgeData.push('<span class="badge muted">' + safe(meta.grade_scope ? "Lớp " + meta.grade_scope : "Tất cả các lớp") + '</span>');
      if (meta.ollama_telemetry?.role === 'sentence_practice' && meta.ollama_telemetry?.generated_count > 0)
        badgeData.push('<span class="badge muted">Luyện tập · ' + safe(meta.ollama_telemetry.generated_count) + ' câu mới</span>');
      else if (meta.ollama_telemetry?.used)
        badgeData.push('<span class="badge muted">Ollama · diễn đạt</span>');
    } else if (!isScopeNotice && !isUser && !loading && typeof meta?.qwen3_enabled === "boolean") {
      const telemetry = meta.router_telemetry || {};
      const qwenTiming = telemetry.model_called === true ?
        " · " + String(telemetry.model_ms ?? 0) + " ms" : "";
      const qwenOutcome = telemetry.model_applied === true ?
        "JSON hợp lệ → KB" :
        telemetry.model_valid === true ? "JSON hợp lệ · đối chiếu KB" :
        meta.qwen3_called ? "JSON lỗi · KB dự phòng" : "KB dự phòng";
      const label = meta.analysis_mode === "qwen_always"
        ? (meta.qwen3_called ? "LLM kiểm thử · " + qwenOutcome + qwenTiming
             : "LLM chưa gọi · KB dự phòng")
        : meta.analysis_mode === "hybrid_auto"
          ? (meta.qwen3_called ? "Hybrid · " + qwenOutcome + qwenTiming
              : "Hybrid · NLP/KB xử lý nhanh")
          : meta.qwen3_enabled === false
        ? "KB thuần · LLM tắt"
        : meta.qwen3_called === true ? "LLM · " + qwenOutcome + qwenTiming
          : "KB xử lý · LLM không cần gọi";
      badgeData.push('<span class="badge muted ai-qwen-turn-badge">' +
        safe(label) + '</span>');
    }
    if (meta && meta.error) {
      badgeData.push('<span class="badge err">Cần kiểm tra</span>');
    } else if (meta && Number(meta.row_count) > 0) {
      badgeData.push('<span class="badge muted">' + safe(meta.row_count) + ' kết quả</span>');
    } else if (meta && meta.source_mode === "rag_only" &&
               Number(meta.rag_telemetry?.hits) > 0) {
      badgeData.push('<span class="badge muted">' + safe(meta.rag_telemetry.hits) + ' nguồn</span>');
    }
    const presentation=!isUser&&!loading?answerPresentation(content,meta):null;
    if(presentation)item.classList.add("ai-answer-ready");
    const body = loading
      ? '<span>AlphaMini đang xử lý câu hỏi</span><span class="ai-typing" aria-hidden="true"><i></i><i></i><i></i></span>'
      : (isUser ? safe(content) : presentation.html);
    item.innerHTML =
      '<span class="msg-avatar" aria-hidden="true">' + (isUser ? 'B' : '<img src="/static/alphamini-robot-64.png" width="32" height="32" alt="">') + '</span>' +
      '<div class="msg-content">' +
      '<div class="msg-head"><strong>' + (isUser ? "Bạn" : "AlphaMini") +
      '</strong><time>' + safe(hhmm(createdAt)) + '</time></div>' +
      (presentation?'<div class="ai-answer-panel">'+'<div class="ai-answer-layout'+(presentation.lexical?' is-lexical':'')+'">':"")+
      '<div class="msg-body">' + body + '</div>' +
      (presentation?'</div>'+unitChoicesMarkup(meta)+presentation.sources+presentation.scope+'<div class="ai-answer-footer">':"")+
       (!isUser && !loading ? '<div class="msg-tools">' +
         '<button type="button" class="ai-copy" data-copy-answer><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>Sao chép</button></div>' : '') +
      (!isUser && badgeData.length ? '<div class="msg-meta">' + badgeData.join("") + '</div>' : '') +
      (presentation?'</div>'+traceMarkup(meta)+'</div>':"") +
      '</div>';
    if (!isUser && !loading) {
      // Source-backed corrected questions: plain textContent, never raw HTML.
      const suggested = meta?.coverage?.question_suggestions;
      if (meta?.intent === "CLARIFICATION_NEEDED" && Array.isArray(suggested)) {
        const wrap = document.createElement("div");
        wrap.className = "ai-unit-choices";
        wrap.setAttribute("role", "group");
        wrap.setAttribute("aria-label", "Chọn câu hỏi đã sửa");
        for (const option of suggested.slice(0, 3)) {
          if (!option || typeof option.question !== "string" ||
              option.question.length > 1800 || typeof option.label !== "string") continue;
          const button = document.createElement("button");
          button.type = "button";
          button.className = "ai-unit-choice";
          button.textContent = option.label + " · Hỏi lại";
          button.addEventListener("click", () => {
            if (pending || !button.isConnected) return;
            input.value = option.question;
            resizeInput();
            submitQuestion();
          });
          wrap.appendChild(button);
        }
        if (wrap.childElementCount) item.querySelector(".msg-body")?.after(wrap);
      }
      item.querySelectorAll("[data-unit-choice]").forEach(button => {
        button.addEventListener("click", () => {
          if (pending || !button.isConnected) return;
          input.value = button.dataset.unitChoice || "";
          resizeInput();
          submitQuestion();
        });
      });
      const copy = item.querySelector("[data-copy-answer]");
      if (copy) copy.addEventListener("click", () => copyText(content, copy));
      const queryButton = item.querySelector("[data-copy-query]");
      if (queryButton) queryButton.addEventListener("click", () => copyText(meta.sparql_query, queryButton));
      item.querySelectorAll("[data-copy-facet]").forEach(button => {
        button.addEventListener("click", () => {
          const index = Number(button.dataset.copyFacet);
          const queries = (meta.kb_telemetry?.source_queries || []).filter(
            item => item && typeof item.sparql === "string" && item.sparql
          );
          if (Number.isInteger(index) && queries[index]?.sparql)
            copyText(queries[index].sparql, button);
        });
      });
    }
    hideWelcome();
    thread.appendChild(item);
    toBottom();
    return item;
  }
  async function copyText(value, button) {
    const original = button.textContent;
    try {
      await navigator.clipboard.writeText(String(value ?? ""));
      button.textContent = "Đã sao chép";
    } catch (_) { button.textContent = "Không thể sao chép"; }
    window.setTimeout(() => { if (button.isConnected) button.textContent = original; }, 1400);
  }

  async function loadHistory() {
    const sid = sessionId;
    showUnit(libraryScope ? null : unitFor(sid, gradeScope));
    const epoch = sessionEpoch;
    try {
      const response = await fetch("/api/chat/history?session_id=" + encodeURIComponent(sid), { cache: "no-store" });
      if (!response.ok) throw new Error("Không tải được lịch sử");
      const result = await response.json();
      if (sessionEpoch !== epoch || sid !== sessionId || pending) return;
      thread.querySelectorAll(".msg").forEach(el => el.remove());
      const messages = Array.isArray(result.messages) ? result.messages : [];
      if (!messages.length) { showWelcome(); return; }
      for (const message of messages) {
        const meta=message.meta && typeof message.meta==="object"?{...message.meta,message_id:message.id}:{};
        const item=makeMessage(message.role,message.content,message.created_at,meta,{animate:false});
        if (message.role === "assistant" && message === messages.at(-1)) appendGradeChoices(item, meta, sid);
        if(message.role==="assistant" && messages.indexOf(message)>=messages.length-20)attachFactcard(item,meta,sid,true);
      }
    } catch (error) {
      console.warn("Chat history:", error);
      // Unavailable SQLite history must not break new questions.
    }
  }

  async function newSession() {
    if (pending) return;
    const previousSession = sessionId;
    sessionBusy(true);
    try {
      const response = await fetch("/api/chat/session/reset", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ old_session_id: previousSession })
      });
      if (!response.ok) throw new Error("Không xóa được cuộc trò chuyện cũ (HTTP " + response.status + ").");
      const result = await response.json();
      if (!result.reset || !/^[a-zA-Z0-9-]{12,70}$/.test(result.session_id) || result.session_id === previousSession)
        throw new Error("Máy chủ không xác nhận phiên trò chuyện mới.");
      sessionEpoch += 1; // invalidate any pending history/source DOM updates
      chatStatus("", "");
      sessionId = result.session_id;
      runtimeUnit = null;
      showUnit(null);
      try {
        localStorage.removeItem(unitKey(previousSession));
        localStorage.setItem(storageKey(), sessionId);
        if (!libraryScope && currentDataset === "AlphaminiEnglishAi" && !currentGraph)
          localStorage.removeItem(STORAGE_KEY);
      } catch (_) {}
      thread.querySelectorAll(".msg").forEach(item => item.remove());
      showWelcome();
      input.value = "";
      resizeInput();
      // The new session is already committed. Metrics are not part of reset.
      input.focus();
    } catch (error) {
      // Preserve the old conversation and local session if deletion failed.
      window.alert("Chưa thể tạo Chat mới: " + error.message);
    } finally {
      sessionBusy(false);
    }
  }

  async function submitQuestion(selectedAction = null) {
    if (pending) return;
    const question = selectedAction ?? input.value; // Preserve exactly what the learner typed.
    // Whitespace-only messages are rejected, but never rewrite the visible text.
    if (!question.trim()) return;
    const epoch = sessionEpoch;
    const sid = sessionId;
    const analysisForTurn = analysisModeForTurn();
    const qwenEnabledForTurn = useQwen3();
    const libraryForTurn = libraryScope;
    const gradeForTurn = libraryForTurn ? null : gradeScope ? Number(gradeScope) : null;
    const unitForTurn = unitFor(sid, gradeForTurn);
    const scopeHeading = "**Phạm vi tra cứu:** " + (libraryForTurn ? librarySelect.selectedOptions[0].textContent : gradeForTurn ? "Lớp " + gradeForTurn + (unitForTurn ? ", Unit " + unitForTurn : "") : "Tất cả các lớp (1–12)") + "\n\n";
    if (selectedAction === null) input.value = "";
    resizeInput();
    thread.querySelectorAll(".am-grade-choice").forEach(group => group.remove());
    // A new question invalidates all earlier clarification controls.
    thread.querySelectorAll("[data-unit-choice]").forEach(button => {
      button.disabled = true;
    });
    makeMessage("user", question, now(), {});
    sessionBusy(true);
    const waiting = makeMessage("assistant", "", now(), {}, { loading: true });
    const feedback = chatFeedback.start(document.getElementById("amTurnStatus"));
    try {
      const response = await fetch("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question, session_id: sid, dataset: currentDataset,
          grade_scope: gradeForTurn, unit_scope: unitForTurn, library_source: libraryForTurn || null,
          graph: libraryForTurn ? null : currentGraph || null, use_qwen3: qwenEnabledForTurn,
          analysis_mode: analysisForTurn,
          kb_enabled: kbToggle?.checked === true,
          rag_enabled: ragToggle?.checked === true,
          ollama_enabled: !libraryForTurn && ollamaToggle?.checked === true
        }),
      });
      const data = await response.json();
      await feedback.ready();
      if (epoch !== sessionEpoch) return;
      waiting.remove();
      if (!response.ok) {
        if (!input.value) { input.value = question; resizeInput(); }
        chatStatus("Không xử lý được câu hỏi. Tin nhắn vẫn còn để gửi lại.", "error");
        makeMessage("assistant", scopeHeading + "Không thể xử lý câu hỏi: " +
          (typeof data.detail === "string" ? data.detail : response.statusText),
          now(), { intent: "error", error: data.detail || response.statusText });
        refreshSourceStatus();
        return;
      }
      applyConversationalScope(data, sid);
      const meta = {
        message_id: data.message_id,
        intent: data.intent, qa_backend: data.qa_backend, route: data.route,
        dataset: data.dataset, graph: data.graph, grade_scope: data.grade_scope, unit_scope: data.unit_scope,
        duration_ms: data.duration_ms,
        row_count: Array.isArray(data.rows) ? data.rows.length : 0,
        entities: data.entities, evidence: data.evidence,
        graphs: data.graphs, sparql_query: data.sparql_query, error: data.error,
        qwen3_enabled: data.qwen3_enabled,
        qwen3_called: data.qwen3_called, qwen3_used: data.qwen3_used,
        analysis_mode: data.analysis_mode, router_telemetry: data.router_telemetry,
        rag_telemetry: data.rag_telemetry,
        kb_telemetry: data.kb_telemetry, coverage: data.coverage,
        source_mode: data.source_mode, kb_enabled: data.kb_enabled,
        rag_enabled: data.rag_enabled,
        ollama_enabled: data.ollama_enabled,
        ollama_telemetry: data.ollama_telemetry
      };
      const item=makeMessage("assistant", data.answer_text || "Chưa có câu trả lời.", now(), meta);
      appendGradeChoices(item, meta, sid);
      attachFactcard(item,meta,sid);
      if (data.route === "learning_grade_conflict") chatStatus("Chưa đổi lớp · Hãy chọn cách tiếp tục.", "choice");
      else if (data.route === "learning_scope_selected") chatStatus(data.coverage?.all_grades ? "Đã chuyển sang tất cả các lớp (1–12)." : "Đã chọn lớp " + data.grade_scope + (data.unit_scope ? ", Unit " + data.unit_scope : "") + ".", "success");
      else if (data.intent === "CLARIFICATION_NEEDED") chatStatus("AlphaMini cần bạn làm rõ câu hỏi.", "choice");
      else if (data.error) chatStatus("Chưa có đáp án phù hợp. Xem giải thích trong chat.", "choice");
      else chatStatus("Đã trả lời.", "success");
      // Choices and the status line can resize the thread after makeMessage.
      toBottom();
      // Query errors do not prove Fuseki is down; check the actual QA Dataset.
      refreshSourceStatus();
    } catch (error) {
      if (epoch !== sessionEpoch) return;
      waiting.remove();
      if (!input.value) { input.value = question; resizeInput(); }
      chatStatus("Không nhận được phản hồi. Tin nhắn vẫn còn để gửi lại.", "error");
      makeMessage("assistant", scopeHeading + "Không thể kết nối máy chủ QA. " + error.message, now(),
        { intent: "error", error: error.message });
      refreshSourceStatus();
    } finally {
      feedback.close();
      if (epoch === sessionEpoch) {
        sessionBusy(false);
        input.focus();
      }
    }
  }

  async function loadLibrarySources() {
    if (!librarySelect) return;
    try {
      const r = await fetch("/api/ontology/library", {cache:"no-store"});
      if (!r.ok) throw new Error("HTTP " + r.status);
      const sources = await r.json();
      const groups=new Map();
      for (const item of sources) {
        const name=item.domain_name||"Chưa phân loại";
        if(!groups.has(name)){
          const group=document.createElement("optgroup");
          group.label=name;groups.set(name,group);librarySelect.append(group);
        }
        for (const existing of Array.from(librarySelect.options)) {
          if (existing.value === item.source_sha256) existing.remove();
        }
        const option=document.createElement("option");
        option.value=item.source_sha256;
        option.textContent=item.filename;
        groups.get(name).append(option);
      }
      if (libraryScope) {
        if (!Array.from(librarySelect.options).some(o => o.value === libraryScope))
          librarySelect.add(new Option("Nguồn đã chọn (hiện chưa khả dụng)", libraryScope));
        librarySelect.value = libraryScope;
      }
      librarySelect.title = "Chọn sách mở rộng đã duyệt. Sách mới trả trích đoạn có nguồn, không dùng Ollama sinh đáp án.";
    } catch (_) {
      if (libraryScope && !Array.from(librarySelect.options).some(o => o.value === libraryScope)) {
        librarySelect.add(new Option("Nguồn đã chọn (hiện chưa khả dụng)", libraryScope));
        librarySelect.value = libraryScope;
      }
      librarySelect.title = "Chưa đọc được kho mở rộng; tải lại trang để thử lại.";
    }
  }
  librarySelect?.addEventListener("change", () => {
    if (pending) {librarySelect.value=libraryScope;return;}
    if (librarySelect.value === libraryScope) return;
    libraryScope=librarySelect.value;
    beginSourceSession();
    thread.querySelectorAll("[data-unit-choice]").forEach(button=>{button.disabled=true;});
    sessionBusy(false);
    input.placeholder=libraryScope ? "Tra cứu trích đoạn trong sách mở rộng…" :
      gradeScope ? "Hỏi kiến thức lớp "+gradeScope+"…" : "Nhập câu hỏi về kho tri thức đang chọn…";
  });
  if (librarySelect && libraryScope) {
    librarySelect.add(new Option("Nguồn đã chọn (đang tải)", libraryScope));
    librarySelect.value = libraryScope;
  }
  sessionBusy(false);
  loadLibrarySources();
  gradeSelect?.addEventListener("change", () => {
    if (pending) { gradeSelect.value = gradeScope; return; }
    gradeScope = gradeSelect.value;
    runtimeUnit = null;
    try {
      localStorage.setItem(GRADE_KEY, gradeScope);
      if (sessionId) localStorage.removeItem(unitKey(sessionId));
    } catch (_) {}
    showUnit(null);
    // A grade is a filter for the NEXT turn, not a new conversation.
    // The backend independently cuts referent history at scope boundaries.
    thread.querySelectorAll("[data-unit-choice]").forEach(button => {
      button.disabled = true;
    });
    input.placeholder = gradeScope ? "Hỏi kiến thức lớp " + gradeScope + "…" : "Nhập câu hỏi về kho tri thức đang chọn…";
  });
  if (libraryScope) input.placeholder = "Tra cứu trích đoạn trong sách mở rộng…";
  else if (gradeScope) input.placeholder = "Hỏi kiến thức lớp " + gradeScope + "…";
  form.addEventListener("submit", (event) => { event.preventDefault(); submitQuestion(); });
  input.addEventListener("input", resizeInput);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault(); submitQuestion();
    }
  });
  // The destructive endpoint is never called by the first click.
  // Native dialog provides focus trap, Escape cancellation and backdrop.
  if (newButton) newButton.addEventListener("click", () => {
    if (pending) return;
    if (confirmNewChatDialog && typeof confirmNewChatDialog.showModal === "function") {
      confirmNewChatDialog.showModal();
      cancelNewChatButton?.focus();
    } else if (window.confirm("Xóa toàn bộ tin nhắn và ngữ cảnh của cuộc trò chuyện hiện tại? Không thể hoàn tác.")) {
      newSession();
    }
  });
  if (cancelNewChatButton) cancelNewChatButton.addEventListener("click", () => {
    confirmNewChatDialog.close();
    newButton?.focus();
  });
  if (confirmNewChatButton) confirmNewChatButton.addEventListener("click", () => {
    if (pending) return;
    confirmNewChatDialog.close();
    newSession();
  });
  if (confirmNewChatDialog) confirmNewChatDialog.addEventListener("click", event => {
    if (event.target === confirmNewChatDialog) confirmNewChatDialog.close();
  });
  document.querySelectorAll(".ai-suggestion-list [data-prompt]").forEach(button => {
    button.addEventListener("click", () => {
      if (pending) return;
      input.value = button.dataset.prompt || "";
      resizeInput(); input.focus();
    });
  });
  if (datasetSelect) datasetSelect.addEventListener("change", () => {
    switchSource(datasetSelect.value, "");
  });
  if (graphSelect) graphSelect.addEventListener("change", () => {
    switchSource(currentDataset, graphSelect.value);
  });
  if (refreshButton) refreshButton.addEventListener("click", () => loadDatasets(true));
  function positionFusekiPanel() {
    if (!sourceMenu || !sourceMenu.open || !source) return;
    const panel = sourceMenu.querySelector(".ai-source-panel");
    if (!panel) return;
    const anchor = source.getBoundingClientRect();
    const width = Math.min(326, window.innerWidth - 24);
    const left = Math.max(12, Math.min(anchor.right - width, window.innerWidth - width - 12));
    const roomBelow = window.innerHeight - anchor.bottom - 12;
    const roomAbove = anchor.top - 12;
    const estimatedHeight = Math.min(panel.scrollHeight || 360, 510, window.innerHeight - 24);
    const openAbove = roomBelow < Math.min(estimatedHeight, 310) && roomAbove > roomBelow;
    const top = openAbove
      ? Math.max(12, anchor.top - Math.min(estimatedHeight, roomAbove) - 8)
      : Math.min(window.innerHeight - 12 - Math.min(estimatedHeight, window.innerHeight - 24), anchor.bottom + 8);
    sourceMenu.style.setProperty("--ai-source-left", `${left}px`);
    sourceMenu.style.setProperty("--ai-source-top", `${Math.max(12, top)}px`);
  }
  if (sourceMenu) {
    sourceMenu.addEventListener("toggle", positionFusekiPanel);
    window.addEventListener("resize", positionFusekiPanel);
    document.addEventListener("pointerdown", event => {
      if (sourceMenu.open && !sourceMenu.contains(event.target)) sourceMenu.open = false;
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && sourceMenu.open) {
        sourceMenu.open = false;
        source.focus();
      }
    });
  }
  // Poll the real localhost Ollama availability, using the same read-only
  // status endpoint as the NLP availability label. Nothing is auto-installed.
  let understandingRequestInFlight = false;
  async function refreshUnderstandingStatus() {
    if (understandingRequestInFlight) return;
    understandingRequestInFlight = true;
    try {
      const response = await fetch("/api/chat/understanding", {
        cache: "no-store", headers: { "Accept": "application/json" }
      });
      if (!response.ok) throw new Error("Status HTTP " + response.status);
      const state = await response.json();
        if (ollamaStatus && ollamaLabel) {
        const cloud = !!state.provider && state.provider !== "ollama";
        const running = cloud || state.ollama_running === true;
        const modelReady = state.model_connected === true;
        ollamaStatus.dataset.state = !running ? "offline" : modelReady ? "online" : "no-model";
        ollamaLabel.textContent = cloud ? (state.provider + " API") : "Ollama";
        ollamaStatus.title = cloud
          ? (modelReady ? "Cloud AI đã cấu hình · " : "Cloud AI thiếu khóa · ") + (state.model || "LLM")
          : !running ? "Không kết nối được Ollama local"
          : modelReady ? "Ollama đã kết nối · " + (state.model || "LLM") : "Ollama thiếu model";
      }
      if (understandingMode) {
        understandingMode.textContent = state.model_connected === true
          ? "KB chuẩn · RAG mở rộng · " + (state.provider || "AI") + " hỗ trợ"
          : "KB chuẩn · RAG mở rộng · AI tùy chọn";
        understandingMode.title = state.description || "";
      }
    } catch (error) {
        if (ollamaStatus && ollamaLabel) {
        ollamaStatus.dataset.state = "offline";
        ollamaLabel.textContent = "Ollama";
        ollamaStatus.title = "Không thể kiểm tra trạng thái Ollama qua Web API";
      }
      if (understandingMode) understandingMode.textContent = "KB chuẩn · RAG mở rộng · Ollama tùy chọn";
    } finally {
      understandingRequestInFlight = false;
    }
  }
  refreshUnderstandingStatus();
  sessionId = getSid();
  resizeInput();
  loadHistory();
  loadDatasets();
  // A recovered Fuseki :3030 should clear a stale warning without reloading Chat.
  window.setInterval(() => { if (!document.hidden) {
    refreshSourceStatus();
    refreshUnderstandingStatus();
  } }, 30000);
  window.addEventListener("focus", () => {
    refreshSourceStatus();
    refreshUnderstandingStatus();
  });
})();

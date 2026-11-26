// status.js — Fuseki + SQLite + Jobs overview
(function () {
  const $ = id => document.getElementById(id);

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;",
      "\"": "&quot;", "'": "&#39;"
    })[c]);
  }
  function fmtMs(ms) {
    if (ms == null) return "—";
    if (ms < 1000) return ms + " ms";
    return (ms / 1000).toFixed(2) + " s";
  }
  function statusBadge(s) {
    const cls = {
      "QUEUED": "muted", "RUNNING": "run",
      "SUCCESS": "ok", "CACHE_HIT": "info",
      "NEEDS_REVIEW": "warn", "FAILED": "err",
    }[s] || "muted";
    return `<span class="badge ${cls}">${escapeHtml(s)}</span>`;
  }

  async function loadFuseki() {
    try {
      const r = await fetch("/api/fuseki/status");
      const j = await r.json();
      $("fusekiEndpoint").textContent = j.endpoint;
      $("fusekiDataset").textContent  = j.dataset;
      const ping = $("fusekiPing");
      ping.className = "badge " + (j.ping ? "ok" : "err");
      ping.textContent = j.ping ? "ONLINE" : "OFFLINE";
      $("fusekiLatency").textContent = j.ping ? " (" + (j.latency_ms ?? "?") + " ms)" : "";
      const tbody = document.querySelector("#graphTable tbody");
      tbody.innerHTML = "";
      if (!j.graphs || !j.graphs.length) {
        tbody.innerHTML = `<tr><td colspan="2" class="muted">Không có graph.</td></tr>`;
      } else {
        for (const g of j.graphs) {
          const tr = document.createElement("tr");
          tr.innerHTML = `<td class="code">${escapeHtml(g.graph)}</td>
                          <td class="mono right">${g.triples.toLocaleString()}</td>`;
          tbody.appendChild(tr);
        }
      }
    } catch (err) {
      $("fusekiPing").className = "badge err";
      $("fusekiPing").textContent = "ERROR";
      console.error("loadFuseki", err);
    }
  }

  async function loadDb() {
    try {
      const r = await fetch("/api/status");
      const j = await r.json();
      $("dbPath").textContent = j.path;
      $("dbVersion").textContent = "v" + j.schema_version;
      $("dbVersion").className = "badge info";
      const tbody = document.querySelector("#dbTables tbody");
      tbody.innerHTML = "";
      const entries = Object.entries(j.tables || {});
      if (!entries.length) {
        tbody.innerHTML = `<tr><td colspan="2" class="muted">Chưa có dữ liệu.</td></tr>`;
      } else {
        for (const [tbl, n] of entries) {
          const tr = document.createElement("tr");
          tr.innerHTML = `<td>${escapeHtml(tbl)}</td><td class="mono right">${n.toLocaleString()}</td>`;
          tbody.appendChild(tr);
        }
      }
    } catch (err) {
      console.error("loadDb", err);
    }
  }

  async function loadJobs() {
    try {
      const r = await fetch("/api/jobs?limit=20");
      const arr = await r.json();
      const tbody = document.querySelector("#jobTable tbody");
      tbody.innerHTML = "";
      if (!arr.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="muted">Chưa có job.</td></tr>`;
        return;
      }
      for (const j of arr) {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono">${escapeHtml(j.id.slice(0, 8))}…</td>
          <td class="mono">${j.upload_id}</td>
          <td>${statusBadge(j.status)}</td>
          <td class="muted small">${escapeHtml(j.started_at || "—")}</td>
          <td class="mono">${fmtMs(j.duration_ms)}</td>`;
        tbody.appendChild(tr);
      }
    } catch (err) {
      console.error("loadJobs", err);
    }
  }

  function reload() { loadFuseki(); loadDb(); loadJobs(); }

  document.addEventListener("DOMContentLoaded", reload);
  // Also call immediately in case DOMContentLoaded already fired
  reload();

  const btn = document.getElementById("reloadJobs");
  if (btn) btn.addEventListener("click", reload);

  // Auto-refresh mỗi 5s nếu có job đang chạy
  setInterval(async () => {
    try {
      const r = await fetch("/api/jobs?limit=5");
      const arr = await r.json();
      const hasRunning = arr.some(j => j.status === "QUEUED" || j.status === "RUNNING");
      if (hasRunning) reload();
    } catch {}
  }, 5000);
})();

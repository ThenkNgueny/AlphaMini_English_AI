(function () {
  "use strict";
  const status = document.getElementById("homeFusekiStatus");
  if (!status) return;
  const latency = document.getElementById("homeFusekiLatency");
  const count = document.getElementById("homeDatasetCount");
  const uploads = document.getElementById("homeUploadCount");
  async function readJson(url) {
    const response = await fetch(url, { cache: "no-store", headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("HTTP " + response.status);
    return response.json();
  }
  readJson("/api/fuseki/ping").then(data => {
    status.textContent = data.ping ? "Đã kết nối" : "Mất kết nối";
    status.style.fontSize = "22px";
    status.style.color = data.ping ? "#179b75" : "#c34b4b";
    latency.textContent = data.ping ? "Phản hồi " + (data.latency_ms ?? "—") + " ms" : "Kiểm tra lại dịch vụ 3030";
  }).catch(() => {
    status.textContent = "Không kết nối";
    status.style.fontSize = "22px"; status.style.color = "#c34b4b";
  });
  readJson("/api/chat/datasets").then(data => {
    if (count) count.textContent = String((data.datasets || []).filter(item => item.connected !== false).length);
  }).catch(() => { if (count) count.textContent = "—"; });
  readJson("/api/uploads?limit=20").then(data => {
    if (uploads) uploads.textContent = Array.isArray(data) ? String(data.length) : "—";
  }).catch(() => { if (uploads) uploads.textContent = "—"; });
})();
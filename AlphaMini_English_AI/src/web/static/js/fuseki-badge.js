/* One lightweight read-only connection indicator across all AlphaMini pages. */
(function () {
  "use strict";
  const label = document.getElementById("fusekiStatus");
  if (!label) return;
  let busy = false;
  async function refresh() {
    if (busy || document.hidden) return;
    busy = true;
    label.dataset.state = "loading";
    try {
      const response = await fetch("/api/fuseki/ping", {
        cache: "no-store", headers: { Accept: "application/json" }
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const data = await response.json();
      if (data.ping) {
        label.textContent = "Đã kết nối · " + (data.latency_ms ?? "—") + " ms";
        label.dataset.state = "ok";
        label.title = "/AlphaminiEnglishAi · Chỉ đọc QA";
      } else {
        label.textContent = "Chưa kết nối Fuseki";
        label.dataset.state = "err";
        label.title = String(data.error || "Dịch vụ không phản hồi");
      }
    } catch (error) {
      label.textContent = "Không thể truy cập Fuseki";
      label.dataset.state = "err";
      label.title = String(error.message || error);
    } finally { busy = false; }
  }
  refresh();
  window.setInterval(refresh, 30000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });
})();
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
      const raw = await response.text();
      let data = null;
      try { data = raw ? JSON.parse(raw) : null; } catch (_) { data = null; }
      if (!response.ok) throw new Error((data && typeof data.detail === "string") ? data.detail : "HTTP " + response.status);
      if (!data || typeof data !== "object") throw new Error("Phản hồi không hợp lệ");
      if (data.ping) {
        label.textContent = "Kho sách đã kết nối";
        label.dataset.state = "ok";
        label.title = "Có thể tìm nội dung đang có trong kho sách";
      } else {
        label.textContent = "Kho sách tạm chưa sẵn sàng";
        label.dataset.state = "err";
        label.title = "Em vẫn có thể thử trò chuyện hoặc luyện nghe";
      }
    } catch (error) {
      label.textContent = "Chưa kết nối được kho sách";
      label.dataset.state = "err";
      label.title = "Em có thể thử lại sau";
    } finally { busy = false; }
  }
  refresh();
  window.setInterval(refresh, 30000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });
})();
/* AlphaMini V3: view-only operations monitor.
 * Reuses the existing /api/system/health request dispatched by index.html.
 * Never scans a LAN, connects robot, starts audio/camera, stores PIN or executes
 * a command. All untrusted labels are rendered via textContent.
 */
(() => {
  "use strict";
  const byId = (id) => document.getElementById(id);
  if (!byId("v3CommandCenter")) return;

  const names = {ready:"Sẵn sàng",standby:"Chờ sử dụng",degraded:"Cần kiểm tra"};
  const serviceOrder = ["bridge","worker","ble","asr","camera","listening"];
  const labels = {bridge:"Web Bridge",worker:"SDK Worker",ble:"Bluetooth",
    asr:"Whisper ASR",camera:"Camera",listening:"Listening Lab"};
  let verified = false;

  function node(tag, cls, value) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (value !== undefined) n.textContent = String(value);
    return n;
  }
  function pill(state, value) {
    const known = Object.hasOwn(names, state) ? state : "standby";
    return node("span", "v3-pill v3-pill-" + known, value || names[known]);
  }
  function count(value) {
    const n = Number(value);
    return Number.isSafeInteger(n) && n >= 0 ? String(n) : "—";
  }
  function set(id, value) {
    const target = byId(id);
    if (target) target.textContent = String(value ?? "—");
  }
  function renderFleet(data) {
    const place = byId("v3FleetLive");
    const items = Array.isArray(data.robots) ? data.robots.slice(0, 8) : [];
    const summary = data.summary || {};
    set("v3FleetSummary", count(summary.connected_robots) + " kết nối");
    place.replaceChildren();
    if (!items.length) {
      const box = node("div", "v3-empty-state");
      const visual = node("span", "v3-empty-icon", "◎");
      visual.setAttribute("aria-hidden", "true");
      const heading = node("strong", "", "Chưa có AlphaMini khả dụng");
      const description = node("p", "",
        "Chưa có robot được xác minh online hoặc kết nối SDK. Có thể quét LAN trong phần Quản lý kết nối.");
      const action = node("a", "v3-empty-action", "Quét & kết nối robot");
      action.href = "#fleetPanel";
      box.append(visual,heading,description,action);
      place.append(box);
      return;
    }
    items.forEach((robot) => {
      const row = node("div", "v3-robot-row");
      const icon = node("span", "v3-robot-avatar", "◈");
      icon.setAttribute("aria-hidden", "true");
      const core = node("div", "v3-robot-core");
      core.append(node("strong", "", String(robot.name || "AlphaMini").slice(0, 100)),
                  node("small", "", robot.connected ? "Đã xác minh kết nối SDK" : "Đã phát hiện, chưa kết nối SDK"));
      row.append(icon,core,pill(robot.connected ? "ready" : "standby",
                        robot.connected ? "Đã kết nối" : "Đã phát hiện"));
      place.append(row);
    });
    if (data.robots.length > items.length) {
      place.append(node("div", "v3-robot-overflow",
                        "Còn " + (data.robots.length - items.length) + " thiết bị; xem chi tiết tại Quản lý kết nối."));
    }
  }
  function renderServices(data) {
    const place = byId("v3ServiceList");
    const parts = new Map((Array.isArray(data.components) ? data.components : [])
      .map(item => [item.id,item]));
    place.replaceChildren();
    serviceOrder.forEach(id => {
      const item = parts.get(id);
      if (!item) return;
      const row = node("div", "v3-service-row");
      const dot = node("i", "v3-service-dot v3-service-" + (
        Object.hasOwn(names,item.state) ? item.state : "standby"));
      dot.setAttribute("aria-hidden", "true");
      const core = node("div", "v3-service-core");
      core.append(node("strong","",labels[id]),node("small","",String(item.detail || "Chưa có dữ liệu").slice(0,150)));
      row.append(dot,core,pill(item.state));
      place.append(row);
    });
  }
  function show(data) {
    if (!data || data.ok !== true || !data.summary) {
      fail();
      return;
    }
    verified = true;
    const summary = data.summary;
    set("v3Connected",count(summary.connected_robots));
    set("v3Detected",count(summary.detected_robots));
    set("v3Services",count(summary.ready));
    set("v3Issues",count(summary.degraded));
    set("v3ConnectedNote",summary.connected_robots ?
      "Kết nối SDK đã được Bridge ghi nhận" :
      "Chưa có robot kết nối SDK");
    set("v3IssuesNote",summary.degraded ?
      "Có thành phần phản hồi lỗi hoặc thiếu tài nguyên" :
      "Không ghi nhận lỗi từ lần kiểm tra");
    const total = Number(summary.degraded || 0);
    const label = total ? "Cần kiểm tra" : data.overall === "ready" ? "Sẵn sàng" : "Chờ robot";
    const state = total ? "degraded" : data.overall === "ready" ? "ready" : "standby";
    const badge = pill(state,label);
    badge.id = "v3SystemBadge";
    byId("v3SystemBadge").replaceWith(badge);
    const timestamp = new Date(data.timestamp);
    set("v3LastUpdate", Number.isFinite(timestamp.getTime()) ?
      "Cập nhật " + timestamp.toLocaleTimeString("vi-VN") : "Đã kiểm tra");
    set("v3StateNotice","Thông tin lấy từ dịch vụ đang chạy; không tự điều khiển robot");
    renderFleet(data);
    renderServices(data);
  }
  function fail() {
    set("v3LastUpdate",verified ? "Chưa thể xác minh lại trạng thái" : "Chưa thể đọc trạng thái hệ thống");
    set("v3StateNotice",verified ?
      "Hiển thị dữ liệu kiểm tra gần nhất; vui lòng thử lại." :
      "Đăng nhập PIN, kiểm tra Web Bridge và thử lại.");
    if (!verified) {
      ["v3Connected","v3Detected","v3Services","v3Issues"].forEach(id => set(id,"—"));
      set("v3FleetSummary","Chưa xác minh");
      const place = byId("v3ServiceList");
      place.replaceChildren(node("p","v3-service-pending",
        "Không thể xác minh dịch vụ. Vào System Health để xem nguyên nhân."));
    }
  }

  document.addEventListener("alphamini:health",event => show(event.detail));
  document.addEventListener("alphamini:health-error",fail);
  byId("v3Refresh").addEventListener("click",async () => {
    const button = byId("v3Refresh");
    if (button.disabled) return;
    button.disabled = true;
    const label = button.lastChild; // original text node, icon remains in place
    const originalText = label && label.nodeType === Node.TEXT_NODE ? label.textContent : null;
    if (originalText !== null) label.textContent = " Đang kiểm tra…";
    try {
      if (typeof window.refreshQuickHealth === "function") {
        await window.refreshQuickHealth();
      }
    } catch (_) {
      fail();
    } finally {
      if (originalText !== null) label.textContent = originalText;
      button.disabled = false;
    }
  });
})();

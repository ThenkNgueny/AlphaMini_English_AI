/* Three-mode theme: a polished light/dark slider + explicit browser-auto. */
(function () {
  "use strict";
  const KEY = "alphamini.ui.theme";
  const root = document.documentElement;
  const toggle = document.getElementById("themeToggle");
  const auto = document.getElementById("themeSystemBtn");
  const description = document.getElementById("themeModeDescription");
  const sidebarModes = typeof document.querySelectorAll === "function"
    ? Array.from(document.querySelectorAll("[data-theme-choice]")) : [];
  const valid = new Set(["system", "light", "dark"]);
  const mq = typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function savedPreference() {
    let value = "system";
    try { value = window.localStorage.getItem(KEY) || "system"; } catch (_) {}
    return valid.has(value) ? value : "system";
  }

  function apply(preference) {
    const mode = valid.has(preference) ? preference : "system";
    const isDark = mode === "dark" || (mode === "system" && Boolean(mq && mq.matches));
    root.dataset.themePreference = mode;
    root.dataset.theme = isDark ? "dark" : "light";
    root.style.colorScheme = isDark ? "dark" : "light";
    if (toggle) {
      toggle.setAttribute("aria-checked", String(isDark));
      toggle.setAttribute("aria-label", isDark ? "Tắt chế độ tối" : "Bật chế độ tối");
      toggle.title = isDark ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối";
    }
    if (auto) {
      auto.setAttribute("aria-pressed", String(mode === "system"));
      auto.title = mode === "system"
        ? "Đang theo trình duyệt · Nhấn để tiếp tục dùng tự động"
        : "Theo trình duyệt: tự đổi giao diện theo hệ thống";
    }
    if (description) {
      description.textContent = mode === "system"
        ? `Theo trình duyệt (${isDark ? "tối" : "sáng"})`
        : isDark ? "Chủ đề tối" : "Chủ đề sáng";
    }
    sidebarModes.forEach(item => {
      item.setAttribute("aria-pressed", String(item.dataset.themeChoice === mode));
    });
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = isDark ? "#111a2a" : "#f8faff";
  }

  function update(mode) {
    const chosen = valid.has(mode) ? mode : "system";
    try { window.localStorage.setItem(KEY, chosen); } catch (_) {}
    apply(chosen);
  }

  apply(savedPreference());
  // Turning the switch explicitly overrides automatic mode; the thumb and
  // accessible aria-checked always display the *effective* current theme.
  if (toggle) toggle.addEventListener("click", function () {
    update(root.dataset.theme === "dark" ? "light" : "dark");
  });
  if (auto) auto.addEventListener("click", function () { update("system"); });
  sidebarModes.forEach(item => item.addEventListener("click", function () {
    update(item.dataset.themeChoice);
  }));

  if (mq) {
    const onSystemChange = function () {
      if (savedPreference() === "system") apply("system");
    };
    if (typeof mq.addEventListener === "function") mq.addEventListener("change", onSystemChange);
    else if (typeof mq.addListener === "function") mq.addListener(onSystemChange);
  }
  window.addEventListener("storage", function (event) {
    if (event.key === KEY) apply(savedPreference());
  });
}());

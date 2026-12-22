/* AlphaMini navigation: desktop focus pages push content right instead of overlay.
   Keep sidebar open when switching functions within this browser tab. */
(function () {
  "use strict";
  const button = document.getElementById("navToggle");
  const aside = document.getElementById("workspaceSidebar");
  const backdrop = document.getElementById("navBackdrop");
  const closeButton = document.getElementById("navDrawerClose");
  if (!button || !aside || !backdrop) return;

  const STORAGE_KEY = "alphamini.workspace.sidebar_collapsed"; // dashboard legacy
  const OPEN_KEY = "alphamini.workspace.focus_sidebar_open";
  const isMobile = () => window.innerWidth <= 800;
  const isFocusPage = () => document.body.classList.contains("page-focus");
  const usesDrawer = () => isMobile() || isFocusPage();

  function savedOpen() {
    try { return window.sessionStorage.getItem(OPEN_KEY) === "1"; }
    catch (_) { return false; }
  }
  function rememberOpen(open) {
    try { window.sessionStorage.setItem(OPEN_KEY, open ? "1" : "0"); }
    catch (_) {}
  }

  function closeMenu() {
    document.body.classList.remove("nav-open");
    backdrop.hidden = true;
    if (isFocusPage() && !isMobile()) rememberOpen(false);
    if (usesDrawer()) {
      aside.inert = true;
      button.setAttribute("aria-expanded", "false");
      button.setAttribute("aria-label", "Mở menu điều hướng");
      button.title = "Mở menu điều hướng";
    }
  }

  function openMenu(options = {}) {
    const focusLink = options.focusLink !== false;
    const persist = options.persist !== false;
    aside.inert = false;
    document.body.classList.add("nav-open");
    // The desktop sidebar is a real grid column; only mobile needs a backdrop.
    backdrop.hidden = !isMobile();
    if (persist && isFocusPage() && !isMobile()) rememberOpen(true);
    button.setAttribute("aria-expanded", "true");
    button.setAttribute("aria-label", "Đóng menu điều hướng");
    button.title = "Đóng menu điều hướng";
    if (focusLink) {
      const first = aside.querySelector(".workbench-nav-item.active") ||
        aside.querySelector(".workbench-nav-item");
      if (first) first.focus();
    }
  }

  function syncLayout() {
    document.body.classList.remove("nav-open");
    backdrop.hidden = true;
    if (usesDrawer()) {
      aside.inert = true;
      button.setAttribute("aria-expanded", "false");
      button.setAttribute("aria-label", "Mở menu điều hướng");
      button.title = "Mở menu điều hướng";
      if (isFocusPage() && !isMobile() && savedOpen()) {
        // Do not change focus on navigation: continue on the selected page.
        openMenu({ focusLink: false, persist: false });
      }
      return;
    }
    // Overview retains its normal permanent sidebar on desktop.
    const collapsed = document.body.classList.contains("sidebar-collapsed");
    aside.inert = collapsed;
    button.setAttribute("aria-expanded", String(!collapsed));
    button.setAttribute("aria-label",
      collapsed ? "Hiện thanh điều hướng" : "Ẩn thanh điều hướng");
    button.title = collapsed ? "Hiện thanh điều hướng" : "Ẩn thanh điều hướng";
  }

  // Click-only accordion: hovering never opens, closes or animates a menu.
  // Keep exactly one group expanded; active-page navigation always wins.
  const navGroups = [...aside.querySelectorAll(".workbench-sidebar-accordion[data-nav-group]")];
  const GROUP_KEY = "alphamini.workspace.sidebar_group";
  function selectGroup(group) {
    navGroups.forEach(item => {
      if (item !== group && item.open) item.open = false;
    });
    if (group && !group.open) group.open = true;
    try {
      if (group) localStorage.setItem(GROUP_KEY, group.dataset.navGroup);
      else localStorage.removeItem(GROUP_KEY);
    } catch (_) {}
  }
  const activeGroup = aside.querySelector(".workbench-nav-item.active")?.closest(".workbench-sidebar-accordion");
  let preferred = activeGroup;
  if (!preferred) {
    try {
      const saved = localStorage.getItem(GROUP_KEY);
      preferred = navGroups.find(item => item.dataset.navGroup === saved);
    } catch (_) {}
  }
  selectGroup(preferred || navGroups[0] || null);
  navGroups.forEach(group => {
    const heading = group.querySelector(".workbench-nav-summary");
    if (!heading) return;
    heading.addEventListener("click", event => {
      event.preventDefault();
      selectGroup(group.open ? null : group);
    });
    group.querySelectorAll("a[href]").forEach(link => {
      link.addEventListener("click", () => selectGroup(group));
    });
  });
  // Do not restore an old dashboard collapse: Overview starts with two bars.
  document.body.classList.remove("sidebar-collapsed");
  syncLayout();

  button.addEventListener("click", () => {
    if (usesDrawer()) {
      if (document.body.classList.contains("nav-open")) closeMenu();
      else openMenu();
      return;
    }
    const collapsed = document.body.classList.toggle("sidebar-collapsed");
    try { localStorage.setItem(STORAGE_KEY, String(collapsed)); } catch (_) {}
    syncLayout();
  });

  if (closeButton) closeButton.addEventListener("click", () => {
    closeMenu();
    button.focus();
  });
  backdrop.addEventListener("click", () => { closeMenu(); button.focus(); });

  aside.querySelectorAll("a").forEach(link => link.addEventListener("click", () => {
    if (isMobile()) {
      // A mobile overlay should close when the user navigates.
      closeMenu();
    } else if (link.target !== "_blank") {
      // Internal page navigation must NOT retract the desktop sidebar.
      // sessionStorage survives reloads without affecting unrelated tabs.
      rememberOpen(true);
    }
  }));

  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && document.body.classList.contains("nav-open")) {
      closeMenu();
      button.focus();
    }
  });
  window.addEventListener("resize", syncLayout);
  const active = aside.querySelector(".workbench-nav-item.active");
  if (active) active.setAttribute("aria-current", "page");
})();

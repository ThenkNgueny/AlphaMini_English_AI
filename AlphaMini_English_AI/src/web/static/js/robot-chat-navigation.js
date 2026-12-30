/* Robot Chat only: put the ORIGINAL sidebar-toggle button in place of
 * the AlphaMini avatar when the global sidebar is collapsed (or on mobile).
 * Reparenting retains nav.js click handlers, keyboard access and aria state.
 * Do not clone or dispatch synthetic clicks, and leave other pages unchanged.
 */
(() => {
  "use strict";
  const toggle = document.getElementById("navToggle");
  const app = document.getElementById("app");
  const identity = document.querySelector(
    '.robot-chat-native .rb-chat-head .rb-chat-identity'
  );
  const avatar = identity?.querySelector(".rb-avatar");
  if (!toggle || !app || !identity || !avatar ||
      document.body.dataset.page !== "robot_chat") return;

  const originalParent = toggle.parentNode;
  const originalNextSibling = toggle.nextSibling;
  const isSmallScreen = () => window.innerWidth <= 800;

  function updateRobotChatNavigation() {
    // Login UI lives outside #app. Never hide the global menu button there.
    const ready = !app.hidden && !app.classList.contains("hidden");
    const compact = ready && (
      isSmallScreen() || document.body.classList.contains("sidebar-collapsed")
    );

    if (compact) {
      if (toggle.parentNode !== identity) {
        identity.insertBefore(toggle, avatar);
      }
    } else if (toggle.parentNode !== originalParent) {
      originalParent.insertBefore(toggle, originalNextSibling);
    }
    document.body.classList.toggle("robot-chat-compact-header", compact);
  }

  // nav.js toggles body.sidebar-collapsed and controls mobile nav-open.
  // MutationObserver runs after the same click; the original toggle survives.
  const observer = new MutationObserver(updateRobotChatNavigation);
  observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  observer.observe(app, { attributes: true, attributeFilter: ["class", "hidden"] });
  const openLocalTarget = (linkId, targetId, openSettings = false) => {
    document.getElementById(linkId)?.addEventListener("click", event => {
      const target = document.getElementById(targetId);
      if (!target || app.hidden || app.classList.contains("hidden")) return;
      event.preventDefault();
      // Keep the original drawer behavior, then focus the selected tool.
      if (isSmallScreen() && document.body.classList.contains("nav-open")) {
        document.getElementById("navDrawerClose")?.click();
      }
      if (openSettings) {
        if (target.getAttribute("aria-expanded") === "false") target.click();
        else document.getElementById("closeRobotSettings")?.focus();
      } else {
        target.focus();
      }
    });
  };
  openLocalTarget("robotChatComposerLink", "question");
  openLocalTarget("robotChatSettingsLink", "toggleSettings", true);
  window.addEventListener("resize", updateRobotChatNavigation);
  updateRobotChatNavigation();
})();

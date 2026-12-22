/* Chat tri thức: close anchored <details> panels on outside interaction.
 * Do not change KB/RAG/AI selections, open a modal, or affect /robot/chat. */
(() => {
  "use strict";
  const header = document.getElementById("qaAdvancedSettings");
  const preferences = document.getElementById("qaLearningSettings");
  const fuseki = document.getElementById("qaSourceMenu");
  if (!header || !preferences) return;

  const roots = [header, preferences];
  const menus = [header, preferences, fuseki].filter(Boolean);

  function close(menu) {
    if (!menu || !menu.open) return;
    menu.open = false;
    // Inner Fuseki picker must not reappear unexpectedly next time.
    if (menu === header && fuseki) fuseki.open = false;
  }
  function closeAll() {
    for (const menu of roots) close(menu);
    if (fuseki) close(fuseki);
  }
  function contains(event, node) {
    if (!node) return false;
    const path = typeof event.composedPath === "function"
      ? event.composedPath() : null;
    return path ? path.includes(node) : node.contains(event.target);
  }

  // Native details manages the click on its own summary. Only dismiss
  // already-open menus outside the pointer's composed DOM path.
  document.addEventListener("pointerdown", event => {
    for (const menu of roots) {
      if (menu.open && !contains(event, menu)) close(menu);
    }
    if (fuseki?.open && !contains(event, fuseki)) close(fuseki);
  }, true);

  // Keyboard Tab to a different area should likewise dismiss stale panels.
  document.addEventListener("focusin", event => {
    for (const menu of roots) {
      if (menu.open && !contains(event, menu)) close(menu);
    }
    if (fuseki?.open && !contains(event, fuseki)) close(fuseki);
  });

  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    // The new-chat confirmation is a real modal with its own native Esc.
    if (document.querySelector("dialog[open]")) return;
    if (!menus.some(menu => menu.open)) return;

    const focusedMenu = [fuseki, preferences, header].find(
      menu => menu?.open && contains(event, menu)
    ) || [preferences, header].find(menu => menu?.open);
    const summary = focusedMenu?.querySelector(":scope > summary");
    closeAll();
    event.preventDefault();
    summary?.focus();
  });

  // Opening one top-level popover closes its sibling, never both at once.
  for (const menu of roots) {
    menu.addEventListener("toggle", () => {
      if (!menu.open) {
        if (menu === header && fuseki) close(fuseki);
        return;
      }
      for (const other of roots) if (other !== menu) close(other);
    });
  }
})();

/* Shared, presentation-only feedback. No additional server or model latency. */
(() => {
  "use strict";
  const waiting = "Đã gửi câu hỏi · AlphaMini đang xử lý…";
  const takingLonger = "AlphaMini vẫn đang lật sách tìm câu trả lời, bạn đợi xíu nhé!";
  const status = (element, message, state) => {
    if (!element) return;
    element.textContent = message;
    element.hidden = !message;
    element.dataset.state = state || "";
  };
  function start(element) {
    status(element, waiting, "pending");
    const since = performance.now();
    const slow = setTimeout(() => status(element, takingLonger, "pending"), 4000);
    return {
      async ready() {
        clearTimeout(slow);
        const left = 750 - (performance.now() - since);
        if (left > 0) await new Promise(resolve => setTimeout(resolve, left));
      },
      close() { clearTimeout(slow); },
    };
  }
  function scopeChoices(parent, info, {isActive, choose, keep}) {
    const {current_grade: current, requested_grade: target} = info || {};
    if (![current,target].every(n => Number.isInteger(n) && n >= 1 && n <= 12) || current === target) return;
    const group = document.createElement("div");
    group.className = "am-grade-choice";
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", "Chọn cách tiếp tục bài học");
    const make = (title, handler) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = title;
      button.addEventListener("click", () => {
        if (!group.isConnected || !isActive()) return;
        group.remove();
        handler();
      });
      group.append(button);
    };
    make("Chuyển sang lớp " + target, () => choose("Chuyển sang lớp " + target));
    make("Học tiếp lớp " + current, () => keep(current));
    parent.append(group);
  }
  window.AlphaMiniChatTurn = { waiting, start, status, scopeChoices };
})();

/* Accessible, on-demand browser read-aloud for AlphaMini study answers.
   Browser speech is intentionally distinct from physical Alpha Mini robot SDK. */
(() => {
  "use strict";
  let active = null;
  let generation = 0;

  function readableText(source) {
    const lines = String(source || "")
      .replace(/\r\n/g, "\n")
      .replace(/^\*\*Phạm vi tra cứu:\*\*.*$/gmi, "")
      .replace(/^Nguồn(?: tham khảo)?\s*:.*$/gmi, "")
      .replace(/^\s*(?:\[[A-Za-z]\d+\]\s*)+/gm, "")
      .replace(/\*\*|__|\x60|(?<!\w)#{1,5}\s/g, "")
      .replace(/\/[^\n/]{2,70}\//g, "") // IPA isn't ordinary text for TTS voices
      .replace(/https?:\/\/\S+/gi, "")
      .replace(/^\s*[-•]\s*/gm, "")
      .split("\n").map(line => line.trim()).filter(Boolean);
    return lines.join(". ").replace(/[ \t]{2,}/g, " ").slice(0, 6500);
  }

  function chunksOf(text) {
    const words = text.split(/\s+/).filter(Boolean);
    const chunks = [];
    let part = "";
    for (const word of words) {
      if (part && part.length + word.length + 1 > 155) {
        chunks.push(part);
        part = word;
      } else {
        part += (part ? " " : "") + word;
      }
    }
    if (part) chunks.push(part);
    return chunks;
  }

  function buttonState(button, playing, message) {
    if (!button) return;
    button.setAttribute("aria-pressed", playing ? "true" : "false");
    button.setAttribute("aria-label", playing ? "Dừng đọc câu trả lời" : "Nghe đọc câu trả lời");
    const name = button.querySelector("[data-read-label]");
    if (name) name.textContent = message || (playing ? "Dừng đọc" : "Nghe câu trả lời");
    const icon = button.querySelector("[data-read-icon]");
    if (icon) icon.textContent = playing ? "■" : "▶";
  }

  function stop() {
    generation += 1;
    if (active) buttonState(active, false);
    active = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }

  function toggle(content, button) {
    const playingThis = active === button;
    stop();
    if (playingThis) return;
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
      buttonState(button, false, "Trình duyệt chưa hỗ trợ");
      return;
    }
    const words = chunksOf(readableText(content));
    if (!words.length) {
      buttonState(button, false, "Không có nội dung đọc");
      return;
    }
    const synth = window.speechSynthesis;
    const voices = synth.getVoices();
    const vi = voices.find(voice => /^vi[-_]/i.test(voice.lang));
    active = button;
    buttonState(button, true);
    const turn = generation;
    let position = 0;
    function readNext() {
      if (turn !== generation || active !== button) return;
      if (position >= words.length) {
        stop();
        return;
      }
      const utterance = new SpeechSynthesisUtterance(words[position++]);
      utterance.lang = vi?.lang || "vi-VN";
      if (vi) utterance.voice = vi;
      utterance.rate = 0.89;
      utterance.pitch = 1;
      utterance.onend = readNext;
      utterance.onerror = () => {
        if (turn !== generation) return;
        stop();
        buttonState(button, false, "Chưa phát được giọng đọc");
      };
      synth.speak(utterance);
    }
    readNext();
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
  });
  window.AlphaMiniReadAloud = Object.freeze({
    toggle, stop, available: () => "speechSynthesis" in window,
  });
})();

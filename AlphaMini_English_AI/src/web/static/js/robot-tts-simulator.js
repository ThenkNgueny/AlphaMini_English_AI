/* Web-only AlphaMini robot speech simulator. The authoritative spoken_text
 * is produced by /api/robot/education/chat or preview-message. No robot SDK,
 * local/cloud model calls, and no synthesized text is sent to KB.
 * Browser speech is a sound approximation, NOT the robot's physical voice. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  let current = "", ticket = 0, speaking = false, activeUtterance = null;
  const synth = window.speechSynthesis;
  const available = () => !!synth && typeof window.SpeechSynthesisUtterance === "function";
  function state(message, kind = "standby") {
    const status = $("simulatorStatus");
    if (status) { status.textContent = message; status.dataset.state = kind; }
    if ($("simulatorPlay")) $("simulatorPlay").disabled = !current || !available() || speaking;
    if ($("simulatorStop")) $("simulatorStop").disabled = !speaking;
  }
  function chooseVoices() {
    if (!$("simulatorVoice")) return;
    const select = $("simulatorVoice");
    const before = select.value;
    select.replaceChildren(new Option("Tự động chọn giọng tiếng Anh", ""));
    if (!available()) { select.disabled = true; return; }
    const matches = synth.getVoices().filter(v => /^en(?:-|_)/i.test(v.lang));
    for (const voice of matches) {
      select.add(new Option("Giọng tiếng Anh " + (select.options.length), voice.voiceURI));
    }
    select.value = matches.some(v => v.voiceURI === before) ? before : "";
    select.disabled = !matches.length;
    if (!matches.length && !speaking) {
      state("Chưa tìm thấy giọng tiếng Anh trên trình duyệt/hệ điều hành; có thể dùng giọng mặc định.", "warning");
    }
  }
  function stop() {
    ticket++;
    speaking = false;
    activeUtterance = null;
    if (available()) synth.cancel();
    state(current ? "Đã dừng phát mô phỏng." : "Chưa có lời nói để phát.");
  }
  function show(text) {
    text = String(text || "").trim();
    // Backend may supply a longer, SHA-verified listening TXT transcript.
    // Keep a bounded browser-only speech budget; never accept arbitrary UI text.
    if (!text || text.length > 3200) text = "";
    if (speaking) stop();
    current = text;
    const target = $("simulatorText");
    if (target) target.textContent = current || "Hãy gửi câu hỏi để xem lời nói dự kiến của Alpha Mini.";
    const summary = $("simulatorSummaryText");
    if (summary) summary.textContent = current ? current.slice(0, 115) + (current.length > 115 ? "…" : "") : "Chưa có lời nói · Nhấn để nghe thử";
    if (!current) state("Chưa có lời nói từ hệ thống.", "standby");
    else state("Đã nhận bản lời nói từ hệ thống; chưa gửi đến robot thật.", "ready");
  }
  function chunks(text) {
    const tokens = text.match(/\S+/gu) || [];
    const result = [];
    let fragment = "";
    for (const token of tokens) {
      if (fragment && fragment.length + token.length + 1 > 140) {
        result.push(fragment);
        fragment = token;
      } else fragment += (fragment ? " " : "") + token;
    }
    if (fragment) result.push(fragment);
    return result;
  }
  function play(text) {
    if (text !== undefined && String(text).trim() !== current) show(text);
    if (!available()) {
      state("Trình duyệt chưa hỗ trợ phát giọng nói. Bạn vẫn có thể xem nội dung lời nói.", "error");
      return false;
    }
    if (!current) {
      state("Chưa có lời nói được kiểm chứng để phát.", "warning");
      return false;
    }
    window.AlphaMiniReadAloud?.stop?.();
    stop();
    ticket++;
    const turn = ticket;
    const words = chunks(current);
    const voices = synth.getVoices();
    const selected = $("simulatorVoice")?.value || "";
    const voice = voices.find(v => v.voiceURI === selected && /^en[-_]/i.test(v.lang))
      || voices.find(v => /^en[-_]US$/i.test(v.lang))
      || voices.find(v => /^en[-_]/i.test(v.lang)) || null;
    const rate = Number($("simulatorRate")?.value || "0.9");
    let position = 0;
    speaking = true;
    state("Đang phát qua loa máy tính — chỉ mô phỏng, không phải robot.", "busy");
    function next() {
      if (turn !== ticket || !speaking) return;
      if (position >= words.length) {
        speaking = false;
        activeUtterance = null;
        state("Đã phát xong trên máy tính (không gửi tới robot).", "ready");
        return;
      }
      const speech = new window.SpeechSynthesisUtterance(words[position++]);
      speech.lang = voice?.lang || "en-US";
      if (voice) speech.voice = voice;
      speech.rate = Math.max(0.7, Math.min(1.1, Number.isFinite(rate) ? rate : 0.9));
      speech.pitch = 1.0;
      // Keep the WebSpeech utterance reachable until its onend event.
      // Some Chromium builds stop emitting events after garbage collection.
      activeUtterance = speech;
      speech.onend = () => { activeUtterance = null; next(); };
      speech.onerror = (event) => {
        if (turn !== ticket) return;
        speaking = false;
        activeUtterance = null;
        state("Không phát được giọng nói trên máy: " +
          (event?.error === "not-allowed" ? "trình duyệt chưa cấp quyền âm thanh." :
           "kiểm tra giọng TTS của hệ điều hành."), "error");
      };
      state("Đang đọc lời robot dự kiến qua loa máy tính (đoạn " + position + "/" + words.length + ").", "busy");
      synth.speak(speech);
    }
    next();
    return true;
  }
  $("simulatorPlay")?.addEventListener("click", () => play());
  $("simulatorStop")?.addEventListener("click", stop);
  $("simulatorVoice")?.addEventListener("change", () => { if (speaking) stop(); });
  $("simulatorRate")?.addEventListener("change", () => { if (speaking) stop(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  window.addEventListener("beforeunload", stop);
  if (available()) {
    synth.addEventListener?.("voiceschanged", chooseVoices);
    chooseVoices();
  }
  show("");
  window.AlphaMiniRobotSimulator = Object.freeze({show, play, stop, available, chunks});
})();

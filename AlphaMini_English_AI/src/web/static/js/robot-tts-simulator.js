/* Web-only AlphaMini robot speech simulator. The authoritative spoken_text
 * is produced by /api/robot/education/chat or preview-message. No robot SDK,
 * local/cloud model calls, and no synthesized text is sent to KB.
 * Browser speech is a sound approximation, NOT the robot's physical voice. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  let current = "", language = "en", segments = [], ticket = 0, speaking = false, activeUtterance = null;
  let messageId=null, activeAudio=null, audioUrl=null, vocabularySelection=null;
  const synth = window.speechSynthesis;
  const browserAvailable = () => !!synth && typeof window.SpeechSynthesisUtterance === "function";
  const localAvailable = () => typeof window.Audio === "function" && typeof window.fetch === "function" && !!messageId;
  const available = () => browserAvailable() || localAvailable();
  const voiceLocale = voice => String(voice.lang || "").toLowerCase().split(/[-_]/)[0];
  const matchesLanguage = voice => language === "mixed" ? ["vi","en"].includes(voiceLocale(voice)) : voiceLocale(voice) === language;
  const languageLabel = loc => loc === "mixed" ? "Việt và Anh" : loc === "vi" ? "tiếng Việt" : "tiếng Anh";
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
    select.replaceChildren(new Option("Tự động chọn giọng " + languageLabel(language), ""));
    if (!browserAvailable()) { select.disabled = true; return; }
    const matches = synth.getVoices().filter(matchesLanguage);
    for (const voice of matches) {
      select.add(new Option("Giọng " + languageLabel(voiceLocale(voice)) + " " + (select.options.length), voice.voiceURI));
    }
    select.value = matches.some(v => v.voiceURI === before) ? before : "";
    select.disabled = !matches.length;
    if (!matches.length && !speaking) {
      state("Chưa tìm thấy giọng " + languageLabel(language) + " trên trình duyệt/hệ điều hành.", "warning");
    }
  }
  function stop() {
    ticket++;
    speaking = false;
    activeUtterance = null;
    if (browserAvailable()) synth.cancel();
    if(activeAudio){activeAudio.pause();activeAudio=null;}
    if(audioUrl){window.URL.revokeObjectURL(audioUrl);audioUrl=null;}
    state(current ? "Đã dừng phát mô phỏng." : "Chưa có lời nói để phát.");
  }
  function show(text, locale, plan, id, wordSelection=null) {
    text = String(text || "").trim();
    // Backend may supply a longer, SHA-verified listening TXT transcript.
    // Keep a bounded browser-only speech budget; never accept arbitrary UI text.
    if (!text || text.length > 3200) text = "";
    if (text===current && !plan && !locale && !id) return;
    const nextId=Number.isSafeInteger(Number(id))&&Number(id)>0?Number(id):null;
    if(text===current && nextId===messageId && JSON.stringify(wordSelection)===JSON.stringify(vocabularySelection) && JSON.stringify(plan||[])===JSON.stringify(segments) && (!locale||locale===language))return;
    if (speaking) stop();
    messageId=nextId;
    vocabularySelection=wordSelection;
    // A bilingual preview may switch language only at exact backend-defined
    // boundaries. Never read text from a segment not present in spoken_text.
    const normal = value => String(value || "").trim().replace(/\s+/g," ");
    const validPlan = Array.isArray(plan) && plan.length > 0 && plan.length <= 24
      && plan.every(s => s && typeof s.text === "string" && ["vi","en"].includes(s.language)
                       && normal(s.text) === s.text && s.text.length > 0 && s.text.length <= 320)
      && plan.map(s => s.text).join(" ") === normal(text);
    if (locale === "mixed" && !validPlan) text = "";
    current = text;
    segments = current && validPlan ? plan.map(s => ({text:s.text, language:s.language})) : [];
    const nextLanguage = segments.length && new Set(segments.map(s=>s.language)).size > 1
      ? "mixed" : segments[0]?.language || (locale === "vi" ? "vi" : "en");
    if (nextLanguage !== language) {
      language = nextLanguage;
      chooseVoices();
    }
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
    const words = (segments.length ? segments : [{text:current,language}])
      .flatMap(s => chunks(s.text).map(text => ({text,language:s.language})));
    const selected = $("simulatorVoice")?.value || "";
    const voices = browserAvailable()?synth.getVoices():[];
    const rate = Number($("simulatorRate")?.value || "0.9");
    let position = 0;
    speaking = true;
    state("Đang phát qua loa máy tính — chỉ mô phỏng, không phải robot.", "busy");
    // Vietnamese or mixed turns use the exact offline waveform used by the
    // robot media path, avoiding the OS's wrong-locale fallback voice.
    if(localAvailable() && (language==="mixed"||language==="vi"||!browserAvailable()||!words.every(p=>voices.some(v=>voiceLocale(v)===p.language)))){
      const id=messageId;
      window.fetch("/api/robot/education/"+(vocabularySelection?.track_id?"preview-track-audio":vocabularySelection?.word?"preview-word-audio":"preview-audio"),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({robot_id:"web",message_id:id,...(vocabularySelection||{})})})
        .then(response=>{if(!response.ok)throw Error("voice unavailable");return response.blob();})
        .then(blob=>{
          if(turn!==ticket||!speaking)return;
          audioUrl=window.URL.createObjectURL(blob);
          activeAudio=new window.Audio(audioUrl);
          activeAudio.playbackRate=Math.max(.7,Math.min(1.1,Number.isFinite(rate)?rate:.9));
          activeAudio.onended=()=>{if(turn===ticket){stop();state("Đã phát giọng đọc mô phỏng trên máy tính.","ready");}};
          activeAudio.onerror=()=>{if(turn===ticket){stop();state("Chưa phát được âm thanh mô phỏng.","error");}};
          return activeAudio.play();
        }).catch(()=>{
          if(turn!==ticket||!speaking)return;
          if(audioUrl){window.URL.revokeObjectURL(audioUrl);audioUrl=null;}
          activeAudio=null;
          // Do not silently speak the text in an unrelated language.
          if(browserAvailable()&&words.every(p=>voices.some(v=>voiceLocale(v)===p.language)))next();
          else{stop();state("Chưa có đủ giọng Việt–Anh để phát đúng ngôn ngữ.","warning");}
        });
      return true;
    }
    if (!browserAvailable() || !words.every(p=>voices.some(v=>voiceLocale(v)===p.language))) {
      stop(); state("Chưa có giọng đúng ngôn ngữ để phát.","warning"); return false;
    }
    function next() {
      if (turn !== ticket || !speaking) return;
      if (position >= words.length) {
        speaking = false;
        activeUtterance = null;
        state("Đã phát xong trên máy tính (không gửi tới robot).", "ready");
        return;
      }
      const part = words[position++];
      const defaultLocale = part.language === "vi" ? "vi-VN" : "en-US";
      const matching = voices.filter(v => voiceLocale(v)===part.language);
      const voice = matching.find(v => v.voiceURI === selected)
        || matching.find(v => v.lang.replace("_","-").toLowerCase()===defaultLocale.toLowerCase())
        || matching[0] || null;
      const speech = new window.SpeechSynthesisUtterance(part.text);
      speech.lang = voice?.lang || defaultLocale;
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
  if (browserAvailable()) {
    synth.addEventListener?.("voiceschanged", chooseVoices);
    chooseVoices();
  }
  show("");
  window.AlphaMiniRobotSimulator = Object.freeze({show, play, stop, available, chunks, isSpeaking: () => speaking});
})();

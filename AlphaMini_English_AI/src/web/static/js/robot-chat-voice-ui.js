/* Explicit browser mic -> local transcription preview only. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const Audio = window.AudioContext || window.webkitAudioContext;
  const targetRate = 32000, limitSeconds = 15;
  const bars = [...document.querySelectorAll("#browserVoiceStage .rb-stage-wave span")];
  let webMode = true, run = null, pendingWordRetry = null, pendingChoice = null, pendingReference = null, pendingFollowup = null;
  let continuous = false, activated = false, pendingReview = false, resumeHandle = null;
  let browserDraftText = "";
  function setDraft(text) { browserDraftText = String(text || ""); }
  function pauseForAnswer() {
    if (!continuous) return;
    pendingReview = true;
    endCapture();
  }
  const retryButton = $("retryEnglishWord"), retryChoice = $("retryEnglishChoice"), followupButton = $("confirmVoiceReference");
  function offerQuestionChoice(detail = null) {
    pendingChoice = detail;
    if (retryChoice) retryChoice.hidden = !detail || !webMode;
  }
  function offerFollowup(detail=null) {
    pendingFollowup=detail;
    if (followupButton) {
      followupButton.hidden=!detail || !webMode;
      followupButton.textContent=detail ? "Hỏi tiếp về "+detail.word : "Hỏi tiếp về từ vừa tra";
    }
  }
  function chooseFollowup() {
    const x=pendingFollowup, field=$("question");
    if (!x || field.value!==x.currentDraft) { offerFollowup(); return; }
    const draft=[x.prefix,x.suggestion].filter(Boolean).join(" ");
    if (draft.length>3800) return;
    offerFollowup();
    offerWordRetry();
    field.value=draft;
    field.dispatchEvent(new Event("input",{bubbles:true}));
    pendingReference={prefix:x.prefix,raw:x.raw,draft};
    field.focus();
    $("chatError").textContent="Đã soạn câu hỏi tiếp về «"+x.word+"». Kiểm tra rồi nhấn Gửi.";
  }
  function englishToken(term) {
    const value = String(term || "").toLowerCase().trim();
    return value.length <= 60 && /^[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,4}$/.test(value) &&
      !["thank you", "okay", "the", "you", "uh", "um"].includes(value) ? value : "";
  }
  function chooseRetryFacet(facet) {
    const choice = pendingChoice, field = $("question");
    if (!choice || field.value !== choice.draft) { offerQuestionChoice(); return; }
    const term = englishToken(choice.term);
    if (!term || !["meaning", "pronunciation"].includes(facet)) return;
    const tail = facet === "meaning" ? "có nghĩa là gì?" : "đọc thế nào?";
    const cue = term.includes(" ") ? "Cụm từ " : "Từ ";
    const draft = [choice.prefix, cue + term + " " + tail].filter(Boolean).join(" ");
    if (draft.length > 3800) return;
    offerQuestionChoice();
    offerWordRetry();
    field.value = draft;
    field.dispatchEvent(new Event("input", {bubbles: true}));
    field.focus();
    $("chatError").textContent = "Đã tạo câu hỏi trong ô nhập. Kiểm tra rồi nhấn Gửi; chưa có gì được gửi.";
  }
  const mixedRescueCodes = new Set(["acoustic_english_slot", "acoustically_verified_gap",
    "corroborated_timed_english_slot", "corroborated_vi_decode", "corroborated_independent_decoder", "corroborated_acoustic_views"]);
  function offerWordRetry(detail = null) {
    pendingWordRetry = detail;
    if (retryButton) retryButton.hidden = !detail || !webMode;
  }
  function substituteEnglishTarget(transcript, term) {
    if (!/^[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,4}$/i.test(term) || term.length > 60) return null;
    // Replace one bounded, recognized target (or insert into a clearly empty
    // slot). No guessing where to splice if the VI frame also disappeared.
    const frame = /(^|[.!?]\s*|\bhỏi\s+)(cụm từ|từ|tư|tự|tử)(\s+tiếng anh)?\s+(?:(?!(?:có\s+nghĩa|nghĩa\s+(?:là\s+)?gì|là\s+gì|phát\s+âm|đọc\s+(?:thế\s+nào|ra\s+sao)))(\p{L}+(?:\s+\p{L}+){0,4}?)\s+)?((?:có\s+)?nghĩa\s+(?:là\s+)?gì|là\s+gì|phát\s+âm|đọc\s+(?:thế\s+nào|ra\s+sao))(?=$|[\s?.!])/giu;
    const matches = [...transcript.matchAll(frame)];
    if (matches.length !== 1) return null;
    const [full, prefix, cue, lang, , suffix] = matches[0];
    const i = matches[0].index;
    const normalizedCue = cue.toLocaleLowerCase("vi") === "cụm từ" ? cue : (cue === cue.toLocaleLowerCase("vi") ? "từ" : "Từ");
    return transcript.slice(0, i) + prefix + normalizedCue + (lang || "") + " " + term + " " + suffix
      + transcript.slice(i + full.length);
  }
  function cancelDraftReview() {
    stop();
    offerWordRetry();
    offerQuestionChoice();
    offerFollowup();
    const field=$("question");
    const previous=pendingReference;
    pendingReference=null;
    if (previous && field.value===previous.draft) {
      field.value=[previous.prefix,previous.raw].filter(Boolean).join(" ");
      field.dispatchEvent(new Event("input",{bubbles:true}));
      $("chatError").textContent="Đã đổi ngữ cảnh. Hãy nêu từ tiếng Anh muốn hỏi trong bài đang chọn.";
    }
  }
  function info(title, subtitle) {
    $("browserVoiceTitle").textContent = title;
    $("browserVoiceTranscript").textContent = subtitle;
  }
  function release(r) {
    clearTimeout(r.timer);
    if (r.node) { r.node.onaudioprocess = null; r.node.disconnect(); r.node = null; }
    if (r.stream) { r.stream.getTracks().forEach(x => x.stop()); r.stream = null; }
    if (r.context) { r.context.close().catch(() => {}); r.context = null; }
  }
  function endCapture() {
    const r = run;
    run = null;
    if (r) { r.abort.abort(); release(r); }
    for (const bar of bars) bar.style.height = "";
    $("browserVoiceStage").hidden = !continuous;
    $("browserMic").setAttribute("aria-pressed", continuous ? "true" : "false");
    if (continuous) $("browserMic").classList.add("is-listening");
    else $("browserMic").classList.remove("is-listening");
  }
  function stop() {
    continuous = false;
    activated = false;
    pendingReview = false;
    setDraft("");
    clearTimeout(resumeHandle);
    endCapture();
  }
  function scheduleResume() {
    clearTimeout(resumeHandle);
    if (!continuous || pendingReview || run || !webMode) return;
    resumeHandle = setTimeout(() => {
      if (continuous && !pendingReview && !run && webMode) void start();
    }, 350);
  }
  async function afterSpeech() {
    const started = Date.now();
    while (continuous && window.AlphaMiniRobotSimulator?.isSpeaking?.() && Date.now() - started < 45000) {
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    if (window.AlphaMiniRobotSimulator?.isSpeaking?.()) window.AlphaMiniRobotSimulator?.stop();
    if (continuous) await new Promise(resolve => setTimeout(resolve, 700));
    scheduleResume();
  }
  function beginContinuous() {
    if (!webMode || continuous) return;
    continuous = true;
    activated = false;
    pendingReview = false;
    info("Chờ Hello Mini", "Nói Hello Mini một lần. Sau đó có thể trò chuyện đến khi nhấn Dừng nghe.");
    void start();
  }
  function resumeAfterSubmit() {
    if (!continuous || !pendingReview) return;
    // On a failed submission the original question is still editable.
    if ($("question").value.trim()) return;
    pendingReview = false;
    setDraft("");
    void afterSpeech();
  }
  function encode(r) {
    const audio = new Float32Array(r.count);
    let offset = 0;
    for (const frame of r.frames) { audio.set(frame, offset); offset += frame.length; }
    const ratio = r.rate / targetRate;
    const data = new DataView(new ArrayBuffer(Math.floor(audio.length / ratio) * 2));
    for (let i = 0; i < data.byteLength / 2; i++) {
      const k = Math.floor(i * ratio);
      let sum = 0;
      const end = Math.min(audio.length, Math.max(k + 1, Math.floor((i + 1) * ratio)));
      for (let j = k; j < end; j++) sum += audio[j];
      const x = Math.max(-1, Math.min(1, sum / (end - k)));
      data.setInt16(2 * i, x < 0 ? x * 32768 : x * 32767, true);
    }
    return data.buffer;
  }


  async function finish(focus = false) {
    const r = run;
    if (!r || r.done) return;
    r.done = true;
    release(r);
    if (continuous && !r.retry && (r.peakLevel || 0) < 0.012) {
      endCapture();
      scheduleResume();
      return;
    }
    if (r.count / r.rate < 0.1) {
      if (continuous) { endCapture(); scheduleResume(); }
      else stop();
      $("chatError").textContent = r.retry ? "Chưa nghe rõ từ tiếng Anh. Bạn có thể thử lại hoặc sửa bằng bàn phím." : "Chưa đủ âm thanh để nhận dạng.";
      return;
    }
    info("Đang nhận dạng...", "Âm thanh được xử lý ngay trên máy.");
    try {
      const response = await (window.AlphaMiniRobotFetch || fetch)("/api/robot/education/browser-transcript" + (r.retry ? "?mode=english-word" : continuous ? "?mode=conversation" : ""), {
        method: "POST", credentials: "same-origin",
        headers: {"Content-Type": "application/x-alphamini-pcm"},
        signal: r.abort.signal, body: encode(r)
      });
      const result = await response.json();
      if (run !== r) return;
      if (!response.ok || !result.ok) throw new Error("asr");
      const rawTranscript = String(result.text || "").trim();
      const lexical = result.lexical_review || {};
      const ref = result.voice_reference || {};
      const explicitDraft = ref.state==="verified" && typeof ref.suggested_text==="string"
        ? ref.suggested_text.trim() : "";
      const transcript = explicitDraft || (typeof lexical.suggested_text === "string" && lexical.suggested_text.trim()
        ? lexical.suggested_text.trim() : rawTranscript);
      const field = $("question");
      if (continuous && !r.retry) {
        // Only the exact wake phrase activates the session; do not guess it.
        let utterance = rawTranscript;
        if (!activated) {
          const match = /^\s*hello\s+mini\b[\s,.!?:;-]*/i.exec(utterance);
          if (!match) {
            info("Chờ Hello Mini", "Chưa nghe đúng từ đánh thức. Hãy nói Hello Mini.");
            return;
          }
          activated = true;
          utterance = utterance.slice(match[0].length).trim();
          info("Đã bật hội thoại", "Hãy nói câu hỏi bằng tiếng Việt, English hoặc cả hai.");
          if (!utterance) return;
        }
        if (!utterance) return;
        // Mixed-language uncertainty must not be rewritten or auto-sent.
        if (!result.automatic_send_safe || field.value.trim()) {
          if (!field.value.trim()) {
            field.value = utterance;
            field.dispatchEvent(new Event("input", {bubbles:true}));
          }
          pendingReview = true;
          setDraft(utterance);
          info("Cần xác nhận lời nghe", "Kiểm tra câu trong ô nhập rồi nhấn Gửi. Phiên vẫn được giữ.");
          $("chatError").textContent = "Câu nói có phần chưa đủ tin cậy. Đã giữ nguyên bản ASR; không tự gửi sai.";
          return;
        }
        if (typeof window.AlphaMiniRobotVoiceSubmit !== "function") {
          pendingReview = true;
          setDraft(utterance);
          field.value = utterance;
          field.dispatchEvent(new Event("input", {bubbles:true}));
          info("Chưa gửi được", "Câu nói nằm trong ô nhập; hãy nhấn Gửi.");
          return;
        }
        info("AlphaMini đang trả lời", "Câu vừa nói sẽ được lưu trong cùng đoạn chat.");
        try {
          await window.AlphaMiniRobotVoiceSubmit(utterance);
        } catch (_) {
          pendingReview = true;
          setDraft(utterance);
          if (!field.value.trim()) {
            field.value = utterance;
            field.dispatchEvent(new Event("input", {bubbles:true}));
          }
          info("Gửi câu hỏi chưa thành công", "Câu nói được giữ trong ô nhập để gửi lại.");
        }
        return;
      }
      if (r.retry) {
        if (field.value !== r.retry.draft) {
          offerWordRetry();
          $("chatError").textContent = "Giữ nguyên câu bạn vừa sửa; không chèn bản nghe lại.";
        } else if (!englishToken(transcript) || result.language !== "en") {
          $("chatError").textContent = "Chưa nghe rõ từ tiếng Anh. Nói lại từ đó hoặc nhập bằng bàn phím.";
        } else {
          const corrected = substituteEnglishTarget(r.retry.transcript, transcript);
          if (corrected) {
            field.value = [r.retry.prefix, corrected].filter(Boolean).join(" ").slice(0, 3800);
            offerWordRetry();
            field.dispatchEvent(new Event("input", {bubbles: true}));
            $("chatError").textContent = "Đã nghe lại «" + transcript + "». Kiểm tra câu rồi nhấn Gửi; chưa có gì được gửi.";
          } else if (r.retry.preserveScope) {
            $("chatError").textContent = "Mình nghe «" + transcript + "». Sửa từ trong ô nhập để giữ lớp hoặc Unit đã nói.";
          } else {
            offerQuestionChoice({...r.retry, term: englishToken(transcript)});
            $("chatError").textContent = "Mình nghe «" + transcript + "». Bạn muốn tra nghĩa hay nghe phát âm? Câu chưa được gửi.";
          }
        }
        return;
      }
      offerWordRetry();
      offerQuestionChoice();
      offerFollowup();
      pendingReference=null;
      if (transcript) {
        const prefix = field.value.trim();
        field.value = [prefix, transcript].filter(Boolean).join(" ").slice(0, 3800);
        field.dispatchEvent(new Event("input", {bubbles: true}));
        if (explicitDraft && field.value === [prefix, explicitDraft].filter(Boolean).join(" ")) {
          pendingReference={prefix,raw:rawTranscript,draft:field.value};
        }
        if (ref.state==="confirm" && typeof ref.suggested_text==="string" && typeof ref.word==="string") {
          offerFollowup({prefix,raw:rawTranscript,currentDraft:field.value,suggestion:ref.suggested_text,word:ref.word});
        }
        // Even if speech dropped every lexical cue, a short voice-only
        // draft can still be recovered by an explicit learner action.
        const shortVoiceDraft = !prefix && transcript.split(/\s+/).length <= 8;
        if ((ref.state==="needs_word" || lexical.retry_available === true || result.mixed_candidate === "lexical_slot_needs_review" || shortVoiceDraft) &&
            field.value === [prefix, transcript].filter(Boolean).join(" ")) {
          offerWordRetry({prefix, transcript, rawTranscript, draft: field.value, preserveScope: lexical.preserve_scope === true});
        }
      }
      $("chatError").textContent = transcript
        ? explicitDraft && pendingReference
          ? "Câu hỏi tiếp về «"+ref.word+"» ở lớp "+ref.grade+", Unit "+ref.unit+
            ". Bản nghe: «"+rawTranscript+"». Kiểm tra rồi nhấn Gửi."
          : ref.state==="confirm" && pendingFollowup
          ? "Chưa chắc bạn đang hỏi tiếp từ «"+ref.word+"». Chọn Hỏi tiếp nếu đúng, hoặc sửa câu."
          : ref.state==="needs_word"
          ? "Chưa có từ vừa tra đã xác minh trong bài và phiên này. Hãy nêu từ hoặc bấm Nói lại từ tiếng Anh."
          : transcript !== rawTranscript
          ? "Đã làm rõ cách hỏi. Bản nghe: «" + rawTranscript + "». Kiểm tra ô nhập rồi nhấn Gửi."
          : mixedRescueCodes.has(result.mixed_candidate) && result.mixed_original
          ? "Đã nghe lại từ tiếng Anh. Bản đầu: «" + result.mixed_original + "». Kiểm tra ô nhập rồi nhấn Gửi."
          : pendingWordRetry
            ? (result.mixed_candidate === "lexical_slot_needs_review"
              ? "Chưa nghe rõ từ tiếng Anh. Bấm Nói lại từ tiếng Anh hoặc sửa trực tiếp. Câu chưa được gửi."
              : "Kiểm tra câu trước khi gửi. Nếu từ tiếng Anh chưa đúng, có thể nói lại riêng từ đó.")
            : "Kiểm tra và sửa câu nhận dạng trước khi nhấn Gửi."
        : "Chưa nhận được lời nói rõ; thử lại hoặc nhập câu hỏi.";
    } catch (_) {
      if (run === r) $("chatError").textContent = "Chưa nghe rõ câu nói. Bạn có thể thử lại hoặc nhập chữ.";
    } finally {
      if (run === r) {
        endCapture();
        if (continuous && !pendingReview) void afterSpeech();
        if (focus) $("question").focus();
      }
    }
  }



  async function start(retry = null) {
    if (run || !webMode) return;
    if (!Audio || !navigator.mediaDevices?.getUserMedia) {
      $("chatError").textContent = "Trình duyệt không truy cập được micro của máy.";
      return;
    }
    const r = {frames: [], count: 0, rate: 32000, peakLevel: 0, quietSamples: 0, heardSpeech: false,
      done: false, abort: new AbortController(), retry, seconds: retry ? 5.5 : limitSeconds};
    run = r;
    $("browserVoiceStage").hidden = false;
    $("browserMic").classList.add("is-listening");
    $("browserMic").setAttribute("aria-pressed", "true");
    info("Đang xin quyền micro...", "");
    try {
      r.stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1, echoCancellation:true, noiseSuppression:true},video:false});
      if (run !== r || r.done) { release(r); return; }
      r.context = new Audio();
      r.rate = r.context.sampleRate;
      if (!Number.isFinite(r.rate) || r.rate < 8000 || r.rate > 192000) throw new Error("rate");
      const source = r.context.createMediaStreamSource(r.stream);
      r.node = r.context.createScriptProcessor(2048, 1, 1);
      const mute = r.context.createGain();
      mute.gain.value = 0;
      source.connect(r.node);
      r.node.connect(mute);
      mute.connect(r.context.destination);
      r.node.onaudioprocess = event => {
        if (run !== r || r.done) return;
        const left = Math.max(0, Math.floor(r.seconds * r.rate) - r.count);
        const samples = event.inputBuffer.getChannelData(0).slice(0, left);
        r.frames.push(samples);
        r.count += samples.length;
        const peak = samples.reduce((a,b) => Math.max(a,Math.abs(b)),0);
        r.peakLevel = Math.max(r.peakLevel, peak);
        if (peak >= 0.018) { r.heardSpeech = true; r.quietSamples = 0; }
        else if (r.heardSpeech) r.quietSamples += samples.length;
        bars.forEach((bar,i) => {
          bar.style.height = (9 + Math.round(46 * Math.min(1,peak * 3) / (1 + Math.abs(3-i)/4))) + "px";
        });
        if ((continuous && r.heardSpeech && r.count > r.rate * 0.9 && r.quietSamples > r.rate * 1.5)
            || r.count >= Math.floor(r.seconds * r.rate)) void finish();
      };
      r.timer = setTimeout(() => void finish(), 1000 * r.seconds);
      info("Đang lắng nghe...", retry ? "Chỉ nói lại từ hoặc cụm từ tiếng Anh, không cần đọc cả câu." : "Có thể nói tiếng Việt và English trong cùng một câu.");
    } catch (_) {
      if (run === r) {
        stop();
        $("chatError").textContent = "Không mở được micro. Kiểm tra quyền hoặc nhập câu hỏi.";
      }
    }
  }



  function setDevice(isWeb) {
    webMode = !!isWeb;
    if (!webMode) cancelDraftReview();
    $("browserMic").hidden = !webMode;
  }
  $("browserMic").addEventListener("click", () => continuous ? stop() : beginContinuous());
  if (retryButton) retryButton.addEventListener("click", () => {
    if (pendingWordRetry && $("question").value === pendingWordRetry.draft) void start(pendingWordRetry);
  });
  followupButton?.addEventListener("click", chooseFollowup);
  $("retryEnglishMeaning")?.addEventListener("click", () => chooseRetryFacet("meaning"));
  $("retryEnglishPronunciation")?.addEventListener("click", () => chooseRetryFacet("pronunciation"));
  $("question").addEventListener("input", () => {
    if (pendingWordRetry && $("question").value !== pendingWordRetry.draft) offerWordRetry();
    if (pendingChoice && $("question").value !== pendingChoice.draft) offerQuestionChoice();
    if (pendingReference && $("question").value !== pendingReference.draft) pendingReference=null;
    if (pendingFollowup && $("question").value !== pendingFollowup.currentDraft) offerFollowup();
  });
  $("browserVoiceStop").addEventListener("click", stop);
  $("browserVoiceUse").addEventListener("click", () => void finish(true));
  // Browser may pause recording in the background; do not end the session
  // solely because the learner switches tabs. Only Stop ends the voice mode.
  window.addEventListener("beforeunload", stop);
  window.AlphaMiniRobotVoiceUI = Object.freeze({start, stop, isActive: () => !!run,
    isSessionActive: () => continuous, draft: () => pendingReview ? browserDraftText : "",
    pauseForAnswer, resumeAfterSubmit, setDevice, substituteEnglishTarget,
    cancelDraftReview});
})();


/* Robot answer typography and structured-list presentation.
 * Works on ALL answer messages; no word, Unit, grade or literal answer hardcoded.
 * Source content, stored history and other pages remain unchanged.
 */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.AlphaMiniAnswerLayout = api;
})(typeof globalThis !== "undefined" ? globalThis : null, function () {
  "use strict";

  const space = text => String(text ?? "").replace(/\s+/gu, " ").trim();
  const clean = text => space(text).replace(/\s*[·•]\s*$/u, "");
  const separators = /\s+[·•]\s+|\s+[—–]\s+/u;
  const marker = /^(?:Unit\s*\d{1,2}|IPA\b|(?:Nghĩa|Meaning|Ví dụ|Example|Cách dùng|Cấu trúc|Formula|Nguồn|Source|Trang|Page)\s*:)/iu;

  // Structure extraction is intentionally conservative. An unrecognised
  // response is left word-for-word as received, not rewritten or discarded.
  function parse(raw) {
    const text = space(raw).replace(/\.\s+(?=(?:Nguồn|Source)\s*:)/giu, " · ");
    if (!text || text.length > 900) return null;
    const chunks = text.split(separators).map(clean).filter(Boolean);
    if (chunks.length < 2) return null;
    let head = chunks.shift();
    const result = {title: "", unit: "", meaning: "", ipa: "", source: "", extra: []};

    // The first group may be "word · Unit 7: meaning".
    result.title = clean(head.replace(/^[-•]\s*/u, ""));
    if (!result.title || result.title.length > 110) return null;
    for (const chunk of chunks) {
      const unit = /^Unit\s*(\d{1,2})(?:\s*:\s*(.*))?$/iu.exec(chunk);
      const ipa = /^(?:IPA\s*:?\s*)?(\/[^/\n]{1,80}\/)(?:\s*\.)?$/iu.exec(chunk);
      const source = /^(?:Nguồn|Source)\s*:\s*(.+)$/iu.exec(chunk);
      const meaning = /^(?:Nghĩa|Meaning)\s*:\s*(.+)$/iu.exec(chunk);
      if (unit) {
        if (result.unit) return null;
        result.unit = "Unit " + unit[1];
        if (unit[2]) result.meaning = unit[2].trim();
      } else if (ipa) {
        if (result.ipa) return null;
        result.ipa = ipa[1];
      } else if (source) {
        result.source = source[1].trim();
      } else if (meaning) {
        result.meaning = meaning[1].trim();
      } else if (/^(?:Ví dụ|Example|Cách dùng|Cấu trúc|Formula|Trang|Page)\s*:/iu.test(chunk)) {
        result.extra.push(chunk);
      } else if (!result.meaning && chunks.length <= 3 && !marker.test(chunk)) {
        result.meaning = chunk;
      } else {
        return null;
      }
    }
    if (!result.unit && !result.ipa && !result.source && !result.extra.length) return null;
    if (result.unit && !result.meaning && !result.ipa && !result.source && !result.extra.length) return null;
    return result;
  }

  function add(parent, tag, cls, value) {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = value;
    parent.append(node);
    return node;
  }
  function row(parent, name, value) {
    if (!value) return;
    const node = add(parent, "div", "rb-answer-field", "");
    add(node, "span", "rb-answer-field-name", name);
    add(node, "span", "rb-answer-field-value", value);
  }

  function enhance(container, vocabularyButton) {
    if (!container || !container.querySelectorAll) return 0;
    const root = container.querySelector(".qa-markdown");
    if (!root) return 0;
    root.classList.add("rb-answer-readable");
    let count = 0;
    for (const list of root.querySelectorAll("ul, ol")) {
      // Never rewrite nested lists or lists containing complex article/HTML
      // structures; the Markdown renderer's semantic numbering stays intact.
      const items = Array.from(list.children).filter(node => node.tagName === "LI");
      list.classList.add("rb-answer-list");
      if (items.length < 1 || items.length !== list.children.length) continue;
      if (items.some(node => node.children.length > 3 ||
                         node.querySelector("ul,ol,table,pre,blockquote"))) continue;
      const parsed = items.map(item => parse(item.textContent));
      if (list.tagName !== "UL" || parsed.some(item => !item)) continue;

      list.classList.add("rb-answer-detail-grid");
      for (let i = 0; i < items.length; i++) {
        const item = items[i], data = parsed[i];
        item.classList.add("rb-answer-detail-card");
        item.replaceChildren();
        const head = add(item, "div", "rb-answer-detail-head", "");
        const posMatch=(data.meaning||data.ipa) && /\s+\(((?:(?:cụm )?(?:danh từ|động từ)|tính từ|trạng từ|giới từ|đại từ|liên từ|từ hạn định|thán từ)(?:, (?:danh từ|động từ|tính từ|trạng từ))*|từ loại chưa đọc rõ từ nguồn)\)$/u.exec(data.title);
        const title=posMatch?data.title.slice(0,posMatch.index):data.title;
        add(head, "strong", "rb-answer-detail-title", title);
        if (vocabularyButton && (data.meaning || data.ipa)) {
          const button=vocabularyButton(title);
          if(button)head.append(button);
        }
        if (data.unit) add(head, "span", "rb-answer-detail-badge", data.unit);
        if(posMatch&&posMatch[1]!=="từ loại chưa đọc rõ từ nguồn")row(item,"Từ loại:",posMatch[1]);
        row(item, "Nghĩa:", data.meaning);
        row(item, "Phát âm:", data.ipa);
        data.extra.forEach(extra => {
          const index = extra.indexOf(":");
          row(item, extra.slice(0, index), extra.slice(index + 1).trim());
        });
        if (data.source) add(item, "div", "rb-answer-detail-source", "Nguồn: " + data.source);
        count++;
      }
    }
    return count;
  }
  return {parse, enhance};
});

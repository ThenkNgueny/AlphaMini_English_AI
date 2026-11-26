/* Safe, dependency-free renderer for source-grounded QA Markdown.
 * No raw HTML or arbitrary URLs are accepted from model/KB output.
 * Exports the same pure renderer to the browser and Node.js test runner.
 */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.AlphaMiniQAMarkdown = api;
})(typeof globalThis !== "undefined" ? globalThis : null, function () {
  "use strict";

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[character]);
  }

  function inline(value) {
    const escaped = escapeHtml(value);
    // Formatting is applied only AFTER escaping all untrusted input.
    return escaped
      .replace(/\x60([^\x60\n]{1,120})\x60/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]{1,240})\*\*/g, "<strong>$1</strong>")
      .replace(/(?<!\*)\*([^*\n]{1,240})\*(?!\*)/g, "<em>$1</em>");
  }

  function cells(line) {
    const value = line.trim().replace(/^\|/, "").replace(/\|$/, "");
    return value.split(/(?<!\\)\|/).map(x => x.replace(/\\\|/g, "|").trim());
  }

  function tableDivider(line, count) {
    const parts = cells(line);
    return parts.length === count && parts.every(x => /^:?-{3,}:?$/.test(x));
  }

  function render(input) {
    const source = String(input ?? "").replace(/\r\n?/g, "\n");
    if (!source.trim()) return "";
    const lines = source.split("\n");
    const out = [];
    let index = 0;
    let list = "";
    function closeList() {
      if (list) { out.push(list === "ul" ? "</ul>" : "</ol>"); list = ""; }
    }
    while (index < lines.length) {
      const raw = lines[index];
      const line = raw.trim();
      if (!line) { closeList(); index++; continue; }

      if (/^\x60{3,}/.test(line)) {
        closeList();
        const start = /^\x60{3,}/.exec(line)[0];
        const code = [];
        index++;
        while (index < lines.length && !lines[index].trim().startsWith(start)) {
          code.push(lines[index]);
          index++;
        }
        if (index < lines.length) index++;
        out.push("<pre><code>" + escapeHtml(code.join("\n")) + "</code></pre>");
        continue;
      }

      const heading = /^(#{1,5})\s+(.+)$/.exec(line);
      if (heading) {
        closeList();
        const level = heading[1].length;
        out.push("<h" + level + ">" + inline(heading[2]) + "</h" + level + ">");
        index++; continue;
      }

      if (line.includes("|") && index + 1 < lines.length) {
        const headings = cells(line);
        if (headings.length > 1 && tableDivider(lines[index + 1], headings.length)) {
          closeList();
          out.push('<div class="qa-table-wrap"><table class="qa-md-table"><thead><tr>');
          out.push(headings.map(c => "<th>" + inline(c) + "</th>").join(""));
          out.push("</tr></thead><tbody>");
          index += 2;
          let count = 0;
          while (index < lines.length && lines[index].trim() &&
                 lines[index].includes("|") && count < 100) {
            const row = cells(lines[index]);
            if (row.length !== headings.length) break;
            out.push("<tr>" + row.map(c => "<td>" + inline(c) + "</td>").join("") + "</tr>");
            index++;count++;
          }
          out.push("</tbody></table></div>");
          continue;
        }
      }

      const bullet = /^[-*]\s+(.+)$/.exec(line);
      const numbered = /^\d{1,3}[.)]\s+(.+)$/.exec(line);
      if (bullet || numbered) {
        const kind = bullet ? "ul" : "ol";
        if (kind !== list) {
          closeList();
          out.push("<" + kind + ">");
          list = kind;
        }
        out.push("<li>" + inline((bullet || numbered)[1]) + "</li>");
        index++;continue;
      }
      closeList();
      const paragraph = [];
      while (index < lines.length) {
        const next = lines[index].trim();
        if (!next || /^#{1,5}\s/.test(next) || /^\x60{3,}/.test(next)
            || /^[-*]\s/.test(next) || /^\d{1,3}[.)]\s/.test(next)) break;
        if (paragraph.length && next.includes("|")
            && index + 1 < lines.length
            && tableDivider(lines[index + 1], cells(next).length)) break;
        paragraph.push(inline(next));
        index++;
      }
      if (paragraph.length) out.push("<p>" + paragraph.join("<br>") + "</p>");
      else { out.push("<p>" + inline(line) + "</p>");index++; }
    }
    closeList();
    return '<div class="qa-markdown">' + out.join("") + "</div>";
  }
  return {escapeHtml, inline, render};
});

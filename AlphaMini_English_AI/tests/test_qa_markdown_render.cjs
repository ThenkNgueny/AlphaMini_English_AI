"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const renderer = require("../src/web/static/js/qa-markdown.js");

test("renders headings, numbered and unordered lists, tables, and fences", () => {
  const text = [
    "#### Thông tin Unit",
    "",
    "1. Lớp 1",
    "2. Unit 3",
    "",
    "- **apple**",
    "- **bag**",
    "",
    "| Từ | Nghĩa |",
    "| --- | --- |",
    "| apple | quả táo |",
    "| bag | cái túi |",
    "",
    "```text",
    "SELECT * WHERE { ?s ?p ?o }",
    "```"
  ].join("\n");
  const html=renderer.render(text);
  assert.match(html,/<h4>Thông tin Unit<\/h4>/);
  assert.match(html,/<ol><li>Lớp 1<\/li><li>Unit 3<\/li><\/ol>/);
  assert.match(html,/<ul><li><strong>apple<\/strong><\/li><li><strong>bag<\/strong><\/li><\/ul>/);
  assert.match(html,/<table class="qa-md-table">/);
  assert.match(html,/<td>quả táo<\/td>/);
  assert.match(html,/<pre><code>SELECT/);
});

test("escapes hostile HTML in every Markdown section", () => {
  const raw=[
    "#### <script>alert(1)</script>",
    "- <img src=x onerror=alert(2)>",
    "| A | B |",
    "| --- | --- |",
    "| <svg onload=alert(3)> | <iframe src=x> |",
    "```",
    "<a onclick=alert(4)>click</a>",
    "```"
  ].join("\n");
  const html=renderer.render(raw);
  assert.doesNotMatch(html,/<script|<img|<svg|<iframe|<a /i);
  assert.match(html,/&lt;script&gt;/);
  assert.match(html,/&lt;img /);
  assert.match(html,/&lt;iframe /);
  assert.match(html,/&lt;a onclick=/);
  assert.equal(renderer.escapeHtml('a & b'),"a &amp; b");
});

test("keeps ordinary unformatted source answers readable", () => {
  const html=renderer.render("Nguồn: PDF trang 14–16.\nThis is my bag.");
  assert.match(html,/<p>Nguồn: PDF trang 14–16\.<br>This is my bag\.<\/p>/);
  assert.equal(renderer.render(""),"");
});

test("does not misinterpret a pipe inside a sentence as a table", () => {
  const html=renderer.render("Từ A | B khác nhau\nNguồn: PDF");
  assert.doesNotMatch(html,/<table/);
  assert.match(html,/Từ A \| B khác nhau/);
});

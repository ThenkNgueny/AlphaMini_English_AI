"""General AlphaMini answer presentation regression; no UI/navigation changes."""
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
from src.web.app import app

ROOT = Path(__file__).resolve().parents[1]


def test_answer_layout_handles_diverse_content_without_hardcoded_words():
    script = r"""
const assert = require('node:assert/strict');
const layout = require(process.argv[1]);
const md = require(process.argv[2]);
const tests = [
  ['manage · Unit 7: cố gắng (làm được việc gì đó) · IPA /ˈmænɪdʒ/. Nguồn: lớp 11, tập 1, trang PDF 130.',
   {title:'manage',unit:'Unit 7',meaning:'cố gắng (làm được việc gì đó)',ipa:'/ˈmænɪdʒ/',source:'lớp 11, tập 1, trang PDF 130.'}],
  ['manage · Unit 8: quản lí · IPA /ˈmænɪdʒ/. Nguồn: lớp 11, tập 1, trang PDF 130.',
   {title:'manage',unit:'Unit 8',meaning:'quản lí',ipa:'/ˈmænɪdʒ/'}],
  ['book · Nghĩa: quyển sách · IPA /bʊk/ · Nguồn: lớp 3, trang PDF 24',
   {title:'book',meaning:'quyển sách',ipa:'/bʊk/',source:'lớp 3, trang PDF 24'}],
  ['bicycle — xe đạp — /ˈbaɪsɪkəl/',
   {title:'bicycle',meaning:'xe đạp',ipa:'/ˈbaɪsɪkəl/'}],
  ['Present continuous · Cấu trúc: am/is/are + V-ing · Cách dùng: hành động đang diễn ra',
   {title:'Present continuous',extra:['Cấu trúc: am/is/are + V-ing','Cách dùng: hành động đang diễn ra']}],
  ['friendly · Example: My friend is friendly. · Source: grade 5 PDF page 18',
   {title:'friendly',extra:['Example: My friend is friendly.'],source:'grade 5 PDF page 18'}],
  ['live · Unit 4: sống · IPA /lɪv/ · Nguồn: lớp 6 trang PDF 50',
   {title:'live',unit:'Unit 4',meaning:'sống',ipa:'/lɪv/'}],
];
for(const [raw, expected] of tests){
  const value=layout.parse(raw);
  assert(value,raw);
  for(const [key,part] of Object.entries(expected))assert.deepEqual(value[key],part,raw + ' key=' + key);
}
// Non-structured prose, ordinary lines, headings and unsafe markup stay intact.
for(const text of ['Em học tiếng Anh như thế nào?','Xin chào!','The train is arriving.','Nguồn: trang PDF 70.',
                  'A long sentence that should not become a fake vocabulary card.']){
  assert.equal(layout.parse(text),null);
}
const markup=md.render('## Ngữ pháp\n- **book** · Nghĩa: quyển sách · IPA /bʊk/ · Nguồn: lớp 3, trang PDF 24\n- **friendly** · Example: My friend is friendly. · Source: grade 5 PDF page 18\n\n| Unit | Nghĩa |\n| --- | --- |\n| 7 | cố gắng |');
assert.equal((markup.match(/<li>/g)||[]).length,2);
assert(markup.includes('<table class="qa-md-table">'));
assert(markup.includes('/bʊk/'));
const escaped=md.render('- **word** · Nghĩa: <img src=x onerror=alert(1)> · IPA /wɜːd/');
assert(!escaped.includes('<img'));
assert(escaped.includes('&lt;img'));
console.log('GENERAL_ANSWER_LAYOUT_CASES_PASS', tests.length);
"""
    result = subprocess.run(
        ["node", "-e", script,
         str((ROOT/"src/web/static/js/robot-answer-comparison.js").resolve()),
         str((ROOT/"src/web/static/js/qa-markdown.js").resolve())],
        text=True, capture_output=True, encoding="utf8", timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "GENERAL_ANSWER_LAYOUT_CASES_PASS 7" in result.stdout


def test_general_styles_are_answer_scoped_and_nav_is_unchanged():
    with TestClient(app) as client:
        html = client.get("/robot/chat").text
        assert 'robot-answer-comparison.js?v=20261222-2' in html
        assert 'robot-answer-comparison.css?v=20261222-unified-v3' in html
        assert 'id="navToggle"' in html
        assert "robot-chat-navigation.js" in html
        assert 'robot-answer-comparison.js?v=20261222-2' not in client.get("/chat").text
    source = (ROOT/"src/web/static/js/robot-chat.js").read_text("utf8")
    assert "window.AlphaMiniAnswerLayout?.enhance(block,title=>vocabularyReplayButton(message,title))" in source
    css = (ROOT/"src/web/static/css/robot-answer-comparison.css").read_text("utf8")
    assert 'body[data-page="robot_chat"]' in css
    assert ".rb-answer-readable" in css
    assert "@media (max-width:700px)" in css
    assert not any(x in css for x in ["#navToggle", ".workbench-sidebar", ".compose {"])

/* Regression: classic single-bubble chat retains sections, bold and source citations. */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const js=fs.readFileSync(path.join(__dirname,"../src/web/static/js/robot-chat.js"),"utf8");
const first=js.indexOf("function groupLegacyTenseAnswer(raw){")>=0
  ?js.indexOf("function groupLegacyTenseAnswer(raw){")
  :js.indexOf("function robotAnswerContent(raw){");
const last=js.indexOf("function render(rows,pending",first);
assert.ok(first>0&&last>first);
const extracted=js.slice(first,last);
assert.doesNotMatch(extracted,/\.innerHTML\b/);
function make(tag,text,cls){
  return {tag,className:cls||"",textContent:text===undefined?"":String(text),
    children:[],append(...nodes){this.children.push(...nodes);}};
}
const ctx={make};
vm.runInNewContext(extracted+"\nthis.present = robotAnswerContent;",ctx);
const content=[
  "5 từ vựng:","","1. **avoid** /əˈvɔɪd/ — tránh",
  "2. **safety** /ˈseɪfti/ — sự an toàn",
  "3. **skill** /skɪl/ — kĩ năng",
  "4. **eco-friendly** — thân thiện với môi trường",
  "5. **fume** /fjum/ — khói",
  "","Ghi chú: Một số nghĩa đã được đối chiếu từ ảnh PDF gốc.",
  "Nguồn:","- Global Success, lớp 7, tập 1, trang PDF 138, 140, 141."
].join("\n");
const output=ctx.present(content);
assert.equal(output.tag,"div");
assert.ok(output.className.split(" ").includes("rb-msg-text"));
const lineText=line=>line.children.map(node=>node.textContent).join("");
const rendered=output.children.map(lineText).join("\n");
assert.match(rendered,/1\. avoid \/əˈvɔɪd\/ — tránh/u);
assert.match(rendered,/5\. fume \/fjum\/ — khói/u);
assert.match(rendered,/Nguồn:\n- Global Success/u);
assert.doesNotMatch(rendered,/\*\*/u);
const firstWord=output.children.find(line=>lineText(line).includes("1. avoid"));
assert.ok(firstWord.children.some(part=>part.className==="rb-chat-bold"&&part.textContent==="avoid"));
assert.ok(output.children.some(line=>line.className.includes("rb-chat-gap")));
const attack=content.replace("tránh",'<img src=x onerror=alert(1)>');
assert.match(ctx.present(attack).children.map(lineText).join("\n"),/<img src=x onerror=alert\(1\)>/u);
assert.equal(ctx.present("Bài học chưa có nguồn").children.map(lineText).join(""),"Bài học chưa có nguồn");
console.log("ROBOT_CLASSIC_CHAT_BOLD_AND_SPACED_SAFE");

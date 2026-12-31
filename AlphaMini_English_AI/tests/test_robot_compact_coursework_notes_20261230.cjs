const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const s=fs.readFileSync("src/web/static/js/robot-chat.js","utf8");
const i=s.indexOf("function robotOmitUnavailableSections("),j=s.indexOf("function robotWorkspaceMarkdown(",i);
const ctx={};vm.runInNewContext(s.slice(i,j)+"\nthis.clean=robotOmitUnavailableSections;",ctx);
const input=["### Bài 1 – Chọn đáp án","*Unit 2 · PDF trang 21*","**Câu 1.** We helped the farmers herd cattle / poultry.","**Bài 1 · PDF trang 21**","**Đáp án suy ra từ nguồn sách:**","- Câu 1: cattle","Lời giải biên soạn từ câu hỏi và lựa chọn/cụm từ gợi ý của bài, áp dụng ngữ pháp hoặc nghĩa từ theo ngữ cảnh. Câu tương đương đúng nghĩa cũng có thể được chấp nhận.","*Căn cứ: trang PDF 21.*","*Không phải đáp án chính thức của nhà xuất bản.*","**Phạm vi bài tập:** 8/8 bài văn bản đủ căn cứ hiển thị.","**Giới hạn:** Toàn bộ mục được nhận diện theo sách và dữ liệu đã xác minh.","**Dẫn chứng cuối phần:** PDF trang 19, 21, 27.","Lời giải biên soạn từ câu hỏi và gợi ý hiện có."].join("\n");
const out=ctx.clean(input);
assert(out.includes("### Bài 1 – Chọn đáp án (PDF trang 21)"));assert(out.includes("- Câu 1: cattle"));assert(!out.includes("Lời giải biên soạn"));assert(!out.includes("Căn cứ: trang PDF"));assert(!out.includes("Không phải đáp án chính thức"));assert(!out.includes("Phạm vi bài tập"));assert(!out.includes("Giới hạn:"));assert(!out.includes("Dẫn chứng cuối phần"));
const unrelated="**Giải thích:**\n*Căn cứ: trang PDF 19.*";assert.equal(ctx.clean(unrelated),unrelated);

const oldReview=["## Ôn tập và thực hành","### Bài 3 – Nối","*Lớp 5, tập 2 · Review*","**Cột A — Các mục cần nối**","- 1. dog","**Cột B — Các lựa chọn**","- a. chó","*Hai cột là danh sách độc lập; vị trí cùng hàng không phải đáp án.*","*Lưu ý: Một số dòng OCR chưa xác định được vai trò trong bố cục.*","*Nguồn: Global Success lớp 5, tập 2, trang PDF 62.*","*Không gán đáp án dựa vào vị trí các ô trên trang.*"].join("\n");
const cleanReview=ctx.clean(oldReview);
assert(cleanReview.includes("### Bài 3 – Nối (PDF trang 62)"),cleanReview);
assert(cleanReview.includes("- a. chó")&&!cleanReview.includes("Hai cột là danh sách")&&!cleanReview.includes("OCR")&&!cleanReview.includes("Không gán đáp án"),cleanReview);
console.log("OLD CHAT COMPACT ANSWERS AND REVIEW WITHOUT ANSWERS PASS");


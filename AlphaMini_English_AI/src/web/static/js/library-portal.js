(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const status = el("libraryStatus"), grade = el("libraryGrade");
  let books = [];
  for (let i=1;i<=12;i++) grade.add(new Option("Lớp "+i,String(i)));
  function renderBooks() {
    const tbody=el("officialBooks"); tbody.replaceChildren();
    for(const book of books.filter(b=>!grade.value||String(b.grade)===grade.value)){
      const row=document.createElement("tr");
      for(const value of [book.grade,book.volume,book.source_filename,(book.processed_pages??0)+"/"+(book.total_pages??0)]){
        const cell=document.createElement("td");cell.textContent=String(value??"—");row.append(cell);
      }tbody.append(row);
    }
  }
  grade.addEventListener("change",renderBooks);
  async function get(path){const r=await fetch(path,{cache:"no-store"});if(!r.ok)throw Error("HTTP "+r.status);return r.json()}
  Promise.all([get("/api/ontology/domains"),get("/api/chat/coverage"),get("/api/ontology/library")]).then(([domains,coverage,library])=>{
    if(!Array.isArray(domains)||!Array.isArray(coverage.slots)||!Array.isArray(library))throw Error("Dữ liệu danh mục không hợp lệ");
    for(const domain of domains){
      const card=document.createElement("div");card.className="domain-card";
      const name=document.createElement("strong");name.textContent=domain.name;
      const count=document.createElement("span");count.textContent=domain.sources+" tài liệu";
      card.append(name,count);el("domainCards").append(card);
    }
    books=coverage.slots.filter(b=>b.registered===true);renderBooks();
    const extra=el("extraBooks");
    if(!library.length)extra.textContent="Chưa có tài liệu mở rộng được kích hoạt.";
    for(const item of library){const p=document.createElement("p");p.textContent=(item.domain_name||"Thư viện")+" · "+(item.source_filename||item.filename||item.source_sha256||"Nguồn đã kích hoạt");extra.append(p)}
    status.textContent=coverage.registered_sources+" sách chính thức · "+coverage.ingested_pages+" trang đã xử lý";
  }).catch(e=>{status.textContent="Không tải được danh mục: "+e.message});
})();

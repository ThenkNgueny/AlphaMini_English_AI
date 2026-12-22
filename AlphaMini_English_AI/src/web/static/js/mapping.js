/* AlphaMini student-friendly Mapping search; advanced RDF search remains available. */
(function () {
  "use strict";
  const form = document.getElementById("contentSearchForm");
  const input = document.getElementById("contentSearchInput");
  const grade = document.getElementById("contentGrade");
  const volume = document.getElementById("contentVolume");
  const kind = document.getElementById("contentKind");
  const status = document.getElementById("contentSearchStatus");
  const button = document.getElementById("contentSearchButton");
  const section = document.getElementById("contentResultsSection");
  const list = document.getElementById("contentResults");
  const count = document.getElementById("contentResultsCount");
  const advancedForm = document.getElementById("mapForm");
  const resultCard = document.getElementById("resultCard");
  const resultCount = document.getElementById("resultCount");
  const resultBody = document.querySelector("#resultTable tbody");
  const kindSel = document.getElementById("kind");
  const ident = document.getElementById("ident");
  if (!form || !input || !section || !list) return;

  const safe = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let currentSearch = null;
  const initial=new URLSearchParams(location.search);
  for(const [el,key] of [[grade,"grade"],[volume,"volume"]]){
    const value=initial.get(key);
    if(value&&[...el.options].some(o=>o.value===value))el.value=value;
  }


  function setStatus(message, state = "") {
    if (status) {
      status.textContent = message;
      status.dataset.state = state;
    }
  }
  function resultCardFor(row) {
    const item = document.createElement("article");
    item.className = "map-result-card";
    const name = "Lớp " + row.grade + " · Tập " + row.volume + " · Trang PDF " + row.page;
    item.innerHTML =
      '<div class="map-result-head"><span>' + safe(name) + '</span>' +
      '<span class="map-result-kind">' + safe(row.content_label || row.content_type || "Nội dung") + '</span></div>' +
      '<p></p>' +
      '<details><summary>Xem nguồn dữ liệu</summary><div><strong>' + safe(row.book_title || "") +
      '</strong><code>' + safe(row.block_id || "") + '</code><code>' + safe(row.graph || "") +
      '</code></div></details>';
    item.querySelector("p").textContent = row.text || "";
    return item;
  }
  function showResults(data) {
    list.replaceChildren();
    section.hidden = false;
    const rows = Array.isArray(data.results) ? data.results : [];
    count.textContent = rows.length + " kết quả";
    if (!rows.length) {
      const empty = document.createElement("div");
      empty.className = "workbench-side-note";
      empty.textContent = "Không tìm thấy nội dung phù hợp trong các trang sách đã lưu. Thử từ ngắn hơn, đổi lớp hoặc chọn “Tất cả nội dung”.";
      list.appendChild(empty);
      setStatus("Không tìm thấy kết quả phù hợp.", "error");
      return;
    }
    const frag = document.createDocumentFragment();
    rows.forEach(row => frag.appendChild(resultCardFor(row)));
    list.appendChild(frag);
    setStatus("Đang hiển thị " + rows.length + " trích đoạn từ sách Global Success." +
      (data.partial ? " Có thể còn kết quả khác; hãy lọc theo lớp hoặc nhập cụm từ cụ thể hơn." : ""), "ok");
  }
  async function search() {
    const query = input.value.trim();
    if (query.length < 2 || query.length > 180) {
      setStatus("Nhập ít nhất 2 ký tự để tìm kiếm.", "error");
      input.focus();
      return;
    }
    if (currentSearch) currentSearch.abort();
    currentSearch = new AbortController();
    const controller = currentSearch;
    const params = new URLSearchParams({q:query,kind:kind.value,limit:"30"});
    if (grade.value) params.set("grade",grade.value);
    if (volume.value) params.set("volume",volume.value);
    button.disabled = true;
    button.textContent = "Đang tìm…";
    setStatus("Đang tìm trong các trang sách đã lưu…");
    section.hidden = false;
    count.textContent = "Đang tìm";
    list.replaceChildren();
    try {
      const resp = await fetch("/api/mapping/content-search?" + params.toString(), {
        signal:controller.signal,
        headers:{"Accept":"application/json"}
      });
      const data = await resp.json();
      if (!resp.ok) {
        const reason = typeof data.detail === "string" ? data.detail : "Không thể tìm kiếm.";
        throw new Error(reason);
      }
      showResults(data);
    } catch (error) {
      if (error.name === "AbortError") return;
      setStatus("Có lỗi: " + error.message, "error");
      count.textContent = "Không có kết quả";
    } finally {
      if (currentSearch === controller) {
        currentSearch = null;
        button.disabled = false;
        button.textContent = "⌕ Tìm trong sách";
      }
    }
  }
  form.addEventListener("submit", event => {
    event.preventDefault();
    search();
  });
  document.querySelectorAll("[data-search-term]").forEach(chip => {
    chip.addEventListener("click", () => {
      input.value = chip.dataset.searchTerm || "";
      form.requestSubmit();
    });
  });

  // Preserve the legacy technical RDF path under an optional disclosure.
  if (advancedForm && kindSel && ident && resultBody) {
    advancedForm.addEventListener("submit", async event => {
      event.preventDefault();
      const identifier = ident.value.trim();
      if (!identifier) return;
      resultCard.style.display = "";
      resultCount.textContent = "Đang tìm…";
      resultBody.replaceChildren();
      const params = new URLSearchParams({kind:kindSel.value,identifier});
      try {
        const response = await fetch("/api/mapping/search?" + params.toString());
        const data = await response.json();
        if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Không thể truy vấn RDF.");
        const rows = Array.isArray(data.rows) ? data.rows : [];
        resultCount.textContent = String(rows.length);
        if (!rows.length) {
          const tr = document.createElement("tr");
          const td = document.createElement("td");
          td.colSpan = 3;
          td.textContent = "Không có quan hệ RDF phù hợp.";
          tr.appendChild(td);
          resultBody.appendChild(tr);
        }
        for (const row of rows) {
          const tr = document.createElement("tr");
          for (const key of ["subject","predicate","object"]) {
            const td = document.createElement("td");
            td.className = "code";
            td.textContent = String(row[key] ?? "");
            tr.appendChild(td);
          }
          resultBody.appendChild(tr);
        }
      } catch (error) {
        resultCount.textContent = "Lỗi";
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 3;
        td.textContent = error.message;
        tr.appendChild(td);
        resultBody.replaceChildren(tr);
      }
    });
  }
})();
(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const status = el("libraryStatus");
  const grade = el("libraryGrade");
  const domainBox = el("domainCards");
  const tbody = el("officialBooks");
  const extra = el("extraBooks");
  if (!status || !grade || !tbody) return;

  const TWO_VOL_GRADES = new Set([3, 4, 5, 6]);
  let books = [];
  for (let i = 1; i <= 12; i++) grade.add(new Option("Lớp " + i, String(i)));

  function volumeLabel(book) {
    const g = Number(book.grade);
    const v = Number(book.volume || 1);
    return TWO_VOL_GRADES.has(g) ? "Tập " + v : "Cả năm";
  }

  function bookTitle(book) {
    const g = Number(book.grade);
    const v = volumeLabel(book);
    return "Tiếng Anh " + g + " · " + v + " (Global Success)";
  }

  function statusBadge(book) {
    const span = document.createElement("span");
    const proc = Number(book.processed_pages ?? 0);
    const total = Number(book.total_pages ?? 0);
    if (book.status === "SOURCE_DATASET_COMPLETE" || (total > 0 && proc >= total)) {
      span.className = "am-lib-badge is-ok";
      span.textContent = "✓ Đủ trang";
    } else if (proc > 0) {
      span.className = "am-lib-badge is-warn";
      span.textContent = "Một phần";
    } else {
      span.className = "am-lib-badge is-miss";
      span.textContent = "Chưa có";
    }
    return span;
  }

  function renderBooks() {
    tbody.replaceChildren();
    const filtered = books.filter(b => !grade.value || String(b.grade) === grade.value);
    if (!filtered.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.style.opacity = "0.72";
      td.textContent = "Chưa có sách cho bộ lọc này.";
      tr.append(td);
      tbody.append(tr);
      return;
    }
    for (const book of filtered) {
      const row = document.createElement("tr");

      const tdGrade = document.createElement("td");
      const gSpan = document.createElement("span");
      gSpan.className = "am-lib-grade";
      gSpan.textContent = "Lớp " + book.grade;
      tdGrade.append(gSpan);

      const tdVol = document.createElement("td");
      const vSpan = document.createElement("span");
      const isTwoVol = TWO_VOL_GRADES.has(Number(book.grade));
      vSpan.className = isTwoVol ? "am-lib-vol" : "am-lib-vol am-lib-vol-full";
      vSpan.textContent = volumeLabel(book);
      tdVol.append(vSpan);

      const tdBook = document.createElement("td");
      const title = document.createElement("span");
      title.className = "am-lib-book-title";
      title.textContent = bookTitle(book);
      const fname = document.createElement("span");
      fname.className = "am-lib-book-file";
      fname.textContent = String(book.source_filename ?? "");
      tdBook.append(title, fname);

      const tdProg = document.createElement("td");
      const proc = Number(book.processed_pages ?? 0);
      const total = Number(book.total_pages ?? 0);
      const pct = total > 0 ? Math.min(100, Math.round((proc / total) * 100)) : 0;
      const progWrap = document.createElement("div");
      progWrap.className = "am-lib-prog";
      const progText = document.createElement("span");
      progText.className = "am-lib-prog-text";
      progText.textContent = proc + "/" + total + " trang";
      const bar = document.createElement("div");
      bar.className = "am-lib-bar";
      const fill = document.createElement("i");
      fill.style.width = pct + "%";
      bar.append(fill);
      progWrap.append(progText, bar);
      tdProg.append(progWrap);

      const tdStatus = document.createElement("td");
      tdStatus.append(statusBadge(book));

      row.append(tdGrade, tdVol, tdBook, tdProg, tdStatus);
      tbody.append(row);
    }
  }

  grade.addEventListener("change", renderBooks);

  async function safeGet(path) {
    const r = await fetch(path, { cache: "no-store", headers: { Accept: "application/json" } });
    const raw = await r.text();
    let data = null;
    try { data = raw ? JSON.parse(raw) : null; } catch (_) { data = null; }
    if (!r.ok) {
      const msg = (data && typeof data.detail === "string") ? data.detail : "HTTP " + r.status;
      throw new Error(msg);
    }
    if (data === null) throw new Error("Dữ liệu trả về không hợp lệ.");
    return data;
  }

  Promise.allSettled([
    safeGet("/api/ontology/domains"),
    safeGet("/api/chat/coverage"),
    safeGet("/api/ontology/library"),
  ]).then(([domainsRes, coverageRes, libraryRes]) => {
    const warnings = [];

    if (domainsRes.status === "fulfilled" && Array.isArray(domainsRes.value)) {
      domainBox?.replaceChildren();
      for (const domain of domainsRes.value) {
        const card = document.createElement("div");
        card.className = "am-lib-domain-card";
        const info = document.createElement("div");
        const name = document.createElement("strong");
        name.textContent = domain.name;
        const sub = document.createElement("span");
        sub.textContent = "Nhóm học liệu đang hoạt động";
        info.append(name, sub);
        const pill = document.createElement("span");
        pill.className = "am-lib-domain-pill";
        pill.textContent = domain.sources + " sách";
        card.append(info, pill);
        domainBox?.append(card);
      }
    } else {
      warnings.push("chưa tải được nhóm học liệu");
    }

    if (coverageRes.status === "fulfilled" && Array.isArray(coverageRes.value.slots)) {
      const cov = coverageRes.value;
      books = cov.slots.filter(b => b.registered === true);
      renderBooks();
      status.textContent = cov.registered_sources + " sách chính thức · " + Number(cov.ingested_pages || 0).toLocaleString("vi-VN") + " trang đã sẵn sàng";
    } else {
      warnings.push("chưa tải được danh sách sách");
      status.textContent = "Tạm thời chưa tải được danh sách sách chính thức.";
      renderBooks();
    }

    if (extra) {
      extra.replaceChildren();
      if (libraryRes.status === "fulfilled" && Array.isArray(libraryRes.value)) {
        const lib = libraryRes.value;
        if (!lib.length) {
          const empty = document.createElement("div");
          empty.className = "am-lib-extra-empty";
          empty.textContent = "Chưa có tài liệu mở rộng nào được kích hoạt. Bạn có thể bấm “+ Thêm tài liệu PDF” ở góc trên khi cần nạp thêm sách.";
          extra.append(empty);
        } else {
          for (const item of lib) {
            const p = document.createElement("p");
            p.textContent = (item.domain_name || "Thư viện") + " · " + (item.source_filename || item.filename || item.source_sha256 || "Nguồn đã kích hoạt");
            extra.append(p);
          }
        }
      } else {
        warnings.push("chưa tải được tài liệu mở rộng");
      }
    }

    if (warnings.length && coverageRes.status === "fulfilled") {
      status.textContent += " (Lưu ý: " + warnings.join(", ") + ")";
    }
  });
})();

"""Standalone local HTML for independently reviewing 3 staged P0 OCR repairs.

Never sends data over network. Reviewer decisions are exported as CSV and must
be placed at p0_repair_human_review.csv before the staging CLI will import them.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import OUTPUT, ROOT, load
from scripts.stage_approved_ocr_p0_v1 import TEMPLATE, COLUMNS, create_template

def h(value):
    return html.escape(str(value or ""),quote=True)

def build() -> Path:
    original=load(OUTPUT/"p0_machine_repair_proposals_v1.json")
    proposals=original["proposals"]
    create_template(proposals)
    default_rows={}
    import csv
    with TEMPLATE.open(encoding="utf-8-sig",newline="") as f:
        default_rows={x["proposal_id"]:x for x in csv.DictReader(f)}
    cards=[]
    for i,p in enumerate(proposals):
        current=default_rows[p["proposal_id"]]
        img=p["pdf_image_path"].split("/")[-1]
        # Use correct path regardless of whether the preview resides in p0_gold_crops or pdf_pages.
        local_image=Path(p["pdf_image_path"]).relative_to(OUTPUT.relative_to(ROOT)).as_posix()
        pdf=f"../../canonical/s-{p['source_sha256'][:32]}/sources/original.pdf#page={p['pdf_page']}"
        original_text=p.get("before_text") or " + ".join(p.get("before_text_parts") or [])
        decision_options = (
            (["PENDING","APPROVED_CORRECTION","REJECTED","DEFERRED"]
             if p["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION" else
             ["PENDING","APPROVED_RECONSTRUCTION","REJECTED","DEFERRED"])
        )
        options="".join(
            f'<option value="{h(v)}" {"selected" if current["decision"]==v else ""}>{h(v)}</option>'
            for v in decision_options
        )
        cards.append(f'''
        <article data-id="{h(p["proposal_id"])}">
          <div class="top"><strong>{i+1}. Lớp {h(p["grade"])} – Cuốn {h(p["volume"])}, PDF trang {h(p["pdf_page"])}</strong>
            <span>{h(p["kind"])}</span></div>
          <p><b>Source SHA</b>: <code>{h(p["source_sha256"])}</code></p>
          <p><b>Block IDs</b>: <code>{h(" | ".join(p["source_block_ids"]))}</code></p>
          <p><b>OCR hiện tại:</b> {h(original_text)}</p>
          <p><b>Đề xuất dựa trên ảnh PDF:</b> <strong>{h(p["proposed_text"])}</strong></p>
          <p class="warn">Kết quả máy đề xuất; chỉ phê duyệt nếu tự đối chiếu bản in và tất cả block.</p>
          <a href="{h(pdf)}" target="_blank">Mở PDF gốc đúng trang</a> ·
          <a href="{h(local_image)}" target="_blank">Mở ảnh bằng chứng</a>
          <img loading="lazy" src="{h(local_image)}" alt="Ảnh lấy từ PDF gốc">
          <label>Quyết định
            <select data-field="decision">{options}</select>
          </label>
          <label>Văn bản chép đúng từ PDF (không tự nhập nếu chưa kiểm)
            <input data-field="reference_text_from_pdf"
              value="{h(current.get("reference_text_from_pdf", ""))}"
              placeholder="Chép chính xác văn bản trên PDF"/>
          </label>
          <label>Ghi chú so sánh (tối thiểu 22 ký tự)
            <textarea data-field="review_note" rows="3">{h(current.get("review_note",""))}</textarea>
          </label>
          <div class="checks">
            <label><input type="checkbox" data-field="pdf_sha_checked"
              {"checked" if current.get("pdf_sha_checked")=="true" else ""}/> Đã mở PDF đúng SHA</label>
            <label><input type="checkbox" data-field="pdf_printed_text_checked"
              {"checked" if current.get("pdf_printed_text_checked")=="true" else ""}/> Đã so sánh chữ trên bản in</label>
            <label><input type="checkbox" data-field="pdf_layout_checked"
              {"checked" if current.get("pdf_layout_checked")=="true" else ""}/> Đã kiểm tra ngữ cảnh/thứ tự đọc</label>
            <label><input type="checkbox" data-field="independent_reviewer_attestation"
              {"checked" if current.get("independent_reviewer_attestation")=="true" else ""}/> Tôi xác nhận tự kiểm tra PDF, không phê duyệt theo kết quả AI</label>
          </div>
        </article>''')
    metadata=[]
    for p in proposals:
        r=default_rows[p["proposal_id"]]
        metadata.append({k:r[k] for k in COLUMNS if k not in (
            "decision","reviewer_name","pdf_sha_checked","pdf_printed_text_checked",
            "pdf_layout_checked","reference_text_from_pdf","review_note",
            "reviewed_on","independent_reviewer_attestation"
        )})
    meta=json.dumps(metadata,ensure_ascii=False).replace("<","\\u003c").replace(">","\\u003e")
    cols=json.dumps(list(COLUMNS))
    out=OUTPUT/"p0_repair_review_offline.html"
    page=f'''<!doctype html><html lang="vi"><head><meta charset="utf-8">
      <title>P0 – xác minh OCR trước khi sửa dữ liệu</title>
      <meta name="viewport" content="width=device-width, initial-scale=1"/>
      <style>
        body{{font:15px/1.5 system-ui,sans-serif;background:#f5f6f8;color:#1b2430;margin:0}}
        header{{background:#fff;padding:20px 24px;border-bottom:1px solid #ccd}}
        main{{max-width:1020px;margin:18px auto;display:grid;gap:20px;padding:0 14px}}
        article{{background:#fff;border:1px solid #d2d9df;border-radius:11px;padding:18px}}
        .top{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:12px}}
        .top span{{font-size:12px;color:#566}}
        article img{{max-width:96%;max-height:460px;display:block;margin:15px auto;object-fit:contain}}
        code{{overflow-wrap:anywhere;font-size:12px}}
        label{{display:block;margin-top:10px}}
        input:not([type=checkbox]),textarea,select{{box-sizing:border-box;width:100%;padding:9px;
          border:1px solid #aab8c4;border-radius:6px;font:inherit}}
        .checks{{display:grid;gap:5px;margin-top:12px}}
        .checks label{{display:flex;align-items:flex-start;gap:8px;margin:0}}
        .warn{{border-left:3px solid #aa6c10;background:#fff5dc;padding:10px}}
        button{{background:#0c4d83;color:white;border:0;border-radius:8px;padding:12px 16px;cursor:pointer}}
        button:hover{{background:#08609f}}
        .bar{{background:#fff;padding:14px;border:1px solid #ccd;border-radius:10px;position:sticky;bottom:0;z-index:1}}
      </style></head><body><header>
      <h1>Rà soát 3 đề xuất OCR ưu tiên (P0)</h1>
      <p>Mở tệp này trực tiếp trên máy, không cần localhost hoặc Internet. Chỉ sửa bằng chứng
      được bạn đối chiếu trên PDF; bỏ trống trường nếu chưa chắc chắn.</p>
      <p>Các đề xuất <b>chưa áp dụng</b> lên Dataset/KB/Gold. Tải CSV rồi lưu thành
      <code>data/reports/ocr_acceptance_v1/p0_repair_human_review.csv</code>, sau đó chạy
      <code>python -m scripts.stage_approved_ocr_p0_v1</code>.</p>
      <label>Họ tên người duyệt độc lập
        <input id="name" placeholder="Họ tên thực của người đối chiếu PDF"/>
      </label>
      <label>Ngày duyệt (YYYY-MM-DD)
        <input id="date" type="date"/>
      </label>
      </header><main>{''.join(cards)}
      <div class="bar"><button id="export" type="button">Tải CSV quyết định kiểm tra</button>
        <p id="message">Không có thao tác tự duyệt. Dữ liệu chỉ được lưu khi tải CSV.</p>
      </div></main>
      <script>
      const META={meta};
      const COLS={cols};
      function escapeCSV(value){{
        let s=String(value==null?"":value);
        // Prevent spreadsheet formula execution in human-entered free text.
        if(/^[=+@-]/.test(s))s="'"+s;
        return '"'+s.replace(/"/g,'""')+'"';
      }}
      document.querySelector('#export').addEventListener('click',()=>{{
        const name=document.querySelector('#name').value.trim();
        const day=document.querySelector('#date').value;
        const sections=[...document.querySelectorAll('article[data-id]')];
        let rows=[], failures=[];
        sections.forEach((node,i)=>{{
          let values={{...META[i]}};
          const select=node.querySelector('[data-field="decision"]');
          const approved=select.value.startsWith("APPROVED_");
          values.decision=select.value;
          values.reviewer_name=approved?name:"";
          values.reviewed_on=approved?day:"";
          for(const field of ["pdf_sha_checked","pdf_printed_text_checked",
            "pdf_layout_checked","independent_reviewer_attestation"]){{
              values[field]=node.querySelector('[data-field="'+field+'"]').checked?"true":"false";
          }}
          for(const field of ["reference_text_from_pdf","review_note"]){{
              values[field]=node.querySelector('[data-field="'+field+'"]').value.trim();
          }}
          if(approved && (name.length<4||!day||values.review_note.length<22||
                values.reference_text_from_pdf!==values.proposed_text||
                !["pdf_sha_checked","pdf_printed_text_checked","pdf_layout_checked",
                  "independent_reviewer_attestation"].every(x=>values[x]==="true"))){{
            failures.push(values.proposal_id);
          }}
          rows.push(values);
        }});
        const message=document.querySelector('#message');
        if(failures.length){{
          message.textContent="Chưa đủ thông tin người duyệt và PDF cho: "+failures.join(", ");
          message.style.color="#a11";return;
        }}
        const csv=[COLS.map(escapeCSV).join(','), ...rows.map(r=>COLS.map(k=>escapeCSV(r[k])).join(','))].join('\\r\\n');
        const blob=new Blob(['\\ufeff',csv],{{type:'text/csv;charset=utf-8;'}});
        const link=document.createElement('a');const url=URL.createObjectURL(blob);
        link.href=url;link.download='p0_repair_human_review.csv';document.body.appendChild(link);
        link.click();link.remove();URL.revokeObjectURL(url);
        message.textContent="Đã tạo bản tải xuống CSV; hãy đặt đúng đường dẫn và chạy kiểm tra.";
        message.style.color="#185a29";
      }});
      </script></body></html>'''
    out.write_text(page,encoding="utf8")
    return out

def main():
    p=build()
    print(json.dumps({"status":"OFFLINE_REVIEW_UI_CREATED_NOT_APPROVED",
                      "file":str(p.relative_to(ROOT)),
                      "review_records":3,"no_web_server":True},
                     ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()

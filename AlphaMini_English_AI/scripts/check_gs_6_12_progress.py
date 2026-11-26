"""Read-only progress of actual Grade6-12 PDF ingestion in the local workspace."""
import json
from pathlib import Path

ROOT=Path("data/reports/global_success_6_12_ingestion")
books=[(6,1),(6,2),*((grade,1) for grade in range(7,13))]
for grade,vol in books:
    path=ROOT/f"g{grade:02d}-v{vol}.json"
    if not path.is_file():
        print(f"G{grade:02d} V{vol}: WAITING")
        continue
    item=json.loads(path.read_text("utf-8"))
    current=item.get("last_processed_page") or item.get("processed_pages") or 0
    total=item.get("total_pdf_pages") or 0
    status=item.get("status") or "UNKNOWN"
    triple=item.get("rdf_triples")
    message=(item.get("error") or "")[:115]
    print(f"G{grade:02d} V{vol}: {current:>3}/{total:<3} pages | "
          f"{status:<27} | RDF={triple or '-'} | {message}")
final=Path("data/reports/global_success_6_12_integration_20261118.json")
if final.is_file():
    result=json.loads(final.read_text("utf-8"))
    print("\nMERGED KNOWLEDGE BASE:",result.get("status"))
    print("VERIFIED OLD+NEW SOURCES:",result.get("source_datasets"))
    print("LINKING:",result.get("lexical_summary",{}))
    print("BACKUP:",result.get("backup_directory"))
else:
    print("\nMERGED KNOWLEDGE BASE: NOT YET FINALIZED")

"""Runner cho TTL contract — dùng bởi CLI + test.

Quyết định M03-T01 (user, 2026-11-08):
    "TTL là nguồn dữ liệu chuẩn. Emitter có nhiệm vụ kiểm tra tính
     đồng bộ."

Nên script này kiểm tra **hai** thứ:

1. **Contract** — các invariant mà file TTL đã commit phải giữ
   (``src.ontology.ttl_contract``).
2. **Drift** — emitter (``scripts/emit_tbox.py`` / ``scripts/emit_shapes.py``)
   còn khớp với TTL không.  Drift **không** làm fail script: TTL là nguồn
   sự thật, emitter là bản cũ — nhưng drift phải **được nhìn thấy**.

Usage:
    env -u PYTHONPATH .venv/Scripts/python.exe tools/check_ttl_contract.py [--fast]
    env -u PYTHONPATH .venv/Scripts/python.exe tools/check_ttl_contract.py --json
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph  # noqa: E402

from src.ontology.ttl_contract import (  # noqa: E402
    check_ttl_contract,
    shapes_drift,
    tbox_drift,
)


def _emitter_graph(module_name: str, render_name: str) -> Graph | None:
    """Chạy emitter và parse output thành graph (None nếu lỗi)."""
    try:
        import importlib

        module = importlib.import_module(module_name)
    except Exception as exc:  # pragma: no cover - defensive
        print(f"  (không import được {module_name}: {exc})")
        return None
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            text = getattr(module, render_name)()
    except Exception as exc:  # pragma: no cover - defensive
        print(f"  (emitter {module_name} lỗi: {exc})")
        return None
    g = Graph()
    try:
        g.parse(data=text, format="turtle")
    except Exception as exc:
        print(f"  (output của {module_name} không parse được: {exc})")
        return None
    return g


def _print_drift(title: str, drift: dict[str, object]) -> None:
    print()
    print(f"  --- {title} ---")
    for k, v in drift.items():
        if isinstance(v, list) and not v:
            continue
        print(f"    {k:<34} {v}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Kiểm tra contract của ontology đã commit.")
    ap.add_argument(
        "--fast",
        action="store_true",
        help="Bỏ qua C6/C7 runtime (không chạy pipeline thật).",
    )
    ap.add_argument("--json", action="store_true", help="Xuất JSON.")
    ap.add_argument(
        "--no-drift",
        action="store_true",
        help="Bỏ qua phần so sánh emitter với TTL.",
    )
    args = ap.parse_args()

    report = check_ttl_contract(check_runtime=not args.fast)

    drift: dict[str, object] = {}
    if not args.no_drift:
        gen_tbox = _emitter_graph("scripts.emit_tbox", "render_tbox")
        gen_shapes = _emitter_graph("scripts.emit_shapes", "render_shapes")
        committed_tbox = Graph()
        committed_tbox.parse(ROOT / "ontology" / "education.ttl", format="turtle")
        committed_shapes = Graph()
        committed_shapes.parse(
            ROOT / "ontology" / "education_shapes.ttl", format="turtle"
        )
        if gen_tbox is not None:
            drift["tbox"] = tbox_drift(gen_tbox, committed_tbox)
        if gen_shapes is not None:
            drift["shapes"] = shapes_drift(gen_shapes, committed_shapes)

    if args.json:
        payload = report.to_dict()
        payload["emitter_drift"] = drift
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if report.ok else 1

    print("=" * 70)
    print("TTL CONTRACT — ontology/education.ttl + education_shapes.ttl")
    print("=" * 70)
    for k, v in report.stats.items():
        print(f"  {k:<28} {v}")
    print()
    if report.ok:
        print("  OK — không có vi phạm.")
    else:
        print(f"  {len(report.violations)} VIOLATION(S):")
        for v in report.violations:
            print(f"   {v}")

    if report.advisories:
        print()
        print(f"  {len(report.advisories)} ADVISORY (không làm fail):")
        for a in report.advisories[:12]:
            print(f"   {a}")
        if len(report.advisories) > 12:
            print(f"   … và {len(report.advisories) - 12} mục nữa")

    for title, data in drift.items():
        _print_drift(f"EMITTER DRIFT — {title}", data)  # type: ignore[arg-type]

    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

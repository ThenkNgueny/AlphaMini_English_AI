"""Verify the ONLY authoritative ontology Turtle pair, without publishing or emitting alternatives."""
from __future__ import annotations
import argparse
from pathlib import Path

from src.ontology.ttl_contract import check_ttl_contract
from src.ontology.loader import load_bundle


def verify_ontology(base_dir: Path = Path("ontology"), *, check_runtime: bool = False) -> dict:
    """Fail closed when the canonical schema is inconsistent. Never write TTL/Fuseki."""
    root = Path(base_dir)
    allowed_ttl = {"education.ttl", "education_shapes.ttl"}
    duplicates = sorted(p.name for p in root.glob("*.ttl") if p.name not in allowed_ttl)
    if duplicates:
        raise RuntimeError(
            "Duplicate/legacy ontology Turtle files found; only canonical "
            "OWL and SHACL pair allowed: " + ", ".join(duplicates)
        )
    report = check_ttl_contract(base_dir=root, check_runtime=check_runtime)
    if not report.ok:
        raise ValueError("Ontology contract failed: " +
                         "; ".join(str(v) for v in report.violations))
    bundle = load_bundle(root)
    return {
        "ontology_triples": len(bundle.ontology),
        "shacl_triples": len(bundle.shapes),
        "files": [str(root / "education.ttl"), str(root / "education_shapes.ttl")],
        "contract_ok": True,
    }


def main():
    p = argparse.ArgumentParser(description="Check the single canonical OWL/SHACL pair")
    p.add_argument("--source", type=Path, default=Path("ontology"))
    p.add_argument("--runtime", action="store_true", help="Also inspect actual Dataset RDF predicates")
    args = p.parse_args()
    print(verify_ontology(args.source, check_runtime=args.runtime))


if __name__ == "__main__":
    main()

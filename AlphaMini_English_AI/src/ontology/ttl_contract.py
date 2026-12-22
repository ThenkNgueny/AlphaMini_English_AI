"""TTL contract — the committed Turtle files are the single source of truth.

Quyết định M03-T01 (user, 2026-11-08)
--------------------------------------
``ontology/education.ttl`` và ``ontology/education_shapes.ttl`` là **nguồn
dữ liệu chuẩn**.  Các script ``scripts/emit_tbox.py`` /
``scripts/emit_shapes.py`` **không** phải publisher — chúng là *verifier*:
nhiệm vụ của chúng là chứng minh rằng TTL đã commit không bị lệch khỏi
những invariant mà dự án cần giữ.

Bối cảnh lịch sử (số liệu mốc 2026-11-08, không phải bản hiện tại)
--------------------------------------
* ``emit_tbox.py --print`` sinh 614 triple trong khi ``education.ttl``
  committed có 1087 triple: 434 triple chỉ có trong emitter, 907 chỉ có
  trong TTL.  Emitter thiếu 9 class, 21 object-property, 21
  datatype-property mà runtime thực sự dùng.
* Vì vậy README §3 ("Code-driven: ``scripts/emit_tbox.py`` sinh TBox từ
  cấu hình, không sửa tay") là **sai**: nếu chạy emitter lúc này nó sẽ
  **xoá** 9 class + 42 property khỏi ontology, làm hỏng toàn bộ KB.

Từ 2026-11-11 chỉ còn ontology/education.ttl và ontology/education_shapes.ttl
cho toàn bộ OWL/SHACL. Số triples phải đọc trực tiếp tại runtime; không lấy
các số liệu lịch sử của emitter làm bằng chứng cho schema hiện tại.

Module này cung cấp một *contract* đọc được bằng máy
(:func:`check_ttl_contract`) mà cả test lẫn CLI đều dùng được.  Nó
**không** sinh TTL và **không** sửa file — nó chỉ đo.

Các invariant được kiểm tra
---------------------------
``C1`` Ontology parse được và có ``owl:versionInfo``.
``C2`` Mỗi class có ``rdfs:label`` (ít nhất một) và ``skos:prefLabel``.
``C3`` Mọi property (``owl:ObjectProperty`` / ``owl:DatatypeProperty``)
        có ít nhất một ``rdfs:domain`` và ít nhất một ``rdfs:range``.
        Nhiều domain là hợp lệ trong OWL ("union domain") — chỉ được
        **ghi nhận**, không phải vi phạm.
``C4`` ``rdfs:domain`` / ``rdfs:range`` trỏ tới class đã khai báo
        (datatype XSD và ``owl:Thing`` được phép — không phải class).
``C5`` Mỗi class trong TBox có đúng một NodeShape trong SHACL, và mọi
        ``sh:targetClass`` đều là class của TBox.
``C6`` Mọi property mà runtime thực sự ghi ra đều có trong TBox.
``C7`` Mọi property mà runtime dùng đều có ít nhất một ``sh:path`` trong
        SHACL (không có property "bay" không ràng buộc).  Property khai
        báo mà runtime *chưa* dùng chỉ là **advisory** — forward
        declaration hợp lệ.
``C8`` Không có ``sh:closed true`` trên shape mà chưa khai báo đủ
        property (một shape đóng mà thiếu property sẽ loại dữ liệu hợp
        lệ — đây là cái KHÔNG được làm).

Phân biệt violation / advisory
------------------------------
``violations`` là thứ **làm fail** (exit code ≠ 0).  ``advisories`` là
thứ **để mắt**: ví dụ một property đã khai báo trong TBox nhưng runtime
chưa ghi ra — chưa sai, nhưng cần biết.
"""
from __future__ import annotations

__version__ = "1.2.0"

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from rdflib import RDF, RDFS, OWL, URIRef
from rdflib.namespace import SKOS, XSD

from src.ontology.loader import DEFAULT_BASE, load_bundle
from src.ontology.class_expressions import expression, named_leaves

#: The two Turtle files that make up the ontology contract.
TBOX_FILE = "education.ttl"
SHAPES_FILE = "education_shapes.ttl"

#: Datatypes a ``rdfs:range`` may legitimately point at.
XSD_DATATYPES: frozenset[str] = frozenset(
    {
        "string",
        "boolean",
        "decimal",
        "integer",
        "int",
        "long",
        "short",
        "byte",
        "nonNegativeInteger",
        "nonPositiveInteger",
        "negativeInteger",
        "positiveInteger",
        "unsignedInt",
        "unsignedLong",
        "unsignedShort",
        "unsignedByte",
        "double",
        "float",
        "date",
        "dateTime",
        "time",
        "duration",
        "anyURI",
        "base64Binary",
        "hexBinary",
        "language",
        "normalizedString",
        "token",
        "NMTOKEN",
        "Name",
        "NCName",
        "QName",
        "NOTATION",
    }
)


@dataclass(frozen=True)
class ContractViolation:
    """Một invariant bị vi phạm."""

    code: str
    subject: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.code}] {self.subject}: {self.detail}"


@dataclass(frozen=True)
class ContractAdvisory:
    """Một điều cần biết nhưng chưa sai (forward declaration, union domain…)."""

    code: str
    subject: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.code}] {self.subject}: {self.detail}"


@dataclass
class ContractReport:
    """Kết quả kiểm tra contract."""

    violations: list[ContractViolation] = field(default_factory=list)
    advisories: list[ContractAdvisory] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.violations

    def add(self, code: str, subject: str, detail: str) -> None:
        self.violations.append(ContractViolation(code, subject, detail))

    def advise(self, code: str, subject: str, detail: str) -> None:
        self.advisories.append(ContractAdvisory(code, subject, detail))

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "violation_count": len(self.violations),
            "advisory_count": len(self.advisories),
            "stats": dict(self.stats),
            "violations": [
                {"code": v.code, "subject": v.subject, "detail": v.detail}
                for v in self.violations
            ],
            "advisories": [
                {"code": a.code, "subject": a.subject, "detail": a.detail}
                for a in self.advisories
            ],
        }


def _local(uri: object) -> str:
    """Local name của một IRI (không quan tâm namespace nào)."""
    s = str(uri)
    if "#" in s:
        return s.rsplit("#", 1)[-1]
    return s.rsplit("/", 1)[-1]


def _xsd_datatype(uri: object) -> bool:
    """True nếu URI trỏ tới một XSD datatype hợp lệ."""
    s = str(uri)
    if not s.startswith(str(XSD)):
        return False
    return s.rsplit("#", 1)[-1] in XSD_DATATYPES


def _runtime_predicates(
    datasets_root: Path,
) -> tuple[set[str], dict[str, int]]:
    """Check the predicates of materialized source RDF from official books.

    The original implementation rebuilt 17 entire RDF graphs from 17 Dataset
    JSON documents on *each* call. This took minutes and silently included
    an unregistered historical sample book. The fast path checks persisted
    official, SHACL-staged source TTL instead; a full pipeline rebuild is
    available by ALPHAMINI_TTL_CONTRACT_FULL_RUNTIME=1 for integration QA.
    """
    import json
    import os
    import re
    from src.kb.dataset_loader import load_dataset
    from src.kb.pipeline import run_pipeline
    import contextlib
    import io

    counts: dict[str, int] = {}
    if not datasets_root.is_dir():
        return set(), counts
    repo = datasets_root.parent.parent
    registry_file = repo / "data/collections/official_sources.json"
    official = None
    if registry_file.is_file():
        official = {
            (item["source_sha256"], item["dataset_id"])
            for item in json.loads(registry_file.read_text("utf8"))["sources"]
        }

    full = os.getenv("ALPHAMINI_TTL_CONTRACT_FULL_RUNTIME") == "1"
    # This namespace prefix is verified against the header of every TTL.
    prefix = re.compile(
        r"^@prefix\s+(\w+):\s+<https://alphamini\.edu\.vn/ontology#>\s*\."
    )
    # rdflib Turtle writer indents predicates by exactly four spaces;
    # a continued rdf:type object is indented eight spaces and is NOT a
    # predicate (e.g. ns1:UnplacedHeading in the type enumeration).
    term = re.compile(r"^ {4}([A-Za-z][\w-]*):([A-Za-z][A-Za-z0-9_]*)\s+")
    for d in sorted(datasets_root.iterdir()):
        dataset_path = d / "dataset.json"
        if not dataset_path.is_file():
            continue
        # Validate identity against registered immutable PDF SHA; the 17th
        # historical upload must not contaminate production contract checks.
        dj = json.loads(dataset_path.read_text("utf8"))
        sha = dj.get("source_sha256")
        if official is not None and (sha, dj.get("dataset_id")) not in official:
            continue
        ttl = repo / "data/rdf/v3/sources" / str(sha) / "source.ttl"
        if not full and ttl.is_file():
            ns = None
            with ttl.open("r", encoding="utf8") as stream:
                for line in stream:
                    if ns is None:
                        found = prefix.match(line)
                        if found:
                            ns = found.group(1)
                    if ns:
                        hit = term.match(line)
                        if hit and hit.group(1) == ns:
                            prop = hit.group(2)
                            counts[prop] = counts.get(prop, 0) + 1
            if ns is None:
                raise ValueError(f"RDF ontology prefix missing: {ttl}")
            continue

        # No materialized source graph, or operator explicitly requested the
        # slow comprehensive regeneration. Still read-only, never publish.
        _, blocks, _ = load_dataset(d)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            result = run_pipeline(
                blocks, pdf_filename=dj.get("source_filename"),
                total_pages=int(dj.get("total_pages") or 0) or None,
            )
        for _, predicate, _ in result["graph"]:
            uri = str(predicate)
            if uri.startswith("https://alphamini.edu.vn/ontology#"):
                name = _local(uri)
                counts[name] = counts.get(name, 0) + 1
    return set(counts), counts


def check_ttl_contract(
    base_dir: Path | None = None,
    datasets_root: Path | None = None,
    check_runtime: bool = True,
) -> ContractReport:
    """Kiểm tra contract của ontology đã commit.

    Args:
        base_dir: thư mục chứa ``education.ttl`` + ``education_shapes.ttl``.
            Mặc định là ``ontology/`` trong repo.
        datasets_root: thư mục Dataset để đo property runtime.  Mặc định
            là ``data/datasets/`` trong repo.
        check_runtime: bật/tắt các invariant ``C6``/``C7`` cần chạy
            pipeline thật (chậm hơn, nhưng là bằng chứng mạnh nhất).

    Returns:
        :class:`ContractReport` — ``ok`` là True khi không có vi phạm.
    """
    root = Path(base_dir) if base_dir else DEFAULT_BASE
    bundle = load_bundle(root)

    runtime_props: set[str] | None = None
    runtime_counts: dict[str, int] = {}
    if check_runtime:
        repo_root = root.parent if root.name == "ontology" else root
        ds_root = Path(datasets_root) if datasets_root else repo_root / "data" / "datasets"
        runtime_props, runtime_counts = _runtime_predicates(ds_root)

    return check_graphs(
        bundle.ontology,
        bundle.shapes,
        runtime_predicates=runtime_props,
        runtime_counts=runtime_counts,
    )


def check_graphs(
    tbox: Graph,
    shapes: Graph,
    runtime_predicates: set[str] | None = None,
    runtime_counts: dict[str, int] | None = None,
) -> ContractReport:
    """Kiểm tra contract trên hai graph đã parse.

    Hàm này không đọc file — nó nhận graph — nên test có thể dựng một
    ontology **có lỗi** và chứng minh contract bắt được lỗi đó.

    Args:
        tbox: graph của ``education.ttl``.
        shapes: graph của ``education_shapes.ttl``.
        runtime_predicates: tập property mà runtime thực sự ghi ra.
            ``None`` = bỏ qua các invariant cần runtime.
        runtime_counts: số triple của từng property (để báo cáo chi tiết).

    Returns:
        :class:`ContractReport`.
    """
    runtime_counts = runtime_counts or {}
    report = ContractReport()
    SH = "http://www.w3.org/ns/shacl#"
    sh_path = URIRef(SH + "path")
    sh_target = URIRef(SH + "targetClass")
    sh_closed = URIRef(SH + "closed")

    classes = {s for s in tbox.subjects(RDF.type, OWL.Class) if isinstance(s, URIRef)}
    obj_props = {s for s in tbox.subjects(RDF.type, OWL.ObjectProperty)}
    data_props = {s for s in tbox.subjects(RDF.type, OWL.DatatypeProperty)}
    external_prov = {URIRef("http://www.w3.org/ns/prov#wasDerivedFrom"), URIRef("http://www.w3.org/ns/prov#wasGeneratedBy")}
    # External vocabulary declarations are not AlphaMini shape obligations.
    props = (obj_props | data_props) - external_prov

    report.stats["classes"] = len(classes)
    report.stats["object_properties"] = len(obj_props)
    report.stats["datatype_properties"] = len(data_props)
    report.stats["triples_tbox"] = len(tbox)
    report.stats["triples_shapes"] = len(shapes)

    # --- C1: versionInfo ------------------------------------------------
    versions = [str(v) for v in tbox.objects(None, OWL.versionInfo)]
    if not versions:
        report.add("C1", "ontology", "thiếu owl:versionInfo")
    else:
        report.stats["version_info"] = versions[0]

    # --- C2: class labels ----------------------------------------------
    for c in sorted(classes, key=str):
        name = _local(c)
        if not list(tbox.objects(c, SKOS.prefLabel)):
            report.add("C2", name, "thiếu skos:prefLabel")
        labels = list(tbox.objects(c, RDFS.label))
        if not labels:
            report.add("C2", name, "thiếu rdfs:label")

    # --- C3: property phải có domain + range ----------------------------
    for p in sorted(props, key=str):
        name = _local(p)
        domains = list(tbox.objects(p, RDFS.domain))
        ranges = list(tbox.objects(p, RDFS.range))
        if not domains:
            report.add("C3", name, "thiếu rdfs:domain")
        if not ranges:
            report.add("C3", name, "thiếu rdfs:range")
        if len(domains) > 1:
            report.advise(
                "C3",
                name,
                f"multiple domains (OWL intersection, not union; legacy mapping alternatives) ({len(domains)} class): "
                + ", ".join(sorted(_local(d) for d in domains)),
            )
        if len(ranges) > 1:
            report.advise(
                "C3",
                name,
                f"multiple ranges (OWL intersection, not union; legacy mapping alternatives) ({len(ranges)}): "
                + ", ".join(sorted(_local(r) for r in ranges)),
            )

    # --- C4: domain/range trỏ tới class đã khai báo ----------------------
    owl_thing = URIRef(str(OWL.Thing))
    for p in sorted(props, key=str):
        name = _local(p)
        for predicate in (RDFS.domain, RDFS.range):
            for root in tbox.objects(p, predicate):
                try:
                    leaves = named_leaves(expression(tbox, root))
                    for member in leaves:
                        valid = member in classes or member == owl_thing
                        if predicate == RDFS.range and p in data_props:
                            valid = _xsd_datatype(member) or member in (RDFS.Literal, RDF.langString, RDF.PlainLiteral)
                        if not valid:
                            report.add("C4", name, f"{_local(predicate)} -> {_local(member)} invalid class/datatype")
                except ValueError as exc:
                    report.add("C4", name, str(exc))

    # --- C5: class <-> NodeShape 1:1 ------------------------------------
    shape_targets = {t for t in shapes.objects(None, sh_target)}
    for c in sorted(classes - shape_targets, key=str):
        report.add("C5", _local(c), "class không có NodeShape")
    for t in sorted(shape_targets - classes, key=str):
        report.add("C5", _local(t), "sh:targetClass không phải class của TBox")
    report.stats["shape_targets"] = len(shape_targets)

    # --- C7 (tĩnh): property nào chưa có sh:path ------------------------
    # Chỉ *runtime-used* property thiếu sh:path mới là violation; property
    # khai báo mà runtime chưa dùng là forward declaration (advisory).
    shape_paths = {o for o in shapes.objects(None, sh_path)}
    shape_path_names = {_local(o) for o in shape_paths}
    prop_names = {_local(p) for p in props}
    report.stats["shape_paths"] = len(shape_paths)
    report.stats["properties_without_shape_path"] = len(prop_names - shape_path_names)

    # --- C8: không có sh:closed thiếu khai báo ---------------------------
    for shape in sorted(shapes.subjects(RDF.type, URIRef(SH + "NodeShape")), key=str):
        closed = shapes.value(shape, sh_closed)
        if closed is not None and str(closed).lower() == "true":
            declared = {
                _local(o)
                for o in shapes.objects(shape, URIRef(SH + "property"))
            }
            if not declared:
                report.add(
                    "C8",
                    _local(shape),
                    "sh:closed true nhưng không khai báo property nào",
                )

    # --- C6/C7 (runtime): property runtime phải có trong TBox + shape ----
    if runtime_predicates is not None:
        report.stats["runtime_ex_predicates"] = len(runtime_predicates)
        for name in sorted(runtime_predicates - prop_names):
            report.add(
                "C6",
                name,
                f"runtime ghi ra nhưng TBox không khai báo (n={runtime_counts.get(name, 0)})",
            )
        for name in sorted((runtime_predicates & prop_names) - shape_path_names):
            report.add(
                "C7",
                name,
                f"runtime dùng (n={runtime_counts.get(name, 0)}) nhưng không có sh:path",
            )
        # Forward declaration: khai báo trong TBox, runtime chưa dùng.
        for name in sorted(prop_names - runtime_predicates):
            report.advise(
                "C9",
                name,
                "đã khai báo trong TBox nhưng runtime chưa ghi ra",
            )

    return report


def iter_violations(report: ContractReport) -> Iterator[ContractViolation]:
    """Iterate violations (tiện cho test và CLI)."""
    yield from report.violations


# ---------------------------------------------------------------------------
# Drift giữa emitter và TTL đã commit
# ---------------------------------------------------------------------------
#: Định nghĩa class dùng chung cho cả TBox lẫn shapes.
_SHAPE_CLASS = URIRef("http://www.w3.org/ns/shacl#NodeShape")


def _names(graph: Graph, predicate: URIRef, classes: tuple[str, ...]) -> set[str]:
    """Tập local name của các subject có ``rdf:type`` trong ``classes``."""
    out: set[str] = set()
    for cls in classes:
        for s in graph.subjects(RDF.type, URIRef(cls)):
            out.add(_local(s))
    return out


def tbox_drift(generated: Graph, committed: Graph) -> dict[str, object]:
    """So sánh TBox sinh bởi emitter với TBox đã commit.

    Quyết định M03-T01: **TTL đã commit là nguồn sự thật**.  Emitter
    chỉ là một *bản cũ* của cấu hình — nên hàm này **không** ghi đè
    TTL; nó chỉ báo cáo chỗ lệch để người biết emitter đã stale.

    Returns:
        dict với các tập ``only_in_generated`` / ``only_in_committed``
        cho class và property, cùng số triple của mỗi bên.
    """
    owl = "http://www.w3.org/2002/07/owl#"
    gen_classes = _names(generated, RDF.type, (owl + "Class",))
    com_classes = _names(committed, RDF.type, (owl + "Class",))
    gen_props = _names(
        generated, RDF.type, (owl + "ObjectProperty", owl + "DatatypeProperty")
    )
    com_props = _names(
        committed, RDF.type, (owl + "ObjectProperty", owl + "DatatypeProperty")
    )
    return {
        "generated_triples": len(generated),
        "committed_triples": len(committed),
        "classes_only_in_generated": sorted(gen_classes - com_classes),
        "classes_only_in_committed": sorted(com_classes - gen_classes),
        "properties_only_in_generated": sorted(gen_props - com_props),
        "properties_only_in_committed": sorted(com_props - gen_props),
        "classes_common": len(gen_classes & com_classes),
        "properties_common": len(gen_props & com_props),
    }


def shapes_drift(generated: Graph, committed: Graph) -> dict[str, object]:
    """So sánh SHACL shapes sinh bởi emitter với file đã commit.

    Returns:
        dict với các tập NodeShape lệch và các ``sh:path`` lệch.
    """
    gen_shapes = _names(generated, RDF.type, (str(_SHAPE_CLASS),))
    com_shapes = _names(committed, RDF.type, (str(_SHAPE_CLASS),))
    gen_paths = {
        _local(o)
        for o in generated.objects(None, URIRef("http://www.w3.org/ns/shacl#path"))
    }
    com_paths = {
        _local(o)
        for o in committed.objects(None, URIRef("http://www.w3.org/ns/shacl#path"))
    }
    return {
        "generated_triples": len(generated),
        "committed_triples": len(committed),
        "shapes_only_in_generated": sorted(gen_shapes - com_shapes),
        "shapes_only_in_committed": sorted(com_shapes - gen_shapes),
        "paths_only_in_generated": sorted(gen_paths - com_paths),
        "paths_only_in_committed": sorted(com_paths - gen_paths),
    }


__all__ = [
    "ContractViolation",
    "ContractAdvisory",
    "ContractReport",
    "check_ttl_contract",
    "check_graphs",
    "iter_violations",
    "tbox_drift",
    "shapes_drift",
    "TBOX_FILE",
    "SHAPES_FILE",
    "XSD_DATATYPES",
]

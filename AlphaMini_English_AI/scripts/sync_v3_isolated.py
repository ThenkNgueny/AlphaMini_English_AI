"""Legacy source RDF candidate/verification helpers, NO active staging writer.

The old /AlphaminiTestV3 Dataset was retired after every graph was
verified and migrated to /AlphaminiEnglishAi. Source candidate builders
are still imported by the primary sync and regression tests. All old
staging publication attempts fail closed. This file no longer writes RDF.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, urlopen

from rdflib import Graph, Literal
from rdflib.namespace import XSD
from rdflib.compare import isomorphic

from src.kb.fuseki_client import FusekiClient
from src.kb.grade_collection_graph import build_grade_collection_graph
from src.kb.incremental_v3 import file_sha256, mapping_build_sha256
from src.ontology.shacl_validator import validate_graph
from src.kb.identity_collision_gate_v3 import validate_collision_ledger


ALLOWED_ENDPOINT_PORT=3030
ALLOWED_DATASET="AlphaminiTestV3"
CATALOGUE_URI="urn:alphamini:kb-v3:grade-catalogue"
LEXICAL_URI="urn:alphamini:kb-v3:lexical-form-links"
SOURCE_URI_PREFIX="urn:alphamini:kb-v3:source:"


def require_isolated(endpoint:str,dataset:str)->None:
    parts=urlsplit(endpoint)
    if (parts.scheme!="http" or parts.hostname not in ("127.0.0.1","localhost")
            or parts.port != ALLOWED_ENDPOINT_PORT or parts.path not in ("","/")
            or dataset!=ALLOWED_DATASET):
        raise PermissionError("Only localhost:3030 /AlphaminiTestV3 is allowed; /AlphaminiEnglishAi forbidden")


def _candidate_catalogue(cat,shapes:Graph)->tuple[str,Graph]:
    graph=build_grade_collection_graph(cat)
    verdict=validate_graph(graph,shapes_graph=shapes)
    if not verdict.conforms:
        raise ValueError("Catalogue fails OWL v3 SHACL: "+verdict.violations_text[:700])
    return CATALOGUE_URI,graph


def _candidate_source(
    child:dict, *, datasets_root:Path,rdf_root:Path,
    shape_hash:str, shapes:Graph,
)->tuple[str,Graph]|None:
    sha=child["source_sha256"]
    if not child["physical_dataset_present"]:
        return None
    dsfile=datasets_root/child["dataset_id"]/"dataset.json"
    statefile=rdf_root/sha/"state.json"
    ttlf=rdf_root/sha/"source.ttl"
    if not statefile.is_file() or not ttlf.is_file():
        return None
    state=json.loads(statefile.read_text(encoding="utf-8"))
    if (state.get("dataset_sha256")!=file_sha256(dsfile)
        or state.get("rdf_sha256")!=file_sha256(ttlf)
        or state.get("shapes_sha256")!=shape_hash
        or state.get("mapping_builder_sha256")!=mapping_build_sha256()
        or state.get("shacl_conforms") is not True
        or state.get("source_sha256")!=sha):
        return None
    validate_collision_ledger(dsfile.parent,rdf_root=rdf_root)
    graph=Graph().parse(ttlf,format="turtle")
    if len(graph)!=state.get("rdf_triples"):
        raise ValueError(f"RDF count mismatch for {sha}")
    return SOURCE_URI_PREFIX+sha,graph


def _candidate_lexical(
    *, datasets_root:Path, rdf_root:Path,
    semantic_root:Path, shape_hash:str,
    shapes:Graph, already_present:set[str],
)->tuple[str,Graph]|None:
    """Lexical graph is allowed only after ALL its referenced Source graphs."""
    state_file=semantic_root/"state.json"
    ttl=semantic_root/"lexical_forms.ttl"
    if not state_file.is_file() or not ttl.is_file():
        return None
    state=json.loads(state_file.read_text(encoding="utf-8"))
    if state.get("rdf_sha256")!=file_sha256(ttl) or state.get("shacl_conforms") is not True:
        return None
    listed=set(state.get("source_sha_inventory",[]))
    from src.mapping.corpus_lexical_links_v3 import authoritative_source_sha_inventory
    catalogue_inventory = authoritative_source_sha_inventory(datasets_root)
    corpus = catalogue_inventory if catalogue_inventory is not None else {
        json.loads(p.read_text(encoding="utf-8"))["source_sha256"]
        for p in datasets_root.glob("ds-*/dataset.json")
    }
    if listed != corpus or not all(SOURCE_URI_PREFIX+sha in already_present for sha in listed):
        return None
    # Current source revisions must match the semantic input signature.
    from src.mapping.refresh_lexical_v3 import _input_signature
    current=_input_signature(datasets_root,rdf_root,Path("ontology/education_shapes.ttl"))
    if state.get("input_signature")!=current:
        return None
    graph=Graph().parse(ttl,format="turtle")
    if len(graph)!=state.get("rdf_triples"):
        raise ValueError("Lexical graph RDF count mismatch")
    verdict=validate_graph(graph,shapes_graph=shapes)
    if not verdict.conforms:
        raise ValueError("Lexical graph violates SHACL: "+verdict.violations_text[:700])
    return LEXICAL_URI,graph


def _rdf11_equivalent_form(g:Graph)->Graph:
    """Normalize RDF 1.1 simple literals only (plain == xsd:string).

    Jena Graph Store GET emits plain literals for explicit xsd:string,
    while RDFLib parsed the original Turtle with explicit XSD.string.
    Preserve *every* value, language tag, URI and every other datatype;
    do not hide wrong graph contents behind matching triple counts.
    """
    result=Graph()
    for s,p,o in g:
        if isinstance(o,Literal) and o.datatype == XSD.string and not o.language:
            o=Literal(str(o))
        result.add((s,p,o))
    return result


def verify_exact_rdf_readback(client: FusekiClient, graph_uri: str, expected: Graph) -> int:
    """RDF graph equality, not just triple-count comparison.

    Distinct object values can preserve triple counts; accepting the count
    alone would certify an incorrect KB. Blank nodes are canonicalized via
    graph isomorphism. Calls are restricted to the disposable Fuseki pair.
    """
    require_isolated(client.endpoint, client.dataset)
    url = client.data_url + "?" + urlencode({"graph": graph_uri})
    request = Request(url, headers={"Accept": "text/turtle"}, method="GET")
    with urlopen(request, timeout=120) as response:
        actual = Graph().parse(data=response.read().decode("utf-8"), format="turtle")
    if len(actual) != len(expected) or not isomorphic(
        _rdf11_equivalent_form(actual), _rdf11_equivalent_form(expected)
    ):
        raise RuntimeError(
            f"Isolated Fuseki exact RDF read-back mismatch for {graph_uri}: "
            f"read={len(actual)}, expected={len(expected)}"
        )
    return len(actual)


def sync_isolated(*, execute: bool = False, **_kwargs) -> dict:
    """Retired staging writer.

    The source-builder helpers above are retained for main Dataset
    synchronization and historical isolated-unit tests. No execution path
    may ever re-create or republish to the retired QA staging Dataset.
    """
    raise PermissionError(
        "Fuseki /AlphaminiTestV3 has been retired after complete RDF "
        "migration. Use approved scripts.sync_v3_primary on "
        "/AlphaminiEnglishAi and scripts.primary_v3_readonly for QA."
    )


if __name__ == "__main__":
    raise SystemExit(
        "Obsolete staging publisher disabled; use scripts.sync_v3_primary."
    )

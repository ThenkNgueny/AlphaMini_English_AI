"""Version signatures for reviewed semantic/identity release artifacts.

Source RDF has its own per-Dataset builder SHA. Reviewed semantic graphs
have separate code and validation policies and MUST invalidate previous
approval if those policies change while the source dataset is unchanged.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from src.kb.incremental_v3 import file_sha256

SENSE_BUILD_COMPONENTS=(
    "scripts/review_word_senses_v3.py",
    "src/mapping/reviewed_word_senses_v3.py",
    "src/kb/reviewed_staging_validation_v3.py",
)
IDENTITY_BUILD_COMPONENTS=(
    "scripts/review_identity_collisions_v3.py",
    "src/kb/compile_identity_reviews_v3.py",
    "src/kb/reviewed_identity_staging_v3.py",
    "src/kb/identity_collision_gate_v3.py",
)


def fingerprint(paths:tuple[str,...])->str:
    if not paths:
        raise ValueError("Review release fingerprint paths are empty")
    payload="\n".join(path+"="+file_sha256(Path(path)) for path in paths)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def sense_build_sha256()->str:
    return fingerprint(SENSE_BUILD_COMPONENTS)


def identity_review_build_sha256()->str:
    return fingerprint(IDENTITY_BUILD_COMPONENTS)

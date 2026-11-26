"""Book identity — derive grade / tap from the original file name.

Why this module exists
----------------------
The SHACL shapes require every ``ex:Unit`` to declare where it sits in
the book::

    ex:unitNumber   xsd:integer  1..20      (minCount 1)
    ex:orderInBook  xsd:integer  >= 1      (minCount 1)
    ex:partOfGrade  -> ex:Grade             (minCount 1)
    ex:partOfBook   -> ex:Book              (optional)

The PDF file name is the only place where the grade (``Tieng-anh-3``)
and the tap (``Tap-1``) are recorded: the stored path only contains the
SHA-256 of the file.  This module parses that name with a regular
expression derived from the naming convention, so a new book of the same
series is recognised without touching the code.

Nothing here is hard-coded per file: the pattern extracts the numbers.
"""

from __future__ import annotations

__version__ = "1.0.0"

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from src.ontology.loader import RESOURCE_NS

#: Curriculum series this project publishes.
SERIES_GLOBAL_SUCCESS = "GlobalSuccess"

#: ``Tieng-anh-3-Global-Success-Tap-1.pdf`` -> grade 3, tap 1.
_FILENAME_RE = re.compile(
    r"tieng[\s_-]*anh[\s_-]*(?P<grade>\d{1,2})"
    r"(?:[\s_-]*global[\s_-]*success)?"
    r"(?:[\s_-]*tap[\s_-]*(?P<tap>\d))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BookIdentity:
    """Identity of one book (volume) of the series.

    Attributes:
        grade_number: 1..12, or ``None`` when the file name carries no grade.
        tap_number: 1..2 (the volume), or ``None``.
        series_slug: slug of the curriculum series.
        pdf_label: the ``ex:sourcePdf`` whitelist label.
    """

    grade_number: int | None
    tap_number: int | None
    series_slug: str
    pdf_label: str

    @property
    def is_known(self) -> bool:
        return self.grade_number is not None

    @property
    def grade_uri(self) -> str | None:
        """URI of the ``ex:Grade`` instance."""
        if self.grade_number is None:
            return None
        return f"{RESOURCE_NS}GS-G{self.grade_number}"

    @property
    def book_uri(self) -> str | None:
        """URI of the ``ex:Book`` instance (grade + tap)."""
        if self.grade_number is None:
            return None
        tap = self.tap_number or 1
        return f"{RESOURCE_NS}GS-G{self.grade_number}-B{tap}"

    @property
    def series_uri(self) -> str:
        return f"{RESOURCE_NS}{self.series_slug}"


def parse_book_identity(filename: str | None) -> BookIdentity:
    """Derive the book identity from the original upload file name.

    Args:
        filename: e.g. ``"Tieng-anh-3-Global-Success-Tap-1.pdf"``.

    Returns:
        A :class:`BookIdentity`.  When the name carries no grade, the
        identity is *unknown* (``grade_number is None``) and no grade /
        book link is produced — the caller then decides whether that is
        a fatal shape violation or a warning.
    """
    if not filename:
        return BookIdentity(None, None, SERIES_GLOBAL_SUCCESS, "OtherGS")

    name = unicodedata.normalize("NFKD", Path(str(filename)).name)
    name = "".join(char for char in name if not unicodedata.combining(char))
    match = _FILENAME_RE.search(name)
    if not match:
        return BookIdentity(None, None, SERIES_GLOBAL_SUCCESS, "OtherGS")

    grade = int(match.group("grade"))
    tap_raw = match.group("tap")
    tap = int(tap_raw) if tap_raw else None
    # New grades must declare the curriculum series explicitly. Old grades
    # retain their historical filename contract and immutable Book URIs.
    if (not 1 <= grade <= 12 or tap not in (None, 1, 2)
            or (grade >= 6 and not re.search(
                r"global[\s_-]*success", name, re.IGNORECASE
            ))):
        return BookIdentity(None, None, SERIES_GLOBAL_SUCCESS, "OtherGS")

    if tap:
        label = f"TiengAnh{grade}GS-T{tap}"
    else:
        label = f"TiengAnh{grade}GS"

    return BookIdentity(
        grade_number=grade,
        tap_number=tap,
        series_slug=SERIES_GLOBAL_SUCCESS,
        pdf_label=label,
    )


__all__ = [
    "SERIES_GLOBAL_SUCCESS",
    "BookIdentity",
    "parse_book_identity",
]

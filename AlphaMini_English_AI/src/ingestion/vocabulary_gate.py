"""Vocabulary gate — PHASE 27 / M01-T01.

Why this module exists
----------------------
The taxonomy decided that a cell of a **row of phrases** is a
vocabulary entry ("play chess", "chat with my friends").  That rule is
right, but it was applied on the *length* of the cell alone, so two
shapes of the printed page slipped through it:

* a cell the OCR **glued** from two columns (``glue stick / Mary's``)
  — the slash is the seam of the layout, not a character of the
  headword;
* a cell the OCR **merged** from a whole printed list
  (``duck book can car ball``) — six words with no headword among
  them.

Both reached the graph as ``ex:VocabularyItem`` and both are defects:
the English word list of a unit must hold headwords, not the garbage
of the OCR.

The gate
---------
:func:`evaluate_headword` is a **Boolean rule over independent
signals**.  It never names a book, a page, a unit or a headword; it
reads the *shape* of the cell and the *row* it sits in.

Three states
~~~~~~~~~~~~
``accept``
    every required signal fired — the cell is a headword.
``reject``
    a signal that can only mean "this is not a headword" fired — the
    cell is not published as vocabulary.
``ambiguous``
    the signals disagree: the cell *could* be a headword and it
    *could* be something else.  The cell is sent to **manual review**
    (``content_type="needs_review"``) instead of being published or
    dropped silently.

The rule is deliberately **two-signal**: one signal alone is never
enough to reject a headword, because every single signal has a
counter-example in a real textbook ("pencil sharpener" is a headword
and holds a slash; "set square" is a headword and holds three words).
Two independent signals that fire **at the same time** are the only
evidence strong enough to act on.

Signals
-------
``label_shape``
    the cell does not look like a headword at all: it holds a
    character that only a layout seam produces (``/``), or it is a
    bare number, or it carries no letter at all.
``merged_list``
    the cell holds **more headwords than a headword can hold** — six
    words with no separator, where every word of the cell is a
    lower-case word of the language.  A headword of a primary word
    list is one word or a short phrase; a *list* printed on one line
    is a different thing.
``row_agrees``
    the row the cell sits in holds the same shape (a list of cells,
    each of them a list of words).  This is what separates "a phrase
    the OCR merged" from "a phrase the book printed".

The three signals are independent: the first reads the cell, the
second reads the cell, the third reads the row.
"""

from __future__ import annotations

__version__ = "2.0.0"

import re
from typing import Sequence

#: The outcome of the gate.
ACCEPT = "accept"
REJECT = "reject"
AMBIGUOUS = "ambiguous"

#: A character that only a **layout seam** produces.
#:
#: The OCR of a two-column page sometimes glues the last word of the
#: left column to the first word of the right column and marks the
#: seam with a slash ("glue stick / Mary's").  A headword of a word
#: list never holds such a character.
SEAM_CHARACTERS = "/\\|"

#: A headword holds at most this many words.
#:
#: A word list prints a headword ("pencil sharpener") and a short
#: phrase ("chat with my friends").  A cell that holds **more** words
#: than this is not a headword — it is a list the OCR merged onto one
#: line.
MAX_HEADWORD_WORDS = 3

#: A word of the language: letters only.
WORD = re.compile(r"^[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*$")

#: A **list** of words: words joined by spaces, no separator.
LIST_OF_WORDS = re.compile(
    r"^[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*"
    r"(?:\s+[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*)+$"
)


def _strip(text: str) -> str:
    return (text or "").strip()


def words_of(text: str) -> list[str]:
    """The word tokens of ``text`` (letters, apostrophes and hyphens)."""
    return re.findall(r"[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*", _strip(text))


def has_seam(text: str) -> bool:
    """True when the cell holds a character only a layout seam produces."""
    return any(ch in _strip(text) for ch in SEAM_CHARACTERS)


def is_bare_number(text: str) -> bool:
    """True when the cell is a number and nothing else."""
    stripped = _strip(text)
    return bool(stripped) and stripped.replace(".", "").replace(",", "").isdigit()


def is_merged_list(text: str) -> bool:
    """True when the cell holds a **list** of words, not a headword.

    A list is a run of lower-case words joined by spaces with no
    separator between them ("duck book can car ball").  Every word of
    the run must be a word of the language, and the run must be longer
    than a headword can be.
    """
    stripped = _strip(text)
    if not LIST_OF_WORDS.match(stripped):
        return False
    tokens = stripped.split()
    if len(tokens) <= MAX_HEADWORD_WORDS:
        return False
    return all(WORD.match(token) for token in tokens)


def row_agrees(text: str, peer_texts: Sequence[str]) -> bool:
    """True when the **row** of the cell holds the same shape as the cell.

    A cell the OCR merged out of a printed list sits next to the other
    lists of the same printed line ("cake cat", "duck book can car
    ball").  That is what proves the cell is *not* a headword: a word
    list never prints two headwords-per-cell side by side.

    The signal needs **at least one** peer of the same shape — a row
    of a single cell proves nothing.
    """
    if not is_merged_list(text):
        return False
    peers = [_strip(p) for p in peer_texts if _strip(p)]
    return any(is_merged_list(peer) for peer in peers)


def evaluate_headword(
    text: str,
    peer_texts: Sequence[str] = (),
) -> dict:
    """Apply the gate to one cell.

    Args:
        text: the label of the cell.
        peer_texts: the labels of the other cells of the same visual
            row.

    Returns:
        dict with the keys:

        ``decision``
            ``"accept"``, ``"reject"`` or ``"ambiguous"``;
        ``signals``
            the signals that fired, by name;
        ``reasons``
            a machine-readable reason per signal;
    """
    label = _strip(text)
    signals: list[str] = []
    reasons: list[str] = []

    # --- signal 1: the shape of the cell --------------------------------
    if has_seam(label):
        signals.append("label_shape")
        reasons.append("SEAM_CHARACTER")
    elif is_bare_number(label):
        signals.append("label_shape")
        reasons.append("BARE_NUMBER")
    elif not words_of(label):
        signals.append("label_shape")
        reasons.append("NO_LETTER")

    # --- signal 2: the cell holds a list, not a headword ----------------
    if is_merged_list(label):
        signals.append("merged_list")
        reasons.append("MERGED_WORD_LIST")

    # --- signal 3: the row agrees ---------------------------------------
    if row_agrees(label, peer_texts):
        signals.append("row_agrees")
        reasons.append("ROW_OF_LISTS")

    # --- the Boolean rule ------------------------------------------------
    #
    # Two independent signals that fire **at the same time** are the
    # only evidence strong enough to reject a headword.  One signal
    # alone leaves the cell ambiguous: it goes to manual review
    # instead of being dropped, because a real headword can carry a
    # slash ("pencil sharpener" next to "Mai's") and a real list of
    # three words ("chat with my friends") is a headword too.
    if len(signals) >= 2:
        decision = REJECT
    elif signals:
        decision = AMBIGUOUS
    else:
        decision = ACCEPT

    return {
        "decision": decision,
        "signals": signals,
        "reasons": reasons,
    }


# ---------------------------------------------------------------------------
# The printed pair — PHASE 27 / M01-T01a
# ---------------------------------------------------------------------------
#
# A textbook prints the "Whose ___ is this?" activity as **one cell** per
# picture, and the cell holds the headword **and** the owner it belongs to::
#
#     blue ruler / Ann's
#
# The slash is **printed by the book** — it is not an OCR seam.  The old
# gate read every slash as a seam, so the four real headwords of that
# activity were sent to manual review and never reached the graph.
#
# The shape of the cell alone proves nothing: a lower-case alternative
# ("red/blue") has the same shape but is not a printed pair.  So the
# detector needs **two independent signals**:
#
# 1. ``cell_shape`` — the cell holds ``<headword> / <Owner>'s``;
# 2. ``row_agreement`` — another cell of the **same visual row** is a
#    printed pair too, with a **different headword** and a **different
#    owner**.
#
# One signal alone leaves the cell **ambiguous**: it goes to manual review
# instead of being published or dropped silently.

#: A printed owner: a name (or a nickname) with the English possessive.
_OWNER = re.compile(r"^[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*(?:\s+[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*)*'s$")

#: The headword of a printed pair: letters, digits and the punctuation a
#: headword may hold — but no slash, and no sentence punctuation.
_HEADWORD = re.compile(r"^[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ0-9'’-]*(?:\s+[A-Za-zÀ-ỹ0-9'’-]+)*$")

#: A slash that separates the headword from the owner.
_PAIR_SEPARATOR = re.compile(r"\s*/\s*")


def split_printed_pair(text: str) -> tuple[str, str | None] | None:
    """Split a printed pair into ``(headword, owner)``.

    Returns ``None`` when the cell is not a printed pair.  The split
    needs **both** halves to be plausible: a lower-case alternative
    ("red/blue") has a headword but no owner, and a cell without the
    possessive ("blue ruler / Ann") has an owner but no possessive.

    The separator may sit tight against the headword ("pencil sharpener/
    Mai's") or stand on its own ("glue stick / Mary's").
    """
    stripped = _strip(text)
    if not stripped:
        return None
    parts = [part for part in _PAIR_SEPARATOR.split(stripped) if part.strip()]
    if len(parts) != 2:
        return None
    headword, owner = parts[0].strip(), parts[1].strip()
    if not _HEADWORD.match(headword):
        return None
    if not _OWNER.match(owner):
        return None
    return headword, owner


def evaluate_printed_pair(
    text: str,
    peer_texts: Sequence[str] = (),
) -> dict:
    """Decide whether a cell is a **printed pair**.

    Args:
        text: the label of the cell.
        peer_texts: the labels of the other cells of the same visual row.

    Returns:
        dict with ``decision`` (``accept`` / ``ambiguous``), the signals
        that fired, the reasons, and the split ``headword`` / ``owner``.
    """
    signals: list[str] = []
    reasons: list[str] = []

    parsed = split_printed_pair(text)
    if parsed is not None:
        signals.append("cell_shape")
        reasons.append("PRINTED_PAIR_SHAPE")

    if parsed is not None:
        headword, owner = parsed
        peers = [
            split_printed_pair(peer)
            for peer in peer_texts
            if _strip(peer)
        ]
        peers = [pair for pair in peers if pair is not None]
        # The row agrees when another cell of the row is a printed pair
        # of a **different** item: a different headword *and* a different
        # owner.  Two identical cells prove nothing about the layout.
        agrees = any(
            peer_head.lower() != headword.lower()
            and peer_owner.lower() != owner.lower()
            for peer_head, peer_owner in peers
        )
        if agrees:
            signals.append("row_agreement")
            reasons.append("ROW_OF_PRINTED_PAIRS")

    if len(signals) >= 2:
        decision = ACCEPT
    elif signals:
        decision = AMBIGUOUS
    else:
        decision = AMBIGUOUS

    result: dict = {
        "decision": decision,
        "signals": signals,
        "reasons": reasons,
        "headword": None,
        "owner": None,
    }
    if decision == ACCEPT and parsed is not None:
        result["headword"] = parsed[0]
        result["owner"] = parsed[1]
    return result


# ---------------------------------------------------------------------------
# The exercise label — PHASE 27 / M01-T01b
# ---------------------------------------------------------------------------
#
# A textbook prints an exercise item as **a marker plus its text**
# ("1. a book", "a.blue", "3.a").  Those cells are the prompts and the
# options of the exercise, not the word list of the unit.
#
# The marker alone proves little — a cell that starts with a number may
# still be a headword ("2.5 million").  So the rule needs two signals:
#
# 1. ``item_marker`` — the cell opens with an item marker;
# 2. ``row_agreement`` — the row of the cell is a row of markers.

#: An item marker at the head of a cell: "1.", "2)", "a.", "b)".
_ITEM_MARKER = re.compile(r"^\s*(?:\d{1,2}|[a-zA-Z])\s*[.)]\s*\S")

#: A cell that opens with an item marker and holds nothing else.
_BARE_MARKER = re.compile(r"^\s*(?:\d{1,2}|[a-zA-Z])\s*[.)]?\s*$")


def has_item_marker(text: str) -> bool:
    """True when the cell opens with an item marker ("1. a book")."""
    return bool(_ITEM_MARKER.match(_strip(text)))


def is_bare_marker(text: str) -> bool:
    """True when the cell is nothing but a marker ("3.a", "b.")."""
    return bool(_BARE_MARKER.match(_strip(text)))


def evaluate_exercise_label(
    text: str,
    peer_texts: Sequence[str] = (),
) -> dict:
    """Decide whether a cell is an **exercise label** rather than a word.

    Args:
        text: the label of the cell.
        peer_texts: the labels of the other cells of the same visual row.

    Returns:
        dict with ``decision`` (``reject`` / ``ambiguous`` / ``accept``),
        the signals that fired and the reasons.
    """
    signals: list[str] = []
    reasons: list[str] = []

    if has_item_marker(text) or is_bare_marker(text):
        signals.append("item_marker")
        reasons.append("ITEM_MARKER")

    peers = [_strip(peer) for peer in peer_texts if _strip(peer)]
    marker_peers = sum(
        1 for peer in peers if has_item_marker(peer) or is_bare_marker(peer)
    )
    if peers and marker_peers * 2 >= len(peers):
        signals.append("row_agreement")
        reasons.append("ROW_OF_ITEM_MARKERS")

    if len(signals) >= 2:
        decision = REJECT
    elif signals:
        decision = AMBIGUOUS
    else:
        decision = ACCEPT

    return {
        "decision": decision,
        "signals": signals,
        "reasons": reasons,
    }


__all__ = [
    "ACCEPT",
    "REJECT",
    "AMBIGUOUS",
    "SEAM_CHARACTERS",
    "MAX_HEADWORD_WORDS",
    "WORD",
    "LIST_OF_WORDS",
    "words_of",
    "has_seam",
    "is_bare_number",
    "is_merged_list",
    "row_agrees",
    "evaluate_headword",
    "split_printed_pair",
    "evaluate_printed_pair",
    "has_item_marker",
    "is_bare_marker",
    "evaluate_exercise_label",
]

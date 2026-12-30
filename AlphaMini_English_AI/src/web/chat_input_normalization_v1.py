"""Normalize copied question presentation, never mutate the stored utterance."""
import re
# Markers must end with whitespace and contain a real prompt after them.
# Do not treat decimals, grade/Unit numbers or ordinary numeric questions
# (e.g. 2 + 3?) as enumeration.
_LIST_MARKER = re.compile(r"^\s*(?:(?:\d{1,3}[.)]|\(\d{1,3}\)|[•●▪‣]|[-*])\s+|(?:câu|question)\s+\d{1,3}\s*[:.)]\s*)",re.I)

def normalize_question_presentation(question: str) -> str:
    if not isinstance(question,str):
        return question
    value=question.strip().lstrip("\ufeff").strip()
    # Remove only presentation wrappers around the whole question, not quotes
    # around a target word or embedded examples.
    for _ in range(3):
        old=value
        m=_LIST_MARKER.match(value)
        if m and re.search(r"[^\W\d_]",value[m.end():]):
            value=value[m.end():].strip()
        if len(value)>2 and value.startswith("**") and value.endswith("**"):
            value=value[2:-2].strip()
        elif len(value)>2 and value.startswith("`") and value.endswith("`") and "`" not in value[1:-1]:
            value=value[1:-1].strip()
        if old==value:
            break
    return value or question

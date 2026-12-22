"""Answer an explicit review-status question, never certify the underlying facts."""
import re
import unicodedata

_VI_FACET = re.compile(r"\b(?:nghia|phien\s+am|phat\s+am|tu\s+vung)\b")
_EN_FACET = re.compile(r"\b(?:meaning|gloss|ipa|pronunciation|wordlist|vocabulary)\b")
_VI_REVIEW = re.compile(
    r"(?:\b(?:xac\s+minh|kiem\s+chung|tham\s+dinh|duyet)\b[^.?!;]{0,26}\bdoc\s+lap\b|"
    r"\b(?:nguoi|giao\s+vien|giang\s+vien)\s+duyet\b|\bduyet\s+gold\b)"
)
_VI_QUERY = re.compile(r"(?:\bchua\b|\bkhong\b|\bco\s+duoc\b|\bda\s+duoc\b|\?)")
_EN_REVIEW = re.compile(
    r"(?:\bindependent(?:ly)?\s+(?:verified|reviewed|approved|checked|verification|review)\b|"
    r"\b(?:verified|reviewed|checked|approved)\s+(?:by\s+)?(?:an?\s+)?independent\b|"
    r"\bhuman[\s-](?:reviewed|approved|verified)\b|\bgold[\s-](?:verified|approved|reviewed)\b)"
)
_EN_QUERY = re.compile(r"^(?:are|is|was|were|has|have|did|does|do|can|could|how|which|what)\b|\?")
_IMPERATIVE = re.compile(r"^(?:hay\s+|vui\s+long\s+|please\s+)?(?:xac\s+minh|kiem\s+chung|duyet|verify|approve|mark)\b")


def lexical_review_status_answer(question: str) -> str | None:
    """Keep lexical lookup and independent human attestation separate.

    No attestation can be inferred from an IPA display origin, a machine QA
    result, or a source anchor. This route has no approval-writing capability.
    """
    if not isinstance(question,str) or not 0<len(question)<=460:
        return None
    folded=unicodedata.normalize("NFD",question.casefold().replace("đ","d"))
    text=" ".join("".join(x for x in folded if not unicodedata.combining(x)).split())
    if _IMPERATIVE.match(text):
        return None
    vi = bool(_VI_FACET.search(text) and _VI_REVIEW.search(text) and _VI_QUERY.search(text))
    en = bool(_EN_FACET.search(text) and _EN_REVIEW.search(text) and _EN_QUERY.search(text))
    if vi:
        return ("Chưa xác minh được bản ghi duyệt độc lập cho nội dung bạn hỏi. "
                "Có dữ liệu từ sách hoặc phiên âm tham khảo không đồng nghĩa với đã được người duyệt độc lập xác nhận Gold.")
    if en:
        return ("I found no verified record of independent review for that entry. "
                "Textbook sourcing or a pronunciation reference is not the same as independently verified Gold.")
    return None

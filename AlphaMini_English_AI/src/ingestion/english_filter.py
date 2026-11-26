"""English content filter for dataset ingestion.

Keeps only blocks that contain meaningful English learning content.
Rejects administrative, copyright, and pure Vietnamese content.
No image processing — text only.
"""
from __future__ import annotations

import re

#: The module version moves with the reject/keep rules: this filter
#: decides which blocks survive into the dataset.
__version__ = "1.0.0"

# ---------------------------------------------------------------------------
# Patterns that ALWAYS reject a block (Vietnamese administrative)
# ---------------------------------------------------------------------------
ADMIN_REJECT_PATTERNS = [
    # Vietnamese publication metadata
    re.compile(r'^Công\s+ty', re.IGNORECASE),
    re.compile(r'^Nhà\s+xuất\s+bản', re.IGNORECASE),
    re.compile(r'^Bản\s+quyền', re.IGNORECASE),
    re.compile(r'^Phát\s+hành', re.IGNORECASE),
    re.compile(r'^Tái\s+bản', re.IGNORECASE),
    re.compile(r'^In\s+lần', re.IGNORECASE),
    re.compile(r'^Số\s+xb', re.IGNORECASE),
    re.compile(r'^ISBN', re.IGNORECASE),
    re.compile(r'^Mục\s+lục', re.IGNORECASE),
    re.compile(r'^Lời\s+nói\s+đầu', re.IGNORECASE),
    re.compile(r'^Lời\s+cảm\s+ơn', re.IGNORECASE),
    re.compile(r'^Giới\s+thiệu', re.IGNORECASE),
    re.compile(r'^Hướng\s+dẫn\s+cho\s+giáo\s+viên', re.IGNORECASE),
    re.compile(r'^Hướ\s+dẫn\s+sử\s+dụng', re.IGNORECASE),
    re.compile(r'^Giáo\s+viên', re.IGNORECASE),
    re.compile(r'^Bài\s+tham\s+khảo', re.IGNORECASE),
    re.compile(r'^Tài\s+liệu\s+tham\s+khảo', re.IGNORECASE),
    re.compile(r'^Thông\s+tin\s+phát\s+hành', re.IGNORECASE),
    re.compile(r'^Quảng\s+cáo', re.IGNORECASE),
    re.compile(r'^Liên\s+hệ', re.IGNORECASE),
    re.compile(r'^Thông\s+tin\s+liên\s+hệ', re.IGNORECASE),
    # English publication metadata (also reject)
    re.compile(r'^©\s*\d{4}', re.IGNORECASE),
    re.compile(r'^All\s+rights\s+reserved', re.IGNORECASE),
    re.compile(r'^Printed\s+in', re.IGNORECASE),
    re.compile(r'^Publisher', re.IGNORECASE),
    re.compile(r'^Edition', re.IGNORECASE),
    re.compile(r'^Copyright', re.IGNORECASE),
    # Common Vietnamese name patterns in credits
    re.compile(r'^(Tổng\s+chủ\s+biên|Chủ\s+biên|Biên\s+soạn|Bìa\s+chính)', re.IGNORECASE),
    # Short acronym/abbreviation blocks (not English content)
    re.compile(r'^[A-Z]{1,4}$'),  # GL, GB, GN — single letter acronyms
    re.compile(r'^NXB\s+'),  # NXB Giao Duc
]

# ---------------------------------------------------------------------------
# English learning content keywords — HIGH confidence indicators
# ---------------------------------------------------------------------------
ENGLISH_LEARNING_PATTERNS = [
    # Structure markers
    r'\bvocabulary\b',
    r'\bword[s]?\b',
    r'\bsentence[s]?\b',
    r'\bdialogue[s]?\b',
    r'\bgrammar\b',
    r'\bpattern[s]?\b',
    r'\bstructure\b',
    r'\bphonics\b',
    r'\bpronunciation\b',
    r'\bintonation\b',
    r'\bsyllable[s]?\b',
    # Lesson markers
    r'\b lesson \d* \b',
    r'\bunit\s*\d+',
    r'\bchapter\s*\d+',
    r'\bactivity\s*\d*',
    r'\bexercise[s]?\s*\d*',
    r'\blisten\s*(and\s*)?(repeat|say|check)?',
    r'\blook\s*(and\s*)?(read|circle|match)?',
    r'\bpoint\s*(and\s*)?(say|check)?',
    r'\bdraw\s*(and\s*)?(color|circle|cut)?',
    r'\bcircle\b',
    r'\bcolor\b',
    r'\bcolor[s]?\b',
    r'\bcut\b',
    r'\bglue\b',
    r'\bmatch\b',
    r'\bwrite\b',
    r'\bread\b',
    r'\bask\b',
    r'\banswer\b',
    r'\bfill\s*in\b',
    r'\bnumber\b',
    # Questions
    r'\bwhat\b',
    r'\bwhere\b',
    r'\bwhen\b',
    r'\bwho\b',
    r'\bhow\b',
    r'\bwhy\b',
    r'\bwhich\b',
    # Common English words (high-value vocabulary)
    r'\bschool\b',
    r'\bclass\b',
    r'\bstudent\b',
    r'\bfriend[s]?\b',
    r'\bteacher\b',
    r'\bbook\b',
    r'\bbag\b',
    r'\bpencil\b',
    r'\bcrayon\b',
    r'\bruler\b',
    r'\beraser\b',
    r'\bdesk\b',
    r'\bchair\b',
    r'\bboard\b',
    r'\bpen\b',
    r'\bnotebook\b',
    r'\bhomework\b',
    # Numbers
    r'\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|twenty|thirty|forty|fifty|hundred)\b',
    # Colors
    r'\b(red|blue|green|yellow|orange|purple|pink|brown|black|white|gray|grey)\b',
    # Family
    r'\b(family|mother|father|mum|mom|sister|brother|aunt|uncle|grandma|grandpa|grandparent)\b',
    # Body parts
    r'\b(hand|head|eye|ear|nose|mouth|foot|feet|arm|leg|face|hair|finger|toe)\b',
    # Animals
    r'\b(cat|dog|fish|bird|rabbit|turtle|elephant|lion|tiger|monkey|snake|mouse|chicken|pig|cow|horse|sheep)\b',
    # Food
    r'\b(rice|meat|fish|egg|milk|bread|water|juice|apple|banana|orange|vegetable|fruit|rice|soup|noodle|chicken|beef|pork)\b',
    # Common verbs
    r'\b(go|come|see|look|read|write|speak|listen|eat|drink|play|run|jump|walk|stop|sit|stand|open|close|give|take|get|put|make|want|need|like|love|hate|have|has|get)\b',
    # Common phrases
    r'\b(hi|hello|hey|bye|goodbye|good\s*morning|good\s*afternoon|good\s*evening|good\s*night|thank\s*you|thanks|sorry|please|excuse\s*me|pardon)\b',
    r'\bi\s*am\b',
    r'\byou\s*are\b',
    r'\bmy\s*name\b',
    r'\bwhat\s*is\s*your\b',
    r'\bnice\s*to\s*meet\b',
    r'\bhow\s*are\s*you\b',
    # School items & routine
    r'\b(classroom|lesson|period|recess|breakfast|lunch|dinner|snack|schedule|period)\b',
    # Actions/routines
    r'\b(brush|wash|comb|dress|eat|drink|sleep|wake|bathe)\s*(your\s*)?(teeth|face|hair|body|breakfast|lunch|dinner)?',
    # Demonstratives
    r'\b(this|that|these|those)\b',
    # Determiners
    r'\b(a|an|the)\b',
    # Pronouns
    r'\b(i|me|my|mine|you|your|yours|we|our|ours|they|them|their|theirs|he|him|his|she|her|hers|it|its)\b',
    # English chants/songs
    r'\b(chant|ch chant|song|rhyme|rhymes|chanting)\b',
    # Commands in English
    r'\b(stand\s*up|sit\s*down|raise\s*your\s*hand|put\s*up|take\s*out|open\s*your|close\s*your|listen\s*to|point\s*to|look\s*at|circle\s*the|match\s*the|write\s*the|draw\s*the|color\s*the|cut\s*the|trace\s*the)\b',
    # Page references in English content
    r'\bpage\s*\d+',
    r'\bpages\s*\d+',
]

ENGLISH_LEARNING_RE = re.compile(
    '|'.join(ENGLISH_LEARNING_PATTERNS),
    re.IGNORECASE
)

# Vietnamese / publication words that should NEVER appear as English content
# (even if individual tokens look English)
PUBLICATION_REJECT_WORDS: set = {
    # Publication metadata
    'macmillan', 'education', 'limited', 'publisher', 'published', 'publishing',
    'new', 'edition', 'edition', 'copyright', 'reserved', 'rights',
    'vietnam', 'viet', 'nam', 'sgk', 'sach', 'giao', 'khoa', 'hoc', 'tap',
    # Vietnamese structure words
    'tong', 'chu', 'bien', 'biên', 'soan', 'biên', 'soạn',
    'chinh', 'chính', 'tham', 'gia', 'gia', 'khảo',
    'ban', 'quyen', 'quyền', 'phat', 'phát', 'hanh', 'hành',
    'tai', 'tái', 'lan', 'in',
    'muoi', 'mười', 'tich', 'tích', 'tich',
    # Vietnamese names common parts
    'nguyen', 'tran', 'le', 'pham', 'hoang', 'bui', 'vu', 'do', 'thi', 'lan',
    'anh', 'hien', 'thuy', 'minh', 'linh', 'hung', 'khanh', 'ngoc', 'duong',
    'hai', 'nam', 'son', 'ba', 'bon', 'sau', 'bay', 'tam', 'chin',
    'tuan', 'quoc', 'quốc', 'viet', 'việt',
    # Publication section names (not English lesson content)
    'giaó', 'giáo', 'vien', 'viên', 'tham', 'khảo',
    'giaó', 'trình', 'chuong', 'chương', 'trình',
    'bài', 'tập', 'hướng', 'dẫn', 'soạn', 'biên',
    'liên', 'hệ', 'quảng', 'cáo', 'thông', 'tin',
    'địa', 'chỉ', 'điện', 'thoại', 'fax', 'email',
    'tai', 'lieu', 'liệu', 'thư', 'viện',
    # OCR artefacts / common false English
    'success', 'gl', 'bal',
}

# Minimum block quality thresholds
MIN_ASCII_ENGLISH_RATIO = 0.60  # At least 60% ASCII letters
MIN_BLOCK_LENGTH = 2  # At least 2 characters


def _is_admin_reject(text: str) -> bool:
    """Return True if text matches any admin/copyright reject pattern."""
    text = text.strip()
    if not text:
        return False
    for pattern in ADMIN_REJECT_PATTERNS:
        if pattern.search(text):
            return True
    return False


def _has_publication_words(text: str) -> bool:
    """Return True if >= 30% of meaningful words are publication/Vietnamese.

    Also hard-rejects blocks that start with a likely Vietnamese personal name.
    """
    words = text.split()
    if len(words) == 0:
        return False
    stripped = [re.sub(r'[^a-zA-Z]', '', w).lower() for w in words]
    meaningful = [w for w in stripped if len(w) >= 2]
    if not meaningful:
        return False

    # Hard reject: block starts with a likely Vietnamese personal name prefix
    # (Nguyen, Tran, Le, Pham, Hoang, Bui, Vu, Do, etc.)
    if meaningful[0] in {
        'nguyen', 'tran', 'le', 'pham', 'hoang', 'bui', 'vu', 'do',
        'phan', 'huynh', 'dong', 'dang', 'mai', 'truong', 'ngo', 'cao',
        'phung', 'dinh', 'hong', 'lo', 'luong', 'quynh',
    }:
        return True

    bad = sum(1 for w in meaningful if w in PUBLICATION_REJECT_WORDS)
    return bad / len(meaningful) >= 0.3


def _is_mostly_english(text: str) -> bool:
    """Return True if the majority of meaningful words are English.

    Strips punctuation, checks word-by-word against ENGLISH_LEARNING_RE
    keyword list.  Returns True only when >= 60% of words are English.
    """
    text = text.strip()
    if not text:
        return False
    words = text.split()
    if len(words) < 2:
        return False
    english_count = 0
    for raw_word in words:
        word = re.sub(r'[^a-zA-Z]', '', raw_word).lower()
        if not word:
            continue
        if ENGLISH_LEARNING_RE.search(word):
            english_count += 1
        elif word in {
            'the', 'a', 'an', 'is', 'are', 'am', 'be', 'it', 'i', 'you', 'we',
            'they', 'he', 'she', 'my', 'your', 'his', 'her', 'our', 'this',
            'that', 'these', 'those', 'hi', 'hello', 'bye', 'good', 'morning',
            'name', 'name?'} or len(word) >= 4:
            english_count += 1
    return english_count >= len(words) * 0.6


def is_english_content_block(text: str) -> bool:
    """Determine if a block contains meaningful English learning content.

    Returns True  → KEEP in dataset
    Returns False → REJECT

    Decision logic:
    1. Reject empty/too short blocks
    2. Reject Vietnamese administrative/copyright patterns
    3. Keep if block has ENGLISH_LEARNING keywords (vocabulary, grammar, etc.)
    4. Keep if block is recognizable English (has function words or common English words)
    5. Reject everything else
    """
    text = text.strip()
    if not text or len(text) < MIN_BLOCK_LENGTH:
        return False

    # 1. Reject administrative/copyright
    if _is_admin_reject(text):
        return False

    # 2. Reject if too many publication / Vietnamese words
    if _has_publication_words(text):
        return False

    # 3. Keep if has English learning keywords
    if ENGLISH_LEARNING_RE.search(text):
        return True

    # 4. Keep if majority of words are English
    if _is_mostly_english(text):
        return True

    # 5. Reject
    return False


def filter_blocks(blocks: list[dict]) -> list[dict]:
    """Filter blocks, keeping only English learning content."""
    return [b for b in blocks if is_english_content_block(b.get('normalized_text', '').strip())]


def filter_pages(pages: list[dict]) -> list[dict]:
    """Filter pages, keeping only English learning blocks."""
    filtered = []
    for page in pages:
        filtered_page = dict(page)
        filtered_page['blocks'] = filter_blocks(page.get('blocks', []))
        filtered.append(filtered_page)
    return filtered


def get_rejection_reasons(text: str) -> list[str]:
    """Return reasons why a block would be rejected (for debugging)."""
    reasons = []
    if _is_admin_reject(text):
        reasons.append('ADMIN_REJECT')
    if not text.strip():
        reasons.append('EMPTY')
    if len(text.strip()) < MIN_BLOCK_LENGTH:
        reasons.append('TOO_SHORT')
    if not ENGLISH_LEARNING_RE.search(text) and not _is_mostly_english(text):
        reasons.append('NOT_ENGLISH_LEARNING')
    return reasons

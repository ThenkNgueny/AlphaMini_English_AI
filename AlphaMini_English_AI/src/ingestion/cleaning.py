"""Conservative, auditable cleaning; source bytes/text are never edited."""
from __future__ import annotations

#: The module version moves with ``CLEANING_VERSION``: the cleaning rules
#: decide what text reaches the canonical blocks.
__version__ = "2.0.0"

import hashlib
import io
import re
import unicodedata

from PIL import Image, ImageOps, ImageStat

CLEANING_VERSION = '2'
TEXT_CLEANING_VERSION = CLEANING_VERSION
IMAGE_CLEANING_VERSION = CLEANING_VERSION


def clean_text(raw: str, *, watermarks=()) -> dict:
    value = raw
    rules = []
    operations = [
        ('unicode_nfc', lambda s: unicodedata.normalize('NFC', s)),
        ('normalize_newlines', lambda s: s.replace('\r\n', '\n').replace('\r', '\n')),
        ('remove_soft_hyphen', lambda s: s.replace('\u00ad', '')),
        ('normalize_horizontal_space', lambda s: re.sub(r'[^\S\n]+', ' ', s)),
        ('trim_lines', lambda s: '\n'.join(line.strip() for line in s.split('\n'))),
    ]
    approved = {str(w).strip().casefold() for w in watermarks if str(w).strip()}
    if approved:
        operations.append(('remove_approved_watermark_lines', lambda s: '\n'.join(
            line for line in s.split('\n') if line.strip().casefold() not in approved)))
    operations.extend([
        ('collapse_blank_lines', lambda s: re.sub(r'\n{3,}', '\n\n', s)),
        ('trim_outer_whitespace', str.strip),
    ])
    for name, operation in operations:
        updated = operation(value)
        if updated != value:
            rules.append(name)
        value = updated
    reasons = []
    if '\ufffd' in value or any(unicodedata.category(c) == 'Cc' and c != '\n' for c in value):
        reasons.append('SUSPICIOUS_TEXT_ENCODING')
    return {
        'raw_text': raw, 'normalized_text': value,
        'normalization': {'cleaning_version': CLEANING_VERSION, 'cleaning_rules': rules,
                          'approved_watermarks': sorted(approved)},
        'review_reasons': reasons,
    }


def clean_image(raw: bytes) -> tuple[bytes, dict]:
    """EXIF orientation + transparent background flattening + lossless RGB PNG.

    No thresholding, cropping, denoise or sharpening: these can erase lesson
    illustrations/diacritics. Low contrast is flagged for review, not repaired.
    """
    rules = []
    with Image.open(io.BytesIO(raw)) as original:
        original.load()
        original_size = list(original.size)
        orientation = original.getexif().get(274, 1)
        image = ImageOps.exif_transpose(original)
        if orientation not in (None, 1):
            rules.append('exif_transpose')
        if image.mode in ('RGBA', 'LA') or 'transparency' in image.info:
            rgba = image.convert('RGBA')
            background = Image.new('RGBA', image.size, 'white')
            image = Image.alpha_composite(background, rgba).convert('RGB')
            rules.append('alpha_to_white')
        elif image.mode != 'RGB':
            image = image.convert('RGB')
            rules.append('convert_rgb')
        output = io.BytesIO()
        # New pixels-only image avoids leaking metadata into the derived file.
        pixels = Image.frombytes('RGB', image.size, image.tobytes())
        pixels.save(output, format='PNG')
        rules.append('lossless_png_no_metadata')
        sample = image.copy()
        sample.thumbnail((512, 512))
        contrast = float(ImageStat.Stat(sample.convert('L')).stddev[0])
        return output.getvalue(), {
            'raw_sha256': hashlib.sha256(raw).hexdigest(),
            'original_size': original_size, 'width': image.width, 'height': image.height,
            'cleaning_version': CLEANING_VERSION, 'cleaning_rules': rules,
            'coordinate_transform': 'exif_transpose' if orientation not in (None, 1) else 'identity',
            'contrast_stddev': contrast,
            'review_reasons': ['LOW_IMAGE_CONTRAST'] if contrast < 8 else [],
        }

"""Read-only input adapters. PDF page boundaries come from pypdf, not Markdown."""
from __future__ import annotations

#: Bumped to 2.0.0 when the renderer became *adaptive*: the effective
#: scale is now derived from the page's own resolution instead of being
#: a fixed request.  The rendered image therefore changed for every
#: scanned page, which changes the OCR result and must invalidate the
#: canonical cache.
__version__ = "2.0.0"

import io
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

#: How much *above* the native resolution a page may be rendered.
#:
#: Rendering exactly at the native scale gives the OCR the pixels that
#: exist; rendering a little above it helps the detector find small
#: text.  The corpus benchmark put the optimum at ~1.1x the native
#: scale (a 1.37 native scan rendered at 1.5 read 34 words in 36 s,
#: while 1.37 read 33 words in 30 s and 2.0 read 32 words in 51 s).
_NATIVE_SCALE_HEADROOM = 1.1

SUPPORTED_EXTENSIONS = {'.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp', '.txt', '.md'}


@dataclass
class InputImage:
    data: bytes
    name: str
    role: str
    bbox: list | None = None


@dataclass
class InputPage:
    page_number: int
    kind: str
    text_sources: dict = field(default_factory=dict)
    images: list[InputImage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    width: float | None = None
    height: float | None = None
    dimension_unit: str | None = None
    #: Measured signals of the native text layer.  ``native_chars`` is the
    #: number of characters the layer holds and ``native_coverage`` the
    #: fraction of the page area its text boxes cover.  The page
    #: classifier (:mod:`src.ingestion.page_classification`) decides from
    #: these — not from a boolean "is the text empty".
    native_chars: int = 0
    native_coverage: float = 0.0
    #: Number of text boxes the native layer produced.
    native_text_boxes: int = 0
    #: Whether the page carries *embedded artwork* — an image placed in
    #: the page content, which may carry text of its own.  The rendered
    #: page image is NOT artwork: it is a picture of the whole page and
    #: must not be counted, or every page would look like a mixed page.
    has_artwork: bool = False
    #: The render scale actually used for this page.  With adaptive
    #: scaling this differs from the requested scale: it is the page's
    #: own resolution when the page is a scan.
    render_scale: float | None = None


class SourceReader:
    """Read pages from a source file.

    ``render_scale`` is the *requested* scale for the page render that
    feeds OCR.  When ``adaptive_scale`` is on (the default) the actual
    scale is derived from the page's own resolution: rendering a page
    far beyond its native pixel size buys nothing (it cannot add
    detail) but costs a great deal of OCR time, because the detector
    and the recogniser both work on the enlarged image.

    The corpus measured the native scale of the scanned books at
    ~1.37 (a 1152 px wide scan on an 842 pt page).  Rendering those
    pages at 2.0 produced a 1684 px image — 2.1x the pixel area for no
    extra detail — and OCR took 53 s per page instead of 39 s.
    """

    def __init__(
        self,
        source: Path,
        *,
        render_scale: float = 2,
        adaptive_scale: bool = True,
        max_render_scale: float | None = None,
    ):
        self.source = Path(source)
        self.scale = render_scale
        self.adaptive_scale = bool(adaptive_scale)
        self.max_render_scale = (
            float(max_render_scale) if max_render_scale is not None else None
        )
        self._pdf = self._render = self._image = self._markitdown = None
        self._native_scales: dict[int, float] = {}
        self.page_count = 0
        if self.source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f'Unsupported input extension: {self.source.suffix}')
        if not self.source.is_file():
            raise FileNotFoundError(self.source)

    def __enter__(self):
        suffix = self.source.suffix.lower()
        try:
            if suffix == '.pdf':
                from pypdf import PdfReader
                import pypdfium2 as pdfium
                self._pdf = PdfReader(str(self.source))
                if self._pdf.is_encrypted and not self._pdf.decrypt(''):
                    raise ValueError('Encrypted PDF requires an unlocked input copy')
                self._render = pdfium.PdfDocument(str(self.source))
                self.page_count = len(self._pdf.pages)
            elif suffix in ('.txt', '.md'):
                self.page_count = 1
            else:
                self._image = Image.open(self.source)
                self.page_count = getattr(self._image, 'n_frames', 1)
            if not self.page_count:
                raise ValueError('Input contains no pages')
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        if self._render is not None:
            self._render.close()
        if self._pdf is not None:
            self._pdf.close()
        if self._image is not None:
            self._image.close()

    def read(self, page_number: int) -> InputPage:
        if not 1 <= page_number <= self.page_count:
            raise ValueError(f'Page out of range: {page_number}')
        if self._pdf is not None:
            return self._read_pdf(page_number)
        if self._image is not None:
            self._image.seek(page_number - 1)
            output = io.BytesIO()
            # Preserve original bytes for single-frame input; TIFF frames are
            # extracted losslessly and the complete source is archived separately.
            if self.page_count == 1:
                data = self.source.read_bytes()
            else:
                self._image.save(output, format='PNG')
                data = output.getvalue()
            return InputPage(page_number, 'image', images=[InputImage(data, self.source.name, 'input_image')],
                             width=self._image.width, height=self._image.height, dimension_unit='pixel')
        text = self.source.read_text(encoding='utf-8-sig', errors='strict')
        return InputPage(1, 'text', {'utf8': text})

    def _native_scale_for(self, number: int) -> float | None:
        """Return the page's native pixel scale (pixels per PDF point).

        The scale is the widest embedded image on the page divided by
        the page width in points.  A page whose artwork is smaller than
        the sheet still reports the *artwork's* scale, which is the
        resolution the text in it was actually captured at.
        """
        if not self.adaptive_scale:
            return None
        cached = self._native_scales.get(number)
        if cached is not None:
            return cached
        if self._pdf is None:
            return None
        page = self._pdf.pages[number - 1]
        width_pt = float(page.mediabox.width)
        if width_pt <= 0:
            return None
        widest = 0
        try:
            embedded = list(page.images)
        except Exception:
            embedded = []
        for image in embedded:
            try:
                with Image.open(io.BytesIO(image.data)) as handle:
                    widest = max(widest, int(handle.width))
            except Exception:
                continue
        if widest <= 0:
            return None
        scale = widest / width_pt
        self._native_scales[number] = scale
        return scale

    def _effective_scale(self, number: int) -> float:
        """Return the render scale to use for this page.

        The requested scale is an upper bound for a *downsampled* page
        and a target for an upsampled one:

        * native resolution lower than the request (a scan at 1.37x on
          an 842 pt sheet) -> render at the native scale, so the OCR
          sees the pixels that actually exist;
        * native resolution higher than the request -> render at the
          requested scale, so the OCR keeps at least the detail the
          page has.

        The result is never below the native scale and never above the
        requested one, and never above ``max_render_scale``.
        """
        requested = float(self.scale)
        native = self._native_scale_for(number)
        if native is None:
            return requested
        scale = max(native, min(requested, native * _NATIVE_SCALE_HEADROOM))
        if self.max_render_scale is not None:
            scale = min(scale, self.max_render_scale)
        return round(scale, 4)

    def _extract_native_layer(self, page, result: InputPage) -> None:
        """Extract the native text layer and measure what it carries.

        One pass: pypdf's ``visitor_text`` hook reports the text matrix
        of every glyph run while the text is extracted, so the characters
        and the text boxes come from the same read.

        The box of a run is derived from its origin and its font size —
        the height of a line of text — and the width from the run's own
        character count.

        Measurement failures are *not* fatal: an unreadable layer simply
        reports no characters, which the classifier reads as "no native
        text" and answers with OCR.  Losing the measurement must never
        lose the page.
        """
        from .page_classification import coverage_ratio, native_text_quality

        boxes: list[tuple[float, float, float, float]] = []

        def _visit(chunk, _cm, tm, _font_dict, font_size):
            body = (chunk or '').strip()
            if not body:
                return
            try:
                x = float(tm[4])
                y = float(tm[5])
                size = float(font_size) * abs(float(tm[3]) or 1.0)
            except (TypeError, ValueError, IndexError):
                return
            if not size > 0:
                return
            width = max(1.0, len(body) * size * 0.5)
            boxes.append((x, y, x + width, y + size))

        try:
            text = page.extract_text(visitor_text=_visit) or ''
        except Exception as exc:
            result.warnings.append(f'PYPDF_TEXT_FAILED:{type(exc).__name__}')
            return

        result.text_sources['pypdf'] = text
        result.native_chars = native_text_quality(text)
        result.native_text_boxes = len(boxes)
        if not boxes:
            return
        page_area = float(result.width or 0.0) * float(result.height or 0.0)
        result.native_coverage = coverage_ratio(boxes, page_area)

    def _read_pdf(self, number: int) -> InputPage:
        from pypdf import PdfWriter
        from markitdown import MarkItDown

        page = self._pdf.pages[number - 1]
        result = InputPage(number, 'pdf', width=float(page.mediabox.width),
                           height=float(page.mediabox.height), dimension_unit='pdf_point')
        # Measure what the native layer actually carries: how many
        # characters and how much of the page its text boxes cover.  A
        # watermark-only layer ("SACHHOC.COM") is *not* a text layer —
        # the classifier must be able to tell the difference.
        self._extract_native_layer(page, result)
        # Convert an actual one-page PDF, preserving a trustworthy page boundary.
        if result.text_sources.get('pypdf', '').strip():
            try:
                if self._markitdown is None:
                    self._markitdown = MarkItDown(enable_plugins=False)
                writer = PdfWriter()
                writer.add_page(page)
                data = io.BytesIO()
                writer.write(data)
                data.seek(0)
                converted = self._markitdown.convert_stream(data, file_extension='.pdf')
                result.text_sources['markitdown'] = converted.text_content or ''
            except Exception as exc:
                result.warnings.append(f'MARKITDOWN_FAILED:{type(exc).__name__}')
        # Retain full rendered page as visual evidence, including vector art.
        # The scale is adaptive: a page whose pixels are already known
        # (a scan) is not rendered far beyond its own resolution.
        effective_scale = self._effective_scale(number)
        result.render_scale = effective_scale
        rendered_page = self._render[number - 1]
        try:
            bitmap = rendered_page.render(scale=effective_scale)
            try:
                output = io.BytesIO()
                image = bitmap.to_pil()
                image.save(output, format='PNG')
                image.close()
                result.images.append(InputImage(output.getvalue(), f'page-{number}.png', 'page_render'))
            finally:
                bitmap.close()
        finally:
            rendered_page.close()
        try:
            for index, image in enumerate(page.images, 1):
                # pypdf decodes embedded objects. Their bytes are not claimed to
                # equal original JPEG streams; the original PDF is also retained.
                result.images.append(InputImage(image.data, image.name or f'image-{index}', 'embedded_image'))
                # An embedded image is artwork: it may carry text of its own
                # (a label printed inside a picture), so the page must not be
                # answered by the native text layer alone.
                result.has_artwork = True
        except Exception as exc:
            result.warnings.append(f'IMAGE_EXTRACTION_FAILED:{type(exc).__name__}')
        return result

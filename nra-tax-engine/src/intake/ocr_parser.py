"""Turns an uploaded file into page images and, where a PDF has it, exact text.

Works for native PDFs, scanned PDFs and phone photos. Text keeps its position,
because a W-2 without it loses which number sits in which box. Rendering uses
pypdfium2, so no system packages are needed.
"""

from __future__ import annotations

import base64
import io
import threading
from dataclasses import dataclass, field
from typing import List, Tuple

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageOps

MAX_PAGES = 8
_RENDER_SCALE = 2.6  # ≈190 DPI
_MAX_SIDE = 2000
# PDFium is not thread-safe; uploads are read from a thread pool.
_PDFIUM_LOCK = threading.Lock()


class UnreadableDocumentError(ValueError):
    """The upload is not a readable PDF, JPEG, PNG or WebP."""


@dataclass
class ParsedDocument:
    text: str = ""  # one "[x,y] text" line per printed line, x and y from 0 to 1000
    has_pictures: bool = True  # part of the document may exist only as an image
    pages: List[Image.Image] = field(default_factory=list)

    def image_parts(self, max_pages: int = 3, detail: str = "high") -> List[dict]:
        """OpenAI ``image_url`` parts. In high detail each page is also sent as two
        overlapping halves: the API shrinks an image's short side to 768 px, which
        blurs the small print of a full letter page."""
        images: List[Image.Image] = []
        for page in self.pages[:max_pages]:
            images.append(page)
            if detail == "high" and page.height > page.width:
                h = page.height
                images.append(page.crop((0, 0, page.width, int(h * 0.55))))
                images.append(page.crop((0, int(h * 0.45), page.width, h)))
        return [
            {"type": "image_url", "image_url": {"url": _data_url(im), "detail": detail}}
            for im in images
        ]


def _data_url(image: Image.Image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def positioned(x: float, y: float, text: str) -> str:
    """One line of page text; ``x`` and ``y`` are fractions of the page from the top left."""
    return f"[{round(1000 * x)},{round(1000 * y)}] {text}"


def _page_lines(page: pdfium.PdfPage) -> List[str]:
    """The text layer, cut wherever there is a gap wider than a word space."""
    width, height = page.get_size()
    layer = page.get_textpage()
    lines: List[Tuple[float, float, str]] = []
    text, start, last = "", None, None
    for i in range(layer.count_chars()):
        char = layer.get_text_range(i, 1)
        if not char.strip():
            text += " " if text and not text.endswith(" ") else ""
            continue
        left, bottom, right, top = layer.get_charbox(i, loose=True)
        if last is not None:
            size = max(top - bottom, 1.0)
            same_line = abs(bottom - last[1]) < size / 2
            if not same_line or not -size / 2 < left - last[0] < size:
                lines.append((*start, text.strip()))
                text, start = "", None
        if start is None:
            text, start = "", ((height - top) / height, left / width)
        text += char
        last = (right, bottom)
    if start is not None:
        lines.append((*start, text.strip()))
    return [positioned(x, y, t) for y, x, t in sorted(lines)]


def _has_picture(page: pdfium.PdfPage) -> bool:
    """Whether an image larger than a logo is on the page."""
    width, height = page.get_size()
    for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = item.get_bounds()
        if (right - left) * (top - bottom) > 0.05 * width * height:
            return True
    return False


def _normalise(image: Image.Image) -> Image.Image:
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((_MAX_SIDE, _MAX_SIDE))
    return image


class DocumentParser:
    """Ingests raw file bytes and returns their text layer and page images."""

    def load(self, file_bytes: bytes, filename: str = "") -> ParsedDocument:
        if file_bytes[:1024].lstrip().startswith(b"%PDF"):
            with _PDFIUM_LOCK:
                return self._load_pdf(file_bytes, filename)
        try:
            with Image.open(io.BytesIO(file_bytes)) as image:
                return ParsedDocument(pages=[_normalise(image)])
        except Exception as exc:
            raise UnreadableDocumentError(
                f"{filename or 'This file'} is not a readable PDF, JPEG or PNG."
            ) from exc

    @staticmethod
    def _load_pdf(file_bytes: bytes, filename: str) -> ParsedDocument:
        try:
            pdf = pdfium.PdfDocument(file_bytes)
        except pdfium.PdfiumError as exc:
            hint = " Remove the password and upload it again." if "assword" in str(exc) else ""
            raise UnreadableDocumentError(f"{filename or 'This PDF'} cannot be opened.{hint}") from exc
        try:
            pdf.init_forms()
            doc = ParsedDocument(has_pictures=False)
            texts = []
            for i in range(min(len(pdf), MAX_PAGES)):
                if pdf.formenv:
                    pdf[i].flatten()  # turn values typed into fillable fields into page text
                page = pdf[i]
                lines = _page_lines(page)
                doc.has_pictures = doc.has_pictures or _has_picture(page)
                if lines:
                    texts.append("\n".join([f"--- page {i + 1} ---", *lines]))
                doc.pages.append(_normalise(page.render(scale=_RENDER_SCALE).to_pil()))
            doc.text = "\n".join(texts)
            return doc
        finally:
            pdf.close()

    def parse_file(self, file_bytes: bytes, filename: str) -> str:
        """Positioned text layer only (empty for scans and photos)."""
        return self.load(file_bytes, filename).text

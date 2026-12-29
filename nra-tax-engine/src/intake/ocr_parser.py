"""Turns an uploaded file into what a vision model can read: text layer + images.

Works for native PDFs, scanned PDFs and phone photos. Rendering uses pypdfium2
(already installed with pdfplumber), so no system packages are needed. The page
image is always kept, even when a text layer exists: a W-2's text layer loses
which number sits in which box, and values typed into a fillable PDF are not in
the text layer at all.
"""

from __future__ import annotations

import base64
import io
import threading
from dataclasses import dataclass, field
from typing import List

import pypdfium2 as pdfium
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
    text: str = ""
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
            pdf.init_forms()  # draw values typed into fillable fields
            doc = ParsedDocument()
            texts = []
            for i in range(min(len(pdf), MAX_PAGES)):
                page = pdf[i]
                texts.append(page.get_textpage().get_text_range())
                doc.pages.append(_normalise(page.render(scale=_RENDER_SCALE).to_pil()))
            doc.text = "\n".join(texts).strip()
            return doc
        finally:
            pdf.close()

    def parse_file(self, file_bytes: bytes, filename: str) -> str:
        """Text layer only (empty for scans and photos)."""
        return self.load(file_bytes, filename).text

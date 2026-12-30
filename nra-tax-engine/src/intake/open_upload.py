"""Opens one uploaded file. Runs as a program of its own, with limits on memory and time.

    python -I open_upload.py < upload > result

A PDF or photo can be built to take down whatever opens it: a one-kilobyte PDF can ask
for a page image of four gigabytes. Here that ends this program and nothing else. It is
started without the server's environment, so it holds no keys, and it answers in plain
bytes: one line of JSON, then the pixels of each page.
"""

from __future__ import annotations

import io
import json
import sys
from typing import Dict, List, Tuple

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageOps

MEMORY = 1_500_000_000  # bytes; the largest picture allowed below needs half of it
SECONDS = 10  # of processor time; a normal paper takes well under one

MAX_PAGES = 8
MAX_SIDE = 2000  # pixels
_RENDER_SCALE = 2.6  # ≈190 DPI
_MAX_PIXELS = 60_000_000  # a letter page scanned at 600 DPI has 34 million
_MAX_CHARS = 20_000  # per page; a dense tax form has about 5,000
_PHOTO_FORMATS = ("JPEG", "PNG", "WEBP")


class Refused(Exception):
    """Why the file cannot be read, in words for the filer."""


def limit_this_program() -> None:
    """No more memory, processor time or files than one document needs."""
    try:
        import resource
    except ImportError:  # Windows: only the caller's time limit applies
        return
    for name, most in (
        ("RLIMIT_AS", MEMORY),
        ("RLIMIT_CPU", SECONDS),
        ("RLIMIT_FSIZE", 0),  # writes no file
        ("RLIMIT_CORE", 0),  # leaves no copy of the document behind when it crashes
    ):
        try:
            resource.setrlimit(getattr(resource, name), (most, most))
        except (ValueError, OSError):  # macOS does not take every limit
            pass


def positioned(x: float, y: float, text: str) -> str:
    """One line of page text; ``x`` and ``y`` are fractions of the page from the top left."""
    return f"[{round(1000 * x)},{round(1000 * y)}] {text}"


def open_file(data: bytes) -> Tuple[Dict, List[Image.Image]]:
    """What :class:`~src.intake.ocr_parser.ParsedDocument` holds: facts, and page images."""
    if data[:1024].lstrip().startswith(b"%PDF"):
        return _pdf(data)
    return {"text": "", "has_pictures": True}, [_photo(data)]


def _photo(data: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data), formats=_PHOTO_FORMATS) as image:
            if image.width * image.height > _MAX_PIXELS:
                raise Refused("is too large. Send it with fewer pixels.")
            image.draft("RGB", (2 * MAX_SIDE, 2 * MAX_SIDE))  # JPEG: decode a smaller copy
            image = ImageOps.exif_transpose(image).convert("RGB")
    except Image.DecompressionBombError as exc:
        raise Refused("is too large. Send it with fewer pixels.") from exc
    except (OSError, SyntaxError, ValueError) as exc:
        raise Refused("is not a readable PDF, JPEG, PNG or WebP.") from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    return image


def _pdf(data: bytes) -> Tuple[Dict, List[Image.Image]]:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        if "assword" in str(exc):
            raise Refused("cannot be opened. Remove the password and upload it again.") from exc
        raise Refused("cannot be opened. It may be damaged.") from exc
    pdf.init_forms()
    texts, pages, has_pictures = [], [], False
    for i in range(min(len(pdf), MAX_PAGES)):
        if pdf.formenv:
            pdf[i].flatten()  # turn values typed into fillable fields into page text
        page = pdf[i]
        lines = _page_lines(page)
        has_pictures = has_pictures or _has_picture(page)
        if lines:
            texts.append("\n".join([f"--- page {i + 1} ---", *lines]))
        scale = min(_RENDER_SCALE, MAX_SIDE / max(page.get_size()))
        pages.append(page.render(scale=scale).to_pil().convert("RGB"))
    return {"text": "\n".join(texts), "has_pictures": has_pictures}, pages


def _page_lines(page: pdfium.PdfPage) -> List[str]:
    """The text layer, cut wherever there is a gap wider than a word space."""
    width, height = page.get_size()
    layer = page.get_textpage()
    lines: List[Tuple[float, float, str]] = []
    text, start, last = "", None, None
    for i in range(min(layer.count_chars(), _MAX_CHARS)):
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


def main() -> None:
    limit_this_program()
    try:
        facts, pages = open_file(sys.stdin.buffer.read())
    except Refused as exc:
        facts, pages = {"refused": str(exc)}, []
    facts["sizes"] = [page.size for page in pages]
    out = sys.stdout.buffer
    out.write(json.dumps(facts).encode() + b"\n")
    for page in pages:
        out.write(page.tobytes())


if __name__ == "__main__":
    main()

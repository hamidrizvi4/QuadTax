"""Turns an uploaded file into page images and, where a PDF has it, exact text.

Works for native PDFs, scanned PDFs and phone photos. Text keeps its position,
because a W-2 without it loses which number sits in which box. The file itself is
only touched by :mod:`open_upload`, a separate program with limits.
"""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from functools import cached_property
from typing import List

from PIL import Image

from src.intake import open_upload
from src.intake.masking import MaskedText


class UnreadableDocumentError(ValueError):
    """The upload is not a readable PDF, JPEG, PNG or WebP."""


@dataclass
class ParsedDocument:
    text: str = ""  # one "[x,y] text" line per printed line, x and y from 0 to 1000
    has_pictures: bool = True  # part of the document may exist only as an image
    pages: List[Image.Image] = field(default_factory=list)

    @cached_property
    def masked(self) -> MaskedText:
        """What a model may see. Read ``text`` to the end before asking for this."""
        return MaskedText(self.text)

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


class DocumentParser:
    """Ingests raw file bytes and returns their text layer and page images."""

    def load(self, file_bytes: bytes, filename: str = "") -> ParsedDocument:
        name = filename or "This file"
        too_much = UnreadableDocumentError(
            f"{name} is too large or too complicated to open. Try a photo of the paper."
        )
        try:
            opened = subprocess.run(
                [sys.executable, "-I", open_upload.__file__],
                input=file_bytes,
                capture_output=True,
                timeout=3 * open_upload.SECONDS,  # the processor may be busy
                # Nothing of the server's environment; Windows needs this one to start.
                env={k: v for k, v in os.environ.items() if k == "SYSTEMROOT"},
            )
        except subprocess.TimeoutExpired:
            raise too_much from None
        if opened.returncode:  # out of memory or time, or crashed
            raise too_much
        line, _, pixels = opened.stdout.partition(b"\n")
        facts = json.loads(line)
        if "refused" in facts:
            raise UnreadableDocumentError(f"{name} {facts['refused']}")
        doc = ParsedDocument(text=facts["text"], has_pictures=facts["has_pictures"])
        start = 0
        for width, height in facts["sizes"]:
            end = start + 3 * width * height
            doc.pages.append(Image.frombytes("RGB", (width, height), pixels[start:end]))
            start = end
        return doc

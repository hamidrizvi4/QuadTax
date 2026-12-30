"""Reads the text on page images on this machine, with its position.

A passport or W-2 image never has to leave the server: the language model only
gets the lines below, so any text model will do. The reader (RapidOCR) carries its
models in the package and makes no network calls.
"""

from __future__ import annotations

import re
import threading
from functools import lru_cache
from typing import Any, List, Sequence

import numpy as np
from PIL import Image

from src.intake.ocr_parser import positioned

# One page at a time: each run already uses every core.
_LOCK = threading.Lock()

LAYOUT_HINT = (
    "The page is given as text. Every line is [x,y] text, where x and y run from 0 (left, "
    "top) to 1000 (right, bottom). A value belongs to the label printed directly above it or "
    "beside it. When a label has no value under it, the box is empty."
)


@lru_cache(maxsize=1)
def _reader() -> Any:
    # Imported on first use: loading it takes a moment and tests rarely need it.
    from rapidocr import RapidOCR

    # Its per-line direction check turns passport lines (<<<) upside down.
    return RapidOCR(params={"Global.use_cls": False, "Global.log_level": "warning"})


def read_page(image: Image.Image) -> str:
    """The page's text, one ``[x,y] text`` line per printed line, top to bottom."""
    with _LOCK:
        found = _reader()(np.asarray(image)[:, :, ::-1])
    if not found.txts:
        return ""
    lines = sorted(
        (box[0][1] / image.height, box[0][0] / image.width, text)
        for box, text in zip(found.boxes, found.txts)
    )
    return "\n".join(positioned(x, y, text) for y, x, text in lines)


def read_pages(images: Sequence[Image.Image]) -> str:
    return "\n".join(f"--- page {n} ---\n{read_page(im)}" for n, im in enumerate(images, 1))


def amounts(text: str) -> List[float]:
    """Every number printed in ``text``, without its coordinates."""
    plain = re.sub(r"^\[\d+,\d+\] ", "", text, flags=re.MULTILINE)
    return [
        float(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", plain)
    ]

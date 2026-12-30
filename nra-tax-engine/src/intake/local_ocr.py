"""Reads the text on page images on this machine, with its position.

A passport or W-2 image never has to leave the server: the language model only
gets the lines below, so any text model will do. The reader (RapidOCR) carries its
models in the package and makes no network calls.
"""

from __future__ import annotations

import re
import statistics
import threading
from functools import lru_cache
from typing import Any, List, NamedTuple

import numpy as np
from PIL import Image

from src.intake.open_upload import positioned

# One page at a time: each run already uses every core.
_LOCK = threading.Lock()

# An upright page reads with a median confidence of 0.95 or more, one on its side or
# upside down with about 0.7.
_READS_WELL = 0.85

LAYOUT_HINT = (
    "The page is given as text. Every line is [x,y] text, where x and y run from 0 (left, "
    "top) to 1000 (right, bottom). A value belongs to the label printed directly above it or "
    "beside it. When a label has no value under it, the box is empty."
)


class _Reading(NamedTuple):
    text: str
    confidence: float
    on_its_side: bool


@lru_cache(maxsize=1)
def _reader() -> Any:
    # Imported on first use: loading it takes a moment and tests rarely need it.
    from rapidocr import RapidOCR

    return RapidOCR(
        params={
            # Its per-line direction check turns passport lines (<<<) upside down.
            "Global.use_cls": False,
            "Global.log_level": "warning",
            # Four W-2 copies on one page have about 350 lines. Without a limit, a picture
            # full of small print keeps the reader busy for a minute.
            "Det.max_candidates": 600,
        }
    )


def _read(image: Image.Image) -> _Reading:
    with _LOCK:
        found = _reader()(np.asarray(image)[:, :, ::-1])
    if not found.txts:
        return _Reading("", 1.0, False)
    lines, tall = [], []
    for box, top, text in zip(found.boxes, _straightened(np.asarray(found.boxes)), found.txts):
        lines.append((max(top, 0) / image.height, box[0][0] / image.width, text))
        if len(text) > 2:
            width, height = np.ptp(box, axis=0)
            tall.append(height > width)
    return _Reading(
        "\n".join(positioned(x, y, text) for y, x, text in sorted(lines)),
        statistics.median(found.scores),
        sum(tall) > len(tall) / 2,
    )


def _straightened(boxes: np.ndarray) -> np.ndarray:
    """The top of each line of text as if the page lay straight.

    On a tilted page the two ends of one row have different heights, and a number seems to
    belong to the row above or below. The long lines show the tilt. In a photo taken at an
    angle it changes from the top to the bottom of the page.
    """
    start, end = boxes[:, 0].astype(float), boxes[:, 1].astype(float)
    run = end - start
    long = run[:, 0] > 3 * np.abs(boxes[:, 3, 1] - start[:, 1])
    if long.sum() < 5:
        return start[:, 1]
    tilt, height, length = run[long, 1] / run[long, 0], start[long, 1], run[long, 0]
    usual = np.abs(tilt - np.median(tilt)) < 0.03
    tilt, height, length = tilt[usual], height[usual], length[usual]
    if usual.sum() >= 12 and np.ptp(height) > np.ptp(start[:, 1]) / 2:
        change, tilt_at_top = np.polyfit(height, tilt, 1, w=length)
    else:  # too few lines to see a change
        change, tilt_at_top = 0.0, np.average(tilt, weights=length)
    return start[:, 1] - (tilt_at_top + change * start[:, 1]) * start[:, 0]


def read_page(image: Image.Image) -> str:
    """The page's text, one ``[x,y] text`` line per printed line, top to bottom.

    A photo taken sideways or upside down is turned first.
    """
    first = _read(image)
    if first.on_its_side:
        # Even if the words were read well, their positions are those of the sideways page.
        readings = [_read(image.rotate(angle, expand=True)) for angle in (90, 270)]
    elif first.confidence < _READS_WELL:
        readings = [first, _read(image.rotate(180))]
    else:
        return first.text
    return max(readings, key=lambda reading: reading.confidence).text


def amounts(text: str) -> List[float]:
    """Every number printed in ``text``, without its coordinates."""
    plain = re.sub(r"^\[\d+,\d+\] ", "", text, flags=re.MULTILINE)
    return [
        float(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", plain)
    ]

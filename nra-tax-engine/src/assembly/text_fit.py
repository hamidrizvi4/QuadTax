"""Make a value fit its form field: wrap long answers, shrink long names and addresses."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Tuple, Union

from pypdf import PdfReader
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS

# Every vendored form prints answers in a Helvetica/Arial cut; Bold is the widest.
_WIDTHS = CORE_FONT_METRICS["Helvetica-Bold"].character_widths
_MULTILINE, _COMB = 1 << 12, 1 << 24
_PADDING = 6.0
_MIN_FONT_SIZE = 5.0

# Fields printed on ruled lines: the size at which pypdf's line spacing equals the
# 12 pt between the rules of Form 843 line 8.
_RULED_FONT_SIZE = {"topmostSubform[0].Page2[0].ExplainWhy[0].f2_3[0]": 10.16}

FieldText = Union[str, Tuple[str, str, float]]


@dataclass(frozen=True)
class TextBox:
    """What decides how much text a field holds."""

    width: float
    font_size: float  # 0 = the viewer picks it
    multiline: bool
    comb: bool
    ruled: bool = False

    def fit(self, text: str) -> FieldText:
        """``text`` as pypdf should write it: ``str``, or ``(text, font, size)``."""
        size = self.font_size
        room = self.width - _PADDING
        if self.ruled:
            return "\n".join(_wrap(text, size, room)), "", size
        if self.comb or size <= 0 or _text_width(text, size) <= room:
            return text
        if self.multiline:
            return "\n".join(_wrap(text, size, room))
        shrunk = size * room / _text_width(text, size)
        return text, "", round(max(shrunk, _MIN_FONT_SIZE), 2)


def text_boxes(reader: PdfReader) -> Dict[str, TextBox]:
    """Every text field of the form by its full name."""
    boxes: Dict[str, TextBox] = {}
    for page in reader.pages:
        for ref in page.get("/Annots") or []:
            widget = ref.get_object()
            chain = [widget]
            while "/Parent" in chain[-1]:
                chain.append(chain[-1]["/Parent"].get_object())

            def inherited(key: str, default=None):
                return next((node[key] for node in chain if key in node), default)

            if inherited("/FT") != "/Tx":
                continue
            name = ".".join(str(node["/T"]) for node in reversed(chain) if "/T" in node)
            left, _, right, _ = (float(n) for n in widget["/Rect"])
            size = re.search(r"([\d.]+)\s+Tf", str(inherited("/DA", "")))
            flags = int(inherited("/Ff", 0))
            boxes[name] = TextBox(
                width=abs(right - left),
                font_size=_RULED_FONT_SIZE.get(name, float(size.group(1)) if size else 0.0),
                ruled=name in _RULED_FONT_SIZE,
                multiline=bool(flags & _MULTILINE),
                comb=bool(flags & _COMB),
            )
    return boxes


def _text_width(text: str, size: float) -> float:
    return sum(_WIDTHS.get(char, _WIDTHS["default"]) for char in text) * size / 1000


def _wrap(text: str, size: float, room: float) -> List[str]:
    lines: List[str] = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if line and _text_width(candidate, size) > room:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    return lines

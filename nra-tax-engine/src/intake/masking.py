"""Keeps identity numbers on this server when the text of a paper goes to a model.

Each taxpayer, passport, I-94 or account number is replaced by a made-up one of the same
shape. The model copies that, and the real one is put back into its answer here. The two
machine-readable lines of a passport are not sent at all: we read them ourselves.

Names, addresses and birth dates do go out: finding which is which is the model's task.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from typing import Any, Dict, Tuple, TypeVar

from pydantic import BaseModel

from src.intake.mrz import parse_mrz

Model = TypeVar("Model", bound=BaseModel)

_PLACE = re.compile(r"^\[(\d+),(\d+)\] ", re.MULTILINE)
_MRZ_LINE = re.compile(r"^\[\d+,\d+\] ([A-Z0-9 <«]*(?:<<|«|<[A-Z0-9 ]*<)[A-Z0-9 <«]*)$\n?", re.MULTILINE)

# 123-45-6789, 123 45 6789, or one of the two marks lost: 12345-6789 is also a long ZIP
# code, which is why those keep their first five digits as a unit (see _hide).
_TIN = r"\d{3}[-–—‐ ]?\d{2}[-–—‐ ]?\d{4}"
# Passport, I-94, SEVIS and account numbers: at most three letters in a row, so that a
# street printed without spaces is not one.
_ID = r"(?=[A-Z0-9]{7,16}(?![A-Z0-9]))(?:[A-Z]{0,3}\d+)+[A-Z]{0,3}"
_NUMBER = re.compile(rf"(?<![A-Za-z0-9,.$-])(?:{_TIN}|{_ID})(?![A-Za-z0-9-]|[.,]\d)")

_DATE_WITH_MONTH = re.compile(r"\d{1,2}[A-Z]{3}(\d{2}|\d{4})")
_STATE_AND_ZIP = re.compile(r"[A-Z]{2}\d{5}")

# The answer's fields that hold such a number.
_NUMBER_FIELDS = ("employee_ssn_or_itin", "recipient_us_tin", "employer_ein", "passport_number")


def _bare(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", text).upper()


def _is_date(token: str) -> bool:
    if _DATE_WITH_MONTH.fullmatch(token):
        return True
    for layout in ("%Y%m%d", "%m%d%Y", "%d%m%Y"):
        try:
            if len(token) == 8 and 1900 <= datetime.strptime(token, layout).year <= 2100:
                return True
        except ValueError:
            pass
    return False


def _is_personal(token: str) -> bool:
    digits = sum(c.isdigit() for c in token)
    if re.fullmatch(_TIN, token):
        return True
    if _is_date(token) or _STATE_AND_ZIP.fullmatch(token):
        return False
    return digits >= 5 if digits < len(token) else digits >= 8


class MaskedText:
    """The text of one paper that may leave this server, and the way back."""

    def __init__(self, text: str) -> None:
        self._printed = _bare(_PLACE.sub("", text))
        self._made_up: Dict[str, str] = {}  # bare real number → bare made-up one
        self._real: Dict[str, str] = {}  # bare made-up number → the real one as printed
        self.mrz = self._read_mrz(text)
        known = parse_mrz(*self.mrz)
        text = _MRZ_LINE.sub("", text)
        if known and known["passport_number"]:
            text = re.sub(
                rf"(?<![A-Za-z0-9]){re.escape(known['passport_number'])}(?![A-Za-z0-9])",
                lambda found: self._hide(found[0]),
                text,
            )
        text = _NUMBER.sub(lambda f: self._hide(f[0]) if _is_personal(f[0]) else f[0], text)
        self.text = self._hide_boxed(text)

    @staticmethod
    def _read_mrz(text: str) -> Tuple[str, str]:
        lines = [re.sub(r"\s", "", line).replace("«", "<<") for line in _MRZ_LINE.findall(text)]
        lines = [line for line in lines if line.strip("<")]
        for first, second in zip(lines, lines[1:]):
            if first.startswith("P"):
                return first, second
        return "", ""

    def _hide(self, printed: str) -> str:
        """The same letters and marks around other digits."""
        real = _bare(printed)
        if real in self._real:  # a number that is already made up
            return printed
        if real not in self._made_up:
            made_up = real
            while made_up[:5] in self._printed or made_up in self._real:
                made_up = re.sub(r"\d", lambda _: str(1 + secrets.randbelow(8)), real)
            self._made_up[real] = made_up
            self._real[made_up] = printed
            if re.fullmatch(r"\d{5}-\d{4}", printed):  # perhaps a ZIP code, often cut short
                self._real[made_up[:5]] = printed[:5]
        made_up_digits = iter(re.sub(r"\D", "", self._made_up[real]))
        return re.sub(r"\d", lambda _: next(made_up_digits), printed)

    def _hide_boxed(self, text: str) -> str:
        """A taxpayer number printed in three boxes, which are three lines of our text."""
        lines = text.split("\n")
        for i in range(len(lines) - 2):
            boxes = [re.fullmatch(r"\[(\d+),(\d+)\] (\d+)", line) for line in lines[i : i + 3]]
            if not all(boxes):
                continue
            (x1, y1, a), (x2, y2, b), (x3, y3, c) = (box.groups() for box in boxes if box)
            side_by_side = max(int(x2) - int(x1), int(x3) - int(x2)) < 80 and int(x1) < int(x2) < int(x3)
            level = max(map(int, (y1, y2, y3))) - min(map(int, (y1, y2, y3))) <= 3
            if (len(a), len(b), len(c)) == (3, 2, 4) and side_by_side and level:
                hidden = self._hide(f"{a}-{b}-{c}").split("-")
                lines[i : i + 3] = [
                    line[: line.index("]") + 2] + part for line, part in zip(lines[i : i + 3], hidden)
                ]
        return "\n".join(lines)

    def _put_back(self, value: Any) -> Any:
        if isinstance(value, str):
            for made_up, real in self._real.items():
                # The model may write the number with other marks than the paper.
                pattern = r"[^A-Za-z0-9]{0,2}".join(made_up)
                value = re.sub(
                    rf"(?<![A-Za-z0-9])\(?{pattern}(?![A-Za-z0-9])", lambda _: real, value, flags=re.I
                )
        return value

    def restore(self, answer: Model) -> Model:
        """The answer with the real numbers. One that is not on the paper is left out:
        the filer is asked for a missing number, but may not notice a wrong one."""
        for name, value in answer:
            setattr(answer, name, self._put_back(value))
        for name in _NUMBER_FIELDS:
            value = _bare(getattr(answer, name, ""))
            if value and value not in self._printed:
                setattr(answer, name, "")
        if "mrz_line_1" in type(answer).model_fields and any(self.mrz):
            answer.mrz_line_1, answer.mrz_line_2 = self.mrz  # type: ignore[attr-defined]
        return answer

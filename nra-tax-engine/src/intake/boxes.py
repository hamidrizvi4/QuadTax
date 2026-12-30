"""A second reading of the boxes, without a model.

The model says which printed number belongs in which box. On a crowded or blurred page it
can be wrong, and a wrong number that is printed somewhere else on the page looks right.
Here the same question is answered by geometry: a value belongs to the box title printed
closest above it, or to its left. Where both answers agree, two unrelated methods read the
same number. Where they do not, the title on the page decides and the filer is told which
box to compare.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, NamedTuple, Tuple

from pydantic import BaseModel

_MONEY = r"\$? ?(\d{1,3}(?:[,.]\d{3})+(?:[.,]\d\d)?|\d+(?:\.\d\d)?)"
_CODE = r"(\d{1,2})"
_NUMBER_OF_A_PERSON = r".*?(\d{3}-?\d\d-?\d{4})"
_STATES = (
    "AL AK AZ AR CA CO CT DC DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH "
    "NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR"
).replace(" ", "|")


class Box(NamedTuple):
    field: str
    number: str  # as printed on the form
    title: str  # pattern for the title without spaces and punctuation, in lower case
    value: str = _MONEY  # pattern for the whole printed value
    needed: bool = False  # the paper is useless when this title cannot be read
    optional: bool = False  # nothing to compare when the title is missing and nothing was read


BOXES: Dict[str, Tuple[Box, ...]] = {
    "w2": (
        Box("employee_ssn_or_itin", "a", r"^a?employees(ssa|socialsecurity)n|^ssn", _NUMBER_OF_A_PERSON, optional=True),
        Box("employer_ein", "b", r"^b?employer(s(fed|id|ein)|identification)|^ein", r".*?(\d\d-?\d{7})", optional=True),
        Box("box_1_wages", "1", r"^1?wagestipsother", needed=True),
        Box("box_2_fed_withholding", "2", r"^2?federalincometax", needed=True),
        Box("box_3_ss_wages", "3", r"socialsecuritywages"),
        Box("box_4_ss_withheld", "4", r"socialsecuritytax"),
        Box("box_5_medicare_wages", "5", r"medicarewages"),
        Box("box_6_medicare_withheld", "6", r"medicaretax"),
        Box("box_15_state", "15", r"^(15)?state($|em)|^15state", rf"({_STATES})\b[ |]*[\w -]*"),
        Box("box_16_state_wages", "16", r"statewages"),
        Box("box_17_state_income_tax", "17", r"stateincometax"),
        Box("box_18_local_wages", "18", r"localwages"),
        Box("box_19_local_income_tax", "19", r"localincometax"),
    ),
    "1042s": (
        Box("income_code", "1", r"^.?incomecode", _CODE, needed=True),
        Box("gross_income", "2", r"^.?grossincome", needed=True),
        Box("exemption_code", "3a", r"^3aexemption", _CODE),
        Box("exemption_rate", "3b", r"^3btaxrate", r"(\d{1,2}(?:\.\d{1,2})?) ?%?"),
        Box("fed_withheld", "7a", r"^7afederaltax", needed=True),
        Box("total_withholding_credit", "10", r"totalwithholdingcredit"),
        Box("withholding_agent_state", "12i", r"^12[i1l]?cityortown", rf".*\b({_STATES})\b,? ?(?:US,? ?)?\d{{5}}.*"),
        Box("recipient_country_code", "13b", r"^13brecipientscountry", r"([A-Z]{2})"),
        Box("recipient_us_tin", "13e", r"^13erecipientsus", _NUMBER_OF_A_PERSON),
        Box("state_tax_withheld", "17a", r"^17astateincometax"),
    ),
    "1099": (
        Box("main_amount", "1", r"^1interestincome|^1atotalordinary"),
        Box("capital_gains", "2a", r"^2atotalcapital", optional=True),
        Box("fed_withholding", "4", r"^4federalincometax"),
    ),
}

_ID_NUMBERS = {box.value for box in BOXES["w2"][:2]}

# Boxes 15 to 20 of a W-2 can hold a second line. Its name for each box:
_STATE_LINE = {
    "box_15_state": "state",
    "box_16_state_wages": "wages",
    "box_17_state_income_tax": "tax",
    "box_18_local_wages": "local_wages",
    "box_19_local_income_tax": "local_tax",
}


StateRow = Tuple[str, float, float, float, float]  # state, wages, tax, local wages, local tax


class _Line(NamedTuple):
    x: int
    y: int
    text: str
    wrapped: bool = False  # a title over two lines, which leaves its value further below


class Reading:
    """What stands under every title of one paper. A form printed several times on a page
    has several titles of each kind."""

    def __init__(self, text: str, doc_type: str) -> None:
        self.boxes = BOXES[doc_type]
        self.titles: Counter[str] = Counter()
        self.values: Dict[str, List[str]] = {box.field: [] for box in self.boxes}
        self.state_tables: List[Tuple[StateRow, ...]] = []  # one per copy with several lines
        self._homeless: List[float] = []  # amounts under no title
        self._elsewhere: List[str] = []  # numbers under other titles
        for page in re.split(r"^--- page \d+ ---$", text, flags=re.MULTILINE):
            self._read([
                _Line(int(x), int(y), line)
                for x, y, line in re.findall(r"^\[(\d+),(\d+)\] (.*)$", page, re.MULTILINE)
            ])

    def _read(self, lines: List[_Line]) -> None:
        titles: List[Tuple[_Line, Box | None]] = []
        used: List[_Line] = []  # lines that are titles or parts of one
        for line in lines:
            if line in used:
                continue
            box, title = self._box(line.text), line
            rest = _next_below(line, lines)
            if rest and rest.text.startswith("ID"):  # "State" and "ID" are one title, not Idaho
                used += [line, rest]
                titles.append((line, None))
                continue
            if not box and rest:
                box = self._box(f"{line.text} {rest.text}")
                if box:
                    used.append(rest)
                    title = _Line(line.x, rest.y, line.text, wrapped=True)
            if box:
                self.titles[box.field] += 1
            if box or _is_title(line.text):
                used.append(line)
                titles.append((title, box))
        under: Dict[int, List[_Line]] = {}
        for line in lines:
            if line not in used:
                owner = _title_of(line, [title for title, _ in titles])
                if owner is not None:
                    under.setdefault(owner, []).append(line)
                elif (found := re.fullmatch(_MONEY, line.text.strip())) and len(line.text) > 2:
                    # One or two digits alone are the number of a box, not an amount.
                    self._homeless.append(as_number(found[1]))
        for number, (title, box) in enumerate(titles):
            beneath = sorted(under.get(number, []), key=lambda line: line.y)
            if box is None:
                self._elsewhere += [_digits(line.text) for line in beneath]
                continue
            found_values = [
                found[1] for line in beneath if (found := re.fullmatch(box.value, line.text.strip()))
            ]
            if box.value == _MONEY and (inside := re.search(r" \$?(\d[\d,]*\.\d\d)$", title.text)):
                found_values.insert(0, inside[1])  # title and value in one line
            elif box.value in _ID_NUMBERS and (inside := re.fullmatch(box.value, title.text)):
                found_values.insert(0, inside[1])
            self.values[box.field] += found_values[:1]
        for title, box in titles:
            if box and box.field == "box_15_state":
                rest = [line for line in lines if line not in used]
                rows = _state_rows(title, box, titles, rest)
                if len(rows) > 1:
                    self.state_tables.append(rows)

    def _box(self, title: str) -> Box | None:
        plain = re.sub(r"[^a-z0-9]", "", title.lower())
        return next((box for box in self.boxes if re.search(box.title, plain)), None)

    def printed(self, box: Box) -> str | None:
        """The value most copies show; ``None`` if two are equally likely or none is there."""
        ranked = Counter(_same(box, value) for value in self.values[box.field]).most_common(2)
        if not ranked or (len(ranked) == 2 and ranked[0][1] == ranked[1][1]):
            return None
        return ranked[0][0]

    def state_rows(self) -> Tuple[StateRow, ...] | None:
        """The lines of boxes 15 to 20 when there are several, as most copies show them.

        Between two copies that differ, the one with more numbers counts: a number is easily
        missed, but none is read where the paper is empty.
        """
        def weight(table: Tuple[StateRow, ...]) -> Tuple[int, int]:
            return self.state_tables.count(table), sum(bool(cell) for row in table for cell in row)

        ranked = sorted(set(self.state_tables), key=weight, reverse=True)
        if len(ranked) > 1 and weight(ranked[0]) == weight(ranked[1]):
            return None
        return ranked[0] if ranked else None

    def may_be_here(self, amount: float) -> bool:
        """Whether an amount could belong to a box that seems empty: it is under no title."""
        return amount in self._homeless

    def is_elsewhere(self, number: str) -> bool:
        """Whether an identity number stands under another title, such as an account number."""
        return bool(number) and number in self._elsewhere


def _is_title(text: str) -> bool:
    """Titles have small letters or start with a box number; values are capitals or digits."""
    return bool(re.search(r"[a-z]{3}", text) or re.match(r"\d{1,2}[a-l]?\.? [A-Z]{3}|\d{1,2}[a-l]$|9$", text))


def _next_below(line: _Line, lines: List[_Line]) -> _Line | None:
    """The second half of a title that is broken over two lines."""
    for other in lines:
        if abs(other.x - line.x) <= 6 and 0 < other.y - line.y <= 20:
            return other if re.fullmatch(r"[A-Za-z ,.]+", other.text) else None
    return None


def _state_rows(
    title: _Line, box: Box, titles: List[Tuple[_Line, Box | None]], lines: List[_Line]
) -> Tuple[StateRow, ...]:
    """The table under "15 State": a row for each state code in that column."""
    column = sorted((line for line in lines if abs(line.x - title.x) <= 14), key=lambda line: line.y)
    ends = [other.y for other, _ in titles if abs(other.x - title.x) <= 14 and other.y > title.y]
    codes: List[Tuple[int, str]] = []
    for line in column:
        above = codes[-1][0] if codes else title.y
        code = re.fullmatch(box.value, line.text.strip())
        if code and 0 < line.y - above <= 45 and line.y < min(ends, default=line.y + 1):
            codes.append((line.y, code[1]))
    beside = [(other, b) for other, b in titles if b and abs(other.y - title.y) <= 6 and other.x > title.x]
    amounts: List[Dict[str, float]] = [{} for _ in codes]
    for line in lines:
        value = re.fullmatch(_MONEY, line.text.strip())
        over = max((o for o in beside if o[0].x <= line.x + 14), key=lambda o: o[0].x, default=None)
        for (y, _), row in zip(codes, amounts):
            if value and over and over[1] and abs(line.y - y) <= 4:
                row[over[1].field] = as_number(value[1])
    fields = list(_STATE_LINE)[1:]
    return tuple((code, *(row.get(f, 0.0) for f in fields)) for (_, code), row in zip(codes, amounts))  # type: ignore[misc]


def _title_of(value: _Line, titles: List[_Line]) -> int | None:
    best, nearest = None, 1000.0
    for number, title in enumerate(titles):
        right, down = value.x - title.x, value.y - title.y
        below = 0 < down <= (36 if title.wrapped else 26) and -14 <= right <= 230
        beside = -4 <= down <= 4 and right > 25
        distance = abs(down) + 0.15 * abs(right)
        if (below or beside) and distance < nearest:
            best, nearest = number, distance
    return best


def as_number(text: str) -> float:
    """"1,234.56" and also "1.234.56", which is how a blurred comma is read."""
    whole, cents = re.fullmatch(r"(.*?)(?:[.,](\d\d))?", text.strip("$ ")).groups()  # type: ignore[union-attr]
    return float(f"{re.sub(r'[^0-9]', '', whole) or 0}.{cents or '00'}")


def _same(box: Box, value: str) -> str:
    """One spelling for equal values."""
    if box.value == _MONEY or box.field in ("exemption_rate", "income_code"):
        return repr(as_number(value) if box.value == _MONEY else float(value))
    if box.value in _ID_NUMBERS:
        return _digits(value)
    return value.zfill(2) if box.value == _CODE else value


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def unreadable(text: str, doc_type: str) -> bool:
    """Numbers without their titles: a model would have to guess which is which."""
    reading = Reading(text, doc_type)
    return any(box.needed and not reading.titles[box.field] for box in reading.boxes)


def settle(data: BaseModel, text: str, doc_type: str) -> List[str]:
    """Correct ``data`` where the page says otherwise. Returns what the filer should compare."""
    reading = Reading(text, doc_type)
    changed: List[str] = []
    unsure: List[str] = []
    if doc_type == "w2" and (reading.state_tables or data.more_states):  # type: ignore[attr-defined]
        unsure += _settle_states(data, reading, changed)
    for box in reading.boxes:
        if box.field not in type(data).model_fields:
            continue
        answer = getattr(data, box.field)
        if reading.state_tables and box.field in _STATE_LINE:
            continue
        if not reading.titles[box.field]:
            if answer or not box.optional:
                unsure.append(box.number)
            continue
        printed = reading.printed(box)
        if printed is None:
            if reading.values[box.field]:
                unsure.append(box.number)
            elif isinstance(answer, (int, float)):
                if answer and reading.may_be_here(float(answer)):
                    unsure.append(box.number)
                elif answer:
                    _set(data, box.field, 0)
                    changed.append(box.number)
            elif answer and box.value in _ID_NUMBERS and not reading.is_elsewhere(_digits(answer)):
                unsure.append(box.number)
            elif answer:
                _set(data, box.field, "")
            continue
        if _same(box, str(answer)) != printed if isinstance(answer, str) else float(answer) != float(printed):
            _set(data, box.field, printed if isinstance(answer, str) else type(answer)(float(printed)))
            changed.append(box.number)
    notes = []
    if changed:
        notes.append(f"We were not sure about box {_list(changed)}. Please compare with your paper.")
    if unsure:
        notes.append(f"We could not check box {_list(unsure)}. Please compare with your paper.")
    return notes


def _settle_states(data: Any, reading: Reading, changed: List[str]) -> List[str]:
    """Boxes 15 to 20 with more than one line. Returns the boxes that stay unsure."""
    fields, parts = list(_STATE_LINE), list(_STATE_LINE.values())
    answered = [tuple(getattr(data, f) for f in fields)]
    answered += [tuple(getattr(line, p) for p in parts) for line in data.more_states]
    if not reading.state_tables:  # the page shows one line
        extra = [line for line, row in zip(data.more_states, answered[1:]) if row[1:3] != answered[0][1:3]]
        data.more_states = [line for line in extra if line.state and line.state != data.box_15_state]
        return ["15"] if data.more_states else []
    rows = reading.state_rows()
    if rows and sorted(rows) == sorted(answered):
        return []
    if not rows or not all(wages for _, wages, *_ in rows):
        return [] if tuple(answered) in reading.state_tables else ["15", "16", "17"]
    names = {box.field: box.number for box in reading.boxes}
    for n, field in enumerate(fields):
        if sorted(row[n] for row in rows if row[n]) != sorted(row[n] for row in answered if row[n]):
            changed.append(names[field])
        setattr(data, field, rows[0][n])
    if not changed:
        changed.append(names[fields[0]])
    line_type = type(data).model_fields["more_states"].annotation.__args__[0]  # type: ignore[union-attr]
    data.more_states = [line_type(**dict(zip(parts, row))) for row in rows[1:]]
    return []


def _set(data: BaseModel, field: str, value: Any) -> None:
    setattr(data, field, value)


def _list(numbers: List[str]) -> str:
    return numbers[0] if len(numbers) == 1 else f"{', '.join(numbers[:-1])} and {numbers[-1]}"

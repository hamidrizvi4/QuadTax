# DETERMINISTIC ZONE: NO LLM CALLS ALLOWED IN THIS FILE.
"""Names and addresses in letters the tax forms can print.

Every form font has the Western European letters (é, ü, ß). Anything else would print
as "?", so ś becomes s — and a script without Latin letters is refused when it is typed,
because a wrong name on a tax return is worse than one more question.
"""

from __future__ import annotations

import unicodedata

# Letters and marks that Unicode does not break down into a base letter.
_PLAIN = str.maketrans(
    {
        "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i", "ħ": "h", "Ħ": "H", "ŧ": "t",
        "Ŧ": "T", "ŋ": "n", "Ŋ": "N", "ə": "a", "Ə": "A", "ʻ": "'", "ʼ": "'", "ʹ": "'",
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2212": "-",
    }
)


def _prints(char: str) -> bool:
    try:
        char.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def printable(text: str) -> str:
    """``text`` with every letter the form fonts lack replaced by its plain form."""
    text = unicodedata.normalize("NFC", text).translate(_PLAIN)
    return "".join(
        char if _prints(char)
        else "".join(c for c in unicodedata.normalize("NFKD", char) if _prints(c))
        for char in text
    )


def lost_letters(text: str) -> str:
    """The characters of ``text`` that no form can print, e.g. Chinese or Arabic letters."""
    return "".join(c for c in text if not c.isspace() and not printable(c).strip()
                   and not unicodedata.category(c).startswith(("M", "C")))

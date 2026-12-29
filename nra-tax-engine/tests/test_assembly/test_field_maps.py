"""Every field map must point at fields that really exist in the vendored PDF.

A wrong name fails silently: the form renders with that line blank.
"""

import json
from pathlib import Path

import pytest
from pypdf import PdfReader

TEMPLATES = Path("assets/templates/2025")


def _names(pdf: Path) -> set:
    names = set()
    for page in PdfReader(str(pdf)).pages:
        for ref in page.get("/Annots") or []:
            node, parts = ref.get_object(), []
            while node is not None:
                if "/T" in node:
                    parts.append(node["/T"])
                node = node["/Parent"].get_object() if "/Parent" in node else None
            names.add(".".join(reversed(parts)))
    return names


def _targets(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _targets(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _targets(item)


@pytest.mark.parametrize("remap", sorted(TEMPLATES.glob("*_fields.json")), ids=lambda p: p.stem)
def test_every_mapped_field_exists(remap):
    pdf = TEMPLATES / f"{remap.stem.removesuffix('_fields')}.pdf"
    mapping = {k: v for k, v in json.loads(remap.read_text("utf-8")).items() if k[0] != "_"}
    unknown = set(_targets(mapping)) - _names(pdf)
    assert not unknown

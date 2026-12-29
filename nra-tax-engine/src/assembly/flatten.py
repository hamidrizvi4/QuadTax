"""Print form-field values into the page itself.

A merged packet has no AcroForm dictionary, and PDFium — the PDF engine inside
Chrome and Edge — draws no form fields without one: the filled return opened as
an empty form. Once the values are page content, every viewer and printer shows them.
"""

from __future__ import annotations

from pypdf import PageObject, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    RectangleObject,
)

_HIDDEN = 0b10  # annotation flag bit 2
_ONE_LINE = 16.0  # a field lower than this holds one line
_LIFT = 1.2


def flatten_page(writer: PdfWriter, page: PageObject) -> None:
    """Draw every widget of ``page`` (already owned by ``writer``) and remove it."""
    draw: list[str] = []
    keep = ArrayObject()
    xobjects = DictionaryObject()

    for ref in page.get("/Annots") or []:
        widget = ref.get_object()
        if widget.get("/Subtype") != "/Widget":
            keep.append(ref)
            continue
        if int(widget.get("/F", 0)) & _HIDDEN:
            continue
        rect = RectangleObject([float(n) for n in widget["/Rect"]])
        state = widget.get("/AS")
        if state is not None:
            if state != "/Off":
                draw.append(_cross(rect))
            continue
        appearance = widget.get("/AP", {}).get("/N")
        if appearance is None:
            continue
        stream = appearance.get_object()
        name = f"/QtField{len(xobjects)}"
        xobjects[NameObject(name)] = getattr(stream, "indirect_reference", None) or (
            writer._add_object(stream)
        )
        box = RectangleObject([float(n) for n in stream.get("/BBox", [0, 0, *rect.upper_right])])
        sx = rect.width / box.width if box.width else 1
        sy = rect.height / box.height if box.height else 1
        # pypdf sets one-line text so low that it touches the rule below it.
        lift = _LIFT if rect.height < _ONE_LINE else 0
        draw.append(
            f"q {sx:.4f} 0 0 {sy:.4f} {rect.left - box.left * sx:.3f} "
            f"{rect.bottom - box.bottom * sy + lift:.3f} cm {name} Do Q"
        )

    if draw:
        _append_content(writer, page, "\n".join(draw), xobjects)
    page[NameObject("/Annots")] = keep


def _cross(rect: RectangleObject) -> str:
    """An X drawn as lines: needs no symbol font, and New York asks for an X."""
    size = min(rect.width, rect.height) * 0.62
    x = (rect.left + rect.right - size) / 2
    y = (rect.bottom + rect.top - size) / 2
    return (
        f"q 0 0 0.502 RG {size * 0.17:.2f} w 1 J "
        f"{x:.2f} {y:.2f} m {x + size:.2f} {y + size:.2f} l "
        f"{x:.2f} {y + size:.2f} m {x + size:.2f} {y:.2f} l S Q"
    )


def _append_content(
    writer: PdfWriter, page: PageObject, operators: str, xobjects: DictionaryObject
) -> None:
    def stream(data: str):
        obj = DecodedStreamObject()
        obj.set_data(data.encode("ascii"))
        return writer._add_object(obj)

    contents = page.get("/Contents")
    existing = contents.get_object() if contents is not None else ArrayObject()
    parts = list(existing) if isinstance(existing, ArrayObject) else [page.raw_get("/Contents")]
    # q/Q around the original content, so its final transform cannot move the values.
    page[NameObject("/Contents")] = ArrayObject([stream("q"), *parts, stream(f"Q\n{operators}")])

    resources = DictionaryObject(page.get("/Resources", DictionaryObject()).get_object())
    merged = DictionaryObject(resources.get("/XObject", DictionaryObject()).get_object())
    merged.update(xobjects)
    resources[NameObject("/XObject")] = merged
    page[NameObject("/Resources")] = resources

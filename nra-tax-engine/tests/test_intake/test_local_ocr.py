"""The on-device reader itself, on a drawn page."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter

from src.intake import local_ocr
from src.intake.ocr_parser import DocumentParser


def test_reads_text_with_its_position():
    page = Image.new("RGB", (1000, 500), "white")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=28)
    draw.text((50, 50), "1 Wages, tips, other compensation", fill="black", font=font)
    draw.text((50, 100), "18,250.75", fill="black", font=font)
    draw.text((600, 400), "Form W-2", fill="black", font=font)

    text = local_ocr.read_page(page)
    assert "Wages" in text.splitlines()[0] and "Form W-2" in text.splitlines()[-1]
    x, y = map(int, text.splitlines()[-1][1:].split("]")[0].split(","))
    assert abs(x - 600) < 20 and abs(y - 810) < 40
    assert 18250.75 in local_ocr.amounts(text)
    assert local_ocr.read_page(Image.new("RGB", (400, 300), "white")) == ""


def test_coordinates_are_not_amounts():
    assert local_ocr.amounts("[450,940] 1,116.00") == [1116.0]


def _pdf(writer):
    buffer = BytesIO()
    writer.write(buffer)
    return DocumentParser().load(buffer.getvalue())


def test_a_value_typed_into_a_pdf_form_is_read_without_ocr():
    writer = PdfWriter(clone_from="assets/templates/2025/f8843.pdf")
    # Any text box on page 1 that is long enough for the marker.
    field = [n for n, f in writer.get_fields().items() if f.get("/FT") == "/Tx"][3]
    writer.update_page_form_field_values(writer.pages[0], {field: "ZEBRA 4711"}, auto_regenerate=False)
    doc = _pdf(writer)
    line = next(line for line in doc.text.splitlines() if "ZEBRA" in line)
    assert line.endswith("] ZEBRA 4711") and line.startswith("[")
    assert not doc.has_pictures


def test_a_scan_inside_a_pdf_still_needs_ocr():
    buffer = BytesIO()
    Image.new("RGB", (800, 1000), "white").save(buffer, "PDF")
    doc = DocumentParser().load(buffer.getvalue())
    assert doc.has_pictures and not doc.text

"""Opening uploads and reading page images, with real files."""

import os
import tempfile
import zlib
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter

from src.intake import local_ocr, open_upload
from src.intake.ocr_parser import DocumentParser, UnreadableDocumentError


@pytest.mark.parametrize("turned", [0, 90, 180, 270])
def test_reads_text_with_its_position(turned):
    page = Image.new("RGB", (1000, 500), "white")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=28)
    draw.text((50, 50), "1 Wages, tips, other compensation", fill="black", font=font)
    draw.text((50, 100), "18,250.75", fill="black", font=font)
    draw.text((600, 400), "Form W-2", fill="black", font=font)

    text = local_ocr.read_page(page.rotate(turned, expand=True))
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


# ---------------------------------------------------------------------------
# Files built to break whatever opens them
# ---------------------------------------------------------------------------


def _program(code):
    """Stands in for the program that opens files."""
    path = os.path.join(tempfile.mkdtemp(), "program.py")
    with open(path, "w", encoding="utf-8") as file:
        file.write(code)
    return path


def _drawn_pdf(size, drawing):
    """One page of ``size`` points with ``drawing`` as its content."""
    stream = zlib.compress(drawing)
    parts = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Contents 4 0 R>>" % (size, size),
        b"<</Length %d/Filter/FlateDecode>>stream\n%s\nendstream" % (len(stream), stream),
    ]
    out, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + b"xref\n0 5\n0000000000 65535 f \n%strailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (
        table, len(out)
    )


def test_a_giant_page_is_opened_small():
    (page,) = DocumentParser().load(_drawn_pdf(14400, b"0 0 9 9 re f")).pages
    assert max(page.size) == open_upload.MAX_SIDE


def test_a_file_that_takes_too_long_is_given_up(monkeypatch):
    program = "import time; time.sleep(60)"
    monkeypatch.setattr(open_upload, "SECONDS", 0.1)
    monkeypatch.setattr(open_upload, "__file__", _program(program))
    with pytest.raises(UnreadableDocumentError, match="too complicated"):
        DocumentParser().load(b"%PDF", "slow.pdf")


@pytest.mark.skipif(not hasattr(os, "fork"), reason="limits need a Unix system")
def test_memory_and_time_are_limited():
    """Run the real limits around two lines that ignore them."""
    for greedy in ("x = bytes(3 * open_upload.MEMORY)", "while True: pass"):
        code = f"open_upload.SECONDS = 1\nopen_upload.limit_this_program()\n{greedy}"
        path = _program(f"import sys; sys.path.insert(0, {os.path.dirname(open_upload.__file__)!r})\n"
                        f"import open_upload\n{code}")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(open_upload, "__file__", path)
            with pytest.raises(UnreadableDocumentError):
                DocumentParser().load(b"%PDF", "greedy.pdf")


def test_the_program_that_opens_files_has_no_keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    path = _program("import os, sys; sys.exit('OPENAI_API_KEY' in os.environ)")
    monkeypatch.setattr(open_upload, "__file__", path)
    with pytest.raises(ValueError, match="Expecting value"):  # it ran, and answered nothing
        DocumentParser().load(b"%PDF")


@pytest.mark.parametrize("data", [b"", b"MZ\x90", b"%PDF-1.7 broken", b"GIF89a" + bytes(99)])
def test_other_files_are_refused_politely(data):
    with pytest.raises(UnreadableDocumentError, match="^notes.txt (is not|cannot be)"):
        DocumentParser().load(data, "notes.txt")


def test_a_picture_with_too_many_pixels_is_refused():
    """1 bit per pixel: a small file, but opening it as a photo takes 24 times the memory."""
    buffer = BytesIO()
    Image.new("1", (8000, 7600)).save(buffer, "PNG")
    with pytest.raises(UnreadableDocumentError, match="too large"):
        DocumentParser().load(buffer.getvalue())


def test_a_photo_is_turned_as_the_camera_says():
    photo = Image.new("RGB", (4000, 3000), "white")
    exif = Image.Exif()
    exif[0x0112] = 6  # held upright
    buffer = BytesIO()
    photo.save(buffer, "JPEG", exif=exif)
    (page,) = DocumentParser().load(buffer.getvalue()).pages
    assert page.size == (1500, 2000)

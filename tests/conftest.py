import shutil
import subprocess

import pytest

from bookctl.db import Database


@pytest.fixture
def db():
    d = Database(":memory:")
    yield d
    d.close()


def _build_pdf_bytes(pages_text):
    """Hand-build a minimal, valid multi-page PDF with real text content
    (no external tools/libs needed — poppler/PyMuPDF can both read it)."""
    n = len(pages_text)
    font_obj = 3 + 2 * n
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>"}
    kids = " ".join(f"{3 + i} 0 R" for i in range(n))
    objs[2] = f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode()
    for i, text in enumerate(pages_text):
        page_obj = 3 + i
        content_obj = 3 + n + i
        objs[page_obj] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            f"/Resources << /Font << /F1 {font_obj} 0 R >> >> /Contents {content_obj} 0 R >>"
        ).encode()
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
        objs[content_obj] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )
    objs[font_obj] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"

    buf = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num in sorted(objs):
        offsets[num] = len(buf)
        buf += f"{num} 0 obj\n".encode() + objs[num] + b"\nendobj\n"
    xref_offset = len(buf)
    max_num = max(objs)
    buf += f"xref\n0 {max_num + 1}\n".encode()
    buf += b"0000000000 65535 f \n"
    for num in range(1, max_num + 1):
        buf += f"{offsets[num]:010d} 00000 n \n".encode()
    buf += (
        f"trailer\n<< /Size {max_num + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF"
    ).encode()
    return bytes(buf)


@pytest.fixture
def pdf_file(tmp_path):
    """A minimal real multi-page PDF with extractable text, no deps required."""
    path = tmp_path / "sample.pdf"
    path.write_bytes(_build_pdf_bytes(["Hello PDF Reader Test Page One", "Second Page Content Here"]))
    return str(path)


@pytest.fixture
def epub_file(tmp_path):
    """A minimal real EPUB with two chapters, built via ebooklib."""
    ebooklib = pytest.importorskip("ebooklib")
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("test-id-123")
    book.set_title("Test Book")
    book.set_language("en")

    c1 = epub.EpubHtml(title="Chapter 1", file_name="chap1.xhtml", lang="en")
    c1.content = "<html><body><h1>Chapter 1</h1><p>Hello EPUB Reader Test.</p></body></html>"
    c2 = epub.EpubHtml(title="Chapter 2", file_name="chap2.xhtml", lang="en")
    c2.content = "<html><body><h1>Chapter 2</h1><p>Second chapter content here.</p></body></html>"

    book.add_item(c1)
    book.add_item(c2)
    book.spine = [c1, c2]
    book.toc = [c1, c2]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    path = tmp_path / "sample.epub"
    epub.write_epub(str(path), book)
    return str(path)


@pytest.fixture
def djvu_file(tmp_path):
    """A minimal real single-page DJVU with an embedded hidden-text layer,
    built via c44 (image encode) + djvused (text layer injection)."""
    if not (shutil.which("c44") and shutil.which("djvused")):
        pytest.skip("c44/djvused not available")

    from PIL import Image

    ppm_path = tmp_path / "page.ppm"
    Image.new("RGB", (200, 200), color=(255, 255, 255)).save(ppm_path)

    djvu_path = tmp_path / "sample.djvu"
    result = subprocess.run(
        ["c44", str(ppm_path), str(djvu_path)], capture_output=True, timeout=30
    )
    if result.returncode != 0 or not djvu_path.is_file():
        pytest.skip("c44 encode failed")

    txt_script = tmp_path / "text.djvused"
    txt_script.write_text(
        '(page 0 0 200 200\n (line 10 180 190 195\n  (word 10 180 190 195 "Hello DJVU Reader Test")))\n'
    )
    result = subprocess.run(
        ["djvused", "-e", f"select 1; set-txt {txt_script}", "-s", str(djvu_path)],
        capture_output=True, timeout=30,
    )
    if result.returncode != 0:
        pytest.skip("djvused text injection failed")

    return str(djvu_path)


def make_book(**overrides):
    data = {
        "filepath": "/books/sample.pdf",
        "filename": "sample.pdf",
        "directory": "/books",
        "extension": "pdf",
        "filesize": 1000,
        "title": "Sample Title",
        "author": "Sample Author",
        "publisher": "",
        "subject": "",
        "pages": 10,
        "isbn": "",
        "year": "",
    }
    data.update(overrides)
    return data

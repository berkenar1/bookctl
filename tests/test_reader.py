from bookctl import reader


# ── Garbled-text heuristic ──────────────────────────────────────────────────

def test_is_garbled_text_normal_prose_is_not_garbled():
    assert not reader.is_garbled_text("This is a perfectly normal sentence of prose.")


def test_is_garbled_text_empty_is_not_garbled():
    assert not reader.is_garbled_text("")
    assert not reader.is_garbled_text("   \n  ")


def test_is_garbled_text_replacement_chars_are_garbled():
    assert reader.is_garbled_text("�" * 20)


def test_is_garbled_text_private_use_area_glyphs_are_garbled():
    # Common in math-heavy PDF extraction: custom glyphs remapped into the PUA.
    pua_soup = "".join(chr(0xE000 + i) for i in range(20))
    assert reader.is_garbled_text(pua_soup)


def test_is_garbled_text_mostly_normal_with_few_symbols_is_not_garbled():
    text = "The integral of f(x) dx equals the area under the curve for x in [a, b]."
    assert not reader.is_garbled_text(text)


def test_is_garbled_text_mixed_math_soup_crosses_threshold():
    normal = "Theorem "
    soup = "".join(chr(0xE000 + i) for i in range(30))
    assert reader.is_garbled_text(normal + soup)


# ── PDF (real fixture, no external deps required — poppler CLI fallback path) ──

def test_pdf_page_count(pdf_file):
    assert reader.get_page_count(pdf_file, "pdf") == 2


def test_pdf_page_text_first_page(pdf_file):
    text = reader.get_page_text(pdf_file, "pdf", 0)
    assert "Hello PDF Reader Test Page One" in text


def test_pdf_page_text_second_page(pdf_file):
    text = reader.get_page_text(pdf_file, "pdf", 1)
    assert "Second Page Content Here" in text


def test_pdf_page_text_out_of_range(pdf_file):
    assert reader.get_page_text(pdf_file, "pdf", 99) == ""


def test_pdf_page_image_returns_image(pdf_file):
    img = reader.get_page_image(pdf_file, "pdf", 0)
    assert img is not None
    assert img.size[0] > 0 and img.size[1] > 0


# ── EPUB (skipped automatically if ebooklib isn't installed) ───────────────

def test_epub_page_count(epub_file):
    assert reader.get_page_count(epub_file, "epub") == 2


def test_epub_page_text_first_chapter(epub_file):
    text = reader.get_page_text(epub_file, "epub", 0)
    assert "Hello EPUB Reader Test" in text
    assert "<p>" not in text and "<html>" not in text


def test_epub_page_text_second_chapter(epub_file):
    text = reader.get_page_text(epub_file, "epub", 1)
    assert "Second chapter content here" in text


def test_epub_page_image_always_none(epub_file):
    assert reader.get_page_image(epub_file, "epub", 0) is None


# ── DJVU (skipped automatically if c44/djvused/PIL aren't available) ───────

def test_djvu_page_count(djvu_file):
    assert reader.get_page_count(djvu_file, "djvu") == 1


def test_djvu_page_text(djvu_file):
    text = reader.get_page_text(djvu_file, "djvu", 0)
    assert "Hello DJVU Reader Test" in text


def test_djvu_page_image_returns_image(djvu_file):
    img = reader.get_page_image(djvu_file, "djvu", 0)
    assert img is not None
    assert img.size[0] > 0 and img.size[1] > 0


# ── Unsupported extension ───────────────────────────────────────────────────

def test_unsupported_extension_returns_empty():
    assert reader.get_page_count("/x.mobi", "mobi") == 0
    assert reader.get_page_text("/x.mobi", "mobi", 0) == ""
    assert reader.get_page_image("/x.mobi", "mobi", 0) is None

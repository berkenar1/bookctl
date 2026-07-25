from bookctl.ocr import (
    extract_isbn_from_text,
    isbn_from_filename,
    suggest_title,
    suggest_author,
)


def test_extract_isbn13_from_text():
    text = "Some header\nISBN-13: 978-3-030-87882-5\nmore text"
    assert extract_isbn_from_text(text) == "9783030878825"


def test_extract_isbn10_requires_keyword():
    text = "ISBN: 0-13-468599-7"
    assert extract_isbn_from_text(text) == "0134685997"


def test_extract_isbn_no_match():
    assert extract_isbn_from_text("no identifiers here") is None


def test_isbn_from_filename_bare():
    assert isbn_from_filename("9783030878825.pdf") == "9783030878825"


def test_isbn_from_filename_strips_copy_suffix():
    assert isbn_from_filename("9783030878825 (2).pdf") == "9783030878825"


def test_isbn_from_filename_not_isbn():
    assert isbn_from_filename("Riemannian_Geometry.pdf") is None


def test_suggest_title_skips_noise_lines():
    text = "Copyright 2020\nISBN 978-3-030-87882-5\nRiemannian Geometry\nmore text"
    assert suggest_title(text) == "Riemannian Geometry"


def test_suggest_title_empty_text():
    assert suggest_title("") is None


def test_suggest_author_by_pattern():
    text = "Some Title\nby Manfredo do Carmo\nmore text"
    assert suggest_author(text) == "Manfredo do Carmo"


def test_suggest_author_label_pattern():
    text = "Some Title\nAuthor: Manfredo do Carmo"
    assert suggest_author(text) == "Manfredo do Carmo"


def test_suggest_author_no_match():
    assert suggest_author("nothing relevant here") is None

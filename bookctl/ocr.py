"""OCR module for bookctl — extract text from PDF pages via Tesseract."""

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from .db import Database


def _try_fitz():
    try:
        import fitz
        return fitz
    except ImportError:
        return None


def ocr_pdf(filepath: str, pages: int = 1, dpi: int = 300) -> str:
    """
    Render first N pages of a PDF to images, run Tesseract OCR.
    Uses PyMuPDF if available, otherwise pdftoppm + tesseract CLI.
    Returns the extracted text.
    """
    fitz = _try_fitz()
    texts = []

    if fitz:
        try:
            doc = fitz.open(filepath)
            for i in range(min(pages, doc.page_count)):
                page = doc.load_page(i)
                # Render at specified DPI
                mat = fitz.Matrix(dpi / 72, dpi / 72)
                pix = page.get_pixmap(matrix=mat)
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    pix.save(tmp.name)
                    tmp_path = tmp.name
                try:
                    result = subprocess.run(
                        ["tesseract", tmp_path, "-", "--psm", "3"],
                        capture_output=True, text=True, timeout=60,
                    )
                    if result.returncode == 0:
                        texts.append(result.stdout)
                except (FileNotFoundError, subprocess.TimeoutExpired):
                    pass
                finally:
                    os.unlink(tmp_path)
            doc.close()
        except Exception:
            pass
    else:
        # Fallback: pdftoppm + tesseract
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                subprocess.run(
                    ["pdftoppm", "-png", "-r", str(dpi), "-l", str(pages),
                     filepath, os.path.join(tmpdir, "page")],
                    capture_output=True, timeout=120,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired):
                return ""

            for img in sorted(Path(tmpdir).glob("page-*.png")):
                try:
                    result = subprocess.run(
                        ["tesseract", str(img), "-", "--psm", "3"],
                        capture_output=True, text=True, timeout=60,
                    )
                    if result.returncode == 0:
                        texts.append(result.stdout)
                except (FileNotFoundError, subprocess.TimeoutExpired):
                    pass

    return "\n".join(texts).strip()


def suggest_title(ocr_text: str) -> Optional[str]:
    """
    Try to extract a likely book title from OCR text.
    Heuristic: first substantial line that looks title-like.
    """
    if not ocr_text:
        return None

    lines = []
    for line in ocr_text.splitlines():
        line = line.strip()
        # Skip empty, very short, or lines that look like headers/noise
        if len(line) < 4:
            continue
        if re.match(r"^[\d\s\.\-\—\–]+$", line):
            continue
        if re.match(r"^(copyright|isbn|all rights|published|printed)", line, re.I):
            continue
        if len(line) > 120:
            continue
        lines.append(line)

    if not lines:
        return None

    # Return the first meaningful line (likely the title)
    return lines[0]


def suggest_author(ocr_text: str) -> Optional[str]:
    """Try to find an author name from OCR text."""
    if not ocr_text:
        return None

    for line in ocr_text.splitlines():
        line = line.strip()
        # Pattern: "by Author Name" or "By Author Name"
        m = re.match(r"^[Bb]y\s+(.+)$", line)
        if m:
            return m.group(1).strip()
        # Pattern: "Author: Name"
        m = re.match(r"^[Aa]uthor[s]?\s*[:]\s*(.+)$", line)
        if m:
            return m.group(1).strip()

    return None


# ── ISBN extraction & online lookup ─────────────────────────────────────────

def extract_isbn_from_text(text: str) -> Optional[str]:
    """Find the first valid ISBN-13 or ISBN-10 in arbitrary text."""
    if not text:
        return None
    # ISBN-13: 978/979 prefix
    m = re.search(r'\b(97[89][\s\-]?(?:\d[\s\-]?){9}\d)\b', text)
    if m:
        return re.sub(r'[\s\-]', '', m.group(1))
    # ISBN-10 (preceded by "ISBN" keyword to reduce false positives)
    m = re.search(r'\bISBN[\s:\-]*((?:\d[\s\-]?){9}[\dXx])\b', text, re.I)
    if m:
        val = re.sub(r'[\s\-]', '', m.group(1))
        if len(val) == 10:
            return val
    return None


def isbn_from_filename(filename: str) -> Optional[str]:
    """Detect if the filename itself is an ISBN (common for Springer downloads)."""
    name = filename.rsplit(".", 1)[0]
    # Try stripping copy suffixes like -1, -2, (1), (2) first,
    # then fall back to original in case the suffix is actually part of the ISBN
    # (e.g. 978-3-030-87882-5 where -5 is the last ISBN group, not a copy marker).
    bare = re.sub(r'\s*[\(\-]\d{1,2}\)?$', '', name).strip()
    for candidate in [bare, name]:
        digits = re.sub(r'[\s\-]', '', candidate)
        if re.match(r'^97[89]\d{10}$', digits):
            return digits
    return None


def isbn_from_pdf_metadata(filepath: str) -> Optional[str]:
    """Try to extract ISBN from embedded PDF metadata fields (keywords, subject, etc.)."""
    fitz = _try_fitz()
    if fitz:
        try:
            doc = fitz.open(filepath)
            md = doc.metadata or {}
            doc.close()
            for field in ("keywords", "subject", "title", "producer"):
                isbn = extract_isbn_from_text(md.get(field) or "")
                if isbn:
                    return isbn
        except Exception:
            pass
    else:
        import subprocess
        try:
            out = subprocess.run(
                ["pdfinfo", filepath], capture_output=True, text=True, timeout=10
            )
            isbn = extract_isbn_from_text(out.stdout)
            if isbn:
                return isbn
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    return None


def lookup_isbn(isbn: str) -> Optional[dict]:
    """
    Look up book metadata by ISBN.
    Tries Open Library, CrossRef (good for Springer/academic), then Google Books.
    Returns dict with: title, author, publisher, year, isbn, subject, source
    """
    return _lookup_openlibrary(isbn) or _lookup_crossref(isbn) or _lookup_googlebooks(isbn)


def _lookup_crossref(isbn: str) -> Optional[dict]:
    """CrossRef API — excellent coverage of Springer and other academic publishers."""
    import urllib.request
    import json
    url = f"https://api.crossref.org/works?filter=isbn:{isbn}&rows=1"
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "bookctl/0.1 (academic book manager)"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        items = data.get("message", {}).get("items", [])
        if not items:
            return None
        w = items[0]
        authors = ", ".join(
            f"{a.get('given', '')} {a.get('family', '')}".strip()
            for a in w.get("author", [])
        )
        year = str(w.get("published", {}).get("date-parts", [[""]])[0][0])
        year = year if re.match(r'^\d{4}$', year) else ""
        subjects = ", ".join((w.get("subject") or [])[:5])
        titles = w.get("title", [])
        subtitle = w.get("subtitle", [])
        full_title = ": ".join(titles + subtitle) if subtitle else (titles[0] if titles else "")
        return {
            "title": full_title,
            "author": authors,
            "publisher": w.get("publisher", ""),
            "year": year,
            "isbn": isbn,
            "subject": subjects,
            "source": "CrossRef",
        }
    except Exception:
        return None


def _lookup_openlibrary(isbn: str) -> Optional[dict]:
    import urllib.request
    import json
    url = (
        f"https://openlibrary.org/api/books"
        f"?bibkeys=ISBN:{isbn}&format=json&jscmd=data"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "bookctl/0.1"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        book = data.get(f"ISBN:{isbn}")
        if not book:
            return None
        authors = ", ".join(a.get("name", "") for a in book.get("authors", []))
        publishers = ", ".join(p.get("name", "") for p in book.get("publishers", []))
        pub_date = book.get("publish_date", "") or ""
        year_m = re.search(r'\d{4}', pub_date)
        year = year_m.group(0) if year_m else ""
        subjects = ", ".join(
            (s.get("name", "") if isinstance(s, dict) else str(s))
            for s in book.get("subjects", [])[:5]
        )
        return {
            "title": book.get("title", ""),
            "author": authors,
            "publisher": publishers,
            "year": year,
            "isbn": isbn,
            "subject": subjects,
            "source": "Open Library",
        }
    except Exception:
        return None


def _lookup_googlebooks(isbn: str) -> Optional[dict]:
    import urllib.request
    import json
    url = f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "bookctl/0.1"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        items = data.get("items", [])
        if not items:
            return None
        info = items[0].get("volumeInfo", {})
        year = (info.get("publishedDate", "") or "")[:4]
        subjects = ", ".join((info.get("categories") or [])[:5])
        return {
            "title": info.get("title", ""),
            "author": ", ".join(info.get("authors", [])),
            "publisher": info.get("publisher", ""),
            "year": year if re.match(r'^\d{4}$', year) else "",
            "isbn": isbn,
            "subject": subjects,
            "source": "Google Books",
        }
    except Exception:
        return None


def run_ocr(db: Database, book_id: int, pages: int = 1) -> dict:
    """
    Run OCR on a book, store text in DB, return results.
    """
    book = db.get_book(book_id)
    if not book:
        raise ValueError(f"book not found: {book_id}")

    if book["extension"] != "pdf":
        raise ValueError(f"OCR currently supports PDF only (got: {book['extension']})")

    filepath = book["filepath"]
    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"file not found: {filepath}")

    text = ocr_pdf(filepath, pages=pages)
    if not text:
        return {"text": "", "suggested_title": None, "suggested_author": None}

    # Store in DB
    db.update_field(book_id, "ocr_text", text)

    return {
        "text": text,
        "suggested_title": suggest_title(text),
        "suggested_author": suggest_author(text),
    }

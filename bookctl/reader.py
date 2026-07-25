"""Page extraction for the in-terminal reader.

Text extraction is the primary path; get_page_image() is an explicit
fallback for pages with no extractable text layer (e.g. scanned PDFs/DJVU).
Follows the same "rich lib first, CLI tool fallback, never raise" convention
as scanner.py/ocr.py.
"""

import html as html_lib
import io
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

READER_EXTENSIONS = {"pdf", "epub", "djvu"}


def _try_fitz():
    try:
        import fitz
        return fitz
    except ImportError:
        return None


def _try_ebooklib():
    try:
        import ebooklib
        from ebooklib import epub
        return epub
    except ImportError:
        return None


def _try_pil():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None


def _strip_html(text: str) -> str:
    """Minimal HTML-to-text: drop tags/scripts/styles, unescape entities, collapse blank lines."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]*\n+", "\n\n", text)
    return text.strip()


# ── Page count ───────────────────────────────────────────────────────────

def get_page_count(filepath: str, ext: str) -> int:
    ext = ext.lower()
    if ext == "pdf":
        return _pdf_page_count(filepath)
    elif ext == "epub":
        return _epub_page_count(filepath)
    elif ext == "djvu":
        return _djvu_page_count(filepath)
    return 0


def _pdf_page_count(filepath: str) -> int:
    fitz = _try_fitz()
    if fitz:
        try:
            doc = fitz.open(filepath)
            count = doc.page_count
            doc.close()
            return count
        except Exception:
            pass
    try:
        out = subprocess.run(["pdfinfo", filepath], capture_output=True, text=True, timeout=10)
        for line in out.stdout.splitlines():
            k, _, v = line.partition(":")
            if k.strip().lower() == "pages" and v.strip().isdigit():
                return int(v.strip())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return 0


def _epub_page_count(filepath: str) -> int:
    epub = _try_ebooklib()
    if not epub:
        return 0
    try:
        book = epub.read_epub(filepath, options={"ignore_ncx": True})
        return len(list(book.spine))
    except Exception:
        return 0


def _djvu_page_count(filepath: str) -> int:
    try:
        out = subprocess.run(
            ["djvused", "-e", "n", filepath], capture_output=True, text=True, timeout=10
        )
        v = out.stdout.strip()
        if v.isdigit():
            return int(v)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return 0


# ── Page text ────────────────────────────────────────────────────────────

def get_page_text(filepath: str, ext: str, page_num: int) -> str:
    """0-indexed page number. For EPUB, one 'page' is one spine/chapter item."""
    ext = ext.lower()
    if ext == "pdf":
        return _pdf_page_text(filepath, page_num)
    elif ext == "epub":
        return _epub_page_text(filepath, page_num)
    elif ext == "djvu":
        return _djvu_page_text(filepath, page_num)
    return ""


def _pdf_page_text(filepath: str, page_num: int) -> str:
    fitz = _try_fitz()
    if fitz:
        try:
            doc = fitz.open(filepath)
            text = doc.load_page(page_num).get_text() if 0 <= page_num < doc.page_count else ""
            doc.close()
            return text.strip()
        except Exception:
            pass
    try:
        out = subprocess.run(
            ["pdftotext", "-f", str(page_num + 1), "-l", str(page_num + 1), filepath, "-"],
            capture_output=True, text=True, timeout=20,
        )
        return out.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""


def _epub_page_text(filepath: str, page_num: int) -> str:
    epub = _try_ebooklib()
    if not epub:
        return ""
    try:
        book = epub.read_epub(filepath, options={"ignore_ncx": True})
        spine = list(book.spine)
        if not (0 <= page_num < len(spine)):
            return ""
        idref = spine[page_num][0]
        item = book.get_item_with_id(idref)
        if item is None:
            return ""
        html = item.get_content().decode("utf-8", errors="replace")
        return _strip_html(html)
    except Exception:
        return ""


def _djvu_page_text(filepath: str, page_num: int) -> str:
    try:
        out = subprocess.run(
            ["djvutxt", f"--page={page_num + 1}", filepath],
            capture_output=True, text=True, timeout=20,
        )
        return out.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""


def _is_glyph_soup_char(c: str) -> bool:
    """True for codepoints math/symbol fonts commonly remap glyphs onto —
    PDF text extraction from these fonts yields these instead of real text."""
    if c == "�":  # replacement char: extractor gave up entirely
        return True
    cp = ord(c)
    # Private Use Areas (BMP + Supplementary A/B): the classic dumping ground
    # for custom math/symbol glyphs that have no real Unicode meaning.
    return 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0xFFFFD or 0x100000 <= cp <= 0x10FFFD


def is_garbled_text(text: str, threshold: float = 0.15) -> bool:
    """Heuristic for 'this extracted text is unusable' (typically math-heavy
    pages): PDF math fonts are frequently extracted as private-use-area glyphs
    or replacement chars rather than readable text. A high ratio of those over
    total non-whitespace characters means the text is glyph soup, not prose.
    """
    non_ws = [c for c in text if not c.isspace()]
    if not non_ws:
        return False
    bad = sum(1 for c in non_ws if _is_glyph_soup_char(c))
    return (bad / len(non_ws)) > threshold


# ── Page image (fallback) ───────────────────────────────────────────────

def get_page_image(filepath: str, ext: str, page_num: int, dpi: int = 120) -> "Optional[object]":
    """Render a page as a PIL Image. None if unavailable (no PIL, missing tool,
    or the format has no page-image concept, e.g. EPUB)."""
    ext = ext.lower()
    if ext == "pdf":
        return _pdf_page_image(filepath, page_num, dpi)
    elif ext == "djvu":
        return _djvu_page_image(filepath, page_num, dpi)
    return None


def _pdf_page_image(filepath: str, page_num: int, dpi: int):
    Image = _try_pil()
    if not Image:
        return None
    fitz = _try_fitz()
    if fitz:
        try:
            doc = fitz.open(filepath)
            if not (0 <= page_num < doc.page_count):
                doc.close()
                return None
            page = doc.load_page(page_num)
            mat = fitz.Matrix(dpi / 72, dpi / 72)
            pix = page.get_pixmap(matrix=mat)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            doc.close()
            return img
        except Exception:
            pass

    with tempfile.TemporaryDirectory() as tmpdir:
        prefix = os.path.join(tmpdir, "page")
        try:
            subprocess.run(
                ["pdftoppm", "-png", "-f", str(page_num + 1), "-l", str(page_num + 1),
                 "-r", str(dpi), filepath, prefix],
                capture_output=True, timeout=30,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
        pages = sorted(Path(tmpdir).glob("page-*.png"))
        if not pages:
            return None
        try:
            img = Image.open(pages[0])
            img.load()
            return img.convert("RGB")
        except Exception:
            return None


def _djvu_page_image(filepath: str, page_num: int, dpi: int):
    Image = _try_pil()
    if not Image:
        return None
    try:
        out = subprocess.run(
            ["ddjvu", "-format=ppm", f"-page={page_num + 1}", filepath, "-"],
            capture_output=True, timeout=30,
        )
        if out.returncode != 0 or not out.stdout:
            return None
        return Image.open(io.BytesIO(out.stdout)).convert("RGB")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None

"""Filesystem scanner and metadata extractor for bookctl."""

import fnmatch
import os
import re
from pathlib import Path
from typing import List, Optional, Set

from .db import Database

EBOOK_EXTENSIONS = {
    "pdf", "epub", "mobi", "djvu", "chm", "azw", "azw3",
    "fb2", "lit", "pdb", "cbr", "cbz", "oxps", "xps",
}


def _try_import_fitz():
    try:
        import fitz  # PyMuPDF
        return fitz
    except ImportError:
        return None


def _try_import_ebooklib():
    try:
        import ebooklib
        from ebooklib import epub
        return epub
    except ImportError:
        return None


def _clean_meta(val: Optional[str]) -> str:
    """Strip junk from metadata strings."""
    if not val:
        return ""
    val = val.strip()
    # Remove null bytes and control chars
    val = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", val)
    # Collapse whitespace
    val = re.sub(r"\s+", " ", val)
    return val[:500]  # cap length


def _title_from_filename(filename: str) -> str:
    """Derive a readable title from the filename."""
    name = filename.rsplit(".", 1)[0]
    name = re.sub(r"[_\-]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def extract_pdf_metadata(filepath: str) -> dict:
    """Extract metadata from a PDF using PyMuPDF, falling back to pdfinfo."""
    meta = {"pages": 0}
    fitz = _try_import_fitz()

    if fitz:
        try:
            doc = fitz.open(filepath)
            md = doc.metadata or {}
            meta["title"] = _clean_meta(md.get("title", ""))
            meta["author"] = _clean_meta(md.get("author", ""))
            meta["publisher"] = _clean_meta(md.get("producer", ""))
            meta["subject"] = _clean_meta(md.get("subject", ""))
            meta["pages"] = doc.page_count
            # Try to extract year from creation date
            cdate = md.get("creationDate", "")
            if cdate:
                m = re.search(r"(\d{4})", cdate)
                if m:
                    meta["year"] = m.group(1)
            # Try keywords for subject fallback
            kw = _clean_meta(md.get("keywords", ""))
            if kw and not meta["subject"]:
                meta["subject"] = kw
            doc.close()
        except Exception:
            pass
    else:
        # Fallback: pdfinfo (poppler-utils)
        meta = _extract_via_pdfinfo(filepath)

    return meta


def _extract_via_pdfinfo(filepath: str) -> dict:
    """Fallback extraction using pdfinfo CLI."""
    import subprocess
    meta = {"pages": 0}
    try:
        out = subprocess.run(
            ["pdfinfo", filepath], capture_output=True, text=True, timeout=10
        )
        for line in out.stdout.splitlines():
            k, _, v = line.partition(":")
            k = k.strip().lower()
            v = v.strip()
            if k == "title":
                meta["title"] = _clean_meta(v)
            elif k == "author":
                meta["author"] = _clean_meta(v)
            elif k == "subject":
                meta["subject"] = _clean_meta(v)
            elif k == "pages":
                meta["pages"] = int(v) if v.isdigit() else 0
            elif k == "creationdate":
                m = re.search(r"(\d{4})", v)
                if m:
                    meta["year"] = m.group(1)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return meta


def extract_epub_metadata(filepath: str) -> dict:
    """Extract metadata from an EPUB using ebooklib, falling back to exiftool."""
    meta = {"pages": 0}
    epub = _try_import_ebooklib()

    if epub:
        try:
            book = epub.read_epub(filepath, options={"ignore_ncx": True})
            _get = lambda field: _clean_meta(
                (book.get_metadata("DC", field) or [("",)])[0][0]
                if book.get_metadata("DC", field) else ""
            )
            meta["title"] = _get("title")
            meta["author"] = _get("creator")
            meta["publisher"] = _get("publisher")
            meta["subject"] = _get("subject")
            meta["year"] = ""
            date_meta = book.get_metadata("DC", "date")
            if date_meta:
                m = re.search(r"(\d{4})", str(date_meta[0][0]))
                if m:
                    meta["year"] = m.group(1)
            # ISBN from identifiers
            ids = book.get_metadata("DC", "identifier") or []
            for ident in ids:
                val = str(ident[0])
                if re.match(r"^(97[89])?\d{9}[\dXx]$", val.replace("-", "")):
                    meta["isbn"] = val
                    break
        except Exception:
            pass
    else:
        meta = _extract_via_exiftool(filepath)

    return meta


def _extract_via_exiftool(filepath: str) -> dict:
    """Fallback extraction using exiftool CLI."""
    import subprocess
    meta = {"pages": 0}
    try:
        out = subprocess.run(
            ["exiftool", "-Title", "-Author", "-Creator", "-Publisher",
             "-Subject", "-Description", "-CreateDate", "-ISBN", filepath],
            capture_output=True, text=True, timeout=10,
        )
        for line in out.stdout.splitlines():
            k, _, v = line.partition(":")
            k = k.strip().lower()
            v = v.strip()
            if "title" in k and not meta.get("title"):
                meta["title"] = _clean_meta(v)
            elif k in ("author", "creator") and not meta.get("author"):
                meta["author"] = _clean_meta(v)
            elif "publisher" in k:
                meta["publisher"] = _clean_meta(v)
            elif k in ("subject", "description") and not meta.get("subject"):
                meta["subject"] = _clean_meta(v)
            elif "date" in k:
                m = re.search(r"(\d{4})", v)
                if m:
                    meta["year"] = m.group(1)
            elif "isbn" in k:
                meta["isbn"] = _clean_meta(v)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return meta


def extract_metadata(filepath: str, extension: str) -> dict:
    """Route to the right extractor based on file extension."""
    ext = extension.lower()
    if ext == "pdf":
        return extract_pdf_metadata(filepath)
    elif ext == "epub":
        return extract_epub_metadata(filepath)
    else:
        return _extract_via_exiftool(filepath)


def _load_exclude_file(db_dir: Path) -> List[str]:
    """Load exclude patterns from ~/.bookctl/exclude (one per line)."""
    exclude_file = db_dir / "exclude"
    if not exclude_file.is_file():
        return []
    patterns = []
    with open(exclude_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
    return patterns


def _should_exclude(path: str, name: str, patterns: List[str]) -> bool:
    """Check if a directory should be excluded.

    Patterns can be:
      - A bare name:         node_modules   (matches any dir with that name)
      - A glob:              build*         (fnmatch against the dir name)
      - An absolute path:    /home/user/junk
      - A relative prefix:   .cache/pip     (matched against the path suffix)
    """
    for pat in patterns:
        pat = os.path.expanduser(pat)
        if pat.startswith("/"):
            # Absolute path match: check for exact match or child match
            # We resolve it to match the resolved 'path' from os.walk
            try:
                pat_norm = str(Path(pat).resolve())
            except Exception:
                pat_norm = os.path.normpath(pat)
            
            if path == pat_norm or path.startswith(pat_norm + os.sep):
                return True
        elif os.sep in pat:
            # Path fragment match (e.g. .cache/pip)
            pat_norm = pat.rstrip(os.sep)
            if pat_norm in path:
                return True
        else:
            # Bare name or glob against directory name
            if fnmatch.fnmatch(name, pat):
                return True
    return False


def scan_directory(db: Database, scan_dir: str, verbose: bool = False,
                   progress_cb=None, exclude: Optional[List[str]] = None) -> dict:
    """
    Walk scan_dir, find all ebook files, extract metadata, upsert into db.

    exclude: list of directory patterns to skip. Merged with patterns from
             ~/.bookctl/exclude (one pattern per line, # comments allowed).

    Returns stats dict.
    """
    scan_path = Path(scan_dir).expanduser().resolve()
    if not scan_path.is_dir():
        raise FileNotFoundError(f"not a directory: {scan_path}")

    # Merge CLI excludes with config file excludes
    all_excludes = list(_load_exclude_file(db.db_path.parent))
    if exclude:
        all_excludes.extend(exclude)

    counts = {"found": 0, "new": 0, "updated": 0, "skipped": 0, "errors": 0}

    for root, dirs, files in os.walk(str(scan_path)):
        # Skip hidden directories and excluded directories
        dirs[:] = [
            d for d in dirs
            if not d.startswith(".")
            and not _should_exclude(os.path.join(root, d), d, all_excludes)
        ]

        for fname in files:
            ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
            if ext not in EBOOK_EXTENSIONS:
                continue

            filepath = os.path.join(root, fname)
            counts["found"] += 1

            try:
                stat = os.stat(filepath)
                filesize = stat.st_size
            except OSError:
                counts["errors"] += 1
                continue

            # Check if already in DB and unchanged
            existing = db.fetchone(
                "SELECT id, filesize FROM books WHERE filepath = ?", (filepath,)
            )
            if existing and existing["filesize"] == filesize:
                counts["skipped"] += 1
                if progress_cb:
                    progress_cb("skip", fname, counts)
                continue

            # Extract metadata
            try:
                meta = extract_metadata(filepath, ext)
            except Exception:
                meta = {}
                counts["errors"] += 1

            title = meta.get("title", "")
            if not title or title.isspace():
                title = _title_from_filename(fname)

            data = {
                "filepath": filepath,
                "filename": fname,
                "directory": root,
                "extension": ext,
                "filesize": filesize,
                "title": title,
                "author": meta.get("author", ""),
                "publisher": meta.get("publisher", ""),
                "subject": meta.get("subject", ""),
                "pages": meta.get("pages", 0),
                "isbn": meta.get("isbn", ""),
                "year": meta.get("year", ""),
            }

            was_new = existing is None
            db.upsert_book(data)

            if was_new:
                counts["new"] += 1
            else:
                counts["updated"] += 1

            if progress_cb:
                progress_cb("new" if was_new else "update", fname, counts)

    return counts

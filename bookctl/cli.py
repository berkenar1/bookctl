"""CLI output formatting and command implementations for bookctl."""

import csv
import io
import json
import os
import re
import sys

from .db import Database
from .ocr import run_ocr

# ── ANSI colors ──────────────────────────────────────────────────────────────

RED = "\033[0;31m"
GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
BLUE = "\033[0;34m"
CYAN = "\033[0;36m"
BOLD = "\033[1m"
DIM = "\033[2m"
NC = "\033[0m"

# Disable colors if not a tty
if not sys.stdout.isatty():
    RED = GREEN = YELLOW = BLUE = CYAN = BOLD = DIM = NC = ""


def info(msg):
    print(f"{BLUE}::{NC} {msg}")

def success(msg):
    print(f"{GREEN}::{NC} {msg}")

def warn(msg):
    print(f"{YELLOW}warning:{NC} {msg}", file=sys.stderr)

def error(msg):
    print(f"{RED}error:{NC} {msg}", file=sys.stderr)

def human_size(size):
    if size >= 1073741824:
        return f"{size / 1073741824:.1f} GB"
    elif size >= 1048576:
        return f"{size / 1048576:.1f} MB"
    elif size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


# ── Commands ─────────────────────────────────────────────────────────────────

def cmd_scan(db: Database, scan_dir: str, verbose: bool, exclude: list = None):
    from .scanner import scan_directory

    def progress(action, fname, counts):
        if verbose:
            if action == "skip":
                print(f"  {DIM}skip: {fname}{NC}")
            elif action == "new":
                print(f"  {GREEN}add:{NC} {fname}")
            elif action == "update":
                print(f"  {YELLOW}update:{NC} {fname}")
        else:
            total = counts["found"]
            if total % 50 == 0:
                print(f"\r  {DIM}processed {total} files...{NC}", end="", flush=True)

    info(f"scanning {scan_dir} for ebooks...")
    counts = scan_directory(db, scan_dir, verbose=verbose, progress_cb=progress, exclude=exclude)

    if not verbose:
        print("\r" + " " * 40 + "\r", end="")

    success("scan complete")
    info(f"  found: {counts['found']}  new: {counts['new']}  "
         f"updated: {counts['updated']}  skipped: {counts['skipped']}  "
         f"errors: {counts['errors']}")
    info(f"  total in library: {db.count_books()}")


def cmd_search(db: Database, query: str, field: str = None):
    if field:
        books = db.search_field(field, query)
    else:
        books = db.search_fts(query)

    _print_book_list(books)


def cmd_list(db: Database, order="title", ext=None, label=None,
             author=None, subject=None, publisher=None, title=None,
             no_location=False, limit=50, offset=0):
    books = db.list_books(
        order=order, ext=ext, label=label, author=author,
        subject=subject, publisher=publisher, title=title,
        limit=limit, offset=offset,
    )
    _print_book_list(books, show_path=not no_location)


def _print_book_list(books, show_path=True):
    if not books:
        print(f"  {DIM}no results found{NC}")
        return

    for b in books:
        print(
            f"{BOLD}{b['id']:>5}{NC} {CYAN}[{b['extension']}]{NC} "
            f"{BOLD}{b['title'] or '(untitled)'}{NC}",
            end="",
        )
        if b["author"]:
            print(f" {DIM}by {b['author']}{NC}", end="")
        if b["subject"]:
            print(f" {DIM}({b['subject'][:40]}){NC}", end="")
        print()
        if show_path:
            print(f"      {DIM}{b['directory']}/{b['filename']}{NC}")

    print(f"\n  {DIM}{len(books)} result(s){NC}")


def cmd_info(db: Database, book_id: int):
    book = db.get_book(book_id)
    if not book:
        error(f"book not found: {book_id}")
        return

    labels = db.get_book_labels(book_id)
    label_str = ", ".join(f"[{l['name']}]" for l in labels) if labels else "(none)"

    print()
    print(f"{BOLD}Book #{book['id']}{NC}")
    for lbl, val in [
        ("Title", book["title"]),
        ("Author", book["author"] or "(unknown)"),
        ("Publisher", book["publisher"] or "(unknown)"),
        ("Subject", book["subject"] or "(unset)"),
        ("Year", book["year"] or "(unknown)"),
        ("ISBN", book["isbn"] or "(none)"),
        ("Pages", str(book["pages"])),
        ("Format", book["extension"]),
        ("Size", human_size(book["filesize"])),
        ("File", book["filename"]),
        ("Directory", book["directory"]),
        ("Added", book["added_at"]),
        ("Labels", label_str),
    ]:
        print(f"  {CYAN}{lbl + ':':<14}{NC} {val}")
    print()


def cmd_edit(db: Database, book_id: int, field: str, value: str):
    try:
        db.update_field(book_id, field, value)
        success(f"updated {field} for book #{book_id}")
    except ValueError as e:
        error(str(e))


def cmd_label(db: Database, action: str, args: list):
    if action in ("add", "create"):
        if not args:
            error("usage: bookctl label add <name>")
            return
        db.create_label(args[0])
        success(f"label created: {args[0]}")

    elif action in ("rm", "remove", "delete"):
        if not args:
            error("usage: bookctl label rm <name>")
            return
        db.delete_label(args[0])
        success(f"label removed: {args[0]}")

    elif action in ("ls", "list"):
        labels = db.list_labels()
        if not labels:
            print(f"  {DIM}no labels{NC}")
            return
        print(f"\n{BOLD}Labels:{NC}")
        for l in labels:
            print(f"  {GREEN}{l['name']:<30}{NC} {DIM}({l['book_count']} books){NC}")
        print()

    elif action == "tag":
        if len(args) < 2:
            error("usage: bookctl label tag <book_id> <label_name>")
            return
        try:
            book_id = int(args[0])
        except ValueError:
            error(f"invalid book id: {args[0]}")
            return
        db.tag_book(book_id, args[1])
        success(f"tagged book #{book_id} with [{args[1]}]")

    elif action == "untag":
        if len(args) < 2:
            error("usage: bookctl label untag <book_id> <label_name>")
            return
        try:
            book_id = int(args[0])
        except ValueError:
            error(f"invalid book id: {args[0]}")
            return
        db.untag_book(book_id, args[1])
        success(f"untagged book #{book_id} from [{args[1]}]")

    else:
        error(f"unknown label action: {action}")


def cmd_ocr(db: Database, book_id: int, pages: int = 1):
    info(f"running OCR on book #{book_id} ({pages} page(s))...")
    try:
        result = run_ocr(db, book_id, pages=pages)
    except (ValueError, FileNotFoundError) as e:
        error(str(e))
        return

    if not result["text"]:
        warn("OCR produced no text")
        return

    success("OCR text stored in database")
    book = db.get_book(book_id)

    print(f"\n{BOLD}OCR Preview (first 500 chars):{NC}")
    print(result["text"][:500])
    print()

    if result["suggested_title"]:
        print(f"{CYAN}Suggested title:{NC} {result['suggested_title']}")
    if result["suggested_author"]:
        print(f"{CYAN}Suggested author:{NC} {result['suggested_author']}")
    print(f"{DIM}Current filename:{NC} {book['filename']}")
    print()


def cmd_ocr_batch(db: Database, threshold: int = 5):
    info(f"finding poorly-named files (< {threshold} meaningful words)...")
    books = db.find_poorly_named(threshold)

    if not books:
        success("no poorly-named files found")
        return

    for b in books:
        print(f"  {YELLOW}poor name:{NC} {b['filename']}")
        resp = input("  Run OCR? [y/N/q] ").strip().lower()
        if resp == "q":
            return
        elif resp == "y":
            cmd_ocr(db, b["id"], pages=1)


def cmd_rename(db: Database, book_id: int, new_name: str):
    book = db.get_book(book_id)
    if not book:
        error(f"book not found: {book_id}")
        return

    if not os.path.isfile(book["filepath"]):
        error(f"file not found: {book['filepath']}")
        return

    ext = book["extension"]
    if not new_name.endswith(f".{ext}"):
        new_name = f"{new_name}.{ext}"

    new_path = os.path.join(book["directory"], new_name)
    if os.path.exists(new_path):
        error(f"target already exists: {new_path}")
        return

    print(f"{YELLOW}Rename:{NC}")
    print(f"  {DIM}from:{NC} {book['filepath']}")
    print(f"  {DIM}to:  {NC} {new_path}")
    resp = input(f"\n{BOLD}Proceed? [y/N]{NC} ").strip().lower()

    if resp in ("y", "yes"):
        try:
            os.rename(book["filepath"], new_path)
            db.rename_book(book_id, new_path, new_name)
            success(f"renamed book #{book_id}")
        except OSError as e:
            error(f"rename failed: {e}")
    else:
        info("cancelled")


def cmd_stats(db: Database):
    s = db.stats()
    print(f"\n{BOLD}Library Statistics{NC}")
    print(f"  {CYAN}{'Total books:':<20}{NC} {s['total']}")
    print(f"  {CYAN}{'Total labels:':<20}{NC} {s['labels']}")
    print(f"  {CYAN}{'Database:':<20}{NC} {db.db_path}")

    print(f"\n{BOLD}By format:{NC}")
    for ext, count in s["by_ext"]:
        print(f"  {CYAN}{ext:<10}{NC} {count}")

    if s["by_author"]:
        print(f"\n{BOLD}Top authors:{NC}")
        for author, count in s["by_author"]:
            print(f"  {DIM}{author:<40}{NC} {count}")

    print(f"\n  {CYAN}{'Total size:':<20}{NC} {human_size(s['total_size'])}\n")


def cmd_dupes(db: Database):
    dupes = db.find_dupes()
    if not dupes:
        print(f"  {DIM}no duplicates found{NC}")
        return

    print(f"\n{BOLD}Potential duplicates (by title):{NC}\n")
    for d in dupes:
        print(f"  {CYAN}{d['ltitle']}{NC} {DIM}({d['cnt']} copies, ids: {d['ids']}){NC}")
    print()


def cmd_prune(db: Database):
    info("pruning entries for missing files...")
    removed = db.prune_missing()
    for path in removed:
        print(f"  {RED}removed:{NC} {path}")
    success(f"pruned {len(removed)} entries")


def _make_filename(meta: dict, ext: str, suffix: int = 0) -> str:
    """Build a clean filename from metadata: 'Title - Author.ext'"""
    title = meta.get("title", "").strip()
    author = meta.get("author", "").strip()

    # Use only first author when there are multiple (comma or 'and'-separated)
    if author:
        first_author = re.split(r',|\band\b', author, maxsplit=1)[0].strip()
    else:
        first_author = ""

    if title and first_author:
        name = f"{title} - {first_author}"
    elif title:
        name = title
    elif first_author:
        name = first_author
    else:
        name = "untitled"

    if suffix:
        name += f" ({suffix})"

    # Sanitize filesystem-unsafe characters
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name)
    name = re.sub(r'\s+', ' ', name).strip()
    name = name[:180]

    return f"{name}.{ext}"


def cmd_isbn_batch(db: Database, directory: str, pages: int = 2, dry_run: bool = False, all_books: bool = False):
    """
    For books under `directory`:
      1. Extract ISBN from filename or OCR text
      2. Look up metadata online (Open Library → CrossRef → Google Books)
      3. Show current vs proposed metadata + rename
      4. Ask [y/N/q] before applying
    With all_books=False (default): only processes books with missing/ISBN-style titles.
    With all_books=True (--all): tries every PDF — articles without ISBNs are skipped naturally.
    """
    from .ocr import ocr_pdf, extract_isbn_from_text, isbn_from_filename, isbn_from_pdf_metadata, lookup_isbn
    import os

    scan_dir = os.path.realpath(os.path.expanduser(directory))
    info(f"scanning DB for books under {scan_dir}...")

    books = db.fetchall(
        "SELECT * FROM books WHERE directory LIKE ?",
        (scan_dir + "%",),
    )

    if not books:
        warn(f"no books found in DB for that directory. Run: bookctl scan {directory}")
        return

    if all_books:
        # Try every file — ISBN lookup acts as the natural article filter
        candidates = list(books)
        info(f"--all mode: trying all {len(candidates)} book(s) (articles without ISBNs will be skipped)")
    else:
        # Narrow mode: only files with missing or ISBN-style titles
        candidates = []
        for b in books:
            title = (b["title"] or "").strip()
            is_isbn_title = bool(re.match(r'^97[89][\d\- ]+$', title))
            is_isbn_fname = bool(isbn_from_filename(b["filename"]))
            if not title or is_isbn_title or is_isbn_fname:
                candidates.append(b)

    if not candidates:
        success("no candidates found in this directory")
        return

    info(f"found {len(candidates)} candidate(s) — processing...")
    if dry_run:
        warn("dry-run mode: no changes will be applied")
    print()

    applied = skipped = 0

    for b in candidates:
        filepath = b["filepath"]
        filename = b["filename"]

        if not os.path.isfile(filepath):
            warn(f"file missing on disk, skipping: {filepath}")
            skipped += 1
            continue

        print(f"{BOLD}File:{NC} {DIM}{filepath}{NC}")

        # ── Step 1: ISBN from filename ───────────────────────────────────
        isbn = isbn_from_filename(filename)
        # ── Step 1.5: ISBN from embedded PDF metadata ───────────────────────
        if not isbn and b["extension"] == "pdf":
            isbn = isbn_from_pdf_metadata(filepath)
        # ── Step 2: ISBN from stored OCR text ───────────────────────────
        if not isbn and b["ocr_text"]:
            isbn = extract_isbn_from_text(b["ocr_text"])

        # ── Step 3: OCR first N pages for ISBN ──────────────────────────
        if not isbn and b["extension"] == "pdf":
            print(f"  {DIM}running OCR ({pages} page(s))...{NC}", end="", flush=True)
            try:
                text = ocr_pdf(filepath, pages=pages)
                if text:
                    db.update_field(b["id"], "ocr_text", text)
                    isbn = extract_isbn_from_text(text)
                print(" done" if text else " (no text extracted)")
            except Exception as e:
                print(f" failed ({e})")

        if not isbn:
            print(f"  {YELLOW}no ISBN found — skipping{NC}\n")
            skipped += 1
            continue

        print(f"  {CYAN}ISBN:{NC}  {isbn}")
        print(f"  {DIM}looking up online...{NC}", end="", flush=True)

        meta = lookup_isbn(isbn)

        if not meta:
            print(f" {YELLOW}not found in Open Library or Google Books{NC}\n")
            skipped += 1
            continue

        print(f" {GREEN}found ({meta['source']}){NC}")
        print(f"  {CYAN}Auto-classified as:{NC} {GREEN}book{NC} (ISBN confirmed online)")
        print()

        # ── Show current vs proposed ─────────────────────────────────────
        rows = [
            ("title",     b["title"],     meta.get("title", "")),
            ("author",    b["author"],    meta.get("author", "")),
            ("publisher", b["publisher"], meta.get("publisher", "")),
            ("year",      b["year"],      meta.get("year", "")),
            ("subject",   b["subject"],   meta.get("subject", "")),
        ]
        print(f"  {'Field':<12} {'Current':<35} {'Proposed'}")
        print(f"  {DIM}{'-'*12} {'-'*35} {'-'*35}{NC}")
        for field, cur, prop in rows:
            cur_s = (cur or "(empty)")[:34]
            prop_s = (prop or "(empty)")[:34]
            color = GREEN if prop and prop != cur else DIM
            print(f"  {CYAN}{field:<12}{NC} {DIM}{cur_s:<35}{NC} {color}{prop_s}{NC}")

        # Find a free target filename, appending (2), (3)... if needed
        new_filename = _make_filename(meta, b["extension"])
        new_filepath = os.path.join(b["directory"], new_filename)
        suffix = 1
        while os.path.exists(new_filepath) and new_filepath != filepath:
            suffix += 1
            new_filename = _make_filename(meta, b["extension"], suffix=suffix)
            new_filepath = os.path.join(b["directory"], new_filename)

        print()
        print(f"  {BOLD}Rename:{NC}  {DIM}{filename}{NC}")
        print(f"           {CYAN}→ {new_filename}{NC}")
        print()

        if dry_run:
            print(f"  {DIM}[dry-run — skipping]{NC}\n")
            continue

        resp = input(f"  Apply? [y/N/q] ").strip().lower()
        print()

        if resp == "q":
            info("aborted")
            return
        elif resp != "y":
            skipped += 1
            continue

        # ── Apply metadata ───────────────────────────────────────────────
        for field in ("title", "author", "publisher", "year", "isbn", "subject"):
            val = meta.get(field, "").strip()
            if val:
                db.update_field(b["id"], field, val)
        db.set_doc_type(b["id"], "book")
        # ── Rename file ──────────────────────────────────────────────────
        if new_filename != filename:
            try:
                os.rename(filepath, new_filepath)
                db.rename_book(b["id"], new_filepath, new_filename)
                success(f"renamed → {new_filename}")
            except OSError as e:
                warn(f"rename failed ({e}) — metadata updated anyway")
        else:
            success("metadata updated (filename already correct)")

        applied += 1
        print()

    print()
    success(f"done — {GREEN}{applied} applied{NC}, {DIM}{skipped} skipped{NC}")


def cmd_export(db: Database, fmt: str = "csv", outfile: str = None):
    from pathlib import Path
    default_dir = db.db_path.parent
    if not outfile:
        outfile = str(default_dir / f"library_export.{fmt}")

    books = db.fetchall("SELECT * FROM books ORDER BY title")

    if fmt == "csv":
        with open(outfile, "w", newline="") as f:
            if books:
                writer = csv.writer(f)
                writer.writerow(books[0].keys())
                for b in books:
                    writer.writerow([b[k] for k in b.keys()])

    elif fmt == "json":
        with open(outfile, "w") as f:
            data = [dict(b) for b in books]
            json.dump(data, f, indent=2, default=str)

    else:
        error(f"unsupported format: {fmt} (use csv or json)")
        return

    success(f"exported to {outfile}")


def cmd_arrange_shelf(db: Database, dedup: bool = False, merge: bool = False,
                      dry_run: bool = False, delete_files: bool = False,
                      auto_yes: bool = False):
    """Arrange the shelf: deduplicate exact copies and/or merge same-title entries."""
    if not dedup and not merge:
        info("specify --dedup and/or --merge")
        return

    if dedup:
        _arrange_dedup(db, dry_run=dry_run, delete_files=delete_files, auto_yes=auto_yes)

    if merge:
        _arrange_merge(db)


def _arrange_dedup(db: Database, dry_run: bool, delete_files: bool, auto_yes: bool):
    """Find and remove exact duplicate files."""

    def progress(phase, current, total):
        if current % 20 == 0 or current == total:
            print(f"\r  {DIM}hashing {current}/{total} files...{NC}", end="", flush=True)

    info("scanning for duplicate files...")
    groups = db.find_exact_dupes(progress_cb=progress)
    print("\r" + " " * 50 + "\r", end="")

    if not groups:
        success("no duplicates found")
        return

    sha_groups = [g for g in groups if g["match_type"] == "sha256"]
    se_groups = [g for g in groups if g["match_type"] == "size_ext"]

    total_dupes = sum(len(g["books"]) - 1 for g in groups)
    info(f"found {len(groups)} duplicate group(s) ({total_dupes} redundant entries)")

    if sha_groups:
        print(f"\n{BOLD}═══ Exact content matches (SHA-256) ═══{NC}\n")

    removed_count = 0
    removed_files = 0

    for gi, g in enumerate(sha_groups, 1):
        keeper = g["books"][0]
        dupes = g["books"][1:]

        print(f"{BOLD}Group {gi}{NC} {DIM}[sha256:{g['key'][:16]}…]{NC}")
        print(f"  {GREEN}keep:{NC}   #{keeper['id']:<5} {keeper['filename']}")
        print(f"         {DIM}{keeper['directory']}{NC}")
        for d in dupes:
            print(f"  {RED}delete:{NC} #{d['id']:<5} {d['filename']}")
            print(f"         {DIM}{d['directory']}{NC}")
        print()

        if dry_run:
            print(f"  {DIM}[dry-run — skipping]{NC}\n")
            continue

        if not auto_yes:
            action = "delete DB entries + files" if delete_files else "delete DB entries only"
            resp = input(f"  {action}? [y/N/q] ").strip().lower()
            if resp == "q":
                info("aborted")
                return
            elif resp != "y":
                continue

        dupe_ids = [d["id"] for d in dupes]
        if delete_files:
            for d in dupes:
                try:
                    os.remove(d["filepath"])
                    removed_files += 1
                except OSError as e:
                    warn(f"could not delete file: {d['filepath']} ({e})")
        db.delete_books(dupe_ids)
        removed_count += len(dupe_ids)
        success(f"removed {len(dupe_ids)} duplicate(s) from group {gi}")

    if se_groups:
        print(f"\n{BOLD}═══ Probable matches (same size + extension) ═══{NC}\n")
        print(f"  {DIM}These files have the same size and format but different content hashes")
        print(f"  (or could not be hashed). Review carefully.{NC}\n")

    for gi, g in enumerate(se_groups, len(sha_groups) + 1):
        keeper = g["books"][0]
        dupes = g["books"][1:]
        size_str = human_size(keeper["filesize"])

        print(f"{BOLD}Group {gi}{NC} {DIM}[{size_str} · {keeper['extension']}]{NC}")
        print(f"  {GREEN}keep:{NC}   #{keeper['id']:<5} {keeper['filename']}")
        print(f"         {DIM}{keeper['directory']}{NC}")
        for d in dupes:
            print(f"  {YELLOW}remove:{NC} #{d['id']:<5} {d['filename']}")
            print(f"         {DIM}{d['directory']}{NC}")
        print()

        if dry_run:
            print(f"  {DIM}[dry-run — skipping]{NC}\n")
            continue

        if not auto_yes:
            action = "delete DB entries + files" if delete_files else "delete DB entries only"
            resp = input(f"  {action}? [y/N/q] ").strip().lower()
            if resp == "q":
                info("aborted")
                return
            elif resp != "y":
                continue

        dupe_ids = [d["id"] for d in dupes]
        if delete_files:
            for d in dupes:
                try:
                    os.remove(d["filepath"])
                    removed_files += 1
                except OSError as e:
                    warn(f"could not delete file: {d['filepath']} ({e})")
        db.delete_books(dupe_ids)
        removed_count += len(dupe_ids)
        success(f"removed {len(dupe_ids)} duplicate(s) from group {gi}")

    print()
    parts = [f"{GREEN}{removed_count} entries removed{NC}"]
    if delete_files:
        parts.append(f"{removed_files} files deleted")
    success(f"dedup complete — " + ", ".join(parts))


def _arrange_merge(db: Database):
    """Report same-title groups (CLI view — interactive merging is in the TUI)."""
    info("finding books with the same title...")
    groups = db.find_same_title_groups()

    if not groups:
        success("no same-title groups found")
        return

    total_versions = sum(len(g["books"]) for g in groups)
    info(f"found {len(groups)} title(s) with {total_versions} total entries\n")

    for gi, g in enumerate(groups, 1):
        title = g["title"] or "(untitled)"
        books = g["books"]
        print(f"{BOLD}{gi}. {title}{NC} {DIM}({len(books)} versions){NC}")
        for b in books:
            size = human_size(b["filesize"])
            print(
                f"   #{b['id']:<5} {CYAN}[{b['extension']}]{NC} "
                f"{size:>8}  {DIM}{b['directory']}/{b['filename']}{NC}"
            )
        print()

    info(f"use {CYAN}bookctl browse{NC} and press {BOLD}m{NC} for interactive merged view")


def cmd_backup(db: Database, output: str = None, dry_run: bool = False,
               full: bool = False, include_db: bool = True):
    """Create or update a tar archive backup of all library files.

    Uses uncompressed tar so that new files can be appended incrementally
    without rewriting the entire archive.
    """
    import tarfile
    from pathlib import Path

    default_path = db.db_path.parent / "library_backup.tar"
    tar_path = Path(output) if output else default_path
    tar_path = tar_path.expanduser().resolve()
    tar_path.parent.mkdir(parents=True, exist_ok=True)

    # ── Collect all book filepaths from the DB ───────────────────────────
    books = db.fetchall("SELECT id, filepath, filename, filesize FROM books ORDER BY id")

    if not books:
        warn("no books in the library — nothing to back up")
        return

    info(f"library has {len(books)} book(s)")

    # ── Determine what's already in the archive ──────────────────────────
    existing_members = set()
    archive_exists = tar_path.is_file() and not full

    if archive_exists:
        info(f"reading existing archive {tar_path}...")
        try:
            with tarfile.open(str(tar_path), "r") as tf:
                existing_members = set(tf.getnames())
            info(f"  archive contains {len(existing_members)} member(s)")
        except (tarfile.TarError, OSError) as e:
            warn(f"could not read existing archive ({e}) — creating fresh")
            archive_exists = False

    # ── Build list of files to add ───────────────────────────────────────
    to_add = []
    missing = 0
    already = 0
    total_size = 0

    for b in books:
        filepath = b["filepath"]
        arcname = filepath.lstrip("/")

        if arcname in existing_members:
            already += 1
            continue

        if not os.path.isfile(filepath):
            missing += 1
            continue

        to_add.append((filepath, arcname, b["filesize"]))
        total_size += b["filesize"]

    # Include the database file itself
    db_added = False
    if include_db:
        db_path_str = str(db.db_path.resolve())
        db_arcname = db_path_str.lstrip("/")
        if db_arcname not in existing_members or not archive_exists:
            db_size = os.path.getsize(db_path_str) if os.path.isfile(db_path_str) else 0
            to_add.append((db_path_str, db_arcname, db_size))
            total_size += db_size
            db_added = True

    # ── Summary ──────────────────────────────────────────────────────────
    if missing:
        warn(f"{missing} file(s) missing on disk — skipped")
    if already:
        info(f"  {already} file(s) already in archive")

    if not to_add:
        success("backup is already up to date — nothing to add")
        return

    info(f"  {len(to_add)} file(s) to add ({human_size(total_size)})")
    if db_added:
        info(f"  including database: {db.db_path}")

    if dry_run:
        print()
        for filepath, arcname, fsize in to_add:
            print(f"  {GREEN}add:{NC} {DIM}{arcname}{NC} ({human_size(fsize)})")
        print()
        info(f"[dry-run — no changes made]")
        return

    # ── Create or append ─────────────────────────────────────────────────
    mode = "a" if archive_exists else "w"
    action = "updating" if archive_exists else "creating"
    info(f"{action} {tar_path}...")

    added = 0
    errors = 0

    try:
        with tarfile.open(str(tar_path), mode) as tf:
            for i, (filepath, arcname, fsize) in enumerate(to_add, 1):
                try:
                    tf.add(filepath, arcname=arcname)
                    added += 1
                    if sys.stdout.isatty():
                        pct = i * 100 // len(to_add)
                        print(
                            f"\r  {DIM}[{pct:3d}%] adding {i}/{len(to_add)}: "
                            f"{os.path.basename(filepath)[:50]}{NC}",
                            end="", flush=True,
                        )
                except (OSError, tarfile.TarError) as e:
                    errors += 1
                    warn(f"could not add {filepath}: {e}")
    except (OSError, tarfile.TarError) as e:
        error(f"failed to write archive: {e}")
        return

    if sys.stdout.isatty():
        print("\r" + " " * 70 + "\r", end="")

    # ── Final report ─────────────────────────────────────────────────────
    archive_size = tar_path.stat().st_size if tar_path.is_file() else 0
    print()
    success(f"backup complete")
    info(f"  {GREEN}{added} file(s) added{NC}")
    if errors:
        warn(f"  {errors} error(s)")
    info(f"  archive: {tar_path}")
    info(f"  archive size: {human_size(archive_size)}")


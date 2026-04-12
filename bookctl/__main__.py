"""bookctl entry point — argument parsing and command dispatch."""

import argparse
import os
import sys
from pathlib import Path

from .db import Database, DEFAULT_DB


def get_db(args) -> Database:
    db_path = getattr(args, "db", None) or os.environ.get("BOOKCTL_DB") or str(DEFAULT_DB)
    return Database(db_path)


def main():
    parser = argparse.ArgumentParser(
        prog="bookctl",
        description="Terminal ebook library manager",
    )
    parser.add_argument("--db", help="Database path (default: ~/.bookctl/library.db)",
                        default=os.environ.get("BOOKCTL_DB"))

    sub = parser.add_subparsers(dest="command")

    # ── scan ──────────────────────────────────────────────────────────────
    p_scan = sub.add_parser("scan", help="Scan directory for ebooks")
    p_scan.add_argument("directory", nargs="?", default=os.environ.get("BOOKCTL_SCAN_DIR", str(Path.home())))
    p_scan.add_argument("-v", "--verbose", action="store_true")
    p_scan.add_argument("-x", "--exclude", action="append", default=[],
                        metavar="PATTERN",
                        help="Exclude directories matching PATTERN (repeatable). "
                             "Can be a name (node_modules), glob (build*), "
                             "absolute path (/home/user/junk), or path fragment "
                             "(.cache/pip). Also reads ~/.bookctl/exclude.")

    # ── browse ────────────────────────────────────────────────────────────
    sub.add_parser("browse", help="Interactive TUI browser")

    # ── search ────────────────────────────────────────────────────────────
    p_search = sub.add_parser("search", help="Full-text search")
    p_search.add_argument("query", nargs="+")
    p_search.add_argument("--field", choices=["title", "author", "subject", "publisher", "filename", "isbn"])

    # ── list ──────────────────────────────────────────────────────────────
    p_list = sub.add_parser("list", aliases=["ls"], help="List books with filters")
    p_list.add_argument("--by", dest="order", default="title",
                        choices=["title", "author", "subject", "year", "size", "date", "ext"])
    p_list.add_argument("--ext", help="Filter by format")
    p_list.add_argument("--label", help="Filter by label")
    p_list.add_argument("--author", help="Filter by author")
    p_list.add_argument("--subject", help="Filter by subject")
    p_list.add_argument("--publisher", help="Filter by publisher")
    p_list.add_argument("--title", help="Filter by title")
    p_list.add_argument("--no-location", action="store_true", help="Hide file paths")
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--offset", type=int, default=0)

    # ── info ──────────────────────────────────────────────────────────────
    p_info = sub.add_parser("info", help="Show detailed book info")
    p_info.add_argument("id", type=int)

    # ── edit ──────────────────────────────────────────────────────────────
    p_edit = sub.add_parser("edit", help="Edit book metadata")
    p_edit.add_argument("id", type=int)
    p_edit.add_argument("field", choices=["title", "author", "publisher", "subject", "year", "isbn"])
    p_edit.add_argument("value")

    # ── label ─────────────────────────────────────────────────────────────
    p_label = sub.add_parser("label", help="Manage labels")
    p_label.add_argument("action", choices=["add", "rm", "ls", "tag", "untag"])
    p_label.add_argument("label_args", nargs="*")

    # ── ocr ───────────────────────────────────────────────────────────────
    p_ocr = sub.add_parser("ocr", help="OCR a PDF and suggest title")
    p_ocr.add_argument("id", type=int)
    p_ocr.add_argument("--pages", type=int, default=1)

    # ── ocr-batch ─────────────────────────────────────────────────────────
    p_ocr_batch = sub.add_parser("ocr-batch", help="Find poorly-named files, offer OCR")
    p_ocr_batch.add_argument("--threshold", type=int, default=5)

    # ── rename ────────────────────────────────────────────────────────────
    p_rename = sub.add_parser("rename", help="Rename a book file")
    p_rename.add_argument("id", type=int)
    p_rename.add_argument("new_name")

    # ── dupes ─────────────────────────────────────────────────────────────
    sub.add_parser("dupes", help="Find duplicate titles")

    # ── stats ─────────────────────────────────────────────────────────────
    sub.add_parser("stats", help="Library statistics")

    # ── prune ─────────────────────────────────────────────────────────────
    sub.add_parser("prune", help="Remove entries for deleted files")

    # ── export ────────────────────────────────────────────────────────────
    p_export = sub.add_parser("export", help="Export library catalog")
    p_export.add_argument("format", nargs="?", default="csv", choices=["csv", "json"])
    p_export.add_argument("outfile", nargs="?")

    # ── isbn-batch ────────────────────────────────────────────────────────
    p_isbn = sub.add_parser(
        "isbn-batch",
        help="OCR/ISBN lookup + interactive rename for a directory",
    )
    p_isbn.add_argument(
        "directory", nargs="?", default=str(Path.home()),
        help="directory to process (default: home)",
    )
    p_isbn.add_argument(
        "--pages", type=int, default=2,
        help="pages to OCR per book when no ISBN in filename (default: 2)",
    )
    p_isbn.add_argument(
        "--dry-run", action="store_true",
        help="show proposals without applying any changes",
    )
    p_isbn.add_argument(
        "--all", dest="all_books", action="store_true",
        help="try every PDF, not just ones with missing/ISBN-style titles "
             "(articles without ISBNs are skipped naturally)",
    )

    # ── arrange-shelf ─────────────────────────────────────────────────────
    p_arrange = sub.add_parser(
        "arrange-shelf",
        help="Deduplicate exact copies and/or merge same-title entries",
    )
    p_arrange.add_argument(
        "--dedup", action="store_true",
        help="find and remove exact duplicate files (SHA-256, then size+ext)",
    )
    p_arrange.add_argument(
        "--merge", action="store_true",
        help="report books with the same title (interactive merging in TUI)",
    )
    p_arrange.add_argument(
        "--dry-run", action="store_true",
        help="preview without deleting anything",
    )
    p_arrange.add_argument(
        "--delete-files", action="store_true",
        help="also delete duplicate files from disk (default: DB-only)",
    )
    p_arrange.add_argument(
        "--yes", "-y", dest="auto_yes", action="store_true",
        help="skip per-group confirmation (auto-apply all)",
    )

    # ── backup ────────────────────────────────────────────────────────────
    p_backup = sub.add_parser(
        "backup",
        help="Create or update a tar archive backup of all library files",
    )
    p_backup.add_argument(
        "output", nargs="?",
        help="output tar file path (default: ~/.bookctl/library_backup.tar)",
    )
    p_backup.add_argument(
        "--dry-run", action="store_true",
        help="show what would be added without modifying the archive",
    )
    p_backup.add_argument(
        "--full", action="store_true",
        help="force full re-creation even if archive already exists",
    )
    p_backup.add_argument(
        "--no-db", action="store_true",
        help="do not include the database file in the backup",
    )

    # ── init ──────────────────────────────────────────────────────────────
    sub.add_parser("init", help="Initialize database only")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    from . import cli

    db = get_db(args)

    if args.command == "scan":
        cli.cmd_scan(db, args.directory, args.verbose, exclude=args.exclude)

    elif args.command == "browse":
        from .tui import run_browser
        run_browser(getattr(args, "db", None) or os.environ.get("BOOKCTL_DB"))

    elif args.command == "search":
        cli.cmd_search(db, " ".join(args.query), field=args.field)

    elif args.command in ("list", "ls"):
        cli.cmd_list(
            db, order=args.order, ext=args.ext, label=args.label,
            author=args.author, subject=args.subject, publisher=args.publisher,
            title=args.title, no_location=args.no_location,
            limit=args.limit, offset=args.offset,
        )

    elif args.command == "info":
        cli.cmd_info(db, args.id)

    elif args.command == "edit":
        cli.cmd_edit(db, args.id, args.field, args.value)

    elif args.command == "label":
        cli.cmd_label(db, args.action, args.label_args)

    elif args.command == "ocr":
        cli.cmd_ocr(db, args.id, pages=args.pages)

    elif args.command == "ocr-batch":
        cli.cmd_ocr_batch(db, threshold=args.threshold)

    elif args.command == "rename":
        cli.cmd_rename(db, args.id, args.new_name)

    elif args.command == "dupes":
        cli.cmd_dupes(db)

    elif args.command == "stats":
        cli.cmd_stats(db)

    elif args.command == "prune":
        cli.cmd_prune(db)

    elif args.command == "export":
        cli.cmd_export(db, fmt=args.format, outfile=args.outfile)

    elif args.command == "isbn-batch":
        cli.cmd_isbn_batch(db, args.directory, pages=args.pages, dry_run=args.dry_run, all_books=args.all_books)

    elif args.command == "arrange-shelf":
        cli.cmd_arrange_shelf(
            db,
            dedup=args.dedup,
            merge=args.merge,
            dry_run=args.dry_run,
            delete_files=args.delete_files,
            auto_yes=args.auto_yes,
        )

    elif args.command == "backup":
        cli.cmd_backup(
            db,
            output=args.output,
            dry_run=args.dry_run,
            full=args.full,
            include_db=not args.no_db,
        )

    elif args.command == "init":
        cli.success(f"database initialized at {db.db_path}")


if __name__ == "__main__":
    main()

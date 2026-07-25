# bookctl

Terminal ebook library manager. Scans your home directory for ebooks, catalogs
them in a local SQLite database with full-text search, and provides a curses TUI
for browsing. Supports OCR-based renaming of poorly-named files.

## Dependencies

**Required:**
- Python 3.9+
- sqlite3 (bundled with Python)
- [textual](https://github.com/Textualize/textual) (TUI framework)

**Recommended (metadata extraction):**
- [PyMuPDF](https://pymupdf.readthedocs.io/) — PDF metadata and page rendering
- [ebooklib](https://github.com/aerkalov/ebooklib) — EPUB metadata

**Optional (OCR):**
- [tesseract](https://github.com/tesseract-ocr/tesseract) — OCR engine (system package)
- pdftoppm (from poppler-utils) — PDF to image conversion (fallback if no PyMuPDF)

**Fallback (if Python libs not installed):**
- pdfinfo (from poppler-utils) — basic PDF metadata
- exiftool — metadata for all formats

### FreeBSD

```sh
pkg install py311-sqlite3 tesseract poppler-utils p5-Image-ExifTool
pip install bookctl[all]
```

### Arch / CachyOS

```sh
pacman -S python tesseract poppler perl-image-exiftool
pip install bookctl[all]
```

## Install

```sh
# From source (editable)
pip install -e .[all]

# Or minimal (no OCR, no PyMuPDF — uses pdfinfo/exiftool fallbacks)
pip install -e .
```

After installation, `bookctl` is available as a command.

Alternatively, use the shell wrapper directly:

```sh
chmod +x bookctl.sh
./bookctl.sh scan ~/Documents
```

## Usage

```
bookctl <command> [options]
```

### Scan & Index

```sh
# Scan home directory (default)
bookctl scan

# Scan specific directory, verbose output
bookctl scan ~/Documents -v

# Remove entries for deleted files
bookctl prune
```

Supported formats: PDF, EPUB, MOBI, DJVU, CHM, AZW, AZW3, FB2, LIT, PDB, CBR, CBZ

### Browse (TUI)

```sh
bookctl browse
```

Full-screen terminal interface with:
- Sortable columns (title, author, subject, year, size, format)
- Full-text search (`/` to focus search bar)
- Format filter dropdown
- Pagination (`n`/`p` for next/prev page)
- Detail view with edit, tag, rename, open actions
- `q` to quit

### Search

```sh
# Full-text search across all fields
bookctl search differential geometry

# Search specific field
bookctl search --field author "do Carmo"
bookctl search --field subject mathematics
```

### List & Filter

```sh
# List all, sorted by title
bookctl list

# Sort by author
bookctl list --by author

# Filter by format
bookctl list --ext pdf

# Filter by label
bookctl list --label mathematics

# Combine filters
bookctl list --by author --ext epub --subject "computer science"

# Hide file paths
bookctl list --no-location

# Pagination
bookctl list --limit 20 --offset 40
```

### Book Details

```sh
bookctl info 42
```

### Edit Metadata

```sh
bookctl edit 42 title "Riemannian Geometry"
bookctl edit 42 author "Manfredo do Carmo"
bookctl edit 42 subject "Differential Geometry"
bookctl edit 42 year "1992"
```

### Labels

```sh
# Create a label
bookctl label add mathematics

# List all labels
bookctl label ls

# Tag a book
bookctl label tag 42 mathematics
bookctl label tag 42 "differential geometry"

# Untag
bookctl label untag 42 mathematics

# List books by label
bookctl list --label mathematics
```

### OCR & Rename

```sh
# OCR first page of a PDF, show extracted text and suggested title
bookctl ocr 42

# OCR first 3 pages
bookctl ocr 42 --pages 3

# Find all poorly-named PDFs and offer OCR interactively
bookctl ocr-batch
bookctl ocr-batch --threshold 3

# Rename a file
bookctl rename 42 "Riemannian_Geometry_do_Carmo"
```

### ISBN Batch Lookup

```sh
# Find ISBNs (filename / PDF metadata / OCR) under a directory, look up
# metadata online (Open Library → CrossRef → Google Books), and offer to
# apply metadata + rename interactively
bookctl isbn-batch ~/Documents/books

# OCR more pages per book when no ISBN is found in filename/metadata
bookctl isbn-batch ~/Documents/books --pages 3

# Preview proposed changes without applying anything
bookctl isbn-batch ~/Documents/books --dry-run

# Try every PDF, not just ones with missing/ISBN-style titles
bookctl isbn-batch ~/Documents/books --all
```

Only processes books already in the database under the given directory — run
`bookctl scan` first. Prompts `[y/N/q]` per book before writing metadata or
renaming a file; `q` aborts the batch at any point.

### Arrange Shelf (dedup & merge)

```sh
# Find and remove exact duplicate files (SHA-256, then size+extension) —
# deletes DB entries only by default
bookctl arrange-shelf --dedup

# Also delete the duplicate files from disk, not just the DB entries
bookctl arrange-shelf --dedup --delete-files

# Preview without deleting anything
bookctl arrange-shelf --dedup --dry-run

# Skip per-group confirmation and auto-apply all
bookctl arrange-shelf --dedup --yes

# Report books sharing the same title (interactive merge is in the TUI: press `m`)
bookctl arrange-shelf --merge
```

`--dedup` prompts `[y/N/q]` per duplicate group unless `--yes` is passed.
`--delete-files` is destructive — it removes files from disk, not just the
catalog — always run with `--dry-run` first if unsure.

### Backup

```sh
# Create a tar archive of all library files (default: ~/.bookctl/library_backup.tar)
bookctl backup

# Specify output path
bookctl backup ~/my_books_backup.tar

# Preview what would be backed up
bookctl backup --dry-run

# Force full re-creation (ignore existing archive)
bookctl backup --full

# Exclude the database file from the backup
bookctl backup --no-db
```

Incremental by default — if the archive already exists, only new files are
appended. Uses uncompressed tar for append support.

### Other


```sh
# Library statistics
bookctl stats

# Find duplicate titles
bookctl dupes

# Export catalog
bookctl export csv
bookctl export json ~/library.json
```

## Configuration

Environment variables:

| Variable | Default | Description |
|---|---|---|
| `BOOKCTL_DB` | `~/.bookctl/library.db` | Database path |
| `BOOKCTL_SCAN_DIR` | `$HOME` | Default scan directory |
| `BOOKCTL_PYTHON` | `python3` | Python interpreter (for shell wrapper) |

## Pipe-friendly

All CLI output respects tty detection — colors are disabled when piped:

```sh
# Pipe search results
bookctl search "machine learning" | grep pdf

# Count books by format
bookctl list --ext pdf --no-location | wc -l

# Export IDs for scripting
bookctl list --by author | awk '{print $1}'

# Combine with fzf
bookctl list --no-location | fzf
```

## Database

SQLite with FTS5 full-text search. Single file at `~/.bookctl/library.db`.
Trivially backed up with ZFS snapshots or `cp`.

```sh
# Direct SQL queries if needed
sqlite3 ~/.bookctl/library.db "SELECT title, author FROM books WHERE subject LIKE '%math%'"
```

## License

BSD-3-Clause

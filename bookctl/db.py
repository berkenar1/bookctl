"""SQLite database layer for bookctl."""

import hashlib
import os
import re
import sqlite3
from pathlib import Path
from typing import Optional

DEFAULT_DIR = Path.home() / ".bookctl"
DEFAULT_DB = DEFAULT_DIR / "library.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filepath    TEXT UNIQUE NOT NULL,
    filename    TEXT NOT NULL,
    directory   TEXT NOT NULL,
    extension   TEXT NOT NULL,
    filesize    INTEGER DEFAULT 0,
    title       TEXT DEFAULT '',
    author      TEXT DEFAULT '',
    publisher   TEXT DEFAULT '',
    subject     TEXT DEFAULT '',
    pages       INTEGER DEFAULT 0,
    isbn        TEXT DEFAULT '',
    year        TEXT DEFAULT '',
    ocr_text    TEXT DEFAULT '',
    doc_type    TEXT DEFAULT '',
    added_at    TEXT DEFAULT (datetime('now')),
    modified_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS labels (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT UNIQUE NOT NULL,
    color    TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS book_labels (
    book_id  INTEGER NOT NULL,
    label_id INTEGER NOT NULL,
    PRIMARY KEY (book_id, label_id),
    FOREIGN KEY (book_id)  REFERENCES books(id) ON DELETE CASCADE,
    FOREIGN KEY (label_id) REFERENCES labels(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_books_title    ON books(title);
CREATE INDEX IF NOT EXISTS idx_books_author   ON books(author);
CREATE INDEX IF NOT EXISTS idx_books_subject  ON books(subject);
CREATE INDEX IF NOT EXISTS idx_books_filepath ON books(filepath);
CREATE INDEX IF NOT EXISTS idx_books_ext      ON books(extension);

CREATE VIRTUAL TABLE IF NOT EXISTS books_fts USING fts5(
    title, author, publisher, subject, filename, ocr_text,
    content='books',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS books_ai AFTER INSERT ON books BEGIN
    INSERT INTO books_fts(rowid, title, author, publisher, subject, filename, ocr_text)
    VALUES (new.id, new.title, new.author, new.publisher, new.subject, new.filename, new.ocr_text);
END;

CREATE TRIGGER IF NOT EXISTS books_ad AFTER DELETE ON books BEGIN
    INSERT INTO books_fts(books_fts, rowid, title, author, publisher, subject, filename, ocr_text)
    VALUES ('delete', old.id, old.title, old.author, old.publisher, old.subject, old.filename, old.ocr_text);
END;

CREATE TRIGGER IF NOT EXISTS books_au AFTER UPDATE ON books BEGIN
    INSERT INTO books_fts(books_fts, rowid, title, author, publisher, subject, filename, ocr_text)
    VALUES ('delete', old.id, old.title, old.author, old.publisher, old.subject, old.filename, old.ocr_text);
    INSERT INTO books_fts(rowid, title, author, publisher, subject, filename, ocr_text)
    VALUES (new.id, new.title, new.author, new.publisher, new.subject, new.filename, new.ocr_text);
END;
"""


class Database:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()
        self._migrate()

    def _init_schema(self):
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _migrate(self):
        """Apply schema migrations for existing databases."""
        try:
            self.conn.execute("ALTER TABLE books ADD COLUMN doc_type TEXT DEFAULT ''")
            self.conn.commit()
        except sqlite3.OperationalError:
            pass  # Column already exists
        # Auto-classify books that have an ISBN but no doc_type yet
        self.conn.execute(
            "UPDATE books SET doc_type='book' WHERE isbn != '' AND isbn IS NOT NULL AND (doc_type IS NULL OR doc_type = '')"
        )
        self.conn.commit()

    def set_doc_type(self, book_id: int, doc_type: str):
        self.execute(
            "UPDATE books SET doc_type = ?, modified_at = datetime('now') WHERE id = ?",
            (doc_type, book_id),
        )
        self.commit()

    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        return self.conn.execute(sql, params)

    def executemany(self, sql: str, params_list) -> sqlite3.Cursor:
        return self.conn.executemany(sql, params_list)

    def commit(self):
        self.conn.commit()

    def fetchone(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchall()

    def close(self):
        self.conn.close()

    # ── Book operations ──────────────────────────────────────────────────

    def upsert_book(self, data: dict) -> int:
        """Insert or update a book. Returns the book id."""
        existing = self.fetchone(
            "SELECT id, filesize FROM books WHERE filepath = ?",
            (data["filepath"],),
        )

        if existing:
            if existing["filesize"] == data.get("filesize", 0):
                return existing["id"]  # unchanged
            self.execute(
                """UPDATE books SET
                    filename=?, directory=?, extension=?, filesize=?,
                    title=?, author=?, publisher=?, subject=?,
                    pages=?, isbn=?, year=?, modified_at=datetime('now')
                WHERE id=?""",
                (
                    data["filename"], data["directory"], data["extension"],
                    data.get("filesize", 0), data.get("title", ""),
                    data.get("author", ""), data.get("publisher", ""),
                    data.get("subject", ""), data.get("pages", 0),
                    data.get("isbn", ""), data.get("year", ""),
                    existing["id"],
                ),
            )
            self.commit()
            return existing["id"]
        else:
            cur = self.execute(
                """INSERT INTO books
                    (filepath, filename, directory, extension, filesize,
                     title, author, publisher, subject, pages, isbn, year)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    data["filepath"], data["filename"], data["directory"],
                    data["extension"], data.get("filesize", 0),
                    data.get("title", ""), data.get("author", ""),
                    data.get("publisher", ""), data.get("subject", ""),
                    data.get("pages", 0), data.get("isbn", ""),
                    data.get("year", ""),
                ),
            )
            self.commit()
            return cur.lastrowid

    def get_book(self, book_id: int):
        return self.fetchone("SELECT * FROM books WHERE id = ?", (book_id,))

    def delete_book(self, book_id: int):
        self.execute("DELETE FROM books WHERE id = ?", (book_id,))
        self.commit()

    def search_fts(self, query: str, limit: int = 100):
        escaped = query.replace('"', '""')
        return self.fetchall(
            """SELECT b.* FROM books_fts f
               JOIN books b ON b.id = f.rowid
               WHERE books_fts MATCH ?
               ORDER BY rank LIMIT ?""",
            (f'"{escaped}"*', limit),
        )

    def search_field(self, field: str, query: str, limit: int = 100):
        allowed = {"title", "author", "subject", "publisher", "filename", "isbn"}
        if field not in allowed:
            raise ValueError(f"invalid field: {field}")
        return self.fetchall(
            f"SELECT * FROM books WHERE {field} LIKE ? ORDER BY title COLLATE NOCASE LIMIT ?",
            (f"%{query}%", limit),
        )

    def list_books(self, order="title", ext=None, label=None, author=None,
                   subject=None, publisher=None, title=None, doc_type=None,
                   limit=50, offset=0):
        clauses = []
        params = []

        if ext:
            clauses.append("b.extension = ?")
            params.append(ext.lower())
        if author:
            clauses.append("b.author LIKE ?")
            params.append(f"%{author}%")
        if subject:
            clauses.append("b.subject LIKE ?")
            params.append(f"%{subject}%")
        if publisher:
            clauses.append("b.publisher LIKE ?")
            params.append(f"%{publisher}%")
        if title:
            clauses.append("b.title LIKE ?")
            params.append(f"%{title}%")
        if doc_type is not None:
            clauses.append("b.doc_type = ?")
            params.append(doc_type)

        where = " AND ".join(clauses)
        if where:
            where = "AND " + where

        join = ""
        if label:
            join = """JOIN book_labels bl ON bl.book_id = b.id
                      JOIN labels l ON l.id = bl.label_id AND l.name = ?"""
            params.insert(0, label)

        order_map = {
            "title": "b.title COLLATE NOCASE",
            "author": "b.author COLLATE NOCASE",
            "subject": "b.subject COLLATE NOCASE",
            "size": "b.filesize DESC",
            "date": "b.added_at DESC",
            "year": "b.year",
            "ext": "b.extension",
        }
        order_sql = order_map.get(order, "b.title COLLATE NOCASE")

        params.extend([limit, offset])
        return self.fetchall(
            f"""SELECT b.* FROM books b {join}
                WHERE 1=1 {where}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?""",
            params,
        )

    def count_books(self, ext=None, label=None, author=None,
                    subject=None, publisher=None, title=None, doc_type=None):
        clauses = []
        params = []

        if ext:
            clauses.append("b.extension = ?")
            params.append(ext.lower())
        if author:
            clauses.append("b.author LIKE ?")
            params.append(f"%{author}%")
        if subject:
            clauses.append("b.subject LIKE ?")
            params.append(f"%{subject}%")
        if publisher:
            clauses.append("b.publisher LIKE ?")
            params.append(f"%{publisher}%")
        if title:
            clauses.append("b.title LIKE ?")
            params.append(f"%{title}%")
        if doc_type is not None:
            clauses.append("b.doc_type = ?")
            params.append(doc_type)

        where = " AND ".join(clauses)
        if where:
            where = "AND " + where

        join = ""
        if label:
            join = """JOIN book_labels bl ON bl.book_id = b.id
                      JOIN labels l ON l.id = bl.label_id AND l.name = ?"""
            params.insert(0, label)

        row = self.fetchone(
            f"SELECT COUNT(*) as cnt FROM books b {join} WHERE 1=1 {where}",
            params,
        )
        return row["cnt"] if row else 0

    def update_field(self, book_id: int, field: str, value: str):
        allowed = {"title", "author", "publisher", "subject", "year", "isbn", "ocr_text"}
        if field not in allowed:
            raise ValueError(f"not editable: {field}")
        self.execute(
            f"UPDATE books SET {field} = ?, modified_at = datetime('now') WHERE id = ?",
            (value, book_id),
        )
        self.commit()

    def rename_book(self, book_id: int, new_filepath: str, new_filename: str):
        self.execute(
            """UPDATE books SET filepath=?, filename=?, modified_at=datetime('now')
               WHERE id=?""",
            (new_filepath, new_filename, book_id),
        )
        self.commit()

    # ── Label operations ─────────────────────────────────────────────────

    def create_label(self, name: str):
        self.execute("INSERT OR IGNORE INTO labels (name) VALUES (?)", (name,))
        self.commit()

    def delete_label(self, name: str):
        self.execute("DELETE FROM labels WHERE name = ?", (name,))
        self.commit()

    def list_labels(self):
        return self.fetchall(
            """SELECT l.name, COUNT(bl.book_id) as book_count
               FROM labels l
               LEFT JOIN book_labels bl ON bl.label_id = l.id
               GROUP BY l.id ORDER BY l.name"""
        )

    def tag_book(self, book_id: int, label_name: str):
        self.create_label(label_name)
        label = self.fetchone("SELECT id FROM labels WHERE name = ?", (label_name,))
        self.execute(
            "INSERT OR IGNORE INTO book_labels (book_id, label_id) VALUES (?, ?)",
            (book_id, label["id"]),
        )
        self.commit()

    def untag_book(self, book_id: int, label_name: str):
        label = self.fetchone("SELECT id FROM labels WHERE name = ?", (label_name,))
        if label:
            self.execute(
                "DELETE FROM book_labels WHERE book_id = ? AND label_id = ?",
                (book_id, label["id"]),
            )
            self.commit()

    def get_book_labels(self, book_id: int):
        return self.fetchall(
            """SELECT l.name FROM labels l
               JOIN book_labels bl ON bl.label_id = l.id
               WHERE bl.book_id = ? ORDER BY l.name""",
            (book_id,),
        )

    # ── Statistics ───────────────────────────────────────────────────────

    def stats(self):
        total = self.fetchone("SELECT COUNT(*) as cnt FROM books")["cnt"]
        labels = self.fetchone("SELECT COUNT(*) as cnt FROM labels")["cnt"]
        by_ext = self.fetchall(
            "SELECT extension, COUNT(*) as cnt FROM books GROUP BY extension ORDER BY cnt DESC"
        )
        by_author = self.fetchall(
            """SELECT author, COUNT(*) as cnt FROM books
               WHERE author != '' GROUP BY author ORDER BY cnt DESC LIMIT 15"""
        )
        total_size = self.fetchone("SELECT COALESCE(SUM(filesize),0) as s FROM books")["s"]
        return {
            "total": total,
            "labels": labels,
            "by_ext": [(r["extension"], r["cnt"]) for r in by_ext],
            "by_author": [(r["author"], r["cnt"]) for r in by_author],
            "total_size": total_size,
        }

    def find_dupes(self, limit=50):
        return self.fetchall(
            """SELECT LOWER(title) as ltitle, COUNT(*) as cnt, GROUP_CONCAT(id, ', ') as ids
               FROM books WHERE title != ''
               GROUP BY ltitle HAVING cnt > 1
               ORDER BY cnt DESC LIMIT ?""",
            (limit,),
        )

    def find_poorly_named(self, threshold=5):
        """Find books whose filename has fewer meaningful words than threshold."""
        books = self.fetchall(
            "SELECT id, filepath, filename, extension FROM books WHERE extension = 'pdf'"
        )
        results = []
        for b in books:
            name = b["filename"].rsplit(".", 1)[0]
            name = re.sub(r"[_\-.]", " ", name)
            name = re.sub(r"[0-9]", "", name)
            words = [w for w in name.split() if len(w) > 1]
            if len(words) < threshold:
                results.append(b)
        return results

    def prune_missing(self):
        """Remove entries for files that no longer exist."""
        books = self.fetchall("SELECT id, filepath FROM books")
        removed = []
        for b in books:
            if not os.path.isfile(b["filepath"]):
                self.execute("DELETE FROM books WHERE id = ?", (b["id"],))
                removed.append(b["filepath"])
        self.commit()
        return removed

    # ── Arrange-shelf operations ─────────────────────────────────────────

    @staticmethod
    def _hash_file(filepath: str, chunk_size: int = 65536) -> Optional[str]:
        """Compute SHA-256 hash of a file. Returns None if file is missing."""
        if not os.path.isfile(filepath):
            return None
        h = hashlib.sha256()
        try:
            with open(filepath, "rb") as f:
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    def find_exact_dupes(self, progress_cb=None):
        """Find exact duplicate files via SHA-256, then filesize+extension.

        Returns a list of dupe groups, each group is a dict:
          {
            'match_type': 'sha256' | 'size_ext',
            'key': <hash or 'size:ext'>,
            'books': [row, ...],  # ordered by id (lowest first = keeper)
          }
        """
        books = self.fetchall("SELECT * FROM books ORDER BY id")
        total = len(books)

        # ── Pass 1: SHA-256 content hash ────────────────────────────────
        hash_groups: dict[str, list] = {}
        for i, b in enumerate(books):
            if progress_cb:
                progress_cb("hash", i + 1, total)
            h = self._hash_file(b["filepath"])
            if h is None:
                continue
            hash_groups.setdefault(h, []).append(b)

        results = []
        hashed_ids = set()
        for h, group in hash_groups.items():
            if len(group) > 1:
                results.append({
                    "match_type": "sha256",
                    "key": h,
                    "books": group,
                })
                for b in group:
                    hashed_ids.add(b["id"])

        # ── Pass 2: filesize + extension (for files not already matched) ─
        se_groups: dict[str, list] = {}
        for b in books:
            if b["id"] in hashed_ids:
                continue
            key = f"{b['filesize']}:{b['extension']}"
            se_groups.setdefault(key, []).append(b)

        for key, group in se_groups.items():
            if len(group) > 1:
                results.append({
                    "match_type": "size_ext",
                    "key": key,
                    "books": group,
                })

        return results

    def find_same_title_groups(self):
        """Find books with the same title (case-insensitive).

        Returns list of groups:
          { 'title': str, 'books': [row, ...] }
        """
        rows = self.fetchall(
            """SELECT LOWER(title) as ltitle, GROUP_CONCAT(id) as ids
               FROM books WHERE title != ''
               GROUP BY ltitle HAVING COUNT(*) > 1
               ORDER BY ltitle"""
        )
        groups = []
        for r in rows:
            ids = [int(x) for x in r["ids"].split(",")]
            books = []
            for bid in sorted(ids):
                b = self.get_book(bid)
                if b:
                    books.append(b)
            if len(books) > 1:
                groups.append({
                    "title": books[0]["title"],
                    "books": books,
                })
        return groups

    def delete_books(self, book_ids: list):
        """Delete multiple book entries by id in a single transaction."""
        for bid in book_ids:
            self.execute("DELETE FROM books WHERE id = ?", (bid,))
        self.commit()

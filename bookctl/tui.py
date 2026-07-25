"""Textual-based TUI browser for bookctl."""

import os
import subprocess
import sys

from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.coordinate import Coordinate
from textual.containers import Horizontal, Vertical, VerticalScroll, Container
from textual.widgets import (
    Header, Footer, Static, DataTable, Input, Label, Select,
    Button, TextArea,
)
from textual.screen import ModalScreen
from textual.css.query import NoMatches

from .db import Database
from .reader import (
    READER_EXTENSIONS, get_page_count, get_page_text, get_page_image, is_garbled_text,
)


# textual-image queries the terminal's graphics capabilities on import; per its own
# docs that query "will not work once the Textual app has started" (the app's I/O
# threads take over stdin/stdout by then). So this must be imported at module load
# time, not lazily when the reader screen is first opened.
try:
    from textual_image.widget import AutoImage as _ReaderImageWidget
except ImportError:
    _ReaderImageWidget = None


# ── Detail modal ─────────────────────────────────────────────────────────────

class BookDetail(ModalScreen):
    """Modal showing full book details with actions."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close"),
        Binding("e", "edit", "Edit"),
        Binding("t", "tag", "Tag"),
        Binding("o", "open_file", "Open"),
        Binding("r", "rename", "Rename"),
        Binding("v", "view", "Read"),
    ]

    CSS = """
    BookDetail {
        align: center middle;
    }
    #detail-container {
        width: 90;
        max-height: 36;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    #detail-title {
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    .detail-row {
        margin-bottom: 0;
    }
    .detail-label {
        color: $text-muted;
        width: 14;
    }
    .detail-value {
        width: 1fr;
    }
    #detail-labels {
        color: $success;
        margin-top: 1;
    }
    #detail-actions {
        margin-top: 1;
        height: 3;
    }
    #detail-actions Button {
        margin-right: 1;
    }
    """

    def __init__(self, db: Database, book_id: int):
        super().__init__()
        self.db = db
        self.book_id = book_id

    def compose(self) -> ComposeResult:
        book = self.db.get_book(self.book_id)
        if not book:
            yield Static("Book not found")
            return

        labels = self.db.get_book_labels(self.book_id)
        label_str = ", ".join(f"[{l['name']}]" for l in labels) if labels else "(none)"

        size = book["filesize"]
        if size >= 1073741824:
            hsize = f"{size / 1073741824:.1f} GB"
        elif size >= 1048576:
            hsize = f"{size / 1048576:.1f} MB"
        elif size >= 1024:
            hsize = f"{size / 1024:.1f} KB"
        else:
            hsize = f"{size} B"

        with Container(id="detail-container"):
            yield Static(f"#{book['id']}  {book['title']}", id="detail-title")

            for lbl, val in [
                ("Author", book["author"] or "(unknown)"),
                ("Publisher", book["publisher"] or "(unknown)"),
                ("Subject", book["subject"] or "(unset)"),
                ("Year", book["year"] or "(unknown)"),
                ("ISBN", book["isbn"] or "(none)"),
                ("Pages", str(book["pages"])),
                ("Format", book["extension"]),
                ("Size", hsize),
                ("File", book["filename"]),
                ("Directory", book["directory"]),
                ("Labels", label_str),
            ]:
                with Horizontal(classes="detail-row"):
                    yield Static(f"{lbl}:", classes="detail-label")
                    yield Static(val, classes="detail-value")

            with Horizontal(id="detail-actions"):
                yield Button("Open [o]", id="btn-open", variant="primary")
                yield Button("Read [v]", id="btn-view")
                yield Button("Edit [e]", id="btn-edit")
                yield Button("Tag [t]", id="btn-tag")
                yield Button("Rename [r]", id="btn-rename")
                yield Button("Close [esc]", id="btn-close")

    def action_dismiss(self):
        self.app.pop_screen()

    def action_open_file(self):
        book = self.db.get_book(self.book_id)
        if not book:
            return
        path = book["filepath"]
        if sys.platform == "freebsd" or sys.platform.startswith("linux"):
            opener = "xdg-open"
        elif sys.platform == "darwin":
            opener = "open"
        else:
            opener = "xdg-open"
        try:
            subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            self.notify(f"No file opener found ({opener})", severity="error")

    def action_view(self):
        book = self.db.get_book(self.book_id)
        if not book or book["extension"] not in READER_EXTENSIONS:
            self.notify("No in-app reader for this format", severity="warning")
            return
        self.app.push_screen(ReaderScreen(self.db, self.book_id))

    def action_edit(self):
        self.app.push_screen(EditField(self.db, self.book_id), callback=self._refresh_parent)

    def action_tag(self):
        self.app.push_screen(TagInput(self.db, self.book_id), callback=self._refresh_parent)

    def action_rename(self):
        self.app.push_screen(RenameInput(self.db, self.book_id), callback=self._refresh_parent)

    def _refresh_parent(self, _=None):
        self.app.pop_screen()
        # Trigger refresh on the main browser
        if hasattr(self.app, "refresh_table"):
            self.app.refresh_table()

    @on(Button.Pressed, "#btn-open")
    def handle_open(self):
        self.action_open_file()

    @on(Button.Pressed, "#btn-view")
    def handle_view(self):
        self.action_view()

    @on(Button.Pressed, "#btn-edit")
    def handle_edit(self):
        self.action_edit()

    @on(Button.Pressed, "#btn-tag")
    def handle_tag(self):
        self.action_tag()

    @on(Button.Pressed, "#btn-rename")
    def handle_rename(self):
        self.action_rename()

    @on(Button.Pressed, "#btn-close")
    def handle_close(self):
        self.action_dismiss()


# ── Edit field modal ─────────────────────────────────────────────────────────

class EditField(ModalScreen):
    CSS = """
    EditField {
        align: center middle;
    }
    #edit-container {
        width: 70;
        height: auto;
        max-height: 22;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    """

    def __init__(self, db: Database, book_id: int):
        super().__init__()
        self.db = db
        self.book_id = book_id

    def compose(self) -> ComposeResult:
        book = self.db.get_book(self.book_id)
        fields = [
            ("title", book["title"]),
            ("author", book["author"]),
            ("publisher", book["publisher"]),
            ("subject", book["subject"]),
            ("year", book["year"]),
            ("isbn", book["isbn"]),
        ]
        with Container(id="edit-container"):
            yield Static("Edit metadata — select a field", id="edit-header")
            for fname, fval in fields:
                yield Button(f"{fname}: {fval or '(empty)'}", id=f"edit-{fname}")

    @on(Button.Pressed)
    def handle_field_select(self, event: Button.Pressed):
        field = event.button.id.replace("edit-", "")
        book = self.db.get_book(self.book_id)
        current = book[field] if book else ""

        def _cb(_):
            self.dismiss(True)

        self.app.push_screen(
            EditSingleField(self.db, self.book_id, field, current),
            callback=_cb,
        )


class EditSingleField(ModalScreen):
    CSS = """
    EditSingleField {
        align: center middle;
    }
    #single-edit-container {
        width: 70;
        height: 10;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    """

    def __init__(self, db: Database, book_id: int, field: str, current: str):
        super().__init__()
        self.db = db
        self.book_id = book_id
        self.field = field
        self.current = current

    def compose(self) -> ComposeResult:
        with Container(id="single-edit-container"):
            yield Static(f"Edit {self.field}:")
            yield Input(value=self.current or "", id="edit-input", placeholder=f"Enter {self.field}...")
            with Horizontal():
                yield Button("Save", id="save-btn", variant="primary")
                yield Button("Cancel", id="cancel-btn")

    @on(Button.Pressed, "#save-btn")
    def save(self):
        try:
            inp = self.query_one("#edit-input", Input)
        except NoMatches:
            return
        self.db.update_field(self.book_id, self.field, inp.value)
        self.dismiss(True)

    @on(Button.Pressed, "#cancel-btn")
    def cancel(self):
        self.dismiss(False)

    @on(Input.Submitted)
    def submit(self):
        self.save()


# ── Tag input modal ──────────────────────────────────────────────────────────

class TagInput(ModalScreen):
    CSS = """
    TagInput {
        align: center middle;
    }
    #tag-container {
        width: 60;
        height: 10;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    """

    def __init__(self, db: Database, book_id: int):
        super().__init__()
        self.db = db
        self.book_id = book_id

    def compose(self) -> ComposeResult:
        labels = self.db.get_book_labels(self.book_id)
        current = ", ".join(l["name"] for l in labels) if labels else "(none)"
        with Container(id="tag-container"):
            yield Static(f"Current labels: {current}")
            yield Input(placeholder="Label name (auto-created if new)...", id="tag-input")
            with Horizontal():
                yield Button("Tag", id="tag-btn", variant="primary")
                yield Button("Untag", id="untag-btn", variant="error")
                yield Button("Cancel", id="cancel-btn")

    @on(Button.Pressed, "#tag-btn")
    def tag(self):
        try:
            inp = self.query_one("#tag-input", Input)
        except NoMatches:
            return
        if inp.value.strip():
            self.db.tag_book(self.book_id, inp.value.strip())
        self.dismiss(True)

    @on(Button.Pressed, "#untag-btn")
    def untag(self):
        try:
            inp = self.query_one("#tag-input", Input)
        except NoMatches:
            return
        if inp.value.strip():
            self.db.untag_book(self.book_id, inp.value.strip())
        self.dismiss(True)

    @on(Button.Pressed, "#cancel-btn")
    def cancel(self):
        self.dismiss(False)

    @on(Input.Submitted)
    def submit(self):
        self.tag()


# ── Rename modal ─────────────────────────────────────────────────────────────

class RenameInput(ModalScreen):
    CSS = """
    RenameInput {
        align: center middle;
    }
    #rename-container {
        width: 70;
        height: 12;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    """

    def __init__(self, db: Database, book_id: int):
        super().__init__()
        self.db = db
        self.book_id = book_id

    def compose(self) -> ComposeResult:
        book = self.db.get_book(self.book_id)
        with Container(id="rename-container"):
            yield Static(f"Current: {book['filename']}")
            name_without_ext = book["filename"].rsplit(".", 1)[0]
            yield Input(
                value=name_without_ext,
                id="rename-input",
                placeholder="New filename (without extension)...",
            )
            yield Static(f"Extension .{book['extension']} will be appended automatically.")
            with Horizontal():
                yield Button("Rename", id="rename-btn", variant="primary")
                yield Button("Cancel", id="cancel-btn")

    @on(Button.Pressed, "#rename-btn")
    def do_rename(self):
        try:
            inp = self.query_one("#rename-input", Input)
        except NoMatches:
            return
        new_name = inp.value.strip()
        if not new_name:
            return

        book = self.db.get_book(self.book_id)
        ext = book["extension"]
        new_filename = f"{new_name}.{ext}"
        new_filepath = os.path.join(book["directory"], new_filename)

        if os.path.exists(new_filepath):
            self.notify("Target file already exists", severity="error")
            return

        try:
            os.rename(book["filepath"], new_filepath)
            self.db.rename_book(self.book_id, new_filepath, new_filename)
            self.dismiss(True)
        except OSError as e:
            self.notify(f"Rename failed: {e}", severity="error")

    @on(Button.Pressed, "#cancel-btn")
    def cancel(self):
        self.dismiss(False)

    @on(Input.Submitted)
    def submit(self):
        self.do_rename()


# ── Version picker modal ─────────────────────────────────────────────────────

class VersionPicker(ModalScreen):
    """Modal showing all versions of a same-title group."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close"),
    ]

    CSS = """
    VersionPicker {
        align: center middle;
    }
    #version-container {
        width: 100;
        max-height: 30;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    #version-title {
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    #version-table {
        height: 1fr;
    }
    #version-actions {
        margin-top: 1;
        height: 3;
    }
    #version-actions Button {
        margin-right: 1;
    }
    """

    def __init__(self, db: Database, title: str, book_ids: list):
        super().__init__()
        self.db = db
        self.title_str = title
        self.book_ids = book_ids
        self.version_ids = []
        self.version_books = []

    def compose(self) -> ComposeResult:
        with Container(id="version-container"):
            yield Static(f"Versions of: {self.title_str}", id="version-title")
            yield DataTable(id="version-table")
            with Horizontal(id="version-actions"):
                yield Button("Open detail [enter]", id="ver-detail", variant="primary")
                yield Button("Delete version [d]", id="ver-delete", variant="error")
                yield Button("Close [esc]", id="ver-close")

    def on_mount(self):
        table = self.query_one("#version-table", DataTable)
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_columns("ID", "Format", "Size", "Author", "Year", "Directory", "Filename")
        self._load_versions(table)

    def _load_versions(self, table=None):
        if table is None:
            table = self.query_one("#version-table", DataTable)
        table.clear()
        self.version_ids = []
        self.version_books = []
        for bid in self.book_ids:
            b = self.db.get_book(bid)
            if not b:
                continue
            size = b["filesize"]
            if size >= 1048576:
                hsize = f"{size / 1048576:.1f}M"
            elif size >= 1024:
                hsize = f"{size / 1024:.0f}K"
            else:
                hsize = f"{size}B"
            self.version_ids.append(b["id"])
            self.version_books.append(b)
            table.add_row(
                str(b["id"]),
                b["extension"],
                hsize,
                (b["author"] or "")[:25],
                b["year"] or "",
                (b["directory"] or "")[:35],
                b["filename"],
            )

    def _open_detail(self):
        table = self.query_one("#version-table", DataTable)
        if table.cursor_row is not None and table.cursor_row < len(self.version_ids):
            book_id = self.version_ids[table.cursor_row]
            self.app.push_screen(BookDetail(self.db, book_id))

    def _delete_version(self):
        table = self.query_one("#version-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(self.version_ids):
            return
        row = table.cursor_row
        book_id = self.version_ids[row]
        if len(self.version_ids) <= 1:
            self.notify("Cannot delete the last version", severity="warning")
            return
        self.db.delete_book(book_id)
        self.book_ids = [bid for bid in self.book_ids if bid != book_id]
        self._load_versions(table)
        new_row = min(row, len(self.version_ids) - 1)
        if new_row >= 0:
            table.move_cursor(row=new_row)
        self.notify(f"Deleted entry #{book_id} from DB")

    def action_dismiss(self):
        self.app.pop_screen()
        if hasattr(self.app, "refresh_table"):
            self.app.refresh_table()

    @on(Button.Pressed, "#ver-detail")
    def handle_detail(self):
        self._open_detail()

    @on(Button.Pressed, "#ver-delete")
    def handle_delete(self):
        self._delete_version()

    @on(Button.Pressed, "#ver-close")
    def handle_close(self):
        self.action_dismiss()

    @on(DataTable.RowSelected, "#version-table")
    def handle_row_selected(self, event: DataTable.RowSelected):
        self._open_detail()

    def on_key(self, event: events.Key) -> None:
        if event.key == "d":
            event.prevent_default()
            event.stop()
            self._delete_version()


# ── Reader screen ─────────────────────────────────────────────────────────────

class GotoPage(ModalScreen):
    """Small prompt for jumping to a page number inside the reader."""

    BINDINGS = [
        Binding("escape", "dismiss_cancel", "Cancel"),
    ]

    CSS = """
    GotoPage {
        align: center middle;
    }
    #goto-container {
        width: 40;
        height: 8;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    """

    def __init__(self, page_count: int):
        super().__init__()
        self.page_count = page_count

    def compose(self) -> ComposeResult:
        with Container(id="goto-container"):
            yield Static(f"Go to page (1-{self.page_count}):")
            yield Input(id="goto-input", placeholder="page number...")

    def action_dismiss_cancel(self):
        self.dismiss(None)

    @on(Input.Submitted, "#goto-input")
    def submit(self, event: Input.Submitted):
        val = event.value.strip()
        if val.isdigit():
            page = max(1, min(int(val), self.page_count)) - 1
            self.dismiss(page)
        else:
            self.dismiss(None)


class ReaderScreen(ModalScreen):
    """Full-screen paginated in-app reader for PDF/EPUB/DJVU.

    Text extraction is the primary mode. When a page has no extractable
    text (common for scanned PDFs/DJVU), it auto-falls back to rendering
    the page as a real bitmap image (if textual-image + a page-image
    backend are available); 'i' lets the user manually override either way.
    """

    BINDINGS = [
        Binding("escape", "dismiss", "Close"),
        Binding("q", "dismiss", "Close"),
        Binding("n", "next_page", "Next Page"),
        Binding("p", "prev_page", "Prev Page"),
        Binding("g", "goto_page", "Go to page"),
        Binding("i", "toggle_image_mode", "Text/Image"),
    ]

    CSS = """
    ReaderScreen {
        width: 100%;
        height: 100%;
    }
    #reader-header {
        dock: top;
        height: 1;
        padding: 0 1;
        background: $surface;
        color: $accent;
        text-style: bold;
    }
    #reader-body {
        height: 1fr;
        padding: 1 2;
    }
    #reader-status {
        dock: bottom;
        height: 1;
        padding: 0 1;
        background: $surface;
        color: $text-muted;
    }
    """

    def __init__(self, db: Database, book_id: int):
        super().__init__()
        self.db = db
        self.book_id = book_id
        self.book = db.get_book(book_id)
        self.page_num = 0
        self.page_count = 1
        self.image_mode = False
        self._image_cls = _ReaderImageWidget

    def compose(self) -> ComposeResult:
        yield Static("", id="reader-header")
        yield VerticalScroll(Static("", id="reader-text"), id="reader-body")
        yield Static("", id="reader-status")
        yield Footer()

    async def on_mount(self) -> None:
        if not self.book:
            self.query_one("#reader-text", Static).update("Book not found.")
            return
        count = get_page_count(self.book["filepath"], self.book["extension"])
        self.page_count = count if count > 0 else 1
        await self._load_page()

    async def _load_page(self, auto_detect: bool = True) -> None:
        if not self.book:
            return
        filepath = self.book["filepath"]
        ext = self.book["extension"]

        header = self.query_one("#reader-header", Static)
        status = self.query_one("#reader-status", Static)
        header.update(f"{self.book['filename']}  —  page {self.page_num + 1}/{self.page_count}")

        text = get_page_text(filepath, ext, self.page_num)
        img = None
        hint = ""

        if auto_detect:
            self.image_mode = False
            needs_image, reason = False, ""
            if not text.strip():
                needs_image, reason = True, "no text layer — showing page image"
            elif is_garbled_text(text):
                needs_image, reason = True, "text looks garbled (likely math-heavy) — showing page image"
            if needs_image and self._image_cls is not None:
                img = get_page_image(filepath, ext, self.page_num)
                if img is not None:
                    self.image_mode = True
                    hint = reason
        elif self.image_mode and self._image_cls is not None:
            img = get_page_image(filepath, ext, self.page_num)

        body = self.query_one("#reader-body", VerticalScroll)
        await body.remove_children()

        if self.image_mode and img is not None:
            await body.mount(self._image_cls(img))
        else:
            if self.image_mode and img is None:
                hint = "image mode unavailable for this page/format"
                self.image_mode = False
            display_text = text if text.strip() else "(no extractable text on this page)"
            await body.mount(Static(display_text, id="reader-text"))

        status.update(hint or "n/p page   g go to   i text/image   q/esc close")

    async def action_next_page(self) -> None:
        if self.page_num < self.page_count - 1:
            self.page_num += 1
            await self._load_page()

    async def action_prev_page(self) -> None:
        if self.page_num > 0:
            self.page_num -= 1
            await self._load_page()

    async def action_toggle_image_mode(self) -> None:
        self.image_mode = not self.image_mode
        await self._load_page(auto_detect=False)

    def action_goto_page(self) -> None:
        def _cb(page):
            if page is not None:
                self.page_num = page
                self.call_later(self._load_page)

        self.app.push_screen(GotoPage(self.page_count), callback=_cb)

    def action_dismiss(self):
        self.app.pop_screen()


# ── Help screen ──────────────────────────────────────────────────────────────

class HelpScreen(ModalScreen):
    """Read-only reference listing every active keybinding."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close"),
        Binding("q", "dismiss", "Close"),
        Binding("?", "dismiss", "Close"),
    ]

    CSS = """
    HelpScreen {
        align: center middle;
    }
    #help-container {
        width: 70;
        max-height: 34;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    #help-rows {
        height: auto;
        max-height: 26;
    }
    #help-title {
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    """

    HELP_SECTIONS = [
        ("Browser", [
            ("/", "focus search (live as you type, or press enter)"),
            ("n / p", "next / prev page"),
            ("enter", "book details"),
            ("r", "read in-app (pdf/epub/djvu)"),
            ("c", "toggle classify mode"),
            ("X", "toggle delete mode"),
            ("m", "toggle merged (same-title) view"),
            ("?", "this help"),
            ("q", "quit"),
        ]),
        ("Classify mode", [
            ("b/a/s/n/o", "book/article/slides/notes/other"),
            ("space", "clear classification"),
        ]),
        ("Delete mode", [
            ("d", "delete DB entry (keep file)"),
            ("D", "delete DB entry + file"),
        ]),
        ("Book detail", [
            ("o", "open externally"),
            ("v", "read in-app"),
            ("e", "edit metadata"),
            ("t", "tag"),
            ("r", "rename"),
        ]),
        ("Reader", [
            ("n / p", "next / prev page"),
            ("g", "go to page"),
            ("i", "toggle text/image mode"),
            ("q / esc", "close"),
        ]),
    ]

    def compose(self) -> ComposeResult:
        lines = []
        for section, rows in self.HELP_SECTIONS:
            lines.append(f"[bold]{section}[/bold]")
            for key, desc in rows:
                lines.append(f"  [green]{key:<10}[/green] {desc}")
            lines.append("")
        text = "\n".join(lines).rstrip()

        with Container(id="help-container"):
            yield Static("Keybindings", id="help-title")
            with VerticalScroll(id="help-rows"):
                yield Static(text)
            yield Button("Close [esc]", id="help-close")

    def action_dismiss(self):
        self.app.pop_screen()

    @on(Button.Pressed, "#help-close")
    def handle_close(self):
        self.action_dismiss()


# ── Main browser app ─────────────────────────────────────────────────────────

class BookBrowser(App):
    """TUI ebook library browser."""

    TITLE = "bookctl"

    CSS = """
    Screen {
        background: $background;
    }
    #toolbar {
        height: 3;
        dock: top;
        padding: 0 1;
        background: $surface;
    }
    #search-input {
        width: 30;
    }
    #sort-select {
        width: 20;
    }
    #ext-select {
        width: 14;
    }
    #type-select {
        width: 14;
    }
    #status-bar {
        dock: bottom;
        height: 1;
        padding: 0 1;
        background: $surface;
        color: $text-muted;
    }
    #status-bar.classify {
        background: $warning;
        color: $surface;
        text-style: bold;
    }
    #status-bar.delete {
        background: $error;
        color: $surface;
        text-style: bold;
    }
    DataTable {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("/", "focus_search", "Search"),
        Binding("n", "next_page", "Next"),
        Binding("p", "prev_page", "Prev"),
        Binding("enter", "select_row", "Details", show=False),
        Binding("r", "open_reader", "Read"),
        Binding("c", "toggle_classify", "Classify"),
        Binding("X", "toggle_delete", "Delete"),
        Binding("m", "toggle_merged", "Merge"),
        Binding("?", "help", "Help"),
    ]

    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self.page = 0
        self.page_size = 40
        self.search_query = ""
        self.sort_order = "title"
        self.ext_filter = None
        self.doc_type_filter = None
        self.classify_mode = False
        self.delete_mode = False
        self.merged_view = False
        self.current_ids = []
        self.current_books: list = []
        self.merged_groups: list = []  # list of {'title': str, 'book_ids': [int]}
        self._search_timer = None

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="toolbar"):
            yield Input(placeholder="Search...", id="search-input")
            yield Select(
                [
                    ("Title", "title"),
                    ("Author", "author"),
                    ("Subject", "subject"),
                    ("Year", "year"),
                    ("Size", "size"),
                    ("Added", "date"),
                    ("Format", "ext"),
                ],
                value="title",
                id="sort-select",
                prompt="Sort by",
            )
            yield Select(
                [("All formats", ""), ("PDF", "pdf"), ("EPUB", "epub"),
                 ("MOBI", "mobi"), ("DJVU", "djvu"), ("CHM", "chm")],
                value="",
                id="ext-select",
                prompt="Format",
            )
            yield Select(
                [("All types", ""), ("Unclassified", "__unclassified__"),
                 ("Book", "book"), ("Article", "article"),
                 ("Slides", "slides"), ("Notes", "notes"), ("Other", "other")],
                value="",
                id="type-select",
                prompt="Type",
            )
        yield DataTable(id="book-table")
        yield Static("", id="status-bar")
        yield Footer()

    def on_mount(self):
        table = self.query_one("#book-table", DataTable)
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_columns("ID", "Type", "Format", "Title", "Author", "Subject", "Year", "Size")
        self.refresh_table()
        table.focus()

    @on(Input.Submitted, "#search-input")
    def handle_search(self, event: Input.Submitted):
        if self._search_timer:
            self._search_timer.stop()
            self._search_timer = None
        self.search_query = event.value.strip()
        self.page = 0
        self.refresh_table()
        self.query_one("#book-table", DataTable).focus()

    @on(Input.Changed, "#search-input")
    def handle_search_live(self, event: Input.Changed) -> None:
        if self._search_timer:
            self._search_timer.stop()
        query = event.value.strip()
        self._search_timer = self.set_timer(0.3, lambda: self._apply_live_search(query))

    def _apply_live_search(self, query: str) -> None:
        self._search_timer = None
        self.search_query = query
        self.page = 0
        self.refresh_table()

    @on(Select.Changed, "#sort-select")
    def handle_sort(self, event: Select.Changed):
        if event.value and event.value != Select.BLANK:
            self.sort_order = str(event.value)
            self.page = 0
            self.refresh_table()

    @on(Select.Changed, "#ext-select")
    def handle_ext_filter(self, event: Select.Changed):
        val = event.value
        self.ext_filter = str(val) if val and val != Select.BLANK else None
        self.page = 0
        self.refresh_table()

    @on(Select.Changed, "#type-select")
    def handle_type_filter(self, event: Select.Changed):
        val = event.value
        if not val or val == Select.BLANK:
            self.doc_type_filter = None
        elif val == "__unclassified__":
            self.doc_type_filter = ""
        else:
            self.doc_type_filter = str(val)
        self.page = 0
        self.refresh_table()

    def on_key(self, event: events.Key) -> None:
        if self.classify_mode:
            key_map = {
                "b": "book",
                "a": "article",
                "s": "slides",
                "n": "notes",
                "o": "other",
                "space": "",
            }
            if event.key in key_map:
                event.prevent_default()
                event.stop()
                self._classify_current(key_map[event.key])
        elif self.delete_mode:
            if event.key == "d":
                event.prevent_default()
                event.stop()
                self._delete_current(delete_file=False)
            elif event.key == "D":
                event.prevent_default()
                event.stop()
                self._delete_current(delete_file=True)

    def action_toggle_classify(self) -> None:
        self.classify_mode = not self.classify_mode
        if self.classify_mode:
            self.delete_mode = False
            self._update_classify_status()
            self.notify("Classify ON — b=book  a=article  s=slides  n=notes  o=other  space=clear  c=exit")
        else:
            self.refresh_table()

    def action_toggle_delete(self) -> None:
        self.delete_mode = not self.delete_mode
        if self.delete_mode:
            self.classify_mode = False
            self._update_delete_status()
            self.notify("Delete ON — d=DB only (file kept)  D=DB + file  X=exit")
        else:
            self.refresh_table()

    def _classify_current(self, doc_type: str) -> None:
        table = self.query_one("#book-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(self.current_ids):
            return
        book_id = self.current_ids[table.cursor_row]
        self.db.set_doc_type(book_id, doc_type)
        try:
            table.update_cell_at(Coordinate(table.cursor_row, 1), doc_type)
        except Exception:
            pass
        # Auto-advance through books that already have an ISBN (set them to book)
        next_row = table.cursor_row + 1
        while next_row < table.row_count:
            b = self.current_books[next_row] if next_row < len(self.current_books) else None
            if b and (b["isbn"] or "").strip() and not (b["doc_type"] or "").strip():
                # has ISBN but no type yet — auto-classify as book
                self.db.set_doc_type(b["id"], "book")
                try:
                    table.update_cell_at(Coordinate(next_row, 1), "book")
                except Exception:
                    pass
                next_row += 1
            else:
                break
        if next_row < table.row_count:
            table.move_cursor(row=next_row)

    def _update_classify_status(self) -> None:
        try:
            status = self.query_one("#status-bar", Static)
            status.remove_class("delete")
            status.add_class("classify")
            status.update("◉ CLASSIFY:  b=book  a=article  s=slides  n=notes  o=other  space=clear  c=exit")
        except Exception:
            pass

    def _delete_current(self, delete_file: bool = False) -> None:
        table = self.query_one("#book-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(self.current_ids):
            return
        row = table.cursor_row
        book_id = self.current_ids[row]
        book = self.current_books[row]
        if delete_file:
            filepath = book["filepath"]
            try:
                import os as _os
                _os.remove(filepath)
            except OSError as e:
                self.notify(f"File delete failed: {e}", severity="error")
                return
        self.db.delete_book(book_id)
        self.current_ids.pop(row)
        self.current_books.pop(row)
        # Remove the row from the table by refreshing
        self.refresh_table()
        # Restore cursor position
        new_row = min(row, table.row_count - 1)
        if new_row >= 0:
            table.move_cursor(row=new_row)
        if self.delete_mode:
            self._update_delete_status()

    def _update_delete_status(self) -> None:
        try:
            status = self.query_one("#status-bar", Static)
            status.remove_class("classify")
            status.add_class("delete")
            status.update("✕ DELETE MODE:  d=DB only (file kept)  D=DB + file  X=exit")
        except Exception:
            pass

    def refresh_table(self):
        table = self.query_one("#book-table", DataTable)
        table.clear()
        self.current_ids = []
        self.current_books = []
        self.merged_groups = []

        # ── Merged view ──────────────────────────────────────────────────
        if self.merged_view:
            self._refresh_merged(table)
            return

        # ── Normal view ──────────────────────────────────────────────────
        offset = self.page * self.page_size

        if self.search_query:
            books = self.db.search_fts(self.search_query, limit=200)
            # Apply filters client-side for search results
            if self.ext_filter:
                books = [b for b in books if b["extension"] == self.ext_filter]
            if self.doc_type_filter is not None:
                books = [b for b in books if (b["doc_type"] or "") == self.doc_type_filter]
            total = len(books)
            books = books[offset:offset + self.page_size]
        else:
            books = self.db.list_books(
                order=self.sort_order,
                ext=self.ext_filter,
                doc_type=self.doc_type_filter,
                limit=self.page_size,
                offset=offset,
            )
            total = self.db.count_books(ext=self.ext_filter, doc_type=self.doc_type_filter)

        for b in books:
            size = b["filesize"]
            if size >= 1048576:
                hsize = f"{size / 1048576:.1f}M"
            elif size >= 1024:
                hsize = f"{size / 1024:.0f}K"
            else:
                hsize = f"{size}B"

            self.current_ids.append(b["id"])
            self.current_books.append(b)
            table.add_row(
                str(b["id"]),
                b["doc_type"] or "",
                b["extension"],
                (b["title"] or "(untitled)")[:60],
                (b["author"] or "")[:30],
                (b["subject"] or "")[:25],
                b["year"] or "",
                hsize,
            )

        total_pages = max(1, (total + self.page_size - 1) // self.page_size)
        status = self.query_one("#status-bar", Static)
        if self.classify_mode:
            self._update_classify_status()
        elif self.delete_mode:
            self._update_delete_status()
        else:
            status.remove_class("classify")
            status.remove_class("delete")
            parts = [f"{total} books", f"page {self.page + 1}/{total_pages}"]
            if self.search_query:
                parts.append(f'search: "{self.search_query}"')
            if self.ext_filter:
                parts.append(f"format: {self.ext_filter}")
            if self.doc_type_filter is not None:
                label = self.doc_type_filter if self.doc_type_filter else "unclassified"
                parts.append(f"type: {label}")
            parts.append(f"sort: {self.sort_order}")
            status.update(" │ ".join(parts))

    def _refresh_merged(self, table: DataTable):
        """Populate the table with merged-by-title groups."""
        groups = self.db.find_same_title_groups()

        # Also include singleton titles (books with unique titles)
        grouped_ids = set()
        for g in groups:
            for b in g["books"]:
                grouped_ids.add(b["id"])

        all_books = self.db.list_books(order=self.sort_order, limit=10000, offset=0)
        singletons = [b for b in all_books if b["id"] not in grouped_ids]

        # Apply filters
        if self.ext_filter:
            groups = [
                {"title": g["title"], "books": [b for b in g["books"] if b["extension"] == self.ext_filter]}
                for g in groups
            ]
            groups = [g for g in groups if g["books"]]
            singletons = [b for b in singletons if b["extension"] == self.ext_filter]

        if self.search_query:
            q = self.search_query.lower()
            groups = [g for g in groups if q in g["title"].lower()]
            singletons = [b for b in singletons if q in (b["title"] or "").lower()]

        # Build rows: multi-version groups first, then singletons
        self.merged_groups = []
        for g in groups:
            books = g["books"]
            formats = sorted(set(b["extension"] for b in books))
            fmt_str = "/".join(formats)
            authors = sorted(set((b["author"] or "") for b in books if b["author"]))
            author_str = authors[0][:30] if authors else ""
            years = sorted(set(b["year"] for b in books if b["year"]))
            year_str = years[0] if len(years) == 1 else (", ".join(years[:3]) if years else "")

            self.current_ids.append(books[0]["id"])  # representative id
            self.current_books.append(books[0])
            self.merged_groups.append({
                "title": g["title"],
                "book_ids": [b["id"] for b in books],
            })
            table.add_row(
                f"({len(books)})",
                "",
                fmt_str,
                (g["title"] or "(untitled)")[:60],
                author_str,
                "",
                year_str,
                f"{len(books)} ver",
            )

        for b in singletons:
            size = b["filesize"]
            if size >= 1048576:
                hsize = f"{size / 1048576:.1f}M"
            elif size >= 1024:
                hsize = f"{size / 1024:.0f}K"
            else:
                hsize = f"{size}B"
            self.current_ids.append(b["id"])
            self.current_books.append(b)
            self.merged_groups.append(None)  # not a group
            table.add_row(
                str(b["id"]),
                b["doc_type"] or "",
                b["extension"],
                (b["title"] or "(untitled)")[:60],
                (b["author"] or "")[:30],
                (b["subject"] or "")[:25],
                b["year"] or "",
                hsize,
            )

        total = len(self.current_ids)
        status = self.query_one("#status-bar", Static)
        status.remove_class("classify")
        status.remove_class("delete")
        multi = len([g for g in self.merged_groups if g is not None])
        status.update(f"◈ MERGED VIEW │ {total} entries ({multi} multi-version groups) │ press m to exit")

    def action_toggle_merged(self) -> None:
        """Toggle between normal and merged-by-title view."""
        self.merged_view = not self.merged_view
        self.classify_mode = False
        self.delete_mode = False
        self.page = 0
        if self.merged_view:
            self.notify("Merged view ON — same-title books grouped. Select a group to see versions.")
        else:
            self.notify("Merged view OFF")
        self.refresh_table()

    def action_focus_search(self):
        self.query_one("#search-input", Input).focus()

    def action_next_page(self):
        self.page += 1
        self.refresh_table()

    def action_prev_page(self):
        if self.page > 0:
            self.page -= 1
            self.refresh_table()

    def action_select_row(self):
        table = self.query_one("#book-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(self.current_ids):
            return
        row = table.cursor_row
        if self.merged_view and row < len(self.merged_groups) and self.merged_groups[row] is not None:
            grp = self.merged_groups[row]
            self.push_screen(VersionPicker(self.db, grp["title"], grp["book_ids"]))
        else:
            book_id = self.current_ids[row]
            self.push_screen(BookDetail(self.db, book_id))

    def action_open_reader(self) -> None:
        table = self.query_one("#book-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(self.current_ids):
            return
        row = table.cursor_row
        if row >= len(self.current_books):
            return
        book = self.current_books[row]
        if book["extension"] not in READER_EXTENSIONS:
            self.notify(f"No in-app reader for .{book['extension']} files", severity="warning")
            return
        self.push_screen(ReaderScreen(self.db, book["id"]))

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    @on(DataTable.RowSelected)
    def handle_row_selected(self, event: DataTable.RowSelected):
        row_idx = event.cursor_row
        if row_idx >= len(self.current_ids):
            return
        if self.merged_view and row_idx < len(self.merged_groups) and self.merged_groups[row_idx] is not None:
            grp = self.merged_groups[row_idx]
            self.push_screen(VersionPicker(self.db, grp["title"], grp["book_ids"]))
        else:
            book_id = self.current_ids[row_idx]
            self.push_screen(BookDetail(self.db, book_id))


def run_browser(db_path: str = None):
    """Entry point for the TUI browser."""
    db = Database(db_path)
    app = BookBrowser(db)
    app.run()

from tests.conftest import make_book


def test_upsert_book_inserts_new(db):
    book_id = db.upsert_book(make_book())
    assert book_id == 1
    book = db.get_book(book_id)
    assert book["title"] == "Sample Title"
    assert book["author"] == "Sample Author"


def test_upsert_book_unchanged_size_is_noop(db):
    first_id = db.upsert_book(make_book(title="Original"))
    second_id = db.upsert_book(make_book(title="Changed", filesize=1000))
    assert first_id == second_id
    assert db.get_book(first_id)["title"] == "Original"


def test_upsert_book_updates_on_size_change(db):
    book_id = db.upsert_book(make_book(title="Original", filesize=1000))
    db.upsert_book(make_book(title="Changed", filesize=2000))
    assert db.get_book(book_id)["title"] == "Changed"
    assert db.get_book(book_id)["filesize"] == 2000


def test_delete_book(db):
    book_id = db.upsert_book(make_book())
    db.delete_book(book_id)
    assert db.get_book(book_id) is None


def test_search_fts_matches_title(db):
    db.upsert_book(make_book(title="Riemannian Geometry"))
    results = db.search_fts("Riemannian")
    assert len(results) == 1
    assert results[0]["title"] == "Riemannian Geometry"


def test_search_fts_no_match(db):
    db.upsert_book(make_book(title="Riemannian Geometry"))
    assert db.search_fts("Nonexistent") == []


def test_search_fts_handles_double_quote_without_crashing(db):
    db.upsert_book(make_book(title='The "Big" Book'))
    results = db.search_fts('The "Big" Book')
    assert len(results) == 1


def test_search_field_valid(db):
    db.upsert_book(make_book(author="Manfredo do Carmo"))
    results = db.search_field("author", "do Carmo")
    assert len(results) == 1


def test_search_field_rejects_unknown_field(db):
    try:
        db.search_field("not_a_real_field", "x")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_update_field_rejects_uneditable_field(db):
    book_id = db.upsert_book(make_book())
    try:
        db.update_field(book_id, "filepath", "/new/path.pdf")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_update_field_updates_allowed_field(db):
    book_id = db.upsert_book(make_book())
    db.update_field(book_id, "title", "New Title")
    assert db.get_book(book_id)["title"] == "New Title"


def test_list_books_filters_by_extension(db):
    db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf", extension="pdf"))
    db.upsert_book(make_book(filepath="/b.epub", filename="b.epub", extension="epub"))
    results = db.list_books(ext="epub")
    assert len(results) == 1
    assert results[0]["extension"] == "epub"


def test_count_books_matches_list_books(db):
    db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf"))
    db.upsert_book(make_book(filepath="/b.pdf", filename="b.pdf"))
    assert db.count_books() == 2
    assert db.count_books(ext="pdf") == 2
    assert db.count_books(ext="epub") == 0


def test_labels_create_tag_untag(db):
    book_id = db.upsert_book(make_book())
    db.tag_book(book_id, "mathematics")
    labels = db.get_book_labels(book_id)
    assert [l["name"] for l in labels] == ["mathematics"]

    db.untag_book(book_id, "mathematics")
    assert db.get_book_labels(book_id) == []


def test_list_labels_counts_books(db):
    b1 = db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf"))
    b2 = db.upsert_book(make_book(filepath="/b.pdf", filename="b.pdf"))
    db.tag_book(b1, "math")
    db.tag_book(b2, "math")
    labels = db.list_labels()
    assert labels[0]["name"] == "math"
    assert labels[0]["book_count"] == 2


def test_list_books_filters_by_label(db):
    b1 = db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf"))
    db.upsert_book(make_book(filepath="/b.pdf", filename="b.pdf"))
    db.tag_book(b1, "math")
    results = db.list_books(label="math")
    assert len(results) == 1
    assert results[0]["id"] == b1


def test_find_dupes_groups_by_title(db):
    db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf", title="Same Title"))
    db.upsert_book(make_book(filepath="/b.pdf", filename="b.pdf", title="same title"))
    db.upsert_book(make_book(filepath="/c.pdf", filename="c.pdf", title="Unique"))
    dupes = db.find_dupes()
    assert len(dupes) == 1
    assert dupes[0]["cnt"] == 2


def test_find_poorly_named_flags_short_names(db):
    db.upsert_book(make_book(
        filepath="/x.pdf", filename="x123.pdf",
        title="doesn't matter for this check",
    ))
    db.upsert_book(make_book(
        filepath="/y.pdf", filename="a_properly_named_book_file.pdf",
    ))
    results = db.find_poorly_named(threshold=3)
    names = [b["filename"] for b in results]
    assert "x123.pdf" in names
    assert "a_properly_named_book_file.pdf" not in names


def test_prune_missing_removes_nonexistent_files(db, tmp_path):
    real_file = tmp_path / "real.pdf"
    real_file.write_bytes(b"content")

    kept_id = db.upsert_book(make_book(
        filepath=str(real_file), filename="real.pdf", directory=str(tmp_path),
    ))
    db.upsert_book(make_book(
        filepath="/nonexistent/ghost.pdf", filename="ghost.pdf",
    ))

    removed = db.prune_missing()
    assert removed == ["/nonexistent/ghost.pdf"]
    assert db.get_book(kept_id) is not None


def test_find_exact_dupes_by_content_hash(db, tmp_path):
    file_a = tmp_path / "a.pdf"
    file_b = tmp_path / "b.pdf"
    file_a.write_bytes(b"identical content")
    file_b.write_bytes(b"identical content")

    id_a = db.upsert_book(make_book(filepath=str(file_a), filename="a.pdf", filesize=18))
    db.upsert_book(make_book(filepath=str(file_b), filename="b.pdf", filesize=18))

    groups = db.find_exact_dupes()
    assert len(groups) == 1
    assert groups[0]["match_type"] == "sha256"
    assert groups[0]["books"][0]["id"] == id_a


def test_find_exact_dupes_falls_back_to_size_ext(db, tmp_path):
    id_a = db.upsert_book(make_book(
        filepath="/missing/a.pdf", filename="a.pdf", filesize=500, extension="pdf",
    ))
    db.upsert_book(make_book(
        filepath="/missing/b.pdf", filename="b.pdf", filesize=500, extension="pdf",
    ))

    groups = db.find_exact_dupes()
    assert len(groups) == 1
    assert groups[0]["match_type"] == "size_ext"
    assert groups[0]["books"][0]["id"] == id_a


def test_find_same_title_groups(db):
    db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf", title="Shared Title"))
    db.upsert_book(make_book(filepath="/b.epub", filename="b.epub", extension="epub", title="Shared Title"))
    groups = db.find_same_title_groups()
    assert len(groups) == 1
    assert len(groups[0]["books"]) == 2


def test_delete_books_removes_multiple(db):
    id_a = db.upsert_book(make_book(filepath="/a.pdf", filename="a.pdf"))
    id_b = db.upsert_book(make_book(filepath="/b.pdf", filename="b.pdf"))
    db.delete_books([id_a, id_b])
    assert db.get_book(id_a) is None
    assert db.get_book(id_b) is None

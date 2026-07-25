from bookctl.scanner import _clean_meta, _title_from_filename, _should_exclude


def test_clean_meta_strips_control_chars():
    assert _clean_meta("Hello\x00World") == "HelloWorld"


def test_clean_meta_collapses_whitespace():
    assert _clean_meta("Too   many\n\nspaces") == "Too many spaces"


def test_clean_meta_caps_length():
    assert len(_clean_meta("x" * 1000)) == 500


def test_clean_meta_handles_none():
    assert _clean_meta(None) == ""


def test_title_from_filename_replaces_separators():
    assert _title_from_filename("Riemannian_Geometry-do_Carmo.pdf") == "Riemannian Geometry do Carmo"


def test_should_exclude_bare_name():
    assert _should_exclude("/home/user/node_modules", "node_modules", ["node_modules"])


def test_should_exclude_glob():
    assert _should_exclude("/home/user/build-output", "build-output", ["build*"])


def test_should_exclude_no_match():
    assert not _should_exclude("/home/user/books", "books", ["node_modules", "build*"])


def test_should_exclude_absolute_path():
    assert _should_exclude("/home/user/junk", "junk", ["/home/user/junk"])
    assert _should_exclude("/home/user/junk/sub", "sub", ["/home/user/junk"])

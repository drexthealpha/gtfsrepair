"""Rows that are not edited keep their exact bytes."""

import zipfile
from pathlib import Path

import pytest

from gtfsrepair.errors import (
    FeedMissingFileError,
    FeedNotZipError,
    FeedUnsafeError,
)
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState, _check_entry
from gtfsrepair.validator import stream
from gtfsrepair.validator.stream import BOM, FileEdits, read_rows, rewrite, select

TEXT = BOM + 'id,name\r\n1,"a, b"\r\n\r\n2, c \r\n3,"two\nlines"\r\n4,"q""q"\r\n'


def test_rows_are_numbered_with_the_header_as_one(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_bytes(TEXT.encode())
    rows = list(read_rows(path))
    assert [row.number for row in rows] == [1, 2, 4, 5, 6]
    assert rows[0].cells == ["id", "name"]
    assert rows[1].cells == ["1", "a, b"]
    assert rows[3].cells == ["3", "two\nlines"]
    assert rows[4].cells == ["4", 'q"q']


def test_missing_columns_read_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_text("a,b\n1\n")
    assert list(select(path, ("a", "b", "c"))) == [(2, ["1", "", ""])]


def test_rewrite_keeps_every_other_byte(tmp_path: Path) -> None:
    source, target = tmp_path / "x.txt", tmp_path / "y.txt"
    source.write_bytes(TEXT.encode())
    edits = FileEdits(drops={4})
    edits.set_cell(2, "name", "new, name")
    rewrite(source, target, edits)
    expected = TEXT.replace('1,"a, b"', '1,"new, name"').replace("2, c \r\n", "")
    assert target.read_bytes() == expected.encode()


def test_rewrite_adds_columns_and_rows(tmp_path: Path) -> None:
    source, target = tmp_path / "x.txt", tmp_path / "y.txt"
    source.write_text("a\n1\n2", newline="")
    edits = FileEdits(new_columns=["b"], added=["3,z"])
    edits.set_cell(2, "b", "x")
    rewrite(source, target, edits)
    assert target.read_text() == "a,b\n1,x\n2,\n3,z\n"


def test_latin1_bytes_survive(tmp_path: Path) -> None:
    source, target = tmp_path / "x.txt", tmp_path / "y.txt"
    source.write_bytes(b"id,name\n1,Z\xfcrich\n2,b\n")
    edits = FileEdits()
    edits.set_cell(3, "name", "c")
    rewrite(source, target, edits)
    assert target.read_bytes() == b"id,name\n1,Z\xfcrich\n2,c\n"


def test_not_a_zip(tmp_path: Path) -> None:
    path = tmp_path / "feed.zip"
    path.write_bytes(b"random bytes")
    with pytest.raises(FeedNotZipError):
        FeedState.unpack(path, BlobStore(tmp_path / "b"))


def test_no_text_files(tmp_path: Path) -> None:
    path = tmp_path / "feed.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("readme.md", "hi")
    with pytest.raises(FeedMissingFileError):
        FeedState.unpack(path, BlobStore(tmp_path / "b"))


def test_zip_bomb_and_paths_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "bomb.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("stops.txt", b"0" * 60_000_000)
    with pytest.raises(FeedUnsafeError):
        FeedState.unpack(path, BlobStore(tmp_path / "b"))
    for name in ("../up.txt", "/abs.txt", "a\\b.txt"):
        entry = zipfile.ZipInfo(name)
        entry.filename = name
        with pytest.raises(FeedUnsafeError):
            _check_entry(entry)


def test_select_skips_blank_lines_before_the_header_and_reads_quoted_rows(tmp_path: Path) -> None:
    path = tmp_path / "stops.txt"
    path.write_text('\n\nstop_id,stop_name\nS1,"Main, North"\n\nS2,South\n', encoding="utf-8")
    assert list(select(path, ("stop_name", "stop_id"))) == [
        (4, ["Main, North", "S1"]),
        (6, ["South", "S2"]),
    ]


QUOTED_CASES = {
    "plain quotes": b'id,name\r\n1,"Main St"\r\n\r\n2,"Oak, North"\r\n   \r\n3,""\r\n',
    "an odd quote on a line": b'id,name\n1,"two\nlines"\n2,x\n',
    "a lone carriage return": b'id,name\r1,"a"\r2,b\r',
    "a record that spans lines late": b'id,name\n1,"a"\n2,x"y,"z\n3,w\n',
    "a field past the csv limit": b'id,name\n1,"a"\n2,' + b"x" * 140_000 + b"\n3,b\n",
    "a blank first line": b'\nid,name\n1,"a"\n',
    "no quote at all": b"id,name\n1,a\n",
}


@pytest.mark.parametrize("name", sorted(QUOTED_CASES))
def test_select_reads_every_file_as_line_by_line_does(tmp_path: Path, name: str) -> None:
    path = tmp_path / "f.txt"
    path.write_bytes(QUOTED_CASES[name])
    names = ("name", "id", "absent")
    assert list(select(path, names)) == list(stream._select_lines(path, names))


def test_a_large_file_is_read_line_by_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "f.txt"
    path.write_bytes(b'id,name\n1,"a"\n')
    monkeypatch.setattr(stream, "PLAIN_BYTES", 1)
    assert stream._one_line_records(path) is None
    assert list(select(path, ("name",))) == [(2, ["a"])]

import errno
import os

import pytest

from cull import fsops
from cull.fsops import (LOG_FILE, LogEntry, MoveCancelled, MoveLog, escape, format_entry,
                        logged_dest_dirs, move_file, natural_key, read_log, scan, unescape,
                        unique_name)


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


@pytest.mark.parametrize("s", ["plain", "a\\b", "new\nline", "tab\there", "cr\r",
                               "\\n literal", "trailing\\", "ünï ☃", "x\\\\n"])
def test_escape_roundtrip(s):
    e = escape(s)
    assert "\n" not in e and "\t" not in e
    assert unescape(e) == s


def test_natural_key_order():
    names = ["img10.jpg", "IMG2.jpg", "img1.jpg"]
    assert sorted(names, key=natural_key) == ["img1.jpg", "IMG2.jpg", "img10.jpg"]


def test_unique_name(tmp_path):
    assert unique_name(tmp_path, "a.jpg") == "a.jpg"
    write(tmp_path / "a.jpg")
    write(tmp_path / "a (1).jpg")
    assert unique_name(tmp_path, "a.jpg") == "a (2).jpg"
    assert unique_name(tmp_path, "b.jpg", taken={"b.jpg"}) == "b (1).jpg"


def test_scan(tmp_path):
    for n in ["b10.jpg", "b2.PNG", "notes.txt", "x.jpg.json", "sub/c.jpg", ".hid/d.jpg",
              "out/e.jpg"]:
        write(tmp_path / n)
    assert scan(str(tmp_path), False) == ["b2.PNG", "b10.jpg"]
    assert scan(str(tmp_path), True, [str(tmp_path / "out")]) == ["b2.PNG", "b10.jpg",
                                                                 "sub/c.jpg"]


def test_move_same_disk(tmp_path):
    src, dst = tmp_path / "a.jpg", tmp_path / "out" / "a.jpg"
    write(src, b"data")
    os.mkdir(tmp_path / "out")
    assert move_file(str(src), str(dst)) == str(dst)
    assert not src.exists() and dst.read_bytes() == b"data"


def test_move_never_overwrites(tmp_path):
    src = tmp_path / "a.jpg"
    write(src, b"new")
    write(tmp_path / "out" / "a.jpg", b"old")
    final = move_file(str(src), str(tmp_path / "out" / "a.jpg"))
    assert final == str(tmp_path / "out" / "a (1).jpg")
    assert (tmp_path / "out" / "a.jpg").read_bytes() == b"old"
    assert (tmp_path / "out" / "a (1).jpg").read_bytes() == b"new"


def _no_link(errnum):
    def link(*a, **k):
        raise OSError(errnum, os.strerror(errnum))
    return link


def test_move_cross_device_copies(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "link", _no_link(errno.EXDEV))
    src = tmp_path / "a.jpg"
    write(src, os.urandom(300_000))
    data = src.read_bytes()
    write(tmp_path / "out" / "a.jpg", b"old")
    final = move_file(str(src), str(tmp_path / "out" / "a.jpg"))
    assert final.endswith("a (1).jpg")
    assert not src.exists()
    assert open(final, "rb").read() == data
    assert (tmp_path / "out" / "a.jpg").read_bytes() == b"old"


def test_move_without_hard_links_renames(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "link", _no_link(errno.EPERM))
    src = tmp_path / "a.jpg"
    write(src, b"data")
    write(tmp_path / "out" / "a.jpg", b"old")
    final = move_file(str(src), str(tmp_path / "out" / "a.jpg"))
    assert final.endswith("a (1).jpg") and not src.exists()
    assert (tmp_path / "out" / "a.jpg").read_bytes() == b"old"


def test_cancelled_copy_keeps_source(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "link", _no_link(errno.EXDEV))
    monkeypatch.setattr(fsops, "COPY_CHUNK", 1000)
    src = tmp_path / "a.jpg"
    write(src, os.urandom(10_000))
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 3

    os.mkdir(tmp_path / "out")
    with pytest.raises(MoveCancelled):
        move_file(str(src), str(tmp_path / "out" / "a.jpg"), cancel)
    assert src.exists() and src.stat().st_size == 10_000
    assert os.listdir(tmp_path / "out") == []


def test_log_roundtrip_and_legacy(tmp_path):
    root = str(tmp_path)
    with open(tmp_path / LOG_FILE, "w") as f:
        f.write("2024-01-01T00:00:00\t/r/a.jpg\t/d/a.jpg\n")  # legacy line
    with MoveLog(root, "b1") as log:
        log.add("/r/b\tc.jpg", "/d/b\tc.jpg")
    entries = read_log(root)
    assert entries[0] == LogEntry("2024-01-01T00:00:00", None, "/r/a.jpg", "/d/a.jpg")
    assert entries[1].batch == "b1"
    assert entries[1].src == "/r/b\tc.jpg" and entries[1].dst == "/d/b\tc.jpg"
    assert entries[1].time[-5] in "+-"  # has a UTC offset


def test_logged_dest_dirs_skip_undo(tmp_path):
    with open(tmp_path / LOG_FILE, "w") as f:
        f.write(format_entry(LogEntry("t", "b1", "/r/sub/a.jpg", "/r/out/a.jpg")))
        f.write(format_entry(LogEntry("t", "undo-b2", "/r/out/a.jpg", "/r/sub/a.jpg")))
    assert logged_dest_dirs(str(tmp_path)) == ["/r/out"]

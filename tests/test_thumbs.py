import hashlib
import os

from PySide6.QtGui import QImage, QImageReader

from cull.thumbs import FdoCache, load_thumb, png_text, thumb_uri


def test_uri_matches_spec_example():
    uri = thumb_uri("/home/jens/photos/me.png")
    assert uri == "file:///home/jens/photos/me.png"
    assert hashlib.md5(uri.encode()).hexdigest() == "c6ee772d9e49320e97ec29a7eb5b1697"
    assert thumb_uri("/a b/ü.jpg") == "file:///a%20b/%C3%BC.jpg"


def make_png(path, w=800, h=600):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(0x336699)
    assert img.save(str(path), "PNG")


def test_store_and_lookup(tmp_path):
    cache = FdoCache(str(tmp_path / "thumbs"))
    src = tmp_path / "pics" / "a.png"
    src.parent.mkdir()
    make_png(src)
    assert cache.lookup(str(src), 200) == (None, False)
    img = load_thumb(str(src), 200, cache)
    assert max(img.width(), img.height()) == 200
    files = os.listdir(tmp_path / "thumbs" / "large")
    assert len(files) == 1
    stored = tmp_path / "thumbs" / "large" / files[0]
    assert stored.stat().st_mode & 0o777 == 0o600
    assert png_text(str(stored))["Thumb::URI"] == thumb_uri(str(src))
    r = QImageReader(str(stored))
    assert max(r.size().width(), r.size().height()) == 256
    hit, failed = cache.lookup(str(src), 200)
    assert hit is not None and not failed and max(hit.width(), hit.height()) == 200


def test_stale_thumbnail_ignored(tmp_path):
    cache = FdoCache(str(tmp_path / "thumbs"))
    src = tmp_path / "a.png"
    make_png(src)
    load_thumb(str(src), 100, cache)
    os.utime(src, (1, 1))
    assert cache.lookup(str(src), 100) == (None, False)


def test_failure_recorded(tmp_path):
    cache = FdoCache(str(tmp_path / "thumbs"))
    src = tmp_path / "bad.jpg"
    src.write_bytes(b"nope")
    assert load_thumb(str(src), 100, cache).isNull()
    assert cache.lookup(str(src), 100) == (None, True)


def test_cache_dir_itself_skipped(tmp_path):
    cache = FdoCache(str(tmp_path / "thumbs"))
    inside = tmp_path / "thumbs" / "large" / "x.png"
    inside.parent.mkdir(parents=True)
    make_png(inside, 10, 10)
    assert not cache.usable_for(str(inside))

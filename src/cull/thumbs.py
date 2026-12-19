"""Image decoding, the background loader, in-memory caches and the shared
freedesktop.org thumbnail cache (~/.cache/thumbnails)."""

from __future__ import annotations

import hashlib
import os
import struct
import zlib
import tempfile
import urllib.parse
from collections import OrderedDict
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap

from .meta import ensure_heif

PIL_FIRST = {".heic", ".heif", ".avif"}  # not readable by the Qt in PyPI wheels


# ---------------------------------------------------------------- decoding

def _load_pil(path: str, max_side: int) -> QImage:
    ensure_heif()
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        if max_side:
            im.draft("RGB", (max_side, max_side))
        im = ImageOps.exif_transpose(im)
    if max_side:
        im.thumbnail((max_side, max_side), Image.Resampling.BILINEAR, reducing_gap=2.0)
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im, fmt, bpp = im.convert("RGBA"), QImage.Format.Format_RGBA8888, 4
    else:
        im, fmt, bpp = im.convert("RGB"), QImage.Format.Format_RGB888, 3
    data = im.tobytes()
    return QImage(data, im.width, im.height, im.width * bpp, fmt).copy()


def _fit(sz: QSize, max_side: int) -> QSize | None:
    big = max(sz.width(), sz.height())
    if not sz.isValid() or big <= max_side:
        return None
    f = max_side / big
    return QSize(max(1, round(sz.width() * f)), max(1, round(sz.height() * f)))


def load_image(path: str, max_side: int = 0) -> QImage:
    """Decode with EXIF rotation, fitting inside max_side x max_side if given."""
    if os.path.splitext(path)[1].lower() not in PIL_FIRST:
        r = QImageReader(path)
        r.setAutoTransform(True)
        if max_side:
            scaled = _fit(r.size(), max_side)
            if scaled is not None:
                r.setScaledSize(scaled)
        img = r.read()
        if not img.isNull():
            return img
    try:
        return _load_pil(path, max_side)
    except Exception:
        return QImage()


def scale_to(img: QImage, max_side: int) -> QImage:
    if img.isNull():
        return img
    s = _fit(img.size(), max_side)
    if s is None:
        return img
    return img.scaled(s, Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


# ---------------------------------------------------------------- freedesktop cache

FDO_SIZES = (("normal", 128), ("large", 256), ("x-large", 512), ("xx-large", 1024))
FAIL_DIR = "cull-1.0"


def png_text(file: str) -> dict[str, str]:
    """tEXt/zTXt chunks before the image data. (QImageReader.text() cannot
    return keys that contain ':', such as Thumb::URI.)"""
    out: dict[str, str] = {}
    try:
        with open(file, "rb") as f:
            if f.read(8) != b"\x89PNG\r\n\x1a\n":
                return out
            while True:
                head = f.read(8)
                if len(head) < 8:
                    break
                n, kind = struct.unpack(">I4s", head)
                if kind in (b"IDAT", b"IEND") or n > 1 << 20:
                    break
                data = f.read(n)
                f.seek(4, os.SEEK_CUR)  # CRC
                if kind == b"tEXt" and b"\0" in data:
                    k, v = data.split(b"\0", 1)
                    out[k.decode("latin-1")] = v.decode("latin-1")
                elif kind == b"zTXt" and b"\0" in data:
                    k, v = data.split(b"\0", 1)
                    out[k.decode("latin-1")] = zlib.decompress(v[1:]).decode("latin-1")
    except (OSError, zlib.error, struct.error):
        pass
    return out


def thumb_uri(path: str) -> str:
    """The file URI the freedesktop spec hashes: absolute, percent-encoded."""
    raw = os.fsencode(os.path.abspath(path))
    return "file://" + urllib.parse.quote(raw, safe="/!$&'()*+,;=:@-._~")


def default_cache_dir() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "thumbnails")


class FdoCache:
    """Read and write thumbnails as in the freedesktop.org Thumbnail Managing
    Standard: <cache>/<size>/<md5(uri)>.png with Thumb::URI and Thumb::MTime."""

    def __init__(self, cache_dir: str | None = None):
        self.dir = os.path.realpath(cache_dir or default_cache_dir())

    @staticmethod
    def bucket(side: int) -> tuple[str, int] | None:
        for name, px in FDO_SIZES:
            if px >= side:
                return name, px
        return None

    def _paths(self, path: str, bucket: str):
        uri = thumb_uri(path)
        h = hashlib.md5(uri.encode("ascii")).hexdigest() + ".png"
        return (uri, os.path.join(self.dir, bucket, h),
                os.path.join(self.dir, "fail", FAIL_DIR, h))

    def usable_for(self, path: str) -> bool:
        real = os.path.realpath(path)
        return not (real == self.dir or real.startswith(self.dir + os.sep))

    @staticmethod
    def _valid(file: str, uri: str, mtime: int) -> QImageReader | None:
        t = png_text(file)
        if t.get("Thumb::URI") != uri or t.get("Thumb::MTime") != str(mtime):
            return None
        r = QImageReader(file)
        return r if r.canRead() else None

    def lookup(self, path: str, side: int):
        """Return (image, failed). image is None when nothing valid is cached."""
        b = self.bucket(side)
        if b is None or not self.usable_for(path):
            return None, False
        try:
            mtime = int(os.stat(path).st_mtime)
        except OSError:
            return None, False
        uri, file, fail = self._paths(path, b[0])
        r = self._valid(file, uri, mtime)
        if r is not None:
            scaled = _fit(r.size(), side)
            if scaled is not None:
                r.setScaledSize(scaled)
            img = r.read()
            if not img.isNull():
                return img, False
        if os.path.exists(fail) and self._valid(fail, uri, mtime) is not None:
            return None, True
        return None, False

    def _write(self, file: str, img: QImage, uri: str, mtime: int, size: int | None):
        d = os.path.dirname(file)
        os.makedirs(d, mode=0o700, exist_ok=True)
        img = QImage(img)
        img.setText("Thumb::URI", uri)
        img.setText("Thumb::MTime", str(mtime))
        img.setText("Software", "cull")
        if size is not None:
            img.setText("Thumb::Size", str(size))
        fd, tmp = tempfile.mkstemp(prefix=".cull-", suffix=".png", dir=d)
        os.close(fd)
        try:
            os.chmod(tmp, 0o600)
            if not img.save(tmp, "PNG"):
                raise OSError(f"could not write {tmp}")
            os.replace(tmp, file)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def store(self, path: str, side: int, img: QImage) -> None:
        """Save a decode of `path` (at least `side` px, or the full image), or
        record a failure when img is null. Best effort: errors are ignored."""
        b = self.bucket(side)
        if b is None or not self.usable_for(path):
            return
        try:
            st = os.stat(path)
            uri, file, fail = self._paths(path, b[0])
            mtime = int(st.st_mtime)
            if img.isNull():
                self._write(fail, QImage(1, 1, QImage.Format.Format_ARGB32), uri, mtime, None)
            else:
                self._write(file, scale_to(img, b[1]), uri, mtime, st.st_size)
        except OSError:
            pass


def load_thumb(path: str, side: int, fdo: FdoCache | None) -> QImage:
    """A thumbnail fitting side x side, through the freedesktop cache if given."""
    if fdo is None:
        return load_image(path, side)
    img, failed = fdo.lookup(path, side)
    if img is not None:
        return img
    if failed:
        return QImage()
    b = fdo.bucket(side)
    if b is None:
        return load_image(path, side)
    img = load_image(path, b[1])
    fdo.store(path, side, img)
    return scale_to(img, side)


# ---------------------------------------------------------------- background loading

class _Job(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.setAutoDelete(True)

    def run(self):
        self.fn()


class Loader(QObject):
    """Runs fn() on a thread pool; emits loaded(key, gen, result).

    `key` identifies a request: a second request with a pending key is dropped."""

    loaded = Signal(object, int, object)

    def __init__(self, threads: int, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(threads)
        self.pending: set = set()
        self.gen = 0

    def request(self, key, fn: Callable[[], object], priority: int = 0) -> None:
        if key in self.pending:
            return
        self.pending.add(key)
        gen = self.gen

        def work():
            try:
                result = fn()
            except Exception:
                result = None
            try:
                self.loaded.emit(key, gen, result)
            except RuntimeError:
                pass  # the app is shutting down

        self.pool.start(_Job(work), priority)

    def cancel_queued(self) -> None:
        """Drop jobs that have not started yet (e.g. rows scrolled away)."""
        self.pool.clear()
        self.gen += 1
        self.pending.clear()

    def shutdown(self) -> None:
        self.pool.clear()
        self.pool.waitForDone(3000)

    def done(self, key, gen: int) -> None:
        if gen == self.gen:
            self.pending.discard(key)


class ThumbCache:
    """LRU of path -> (decoded side, QPixmap or None if decoding failed)."""

    def __init__(self, loader: Loader, budget: int, fdo: FdoCache | None):
        self.loader = loader
        self.budget = budget
        self.fdo = fdo
        self.items: OrderedDict = OrderedDict()
        self.bytes = 0

    @staticmethod
    def _cost(pm) -> int:
        return pm.width() * pm.height() * 4 if pm is not None else 0

    def has(self, path: str, side: int) -> bool:
        e = self.items.get(path)
        return e is not None and e[0] == side

    def request(self, path: str, side: int, priority: int) -> None:
        fdo = self.fdo
        self.loader.request((path, side), lambda: load_thumb(path, side, fdo), priority)

    def get(self, path: str, side: int):
        """Return (pixmap, exact, failed); requests a decode when needed."""
        e = self.items.get(path)
        if e is not None:
            self.items.move_to_end(path)
            if e[0] == side:
                return e[1], True, e[1] is None
        self.request(path, side, 10)
        return (e[1] if e else None), False, False

    def put(self, path: str, side: int, img: QImage | None) -> None:
        pm = None if img is None or img.isNull() else QPixmap.fromImage(img)
        old = self.items.pop(path, None)
        if old:
            self.bytes -= self._cost(old[1])
        self.items[path] = (side, pm)
        self.bytes += self._cost(pm)
        while self.bytes > self.budget and len(self.items) > 1:
            _, (_, p) = self.items.popitem(last=False)
            self.bytes -= self._cost(p)

    def forget(self, path: str) -> None:
        old = self.items.pop(path, None)
        if old:
            self.bytes -= self._cost(old[1])

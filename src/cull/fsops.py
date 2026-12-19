"""Filesystem operations without Qt: scanning, locking, safe moves, the move log."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from typing import Callable, Iterable

MARKS_FILE = "marked_files.txt"
LOG_FILE = "moved_files.log"
LOCK_FILE = ".cull.lock"
IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
    ".tif", ".tiff", ".heic", ".heif", ".avif",
}
COPY_CHUNK = 1 << 20


class MoveCancelled(Exception):
    """A copy was stopped part way. The source is untouched."""


# ---------------------------------------------------------------- text format

_ESC = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_UNESC = {"\\": "\\", "n": "\n", "r": "\r", "t": "\t"}


def escape(s: str) -> str:
    return "".join(_ESC.get(c, c) for c in s)


def unescape(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] in _UNESC:
            out.append(_UNESC[s[i + 1]])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


_NUM = re.compile(r"(\d+)")


def natural_key(s: str):
    return [int(t) if t.isdigit() else t.casefold() for t in _NUM.split(s)]


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ---------------------------------------------------------------- filesystem

def fsync_dir(path: str) -> None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def is_image(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in IMAGE_EXTS


def scan(root: str, recursive: bool, exclude_dirs: Iterable[str] = ()) -> list[str]:
    """Image paths relative to root, '/'-separated, in natural name order."""
    out = []
    if not recursive:
        with os.scandir(root) as it:
            for e in it:
                if is_image(e.name) and e.is_file():
                    out.append(e.name)
    else:
        excluded = {os.path.realpath(d) for d in exclude_dirs}
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if not d.startswith(".")
                and os.path.realpath(os.path.join(dirpath, d)) not in excluded
            ]
            for f in filenames:
                full = os.path.join(dirpath, f)
                if is_image(f) and os.path.isfile(full):
                    out.append(os.path.relpath(full, root).replace(os.sep, "/"))
    out.sort(key=natural_key)
    return out


def acquire_lock(root: str):
    """Return (fd, read_only). A crash releases the flock automatically."""
    try:
        fd = os.open(os.path.join(root, LOCK_FILE), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return None, True  # cannot write here at all
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None, True
    return fd, False


def unique_name(directory: str, name: str, taken=frozenset()) -> str:
    """`name`, or `stem (n).ext`, so that it does not exist in `directory`."""
    stem, ext = os.path.splitext(name)
    cand, n = name, 0
    while cand.casefold() in taken or os.path.lexists(os.path.join(directory, cand)):
        n += 1
        cand = f"{stem} ({n}){ext}"
    return cand


def _rename_move(src: str, dst: str, cancel=None) -> str:
    d, name = os.path.split(dst)
    if os.path.lexists(dst):
        dst = os.path.join(d, unique_name(d, name))
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno == errno.EXDEV:
            return _copy_move(src, dst, cancel)
        raise
    fsync_dir(d)
    fsync_dir(os.path.dirname(src))
    return dst


def _copy_move(src: str, dst: str, cancel: Callable[[], bool] | None = None) -> str:
    """Copy, fsync, check size, and only then remove the source.

    If `cancel()` turns true during the copy, the partial copy is removed and
    MoveCancelled is raised; the source is untouched."""
    d, name = os.path.split(dst)
    while True:
        try:
            fo = open(dst, "xb")  # never overwrite
            break
        except FileExistsError:
            dst = os.path.join(d, unique_name(d, name))
    ok = False
    try:
        with fo, open(src, "rb") as fi:
            while True:
                if cancel is not None and cancel():
                    raise MoveCancelled(src)
                buf = fi.read(COPY_CHUNK)
                if not buf:
                    break
                fo.write(buf)
            fo.flush()
            os.fsync(fo.fileno())
        try:
            shutil.copystat(src, dst)
        except OSError:
            pass  # timestamps are best effort on odd filesystems
        if os.stat(src).st_size != os.stat(dst).st_size:
            raise OSError(f"size mismatch after copy to {dst}")
        fsync_dir(d)
        ok = True
    finally:
        if not ok:
            try:
                os.unlink(dst)  # only the incomplete copy this function created
            except OSError:
                pass
    os.unlink(src)
    fsync_dir(os.path.dirname(src))
    return dst


def move_file(src: str, dst: str, cancel: Callable[[], bool] | None = None) -> str:
    """Move src to dst without overwriting anything. Returns the final path."""
    d, name = os.path.split(dst)
    for _ in range(1000):
        try:
            os.link(src, dst, follow_symlinks=False)  # fails if dst exists
        except FileExistsError:
            dst = os.path.join(d, unique_name(d, name))
            continue
        except OSError as e:
            if e.errno == errno.EXDEV:
                return _copy_move(src, dst, cancel)
            if e.errno in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP,
                           errno.EMLINK, errno.ENOSYS):
                return _rename_move(src, dst, cancel)  # no hard links here
            raise
        os.unlink(src)  # the same file now lives at dst
        fsync_dir(d)
        fsync_dir(os.path.dirname(src))
        return dst
    raise OSError(f"no free name for {name} in {d}")


# ---------------------------------------------------------------- move log
#
# One line per move: time<TAB>batch<TAB>from<TAB>to, paths escaped.
# Old logs have time<TAB>from<TAB>to; those entries have batch None.

@dataclass(frozen=True)
class LogEntry:
    time: str
    batch: str | None
    src: str
    dst: str


UNDO_PREFIX = "undo-"


def new_batch_id(prefix: str = "") -> str:
    return prefix + time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def format_entry(e: LogEntry) -> str:
    return f"{e.time}\t{e.batch or ''}\t{escape(e.src)}\t{escape(e.dst)}\n"


def now_stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def read_log(root: str) -> list[LogEntry]:
    out = []
    try:
        f = open(os.path.join(root, LOG_FILE), encoding="utf-8", errors="surrogateescape")
    except FileNotFoundError:
        return out
    with f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 4:
                out.append(LogEntry(parts[0], parts[1] or None,
                                    unescape(parts[2]), unescape(parts[3])))
            elif len(parts) == 3:
                out.append(LogEntry(parts[0], None, unescape(parts[1]), unescape(parts[2])))
    return out


class MoveLog:
    """Appends entries to moved_files.log, each fsynced."""

    def __init__(self, root: str, batch: str | None = None):
        self.batch = batch or new_batch_id()
        self.f = open(os.path.join(root, LOG_FILE), "a", encoding="utf-8",
                      errors="surrogateescape")

    def add(self, src: str, dst: str) -> None:
        self.f.write(format_entry(LogEntry(now_stamp(), self.batch, src, dst)))
        self.f.flush()
        os.fsync(self.f.fileno())

    def close(self) -> None:
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def logged_dest_dirs(root: str) -> list[str]:
    """Destination folders of earlier moves, from moved_files.log. Undo moves
    are left out: their destinations are the folders the images came from."""
    try:
        return sorted({os.path.dirname(e.dst) for e in read_log(root)
                       if not (e.batch or "").startswith(UNDO_PREFIX)})
    except OSError:
        return []

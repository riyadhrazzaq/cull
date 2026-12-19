"""The set of marked images, kept in marked_files.txt."""

from __future__ import annotations

import os
import tempfile
from typing import Iterable

from .fsops import MARKS_FILE, escape, fsync_dir, natural_key, unescape


class Marks:
    def __init__(self, root: str, read_only: bool):
        self.path = os.path.join(root, MARKS_FILE)
        self.marked: set[str] = set()
        self.read_only = read_only
        self.dirty = False

    def load(self) -> None:
        if not os.path.exists(self.path):
            return
        with open(self.path, encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                line = line.rstrip("\n")
                if line:
                    self.marked.add(unescape(line))

    def toggle(self, rel: str) -> bool:
        if rel in self.marked:
            self.marked.discard(rel)
        else:
            self.marked.add(rel)
        self.dirty = True
        return rel in self.marked

    def set_many(self, rels: Iterable[str], value: bool) -> None:
        if value:
            self.marked.update(rels)
        else:
            self.marked.difference_update(rels)
        self.dirty = True

    def remove(self, rels: Iterable[str]) -> None:
        self.set_many(rels, False)

    def save(self) -> None:
        """Atomic: temp file, fsync, rename over the old file."""
        if self.read_only or not self.dirty:
            return
        d = os.path.dirname(self.path)
        fd, tmp = tempfile.mkstemp(prefix=".marked_files.", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape",
                           newline="\n") as f:
                for rel in sorted(self.marked, key=natural_key):
                    f.write(escape(rel) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)  # our own temp file
            except OSError:
                pass
            raise
        fsync_dir(d)
        self.dirty = False

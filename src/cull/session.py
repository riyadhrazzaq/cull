"""Where you left off in a folder, kept in .cull_session.json. No Qt here."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, fields
from typing import Any

from .fsops import fsync_dir

SESSION_FILE = ".cull_session.json"


def json_key(k: Any) -> Any:
    """A sort key as it looks after a JSON round trip (tuples become lists)."""
    if isinstance(k, (tuple, list)):
        return [json_key(x) for x in k]
    return k


@dataclass
class Session:
    current: str | None = None      # relative path of the image you were on
    current_key: Any = None         # its sort key (in `sort` order), for when it is gone
    furthest: str | None = None     # furthest image reached in `sort` order
    furthest_key: Any = None
    sort: str = "name"
    view: str = "grid"              # or "full"
    thumb_size: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> Session:
        if not isinstance(d, dict):
            raise ValueError("not an object")
        names = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in d.items() if k in names})
        for name in ("current", "furthest"):
            if not isinstance(getattr(s, name), (str, type(None))):
                setattr(s, name, None)
        if s.sort not in ("name", "date"):
            s.sort = "name"
        if s.view not in ("grid", "full"):
            s.view = "grid"
        if not isinstance(s.thumb_size, int) or isinstance(s.thumb_size, bool):
            s.thumb_size = None
        return s


def load(root: str) -> Session:
    """The saved session, or an empty one if there is none.
    Raises OSError or ValueError if the file exists but cannot be used."""
    path = os.path.join(root, SESSION_FILE)
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            data = json.load(f)
    except FileNotFoundError:
        return Session()
    return Session.from_dict(data)


def save(root: str, s: Session) -> None:
    """Atomic: temp file, fsync, rename over the old file."""
    fd, tmp = tempfile.mkstemp(prefix=".cull_session.", suffix=".tmp", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape",
                       newline="\n") as f:
            json.dump(asdict(s), f, indent=1)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, os.path.join(root, SESSION_FILE))
    except BaseException:
        try:
            os.unlink(tmp)  # our own temp file
        except OSError:
            pass
        raise
    fsync_dir(root)


def locate(rels: Sequence[str], key_fn: Callable[[str], Any], rel: str | None,
           key: Any) -> tuple[int, bool] | None:
    """Where `rel` is in `rels` (sorted by key_fn): (row, True). If it is gone,
    (first row whose key comes after `key`, False); that row may be len(rels).
    None if there is nothing to go by."""
    if rel is not None:
        try:
            return rels.index(rel), True
        except ValueError:
            pass
    if key is None:
        return None
    lo, hi = 0, len(rels)
    try:
        while lo < hi:  # bisect_left on the JSON form of the keys
            mid = (lo + hi) // 2
            if json_key(key_fn(rels[mid])) < key:
                lo = mid + 1
            else:
                hi = mid
    except TypeError:  # a key from an incompatible format
        return None
    return lo, False

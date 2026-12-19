"""`cull --undo`: move the images of one logged batch back where they came from."""

from __future__ import annotations

import os
import sys
from collections import OrderedDict
from dataclasses import dataclass, field

from .fsops import (UNDO_PREFIX, LogEntry, MoveLog, acquire_lock, move_file, new_batch_id,
                    read_log)


@dataclass
class Batch:
    id: str | None  # None: lines from an old log without batch ids
    entries: list[LogEntry] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.id or "(legacy, no batch id)"


def batches(root: str) -> list[Batch]:
    """Batches in log order. All legacy lines form one batch with id None."""
    by_id: OrderedDict = OrderedDict()
    for e in read_log(root):
        by_id.setdefault(e.batch, Batch(e.batch)).entries.append(e)
    return list(by_id.values())


@dataclass
class UndoResult:
    batch: str | None = None
    restored: list[tuple[str, str, str]] = field(default_factory=list)  # from, to, wanted
    missing: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def undo_batch(root: str, batch: Batch) -> UndoResult:
    """Move every file of `batch` back, newest first. Never overwrites: if the
    original name is taken, the file gets a ' (n)' suffix. The undo is logged
    as a new batch, so it can be undone too."""
    res = UndoResult()
    with MoveLog(root, new_batch_id(UNDO_PREFIX)) as log:
        res.batch = log.batch
        for e in reversed(batch.entries):
            if not os.path.lexists(e.dst):
                res.missing.append(e.dst)
                continue
            try:
                os.makedirs(os.path.dirname(e.src), exist_ok=True)
                final = move_file(e.dst, e.src)
            except OSError as err:
                res.errors.append(f"{e.dst}: {err}")
                continue
            res.restored.append((e.dst, final, e.src))
            try:
                log.add(e.dst, final)
            except OSError as err:
                res.errors.append(f"log: {err} (moved {e.dst} -> {final})")
    return res


def _pick(all_batches: list[Batch], batch_id: str | None, legacy: bool) -> Batch | None:
    if legacy:
        return next((b for b in all_batches if b.id is None), None)
    if batch_id:
        return next((b for b in all_batches if b.id == batch_id), None)
    return next((b for b in reversed(all_batches) if b.id is not None), None)


def run(root: str, batch_id: str | None, legacy: bool, list_only: bool,
        assume_yes: bool, out=sys.stdout, inp=sys.stdin) -> int:
    all_batches = batches(root)
    if list_only or not all_batches:
        if not all_batches:
            print("No moves logged in this folder.", file=out)
            return 0 if list_only else 1
        for b in all_batches:
            print(f"{b.label}\t{len(b.entries)} files\t{b.entries[0].time}", file=out)
        return 0

    b = _pick(all_batches, batch_id, legacy)
    if b is None:
        what = "legacy entries" if legacy else f"batch {batch_id}" if batch_id else "a batch"
        print(f"cull: no {what} in the log. Use --list to see the batches.", file=sys.stderr)
        return 1

    lock_fd, read_only = acquire_lock(root)
    if read_only:
        print("cull: another cull has this folder open, or it is not writable.",
              file=sys.stderr)
        return 1
    try:
        print(f"Undo batch {b.label}: {len(b.entries)} files, moved {b.entries[0].time}",
              file=out)
        for e in b.entries[:10]:
            print(f"  {e.dst}  ->  {e.src}", file=out)
        if len(b.entries) > 10:
            print(f"  … and {len(b.entries) - 10} more", file=out)
        if not assume_yes:
            print("Move these files back? [y/N] ", end="", file=out, flush=True)
            if inp.readline().strip().lower() not in ("y", "yes"):
                print("Nothing moved.", file=out)
                return 1
        res = undo_batch(root, b)
    finally:
        os.close(lock_fd)

    print(f"Moved back {len(res.restored)} of {len(b.entries)} files "
          f"(logged as batch {res.batch}).", file=out)
    for _, final, wanted in res.restored:
        if final != wanted:
            print(f"  name taken, restored as {final}", file=out)
    for m in res.missing:
        print(f"  missing, skipped: {m}", file=out)
    for err in res.errors:
        print(f"  error: {err}", file=sys.stderr)
    return 0 if not res.errors else 2

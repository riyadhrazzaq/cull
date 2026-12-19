"""Batch moves on a worker thread, so the window stays responsive."""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from .fsops import MoveCancelled, MoveLog, move_file


class MoveWorker(QThread):
    """Moves (rel, src, dst) items in order and logs each one.

    progress(index, rel) is emitted before each file; done(moved_rels, errors,
    cancelled) once at the end. cancel() stops between files and between copy
    chunks; a cancelled copy leaves the source untouched."""

    progress = Signal(int, str)
    done = Signal(list, list, bool)

    def __init__(self, plan: list[tuple[str, str, str]], log: MoveLog, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.log = log
        self._cancel = threading.Event()
        self.moved: list[str] = []  # also readable after wait()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self):
        moved, errors = self.moved, []
        try:
            for k, (rel, src, dst) in enumerate(self.plan):
                if self._cancel.is_set():
                    break
                self.progress.emit(k, rel)
                try:
                    final = move_file(src, dst, self._cancel.is_set)
                except MoveCancelled:
                    break
                except OSError as e:
                    errors.append(f"{rel}: {e}")
                    continue
                moved.append(rel)
                try:
                    self.log.add(src, final)
                except OSError as e:
                    errors.append(f"log: {e} (moved {src} → {final})")
        finally:
            self.log.close()
            self.done.emit(moved, errors, self._cancel.is_set())

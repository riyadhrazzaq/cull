"""The main window: grid and full view, marking, sorting and batch moves."""

from __future__ import annotations

import json
import os
import sys
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QSettings, QSize, Qt, QThread, QTimer
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QStackedWidget,
)

from . import session as sess
from .fsops import LOG_FILE, MARKS_FILE, MoveLog, human_size, natural_key, unique_name
from .grid import PAD, GridView, ImageModel, ThumbDelegate
from .help import HelpDialog
from .marks import Marks
from .meta import Meta, read_meta
from .mover import MoveWorker
from .session import SESSION_FILE, Session, json_key, locate
from .thumbs import FdoCache, Loader, ThumbCache, load_image
from .viewer import Viewer

THUMB_SIZES = [96, 128, 160, 200, 256, 320, 400, 512]
DEFAULT_THUMB = 200
THUMB_CACHE_BYTES = 384 * 1024 * 1024
FULL_CACHE_ITEMS = 5


@dataclass
class Options:
    autosave_s: float = 30
    recursive: bool = False
    advance: bool = True
    sort: str | None = None  # "name" or "date"; None: the folder's last order
    thumb_cache: bool = True
    bg: str = "white"  # a key of grid.BACKGROUNDS


def settings() -> QSettings:
    """~/.config/cull/cull.conf"""
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "cull", "cull")


class MainWindow(QMainWindow):
    def __init__(self, root, rels, marks: Marks, opts: Options, notice: str = ""):
        super().__init__()
        self.root = root
        self.marks = marks
        self.opts = opts
        self.advance = opts.advance
        self.session = Session()  # where you left off last time
        self.saved_session: Session | None = None
        try:
            self.session = sess.load(root)
            self.saved_session = self.session
        except (OSError, ValueError) as e:
            notice = (notice + "  " if notice else "") + f"Ignored {SESSION_FILE} ({e})."
        self.resuming = True  # until the first final order is known
        self.resume_note = ""
        self.furthest: str | None = None  # furthest image reached, in the current order
        self.thumb_size = (self.session.thumb_size if self.session.thumb_size in THUMB_SIZES
                           else DEFAULT_THUMB)
        self.anchor: int | None = None  # range marking: the row where it started
        self.settings = settings()
        self.overlay = self.settings.value("viewer/overlay", False, type=bool)
        self.mover: MoveWorker | None = None
        self.setWindowTitle(f"cull — {root}" + ("  [read-only]" if marks.read_only else ""))
        self.resize(1280, 820)

        threads = max(2, QThread.idealThreadCount() - 1)
        self.thumb_loader = Loader(threads, self)
        self.thumb_loader.loaded.connect(self.on_thumb_loaded)
        self.thumbs = ThumbCache(self.thumb_loader, THUMB_CACHE_BYTES,
                                 FdoCache() if opts.thumb_cache else None)
        self.full_loader = Loader(2, self)
        self.full_loader.loaded.connect(self.on_full_loaded)
        self.full_cache: OrderedDict = OrderedDict()
        self.meta_loader = Loader(threads, self)
        self.meta_loader.loaded.connect(self.on_meta_loaded)
        self.meta_cache: dict[str, Meta] = {}
        self.sort_mode = "name"
        self.sort_missing: set[str] = set()  # paths whose date is still unknown

        self.model = ImageModel(root, rels)
        self.grid = GridView(self)
        self.grid.setModel(self.model)
        self.grid.set_background(opts.bg)
        self.grid.setItemDelegate(ThumbDelegate(self))
        self.grid.selectionModel().currentChanged.connect(self.on_current_changed)
        self.grid.doubleClicked.connect(lambda _: self.open_viewer())
        self.grid.verticalScrollBar().valueChanged.connect(self.on_scroll)
        self.viewer = Viewer(self)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.viewer)
        self.setCentralWidget(self.stack)

        self.file_label = QLabel()
        self.count_label = QLabel()
        self.statusBar().addWidget(self.file_label, 1)
        self.statusBar().addPermanentWidget(self.count_label)

        self.prefetch_timer = QTimer(self, singleShot=True, interval=60)
        self.prefetch_timer.timeout.connect(self.prefetch)
        self.autosave_timer = QTimer(self, interval=int(opts.autosave_s * 1000))
        self.autosave_timer.timeout.connect(lambda: self.save_marks(quiet=True))
        self.autosave_timer.start()
        QShortcut(QKeySequence("Ctrl+Q"), self, self.close)
        QShortcut(QKeySequence(Qt.Key.Key_F1), self, self.show_help)

        self.apply_thumb_size()
        if rels:
            self.grid.setCurrentIndex(self.model.index(0))
        self.set_sort(opts.sort or self.session.sort)  # resumes once the order is final
        self.update_status()
        if not rels:
            notice = (notice + "  " if notice else "") + "No images found."
        notice = "  ".join(x for x in (notice, self.resume_note) if x)
        if notice:
            self.statusBar().showMessage(notice, 15000)
        else:
            self.statusBar().showMessage("Press ? for keys", 5000)

    # -- helpers
    def current_row(self) -> int:
        if self.stack.currentWidget() is self.viewer:
            return self.viewer.row
        idx = self.grid.currentIndex()
        return idx.row() if idx.isValid() else -1

    def go_to(self, row: int) -> None:
        n = len(self.model.rels)
        if not n:
            return
        row = max(0, min(n - 1, row))
        if self.stack.currentWidget() is self.viewer:
            self.show_row(row)
        else:
            idx = self.model.index(row)
            self.grid.setCurrentIndex(idx)
            self.grid.scrollTo(idx)

    def thumb_target(self) -> int:
        return round(self.thumb_size * self.devicePixelRatioF())

    def full_target(self) -> int:
        scr = self.screen()
        g = scr.size()
        return round(max(g.width(), g.height()) * scr.devicePixelRatio())

    def on_current_changed(self, *_):
        if self.anchor is not None:
            self.grid.viewport().update()
        self.note_reached()
        self.update_status()

    # -- where you left off
    def row_of_rel(self, rel: str | None) -> int | None:
        return None if rel is None else self.model.row_of.get(os.path.join(self.root, rel))

    def note_reached(self) -> None:
        """Raise `furthest` if the current image is past it."""
        if self.resuming or self.sort_missing:
            return  # the order is not final yet
        row = self.current_row()
        if not 0 <= row < len(self.model.rels):
            return
        frow = self.row_of_rel(self.furthest)
        if frow is None or row > frow:
            self.furthest = self.model.rels[row]

    def jump_furthest(self) -> None:
        row = self.row_of_rel(self.furthest)
        if row is None:
            self.statusBar().showMessage("No furthest image yet.", 3000)
        else:
            self.go_to(row)

    def resume(self) -> str:
        """Go to where the last session ended. Called once, when the order is final."""
        self.resuming = False
        s, rels = self.session, self.model.rels
        if not rels or (s.current is None and s.furthest is None):
            self.note_reached()
            return ""
        same = s.sort == self.sort_mode  # saved keys only fit the order they came from
        cur = locate(rels, self.sort_key, s.current, s.current_key if same else None)
        row = min(cur[0], len(rels) - 1) if cur else 0
        fur = locate(rels, self.sort_key, s.furthest, s.furthest_key if same else None)
        frow = -1 if fur is None else fur[0] if fur[1] else fur[0] - 1
        frow = max(min(frow, len(rels) - 1), row)
        self.furthest = rels[frow]
        self.go_to(row)
        if s.view == "full":
            self.open_viewer()
        self.resume_note = (f"Resumed at {row + 1}/{len(rels)}"
                            + (f", furthest {frow + 1}" if frow > row else "")
                            + ". ' jumps to the furthest.")
        return self.resume_note

    def session_now(self) -> Session | None:
        if self.resuming or self.sort_missing or not self.model.rels:
            return None
        row = self.current_row()
        cur = self.model.rels[row] if 0 <= row < len(self.model.rels) else None

        def key(rel):
            return None if rel is None else json_key(self.sort_key(rel))

        view = "full" if self.stack.currentWidget() is self.viewer else "grid"
        return Session(cur, key(cur), self.furthest, key(self.furthest),
                       self.sort_mode, view, self.thumb_size)

    def save_session(self) -> str | None:
        """Write .cull_session.json if it changed. Returns an error, or None."""
        if self.marks.read_only:
            return None
        s = self.session_now()
        if s is None or s == self.saved_session:
            return None
        try:
            sess.save(self.root, s)
        except OSError as e:
            return f"Could not save {SESSION_FILE}: {e}"
        self.saved_session = s
        return None

    def update_status(self) -> None:
        n = len(self.model.rels)
        m = len(self.marks.marked & self.model.rel_set)
        stale = len(self.marks.marked) - m
        parts = [f"{m} marked / {n}"]
        if stale:
            parts.append(f"{stale} stale")
        if self.anchor is not None:
            lo, hi = self.range_rows()
            parts.append(f"RANGE {hi - lo + 1}")
        if self.sort_missing:
            parts.append(f"reading dates {n - len(self.sort_missing)}/{n}")
        else:
            parts.append(f"sort: {self.sort_mode}")
        parts.append("advance" if self.advance else "no advance")
        if self.marks.dirty:
            parts.append("unsaved")
        if self.marks.read_only:
            parts.append("READ-ONLY")
        self.count_label.setText("   ·   ".join(parts))
        row = self.current_row()
        self.file_label.setText(
            f"{row + 1}/{n}  {self.model.rels[row]}" if 0 <= row < n else "")

    def common_key(self, t: str) -> bool:
        """Keys shared by the grid and the full view. True if handled."""
        if t == "m":
            self.mark_key()
        elif t == "M":
            self.move_marked()
        elif t == "v":
            self.set_visual(self.anchor is None)
        elif t == "a":
            self.advance = not self.advance
            self.statusBar().showMessage(
                "Auto-advance on" if self.advance else "Auto-advance off", 2000)
            self.update_status()
        elif t == "s":
            self.set_sort("name" if self.sort_mode == "date" else "date")
        elif t == "'":
            self.jump_furthest()
        elif t == "?":
            self.show_help()
        else:
            return False
        return True

    def show_help(self) -> None:
        state = [f"Sort: {self.sort_mode}",
                 "auto-advance " + ("on" if self.advance else "off")]
        if self.marks.read_only:
            state.append("read-only")
        HelpDialog(self, ", ".join(state) + ".").exec()

    # -- marks, ranges and saving
    def set_visual(self, on: bool) -> None:
        row = self.current_row()
        self.anchor = row if on and row >= 0 else None
        self.grid.viewport().update()
        self.viewer.update()
        self.update_status()

    def range_rows(self) -> tuple[int, int]:
        row = self.current_row()
        return (min(self.anchor, row), max(self.anchor, row))

    def in_range(self, row: int) -> bool:
        if self.anchor is None:
            return False
        lo, hi = self.range_rows()
        return lo <= row <= hi

    def _read_only_notice(self) -> bool:
        if self.marks.read_only:
            self.statusBar().showMessage(
                "Read-only: another cull has this folder open, or it is not writable.", 5000)
        return self.marks.read_only

    def mark_key(self) -> None:
        row = self.current_row()
        if not (0 <= row < len(self.model.rels)) or self._read_only_notice():
            return
        if self.anchor is not None:
            lo, hi = self.range_rows()
            rels = self.model.rels[lo:hi + 1]
            value = not all(r in self.marks.marked for r in rels)
            self.marks.set_many(rels, value)
            self.anchor = None
            self.statusBar().showMessage(
                f"{'Marked' if value else 'Unmarked'} {len(rels)} images", 3000)
            self.grid.viewport().update()
        else:
            self.marks.toggle(self.model.rels[row])
            self.model.touch(row)
            if self.advance and row + 1 < len(self.model.rels):
                self.go_to(row + 1)
        self.viewer.update()
        self.update_status()

    def save_marks(self, quiet=False) -> bool:
        err = self.save_session()
        if err:
            self.statusBar().showMessage(err, 15000)
        try:
            self.marks.save()
        except OSError as e:
            self.statusBar().showMessage(f"Could not save {MARKS_FILE}: {e}", 15000)
            return False
        if not quiet:
            self.statusBar().showMessage(f"Saved {MARKS_FILE}", 2000)
        self.update_status()
        return True

    def final_save(self) -> None:
        self.autosave_timer.stop()
        self.stop_mover()
        self.thumb_loader.shutdown()
        self.full_loader.shutdown()
        self.meta_loader.shutdown()
        err = self.save_session()
        if err:
            print(f"cull: {err}", file=sys.stderr)
        try:
            self.marks.save()
        except OSError as e:
            print(f"cull: could not save {MARKS_FILE}: {e}", file=sys.stderr)

    def closeEvent(self, ev):
        if self.mover is not None:
            ans = QMessageBox.question(
                self, "cull", "A move is running. Stop it and quit? Files already "
                "moved stay moved; the file being copied stays where it was.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
            self.stop_mover()
        if not self.save_marks(quiet=True):
            ans = QMessageBox.warning(
                self, "cull", f"Could not save {MARKS_FILE}. Quit anyway and lose "
                "the unsaved marks?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
        ev.accept()

    # -- thumbnails
    def apply_thumb_size(self) -> None:
        s = self.thumb_size
        text_h = self.grid.fontMetrics().height() + 6
        self.grid.setIconSize(QSize(s, s))
        self.grid.setGridSize(QSize(s + 2 * PAD, s + 2 * PAD + text_h))
        self.thumb_loader.cancel_queued()
        self.grid.viewport().update()
        idx = self.grid.currentIndex()
        if idx.isValid():
            self.grid.scrollTo(idx)
        self.prefetch_timer.start()

    def zoom(self, step: int) -> None:
        i = THUMB_SIZES.index(self.thumb_size) if self.thumb_size in THUMB_SIZES else 3
        i = max(0, min(len(THUMB_SIZES) - 1, i + step))
        if THUMB_SIZES[i] != self.thumb_size:
            self.thumb_size = THUMB_SIZES[i]
            self.apply_thumb_size()

    def on_scroll(self, _value) -> None:
        self.thumb_loader.cancel_queued()  # visible items re-request when painted
        self.prefetch_timer.start()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.prefetch_timer.start()

    def prefetch(self) -> None:
        """Queue thumbnails for two grid rows above and below the visible area."""
        n = len(self.model.rels)
        if not n or self.stack.currentWidget() is not self.grid:
            return
        gs = self.grid.gridSize()
        vp = self.grid.viewport().rect()
        cols = max(1, vp.width() // max(1, gs.width()))
        line = self.grid.verticalScrollBar().value() // max(1, gs.height())
        lines = vp.height() // max(1, gs.height()) + 2
        first, last = line * cols, min(n - 1, (line + lines) * cols - 1)
        buf = 2 * cols
        target = self.thumb_target()
        rows = list(range(max(0, first - buf), first)) + \
            list(range(last + 1, min(n, last + 1 + buf)))
        for row in rows:
            path = self.model.abs[row]
            if not self.thumbs.has(path, target):
                self.thumbs.request(path, target, 0)

    def on_thumb_loaded(self, key, gen, img) -> None:
        path, side = key
        self.thumb_loader.done(key, gen)
        e = self.thumbs.items.get(path)
        if side != self.thumb_target() and e is not None and e[1] is not None:
            return  # outdated size; keep what we have
        if path not in self.model.row_of:
            return  # moved away meanwhile
        self.thumbs.put(path, side, img)
        row = self.model.row_of[path]
        self.grid.update(self.model.index(row))
        if self.viewer.row == row:
            self.viewer.update()

    # -- full view
    def open_viewer(self) -> None:
        row = self.current_row()
        if row < 0:
            return
        self.stack.setCurrentWidget(self.viewer)
        self.viewer.setFocus()
        self.show_row(row)

    def close_viewer(self) -> None:
        row = self.viewer.row
        self.stack.setCurrentWidget(self.grid)
        self.grid.setFocus()
        if 0 <= row < len(self.model.rels):
            idx = self.model.index(row)
            self.grid.setCurrentIndex(idx)
            self.grid.scrollTo(idx)
        self.update_status()

    def step(self, delta: int) -> None:
        self.show_row(self.viewer.row + delta)

    def show_row(self, row: int) -> None:
        n = len(self.model.rels)
        if not n:
            return
        row = max(0, min(n - 1, row))
        self.viewer.row = row
        self.grid.setCurrentIndex(self.model.index(row))
        side = self.full_target()
        for r, prio in ((row, 10), (row + 1, 5), (row - 1, 4)):
            if 0 <= r < n:
                path = self.model.abs[r]
                if path in self.full_cache:
                    self.full_cache.move_to_end(path)
                else:
                    self.full_loader.request(path, lambda p=path: load_image(p, side), prio)
        if self.overlay:
            self.meta_for(self.model.abs[row])
        self.viewer.update()
        self.update_status()

    def on_full_loaded(self, path, gen, img) -> None:
        self.full_loader.done(path, gen)
        if path not in self.model.row_of:
            return
        self.full_cache[path] = None if img is None or img.isNull() else QPixmap.fromImage(img)
        self.full_cache.move_to_end(path)
        while len(self.full_cache) > FULL_CACHE_ITEMS:
            self.full_cache.popitem(last=False)
        if self.model.row_of[path] == self.viewer.row:
            self.viewer.update()

    # -- metadata: overlay and date sort
    def toggle_overlay(self) -> None:
        self.set_overlay(not self.overlay)

    def set_overlay(self, on: bool) -> None:
        self.overlay = on
        self.settings.setValue("viewer/overlay", on)
        if on and 0 <= self.viewer.row < len(self.model.abs):
            self.meta_for(self.model.abs[self.viewer.row])
        self.viewer.update()

    def meta_for(self, path: str, priority: int = 10) -> Meta | None:
        m = self.meta_cache.get(path)
        if m is None:
            self.meta_loader.request(path, lambda: read_meta(path), priority)
        return m

    def on_meta_loaded(self, path, gen, meta) -> None:
        self.meta_loader.done(path, gen)
        if meta is None:
            meta = Meta(path, 0.0, "mtime")
        self.meta_cache[path] = meta
        if 0 <= self.viewer.row < len(self.model.abs) and \
                self.model.abs[self.viewer.row] == path:
            self.viewer.update()
        if self.sort_missing:
            self.sort_missing.discard(path)
            if not self.sort_missing:
                self.apply_order()
                self.note_reached()
            elif len(self.sort_missing) % 50 == 0:
                self.update_status()

    def set_sort(self, mode: str) -> None:
        self.sort_mode = mode
        self.sort_missing = set()
        if mode == "date":
            missing = [p for p in self.model.abs if p not in self.meta_cache]
            if missing:
                self.sort_missing = set(missing)
                for p in missing:
                    self.meta_for(p, priority=0)
                self.update_status()
                return
        self.apply_order()

    def sort_key(self, rel: str):
        if self.sort_mode == "date":
            m = self.meta_cache.get(os.path.join(self.root, rel))
            return (0, m.time if m else float("inf"), natural_key(rel))
        return (natural_key(rel),)

    def apply_order(self) -> None:
        """Reorder the model, keeping the current image (and range anchor)."""
        row = self.current_row()
        cur = self.model.rels[row] if row >= 0 else None
        anchor = self.model.rels[self.anchor] if self.anchor is not None else None
        order = sorted(self.model.rels, key=self.sort_key)
        if order != self.model.rels:
            self.model.set_paths(order)
            self.prefetch_timer.start()
            if cur is not None:
                new = self.model.rels.index(cur)
                if self.stack.currentWidget() is self.viewer:
                    self.viewer.row = new
                self.go_to(new)
            if anchor is not None:
                self.anchor = self.model.rels.index(anchor)
        note = self.resume() if self.resuming else ""
        self.statusBar().showMessage(note or f"Sorted by {self.sort_mode}",
                                     15000 if note else 2000)
        self.update_status()

    # -- batch move
    def _dest_start_dir(self) -> str:
        try:
            by_root = json.loads(self.settings.value("move/dest_by_root", "{}"))
        except (TypeError, ValueError):
            by_root = {}
        for d in (by_root.get(self.root), self.settings.value("move/last_dest", None),
                  os.path.dirname(self.root)):
            if d and os.path.isdir(d):
                return d
        return self.root

    def _remember_dest(self, dest: str) -> None:
        try:
            by_root = json.loads(self.settings.value("move/dest_by_root", "{}"))
        except (TypeError, ValueError):
            by_root = {}
        by_root[self.root] = dest
        self.settings.setValue("move/dest_by_root", json.dumps(by_root))
        self.settings.setValue("move/last_dest", dest)

    def move_marked(self) -> None:
        if self.mover is not None:
            self.statusBar().showMessage("A move is already running.", 3000)
            return
        if self.marks.read_only:
            self.statusBar().showMessage("Read-only: moving is disabled.", 5000)
            return
        rows = [i for i, r in enumerate(self.model.rels) if r in self.marks.marked]
        if not rows:
            self.statusBar().showMessage("No marked images to move.", 4000)
            return
        dest = QFileDialog.getExistingDirectory(
            self, f"Move {len(rows)} marked images to…", self._dest_start_dir())
        if not dest:
            return
        dest = os.path.realpath(dest)

        plan, taken, skipped, total = [], set(), 0, 0
        for i in rows:
            rel, src = self.model.rels[i], self.model.abs[i]
            if os.path.realpath(os.path.dirname(src)) == dest:
                skipped += 1
                continue
            name = unique_name(dest, os.path.basename(rel), taken)
            taken.add(name.casefold())
            plan.append((rel, src, os.path.join(dest, name)))
            try:
                total += os.lstat(src).st_size
            except OSError:
                pass
        if not plan:
            self.statusBar().showMessage("The marked images are already in that folder.", 5000)
            return
        try:
            cross = os.stat(self.root).st_dev != os.stat(dest).st_dev
        except OSError as e:
            QMessageBox.critical(self, "cull", f"Cannot use {dest}: {e}")
            return

        renamed = sum(os.path.basename(s) != os.path.basename(d) for _, s, d in plan)
        text = f"Move {len(plan)} marked images ({human_size(total)}) to\n{dest}\n\n"
        text += ("Different disk: each file is copied, flushed to disk and size-checked, "
                 "and only then removed from here." if cross
                 else "Same disk: each file is renamed (instant).")
        if renamed:
            text += f"\n\n{renamed} will get a ' (n)' suffix because the name is taken."
        if skipped:
            text += f"\n{skipped} are already in that folder and are skipped."
        text += f"\n\nEvery move is logged in {LOG_FILE}; undo with: cull --undo"
        box = QMessageBox(QMessageBox.Icon.Question, "cull: confirm move", text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                          self)
        box.setDetailedText("\n".join(f"{rel}  →  {d}" for rel, _, d in plan))
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        try:
            log = MoveLog(self.root)
        except OSError as e:
            QMessageBox.critical(self, "cull", f"Cannot open {LOG_FILE}, nothing moved: {e}")
            return
        self._remember_dest(dest)
        self.save_marks(quiet=True)

        prog = QProgressDialog("Moving…", "Stop", 0, len(plan), self)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(300)
        prog.setAutoClose(False)
        prog.setAutoReset(False)
        worker = MoveWorker(plan, log, self)
        self.mover = worker

        def on_progress(k, rel):
            prog.setValue(k)
            prog.setLabelText(f"Moving {rel}")

        def on_cancel():
            prog.setLabelText("Stopping…")
            worker.cancel()

        def on_done(moved, errors, cancelled):
            prog.setValue(len(plan))
            prog.close()
            if self.mover is not worker:
                return  # stop_mover already handled it
            self.mover = None
            self.after_move(moved, rows[0])
            msg = f"Moved {len(moved)} of {len(plan)} images to {dest}"
            msg += f" (stopped; batch {log.batch})." if cancelled else f" (batch {log.batch})."
            if errors:
                QMessageBox.warning(
                    self, "cull", msg + "\n\nProblems:\n" + "\n".join(errors[:30])
                    + ("\n…" if len(errors) > 30 else ""))
            else:
                self.statusBar().showMessage(msg, 8000)

        worker.progress.connect(on_progress)
        worker.done.connect(on_done)
        prog.canceled.connect(on_cancel)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def stop_mover(self) -> None:
        """Cancel a running move and wait for it; used on quit."""
        w = self.mover
        if w is not None:
            w.done.disconnect()
            w.cancel()
            w.wait()
            self.mover = None
            self.after_move(w.moved, 0)

    def after_move(self, moved: list[str], first_row: int) -> None:
        if not moved:
            return
        gone = set(moved)
        for rel in moved:
            path = os.path.join(self.root, rel)
            self.thumbs.forget(path)
            self.full_cache.pop(path, None)
            self.meta_cache.pop(path, None)
        self.marks.remove(gone)
        self.anchor = None
        if self.furthest in gone:  # fall back to the nearest earlier image that stays
            i = self.model.rels.index(self.furthest)
            self.furthest = next((r for r in reversed(self.model.rels[:i]) if r not in gone),
                                 None)
        self.model.set_paths([r for r in self.model.rels if r not in gone])
        n = len(self.model.rels)
        if n:
            idx = self.model.index(min(first_row, n - 1))
            self.grid.setCurrentIndex(idx)
            self.grid.scrollTo(idx)
        self.save_marks(quiet=True)
        self.update_status()

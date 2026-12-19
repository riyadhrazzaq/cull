"""The full view: one image fit to the window, with an optional EXIF overlay."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .grid import MARK_COLOR, draw_check

if TYPE_CHECKING:
    from .window import MainWindow


def _text_box(p: QPainter, x: float, y: float, lines: list[str], bottom: bool = False):
    fm = p.fontMetrics()
    lh = fm.height()
    w = max(fm.horizontalAdvance(s) for s in lines) + 16
    h = lh * len(lines) + 8
    if bottom:
        y -= h
    box = QRectF(x, y, w, h)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 160))
    p.drawRoundedRect(box, 4, 4)
    p.setPen(QColor(235, 235, 235))
    for i, s in enumerate(lines):
        p.drawText(QRectF(x + 8, y + 4 + i * lh, w - 16, lh),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, s)


class Viewer(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.row = -1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoFillBackground(False)

    def keyPressEvent(self, ev):
        t = ev.text()
        key = ev.key()
        win = self.win
        if t == "h" or key == Qt.Key.Key_Left:
            win.step(-1)
        elif t == "l" or key == Qt.Key.Key_Right:
            win.step(1)
        elif t == "g":
            win.show_row(0)
        elif t == "G":
            win.show_row(len(win.model.rels) - 1)
        elif key == Qt.Key.Key_Escape and win.anchor is not None:
            win.set_visual(False)
        elif t == "M":
            win.close_viewer()
            win.move_marked()
        elif t == "i":
            win.toggle_overlay()
        elif win.common_key(t):
            pass
        elif t in ("o", "q") or key in (Qt.Key.Key_Return, Qt.Key.Key_Enter,
                                        Qt.Key.Key_Escape):
            win.close_viewer()
        else:
            super().keyPressEvent(ev)

    def paintEvent(self, ev):
        win = self.win
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(12, 12, 12))
        if not (0 <= self.row < len(win.model.rels)):
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = win.model.abs[self.row]
        rel = win.model.rels[self.row]
        found = path in win.full_cache
        pm = win.full_cache.get(path)
        if pm is None:  # show the thumbnail until the full image arrives
            e = win.thumbs.items.get(path)
            pm = e[1] if e else None
        if pm is not None:
            dpr = self.devicePixelRatioF()
            pw, ph = pm.width() / dpr, pm.height() / dpr
            scale = min(self.width() / pw, self.height() / ph)
            w, h = pw * scale, ph * scale
            p.drawPixmap(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h),
                         pm, QRectF(pm.rect()))
        p.setPen(QColor(220, 220, 220))
        if pm is None:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "cannot read this image" if found else "loading…")

        info = f"{self.row + 1} / {len(win.model.rels)}    {rel}"
        if win.anchor is not None:
            lo, hi = win.range_rows()
            info += f"    [range: {hi - lo + 1}]"
        _text_box(p, 8, 8, [info])

        if win.overlay:
            meta = win.meta_for(path)
            lines = meta.lines() if meta is not None else ["reading…"]
            if lines:
                _text_box(p, 8, self.height() - 8, lines, bottom=True)

        if rel in win.marks.marked:
            p.setPen(QPen(QColor(MARK_COLOR), 6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(self.rect()).adjusted(3, 3, -3, -3))
            draw_check(p, self.width() - 34, 34, 18)

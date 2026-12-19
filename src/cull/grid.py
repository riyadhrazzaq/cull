"""The thumbnail grid: model, delegate and view."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

if TYPE_CHECKING:
    from .window import MainWindow

PAD = 6
MARK_COLOR = "#ff9800"
# Grid background: name -> (background, text colour). The first is the default.
BACKGROUNDS = {
    "white": ("#ffffff", "#000000"),
    "light-gray": ("#d9d9d9", "#000000"),
    "dark-gray": ("#3a3a3a", "#eeeeee"),
}


class ImageModel(QAbstractListModel):
    def __init__(self, root: str, rels: list[str]):
        super().__init__()
        self.root = root
        self._set(rels)

    def _set(self, rels):
        self.rels = list(rels)
        self.abs = [os.path.join(self.root, r) for r in self.rels]
        self.row_of = {p: i for i, p in enumerate(self.abs)}
        self.rel_set = set(self.rels)

    def set_paths(self, rels):
        self.beginResetModel()
        self._set(rels)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rels)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return os.path.basename(self.rels[index.row()])
        if role == Qt.ItemDataRole.ToolTipRole:
            return self.rels[index.row()]
        return None

    def touch(self, row: int) -> None:
        i = self.index(row)
        self.dataChanged.emit(i, i)


def draw_check(p: QPainter, center_x: float, center_y: float, r: float) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(MARK_COLOR))
    p.drawEllipse(QRectF(center_x - r, center_y - r, 2 * r, 2 * r))
    pen = QPen(QColor("white"), max(2.0, r / 4))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline([
        QPoint(round(center_x - r * 0.45), round(center_y)),
        QPoint(round(center_x - r * 0.1), round(center_y + r * 0.35)),
        QPoint(round(center_x + r * 0.5), round(center_y - r * 0.35)),
    ])


class ThumbDelegate(QStyledItemDelegate):
    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win

    def sizeHint(self, option, index):
        return self.win.grid.gridSize()

    def paint(self, p: QPainter, opt, index):
        win = self.win
        row = index.row()
        path = win.model.abs[row]
        rel = win.model.rels[row]
        s = win.thumb_size
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        cell = QRectF(r.adjusted(2, 2, -2, -2))
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(opt.palette.highlight())
            p.drawRoundedRect(cell, 6, 6)
        elif win.in_range(row):
            c = QColor(MARK_COLOR)
            c.setAlpha(70)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(cell, 6, 6)

        area = QRect(r.x() + PAD, r.y() + PAD, r.width() - 2 * PAD, s)
        pm, exact, failed = win.thumbs.get(path, win.thumb_target())
        img_rect = QRectF(area)
        if pm is not None:
            dpr = win.devicePixelRatioF()
            pw, ph = pm.width() / dpr, pm.height() / dpr
            scale = min(area.width() / pw, area.height() / ph)
            if exact:
                scale = min(scale, 1.0)
            w, h = pw * scale, ph * scale
            img_rect = QRectF(area.x() + (area.width() - w) / 2,
                              area.y() + (area.height() - h) / 2, w, h)
            p.drawPixmap(img_rect, pm, QRectF(pm.rect()))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(win.grid.placeholder)
            p.drawRect(img_rect)
            if failed:
                p.setPen(opt.palette.text().color())
                p.drawText(area, Qt.AlignmentFlag.AlignCenter, "cannot read")

        marked = rel in win.marks.marked
        if marked:
            p.setPen(QPen(QColor(MARK_COLOR), 4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(img_rect.adjusted(-2, -2, 2, 2))
            rad = max(9.0, s / 12)
            draw_check(p, img_rect.right() - rad - 2, img_rect.top() + rad + 2, rad)

        text_rect = QRect(r.x() + PAD, area.bottom() + 4, r.width() - 2 * PAD,
                          r.bottom() - area.bottom() - 4)
        font = QFont(opt.font)
        font.setBold(marked)
        p.setFont(font)
        p.setPen(opt.palette.highlightedText().color() if selected
                 else opt.palette.text().color())
        name = p.fontMetrics().elidedText(os.path.basename(rel),
                                          Qt.TextElideMode.ElideMiddle,
                                          text_rect.width())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, name)
        p.restore()


class GridView(QListView):
    MOVES = {
        "h": QAbstractItemView.CursorAction.MoveLeft,
        "l": QAbstractItemView.CursorAction.MoveRight,
        "k": QAbstractItemView.CursorAction.MoveUp,
        "j": QAbstractItemView.CursorAction.MoveDown,
        "g": QAbstractItemView.CursorAction.MoveHome,
        "G": QAbstractItemView.CursorAction.MoveEnd,
    }

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setWrapping(True)
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.placeholder = QColor(128, 128, 128, 40)  # box shown until a thumbnail loads

    def set_background(self, name: str) -> None:
        """Set the grid's background and file-name colour; name is a BACKGROUNDS key."""
        bg, fg = BACKGROUNDS[name]
        pal = self.palette()
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
            pal.setColor(group, QPalette.ColorRole.Base, QColor(bg))
            pal.setColor(group, QPalette.ColorRole.Text, QColor(fg))
        self.setPalette(pal)
        dark = QColor(bg).lightness() < 128
        self.placeholder = QColor(255, 255, 255, 30) if dark else QColor(128, 128, 128, 40)
        self.viewport().update()

    def keyPressEvent(self, ev):
        t = ev.text()
        key = ev.key()
        if t in self.MOVES:
            idx = self.moveCursor(self.MOVES[t], Qt.KeyboardModifier.NoModifier)
            if idx.isValid():
                self.setCurrentIndex(idx)
                self.scrollTo(idx)
        elif key == Qt.Key.Key_Escape and self.win.anchor is not None:
            self.win.set_visual(False)
        elif self.win.common_key(t):
            pass
        elif t == "o" or key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.win.open_viewer()
        elif t == "i":
            self.win.set_overlay(True)
            self.win.open_viewer()
        elif t in ("+", "="):
            self.win.zoom(1)
        elif t == "-":
            self.win.zoom(-1)
        else:
            super().keyPressEvent(ev)

    def keyboardSearch(self, search):
        pass  # no type-to-search: unbound letters must not move the cursor

    def mousePressEvent(self, ev):
        if (ev.button() == Qt.MouseButton.LeftButton
                and ev.modifiers() & Qt.KeyboardModifier.ShiftModifier
                and self.win.anchor is None):
            self.win.set_visual(True)  # anchor at the current image; the click moves
        super().mousePressEvent(ev)

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            dy = ev.angleDelta().y()
            if dy:
                self.win.zoom(1 if dy > 0 else -1)
            ev.accept()
        else:
            super().wheelEvent(ev)

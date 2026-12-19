"""The keyboard help dialog (? or F1)."""

from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QScrollArea, QVBoxLayout

# (key, grid, full view). The README "Keys" table has the same rows: tests/test_help.py checks it.
KEYS: list[tuple[str, str, str]] = [
    ("h j k l / arrows", "move", "h/l: previous/next"),
    ("g / G", "first / last", "first / last"),
    ("Enter / o", "open full view", "back to grid (also Esc, q)"),
    ("m", "toggle mark, then go to the next image", "same"),
    ("v", "start / stop a range at the current image", "same"),
    ("m (in a range)", "mark the range, or unmark it if all of it is marked", "same"),
    ("Esc", "cancel the range", "cancel the range"),
    ("Shift+click", "range from the current image to the clicked one", ""),
    ("a", "auto-advance after `m` on/off", "same"),
    ("s", "sort by name / capture date", "same"),
    ("'", "jump to the furthest image reached", "same"),
    ("i", "open full view with the EXIF overlay", "EXIF overlay on/off (remembered)"),
    ("M", "move marked images…", "move marked images…"),
    ("+ / - / Ctrl+wheel", "thumbnail size", ""),
    ("? / F1", "this help", "same"),
    ("Ctrl+Q", "quit", "quit"),
]


def _cell(s: str) -> str:
    return re.sub(r"`([^`]*)`", r"<code>\1</code>", html.escape(s))


def keys_html(footer: str = "") -> str:
    rows = "".join(
        f"<tr><td><b><code>{html.escape(k)}</code></b></td><td>{_cell(g)}</td><td>{_cell(f)}</td></tr>"
        for k, g, f in KEYS)
    foot = f"<p>{html.escape(footer)}</p>" if footer else ""
    return ("<table cellspacing='0' cellpadding='4'>"
            "<tr><th align='left'>Key</th><th align='left'>Grid</th>"
            f"<th align='left'>Full view</th></tr>{rows}</table>{foot}")


class HelpDialog(QDialog):
    def __init__(self, parent=None, footer: str = ""):
        super().__init__(parent)
        self.setWindowTitle("cull: keys")
        self.setModal(True)
        label = QLabel(keys_html(footer))
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        scroll = QScrollArea()
        scroll.setWidget(label)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(scroll)
        lay.addWidget(buttons)
        hint = label.sizeHint()
        avail = parent.size() if parent is not None else hint
        self.resize(min(hint.width() + 40, max(400, avail.width() - 40)),
                    min(hint.height() + 80, max(300, avail.height() - 40)))

    def keyPressEvent(self, ev):
        if ev.text() in ("?", "q") or ev.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F1):
            self.accept()
        else:
            super().keyPressEvent(ev)  # Esc closes via reject()

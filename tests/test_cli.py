import pytest

from cull.cli import BG_CHOICES, build_parser
from cull.grid import BACKGROUNDS


def bg(*argv):
    return build_parser().parse_args(list(argv)).bg


def test_bg_default_is_white():
    assert bg() == "white"


@pytest.mark.parametrize("value, expected", [
    ("white", "white"),
    ("light-gray", "light-gray"),
    ("dark-gray", "dark-gray"),
    ("light-grey", "light-gray"),
    ("Dark-Grey", "dark-gray"),
])
def test_bg_values(value, expected):
    assert bg("--bg", value) == expected


def test_bg_rejects_other_values():
    with pytest.raises(SystemExit):
        bg("--bg", "black")


def test_choices_match_colours():
    assert set(BG_CHOICES) == set(BACKGROUNDS)


def test_grid_palette():
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication

    from cull.grid import GridView
    QApplication.instance() or QApplication([])
    g = GridView(None)
    g.set_background("dark-gray")
    pal = g.palette()
    assert pal.color(QPalette.ColorRole.Base) == QColor("#3a3a3a")
    assert pal.color(QPalette.ColorRole.Text) == QColor("#eeeeee")

from pathlib import Path

from cull.help import KEYS, HelpDialog, keys_html

README = Path(__file__).resolve().parent.parent / "README.md"


def readme_keys() -> list[tuple[str, str, str]]:
    text = README.read_text(encoding="utf-8")
    section = text.split("## Keys", 1)[1].split("\n## ", 1)[0]
    rows = [ln for ln in section.splitlines() if ln.startswith("|")][2:]  # skip header and ---
    return [tuple(c.strip() for c in ln.strip().strip("|").split("|")) for ln in rows]


def test_readme_table_matches_keys():
    assert readme_keys() == KEYS


def test_html_escapes_and_formats():
    out = keys_html("Sort: name.")
    assert "<code>m</code>" in out  # backticks become code
    assert "Sort: name." in out
    assert "`" not in out


def test_dialog_builds():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    d = HelpDialog(None, "x")
    assert d.windowTitle() == "cull: keys"

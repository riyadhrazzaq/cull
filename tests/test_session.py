import json

from PySide6.QtWidgets import QApplication

from cull.fsops import natural_key
from cull.marks import Marks
from cull.session import SESSION_FILE, Session, json_key, load, locate, save


def name_key(rel):
    return (natural_key(rel),)


def test_roundtrip(tmp_path):
    s = Session("b 2.jpg", json_key(name_key("b 2.jpg")), "c.jpg",
                json_key(name_key("c.jpg")), "date", "full", 256)
    save(str(tmp_path), s)
    assert load(str(tmp_path)) == s


def test_missing_file_is_empty(tmp_path):
    assert load(str(tmp_path)) == Session()


def test_bad_values_are_cleaned(tmp_path):
    (tmp_path / SESSION_FILE).write_text(json.dumps(
        {"current": 3, "sort": "size", "view": "x", "thumb_size": "big", "extra": 1}))
    assert load(str(tmp_path)) == Session()


def test_corrupt_file_raises(tmp_path):
    (tmp_path / SESSION_FILE).write_text("{not json")
    try:
        load(str(tmp_path))
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_locate_present_and_gone():
    rels = ["img1.jpg", "img2.jpg", "img10.jpg", "img20.jpg"]
    assert locate(rels, name_key, "img10.jpg", None) == (2, True)
    # img3 was moved away: land on the next one in natural order
    assert locate(rels, name_key, "img3.jpg", json_key(name_key("img3.jpg"))) == (2, False)
    assert locate(rels, name_key, "img99.jpg", json_key(name_key("img99.jpg"))) == (4, False)
    assert locate(rels, name_key, "gone.jpg", None) is None


def test_locate_date_keys():
    times = {"a.jpg": 30.0, "b.jpg": 10.0, "c.jpg": 20.0}

    def key(rel):
        return (0, times.get(rel, float("inf")), natural_key(rel))

    rels = sorted(times, key=key)  # b, c, a
    saved = json_key((0, 15.0, natural_key("x.jpg")))
    saved = json.loads(json.dumps(saved))  # as read back from the file
    assert locate(rels, key, "x.jpg", saved) == (1, False)


def _window(tmp_path, names, sort=None):
    from cull.window import MainWindow, Options
    QApplication.instance() or QApplication([])
    marks = Marks(str(tmp_path), read_only=False)
    return MainWindow(str(tmp_path), list(names), marks, Options(sort=sort))


def test_window_resumes_and_tracks_furthest(tmp_path):
    names = [f"p{i}.jpg" for i in range(1, 11)]
    w = _window(tmp_path, names)
    w.go_to(7)
    w.go_to(3)
    w.final_save()
    s = load(str(tmp_path))
    assert (s.current, s.furthest, s.sort) == ("p4.jpg", "p8.jpg", "name")

    w2 = _window(tmp_path, names)
    assert w2.current_row() == 3 and w2.furthest == "p8.jpg"
    w2.jump_furthest()
    assert w2.current_row() == 7
    w2.final_save()

    # p8 (furthest, now current) was moved away: open at p9, furthest stays before it
    w3 = _window(tmp_path, [n for n in names if n != "p8.jpg"])
    assert w3.model.rels[w3.current_row()] == "p9.jpg"
    w3.final_save()


def test_read_only_does_not_save(tmp_path):
    from cull.window import MainWindow, Options
    QApplication.instance() or QApplication([])
    w = MainWindow(str(tmp_path), ["a.jpg", "b.jpg"], Marks(str(tmp_path), True), Options())
    w.go_to(1)
    w.final_save()
    assert not (tmp_path / SESSION_FILE).exists()

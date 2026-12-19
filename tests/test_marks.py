from cull.fsops import MARKS_FILE
from cull.marks import Marks


def test_save_load_roundtrip(tmp_path):
    m = Marks(str(tmp_path), read_only=False)
    names = {"a.jpg", "sub/b c.jpg", "new\nline.jpg", "back\\slash.jpg"}
    m.set_many(names, True)
    m.save()
    assert not m.dirty
    m2 = Marks(str(tmp_path), read_only=False)
    m2.load()
    assert m2.marked == names


def test_toggle_and_range():
    m = Marks("/nonexistent", read_only=True)
    assert m.toggle("a") is True
    assert m.toggle("a") is False
    m.set_many(["a", "b"], True)
    m.set_many(["b"], False)
    assert m.marked == {"a"} and m.dirty


def test_read_only_never_writes(tmp_path):
    (tmp_path / MARKS_FILE).write_text("keep.jpg\n")
    m = Marks(str(tmp_path), read_only=True)
    m.load()
    m.toggle("other.jpg")
    m.save()
    assert (tmp_path / MARKS_FILE).read_text() == "keep.jpg\n"

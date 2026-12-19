import io
import os

from cull.fsops import LOG_FILE, MoveLog, move_file, read_log
from cull.undo import batches, run, undo_batch


def write(p, data=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


def do_moves(root, names, dest, batch):
    with MoveLog(root, batch) as log:
        for n in names:
            src = os.path.join(root, n)
            log.add(src, move_file(src, os.path.join(dest, os.path.basename(n))))


def test_undo_last_batch(tmp_path):
    root, dest = str(tmp_path / "r"), str(tmp_path / "d")
    for n in ("a.jpg", "b.jpg", "c.jpg"):
        write(os.path.join(root, n), n.encode())
    os.mkdir(dest)
    do_moves(root, ["a.jpg"], dest, "b1")
    do_moves(root, ["b.jpg", "c.jpg"], dest, "b2")
    out = io.StringIO()
    assert run(root, None, False, False, True, out=out) == 0
    assert set(os.listdir(root)) == {".cull.lock", LOG_FILE, "b.jpg", "c.jpg"}
    assert os.listdir(dest) == ["a.jpg"]
    assert [b.id for b in batches(root)][:2] == ["b1", "b2"]
    assert batches(root)[-1].id.startswith("undo-")


def test_undo_never_overwrites_and_is_redoable(tmp_path):
    root, dest = str(tmp_path / "r"), str(tmp_path / "d")
    write(os.path.join(root, "a.jpg"), b"orig")
    os.mkdir(dest)
    do_moves(root, ["a.jpg"], dest, "b1")
    write(os.path.join(root, "a.jpg"), b"newcomer")
    res = undo_batch(root, batches(root)[0])
    assert res.restored[0][1] == os.path.join(root, "a (1).jpg")
    assert open(os.path.join(root, "a.jpg"), "rb").read() == b"newcomer"
    assert open(os.path.join(root, "a (1).jpg"), "rb").read() == b"orig"
    # undo the undo: back to the destination
    undo_batch(root, batches(root)[-1])
    assert open(os.path.join(dest, "a.jpg"), "rb").read() == b"orig"


def test_missing_files_are_reported(tmp_path):
    root, dest = str(tmp_path / "r"), str(tmp_path / "d")
    write(os.path.join(root, "a.jpg"))
    os.mkdir(dest)
    do_moves(root, ["a.jpg"], dest, "b1")
    os.rename(os.path.join(dest, "a.jpg"), os.path.join(dest, "elsewhere.jpg"))
    res = undo_batch(root, batches(root)[0])
    assert res.missing == [os.path.join(dest, "a.jpg")] and not res.restored


def test_legacy_needs_flag(tmp_path):
    root, dest = str(tmp_path / "r"), str(tmp_path / "d")
    write(os.path.join(dest, "a.jpg"))
    os.makedirs(root)
    with open(os.path.join(root, LOG_FILE), "w") as f:
        f.write(f"t\t{root}/a.jpg\t{dest}/a.jpg\n")
    assert run(root, None, False, False, True, out=io.StringIO()) == 1
    assert run(root, None, True, False, True, out=io.StringIO()) == 0
    assert os.path.exists(os.path.join(root, "a.jpg"))


def test_confirmation_declined(tmp_path):
    root, dest = str(tmp_path / "r"), str(tmp_path / "d")
    write(os.path.join(root, "a.jpg"))
    os.mkdir(dest)
    do_moves(root, ["a.jpg"], dest, "b1")
    assert run(root, None, False, False, False, out=io.StringIO(),
               inp=io.StringIO("n\n")) == 1
    assert os.path.exists(os.path.join(dest, "a.jpg"))
    assert len(read_log(root)) == 1

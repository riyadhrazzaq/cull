import json
import os

from PIL import Image

from cull.meta import parse_exif_time, read_meta


def test_exif_date_and_fields(tmp_path):
    p = tmp_path / "a.jpg"
    im = Image.new("RGB", (40, 20))
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    exif[0x0110] = "Canon EOS R6"
    exif[0x0112] = 6  # rotated 90°
    sub = exif.get_ifd(0x8769)
    sub[0x9003] = "2021:06:05 14:03:02"
    sub[0x9011] = "+02:00"
    sub[0x8827] = 400
    sub[0x829A] = 0.004
    im.save(p, exif=exif)
    m = read_meta(str(p))
    assert m.time_source == "exif"
    assert m.taken == "2021-06-05 14:03:02 +0200"
    assert m.time == parse_exif_time("2021:06:05 14:03:02", "+02:00").timestamp()
    assert (m.width, m.height) == (20, 40)
    assert m.camera == "Canon EOS R6"
    assert m.iso == 400 and m.exposure == "1/250 s"


def test_takeout_then_mtime(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (4, 4)).save(a)
    Image.new("RGB", (4, 4)).save(b)
    (tmp_path / "a.png.supplemental-metadata.json").write_text(
        json.dumps({"photoTakenTime": {"timestamp": "1600000000"}}))
    os.utime(b, (1500000000, 1500000000))
    ma, mb = read_meta(str(a)), read_meta(str(b))
    assert (ma.time_source, ma.time) == ("takeout", 1600000000)
    assert (mb.time_source, mb.time) == ("mtime", 1500000000)


def test_unreadable_file(tmp_path):
    p = tmp_path / "bad.jpg"
    p.write_bytes(b"not an image")
    m = read_meta(str(p))
    assert m.time_source == "mtime" and m.width is None

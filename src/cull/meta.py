"""Image metadata without Qt: EXIF fields and the capture time used for sorting."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_pil_lock = threading.Lock()
_pil_ready = False


def ensure_heif() -> None:
    """Register the HEIF/AVIF opener with Pillow once."""
    global _pil_ready
    with _pil_lock:
        if not _pil_ready:
            import pillow_heif
            pillow_heif.register_heif_opener()
            _pil_ready = True


@dataclass
class Meta:
    path: str
    time: float  # capture time as a POSIX timestamp, for sorting
    time_source: str  # "exif", "takeout" or "mtime"
    taken: str | None = None  # as shown to the user
    width: int | None = None
    height: int | None = None
    size: int | None = None
    camera: str | None = None
    lens: str | None = None
    iso: int | None = None
    exposure: str | None = None
    fnumber: str | None = None
    focal: str | None = None

    def lines(self) -> list[str]:
        from .fsops import human_size
        out = []
        if self.taken:
            out.append(self.taken)
        elif self.time_source != "exif":
            when = datetime.fromtimestamp(self.time).strftime("%Y-%m-%d %H:%M:%S")
            out.append(f"{when}  ({'Takeout' if self.time_source == 'takeout' else 'file time'})")
        dims = []
        if self.width and self.height:
            mp = self.width * self.height / 1e6
            dims.append(f"{self.width} × {self.height}  ({mp:.1f} MP)")
        if self.size is not None:
            dims.append(human_size(self.size))
        if dims:
            out.append("   ".join(dims))
        if self.camera:
            out.append(self.camera)
        if self.lens:
            out.append(self.lens)
        shot = [x for x in (self.focal, self.fnumber, self.exposure,
                            f"ISO {self.iso}" if self.iso else None) if x]
        if shot:
            out.append("   ".join(shot))
        return out


# EXIF tag ids
_MAKE, _MODEL, _DATETIME, _ORIENTATION = 0x010F, 0x0110, 0x0132, 0x0112
_EXPOSURE, _FNUMBER, _ISO = 0x829A, 0x829D, 0x8827
_DT_ORIGINAL, _OFFSET_ORIGINAL = 0x9003, 0x9011
_FOCAL, _LENS_MAKE, _LENS_MODEL = 0x920A, 0xA433, 0xA434
_EXIF_IFD = 0x8769


def _text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    v = str(v).strip("\x00 ").strip()
    return v or None


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def parse_exif_time(value: str, offset: str | None = None) -> datetime | None:
    """'YYYY:MM:DD HH:MM:SS' with an optional '+HH:MM' offset tag."""
    value = _text(value)
    if not value:
        return None
    try:
        dt = datetime.strptime(value[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    off = _text(offset)
    if off and len(off) >= 6 and off[0] in "+-":
        try:
            h, m = int(off[1:3]), int(off[4:6])
            sign = 1 if off[0] == "+" else -1
            dt = dt.replace(tzinfo=timezone(sign * timedelta(hours=h, minutes=m)))
        except ValueError:
            pass
    return dt


def _fmt_exposure(v) -> str | None:
    t = _num(v)
    if not t or t <= 0:
        return None
    if t >= 1:
        return f"{t:g} s"
    return f"1/{round(1 / t)} s"


def takeout_sidecars(path: str) -> list[str]:
    """Candidate Google Takeout JSON files for an image."""
    stem = os.path.splitext(path)[0]
    return [path + ".json", path + ".supplemental-metadata.json", stem + ".json"]


def takeout_time(path: str) -> float | None:
    for cand in takeout_sidecars(path):
        try:
            with open(cand, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        try:
            return float(data["photoTakenTime"]["timestamp"])
        except (KeyError, TypeError, ValueError):
            continue
    return None


def read_meta(path: str) -> Meta:
    """Read EXIF with Pillow (header only). Never raises for a bad image."""
    try:
        st = os.stat(path)
        size, mtime = st.st_size, st.st_mtime
    except OSError:
        size, mtime = None, 0.0
    m = Meta(path, mtime, "mtime", size=size)

    try:
        if os.path.splitext(path)[1].lower() in (".heic", ".heif", ".avif"):
            ensure_heif()
        from PIL import Image
        with Image.open(path) as im:
            m.width, m.height = im.size
            exif = im.getexif()
            sub = exif.get_ifd(_EXIF_IFD)
    except Exception:
        exif, sub = {}, {}

    if exif.get(_ORIENTATION) in (5, 6, 7, 8) and m.width:
        m.width, m.height = m.height, m.width
    make, model = _text(exif.get(_MAKE)), _text(exif.get(_MODEL))
    if model and make and not model.lower().startswith(make.split()[0].lower()):
        m.camera = f"{make} {model}"
    else:
        m.camera = model or make
    lens = _text(sub.get(_LENS_MODEL))
    lens_make = _text(sub.get(_LENS_MAKE))
    if lens and lens_make and not lens.lower().startswith(lens_make.lower()):
        lens = f"{lens_make} {lens}"
    m.lens = lens
    iso = sub.get(_ISO)
    if isinstance(iso, (tuple, list)):
        iso = iso[0] if iso else None
    m.iso = int(iso) if _num(iso) else None
    m.exposure = _fmt_exposure(sub.get(_EXPOSURE))
    fn = _num(sub.get(_FNUMBER))
    m.fnumber = f"f/{fn:g}" if fn else None
    fl = _num(sub.get(_FOCAL))
    m.focal = f"{fl:g} mm" if fl else None

    taken = parse_exif_time(sub.get(_DT_ORIGINAL), sub.get(_OFFSET_ORIGINAL)) \
        or parse_exif_time(exif.get(_DATETIME))
    if taken is not None:
        m.time, m.time_source = taken.timestamp(), "exif"
        m.taken = taken.strftime("%Y-%m-%d %H:%M:%S") + (
            taken.strftime(" %z") if taken.tzinfo else "")
    else:
        t = takeout_time(path)
        if t is not None:
            m.time, m.time_source = t, "takeout"
    return m

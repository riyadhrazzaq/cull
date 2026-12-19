"""Command line entry point."""

from __future__ import annotations

import argparse
import os
import signal
import socket
import sys

from .fsops import MARKS_FILE, acquire_lock, logged_dest_dirs, scan
from .marks import Marks


def install_signal_handlers(app) -> None:
    """Python signal handlers only run when Python code runs. The wakeup fd
    makes Qt's event loop call into Python as soon as a signal arrives."""
    from PySide6.QtCore import QSocketNotifier

    rsock, wsock = socket.socketpair()
    rsock.setblocking(False)
    wsock.setblocking(False)
    signal.set_wakeup_fd(wsock.fileno())
    notifier = QSocketNotifier(rsock.fileno(), QSocketNotifier.Type.Read, app)

    def drain():
        try:
            rsock.recv(4096)
        except OSError:
            pass

    notifier.activated.connect(drain)

    def handler(signum, frame):
        app.quit()

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, handler)
    app._cull_signal_refs = (rsock, wsock, notifier)


BG_CHOICES = ("white", "light-gray", "dark-gray")  # same keys as grid.BACKGROUNDS


def bg_name(value: str) -> str:
    """Accept "grey" as well as "gray"."""
    return value.lower().replace("grey", "gray")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="cull", description="Mark images with the keyboard, then move the marked ones.")
    ap.add_argument("folder", nargs="?", default=".", help="folder of images (default: .)")
    ap.add_argument("-r", "--recursive", action="store_true", help="also scan subfolders")
    ap.add_argument("--autosave", type=float, default=30, metavar="SECONDS",
                    help="autosave interval for marks (default: 30)")
    ap.add_argument("--no-advance", action="store_true",
                    help="stay on the image after m (default: go to the next one)")
    ap.add_argument("--sort", choices=("name", "date"), default=None,
                    help="order: file name, or capture date from EXIF / Takeout JSON / "
                         "file time (default: the order you used last in this folder, "
                         "else name)")
    ap.add_argument("--bg", type=bg_name, choices=BG_CHOICES, default="white",
                    help="grid background: white, light-gray or dark-gray "
                         "(grey also works; default: white)")
    ap.add_argument("--no-thumb-cache", action="store_true",
                    help="do not read or write ~/.cache/thumbnails")
    u = ap.add_argument_group("undo (no window opens)")
    u.add_argument("--undo", action="store_true",
                   help="move the files of the last batch in moved_files.log back")
    u.add_argument("--list", action="store_true", help="with --undo: list the batches")
    u.add_argument("--batch", metavar="ID", help="with --undo: undo this batch")
    u.add_argument("--all-legacy", action="store_true",
                   help="with --undo: undo the log lines written before batch ids")
    u.add_argument("-y", "--yes", action="store_true", help="with --undo: do not ask")
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    root = os.path.realpath(args.folder)
    if not os.path.isdir(root):
        ap.error(f"not a folder: {args.folder}")
    if (args.list or args.batch or args.all_legacy or args.yes) and not args.undo:
        ap.error("--list, --batch, --all-legacy and --yes need --undo")
    if args.batch and args.all_legacy:
        ap.error("--batch and --all-legacy cannot be combined")
    if args.undo:
        from .undo import run
        return run(root, args.batch, args.all_legacy, args.list, args.yes)
    if args.autosave <= 0:
        ap.error("--autosave must be positive")

    from PySide6.QtGui import QImageReader
    from PySide6.QtWidgets import QApplication

    from .window import MainWindow, Options

    QImageReader.setAllocationLimit(1024)  # MB; large panoramas
    app = QApplication(sys.argv[:1])
    app.setApplicationName("cull")

    lock_fd, read_only = acquire_lock(root)  # kept open for the whole run
    notices = []
    if read_only:
        notices.append("Read-only: another cull has this folder open, or it is not writable.")
    marks = Marks(root, read_only)
    try:
        marks.load()
    except OSError as e:
        marks.read_only = True  # never overwrite a file we could not read
        notices.append(f"Could not read {MARKS_FILE} ({e}); read-only.")

    excludes = logged_dest_dirs(root) if args.recursive else []
    rels = scan(root, args.recursive, excludes)
    stale = len(marks.marked - set(rels))
    if stale:
        notices.append(f"{stale} marked files are missing; they stay in {MARKS_FILE}.")

    opts = Options(autosave_s=args.autosave, recursive=args.recursive,
                   advance=not args.no_advance, sort=args.sort,
                   thumb_cache=not args.no_thumb_cache, bg=args.bg)
    win = MainWindow(root, rels, marks, opts, "  ".join(notices))
    win.show()
    install_signal_handlers(app)
    try:
        rc = app.exec()
    finally:
        win.final_save()
        if lock_fd is not None:
            os.close(lock_fd)
    return rc

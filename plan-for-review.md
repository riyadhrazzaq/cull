# Plan: `cull`, a keyboard image marker (qimgv-like)

## Stack
- Python 3 + PySide6 (Qt). Qt decodes images in C++, so thumbnails are fast. A single file, run as `cull <folder>`.
- HEIC/AVIF from Google Takeout need `qt6-qtimageformats` and `kimageformats` (Fedora packages).

## Features (your requirements, in order)
1. CLI: `cull /path/to/dir`. Scans the top level only (recursion is an optional flag). Sorts by name.
2. Grid: QListView in icon mode with a virtual model. Thumbnails load lazily on a background thread pool, only for visible items plus a small buffer. QImageReader.setScaledSize decodes JPEGs at a reduced size, so it is fast. An in-memory LRU cache. `+`/`-` or Ctrl+wheel change the thumbnail size.
3. h/j/k/l move the selection; g/G jump to the first/last image.
4. Enter/o toggles the full view, fit to window, EXIF rotation applied. h/l in the full view go to the previous/next image.
5. m toggles the mark. Marked images get a coloured border and a check. The status bar shows "N marked / total".
6. State: dict {relative_path: bool} in memory, with a dirty flag.
7. Autosave every 30 s, only when dirty. Also saves on quit, on Ctrl+C/SIGTERM, and on window close.
8. On open, read `marked_files.txt` and restore marks. Entries for missing files are kept but reported as stale.
9. Batch: M (Shift+m) prompts for a destination folder, shows a dry-run summary, asks for confirmation, then moves the files.
10. No delete code anywhere in the app. Not even trash.

## Risks in your plan, and the fixes built in
- Saving the file by overwriting it can corrupt it on a crash. Fix: write to a temp file, fsync, then rename it over the old one.
- Up to 30 s of marks are lost on a crash. That is acceptable, since only marks are lost, not files. Lower it to 5 s if you want; the cost is tiny.
- Moving between disks is copy + delete, not atomic. Fix: copy, fsync, compare size (and optionally a hash), and only then remove the source. Same-disk moves use an atomic rename.
- Name collisions at the destination: never overwrite. Add a suffix `name (1).jpg` instead.
- Google Takeout `.json` sidecars (`IMG_1.jpg.json`) would be orphaned. Fix: move each sidecar together with its image (on by default).
- Paths with newlines or odd characters break a plain-text list. Fix: one relative path per line, UTF-8, with any line that contains a newline escaped.
- Exclude `marked_files.txt` itself, and the destination folder, from the scan.
- Move log: append every move to `moved_files.log` (from → to), so you can undo with a small script.
- If two instances open the same folder, the saves overwrite each other. Fix: a lock file; the second instance opens read-only.

## Out of scope for v1
- Multiple mark types (trash/keep), dedup, recursive tree view. These are easy to add later.

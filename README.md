# cull

Mark images with the keyboard, then move the marked ones to another folder.

    uv run cull /path/to/photos        # or: uv tool install . && cull /path/to/photos
    uv run cull -r /path/to/photos     # include subfolders
    uv run cull --sort date /path      # order by capture date
    uv run cull --undo /path           # move the last batch back

## Keys

| Key | Grid | Full view |
|---|---|---|
| h j k l / arrows | move | h/l: previous/next |
| g / G | first / last | first / last |
| Enter / o | open full view | back to grid (also Esc, q) |
| m | toggle mark, then go to the next image | same |
| v | start / stop a range at the current image | same |
| m (in a range) | mark the range, or unmark it if all of it is marked | same |
| Esc | cancel the range | cancel the range |
| Shift+click | range from the current image to the clicked one | |
| a | auto-advance after `m` on/off | same |
| s | sort by name / capture date | same |
| ' | jump to the furthest image reached | same |
| i | open full view with the EXIF overlay | EXIF overlay on/off (remembered) |
| M | move marked images… | move marked images… |
| + / - / Ctrl+wheel | thumbnail size | |
| ? / F1 | this help | same |
| Ctrl+Q | quit | quit |

## Options

- `-r`, `--recursive`: also scan subfolders (hidden ones and earlier move destinations are skipped).
- `--no-advance`: stay on the image after `m`. Auto-advance is on by default.
- `--sort name|date`: default: the order you used last in this folder, else name. Date is EXIF DateTimeOriginal (with its offset if present), else `photoTakenTime` from a Google Takeout JSON sidecar, else the file time. Dates are read in the background; the grid reorders when they are all read.
- `--bg white|light-gray|dark-gray`: grid background (default white; `grey` also works). The full view stays black.
- `--no-thumb-cache`: do not use `~/.cache/thumbnails`.
- `--autosave SECONDS`: how often marks are saved (default 30).

## Undo

    cull --undo [folder]               # last batch; asks first (-y to skip)
    cull --undo --list [folder]        # all batches
    cull --undo --batch ID [folder]
    cull --undo --all-legacy [folder]  # log lines written before batch ids

Each file goes back to the path it came from. Undo never overwrites: if that name is taken, the file gets ` (1)`. Files no longer at the destination are reported and skipped. An undo is logged as a batch `undo-…`, so it can itself be undone. Undo refuses to run while a cull window has the folder open.

## Files

In the photo folder:

- `marked_files.txt`: one relative path per line (UTF-8; `\`, newline and tab are escaped). Saved every 30 s when changed, before a move, and on quit, window close, Ctrl+C, SIGTERM and SIGHUP. Marks for missing files are kept and shown as "stale".
- `moved_files.log`: `time<TAB>batch<TAB>from<TAB>to` for every move (time with UTC offset). Older 3-column lines `time<TAB>from<TAB>to` are still read.
- `.cull_session.json`: where you left off: the current image, the furthest image reached (in the grid or the full view), the sort order, the view and the thumbnail size. cull opens there next time. If the current image is gone, it opens at the next one in the saved order. Saved with the marks; a read-only cull does not save it.
- `.cull.lock`: a second cull on the same folder opens read-only.

Elsewhere:

- `~/.cache/thumbnails/{normal,large,x-large,xx-large}/`: shared thumbnails as in the freedesktop.org spec (also used by file managers). Stale entries (file changed) are ignored; images that cannot be decoded are recorded under `fail/cull-1.0/`.
- `~/.config/cull/cull.conf`: last move destination (per folder and overall) and the overlay setting.

Formats: jpg, png, webp, gif, bmp, tiff (Qt), and heic/heif/avif (Pillow + pillow-heif). Videos and `.json` sidecars are ignored.

cull never deletes images. A move never overwrites (it adds ` (1)` instead). Moves run in the background: "Stop" ends after the current file, or mid-copy for a cross-disk move, in which case the partial copy is removed and the source is kept. Across disks it copies, fsyncs and checks the size before it removes the source.

## Development

    uv run pytest

Modules in `src/cull/`: `fsops` (scan, safe moves, log), `marks`, `session` (where you left off), `meta` (EXIF), `undo`, `thumbs` (decoding, caches, freedesktop), `grid`, `viewer`, `mover`, `window`, `cli`.

# cull

cull shows the images in a folder as a grid. Use the keyboard to mark images. Then move the marked images to a different folder.

cull does not delete images. A move does not overwrite a file. You can undo a move.

## Installation

Requirements:

- Python 3.11 or later
- [uv](https://docs.astral.sh/uv/)

1. Get the source code:

       git clone <repository-url>
       cd cull

2. Install the `cull` command:

       uv tool install .

To run cull without installation, use `uv run cull` in the source folder.

## Usage

1. Open a folder:

       cull /path/to/photos

2. Move to an image with `h j k l` or the arrow keys.
3. Push `m` to mark the image. cull then goes to the next image.
4. Push `M` to move the marked images.
5. Select the destination folder.
6. Read the summary. Then confirm the move.

If you do not give a folder, cull opens the current folder.

To see all keys, push `?` or `F1`.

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

| Option | Function |
|---|---|
| `-r`, `--recursive` | Also scan subfolders. cull skips hidden folders and earlier move destinations. |
| `--sort name\|date` | Sort by file name or capture date. Default: the last order for this folder, else name. |
| `--no-advance` | Stay on the image after `m`. |
| `--bg white\|light-gray\|dark-gray` | Grid background. Default: `white`. |
| `--no-thumb-cache` | Do not use `~/.cache/thumbnails`. |
| `--autosave SECONDS` | Interval to save marks. Default: `30`. |

The capture date comes from EXIF `DateTimeOriginal`. If EXIF has no date, cull uses `photoTakenTime` from a Google Takeout JSON file. If both are missing, cull uses the file time.

## Undo a move

    cull --undo [folder]               # undo the last batch (-y: do not ask)
    cull --undo --list [folder]        # show all batches
    cull --undo --batch ID [folder]    # undo one batch
    cull --undo --all-legacy [folder]  # undo log lines without a batch ID

Undo moves each file back to its initial path. If that name is in use, the file gets the suffix ` (1)`. If a file is not at the destination, undo skips it. Undo does not run while cull has the folder open.

## Formats

- jpg, png, webp, gif, bmp, tiff
- heic, heif, avif

cull ignores videos and `.json` files. A move does not move Google Takeout `.json` files.

## Files

cull writes these files in the photo folder:

| File | Content |
|---|---|
| `marked_files.txt` | The marked images. One relative path per line. |
| `moved_files.log` | One line per move: time, batch, source, destination. |
| `.cull_session.json` | The last position, sort order, view and thumbnail size. |
| `.cull.lock` | The lock. If a second cull opens the folder, it is read-only. |

cull also uses these files:

- `~/.cache/thumbnails/`: thumbnails, shared with file managers (freedesktop.org format).
- `~/.config/cull/cull.conf`: the last destination folder and the overlay setting.

## Development

    uv run pytest

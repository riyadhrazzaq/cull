"""cull: a keyboard-driven image marker.

Browse a folder of images as a thumbnail grid, mark images with `m`, and move
the marked ones to another folder with `M`. Marks are kept in
`marked_files.txt` inside the folder. The app never deletes images: a move only
removes the source after the file exists at the destination, and every move is
logged so `cull --undo` can put it back.

Modules: fsops (files, moves, log), marks, meta (EXIF), undo, thumbs (decoding
and caches), grid, viewer, mover, window, cli.
"""

from .cli import main

__all__ = ["main"]

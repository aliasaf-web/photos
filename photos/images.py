"""Worker-side decoding and atomic thumbnail caching."""

import os
import tempfile

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib

from photos.thumbs import cached_thumb

THUMB_SIZE = 240


def load_image(path, size):
    try:
        info = GdkPixbuf.Pixbuf.get_file_info(path)
        if not info:
            return None
        _, width, height = info
        size = min(size, max(width, height))
        image = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
        return image.apply_embedded_orientation()
    except GLib.Error:
        return None


def make_thumbnail(path):
    out = cached_thumb(path)
    if out is not None and out.exists():
        try:
            return GdkPixbuf.Pixbuf.new_from_file(str(out))
        except GLib.Error:
            pass  # Rebuild corrupt previews.
    image = load_image(path, THUMB_SIZE)
    if image is not None and out is not None:
        try:
            with tempfile.TemporaryDirectory(dir=out.parent) as folder:
                tmp = os.path.join(folder, "preview.jpg")
                image.savev(tmp, "jpeg", ["quality"], ["85"])
                if cached_thumb(path) == out:
                    os.replace(tmp, out)
        except (OSError, GLib.Error):
            pass  # A read-only or full cache must not prevent viewing.
    return image

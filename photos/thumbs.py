"""Thumbnail cache: where thumbnails live and how stale ones are removed.

No GUI dependency, so it can be tested anywhere. Making the JPEG itself
needs GdkPixbuf and lives in app.py.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def thumb_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    path = Path(base) / "photos" / "thumbs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def thumb_key(path: str | os.PathLike) -> str | None:
    """Cache key for a photo. Changes when the file changes; None if it can't be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return metadata_key(path, st.st_size, st.st_mtime)


def metadata_key(path, size, modified):
    # New namespace for orientation-corrected previews.
    return hashlib.sha1(f"v2|{path}|{size}|{modified}".encode()).hexdigest()


def cached_thumb(path: str | os.PathLike) -> Path | None:
    """Where the thumbnail for ``path`` is (or would be) cached; None if the file can't be read."""
    key = thumb_key(path)
    if key is None:
        return None
    try:
        return thumb_cache_dir() / f"{key}.jpg"
    except OSError:
        return None


def prune_thumbnails(keep_keys: set[str]) -> int:
    """Delete cached thumbnails whose key is not in ``keep_keys``. Returns how many were removed."""
    removed = 0
    for f in thumb_cache_dir().glob("*.jpg"):
        if f.stem not in keep_keys:
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
    return removed

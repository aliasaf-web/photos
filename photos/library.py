"""Photo library index stored in a local SQLite database.

This module has no GUI dependencies so it can be tested anywhere.
"""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff",
}

SCHEMA_VERSION = 2


def default_db_path() -> Path:
    """~/.local/share/photos/photos.db (XDG data home)."""
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "photos" / "photos.db"


def default_pictures_dir() -> Path:
    """~/Pictures, always included in the library."""
    return Path.home() / "Pictures"


def open_db(path: str | os.PathLike) -> sqlite3.Connection:
    """Open (creating if needed) the library database and prepare it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    """Bring the schema up to SCHEMA_VERSION using PRAGMA user_version."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= SCHEMA_VERSION:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        if version < 1:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS photos (
                    id          INTEGER PRIMARY KEY,
                    path        TEXT    NOT NULL UNIQUE,
                    name        TEXT    NOT NULL,
                    size_bytes  INTEGER NOT NULL,
                    modified_at REAL    NOT NULL,
                    added_at    REAL    NOT NULL
                ) STRICT
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS photos_modified "
                "ON photos(modified_at DESC, name)"
            )
        if version < 2:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS folders (
                    path TEXT PRIMARY KEY
                ) STRICT
                """
            )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def sync_library(conn: sqlite3.Connection, root: str | os.PathLike) -> dict:
    """Scan ``root`` recursively and make the index match the folder.

    New image files are added, changed ones (size or modified time) are
    updated, and index rows for files that no longer exist under ``root``
    are removed. Returns counts of what changed.
    """
    root_path = Path(root).expanduser()
    counts = {"added": 0, "updated": 0, "removed": 0, "total": 0}
    if not root_path.is_dir():
        # Folder missing: leave the index alone rather than wiping it.
        counts["total"] = count_photos(conn)
        return counts

    root_str = str(root_path.resolve())
    prefix = root_str.rstrip(os.sep) + os.sep
    seen: set[str] = set()
    now = time.time()

    for dirpath, dirnames, filenames in os.walk(root_str):
        # Skip hidden folders such as .thumbnails or .git.
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for filename in filenames:
            if Path(filename).suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            full = os.path.join(dirpath, filename)
            try:
                st = os.stat(full)
            except OSError:
                continue  # vanished or unreadable; treat as absent
            seen.add(full)
            row = conn.execute(
                "SELECT size_bytes, modified_at FROM photos WHERE path = ?",
                (full,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO photos (path, name, size_bytes, modified_at, added_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (full, filename, st.st_size, st.st_mtime, now),
                )
                counts["added"] += 1
            elif row["size_bytes"] != st.st_size or row["modified_at"] != st.st_mtime:
                conn.execute(
                    "UPDATE photos SET name = ?, size_bytes = ?, modified_at = ? "
                    "WHERE path = ?",
                    (filename, st.st_size, st.st_mtime, full),
                )
                counts["updated"] += 1

    # Remove rows under this root whose files are gone.
    existing = [r["path"] for r in conn.execute("SELECT path FROM photos")]
    for path in existing:
        if path.startswith(prefix) and path not in seen:
            conn.execute("DELETE FROM photos WHERE path = ?", (path,))
            counts["removed"] += 1

    conn.commit()
    counts["total"] = count_photos(conn)
    return counts


def count_photos(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]


def list_photos(conn: sqlite3.Connection) -> list[str]:
    """Paths of all indexed photos, newest first."""
    rows = conn.execute(
        "SELECT path FROM photos ORDER BY modified_at DESC, name COLLATE NOCASE"
    )
    return [r["path"] for r in rows]


def list_folders(conn: sqlite3.Connection) -> list[str]:
    """Extra folders the user added (Pictures is not listed here)."""
    return [r["path"] for r in conn.execute("SELECT path FROM folders ORDER BY path COLLATE NOCASE")]


def scan_roots(conn: sqlite3.Connection) -> list[str]:
    """Every folder the library should scan: Pictures plus the user's extras."""
    roots = [str(default_pictures_dir())]
    roots += [p for p in list_folders(conn) if p not in roots]
    return roots


def _normalise(path: str | os.PathLike) -> str:
    return str(Path(path).expanduser().resolve())


def _is_inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def add_folder(conn: sqlite3.Connection, path: str | os.PathLike) -> bool:
    """Add an extra folder. Returns False if it is already covered by Pictures or the list."""
    folder = _normalise(path)
    if _is_inside(folder, _normalise(default_pictures_dir())):
        return False
    if folder in list_folders(conn):
        return False
    conn.execute("INSERT INTO folders (path) VALUES (?)", (folder,))
    conn.commit()
    return True


def remove_folder(conn: sqlite3.Connection, path: str | os.PathLike) -> None:
    """Remove an extra folder and drop its photos from the index (files are untouched)."""
    folder = _normalise(path)
    conn.execute("DELETE FROM folders WHERE path = ?", (folder,))
    conn.execute(
        "DELETE FROM photos WHERE substr(path, 1, ?) = ?",
        (len(folder.rstrip(os.sep) + os.sep), folder.rstrip(os.sep) + os.sep),
    )
    conn.commit()


def images_in_folder(folder: str | os.PathLike) -> list[str]:
    """Image files directly in ``folder``, sorted by name (case-insensitive)."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    names = [
        f.name for f in folder.iterdir()
        if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS and not f.name.startswith(".")
    ]
    return [str(folder / n) for n in sorted(names, key=str.lower)]


def forget_photo(conn: sqlite3.Connection, path: str | os.PathLike) -> None:
    """Remove one photo from the index (the file itself is handled elsewhere)."""
    conn.execute("DELETE FROM photos WHERE path = ?", (str(path),))
    conn.commit()

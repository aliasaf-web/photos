"""Photo library index stored in a local SQLite database.

This module has no GUI dependencies so it can be tested anywhere.
"""

from __future__ import annotations

import os
import sqlite3
import time
import stat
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


def _image_name(name):
    return (not name.startswith(".") and Path(name).suffix.lower() in IMAGE_EXTENSIONS
            and os.fsencode(name).decode("utf-8", "replace") == name)


def _collect(root, errors):
    """Do all potentially slow filesystem work outside a write transaction."""
    found = {}
    for directory, dirs, files in os.walk(root, onerror=errors.append):
        dirs[:] = [d for d in dirs if not d.startswith(".") and
                   os.fsencode(d).decode("utf-8", "replace") == d]
        for name in files:
            if not _image_name(name):
                continue
            path = os.path.join(directory, name)
            try:
                info = os.stat(path)
            except FileNotFoundError:
                continue
            except OSError as exc:
                errors.append(exc)
                continue
            if stat.S_ISREG(info.st_mode):
                found[path] = (info.st_size, info.st_mtime)
    return found


def _sync(conn, roots, version):
    found, errors, offline = {}, [], []
    for root in roots:
        if not os.path.isdir(root):
            offline.append(root)
            continue
        found.update(_collect(root, errors))
    previous = {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT path, size_bytes, modified_at FROM photos")}
    changed = [p for p in found if previous.get(p) != found[p]]
    added = sum(p not in previous for p in changed)
    # Preserve the last good index for unavailable or partially readable folders.
    removed = [p for p in previous.keys() - found.keys()
               if not errors and any(_is_inside(p, r) for r in roots)
               and not any(_is_inside(p, r) for r in offline)]
    now = time.time()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        # Folder edits and Trash use another connection. Never publish a stale walk.
        if conn.execute("PRAGMA data_version").fetchone()[0] != version:
            return None
        conn.executemany(
            "INSERT INTO photos(path,name,size_bytes,modified_at,added_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET size_bytes=excluded.size_bytes, "
            "modified_at=excluded.modified_at",
            ((p, os.path.basename(p), *found[p], now) for p in changed))
        conn.executemany("DELETE FROM photos WHERE path=?", ((p,) for p in removed))
    counts = dict(added=added, updated=len(changed)-added, removed=len(removed),
                  total=count_photos(conn))
    return counts, found, offline, errors


def sync_library(conn: sqlite3.Connection, root: str | os.PathLike) -> dict:
    """Synchronize one folder, leaving unrelated index entries alone."""
    while True:
        version = conn.execute("PRAGMA data_version").fetchone()[0]
        result = _sync(conn, [_normalise(root)], version)
        if result is not None:
            return result[0]


def sync_configured(conn):
    """Return only currently available photos and retry if the library changed."""
    while True:
        version = conn.execute("PRAGMA data_version").fetchone()[0]
        roots = list(dict.fromkeys(_normalise(r) for r in scan_roots(conn)))
        result = _sync(conn, roots, version)
        if result is not None:
            _, found, offline, errors = result
            return [p for p in list_photos(conn) if p in found], found, offline, errors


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
    with conn:
        if not conn.execute("DELETE FROM folders WHERE path = ?", (folder,)).rowcount:
            return
        keep = [_normalise(r) for r in scan_roots(conn)]
        remove = [(p,) for p in list_photos(conn) if _is_inside(p, folder)
                  and not any(_is_inside(p, r) for r in keep)]
        conn.executemany("DELETE FROM photos WHERE path = ?", remove)


def images_in_folder(folder: str | os.PathLike) -> list[str]:
    """Image files directly in ``folder``, sorted by name (case-insensitive)."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    names = [
        f.name for f in folder.iterdir()
        if _image_name(f.name) and f.is_file()
    ]
    return [str(folder / n) for n in sorted(names, key=str.lower)]


def forget_photo(conn: sqlite3.Connection, path: str | os.PathLike) -> None:
    """Remove one photo from the index (the file itself is handled elsewhere)."""
    conn.execute("DELETE FROM photos WHERE path = ?", (str(path),))
    conn.commit()

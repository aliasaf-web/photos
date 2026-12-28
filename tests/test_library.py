import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from photos import library


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.pictures = base / "Pictures"
        (self.pictures / "trip" / "day1").mkdir(parents=True)
        (self.pictures / ".hidden").mkdir()
        self.db_path = base / "data" / "photos.db"
        # The scanner only looks at names and file stats, so empty files are enough.
        for rel in ["a.jpg", "trip/B.PNG", "trip/day1/c.jpeg"]:
            (self.pictures / rel).write_bytes(b"x")
        (self.pictures / "notes.txt").write_text("not a photo")
        (self.pictures / ".hidden" / "secret.jpg").write_bytes(b"x")
        self.conn = library.open_db(self.db_path)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_creates_database_with_wal_and_version(self):
        mode = self.conn.execute("PRAGMA journal_mode").fetchone()[0]
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(mode.lower(), "wal")
        self.assertEqual(version, library.SCHEMA_VERSION)
        self.assertTrue(self.db_path.exists())

    def test_first_sync_indexes_images_only(self):
        counts = library.sync_library(self.conn, self.pictures)
        self.assertEqual(counts["added"], 3)
        self.assertEqual(counts["total"], 3)
        names = {Path(p).name for p in library.list_photos(self.conn)}
        self.assertEqual(names, {"a.jpg", "B.PNG", "c.jpeg"})

    def test_second_sync_is_a_no_op(self):
        library.sync_library(self.conn, self.pictures)
        counts = library.sync_library(self.conn, self.pictures)
        self.assertEqual(counts, {"added": 0, "updated": 0, "removed": 0, "total": 3})

    def test_detects_changed_file(self):
        library.sync_library(self.conn, self.pictures)
        target = self.pictures / "a.jpg"
        target.write_bytes(b"longer content now")
        later = time.time() + 5
        os.utime(target, (later, later))
        counts = library.sync_library(self.conn, self.pictures)
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(counts["total"], 3)

    def test_removes_deleted_files(self):
        library.sync_library(self.conn, self.pictures)
        (self.pictures / "trip" / "B.PNG").unlink()
        counts = library.sync_library(self.conn, self.pictures)
        self.assertEqual(counts["removed"], 1)
        self.assertEqual(counts["total"], 2)

    def test_missing_folder_keeps_existing_index(self):
        library.sync_library(self.conn, self.pictures)
        counts = library.sync_library(self.conn, self.pictures / "gone")
        self.assertEqual(counts["removed"], 0)
        self.assertEqual(counts["total"], 3)

    def test_database_survives_reopen_and_is_plain_sqlite(self):
        library.sync_library(self.conn, self.pictures)
        self.conn.close()
        with sqlite3.connect(self.db_path) as raw:
            n = raw.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
        self.assertEqual(n, 3)
        self.conn = library.open_db(self.db_path)
        self.assertEqual(library.count_photos(self.conn), 3)

    def test_migrate_is_idempotent(self):
        library.migrate(self.conn)
        library.migrate(self.conn)
        self.assertEqual(
            self.conn.execute("PRAGMA user_version").fetchone()[0],
            library.SCHEMA_VERSION,
        )


class FolderListTests(unittest.TestCase):
    def test_lists_images_sorted_and_skips_others(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ["b.PNG", "a.jpg", "notes.txt", ".hidden.jpg"]:
                Path(d, name).write_bytes(b"x")
            names = [Path(p).name for p in library.images_in_folder(d)]
            self.assertEqual(names, ["a.jpg", "b.PNG"])

    def test_missing_folder_is_empty(self):
        self.assertEqual(library.images_in_folder("/nonexistent/xyz"), [])


if __name__ == "__main__":
    unittest.main()

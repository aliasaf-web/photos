import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from photos import thumbs


class ThumbCacheTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patch = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self._tmp.name})
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._tmp.cleanup()

    def test_key_changes_when_file_changes(self):
        f = Path(self._tmp.name) / "a.jpg"
        f.write_bytes(b"x")
        k1 = thumbs.thumb_key(f)
        f.write_bytes(b"longer")
        self.assertNotEqual(k1, thumbs.thumb_key(f))

    def test_missing_file_has_no_key(self):
        self.assertIsNone(thumbs.thumb_key(Path(self._tmp.name) / "nope.jpg"))
        self.assertIsNone(thumbs.cached_thumb(Path(self._tmp.name) / "nope.jpg"))

    def test_prune_keeps_current_and_removes_stale(self):
        cache = thumbs.thumb_cache_dir()
        (cache / "keep.jpg").write_bytes(b"x")
        (cache / "stale.jpg").write_bytes(b"x")
        (cache / "notes.txt").write_text("not a thumbnail")
        removed = thumbs.prune_thumbnails({"keep"})
        self.assertEqual(removed, 1)
        self.assertTrue((cache / "keep.jpg").exists())
        self.assertFalse((cache / "stale.jpg").exists())
        self.assertTrue((cache / "notes.txt").exists())


if __name__ == "__main__":
    unittest.main()

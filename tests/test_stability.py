import os
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import patch

from photos import library, thumbs
from photos.jobs import ImageJobs


class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, HOME=tmp.name, XDG_CACHE_HOME=tmp.name + '/cache')
        env.start()
        self.addCleanup(env.stop)
        self.photo = self.home / 'Pictures' / 'a.png'
        self.photo.parent.mkdir()
        self.photo.touch()
        self.extra = self.home / 'Other'
        self.extra.mkdir()
        self.second = self.extra / 'b.png'
        self.second.touch()
        self.db = library.open_db(self.home / 'db')
        self.ui = library.open_db(self.home / 'db')
        self.addCleanup(self.db.close)
        self.addCleanup(self.ui.close)
        self.ui.execute('PRAGMA busy_timeout=50')

    def scan(self):
        return set(library.sync_configured(self.db)[0])

    def test_overlap(self):
        for root in (self.home, self.extra):
            library.add_folder(self.ui, root)
        self.assertEqual(self.scan(), {str(self.photo), str(self.second)})
        library.remove_folder(self.ui, self.home)
        self.assertEqual(library.count_photos(self.db), 2)

    def test_edit_during_walk(self):
        library.add_folder(self.ui, self.extra)
        original = library._collect

        def collect(root, errors):
            result = original(root, errors)
            if root == str(self.extra):
                self.assertFalse(self.db.in_transaction)
                library.remove_folder(self.ui, self.extra)
            return result

        with patch.object(library, '_collect', collect):
            self.assertEqual(self.scan(), {str(self.photo)})
        self.assertEqual(library.list_photos(self.db), [str(self.photo)])

    def test_bad_names(self):
        for name in ('.hidden.jpg', os.fsdecode(b'bad\xff.png')):
            (self.photo.parent / name).touch()
        self.assertEqual(self.scan(), {str(self.photo)})
        self.assertEqual(library.images_in_folder(self.photo.parent), [str(self.photo)])

    def test_offline(self):
        self.scan()
        self.photo.parent.rename(self.home / 'offline')
        self.assertEqual(self.scan(), set())
        self.assertEqual(library.count_photos(self.db), 1)

    def test_no_cache(self):
        (self.home / 'cache').touch()
        self.assertIsNone(thumbs.cached_thumb(self.photo))

    def test_repair_bad_preview(self):
        try:
            from photos.images import GdkPixbuf, make_thumbnail
        except ImportError:
            self.skipTest("GdkPixbuf unavailable")
        image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 640, 320)
        image.fill(0xff0000ff)
        image.savev(str(self.photo), 'png', [], [])
        out = thumbs.cached_thumb(self.photo)
        out.write_bytes(b'bad')
        self.assertEqual(make_thumbnail(str(self.photo)).get_width(), 240)
        self.assertEqual(GdkPixbuf.Pixbuf.new_from_file(str(out)).get_height(), 120)


class JobTests(unittest.TestCase):
    def setUp(self):
        self.queue = Queue()
        self.jobs = ImageJobs(lambda p: p.upper(), lambda *args: self.queue.put(args))
        self.addCleanup(self.jobs.close)
        self.results = {}

    def finish(self):
        callback, *args = self.queue.get(timeout=3)
        callback(*args)

    def test_rebind(self):
        self.jobs.request('a', 1, self.results.__setitem__)
        self.jobs.request('a', 2, self.results.__setitem__)
        self.jobs.request('b', 1, self.results.__setitem__)
        self.finish()
        self.finish()
        self.assertEqual(self.results, {1: 'B', 2: 'A'})

    def test_failure_and_retry(self):
        self.jobs.load = lambda p: 1 / 0
        self.jobs.request('a', 1, self.results.__setitem__)
        with self.assertLogs(level='ERROR'):
            self.finish()
        self.assertFalse(self.jobs.pending)
        self.jobs.load = str.upper
        self.jobs.request('a', 1, self.results.__setitem__)
        self.finish()
        self.assertEqual(self.results[1], 'A')

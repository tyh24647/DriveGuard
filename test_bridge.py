import contextlib
import hashlib
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from bridge import Bridge, SIZE

class Tests(unittest.TestCase):
    def setUp(self):
        self.file = tempfile.TemporaryFile()
        self.addCleanup(self.file.close)
        self.file.truncate(SIZE)
        self.file.write(b"DriveGuard")
        self.file.flush()
        digest = hashlib.sha256()
        self.file.seek(0)
        for chunk in iter(lambda:self.file.read(65536),b""):
            digest.update(chunk)
        self.b = Bridge(digest.digest(),grace=4)
        self.addCleanup(self.b.stop)
        self.assertTrue(self.b.attach(self.open,0))

    @contextlib.contextmanager
    def open(self):
        yield self.file.fileno()

    def test_boundaries(self):
        self.assertEqual(self.b.get(2,5),b"iveGu")
        self.assertEqual(self.b.get(SIZE-1,1),b"\0")
        for pair in [(-1,1),(1,0),(SIZE,1)]:
            with self.assertRaises(ValueError):
                self.b.get(*pair)

    def test_expired(self):
        self.b.grace=.05
        self.b.detach(1)
        with self.assertRaises(TimeoutError):
            self.b.get(0,1)
        self.assertFalse(self.b.attach(self.open,1))

    def test_waiters(self):
        self.b.detach(1)
        with ThreadPoolExecutor(16) as pool:
            work=[pool.submit(self.b.get,0,10) for _ in range(16)]
            with self.b.lock:
                self.assertTrue(self.b.lock.wait_for(lambda:self.b.waiters==16,2))
            with self.assertRaises(OSError):
                self.b.get(0,1)
            self.assertFalse(self.b.attach(self.open,0))
            self.assertTrue(self.b.attach(self.open,1))
            self.assertFalse(self.b.detach(1))
            self.assertEqual([f.result() for f in work],[b"DriveGuard"]*16)

    def test_short_read_and_shutdown(self):
        self.file.truncate(1)
        with ThreadPoolExecutor(1) as pool:
            f=pool.submit(self.b.get,0,10)
            with self.b.lock:
                self.assertTrue(self.b.lock.wait_for(lambda:self.b.waiters==1,2))
            self.b.stop()
            with self.assertRaises(OSError):
                f.result()
            self.assertFalse(self.b.attach(self.open,1))

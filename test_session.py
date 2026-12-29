import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from session import (BASE, LOG, SHADOW, SEAL, Archive, copy_new, write_new, lease,
                     exclusive, sha, manifest)
import journal as j
import json

class Copies(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r=self.root=Path(tmp.name)
        for k in (BASE,LOG):
            (r/k).write_bytes(os.urandom(2048))
        (r/"seed.json").write_text(json.dumps({k:sha(r/k) for k in (BASE,LOG)}))
        a=Archive(r)
        a.fork()
        write_new(a.shadow,os.urandom(1024))
        a.seal()
        self.first=a.current
        self.original={k:sha(a.current/k) for k in (LOG,SHADOW,SEAL)}

    def tearDown(self):
        if not self._testMethodName.startswith("test_changed"):
            self.assertEqual(self.original,{k:sha(self.first/k) for k in self.original})

    def test_fresh_copy(self):
        b=Archive(self.root)
        b.fork()
        for k in (LOG,SHADOW):
            self.assertNotEqual((b.current/k).stat().st_ino,(self.first/k).stat().st_ino)
            (b.current/k).write_bytes(b"edited")
        b.seal()
        self.assertEqual(Archive(self.root).index,3)

    def test_dirty_generation(self):
        a=Archive(self.root)
        a.fork()
        with self.assertRaisesRegex(j.Refused,"unsealed"):
            Archive(self.root)
        self.assertTrue(a.shadow.exists())

    def test_changed_shadow(self):
        p=self.first/SHADOW
        p.chmod(0o600)
        p.write_bytes(b"unexpected edit")
        with self.assertRaises(j.Refused):
            Archive(self.root)
        self.assertEqual(p.read_bytes(),b"unexpected edit")

    def test_missing_generation(self):
        (self.root/"generation-00000003").mkdir(mode=0o700)
        with self.assertRaises(j.Refused):
            Archive(self.root)

    def test_no_clobber(self):
        other=self.root/"other"
        other.write_bytes(b"unrelated")
        with self.assertRaises(FileExistsError):
            copy_new(self.first/LOG,other,self.original[LOG])
        self.assertEqual(other.read_bytes(),b"unrelated")

    def test_fail_after_partial_copy(self):
        a=Archive(self.root)
        with patch("session.sync",side_effect=OSError("full")),self.assertRaises(OSError):
            a.fork()
        with self.assertRaises(j.Refused):
            Archive(self.root)

    def test_replaced_path(self):
        p=self.root/BASE
        source=lease(p)
        p.rename(self.root/"old")
        p.write_bytes((self.root/"old").read_bytes())
        with self.assertRaises(OSError),source():
            self.fail("reused path")

    def test_links(self):
        p=self.root/"link"
        p.symlink_to(self.first/SHADOW)
        with self.assertRaises(j.Refused):
            lease(p)
        p.unlink()
        os.link(self.root/BASE,p)
        with self.assertRaises(j.Refused):
            Archive(self.root)

    def test_lock(self):
        with exclusive(self.root):
            with self.assertRaises(BlockingIOError),exclusive(self.root):
                self.fail("simultaneous writer")

    def test_duplicate_receipt_changed_target(self):
        j.create(self.root)
        db=self.root/"extra.db"
        j.initialize(db,self.root)
        args=(db,self.root,1,1,b"a"*j.BLOCK)
        j.stage(*args)
        j.recover(db,self.root)
        with (self.root/j.NAME).open("r+b") as f:
            f.seek(j.BLOCK)
            f.write(b"b")
        with self.assertRaisesRegex(j.Refused,"receipt"):
            j.stage(*args)

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import journal as j

B=j.BLOCK
PAYLOAD=b"A"*B+b"B"*B+b"C"*B

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.file=self.root/j.NAME
        self.db=self.root/"log.sqlite"
        self.orig=j.create(self.root)
        j.initialize(self.db,self.root)
        self.expected=self.orig[:B]+PAYLOAD+self.orig[4*B:]

    def queue(self):
        self.assertEqual(j.stage(self.db,self.root,1,1,PAYLOAD),"pending")

    def finish(self):
        return j.recover(self.db,self.root)

    def modify(self,offset,content):
        with self.file.open("r+b") as f:
            f.seek(offset)
            f.write(content)

    def test_torn_later_block_prevents_any_repair(self):
        self.queue()
        self.modify(3*B,b"C"*512)
        before=self.file.read_bytes()
        with self.assertRaisesRegex(j.Refused,"ambiguous"):
            self.finish()
        self.assertEqual(before,self.file.read_bytes())

    def test_outside_changes_and_wrong_identity(self):
        self.queue()
        for where in (B-1,8*B):
            self.modify(where,bytes([self.orig[where]^1]))
            before=self.file.read_bytes()
            with self.assertRaises(j.Refused):
                self.finish()
            self.assertEqual(before,self.file.read_bytes())
            self.modify(where,self.orig[where:where+1])
        self.assertEqual(self.finish(),(1,3))

    def test_duplicate_order_and_repeated_sector(self):
        self.queue()
        self.queue()
        with self.assertRaises(j.Refused):
            j.stage(self.db,self.root,2,1,PAYLOAD)
        with self.assertRaises(j.Refused):
            j.stage(self.db,self.root,1,1,PAYLOAD[::-1])
        self.assertEqual(self.finish(),(1,3))
        self.assertEqual(j.stage(self.db,self.root,1,1,PAYLOAD),"committed")
        j.stage(self.db,self.root,2,1,b"D"*B)
        self.assertEqual(self.finish(),(2,1))
        with self.assertRaises(j.Refused):
            self.queue()
        self.assertEqual(self.file.read_bytes()[B:2*B],b"D"*B)

    def test_corrupt_journal(self):
        self.queue()
        db=sqlite3.connect(self.db)
        db.execute("UPDATE state SET checksum='damaged'")
        db.commit()
        db.close()
        with self.assertRaises(j.Refused):
            self.finish()
        self.assertEqual(self.file.read_bytes(),self.orig)

    def test_failed_flush_requires_new_sync(self):
        self.queue()
        with patch("journal.sync",side_effect=OSError("flush")):
            with self.assertRaises(OSError):
                self.finish()
        self.queue()
        with patch("journal.sync",wraps=j.sync) as flush:
            self.assertEqual(self.finish(),(1,0))
            flush.assert_called_once()

    def test_all_eight_combinations(self):
        self.queue()
        for mask in range(8):
            for n in range(3):
                off=(1+n)*B
                data=self.expected if mask & (1<<n) else self.orig
                self.modify(off,data[off:off+B])
            def stop(phase):
                if phase=="synced":
                    raise InterruptedError
            with patch("journal.os.pwrite",wraps=os.pwrite) as writes:
                with self.assertRaises(InterruptedError):
                    j.recover(self.db,self.root,stop)
                self.assertEqual(writes.call_count,3-mask.bit_count())
            self.assertEqual(self.file.read_bytes(),self.expected)
        self.assertEqual(self.finish(),(1,0))

    def test_missing_provider_and_busy_journal(self):
        self.queue()
        with self.assertRaises(FileNotFoundError):
            j.recover(self.db,self.root/"absent")
        with j.transaction(self.db):
            with self.assertRaises(sqlite3.OperationalError):
                self.finish()
        self.assertEqual(self.finish(),(1,3))

    def test_bounds(self):
        for pos,data in ((0,PAYLOAD),(1,b"x"),(63,PAYLOAD),(1,b"x"*(9*B))):
            with self.assertRaises(j.Refused):
                j.stage(self.db,self.root,1,pos,data)
        self.assertEqual(self.finish(),(0,0))

    def crash(self,phase,missing):
        self.queue()
        result=subprocess.run([sys.executable,"-B","-c", """
import journal,os,sys
def checkpoint(event):
    if event==sys.argv[3]:
        os._exit(73)
journal.recover(sys.argv[1],sys.argv[2],checkpoint)
""",self.db,self.root,phase],cwd=Path(__file__).resolve().parent)
        self.assertEqual(result.returncode,73)
        self.assertEqual(self.finish(),(1,missing))
        self.assertEqual(self.file.read_bytes(),self.expected)
        self.assertEqual(self.finish(),(1,0))
    def test_exit_before_data(self): self.crash("validated",3)
    def test_exit_after_first_block(self): self.crash("written",2)
    def test_exit_after_flush(self): self.crash("synced",0)
    def test_exit_during_database_transaction(self): self.crash("before_commit",0)
    def test_exit_after_commit_before_ack(self): self.crash("committed",0)

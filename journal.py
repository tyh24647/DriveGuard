"""Single-writer, one-batch redo journal for private disposable fixtures only."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

BLOCK = 4096
SIZE = BLOCK * 64
MAGIC = b"DriveGuard-04\x00"
NAME = "dg04-fixture.bin"

class Refused(Exception):
    pass

def require(condition, reason):
    if not condition:
        raise Refused(reason)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def sync(fd):
    os.fsync(fd)
    fcntl.fcntl(fd, fcntl.F_FULLFSYNC)

def snapshot(fd):
    data = os.pread(fd, SIZE, 0)
    require(len(data)==SIZE and os.fstat(fd).st_size==SIZE and data.startswith(MAGIC),
            "invalid fixture")
    return data

@contextlib.contextmanager
def target(folder):
    fd = os.open(Path(folder)/NAME, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1, "not a private regular file")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)

def create(folder):
    data = MAGIC + os.urandom(SIZE-len(MAGIC))
    with (Path(folder)/NAME).open("xb") as f:
        f.write(data)
        f.flush()
        sync(f.fileno())
    return data

def save(db, state):
    raw = json.dumps(state,sort_keys=True,separators=(",",":")).encode()
    db.execute("INSERT OR REPLACE INTO state VALUES(1,?,?)",(raw,digest(raw)))

def load(db):
    rows = db.execute("SELECT data, checksum FROM state WHERE id=1").fetchall()
    require(len(rows)==1 and digest(rows[0][0])==rows[0][1],"invalid journal")
    return json.loads(rows[0][0])

@contextlib.contextmanager
def transaction(path, init=False):
    path = Path(path).absolute()
    if init:
        path.touch(mode=0o600,exist_ok=False)
    require(stat.S_ISREG(path.lstat().st_mode),"invalid journal path")
    with contextlib.closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,
                                             timeout=0,isolation_level=None)) as db:
        require(db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]=="delete","journal mode")
        db.execute("PRAGMA synchronous=EXTRA")
        db.execute("PRAGMA fullfsync=ON")
        require(db.execute("PRAGMA synchronous").fetchone()==(3,) and
                db.execute("PRAGMA fullfsync").fetchone()==(1,),"journal sync unavailable")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        finally:
            if db.in_transaction:
                db.rollback()

def initialize(path, folder):
    with target(folder) as fd:
        data = snapshot(fd)
        with transaction(path,True) as db:
            db.execute("CREATE TABLE state(id INTEGER PRIMARY KEY, data BLOB, checksum TEXT)")
            save(db,dict(identity=digest(data[:BLOCK]), baseline=digest(data),
                         done=0,receipt=None,pending=None))

def stage(path, folder, seq, first, payload):
    """Durably queue intent. This return never means the write is complete."""
    require(type(seq) is int and seq>0 and type(first) is int and first>=1 and
            0<len(payload)<=8*BLOCK and not len(payload)%BLOCK and
            first*BLOCK+len(payload)<=SIZE,"invalid batch")
    key = [seq,first,digest(payload)]
    with transaction(path) as db:
        s = load(db)
        if seq==s["done"]:
            require(s["receipt"]==key,"conflicting receipt")
            require(s["pending"] is None,"later operation pending")
            with target(folder) as fd:
                require(digest(snapshot(fd))==s["baseline"],"receipt does not match media")
            return "committed"
        require(seq==s["done"]+1,"out of order")
        if s["pending"]:
            require(s["pending"]["key"]==key,"another batch pending")
            return "pending"
        with target(folder) as fd:
            data = snapshot(fd)
        require(digest(data)==s["baseline"],"baseline mismatch")
        start=first*BLOCK
        s["pending"]=dict(key=key,old=data[start:start+len(payload)].hex(),new=payload.hex())
        save(db,s)
    return "pending"

def recover(path, folder, checkpoint=lambda phase:None):
    """Verify the entire candidate before any repair. Acknowledge only after commit."""
    with target(folder) as fd, transaction(path) as db:
        s = load(db)
        data = snapshot(fd)
        require(digest(data[:BLOCK])==s["identity"],"incorrect media")
        p = s["pending"]
        if not p:
            require(digest(data)==s["baseline"],"committed content changed")
            return s["done"],0
        seq,first,checksum = p["key"]
        old,new = bytes.fromhex(p["old"]),bytes.fromhex(p["new"])
        start=first*BLOCK
        end=start+len(new)
        require(seq==s["done"]+1 and digest(new)==checksum and len(new)==len(old)
                and start>=BLOCK and end<=SIZE and 0<len(new)<=8*BLOCK and
                not len(new)%BLOCK,"invalid intent")
        require(digest(data[:start]+old+data[end:])==s["baseline"],"outside write changed")
        todo=[]
        for i in range(0,len(new),BLOCK):
            actual=data[start+i:start+i+BLOCK]
            if actual==new[i:i+BLOCK]:
                continue
            require(actual==old[i:i+BLOCK],"ambiguous block")
            todo.append(i)
        checkpoint("validated")
        for i in todo:
            require(os.pwrite(fd,new[i:i+BLOCK],start+i)==BLOCK,"short write")
            checkpoint("written")
        sync(fd)
        checkpoint("synced")
        expected=data[:start]+new+data[end:]
        require(snapshot(fd)==expected,"readback failed")
        s.update(done=seq,receipt=p["key"],baseline=digest(expected),pending=None)
        save(db,s)
        checkpoint("before_commit")
    checkpoint("committed")
    return seq,len(todo)

"""Copy-on-write APFS test sessions. No caller-supplied device or image paths."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time
import uuid

from bridge import Bridge
from journal import require, create, initialize, recover, sync
from lab import disk, registry, serving

CAPACITY = 128*1024*1024
COLD = "sample.bin"
BASE = "seed.img"
LOG = "batch.sqlite"
SHADOW = "changes.shadow"
SEAL = "sealed.json"


def private(folder):
    s = folder.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and
            not s.st_mode & 0o077, "expected a private folder")


def regular(path):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and
            s.st_uid == os.getuid(), "refused linked or foreign file")
    return s


def sha(path):
    regular(path)
    h = hashlib.sha256()
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(1024*1024), b""):
            h.update(buf)
    return h.hexdigest()


def write_new(path, data):
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        sync(f.fileno())


def copy_new(src, dest, expected):
    require(sha(src)==expected, "source changed")
    with src.open("rb") as inp, dest.open("xb") as out:
        shutil.copyfileobj(inp,out,1024*1024)
        out.flush()
        sync(out.fileno())
    require(sha(dest)==expected,"copy mismatch")


def lease(path):
    """Reject a reused path or a changed file before serving any more data."""
    identity = regular(path)
    def stamp(s):
        return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns
    @contextlib.contextmanager
    def opened():
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            if stamp(os.fstat(fd)) != stamp(identity):
                raise OSError("provider changed")
            yield fd
            if stamp(os.fstat(fd)) != stamp(identity):
                raise OSError("provider changed during read")
        finally:
            os.close(fd)
    return opened


def blank(path, label, capacity=CAPACITY):
    require(not os.path.lexists(path),"image already exists")
    subprocess.run(["/usr/sbin/diskutil","image","create","blank","--size",str(capacity),
                    "--format","RAW","--fs","APFS","--volumeName",label,str(path)],
                   check=True,stdout=subprocess.DEVNULL)


class Volume:
    """Only eject a new disk image whose original mount and registry ID still match."""
    def __init__(self, source, mount, shadow=None):
        require(not os.path.lexists(mount), "mount path occupied")
        before = set(registry().values())
        args=["image","attach","--plist","--nobrowse","--mountPoint",str(mount),str(source)]
        if shadow is not None:
            args.extend(["--shadow",str(shadow)])
        entities=disk(*args)["system-entities"]
        self.mount=mount
        info=disk("info","-plist",str(mount))
        self.node=info["DeviceIdentifier"]
        self.ident=registry()[self.node]
        self.device=mount.stat().st_dev
        require(self.node in {os.path.basename(e["dev-entry"]) for e in entities}
                and self.ident not in before, "unexpected device")
        self.check()

    def check(self):
        info=disk("info","-plist",str(self.mount))
        require(info["BusProtocol"]=="Disk Image" and info["Writable"]
                and info["MountPoint"]==str(self.mount) and info["FilesystemType"]=="apfs"
                and info["DeviceIdentifier"]==self.node and registry().get(self.node)==self.ident
                and self.mount.stat().st_dev==self.device,"volume identity changed")

    def eject(self):
        self.check()
        subprocess.run(["/usr/sbin/diskutil","eject",str(self.mount)],
                       check=True,stdout=subprocess.DEVNULL)
        require(self.ident not in registry().values(),"volume still attached")


def make_seed(root):
    seed=root/BASE
    blank(seed,"DriveGuard Lab")
    volume=Volume(seed,root/"preparing")
    try:
        create(volume.mount)
        initialize(root/LOG,volume.mount)
        write_new(volume.mount/COLD,os.urandom(24*1024*1024))
    finally:
        volume.eject()
    require(regular(seed).st_size==CAPACITY,"wrong capacity")
    write_new(root/"seed.json",json.dumps({k:sha(root/k) for k in (BASE,LOG)}).encode())
    for f in (BASE,LOG,"seed.json"):
        (root/f).chmod(0o400)


def manifest(folder, name, keys):
    regular(folder/name)
    data=json.loads((folder/name).read_bytes())
    require(set(data)==set(keys) and all(sha(folder/k)==data[k] for k in keys),
            "checkpoint verification failed")
    return data


class Archive:
    """A restore always forks to a new directory. Never resume a dirty shadow in place."""
    def __init__(self,root):
        self.root=root
        private(root)
        self.base=manifest(root,"seed.json",(BASE,LOG))
        self.history=sorted(root.glob("generation-*"))
        self.index=len(self.history)+1
        for i,entry in enumerate(self.history,1):
            require(entry.name=="generation-%08d"%i,"generation gap")
            private(entry)
            require((entry/SEAL).is_file(),"unsealed session retained, manual review needed")
        self.parent=self.history[-1] if self.history else None
        if self.parent:
            self.previous=manifest(self.parent,SEAL,(LOG,SHADOW))

    def fork(self):
        self.current=self.root/("generation-%08d"%self.index)
        self.current.mkdir(mode=0o700)
        self.log=self.current/LOG
        self.shadow=self.current/SHADOW
        if self.parent:
            for name in (LOG,SHADOW):
                copy_new(self.parent/name,self.current/name,self.previous[name])
        else:
            copy_new(self.root/LOG,self.log,self.base[LOG])

    def seal(self):
        require(not os.path.ismount(self.current/"volume"),"still mounted")
        require(not list(self.current.glob(LOG+"-*")),"unfinished SQLite transaction")
        require(manifest(self.root,"seed.json",(BASE,LOG))==self.base,"base changed")
        if self.parent:
            require(manifest(self.parent,SEAL,(LOG,SHADOW))==self.previous,"prior generation changed")
        data={}
        for name in (LOG,SHADOW):
            f=self.current/name
            regular(f)
            with f.open("r+b") as out:
                sync(out.fileno())
            data[name]=sha(f)
            f.chmod(0o400)
        write_new(self.current/SEAL,json.dumps(data).encode())
        (self.current/SEAL).chmod(0o400)


@contextlib.contextmanager
def exclusive(root):
    private(root)
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def session(root, provider=None, retry=None):
    with exclusive(root):
        if not any(root.iterdir()):
            make_seed(root)
        archive=Archive(root)
        bridge=Bridge(bytes.fromhex(archive.base[BASE]),size=CAPACITY)
        require(bridge.attach(lease(provider or root/BASE),0),"wrong base")
        archive.fork()
        with serving(bridge) as url:
            volume=Volume(url,archive.current/"volume",archive.shadow)
            try:
                receipt=recover(archive.log,volume.mount)
                yield archive,volume,bridge,receipt
            finally:
                while True:
                    try:
                        volume.eject()
                        break
                    except subprocess.CalledProcessError:
                        if retry is None:
                            raise
                        retry()
        archive.seal()

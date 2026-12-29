"""Use only generated APFS images, never accept user media or write device nodes."""
import contextlib
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
from journal import BLOCK, NAME, create, initialize, require, stage, recover

def disk(*args):
    return subprocess.check_output(["/usr/sbin/diskutil",*map(str,args)])

@contextlib.contextmanager
def mounted(image):
    mount = image.parent/"mounted"
    require(not mount.exists(),"existing mount point")
    disk("image","attach","--nobrowse","--mountPoint",mount,image)
    try:
        info=plistlib.loads(disk("info","-plist",mount))
        require(info["BusProtocol"]=="Disk Image" and info["Writable"] and
                info["MountPoint"]==str(mount) and info["FilesystemType"]=="apfs","wrong volume")
        yield mount
    finally:
        disk("eject",mount)

class Interrupted(Exception):
    pass

def interrupt_after_one(phase):
    if phase=="written":
        raise Interrupted

def run(tmp):
    image=tmp/"provider.img"
    log=tmp/"pending.sqlite"
    disk("image","create","blank","--size","128m","--format","RAW","--fs","APFS",
         "--volumeName","DG04Lab",image)
    payload=b"A"*BLOCK+b"B"*BLOCK+b"C"*BLOCK
    with mounted(image) as folder:
        original=create(folder)
        initialize(log,folder)
        require(stage(log,folder,1,3,payload)=="pending","intent")
        try:
            recover(log,folder,interrupt_after_one)
        except Interrupted:
            pass
        else:
            raise RuntimeError("fault missed")
        require((folder/NAME).read_bytes()==original[:3*BLOCK]+payload[:BLOCK]+original[4*BLOCK:],
                "wrong interruption state")
    print("PASS  APFS image ejected after interruption with 1 of 3 blocks applied")
    require(not (tmp/"mounted"/NAME).exists() and log.exists(),"journal unavailable")
    with mounted(image) as folder:
        require(recover(log,folder)==(1,2),"expected two remaining writes")
        print("PASS  APFS image reattached, 2 missing blocks written and verified")
    with mounted(image) as folder:
        require((folder/NAME).read_bytes()==original[:3*BLOCK]+payload+original[6*BLOCK:],
                "independent image comparison")
        require(recover(log,folder)==(1,0),"duplicate replay")
        print("PASS  second reattachment, all 262144 bytes matched, zero duplicate writes")
    print("PASS  disposable APFS image ejected")

if __name__=="__main__":
    require(len(sys.argv)==1,"no arguments")
    with tempfile.TemporaryDirectory(prefix="DriveGuard04-") as t:
        run(Path(t).resolve())

"""End-to-end test. Only attach generated images, never accept device arguments."""
import contextlib
import hashlib
import os
import pathlib
import plistlib
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from bridge import Bridge, Server, SIZE, BLOCK, read_at

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def plist(*cmd):
    return plistlib.loads(subprocess.check_output(cmd))

def registry():
    return {n["BSD Name"]: n["IORegistryEntryID"] for n in
            plist("/usr/sbin/ioreg","-r","-c","IOMedia","-l","-a","-d","1")
            if "BSD Name" in n}

def disk(*args):
    return plist("/usr/sbin/diskutil",*args)

def verify(name):
    info = disk("info","-plist",name)
    check(info["BusProtocol"]=="Disk Image" and info["Writable"] is False
          and info["ParentWholeDisk"]==name and info["DeviceIdentifier"]==name
          and info["TotalSize"]==SIZE, "unexpected image properties")

@contextlib.contextmanager
def image(source):
    before = registry()
    entities = disk("image","attach","--readOnly","--noMount","--plist",str(source))["system-entities"]
    name = os.path.basename(entities[0]["dev-entry"])
    check(re.fullmatch(r"disk[0-9]+",name), "expected whole disk")
    ident = registry()[name]
    check(ident not in before.values(), "refusing preexisting device")
    try:
        verify(name)
        @contextlib.contextmanager
        def lease():
            fd = os.open("/dev/r"+name,os.O_RDONLY)
            try:
                if registry().get(name)!=ident:
                    raise OSError("provider registry ID changed")
                yield fd
            finally:
                os.close(fd)
        if isinstance(source,pathlib.Path):
            yield lease,name,ident
            return
        fd = os.open("/dev/r"+name,os.O_RDONLY)
        try:
            check(registry().get(name)==ident,"device changed")
            yield fd, name, ident
        finally:
            os.close(fd)
    finally:
        if registry().get(name)==ident:
            info = disk("info","-plist",name)
            check(info["BusProtocol"]=="Disk Image" and not info["Writable"],"cleanup refused")
            subprocess.run(["/usr/sbin/diskutil","eject",name],check=True,stdout=subprocess.DEVNULL)
        check(ident not in registry().values(),"image still attached")

@contextlib.contextmanager
def serving(bridge):
    with Server(bridge) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield server.url
        finally:
            bridge.stop()
            server.shutdown()
            thread.join()

def run(folder):
    original = folder/"original.img"
    wrong = folder/"other.img"
    digest = hashlib.sha256()
    with original.open("xb") as out, wrong.open("xb") as other:
        for i in range(SIZE//(1024*1024)):
            chunk=os.urandom(1024*1024)
            digest.update(chunk)
            out.write(chunk)
            other.write(chunk if i else bytes([chunk[0]^1])+chunk[1:])
    bridge=Bridge(digest.digest())
    with serving(bridge) as url, contextlib.ExitStack() as back:
        def connect(path):
            f,_,ident = back.enter_context(image(path))
            check(bridge.attach(f,bridge.epoch),"original failed validation")
            return ident
        old=connect(original)
        print("Provider IOMedia",old)
        with image(url) as (front,name,logical):
            print("Logical IOMedia",logical,"attached read-only")
            with original.open("rb") as expected:
                def read(pos):
                    return read_at(front,pos,BLOCK)
                check(read(2*1024**2)==os.pread(expected.fileno(),BLOCK,2*1024**2),"baseline")
                # No bridge notification. The next real range request discovers loss.
                back.close()
                check(registry().get(name)==logical and old not in registry().values(),"lost front")
                print("PASS  original provider ejected, logical IOMedia still present")
                pos=19*1024**2
                with ThreadPoolExecutor(1) as pool:
                    start=time.monotonic()
                    pending=pool.submit(read,pos)
                    try:
                        with bridge.lock:
                            check(bridge.lock.wait_for(lambda:bridge.waiters>0,4),"no live range request")
                        check(bridge.losses and bridge.losses[-1][0]==1,"loss not detected")
                        print("PASS  detected unannounced loss:",bridge.losses[-1][1])
                        with image(wrong) as (f,_,_):
                            check(not bridge.attach(f,1),"wrong device accepted")
                        check(not pending.done() and registry().get(name)==logical,"read completed too early")
                        print("PASS  real read pending, one-byte mismatch rejected")
                        new=connect(original)
                        check(new!=old,"provider did not change")
                        data=pending.result(timeout=10)
                        check(data==os.pread(expected.fileno(),BLOCK,pos),"recovered bytes differ")
                        check(any(e==2 and off<=pos and off+n>=pos+BLOCK for e,off,n in bridge.log),"cached response")
                        check(registry().get(name)==logical,"front changed")
                        print("PASS  new provider",new,"same logical device",logical,
                              "same fd, 4096 bytes verified after %.3f s"%(time.monotonic()-start))
                    finally:
                        if not pending.done():
                            bridge.stop()
                check(read(27*1024**2)==os.pread(expected.fileno(),BLOCK,27*1024**2),"later read")
                print("PASS  subsequent read, requests served",len(bridge.log))
                # Second outage with another image already occupying a disk slot.
                back.close()
                pos2=11*1024**2
                with ThreadPoolExecutor(1) as pool:
                    with image(wrong) as (bad,_,_):
                        pending=pool.submit(read,pos2)
                        with bridge.lock:
                            check(bridge.lock.wait_for(lambda:bridge.waiters>0,5),"second request missing")
                        check(bridge.losses[-1][0]==2 and not pending.done(),"old provider reused")
                        check(not bridge.attach(bad,2),"wrong replacement accepted")
                        print("PASS  replacement present before read:",bridge.losses[-1][1])
                    third=connect(original)
                    check(third not in (new,old) and registry().get(name)==logical,"identity error")
                    check(pending.result(timeout=10)==os.pread(expected.fileno(),BLOCK,pos2),"second data mismatch")
                    check(any(e==3 and off<=pos2 and off+n>=pos2+BLOCK for e,off,n in bridge.log),"second cache hit")
                    print("PASS  second recovery: provider",third,"logical IOMedia",logical,"4096 bytes matched")
                bridge.stop()
    print("PASS  test IOMedia objects ejected, loopback server stopped")

if __name__=="__main__":
    check(len(sys.argv)==1,"no arguments allowed")
    with tempfile.TemporaryDirectory(prefix="DriveGuard-") as tmp:
        run(pathlib.Path(tmp))

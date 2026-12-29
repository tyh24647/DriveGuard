"""Live test of a removable provider and persistent writable APFS front."""
import hashlib
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from session import (BASE,COLD,CAPACITY,SHADOW,LOG,SEAL,Volume,blank,
                     lease,make_seed,session,sha,copy_new,write_new)
from journal import stage,recover,require,NAME,BLOCK
from write_lab import interrupt_after_one,Interrupted
from lab import registry

def interrupt(a,v):
    try:
        recover(a.log,v.mount,interrupt_after_one)
    except Interrupted:
        return
    raise RuntimeError("write was not interrupted")

def run(path):
    root=path/"store"
    root.mkdir(mode=0o700)
    make_seed(root)
    basehash=sha(root/BASE)
    carrier=path/"carrier.img"
    blank(carrier,"DG05Backing",CAPACITY*2)
    m=path/"source"
    back=Volume(carrier,m)
    orig_id=back.ident
    provider=m/BASE
    try:
        copy_new(root/BASE,provider,basehash)
        wrong=path/"wrong.img"
        copy_new(root/BASE,wrong,basehash)
        with wrong.open("r+b") as f:
            old=f.read(1)
            f.seek(0)
            f.write(bytes([old[0]^1]))
        with session(root,provider) as (a,v,b,receipt):
            print("Writable logical IOMedia",v.ident,"provider",back.ident,"ready")
            before=(v.mount/NAME).read_bytes()
            payload=os.urandom(3*BLOCK)
            expected=before[:BLOCK]+payload+before[4*BLOCK:]
            require(stage(a.log,v.mount,1,1,payload)=="pending","stage")
            interrupt(a,v)
            require((v.mount/NAME).read_bytes()==expected[:2*BLOCK]+before[2*BLOCK:],"fault")
            print("PASS  first block applied to writable shadow, two pending")
            sample=v.mount/COLD
            offset=17*1024*1024
            with sample.open("rb",buffering=0) as file, ThreadPoolExecutor(1) as pool:
                back.eject()
                back=None
                try:
                    require(orig_id not in registry().values() and registry()[v.node]==v.ident,"front lost")
                    read=pool.submit(os.pread,file.fileno(),BLOCK,offset)
                    with b.lock:
                        require(b.lock.wait_for(lambda:b.waiters>0,6),"no range request")
                    require(not read.done() and not b.attach(lease(wrong),1),"wrong media")
                    print("PASS  old provider ejected, client read pending, wrong provider refused")
                finally:
                    back=Volume(carrier,m)
                    require(back.ident!=orig_id and b.attach(lease(provider),1),"restore")
                result=read.result(timeout=10)
                require(len(result)==BLOCK and any(x[0]==2 for x in b.log),"no replacement read")
                require(registry()[v.node]==v.ident,"different logical device")
                print("PASS  same open handle and logical device, replacement provider",back.ident)
            require(recover(a.log,v.mount)==(1,2),"wrong replay")
            require((v.mount/NAME).read_bytes()==expected,"bad readback")
            write_new(v.mount/"keep.txt",b"First session")
            print("PASS  exactly two missing blocks written, full file verified")
            payload2=os.urandom(2*BLOCK)
            require(stage(a.log,v.mount,2,6,payload2)=="pending","stage2")
            interrupt(a,v)
            expected=expected[:6*BLOCK]+payload2+expected[8*BLOCK:]
        prior=a.current
        prior_hash={n:sha(prior/n) for n in (LOG,SHADOW,SEAL)}
        require(sha(provider)==basehash,"provider changed")
    finally:
        if back is not None:
            back.eject()
    with session(root) as (a,v,_,receipt):
        require(receipt==(2,1),"missing session recovery")
        require((v.mount/NAME).read_bytes()==expected,"restored data")
        require((v.mount/"keep.txt").read_bytes()==b"First session","other file changed")
        with (v.mount/COLD).open("rb") as source:
            require(result==os.pread(source.fileno(),BLOCK,offset),"cold read mismatch")
        require(recover(a.log,v.mount)==(2,0),"duplicate write")
        print("PASS  new session applied one missing block, same cold bytes, sibling file intact, no replay")
    require(all(sha(prior/n)==h for n,h in prior_hash.items()),"prior changed")
    require(sha(root/BASE)==basehash,"seed changed")
    print("PASS  SHA-256 unchanged for base, prior shadow, journal and seal. All lab volumes ejected.")

if __name__=="__main__":
    require(len(sys.argv)==1,"no input media allowed")
    os.umask(0o077)
    directory=Path(tempfile.mkdtemp(prefix="dg05-")).resolve()
    # Never recursively delete a tree that might contain a live mount.
    run(directory)
    for f in directory.rglob("*"):
        require(not f.is_symlink() and not os.path.ismount(f),"unexpected path, retained")
    import shutil
    shutil.rmtree(directory)

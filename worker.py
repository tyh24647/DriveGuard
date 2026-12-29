"""Line protocol for the menu bar. Only private, generated sessions are supported."""
import os
from pathlib import Path
import sys
import time
from journal import BLOCK,stage,recover,require
from session import session
from write_lab import Interrupted,interrupt_after_one

def emit(message):
    try:
        print(message,flush=True)
    except BrokenPipeError:
        pass

def busy():
    emit("BUSY")
    if not sys.stdin.readline():
        time.sleep(3)

def run():
    os.umask(0o077)
    require(len(sys.argv)==1,"no arguments")
    root=Path.home()/"Library"/"Application Support"/"DriveGuard-Lab-05"
    root.mkdir(mode=0o700,exist_ok=True)
    with session(root,retry=busy) as (archive,volume,bridge,receipt):
        seq=receipt[0]
        emit("READY "+str(archive.index)+" "+str(receipt[1]))
        for command in sys.stdin:
            if command.strip()=="OFF":
                break
            if command.strip()=="CHECK":
                volume.check()
                seq+=1
                require(stage(archive.log,volume.mount,seq,2,os.urandom(BLOCK*3))=="pending","stage")
                try:
                    recover(archive.log,volume.mount,interrupt_after_one)
                except Interrupted:
                    pass
                require(recover(archive.log,volume.mount)==(seq,2),"restore")
                require(recover(archive.log,volume.mount)==(seq,0),"replay")
                emit("VERIFIED")
    emit("SAVED")

if __name__=="__main__":
    run()

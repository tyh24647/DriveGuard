"""DriveGuard 0.3. Read-only byte-range bridge for generated test images."""
import hashlib
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIZE = 32 * 1024 * 1024
BLOCK = 4096

def read_at(fd, offset, length):
    # Raw macOS devices require aligned reads. Support arbitrary HTTP ranges.
    start = offset // BLOCK * BLOCK
    end = (offset + length + BLOCK - 1) // BLOCK * BLOCK
    data = os.pread(fd, end - start, start)
    if len(data) != end - start:
        raise OSError("short provider read")
    return data[offset-start:offset-start+length]

def fingerprint(fd, size=SIZE):
    digest = hashlib.sha256()
    for p in range(0, size, 1024*1024):
        digest.update(read_at(fd, p, min(size-p,1024*1024)))
    return digest.digest()

class Bridge:
    """Opens the approved provider for one range at a time. No bytes retained across requests."""
    def __init__(self, expected, grace=30, size=SIZE):
        self.size = size
        self.expected = expected
        self.grace = grace
        self.lock = threading.Condition()
        self.provider = None
        self.epoch = 0
        self.deadline = None
        self.closed = False
        self.waiters = 0
        self.log = []
        self.losses = []

    def attach(self, provider, outage):
        with self.lock:
            if self.closed or self.provider is not None or self.epoch != outage:
                return False
            with provider() as fd:
                if fingerprint(fd,self.size) != self.expected:
                    return False
            if self.deadline is not None and time.monotonic() >= self.deadline:
                return False
            self.provider = provider
            self.epoch += 1
            self.deadline = None
            self.lock.notify_all()
            return True

    def detach(self, epoch):
        with self.lock:
            if self.provider is None or self.epoch != epoch:
                return False
            self.provider = None
            self.deadline = time.monotonic() + self.grace
            self.lock.notify_all()
            return True

    def stop(self):
        with self.lock:
            self.closed = True
            self.provider = None
            self.lock.notify_all()

    def get(self, offset, length):
        if offset < 0 or length <= 0 or offset+length > self.size:
            raise ValueError("invalid range")
        with self.lock:
            while not self.closed:
                if self.provider is not None:
                    try:
                        with self.provider() as fd:
                            data = read_at(fd, offset, length)
                    except OSError as error:
                        self.losses.append((self.epoch, str(error)))
                        self.detach(self.epoch)
                        continue
                    self.log.append((self.epoch, offset, length))
                    return data
                if self.deadline is None or self.waiters >= 16:
                    raise OSError("not available")
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("provider grace expired")
                self.waiters += 1
                self.lock.notify_all()
                try:
                    self.lock.wait(remaining)
                finally:
                    self.waiters -= 1
            raise OSError("closed")

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *args):
        pass
    def do_HEAD(self):
        self.respond(False)
    def do_GET(self):
        self.respond(True)
    def respond(self, body):
        if self.path != self.server.route:
            return self.send_error(404)
        spec = self.headers.get("Range")
        size = self.server.bridge.size
        start, end = 0, size-1
        if spec:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", spec)
            if not m or not any(m.groups()):
                return self.send_error(416)
            a,b = m.groups()
            if a:
                start = int(a)
                if b:
                    end = min(end, int(b))
            else:
                start = max(0, size-int(b))
            if start > end:
                return self.send_error(416)
        try:
            data = self.server.bridge.get(start,end-start+1) if body else None
        except OSError:
            return self.send_error(503)
        self.send_response(206 if spec else 200)
        self.send_header("Accept-Ranges","bytes")
        self.send_header("Content-Type","application/octet-stream")
        self.send_header("Content-Length",str(end-start+1))
        self.send_header("ETag",'"'+self.server.bridge.expected.hex()+'"')
        self.send_header("Last-Modified","Tue, 01 Jan 2019 00:00:00 GMT")
        if spec:
            self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
        self.end_headers()
        if body:
            self.wfile.write(data)

class Server(ThreadingHTTPServer):
    def __init__(self, bridge):
        self.bridge = bridge
        self.route = "/" + secrets.token_hex(24) + ".img"
        super().__init__(("127.0.0.1",0), Handler)
        self.url = "http://127.0.0.1:%d%s" % (self.server_port,self.route)

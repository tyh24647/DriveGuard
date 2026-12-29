#pragma once
#include <array>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <algorithm>
#include <unistd.h>
#include <sys/stat.h>
#include <cstdlib>
#include <string>
#include <cerrno>

namespace dg {
using Block = std::array<unsigned char, 4096>;
constexpr size_t blocks = 16, capacity = 32;
inline void check(bool ok, const char *message) {
    if (!ok) throw std::runtime_error(message);
}

// Only new, unlinked regular files. The fixture retains a handle across outages.
class Image {
    int fd;
public:
    Image() {
        const char *tmp = std::getenv("TMPDIR");
        std::string path = std::string(tmp && *tmp ? tmp : "/tmp") + "/dg.XXXXXX";
        fd = mkstemp(path.data());
        check(fd >= 0, "create scratch image");
        if (unlink(path.c_str()) || ftruncate(fd, blocks * sizeof(Block))) {
            close(fd);
            throw std::runtime_error("prepare scratch image");
        }
    }
    Image(const Image&) = delete;
    Image& operator=(const Image&) = delete;
    ~Image() { close(fd); }
    int openSession() const { return dup(fd); }
    Block inspect(size_t index) const {
        Block b{};
        check(index < blocks && pread(fd,b.data(),b.size(),index*b.size()) == ssize_t(b.size()),"inspect");
        return b;
    }
    void corrupt() { check(pwrite(fd,"!",1,0)==1,"fault injection"); }
};

enum class Status { online, waiting, expired, uncertain };
enum class Kind { read, write, flush };
enum class Fault { none, before, partial, lostCompletion };
struct Request { Kind kind; size_t index=0; Block data{}; };
struct Id { dev_t device; ino_t inode; bool operator==(const Id&) const = default; };

// Single-threaded event loop. One completion per successful step.
// A terminal state cancels every outstanding request, never acknowledges it.
class Guard {
    int fd = -1;
    Id id{};
    std::array<Block,blocks> shadow{};
    std::array<Request,capacity> queue{};
    size_t head=0, count=0;
    Status state=Status::online;
    uint64_t since=0;
    void disconnect() { if(fd>=0) close(fd); fd=-1; }
    void fail(Status s) { disconnect(); state=s; count=0; }
    static std::optional<Id> identify(int f) {
        struct stat s{};
        if (fstat(f,&s) || !S_ISREG(s.st_mode) || s.st_size!=off_t(blocks*sizeof(Block))) return {};
        return Id{s.st_dev,s.st_ino};
    }
    static bool readBlock(int f,size_t i,Block& b) {
        return pread(f,b.data(),b.size(),i*b.size())==ssize_t(b.size());
    }
public:
    explicit Guard(const Image& image) {
        fd=image.openSession();
        auto key=identify(fd);
        if(!key) { disconnect(); throw std::runtime_error("image identity"); }
        id=*key;
        for(size_t i=0;i<blocks;i++) if(!readBlock(fd,i,shadow[i])) {
            disconnect(); throw std::runtime_error("initial snapshot");
        }
    }
    Guard(const Guard&)=delete;
    Guard& operator=(const Guard&)=delete;
    ~Guard() { disconnect(); }
    Status status() const { return state; }
    size_t pending() const { return count; }
    bool submit(const Request& r) {
        if(state!=Status::online || count==capacity || r.index>=blocks) return false;
        queue[(head+count)%capacity]=r;
        ++count;
        return true;
    }
    void detach(uint64_t now) {
        if(state!=Status::online) return;
        disconnect(); since=now; state=Status::waiting;
    }
    // Monotonic simulated time in milliseconds. Allow a full 60 s outage.
    void tick(uint64_t now) {
        if(state==Status::waiting && now>=since && now-since>60000) fail(Status::expired);
    }
    bool attach(const Image& image,uint64_t now) {
        tick(now);
        if(state!=Status::waiting || now<since) return false;
        int candidate=image.openSession();
        if(candidate<0) return false;
        if(identify(candidate)!=id) { close(candidate); return false; }
        for(size_t i=0;i<blocks;i++) {
            Block b{};
            if(!readBlock(candidate,i,b) || b!=shadow[i]) {
                close(candidate); fail(Status::uncertain); return false;
            }
        }
        fd=candidate; state=Status::online; return true;
    }
    std::optional<Request> step(uint64_t now,Fault fault=Fault::none) {
        tick(now);
        if(state!=Status::online || !count) return {};
        if(fault==Fault::before) { detach(now); return {}; }
        Request r=queue[head];
        bool ok=false;
        switch(r.kind) {
        case Kind::read:
            ok=readBlock(fd,r.index,r.data) && r.data==shadow[r.index];
            break;
        case Kind::write: {
            size_t n=fault==Fault::partial ? r.data.size()/2 : r.data.size();
            ok=pwrite(fd,r.data.data(),n,r.index*r.data.size())==ssize_t(r.data.size());
            break;
        }
        case Kind::flush:
            ok=fsync(fd)==0;
            break;
        }
        if(!ok || fault!=Fault::none) { fail(Status::uncertain); return {}; }
        if(r.kind==Kind::write) shadow[r.index]=r.data;
        head=(head+1)%capacity; --count;
        return r;
    }
};
}

#pragma once
// Freestanding model. The caller serializes all events and owns the buffers.
// Every submission needs a unique buffer until its callback has drained.
namespace dg {
enum class Op { read, write, flush, unmap };
enum class Phase { online, waiting, unsafe, expired };
enum class Result { stale, drained, delivered, failed };
using Number = unsigned long long;
struct Ticket { Number session, sequence; };

class Lifecycle {
    struct Slot { Number seq=0; Op op=Op::read; bool retiring=false; };
    static constexpr unsigned limit=16;
    Slot slots[limit]{};
    Number session=1, next=1, since=0;
    Phase phase=Phase::online;
    bool barrier=false;

    void retire(Phase p) {
        phase=p;
        for(auto& s:slots) if(s.seq) s.retiring=true;
    }
public:
    Phase status() const { return phase; }
    Number connection() const { return session; }
    unsigned outstanding() const {
        unsigned n=0;
        for(const auto& s:slots) if(s.seq) ++n;
        return n;
    }
    // Multiple reads may overlap. Mutations are exclusive.
    Ticket issue(Op op) {
        if(phase!=Phase::online || barrier || !next ||
           (op!=Op::read && outstanding())) return {};
        for(auto& s:slots) if(!s.seq) {
            s={next++,op,false};
            barrier=op!=Op::read;
            return {session,s.seq};
        }
        return {};
    }
    void removed(Number source,Number now) {
        if(source!=session || phase!=Phase::online) return;
        since=now;
        retire(barrier ? Phase::unsafe : Phase::waiting);
    }
    Result complete(Ticket t,bool ok) {
        if(!t.sequence || t.session!=session) return Result::stale;
        for(auto& s:slots) if(s.seq==t.sequence) {
            bool retired=s.retiring;
            s={};
            if(retired) return Result::drained;
            if(!ok) { retire(Phase::unsafe); return Result::failed; }
            barrier=false;
            return Result::delivered;
        }
        return Result::stale;
    }
    void tick(Number now) {
        if(phase==Phase::waiting && now>=since && now-since>60000)
            retire(Phase::expired);
    }
    // A validation result belongs to one specific outage.
    bool validated(Number source,Number now,bool sameDevice,bool consistent) {
        tick(now);
        if(phase!=Phase::waiting || source!=session || now<since || !sameDevice) return false;
        if(!consistent || session==~Number(0)) { retire(Phase::unsafe); return false; }
        if(outstanding()) return false;
        ++session;
        phase=Phase::online;
        return true;
    }
};
}

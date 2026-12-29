#include "Lifecycle.hpp"
#include "guard.hpp"
#include <iostream>
using namespace dg;
int main() try {
    // Model all orderings of two read callbacks, removal and a reconnect attempt.
    std::array<int,4> events{0,1,2,3};
    unsigned cases=0;
    do {
        Lifecycle l;
        auto a=l.issue(Op::read), b=l.issue(Op::read);
        bool lost=false;
        unsigned returned=0;
        for(int ev:events) {
            if(ev<2) {
                auto t=ev==0?a:b;
                check(l.complete(t,true)==(lost?Result::drained:Result::delivered),"wrong callback");
                check(l.complete(t,true)==Result::stale,"duplicate callback");
                ++returned;
            } else if(ev==2) { lost=true; l.removed(1,100); }
            else check(l.validated(1,100,true,true)==(lost && returned==2),"premature reconnect");
        }
        if(l.status()==Phase::waiting) check(l.validated(1,101,true,true),"drained");
        auto current=l.issue(Op::read);
        l.removed(1,102);
        check(current.session==2 && l.status()==Phase::online &&
              l.complete(a,false)==Result::stale && l.complete(current,true)==Result::delivered,"stale connection");
        l.removed(2,103);
        check(!l.validated(1,104,true,true) && l.validated(2,104,true,true),"stale validation");
        ++cases;
    } while(std::next_permutation(events.begin(),events.end()));
    std::cout<<"PASS  "<<cases<<" event permutations, stale removals, duplicate callbacks and stale validations\n";
    for(auto op:{Op::write,Op::flush,Op::unmap}) {
        Lifecycle l;
        auto t=l.issue(op);
        check(t.sequence && !l.issue(Op::read).sequence,"barrier");
        l.removed(1,0);
        check(l.complete(t,true)==Result::drained && l.status()==Phase::unsafe &&
              !l.validated(1,5,true,true) && !l.issue(op).sequence,"mutation replay");
        Lifecycle good;
        check(good.complete(good.issue(op),true)==Result::delivered,"completed mutation");
        good.removed(1,0);
        check(good.validated(1,60000,true,true),"clean recovery");
    }
    std::cout<<"PASS  write, flush and unmap before/after loss, exclusive barriers\n";
    {
        Lifecycle l;
        for(int i=0;i<16;i++) check(l.issue(Op::read).sequence,"read slot");
        check(!l.issue(Op::read).sequence && !l.issue(Op::write).sequence,"capacity");
        l.removed(1,0); l.removed(1,59999);
        check(!l.validated(1,60001,true,true) && l.status()==Phase::expired,"missing callback timeout");
        Lifecycle changed;
        changed.removed(1,0);
        check(!changed.validated(1,1,false,true) && changed.status()==Phase::waiting,"other image");
        check(!changed.validated(1,2,true,false) && changed.status()==Phase::unsafe,"changed");
        Lifecycle err;
        auto one=err.issue(Op::read),two=err.issue(Op::read);
        check(err.complete(two,false)==Result::failed && err.complete(one,true)==Result::drained &&
              err.status()==Phase::unsafe,"read error before removal");
    }
    std::cout<<"PASS  bounded requests, missing callback, identity, consistency, I/O error before notification\n";
    // Combine the file engine with lifecycle gating. Retry logical reads only
    // after old simulated callbacks drain and the file engine verifies identity.
    Image original,wrong;
    Guard g(original); Lifecycle l;
    for(unsigned i=0;i<1000;i++) {
        Number now=i*100, old=l.connection();
        Request w{Kind::write,i%blocks}; w.data.fill(static_cast<unsigned char>(i));
        auto write=l.issue(Op::write);
        check(g.submit(w) && g.step(now).has_value() && l.complete(write,true)==Result::delivered,"seed");
        check(g.submit({Kind::read,w.index}),"queue read");
        auto read=l.issue(Op::read);
        g.detach(now); l.removed(old,now);
        check(!g.attach(wrong,now+1) && !g.step(now+2) && !l.validated(old,now+2,true,true),"premature");
        check(l.complete(read,false)==Result::drained && g.attach(original,now+3) &&
              l.validated(old,now+3,true,true),"attach");
        auto retry=l.issue(Op::read);
        auto data=g.step(now+4).value();
        check(data.data==w.data && l.complete(read,true)==Result::stale &&
              l.complete(retry,true)==Result::delivered,"retry");
    }
    std::cout<<"PASS  1000 combined file and callback recovery cycles\n";
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }

#include "guard.hpp"
#include <iostream>
#include <random>
#include <string_view>
using namespace dg;
Request writeTo(size_t i,unsigned char value) {
    Request r{Kind::write,i}; r.data.fill(value); return r;
}
void demo() {
    Image original,other;
    Guard g(original);
    check(g.submit(writeTo(1,42)) && g.submit({Kind::flush}) && g.submit({Kind::read,1}),"submit");
    std::cout<<"DriveGuard | file simulation | virtual clock\n"
             <<"0 s   Queued write, flush, read. Backing session disconnected.\n";
    g.detach(0);
    check(!g.step(1000) && g.pending()==3,"paused");
    check(!g.attach(other,5000) && other.inspect(1)==Block{},"wrong disk");
    std::cout<<"5 s   Different image rejected. Still waiting for original.\n";
    check(g.attach(original,10000),"restore");
    check(g.step(10000).value().kind==Kind::write && g.step(10000).value().kind==Kind::flush,"order");
    auto r=g.step(10000).value();
    check(r.kind==Kind::read && r.data==writeTo(1,42).data && original.inspect(1)==r.data && !g.pending(),"readback");
    std::cout<<"10 s  Original verified. Write and flush completed. All 4096 bytes matched.\n";
}
void tests() {
    for(auto delay:{0,1000,10000,60000}) {
        Image a,b; Guard g(a);
        check(g.submit(writeTo(0,11)) && g.step(0).has_value(),"seed");
        check(g.submit({Kind::read,0}) && g.submit(writeTo(0,22)) && g.submit({Kind::read,0}),"fifo");
        check(!g.step(10,Fault::before) && !g.submit(writeTo(1,1)),"backpressure");
        check(!g.attach(b,10) && !g.step(10) && g.pending()==3,"hold");
        check(g.attach(a,10+delay),"resume");
        check(g.step(10+delay).value().data==writeTo(0,11).data,"prior value");
        check(g.step(10+delay).value().kind==Kind::write,"write");
        check(g.step(10+delay).value().data==writeTo(0,22).data,"new value");
    }
    std::cout<<"PASS  0/1/10/60 s simulated outages, wrong image, ordering and backpressure\n";
    {
        Image a; Guard g(a);
        check(!g.submit(writeTo(blocks,1)),"bounds");
        for(size_t i=0;i<capacity;i++) check(g.submit(writeTo(0,1)),"queue");
        check(!g.submit(writeTo(1,2)),"overflow");
        g.detach(0); g.detach(59000);
        check(!g.attach(a,60001) && g.status()==Status::expired && !g.pending() && a.inspect(0)==Block{},"expiry");
    }
    std::cout<<"PASS  bounds, capacity, duplicate detach and deadline cancellation\n";
    {
        Image a; Guard g(a); g.detach(0); a.corrupt();
        check(!g.attach(a,1) && g.status()==Status::uncertain,"changed image");
    }
    for(auto f:{Fault::partial,Fault::lostCompletion}) {
        Image a; Guard g(a);
        check(g.submit(writeTo(0,77)) && g.submit(writeTo(1,33)),"prepare");
        check(!g.step(1,f) && g.status()==Status::uncertain && !g.attach(a,2) && !g.step(3),"unsafe replay");
        auto b=a.inspect(0);
        check(b[0]==77 && b.back()==(f==Fault::partial?0:77) && a.inspect(1)==Block{},"media contents");
    }
    {
        Image a; Guard g(a);
        check(g.submit({Kind::flush}) && !g.step(1,Fault::lostCompletion) && g.status()==Status::uncertain,"flush");
    }
    std::cout<<"PASS  changed bytes, half write, lost write and flush completions stopped without replay\n";
    Image a; Guard g(a); std::mt19937 rnd(421);
    std::array<Block,blocks> model{};
    for(unsigned t=0;t<1000;t++) {
        size_t i=rnd()%blocks;
        auto w=writeTo(i,static_cast<unsigned char>(rnd()));
        check(g.submit(writeTo(i,w.data[0])) && g.submit({Kind::read,i}),"enqueue");
        if(t%2==0) g.detach(t);
        else check(g.step(t).has_value(),"first write");
        if(t%2) g.detach(t);
        check(g.attach(a,t),"cycle");
        if(t%2==0) check(g.step(t).has_value(),"second write");
        model[i]=w.data;
        check(g.step(t).value().data==model[i] && !g.pending(),"cycle check");
    }
    for(size_t i=0;i<blocks;i++) check(a.inspect(i)==model[i],"final image");
    std::cout<<"PASS  1000 reconnect cycles, 2000 operations and independent final image comparison\n";
}
int main(int argc,char **argv) try {
    if(argc==1) demo();
    else if(argc==2 && std::string_view(argv[1])=="--test") { demo(); tests(); }
    else { std::cerr<<"Usage: driveguard [--test]\n"; return 2; }
    return 0;
} catch(const std::exception& e) { std::cerr<<"FAIL "<<e.what()<<'\n'; return 1; }

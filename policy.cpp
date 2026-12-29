#include "Replay.hpp"
#include <iostream>
#include <array>
#include <algorithm>
int main() {
    std::array<unsigned char,4096*8> old{}, updated{}, seen{};
    updated.fill(1);
    auto run=[&](unsigned n){return dg::plan(old.data(),updated.data(),seen.data(),n);};
    if(run(0).safe || run(9).safe) return 1;
    for(unsigned mask=0;mask<256;mask++) {
        for(unsigned n=0;n<8;n++)
            std::fill_n(seen.begin()+4096*n,4096,(mask>>n)&1);
        auto result=run(8);
        if(!result.safe || result.missing!=(255u^mask)) return 2;
        seen.back()^=1;
        auto torn=run(8);
        if(torn.safe || torn.missing) return 3;
    }
    seen.fill(0);
    updated.fill(0);
    if(!run(8).safe || run(8).missing) return 4;
    std::cout<<"PASS  256 eight-block layouts, 256 torn variants, bounds, identical data\n";
}

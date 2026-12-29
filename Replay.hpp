#pragma once
// The caller must hold exclusive ownership and validate identity, generation,
// journal integrity and all unaffected bytes first. This function never writes.
namespace dg {
struct Plan { bool safe; unsigned missing; };
inline Plan plan(const unsigned char* before, const unsigned char* after,
                 const unsigned char* seen, unsigned blocks) {
    if (!blocks || blocks>8 || !before || !after || !seen) return {false,0};
    unsigned mask=0;
    for (unsigned n=0;n<blocks;++n) {
        bool old=true, updated=true;
        for (unsigned i=n*4096;i<(n+1)*4096;++i) {
            old &= seen[i]==before[i];
            updated &= seen[i]==after[i];
            if (!old && !updated) return {false,0};
        }
        if (!updated) mask |= 1u<<n;
    }
    return {true,mask};
}
}

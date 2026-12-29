// Compile only. No matching personality, service instantiation or entry point.
#include <IOKit/storage/IOFilterScheme.h>
class FilterContract : public IOFilterScheme {
public:
    bool lockPhysicalExtents(IOService*) override = 0;
    IOStorage* copyPhysicalExtent(IOService*, UInt64*, UInt64*) override = 0;
    void unlockPhysicalExtents(IOService*) override = 0;
    bool requestTerminate(IOService*, IOOptionBits) override = 0;
    bool willTerminate(IOService*, IOOptionBits) override = 0;
    bool didTerminate(IOService*, IOOptionBits, bool*) override = 0;
    void read(IOService*, UInt64, IOMemoryDescriptor*, IOStorageAttributes*, IOStorageCompletion*) override = 0;
    void write(IOService*, UInt64, IOMemoryDescriptor*, IOStorageAttributes*, IOStorageCompletion*) override = 0;
    IOReturn synchronize(IOService*, UInt64, UInt64, IOStorageSynchronizeOptions) override = 0;
    IOReturn unmap(IOService*, IOStorageExtent*, UInt32, IOStorageUnmapOptions) override = 0;
};
#include "Lifecycle.hpp"
// Exercise the same model as the test harness with kernel compilation flags.
dg::Result checkedCallback(dg::Lifecycle& l, dg::Ticket t, bool ok) {
    return l.complete(t,ok);
}
// Explicit base calls expose link dependencies. No code here is loaded.
bool defaultRemoval(IOFilterScheme& filter, IOService* provider, IOOptionBits options) {
    return filter.IOService::requestTerminate(provider,options);
}
IOReturn defaultFlush(IOFilterScheme& filter, IOService* client) {
    return filter.IOFilterScheme::synchronize(client,0,0,0);
}
// Require native write semantics to be distinguishable at compile time.
bool requiresStableWrite(IOStorageOptions flags) {
    return (flags & kIOStorageOptionForceUnitAccess) != 0;
}
bool barrierOnly(IOStorageSynchronizeOptions flags) {
    return (flags & kIOStorageSynchronizeOptionBarrier) != 0;
}
#include "Replay.hpp"
dg::Plan classifyBatch(const unsigned char* before,const unsigned char* after,
                       const unsigned char* seen,unsigned count) {
    return dg::plan(before,after,seen,count);
}

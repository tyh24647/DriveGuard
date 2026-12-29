"""Read-only, narrow check for the current root snapshot on external NVMe."""
import plistlib
import subprocess

def plist(*args):
    return plistlib.loads(subprocess.check_output(args))

def paths(node, ancestors):
    chain = ancestors + [node]
    if node.get("BSD Name") == root["DeviceIdentifier"]:
        yield chain
    for child in node.get("IORegistryEntryChildren", []):
        yield from paths(child, chain)

root = plist("/usr/sbin/diskutil", "info", "-plist", "/")
stores = {s["APFSPhysicalStore"] for s in root.get("APFSPhysicalStores", [])}
controllers = plist("/usr/sbin/ioreg", "-r", "-c", "IONVMeController", "-a", "-l", "-w0")
chains = [p for controller in controllers for p in paths(controller, [])]
if len(chains) != 1 or root.get("Internal") is not False:
    raise SystemExit("Inconclusive: expected one external NVMe root path.")
chain = chains[0]
if len(stores) != 1 or not stores.intersection(n.get("BSD Name") for n in chain):
    raise SystemExit("Inconclusive: could not correlate a single physical store.")
print("External root confirmed via diskutil and IORegistry:", root["BusProtocol"])
for n in chain:
    print(n["IOObjectClass"], n.get("BSD Name",""),
          "matched at boot" if n.get("IOMatchedAtBoot") else "")
    features=n.get("IOStorageFeatures",{})
    if features:
        print("  ",{k:features.get(k,"unreported") for k in
                    ("Barrier","QueuedFlush","Force Unit Access","Unmap")})

# Report only equality, never print boot identifiers.
chosen=plist("/usr/sbin/ioreg","-p","IODeviceTree","-n","chosen","-r","-d","1","-a","-l")[0]
boot=chosen.get("boot-uuid","")
if isinstance(boot,bytes):
    boot=boot.decode(errors="ignore").strip("\0")
print("Chosen boot UUID present:", bool(boot), "explicit root-matching:", "root-matching" in chosen)
for mount in ("/","/System/Volumes/Data","/System/Volumes/Preboot"):
    volume=plist("/usr/sbin/diskutil","info","-plist",mount)
    print(mount,"external:",volume.get("Internal") is False,
          "boot UUID equals volume UUID:",bool(boot) and str(volume.get("VolumeUUID")).upper()==boot.upper())

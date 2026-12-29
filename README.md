![DriveGuard — Reconnect your drive. Skip the restart.](docs/assets/branding/driveguard-banner.png)

# DriveGuard 0.5

DriveGuard is an experimental macOS storage lab. It combines a persistent disk-image connection, a writable APFS shadow and a small redo journal. The experiment asks whether an open client can survive loss of its backing storage and recover an interrupted write without changing a previous session.

**Keep your startup drive connected.** DriveGuard does not protect a startup disk or a live SSD. Do not unplug a physical device to test it. Use synthetic data only. The demo requires no root privileges, security policy changes, kernel extension, system extension or boot changes.

## What runs

    APFS test volume and open client
      ├── writable macOS shadow → fresh file for every session
      └── read-only base → loopback HTTP ranges → removable test image

An external SQLite journal records one pending batch of up to eight 4 KiB blocks in a generated fixture. It does not intercept arbitrary filesystem writes. Ordinary writes on the lab volume go into the shadow. The permanent base is never merged with the shadow. The journal and shadow remain local and may share the same physical storage. This cannot survive loss of the host OS.

### Run the integration test

On Apple Silicon with recent macOS, Python 3.10+ and Xcode tools installed, from the source directory run:

```sh
make integrated
```

Use a normal user account. The test takes no device argument. It creates disposable APFS images, a temporary HTTP service bound to IPv4 loopback and a random private path. Allow about 1 GiB of workspace. The script checks its own disk image mounts and uses ordinary ejection only. If it fails, inspect any unclosed lab mount before cleanup. Never delete a directory containing a mounted volume.

The test interrupts a three-block update after the first block, ejects the backing image and requests uncached data on the still-open client. It rejects a changed base and resumes the read after the harness presents a matching image. It then writes only the two missing blocks. A second interrupted batch is recovered in a fresh session. The test verifies the complete fixture, an unrelated file, the pending read, and the hashes of the original image and previous session. A clean image eject between operations is different from power loss during device I/O.

### Use the Mac app

Build the shared DriveGuard scheme in DriveGuard.xcodeproj with Xcode 27 or newer for macOS 26 or newer. The app requires the Xcode Python interpreter at /usr/bin/python3 and the diskutil image commands. Project generation is optional with XcodeGen and project.yml. The app runs the bundled Python code locally. The WidgetKit extension is sandboxed. The host uses standard user permissions to manage its images and is not sandboxed. Local builds are not notarized for redistribution.

Open the external-drive icon in the menu bar. Turn **DriveGuard Lab** on to start a private test volume. Choose **Test write recovery** to interrupt and repair a generated three-block write within the session. Turn it off to request an ordinary eject and verify a save. Close files and retry if the volume is busy. Allow startup and saving to finish. Each successful run keeps an additional session copy, consuming disk space.

The project also includes a Control Center toggle. On supported Macs, use Control Center → Edit Controls and look for DriveGuard Lab. Availability depends on extension signing and system registration. The toggle requests the same test volume as the menu bar app. It never authorizes boot changes or makes unplugging safe.

### Restore boundaries

The app's private folder is under Library/Application Support/DriveGuard-Lab-05 in the current user's home directory. A fresh shadow and journal are copied into a new numbered generation. Restore verifies the base, previous shadow and journal. Missing intermediate generations, corrupt data, links, a competing writer or an unsealed last generation prevent automatic restore. Keep the entire folder for investigation if a save is interrupted. A cleanly sealed generation with a pending recorded write can replay into the new copy. An unclean shutdown with no seal requires manual review. There is no automatic deletion of app sessions.

The journal checks old, new and surrounding contents before writing. A mixed block stops replay. Full-file checks and synchronization requests are included, but neither a checksum nor a successful sync proves hardware durability. Hashes detect accidental changes, not malicious replacement of both data and metadata. Private copies are neither independent backups nor encrypted by this prototype. Do not put personal data on the test volume.

## Validation

| Target | Scope |
| --- | --- |
| `make check` | Python tests, C++ simulations, replay decisions and compile-only arm64e interface checks |
| `make sanitize` | AddressSanitizer and UndefinedBehaviorSanitizer on the C++ simulations |
| `make mac-check` | Invoke the host intent and recovery command with a disposable home. Does not click system UI. |
| `make lab` | Earlier read-only device removal experiment |
| `make write-lab` | Earlier file-level APFS interruption experiment |
| `python3 inspect_root.py` | Optional read-only inspection for an external NVMe startup path. Does not print boot UUID values. |

## Startup disk research

The read-only diagnostic checks whether firmware's chosen boot UUID matches a volume on the active storage path. Apple's public [XNU root selection code](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/iokit/bsddev/IOKitBSDInit.cpp#L734-L755) describes early media matching. A post-login userspace bridge cannot provide the initial mount. The default [storage filter implementation](https://github.com/apple-oss-distributions/IOStorageFamily/blob/main/IOFilterScheme.cpp#L136-L206) forwards synchronization and physical extent operations to its provider. Compiling the interfaces in KernelProbe.cpp supplies no evidence of safe rebinding below mounted APFS.

No driver is linked, loaded or installed. A future native implementation would require independent recovery storage, verified flush and deallocation ordering, safe management of outstanding hardware operations, separate startup eligibility testing and a tested fallback on expendable hardware. Safe Mode alone does not prove reversibility. See [Apple's kernel extension policy](https://support.apple.com/en-ie/guide/security-pdf/sec8e454101b/web).

#!/bin/bash
set -euo pipefail
scratch=$(mktemp -d "${TMPDIR:-/tmp}/DGHost.XXXXXXXX")
scratch=$(cd "$scratch" && pwd -P)
mkdir -p -m 700 "$scratch/DGCommandHome/Library/Application Support"
# The normal app entry point is the last declaration. Use the very same host class.
sed '/^@main$/,$d' Mac/App/DriveGuard.swift > "$scratch/Lab.swift"
cp worker.py bridge.py session.py journal.py lab.py write_lab.py "$scratch/"
sed -i "" "s/task.standardError = FileHandle.nullDevice/task.standardError = FileHandle.standardError/" "$scratch/Lab.swift"
xcrun swiftc -parse-as-library -swift-version 5 -target arm64-apple-macos26.0 "$scratch/Lab.swift" Mac/Shared/LabIntent.swift Mac/Tests/Command.swift -o "$scratch/testhost"
HOME="$scratch/DGCommandHome" "$scratch/testhost"

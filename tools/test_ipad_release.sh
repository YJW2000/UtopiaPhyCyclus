#!/bin/bash
# Build both shipping native projects and run the offline workflows on an iPad simulator.
set -euo pipefail
archive="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
unzip -q "$archive" -d "$work"
cd "$work/$(basename "$archive" .zip)"
project=ios/UtopiaBank.xcodeproj
simulator=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
items = json.load(sys.stdin)["devices"]
ipads = [(tuple(map(int, runtime.rsplit("iOS-", 1)[1].split("-"))), device["udid"])
         for runtime, devices in items.items() if "iOS-" in runtime
         for device in devices if device["name"].startswith("iPad")]
if not ipads: sys.exit("No iPad simulator runtime installed")
print(max(ipads)[1])')
xcodebuild -project "$project" -scheme UtopiaBank -configuration Release \
    -destination 'generic/platform=iOS' -derivedDataPath "$work/device" CODE_SIGNING_ALLOWED=NO build
du -sk "$work/device/Build/Products/Release-iphoneos/UtopiaBank.app"
xcodebuild -project "$project" -scheme UtopiaBank -destination "id=$simulator" \
    -derivedDataPath "$work/simulator" -parallel-testing-enabled NO test

cd Utopia-*.swiftpm
scheme=$(xcodebuild -list -json | python3 -c '
import json, sys
data = json.load(sys.stdin)
schemes = next(v["schemes"] for v in data.values() if "schemes" in v)
print(next((s for s in schemes if "题库" in s), schemes[0]))')
xcodebuild -scheme "$scheme" -configuration Release -destination 'generic/platform=iOS' \
    -derivedDataPath "$work/playground" CODE_SIGNING_ALLOWED=NO build

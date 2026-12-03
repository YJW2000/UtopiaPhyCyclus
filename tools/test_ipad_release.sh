#!/bin/bash
# Build both shipping native projects and run the offline workflows on an iPad simulator.
set -euo pipefail
archive="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
repo=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
unzip -q "$archive" -d "$work"
cd "$work/$(basename "$archive" .zip)"
playground=(Utopia-*.swiftpm)
version=$(cat VERSION)
diff -qr -x BankConfig.json "$repo/ios/App" "${playground[0]}/App"
python3 - "$repo/ios/App/BankConfig.json" "${playground[0]}/App/BankConfig.json" "$version" <<'PY'
import json, sys
from pathlib import Path
source, package = (json.loads(Path(path).read_text()) for path in sys.argv[1:3])
assert package == dict(source, version=sys.argv[3]), 'Unexpected packaged subject configuration'
PY
project="$repo/ios/UtopiaBank.xcodeproj"
simulator=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
items = json.load(sys.stdin)["devices"]
ipads = [(tuple(map(int, runtime.rsplit("iOS-", 1)[1].split("-"))), device["udid"])
         for runtime, devices in items.items() if "iOS-" in runtime
         for device in devices if device["name"].startswith("iPad")]
if not ipads: sys.exit("No iPad simulator runtime installed")
print(max(ipads)[1])')
xcodebuild -project "$project" -scheme UtopiaBank -configuration Release \
    -destination 'generic/platform=iOS' -derivedDataPath "$work/device" MARKETING_VERSION="$version" CODE_SIGNING_ALLOWED=NO build
du -sk "$work/device/Build/Products/Release-iphoneos/UtopiaBank.app"
xcodebuild -project "$project" -scheme UtopiaBank -destination "id=$simulator" \
    -derivedDataPath "$work/simulator" MARKETING_VERSION="$version" -parallel-testing-enabled NO test

cd Utopia-*.swiftpm
scheme=$(xcodebuild -list -json | python3 -c '
import json, sys
data = json.load(sys.stdin)
schemes = next(v["schemes"] for v in data.values() if "schemes" in v)
print(next((s for s in schemes if "题库" in s), schemes[0]))')
xcodebuild -scheme "$scheme" -configuration Release -destination 'generic/platform=iOS' \
    -derivedDataPath "$work/playground" CODE_SIGNING_ALLOWED=NO build
xcodebuild -scheme "$scheme" -configuration Release -destination "id=$simulator" \
    -derivedDataPath "$work/playground-sim" build
app=("$work/playground-sim/Build/Products/Release-iphonesimulator/"*.app)
bundle=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "${app[0]}/Info.plist")
subject=$(python3 -c 'import json; print(json.load(open("App/BankConfig.json"))["subject"])')
test "$bundle" = "org.utopiacyclus.bank.$subject"
test "$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "${app[0]}/Info.plist")" = "$version"
cmp App/BankConfig.json "${app[0]}/BankConfig.json"
xcrun simctl bootstatus "$simulator" -b
if xcrun simctl get_app_container "$simulator" "$bundle" data >/dev/null 2>&1; then
    xcrun simctl uninstall "$simulator" "$bundle"
fi
xcrun simctl install "$simulator" "${app[0]}"
xcrun simctl launch "$simulator" "$bundle"
container=$(xcrun simctl get_app_container "$simulator" "$bundle" data)
for attempt in {1..30}; do
    if [[ -d "$container/Library/Application Support/$subject/staging" ]]; then
        echo "Playground app opened its local $subject bank in a fresh sandbox."
        exit 0
    fi
    sleep 1
done
echo "The playground app did not initialize its local subject store." >&2
exit 1

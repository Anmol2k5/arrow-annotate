#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ $(uname -s) != Darwin ]]; then
  echo "Building the AppKit app requires macOS and the Swift toolchain." >&2
  exit 1
fi

swift build -c release
bin="$(swift build -c release --show-bin-path)/ArrowAnnotateMac"
out="${1:-$PWD/dist}"
mkdir -p -- "$out"
out="$(cd -- "$out" && pwd -P)"
app="$out/Arrow Annotate.app"
if [[ -e $app || -L $app ]]; then
  echo "App bundle already exists. Choose a fresh output directory." >&2
  exit 1
fi
mkdir -p -- "$app/Contents/MacOS"
cp -- "$bin" "$app/Contents/MacOS/ArrowAnnotateMac"
cp -- Info.plist "$app/Contents/Info.plist"
plutil -lint "$app/Contents/Info.plist"
codesign --force --options runtime --sign - "$app"
codesign --verify --strict "$app"
echo "$app"

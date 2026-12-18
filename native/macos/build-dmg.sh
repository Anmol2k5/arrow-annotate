#!/bin/bash
set -euo pipefail
[[ "$(uname -s)" = Darwin ]] || { echo 'DMG packaging requires macOS.' >&2; exit 1; }
[[ $# -eq 2 ]] || { echo 'Usage: build-dmg.sh APP_BUNDLE OUTPUT_DMG' >&2; exit 2; }
app="$1"
output="$2"
[[ -d "$app/Contents/MacOS" && "$output" = *.dmg && ! -e "$output" ]] || {
  echo 'Supply a built .app bundle and a new .dmg path.' >&2
  exit 2
}
codesign --verify --strict "$app"
staging="$(mktemp -d)"
trap 'rm -rf -- "$staging"' EXIT
ditto "$app" "$staging/Arrow Annotate.app"
ln -s /Applications "$staging/Applications"
hdiutil create -quiet -volname 'Arrow Annotate' -srcfolder "$staging" -format UDZO "$output"
hdiutil verify "$output"

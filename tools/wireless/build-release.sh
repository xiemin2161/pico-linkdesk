#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
export ANDROID_HOME="${ANDROID_HOME:-$PWD/../../../environment/android}"
export JAVA_HOME="${JAVA_HOME:-$PWD/../../../environment/java/temurin-17/Contents/Home}"
if ! command -v makensis >/dev/null; then
    export NSISDIR="$PWD/.codex/work/setup/makensis/3.13/share/nsis"
    export PATH="$PWD/.codex/work/setup/makensis/3.13/bin:$PATH"
fi
command -v makensis >/dev/null || { echo "缺少 NSIS，请先安装 makensis。"; exit 1; }
if [[ -d .codex/work/dmg/packages/ds_store ]]; then export PYTHONPATH="$PWD/.codex/work/dmg/packages${PYTHONPATH:+:$PYTHONPATH}"; fi
mkdir -p dist/history
LINKDESK_SPATIAL_APK="$PWD/dist/VR-LinkDesk-PICO-arm64-$version.apk"
mac="dist/VR-LinkDesk-macOS-arm64-$version.dmg"
win="dist/VR-LinkDesk-Windows-x64-$version-Setup.exe"
if [[ ! -f "$LINKDESK_SPATIAL_APK" ]]; then
    work="$PWD/.codex/work/linkdesk-companion-build"
    mkdir -p "$work"
    python3.12 -B tools/wireless/companion/spatial_build.py "$work/release-$version.apk"
    stamp=$(date -u +%Y%m%d-%H%M%S)
    for old in dist/VR-LinkDesk-PICO-arm64-*.apk dist/VR-LinkDesk-PICO-Standard-*.apk; do
        [[ -f "$old" ]] || continue
        mv "$old" "dist/history/$(basename "${old%.apk}")-$stamp.apk"
    done
    mv "$work/release-$version.apk" "$LINKDESK_SPATIAL_APK"
fi
export LINKDESK_SPATIAL_APK
[[ -f "$mac" ]] || bash tools/wireless/build.sh
[[ -f "$win" ]] || python3.12 -B tools/wireless/windows/build.py
(
    cd dist
    shasum -a 256 "${mac##*/}" "${win##*/}" "${LINKDESK_SPATIAL_APK##*/}" > SHA256SUMS.txt
    shasum -a 256 -c SHA256SUMS.txt
)

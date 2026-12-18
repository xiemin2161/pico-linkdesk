#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
name="PICO-LinkDesk-macOS-arm64-$version"
work="$PWD/.codex/work/wifi-install"
mkdir -p "$work" dist/history
[[ ! -e "dist/$name.app" && ! -e "dist/$name.dmg" ]] || { echo "该版本已存在，请先更新 VERSION";exit 1; }
export TMPDIR="$work"
stage=$(mktemp -d "$work/package.XXXXXX")
app="$stage/PICO无线调试.app"
trap 'if [[ -d "$app" ]]; then mv "$app" "$stage/verified-payload"; fi' EXIT
mkdir -p "$app/Contents/"{MacOS,Resources} "$stage/AppIcon.iconset"
cp -R tools/wireless/images "$app/Contents/Resources/"
resources="$app/Contents/Resources"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools"
python_root="$(python3.12 -I -S -c 'import sys;print(sys.prefix)')"
mkdir -p "$resources/bin" "$resources/lib/python3.12/lib-dynload"
cp "$python_root/lib/python3.12/LICENSE.txt" "$resources/lib/python3.12/lib-dynload/"
cp "$sdk/adb" "$python_root/bin/python3.12" "$resources/bin/"
cp "$sdk/NOTICE.txt" "$python_root/lib/python3.12/LICENSE.txt" tools/deploy/wireless.py "$resources/"
(cd "$python_root/lib/python3.12" && /usr/bin/zip -q -r "$resources/lib/python312.zip" . -i '*.py' -x 'site-packages/*' 'test/*' 'ensurepip/*' 'idlelib/*' 'tkinter/*')
FORGE_ROOT="$stage" "$resources/bin/python3.12" -I -S "$resources/wireless.py" --help >/dev/null
"$resources/bin/adb" version >/dev/null
build=$(date -u +%Y%m%d%H%M%S)
compiler=(xcrun swiftc -target arm64-apple-macosx14.0 -parse-as-library -module-cache-path "$work/modules")
"${compiler[@]}" tools/wireless/Icon.swift -o "$stage/makeicon"
"$stage/makeicon" "$stage/AppIcon.iconset"
iconutil -c icns "$stage/AppIcon.iconset" -o "$app/Contents/Resources/AppIcon.icns"
"${compiler[@]}" -O "$PWD/tools/wireless/Assistant.swift" -o "$app/Contents/MacOS/PicoWireless"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.picoforge.wireless</string>
<key>CFBundleExecutable</key><string>PicoWireless</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleName</key><string>PICO 无线调试</string>
<key>CFBundleDisplayName</key><string>PICO 无线调试</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundleVersion</key><string>$build</string>
<key>NSLocalNetworkUsageDescription</key><string>连接你已授权的 PICO 头显，以便通过 Wi-Fi 调试。</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
plutil -lint "$app/Contents/Info.plist"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
mkdir "$stage/source"
ditto "$app" "$stage/source/PICO无线调试.app"
ln -s /Applications "$stage/source/Applications"
python3.12 -B tools/wireless/layout.py "$stage/source"
hdiutil create -quiet -volname "PICO LinkDesk" -fs HFS+ -format UDZO -srcfolder "$stage/source" "$stage/$name.dmg"
hdiutil verify "$stage/$name.dmg"
for old in dist/PICO-LinkDesk-macOS-arm64-[0-9]*; do
  [[ -e "$old" ]] || continue
  mv "$old" "dist/history/$(basename "${old%.*}")-$build.${old##*.}"
done
mv "$stage/$name.dmg" dist/
shasum -a 256 "dist/$name.dmg"

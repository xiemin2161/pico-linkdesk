#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
name="PICO无线调试-$version"
work="$PWD/.codex/work/wifi-install"
mkdir -p "$work" dist/history
[[ ! -e "dist/$name.app" && ! -e "dist/$name.zip" ]] || { echo "该版本已存在，请先更新 VERSION";exit 1; }
export TMPDIR="$work"
stage=$(mktemp -d "$work/package.XXXXXX")
app="$stage/PICO无线调试.app"
trap 'if [[ -d "$app" ]]; then mv "$app" "$stage/verified-payload"; fi' EXIT
mkdir -p "$app/Contents/"{MacOS,Resources} "$stage/AppIcon.iconset"
cp -R tools/wireless/images "$app/Contents/Resources/"
build=$(date -u +%Y%m%d%H%M%S)
compiler=(xcrun swiftc -parse-as-library -module-cache-path "$work/modules")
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
ditto -c -k --keepParent "$app" "$stage/$name.zip"
for old in dist/PICO无线调试-[0-9]*.zip; do
  [[ -e "$old" ]] || continue
  mv "$old" "dist/history/$(basename "${old%.*}")-$build.${old##*.}"
done
mv "$stage/$name.zip" dist/
shasum -a 256 "dist/$name.zip"

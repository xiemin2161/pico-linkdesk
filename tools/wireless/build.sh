#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
name="VR-LinkDesk-macOS-arm64-$version"
work="$PWD/.codex/work/wifi-install"
# Pin the local identity. Never silently switch to another team or an ad-hoc signature.
pin=.codex/mac-signing.local
signing_identity="${LINKDESK_SIGN_IDENTITY:-}"
if [[ -f "$pin" ]]; then
    pinned=$(cat "$pin")
    [[ -z "$signing_identity" || "$signing_identity" == "$pinned" ]] || {
        echo "签名身份与本机项目配置不一致，已停止打包。" >&2; exit 1;
    }
    signing_identity="$pinned"
fi
[[ "$signing_identity" =~ ^[A-Fa-f0-9]{40}$ ]] || {
    echo "请配置有效的 Mac 签名证书指纹，详见 docs/开发与构建.md。已禁止临时签名。" >&2; exit 1;
}
identity=$(security find-identity -v -p codesigning | awk -v id="$signing_identity" 'toupper($2)==toupper(id) { print }')
case "$identity" in
    *'"Developer ID Application:'*) echo "使用 Developer ID Application 签名，公证需另行完成。" ;;
    *'"Apple Development:'*) echo "使用 Apple Development 签名，仅用于本机开发验证，请勿公开分发。" ;;
    *) echo "未找到指定的有效 Mac 签名证书和私钥，已停止打包。" >&2; exit 1 ;;
esac
mkdir -p "$work" dist/history
[[ ! -e "dist/$name.app" && ! -e "dist/$name.dmg" ]] || { echo "该版本已存在，请先更新 VERSION";exit 1; }
export TMPDIR="$work"
stage=$(mktemp -d "$work/package.XXXXXX")
app="$stage/VR LinkDesk.app"
trap 'if [[ -d "$app" ]]; then mv "$app" "$stage/verified-payload"; fi' EXIT
mkdir -p "$app/Contents/"{MacOS,Resources} "$stage/AppIcon.iconset"
cp -R tools/wireless/images "$app/Contents/Resources/"
resources="$app/Contents/Resources"
bash tools/wireless/catalog.sh "$stage/catalog"
python3.12 -B tools/wireless/companion/build.py "$resources/LinkDeskCompanion.apk"
python3.12 -B tools/wireless/companion/spatial_build.py "$resources/LinkDeskSpatial.apk"
cp "$stage/catalog/classes.dex" "$resources/catalog.dex"
cp "$stage/catalog/"{linkdesk.jar,android-notice.txt} "$resources/"
"${JAVA_HOME:+$JAVA_HOME/bin/}jlink" --add-modules java.base,jdk.crypto.ec,java.logging,java.xml,java.naming,jdk.unsupported --strip-debug --no-header-files --no-man-pages --output "$resources/jre"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools"
python_root="$(python3.12 -I -S -c 'import sys;print(sys.prefix)')"
mkdir -p "$resources/bin" "$resources/lib/python3.12/lib-dynload"
cp "$python_root/lib/python3.12/LICENSE.txt" "$resources/lib/python3.12/lib-dynload/"
cp "$sdk/adb" "$python_root/bin/python3.12" "$resources/bin/"
cp "$sdk/NOTICE.txt" "$python_root/lib/python3.12/LICENSE.txt" tools/deploy/{wireless,direct_session,direct_link,desk,clipboard_image,cleanup,device_files,packages,openxr_port}.py "$resources/"
(cd "$python_root/lib/python3.12" && /usr/bin/zip -q -r "$resources/lib/python312.zip" . -i '*.py' -x 'site-packages/*' 'test/*' 'ensurepip/*' 'idlelib/*' 'tkinter/*')
FORGE_ROOT="$stage" "$resources/bin/python3.12" -I -S "$resources/wireless.py" --help >/dev/null
"$resources/bin/adb" version >/dev/null
FORGE_ROOT="$stage" "$resources/bin/python3.12" -I -S -B -c 'import sys;sys.path.insert(0,sys.argv[1]);import desk,cleanup,device_files,packages,direct_session,direct_link,ssl' "$resources"
build=$(date -u +%Y%m%d%H%M%S)
compiler=(xcrun swiftc -target arm64-apple-macosx14.0 -parse-as-library -module-cache-path "$work/modules")
"${compiler[@]}" tools/wireless/Icon.swift -o "$stage/makeicon"
artwork=tools/wireless/companion/spatial/src/main/res/drawable
"$stage/makeicon" "$stage/AppIcon.iconset" "$artwork"
cp "$stage/AppIcon.iconset/icon_512x512@2x.png" "$resources/LinkDesk.png"
iconutil -c icns "$stage/AppIcon.iconset" -o "$app/Contents/Resources/AppIcon.icns"
"${compiler[@]}" -O "$PWD/tools/wireless/"{Assistant,DirectLink,MicrophoneGuard,WandRecovery,InputSection,Clipboard,Capture}.swift -o "$app/Contents/MacOS/VRLinkDesk"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.picoforge.wireless</string>
<key>CFBundleExecutable</key><string>VRLinkDesk</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleName</key><string>VR LinkDesk</string>
<key>CFBundleDisplayName</key><string>VR LinkDesk</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundleVersion</key><string>$build</string>
<key>NSMicrophoneUsageDescription</key><string>在其他功能页面显示所选麦克风的实时输入电平，不保存音频。</string>
<key>NSLocalNetworkUsageDescription</key><string>连接你已授权的 PICO 和 Quest 头显，以便通过 Wi-Fi 调试。</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
plutil -lint "$app/Contents/Info.plist"
codesign --force --sign "$signing_identity" "$app"
codesign --verify --strict --deep "$app"
mkdir "$stage/source"
ditto "$app" "$stage/source/VR LinkDesk.app"
ln -s /Applications "$stage/source/Applications"
python3.12 -B tools/wireless/layout.py "$stage/source"
cp "$resources/AppIcon.icns" "$stage/source/.VolumeIcon.icns"
# Package the signed tree without attaching a writable volume on the user's Mac.
SetFile -a C "$stage/source"
hdiutil create -quiet -volname "VR LinkDesk" -fs HFS+ -format UDZO -srcfolder "$stage/source" "$stage/$name.dmg"
hdiutil verify "$stage/$name.dmg"
"$stage/makeicon" "$stage/AppIcon.iconset" "$artwork" "$stage/$name.dmg"
for old in dist/{PICO,VR}-LinkDesk-macOS-arm64-[0-9]*; do
  [[ -e "$old" ]] || continue
  mv "$old" "dist/history/$(basename "${old%.*}")-$build.${old##*.}"
done
mv "$stage/$name.dmg" dist/
shasum -a 256 "dist/$name.dmg"

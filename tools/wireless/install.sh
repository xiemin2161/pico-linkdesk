#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
package="$PWD/dist/VR-LinkDesk-macOS-arm64-$version.dmg"
[[ -f "$package" ]] || { echo "未找到当前版本的安装包";exit 1; }
work="$PWD/.codex/work/wifi-install"
mkdir -p "$work"
export TMPDIR="$work"
stage=$(mktemp -d "$work/install.XXXXXX")
sourceApp="$stage/VR LinkDesk.app"
trap 'if [[ -d "$sourceApp" ]]; then mv "$sourceApp" "$stage/verified-payload"; fi' EXIT
mkdir "$stage/mount"
hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$stage/mount" "$package" ||
  diskutil image attach --readOnly --mountOptions nobrowse --mountPoint "$stage/mount" "$package"
ditto "$stage/mount/VR LinkDesk.app" "$sourceApp"
hdiutil detach "$stage/mount"
check_app(){
  [[ -d "$1" && ! -L "$1" && "$(plutil -extract CFBundleIdentifier raw "$1/Contents/Info.plist")" == com.picoforge.wireless ]] || {
    echo "应用标识不匹配，已停止安装"; exit 1;
  }
  codesign --verify --strict "$1"
}
check_app "$sourceApp"
[[ "$(plutil -extract CFBundleShortVersionString raw "$sourceApp/Contents/Info.plist")" == "$version" ]]
target="/Applications/VR LinkDesk.app"
legacy="/Applications/PICO无线调试.app"
if [[ -e "$legacy" || -L "$legacy" ]]; then check_app "$legacy"; fi
if [[ -e "$target" || -L "$target" ]]; then check_app "$target"; fi
xcrun swift -module-cache-path "$work/modules" tools/wireless/Install.swift "$sourceApp" "$target"
check_app "$target"
[[ "$(plutil -extract CFBundleShortVersionString raw "$target/Contents/Info.plist")" == "$version" ]]
cmp "$target/Contents/MacOS/VRLinkDesk" "$sourceApp/Contents/MacOS/VRLinkDesk"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$target"
if [[ -d "$legacy" ]]; then
  /usr/bin/trash "$legacy"
fi
echo "已安装 $target  版本 $version"

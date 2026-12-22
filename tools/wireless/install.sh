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
image="$stage/${package##*/}"
attachPlist="$stage/attach.plist"
disk=""
cleanup(){
  if [[ -n "$disk" ]]; then /usr/bin/hdiutil detach "$disk" || return; fi
  /bin/rm -f "$image" "$attachPlist"
  if [[ -d "$sourceApp" ]]; then mv "$sourceApp" "$stage/verified-payload"; fi
}
trap cleanup EXIT
# Attaching the original may reuse a disk image the user already opened.
/bin/cp "$package" "$image"
/usr/bin/hdiutil attach -readonly -nobrowse -noautoopen -plist "$image" > "$attachPlist"
count=$(/usr/bin/plutil -extract system-entities raw -expect array "$attachPlist")
disks=()
mounts=()
for ((i=0; i<count; i++)); do
  entity="system-entities.$i"
  device=$(/usr/bin/plutil -extract "$entity.dev-entry" raw -expect string "$attachPlist" 2>/dev/null) || device=""
  if [[ "$device" =~ ^/dev/disk[0-9]+$ ]]; then disks+=("$device"); fi
  mount=$(/usr/bin/plutil -extract "$entity.mount-point" raw -expect string "$attachPlist" 2>/dev/null) || continue
  if [[ "${mount%/*}" == /Volumes && -d "$mount" && ! -L "$mount" ]]; then mounts+=("$mount"); fi
done
[[ ${#disks[@]} == 1 ]] || { echo "无法确认本次挂载的磁盘" >&2; exit 1; }
disk="${disks[0]}"
[[ ${#mounts[@]} == 1 ]] || { echo "无法确认安装包的挂载路径" >&2; exit 1; }
mountedApp="${mounts[0]}/VR LinkDesk.app"
[[ -d "$mountedApp" && ! -L "$mountedApp" ]] || { echo "安装包缺少有效的应用程序" >&2; exit 1; }
ditto "$mountedApp" "$sourceApp"
/usr/bin/hdiutil detach "$disk"
disk=""
/bin/rm -f "$image" "$attachPlist"
check_app(){
  [[ -d "$1" && ! -L "$1" && "$(plutil -extract CFBundleIdentifier raw "$1/Contents/Info.plist")" == com.picoforge.wireless ]] || {
    echo "应用标识不匹配，已停止安装"; exit 1;
  }
  codesign --verify --strict "$1"
}
check_app "$sourceApp"
pin=.codex/mac-signing.local
identity="${LINKDESK_SIGN_IDENTITY:-}"
if [[ -f "$pin" ]]; then identity=$(cat "$pin"); fi
[[ "$identity" =~ ^[A-Fa-f0-9]{40}$ ]] &&
  codesign --verify -R="anchor apple generic and certificate leaf = H\"$identity\"" "$sourceApp" || {
    echo "安装包与项目指定的签名证书不匹配，已停止安装。" >&2; exit 1;
  }
[[ "$(plutil -extract CFBundleShortVersionString raw "$sourceApp/Contents/Info.plist")" == "$version" ]]
target="/Applications/VR LinkDesk.app"
legacy="/Applications/PICO无线调试.app"
if [[ -e "$legacy" || -L "$legacy" ]]; then check_app "$legacy"; fi
if [[ -e "$target" || -L "$target" ]]; then
  check_app "$target"
  signature=$(codesign -dv "$target" 2>&1)
  if ! grep -qx 'Signature=adhoc' <<<"$signature"; then
    requirement=$(codesign -dr- "$target" 2>&1 | sed -n 's/^designated => //p')
    [[ -n "$requirement" ]] && codesign --verify -R="$requirement" "$sourceApp" || {
      echo "新旧版本签名身份不一致，已停止安装。" >&2; exit 1;
    }
  fi
fi
xcrun swift -module-cache-path "$work/modules" tools/wireless/Install.swift "$sourceApp" "$target"
check_app "$target"
[[ "$(plutil -extract CFBundleShortVersionString raw "$target/Contents/Info.plist")" == "$version" ]]
cmp "$target/Contents/MacOS/VRLinkDesk" "$sourceApp/Contents/MacOS/VRLinkDesk"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$target"
if [[ -d "$legacy" ]]; then
  /usr/bin/trash "$legacy"
fi
echo "已安装 $target  版本 $version"

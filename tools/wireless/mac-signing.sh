#!/bin/bash
# Source from the project root before signing any Mac build.
set -euo pipefail

linkdesk_signing_identity() {
    local pin=.codex/mac-signing.local supplied="${LINKDESK_SIGN_IDENTITY:-}" pinned identity
    [[ -f "$pin" ]] || { echo "缺少本机签名身份配置，已停止构建。" >&2; return 1; }
    pinned=$(cat "$pin")
    [[ "$pinned" =~ ^[A-Fa-f0-9]{40}$ && ( -z "$supplied" || "$(printf '%s' "$supplied" | tr '[:lower:]' '[:upper:]')" == "$(printf '%s' "$pinned" | tr '[:lower:]' '[:upper:]')" ) ]] || {
        echo "签名身份无效或与本机项目配置不一致，已停止构建。" >&2; return 1;
    }
    identity=$(security find-identity -v -p codesigning | awk -v id="$pinned" 'toupper($2)==toupper(id) { print }')
    case "$identity" in
        *'"Developer ID Application:'*|*'"Apple Development:'*) ;;
        *) echo "未找到配置的有效签名证书和私钥，已停止构建。" >&2; return 1 ;;
    esac
    printf '%s\n' "$pinned"
}

linkdesk_verify_signing() {
    local app="$1" identity="$2" expected actual bundle
    [[ -f .codex/mac-designated-requirement.local ]] || {
        echo "缺少本机指定要求配置，已停止构建。" >&2; return 1;
    }
    expected=$(cat .codex/mac-designated-requirement.local)
    [[ -n "$expected" && -d "$app" && ! -L "$app" ]] || {
        echo "应用或本机指定要求无效，已停止构建。" >&2; return 1;
    }
    bundle=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$app/Contents/Info.plist") || return 1
    [[ "$bundle" == com.picoforge.wireless ]] || { echo "应用标识不匹配，已停止构建。" >&2; return 1; }
    codesign --verify --strict --deep "$app" || return 1
    codesign --verify -R="anchor apple generic and certificate leaf = H\"$identity\"" "$app" || return 1
    actual=$(codesign -dr - "$app" 2>&1 | sed -n 's/^designated => //p') || return 1
    [[ -n "$actual" && "$actual" == "$expected" ]] || {
        echo "应用签名指定要求与本机授权身份不一致，已停止构建。" >&2; return 1;
    }
    codesign --verify -R="$expected" "$app"
}

linkdesk_verify_installed_signing() {
    local installed=/Applications/VR\ LinkDesk.app
    if [[ -e "$installed" || -L "$installed" ]]; then
        linkdesk_verify_signing "$installed" "$1"
    fi
}

linkdesk_sign_cast_runtime() {
    local app="$1" identity="$2" frameworks="$1/Contents/Frameworks" item
    # Electron 45 contains three upstream ad-hoc binaries; sign them and their containers.
    for item in \
        "$frameworks/Electron Framework.framework/Versions/A/Libraries/libvk_swiftshader.dylib" \
        "$frameworks/Electron Framework.framework/Versions/A/Libraries/libffmpeg.dylib" \
        "$frameworks/Squirrel.framework/Versions/A/Resources/ShipIt" \
        "$frameworks/Electron Framework.framework" "$frameworks/Squirrel.framework" "$app"; do
        [[ -e "$item" ]] || { echo "Electron 运行时结构不匹配，已停止打包。" >&2; return 1; }
        codesign --force --sign "$identity" "$item" || return 1
    done
    codesign --verify --deep --strict "$app" || return 1
    find "$app" -type f \( -perm -111 -o -name '*.dylib' -o -name '*.node' \) -print0 |
        while IFS= read -r -d '' item; do
            codesign --verify -R="anchor apple generic and certificate leaf = H\"$identity\"" "$item" || exit 1
        done
}

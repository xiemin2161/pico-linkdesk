#!/bin/bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
out="$1"
mkdir -p "$out"
jar="$sdk/platforms/android-36/android.jar"
"${JAVA_HOME:+$JAVA_HOME/bin/}javac" --release 8 -cp "$jar" -d "$out" "$root/tools/deploy/AppCatalog.java"
"$sdk/build-tools/36.0.0/d8" --min-api 26 --lib "$jar" --output "$out" "$out/AppCatalog.class"
# Bundle only the Android signing library, without the SDK command-line interface.
bt="$sdk/build-tools/36.0.0"
mkdir -p "$out/port"
(cd "$out/port" && unzip -qo "$bt/lib/apksigner.jar" 'com/android/apksig/*')
"${JAVA_HOME:+$JAVA_HOME/bin/}javac" --release 17 -cp "$out/port" -d "$out/port" "$root/tools/deploy/LinkDeskSigner.java" "$root/tools/deploy/LinkDeskIdentity.java"
"${JAVA_HOME:+$JAVA_HOME/bin/}jar" cf "$out/linkdesk.jar" -C "$out/port" .
cp "$bt/NOTICE.txt" "$out/android-notice.txt"

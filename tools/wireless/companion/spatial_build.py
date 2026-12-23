"""Build the PICO spatial variant with the same Android signing identity."""
import os
import shutil
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from build import SOURCE, PROJECT, PLATFORM, identity, run, workspace, environment_path

ANDROID = "{http://schemas.android.com/apk/res/android}"
ET.register_namespace("android", ANDROID[1:-1])


def build_spatial(output):
    root = SOURCE / "spatial"
    java = environment_path(("JAVA_HOME",), PLATFORM / "environment/java/temurin-17/Contents/Home")
    sdk = environment_path(("ANDROID_SDK_ROOT", "ANDROID_HOME"), PLATFORM / "environment/android")
    home = PLATFORM / "environment/gradle"
    gradle = next(home.glob("wrapper/dists/gradle-8.13-bin/*/gradle-8.13/bin/gradle"))
    env = dict(os.environ, JAVA_HOME=str(java), ANDROID_HOME=str(sdk), GRADLE_USER_HOME=str(home))
    with workspace() as work:
        base = ET.parse(SOURCE / "AndroidManifest.xml")
        base.getroot().attrib.pop("package")
        app = base.find("application")
        activity = app.find("activity")
        app.remove(activity)
        overlay = ET.parse(root / "src/main/AndroidManifest.xml").find("application")
        app.attrib.update(overlay.attrib)
        tools = "{http://schemas.android.com/tools}"
        ET.register_namespace("tools", tools[1:-1])
        app.set(ANDROID + "appComponentFactory", "com.picoforge.linkdesk.companion.HeadsetFactory")
        app.set(tools + "replace", "android:appComponentFactory")
        app.extend(overlay)
        # Older desktop releases send USB pairing intents to this explicit component.
        ET.SubElement(app, "activity-alias", {
            ANDROID + "name": ".MainActivity", ANDROID + "targetActivity": ".SpatialActivity",
            ANDROID + "exported": "true",
        })
        base.write(work / "AndroidManifest.xml",encoding="utf-8")
        run(env, gradle, "-p", root, "--offline", "--project-cache-dir", work / "cache", "packageRelease", "-x", "lintVitalRelease")
        unsigned = next((work/"gradle-build/outputs/apk/release").glob("*-unsigned.apk"))
        key, password = identity(env, java, work)
        signer = sdk / "build-tools/36.0.0/apksigner"
        run(env, signer, "sign", "--v4-signing-enabled", "false", "--ks", key, "--ks-key-alias", "linkdesk-companion",
            "--ks-pass", f"file:{password}", "--out", output, unsigned)
        run(env, signer, "verify", output)


if __name__ == "__main__":
    output = Path(sys.argv[1]).resolve()
    source = os.environ.get("LINKDESK_SPATIAL_APK")
    if source:
        version = (PROJECT / "VERSION").read_text().strip()
        expected = PROJECT / "dist" / f"VR-LinkDesk-PICO-arm64-{version}.apk"
        if Path(source).resolve() != expected or expected.is_symlink():
            raise SystemExit("头显安装包与当前版本不一致。")
        shutil.copyfile(expected, output)
    else:
        build_spatial(output)

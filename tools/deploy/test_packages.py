import hashlib
import io
import os
import subprocess
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import packages


PACKAGE = "org.example.game"
OBB = f"main.12.{PACKAGE}.obb"


def apk(platform_marker=None, utf8=True, package=PACKAGE, version=None, label=None):
    strings = ["manifest", "package", package]
    if platform_marker:
        strings.extend(("meta-data", "name", packages.ANDROID_NS, platform_marker))
    if version is not None:
        version_indices = len(strings), len(strings) + 1
        strings.extend((packages.ANDROID_NS, "versionCode"))
    if label:
        label_indices = tuple(range(len(strings), len(strings) + 4))
        strings.extend(("application", packages.ANDROID_NS, "label", label))
    offsets = []
    encoded = bytearray()
    for value in strings:
        offsets.append(len(encoded))
        if utf8:
            payload = value.encode()
            encoded.extend(bytes([len(value), len(payload)]) + payload + b"\0")
        else:
            encoded.extend(struct.pack("<H", len(value)) + value.encode("utf-16-le") + b"\0\0")
    while len(encoded) % 4:
        encoded.append(0)
    start = 28 + 4 * len(offsets)
    pool = struct.pack("<HH6I", 1, 28, start + len(encoded), len(offsets),
                       0, 0x100 if utf8 else 0, start, 0)
    pool += struct.pack(f"<{len(offsets)}I", *offsets) + encoded
    none = 0xFFFFFFFF

    def element(tag, ns, name, value):
        # A typed string without a raw string exercises the attribute-value fallback.
        return struct.pack("<HH10I", 0x102, 16, 56, 1, none, none, tag,
                           (20 << 16) | 20, 1, 0, ns, name) + struct.pack(
            "<IHBBI", none, 8, 0, 3, value
        )

    def end(tag):
        return struct.pack("<HH5I", 0x103, 16, 24, 1, none, none, tag)

    root = bytearray(element(0, none, 1, 2))
    if version is not None:
        struct.pack_into("<I", root, 4, 76)
        struct.pack_into("<H", root, 28, 2)
        root.extend(struct.pack("<IIIHBBI", *version_indices, none, 8, 0, 16, version))
    xml = pool + root
    if platform_marker:
        xml += element(3, 5, 4, 6) + end(3)
    if label:
        xml += element(*label_indices) + end(label_indices[0])
    xml += end(0)
    manifest = struct.pack("<HHI", 3, 8, 8 + len(xml)) + xml
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("AndroidManifest.xml", manifest)
    return data.getvalue()


class PackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="package-test-")
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.calls = []
        self.events = []
        self.pushed = {}
        self.damaged = False
        self.cancel = False
        self.cancel_on_push = False
        self.full = False
        self.move_fails = False

    def adb(self, *args, timeout, progress=None):
        self.calls.append(args)
        if args[:3] == ("shell", "pm", "path"):
            return "package:/data/app/test/base.apk"
        if args[0] == "install":
            self.installed = Path(args[-1]).read_bytes()
            return "Performing Streamed Install\nSuccess"
        if args[0] == "push":
            self.pushed[args[-1]] = Path(args[-2]).read_bytes()
            if self.cancel_on_push:
                self.cancel = True
                raise RuntimeError("安装已取消")
            progress(50)
            return ""
        if args[:2] == ("shell", "df"):
            available = 0 if self.full else 10000
            return f"Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 10000 0 {available} 0% /sdcard"
        if args[:2] == ("shell", "sha256sum"):
            digest = hashlib.sha256(self.pushed[args[-1]]).hexdigest()
            return (("0" * 64) if self.damaged else digest) + "  " + args[-1]
        if args[:2] == ("shell", "mv") and self.move_fails:
            raise RuntimeError("连接断开")
        return ""

    def run_install(self, path, vendor="pico"):
        return packages.install(path, self.adb, vendor,
                                lambda *event: self.events.append(event), lambda: self.cancel)

    def test_install_describes_verified_package_and_literal_apk_label(self):
        path = self.folder / "not-the-app-name.apk"
        path.write_bytes(apk(label="空间导览"))
        metadata = []
        self.assertEqual(packages.install(path, self.adb, "pico", lambda *_: None, lambda: False,
                                          describe=lambda *data: metadata.append(data)), PACKAGE)
        self.assertEqual(metadata, [(PACKAGE, "空间导览")])

    def test_extracted_folder_with_mac_metadata(self):
        root = self.folder / "解压后的应用 1.0"
        data = root / "应用" / "Android" / "obb" / PACKAGE
        data.mkdir(parents=True)
        (root / "__MACOSX").mkdir()
        (root / "__MACOSX" / "copy.apk").write_bytes(b"metadata")
        (root / "应用" / "._应用.apk").write_bytes(b"metadata")
        original = apk()  # ZIP timestamps differ if a second fixture crosses a clock tick.
        (root / "应用" / "应用.apk").write_bytes(original)
        (data / OBB).write_bytes(b"main")
        (data / OBB.replace("main.", "patch.")).write_bytes(b"patch")
        self.assertEqual(self.run_install(root), PACKAGE)
        self.assertEqual(list(self.pushed.values()), [b"main", b"patch"])
        self.assertEqual(self.installed, original)

    def test_folder_with_two_apps_stops_before_install(self):
        (self.folder / "one.apk").write_bytes(apk())
        (self.folder / "two.apk").write_bytes(apk(package="org.example.second"))
        with self.assertRaisesRegex(RuntimeError, "多个应用"):
            self.run_install(self.folder)
        self.assertFalse(self.calls)

    def test_install_requires_confirmed_path(self):
        path = self.folder / "app.apk"
        path.write_bytes(apk())
        for response in ("", RuntimeError("设备切换"), OSError("断开"),
                         subprocess.TimeoutExpired("adb", 12), subprocess.CalledProcessError(1, "adb")):
            with patch.object(self, "adb", side_effect=["Success", response]):
                with self.assertRaisesRegex(RuntimeError, "刷新应用列表"):
                    self.run_install(path)
            self.assertFalse(any(percent == 100 for percent, _ in self.events))

    def test_direct_apk_reads_utf16_and_keeps_app_data(self):
        path = self.folder / "game.apk"
        path.write_bytes(apk(utf8=False))
        self.assertEqual(self.run_install(path), PACKAGE)
        self.assertEqual(self.calls, [("install", "-r", str(path)), ("shell", "pm", "path", "--user", "current", PACKAGE)])
        self.assertEqual(self.events[-1][0], 100)

    def test_zip64_selects_pico_apk_and_its_obb(self):
        path = self.folder / "安装.zip"
        pico = apk("com.picovr.type")
        with patch.object(zipfile, "ZIP64_LIMIT", 64):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("PICO/游戏.apk", pico)
                archive.writestr("PICO/Android/obb/" + PACKAGE + "/" + OBB, b"PICO")
                archive.writestr("Quest/game.apk", apk("com.oculus.supportedDevices"))
                archive.writestr("Quest/Android/obb/" + PACKAGE + "/" + OBB, b"Quest")
        self.assertIn(zipfile.stringEndArchive64, path.read_bytes())
        self.assertEqual(self.run_install(path), PACKAGE)
        self.assertEqual(self.installed, pico)
        self.assertEqual(list(self.pushed.values()), [b"PICO"])
        self.assertEqual(self.calls[-2][-1], f"/sdcard/Android/obb/{PACKAGE}/{OBB}")
        progress = [percent for percent, _ in self.events]
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 100)

    def test_platform_specific_apk_is_accepted_only_on_its_vendor(self):
        path = self.folder / "game.apk"
        path.write_bytes(apk("com.oculus.supportedDevices"))
        with self.assertRaisesRegex(RuntimeError, "Quest 专用"):
            self.run_install(path)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_install(path, "quest"), PACKAGE)

    def test_reject_prepatched_or_native_quest_before_obb_transfer(self):
        path = self.folder / "quest.apk"
        (self.folder / OBB).write_bytes(b"data")
        for libs, error in [(("libfrda.so", "libvrapi.so"), "Frida.*VrApi"),
                            (("libOVRPlugin.so",), "Oculus"),
                            (("libopenxr_loader.so",), "启动入口")]:
            path.write_bytes(apk("com.oculus.supportedDevices"))
            with zipfile.ZipFile(path, "a") as z:
                for lib in libs:
                    z.writestr("lib/arm64-v8a/" + lib, b"test")
            with self.assertRaisesRegex(RuntimeError, error):
                self.run_install(path)
            self.assertFalse(self.calls)

    def test_converted_folder_keeps_quest_data(self):
        branch = self.folder / "Quest"
        branch.mkdir()
        source = branch / "app.apk"
        original = apk("com.oculus.supportedDevices")
        source.write_bytes(original)
        (branch / OBB).write_bytes(b"portable")
        def convert(path, stage, emit, cancelled):
            output = stage / "output.apk"
            output.write_bytes(apk("com.picovr.type"))
            return output
        with patch("openxr_port.convert", convert):
            self.assertEqual(self.run_install(self.folder), PACKAGE)
        self.assertEqual(list(self.pushed.values()), [b"portable"])
        self.assertEqual(source.read_bytes(), original)

    @unittest.skipUnless(os.environ.get("LINKDESK_TEST_RUNTIME"), "需要已打包的运行环境")
    def test_signed_openxr_install(self):
        self.check_openxr(False)
        self.check_openxr(True)

    def check_openxr(self, vr_only):
        self.folder = self.folder / ("vr" if vr_only else "info")
        self.folder.mkdir()
        import openxr_port
        import wireless
        runtime = Path(os.environ["LINKDESK_TEST_RUNTIME"]).resolve()
        sdk = Path(os.environ["ANDROID_HOME"])
        aapt = sdk / "build-tools/36.0.0/aapt2"
        manifest = self.folder / "AndroidManifest.xml"
        manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.example.testvr" android:versionCode="12">
<uses-sdk android:minSdkVersion="29" android:targetSdkVersion="32"/>
<application android:hasCode="false">
<meta-data android:name="com.oculus.supportedDevices" android:value="quest2"/>
<activity android:name="android.app.Activity" android:exported="true">
<intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.INFO"/><category android:name="com.oculus.intent.category.VR"/></intent-filter></activity>
</application></manifest>
''', encoding="utf-8")
        if vr_only:
            manifest.write_text(manifest.read_text().replace('<category android:name="android.intent.category.INFO"/>', ''))
        raw = self.folder / "raw"
        subprocess.run([aapt, "link", "-I", sdk/"platforms/android-36/android.jar",
                        "--manifest", manifest, "-o", raw], check=True)
        with zipfile.ZipFile(raw, "a") as z:
            z.writestr(openxr_port.ARM + "libopenxr_loader.so", b"fixture")
        branch = self.folder / "Quest"
        branch.mkdir()
        source = branch / "test.apk"
        (branch / "main.12.org.example.testvr.obb").write_bytes(b"main")
        with patch.object(openxr_port, "ROOT", runtime), patch.object(wireless, "folder", self.folder):
            openxr_port.sign(raw, source, lambda: False)
            original = source.read_bytes()
            archive = self.folder / "test.zip"
            with zipfile.ZipFile(archive, "w") as z:
                for item in branch.iterdir():
                    z.write(item, "Quest/" + item.name)
            for path in (source, branch, archive):
                self.pushed.clear()
                self.assertEqual(self.run_install(path), "org.example.testvr")
                self.assertEqual(list(self.pushed.values()), [b"main"])
                result = self.folder / "result"
                result.write_bytes(self.installed)
                tree = subprocess.check_output([aapt, "dump", "xmltree", result,
                                                "--file", "AndroidManifest.xml"])
                for marker in (b"pvr.app.type", b"android.intent.category.LAUNCHER",
                               b"com.picovr.intent.category.VR"):
                    self.assertIn(marker, tree)
                self.assertEqual(source.read_bytes(), original)
            sibling = branch / "test.output.apk"
            sibling.write_bytes(self.installed)
            self.pushed.clear()
            packages.install(branch, self.adb, "pico", lambda *_:None, lambda:False, follow=True)
            self.assertEqual(self.installed, sibling.read_bytes())
            self.assertEqual(list(self.pushed.values()), [b"main"])
            with zipfile.ZipFile(source, "a") as z:
                z.writestr("assets/extra", b"tampered")
            self.calls.clear()
            with self.assertRaisesRegex(RuntimeError, "签名校验失败"):
                self.run_install(source)
            self.assertFalse(self.calls)

    def test_follow_partial_result_and_keep_obb(self):
        source = self.folder / "游戏.apk"
        source.write_bytes(apk("com.oculus.supportedDevices", version=12))
        output = self.folder / "游戏.output.apk"
        converted = apk("com.picovr.type", version=12)
        with self.assertRaises(packages.AwaitOutput) as paused:
            packages.install(self.folder, self.adb, "pico", lambda *_:None, lambda:False, follow=True)
        self.assertEqual(paused.exception.output, str(output))
        self.assertFalse(self.calls)
        output.write_bytes(b"PK")
        with patch("packages.time.sleep", lambda _:None), self.assertRaises(packages.AwaitOutput) as again:
            packages.install(self.folder, self.adb, "pico", lambda *_:None, lambda:False, follow=paused.exception.stamp)
        self.assertEqual(again.exception.stamp, paused.exception.stamp)
        self.assertFalse(self.calls)
        steps = iter((b"PK", converted))
        def export(_):
            block = next(steps, None)
            if block:
                (self.folder / OBB).write_bytes(b"assets")
                output.write_bytes(block)
        with patch("packages.time.sleep", export), patch("openxr_port.run") as verify:
            for path in (self.folder, output, source):
                self.pushed.clear()
                packages.install(path, self.adb, "pico", lambda *_:None, lambda:False, follow=paused.exception.stamp if path==self.folder else True)
                self.assertEqual(self.installed, converted)
                self.assertEqual(list(self.pushed.values()), [b"assets"])
            self.assertEqual(verify.call_count, 3)

    def test_standalone_install_uses_verified_snapshot(self):
        output = self.folder / "test.output.apk"
        initial = apk("com.picovr.type", version=12)
        output.write_bytes(initial)
        with patch("openxr_port.run", side_effect=lambda *_:output.write_bytes(b"replaced")):
            packages.install(output, self.adb, "pico", lambda *_:None, lambda:False, follow=True)
        self.assertEqual(self.installed, initial)

    def test_pico_native_is_not_replaced_by_output(self):
        native = apk("com.picovr.type", version=12)
        (self.folder / "test.apk").write_bytes(native)
        (self.folder / "test.output.apk").write_bytes(apk("pvr.app.type", version=12))
        with patch("openxr_port.run", side_effect=AssertionError):
            packages.install(self.folder, self.adb, "pico", lambda *_:None, lambda:False, follow=True)
        self.assertEqual(self.installed, native)

    def test_follow_cancel_and_fail_closed(self):
        source = self.folder / "test.apk"
        source.write_bytes(apk("com.oculus.supportedDevices", version=12))
        output = self.folder / "test.output.apk"
        def follow():
            packages.install(source, self.adb, "pico", lambda *_:None, lambda:self.cancel, follow=True)
        with self.assertRaises(packages.AwaitOutput):
            follow()
        output.write_bytes(b"PK")
        with self.assertRaisesRegex(RuntimeError, "原 APK 已变化"):
            packages.install(source, self.adb, "pico", lambda *_:None, lambda:False, follow="stale")
        with patch("packages.time.sleep", lambda _:setattr(self, "cancel", True)):
            with self.assertRaisesRegex(RuntimeError, "取消"):
                follow()
        self.cancel = False
        with patch("packages.time.sleep", lambda _:None):
            for data, error in ((apk("com.picovr.type", version=13), "版本"),
                                (apk("com.picovr.type", package="org.other.game", version=12), "包名"),
                                (apk("com.oculus.supportedDevices", version=12), "PICO"),
                                (b"PK", "损坏")):
                output.write_bytes(data)
                with self.assertRaisesRegex(RuntimeError, error):
                    follow()
            output.write_bytes(apk("com.picovr.type", version=12))
            with patch("openxr_port.run", side_effect=RuntimeError("签名校验失败")):
                with self.assertRaisesRegex(RuntimeError, "签名"):
                    follow()
        self.assertFalse(self.calls)

    def test_original_preserves_apk_and_adjacent_data(self):
        original = apk("com.oculus.supportedDevices")
        path = self.folder / "test.apk"
        path.write_bytes(original)
        data = self.folder / "Android" / "obb" / PACKAGE
        data.mkdir(parents=True)
        for prefix in ("main", "overflow1", "patch.pakchunk11-Android_ASTC", "patch.pakchunk40optional-Android_ASTC"):
            (data / f"{prefix}.{PACKAGE}.obb").write_bytes(prefix.encode())
        with patch("openxr_port.convert", side_effect=AssertionError):
            self.assertEqual(packages.install(path, self.adb, "pico", lambda *_:None, lambda:False, original=True), PACKAGE)
        self.assertEqual(self.installed, original)
        self.assertEqual(len(self.pushed), 4)
        with self.assertRaisesRegex(RuntimeError, "Quest 专用"):
            self.run_install(path)

    def test_original_zip_with_data(self):
        path = self.folder / "sample.zip"
        original = apk("com.oculus.supportedDevices")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("Quest/app.apk", original)
            z.writestr("Quest/" + PACKAGE + "/" + OBB, b"data")
        packages.install(path, self.adb, "pico", lambda *_:None, lambda:False, original=True)
        self.assertEqual(self.installed, original)
        self.assertEqual(list(self.pushed.values()), [b"data"])

    def test_output_pair_can_share_package_directory(self):
        (self.folder / "app.apk").write_bytes(apk("com.oculus.supportedDevices"))
        pico = apk("com.picovr.type")
        (self.folder / "app.output.apk").write_bytes(pico)
        data = self.folder / PACKAGE
        data.mkdir()
        (data / OBB).write_bytes(b"main")
        (data / f"overflow1.1.{PACKAGE}.obb").write_bytes(b"overflow")
        self.run_install(self.folder)
        self.assertEqual(self.installed, pico)
        self.assertEqual(list(self.pushed.values()), [b"main", b"overflow"])

    def test_package_prefix_is_not_a_chunk(self):
        package = "pakchunkstudio.example.game"
        for kind in ("main", "patch", "overflow1"):
            self.assertEqual(packages._match_obb(f"{kind}.{package}.obb", package).groups(), (kind, None))

    def test_adjacent_directory_symlink_ignored(self):
        path = self.folder / "app.apk"
        path.write_bytes(apk())
        elsewhere = self.folder / "unrelated"
        elsewhere.mkdir()
        (elsewhere / OBB).write_bytes(b"unrelated")
        (self.folder / PACKAGE).symlink_to(elsewhere, target_is_directory=True)
        self.run_install(path)
        self.assertFalse(self.pushed)

    def test_zip_unsafe_path_fails_before_adb(self):
        path = self.folder / "game.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("game.apk", apk())
            archive.writestr("../" + OBB, "data")
        with self.assertRaisesRegex(RuntimeError, "不安全"):
            self.run_install(path)
        self.assertEqual(self.calls, [])

    def test_unrelated_obb_fails_before_adb(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / "main.12.org.example.other.obb").write_bytes(b"data")
        with self.assertRaisesRegex(RuntimeError, "不一致"):
            self.run_install(self.folder)
        self.assertEqual(self.calls, [])

    def test_shared_obb_with_no_platform_assignment_fails_before_adb(self):
        pico = self.folder / "Game-Pico.apk"
        pico.write_bytes(apk("com.picovr.type"))
        (self.folder / "Game-Quest.apk").write_bytes(apk("com.oculus.supportedDevices"))
        (self.folder / OBB).write_bytes(b"unknown edition")
        for path in (self.folder, pico):
            with self.subTest(path=path):
                with self.assertRaisesRegex(RuntimeError, "无法确认 OBB"):
                    self.run_install(path)
        self.assertEqual(self.calls, [])

    def test_unverified_obb_cleans_staging_without_installing(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / OBB).write_bytes(b"data")
        self.damaged = True
        with self.assertRaisesRegex(RuntimeError, "校验失败"):
            self.run_install(self.folder)
        self.assertNotIn("install", [call[0] for call in self.calls])
        self.assertEqual(self.calls[-1][:3], ("shell", "rm", "-f"))
        self.assertEqual(self.calls[-1][3], next(iter(self.pushed)))

    def test_cancellation_during_push_cleans_staging(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / OBB).write_bytes(b"data")
        self.cancel_on_push = True
        with self.assertRaisesRegex(RuntimeError, "取消"):
            self.run_install(self.folder)
        self.assertEqual(self.calls[-1][:3], ("shell", "rm", "-f"))
        self.assertNotIn("install", [call[0] for call in self.calls])

    def test_resume_only_matching_staged_files(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / OBB).write_bytes(b"main")
        (self.folder / OBB.replace("main.", "patch.")).write_bytes(b"next")
        prefix = "/sdcard/Android/obb/" + PACKAGE + "/.linkdesk-"
        good, stale = [prefix + x * 32 + ".tmp" for x in "ab"]
        self.pushed.update({good:b"main", stale:b"oops"})
        def resume(*args, **kwargs):
            if args[1].startswith("if [ -d "):
                return f"4 {good}\n4 {stale}\n4 {good}\n4 /other/unknown.tmp"
            return self.adb(*args, **kwargs)
        packages.install(self.folder, resume, "pico", lambda *_:None, lambda:False)
        self.assertEqual(len([x for x in self.calls if x[0]=="push"]), 1)
        moved = [x[-2] for x in self.calls if x[:2]==("shell","mv")]
        self.assertIn(good, moved)
        self.assertNotIn(stale, moved)
        self.assertEqual(len(moved), 2)

    def test_partial_file_only_reclaims_its_own_space(self):
        (self.folder / "game.apk").write_bytes(apk())
        data = b"x" * 4096
        (self.folder / OBB).write_bytes(data)
        remote = packages._staging_path(f"/sdcard/Android/obb/{PACKAGE}", OBB, hashlib.sha256(data).hexdigest())
        def resume(*args, **kwargs):
            if args[1].startswith("if [ -d "):
                return f"3072 {remote}"
            if args[1] == "df":
                return "Filesystem 1K-blocks Used Available\n/dev/fuse 20 17 3"
            return self.adb(*args, **kwargs)
        packages.install(self.folder, resume, "pico", lambda *_:None, lambda:False)
        self.assertEqual(self.pushed, {remote:data})

    def test_full_length_corrupt_staging_is_rewritten(self):
        (self.folder / "game.apk").write_bytes(apk())
        data = b"x" * 4096
        (self.folder / OBB).write_bytes(data)
        remote = packages._staging_path(f"/sdcard/Android/obb/{PACKAGE}", OBB, hashlib.sha256(data).hexdigest())
        self.pushed[remote] = b"y" * len(data)
        self.full = True
        def resume(*args, **kwargs):
            if args[1].startswith("if [ -d "):
                return f"4096 {remote}"
            return self.adb(*args, **kwargs)
        packages.install(self.folder, resume, "pico", lambda *_:None, lambda:False)
        self.assertEqual(self.pushed[remote], data)
        self.assertEqual(sum(x[0]=="push" for x in self.calls), 1)

    def test_resume_final_file_without_moving_or_reuploading(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / OBB).write_bytes(b"main")
        final = f"/sdcard/Android/obb/{PACKAGE}/{OBB}"
        self.pushed[final] = b"main"
        self.full = True
        def resume(*args, **kwargs):
            if args[1].startswith("if [ -d "):
                return f"4 {final}"
            return self.adb(*args, **kwargs)
        packages.install(self.folder, resume, "pico", lambda *_:None, lambda:False)
        self.assertFalse(any(x[0]=="push" or x[:2]==("shell","mv") for x in self.calls))

    def test_interruption_preserves_verified_files(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / OBB).write_bytes(b"main")
        (self.folder / OBB.replace("main.", "patch.")).write_bytes(b"next")
        def interrupt(*args, **kwargs):
            if args[0]=="push" and self.pushed:
                raise RuntimeError("ADB 连接中断")
            return self.adb(*args, **kwargs)
        with self.assertRaisesRegex(RuntimeError, "1/2"):
            packages.install(self.folder, interrupt, "pico", lambda *_:None, lambda:False)
        self.assertNotIn(next(iter(self.pushed)), self.calls[-1])
        self.assertNotIn("install", [x[0] for x in self.calls])

    def test_storage_failure_and_partial_completion_are_reported(self):
        (self.folder / "game.apk").write_bytes(apk())
        (self.folder / OBB).write_bytes(b"data")
        self.full = True
        with self.assertRaisesRegex(RuntimeError, "空间不足"):
            self.run_install(self.folder)
        self.assertEqual(self.calls[-1], ("shell", "df", "-k", "/sdcard"))
        self.assertFalse(self.pushed)
        self.full = False
        self.move_fails = True
        with self.assertRaisesRegex(RuntimeError, "APK 已安装"):
            self.run_install(self.folder)
        self.assertEqual(self.calls[-1][:2], ("shell", "mv"))
        self.assertLess(self.events[-1][0], 100)


if __name__ == "__main__":
    unittest.main()

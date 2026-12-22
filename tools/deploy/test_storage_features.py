import base64
import os
import sys
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("FORGE_ROOT", os.getcwd())
import desk
import device_files


class StorageFeatures(unittest.TestCase):
    def test_storage_targets_only_reports_writable_mounts(self):
        adb = Mock(return_value="/storage/1234-ABCD\t/storage/1234-ABCD\n/storage/emulated\t/storage/emulated\n")
        with patch.object(desk, "bind", return_value=("token", "pico", adb)):
            result = desk.storage_targets("token")
        self.assertEqual([item["id"] for item in result["targets"]], ["internal", "tf-1234-ABCD"])
        self.assertEqual(result["targets"][1]["root"], "/storage/1234-ABCD")
        self.assertTrue(adb.call_args.kwargs["verify"])
        probe = adb.call_args_list[0].args
        self.assertEqual(len(probe), 2)
        self.assertTrue(probe[1].startswith("for d in /storage/"))

    def test_storage_names_use_mount_type_instead_of_volume_label(self):
        mounts = "/storage/1234-ABCD\t/storage/1234-ABCD\n/storage/5678-AABB\t/storage/5678-AABB\n"
        adb = Mock(side_effect=[mounts, "public:8,1 mounted 1234-ABCD\npublic:179,65 mounted 5678-AABB\n"])
        with patch.object(desk, "bind", return_value=("token", "pico", adb)):
            targets = desk.storage_targets("token")["targets"]
        self.assertEqual([item["name"] for item in targets], ["内部存储", "移动硬盘", "存储卡"])
        self.assertEqual([item["kind"] for item in targets], ["internal", "otg", "tf"])

    def test_external_file_operation_uses_enumerated_root(self):
        adb = Mock(return_value="")
        with patch.object(desk, "bind", return_value=("token", "pico", adb)), \
             patch.object(desk, "_storage_rows", return_value=[("/storage/AB", "/storage/AB", "tf")]), \
             patch.object(device_files, "run", return_value={}) as run:
            desk.files("token", "list", "", storage="tf-AB")
        self.assertEqual(run.call_args.args[-1], "/storage/AB")

    def test_clipboard_read_does_not_log_content(self):
        adb = Mock(return_value='ClipboardData { text="机\n器" }')
        with patch.object(desk, "bind", return_value=("token", "pico", adb)):
            self.assertEqual(desk.clipboard_read("token"), {"text": "机\n器"})

    def test_qr_returns_app_function_jpeg_base64(self):
        jpeg = b"\xff\xd8\xff\xe0private-qr"
        listings = iter(("Screenshot_old.jpeg\n",
                         "Screenshot_old.jpeg\nScreenshot_2026.12.20-12.34.45.jpeg\n",
                         "Screenshot_old.jpeg\nScreenshot_2026.12.20-12.34.45.jpeg\n"))

        def invoke(*args, **kwargs):
            if args[:3] == ("shell", "ls", "-1"):
                return next(listings)
            if args[:3] == ("shell", "stat", "-c"):
                return "42"
            if args[:2] == ("exec-out", "cat"):
                return jpeg
            if args[:2] == ("shell", "cmd"):
                return '{"androidAppfunctionsReturnValue":[{"success":[true],"code":[0]}]}'
            return ""

        adb = Mock(side_effect=invoke)
        with patch.object(desk, "bind", return_value=("token", "pico", adb)):
            result = desk.qr("token")
        self.assertEqual(base64.b64decode(result["image"]), jpeg)
        self.assertNotIn("private-qr", result["image"])

    def test_qr_falls_back_to_legacy_png(self):
        png = b"\x89PNG\r\n\x1a\nprivate-qr"

        def invoke(*args, **kwargs):
            if args[:3] == ("shell", "ls", "-1"):
                raise RuntimeError("旧版系统没有截图 App Function")
            return png

        adb = Mock(side_effect=invoke)
        with patch.object(desk, "bind", return_value=("token", "pico", adb)):
            result = desk.qr("token")
        self.assertEqual(base64.b64decode(result["image"]), png)

    def test_app_function_failure_cleans_new_remote_capture(self):
        listings = iter(("Screenshot_old.jpeg\n", "Screenshot_old.jpeg\nScreenshot_2026.jpeg\n"))
        calls = []

        def invoke(*args, **kwargs):
            calls.append((args, kwargs))
            if args[:3] == ("shell", "ls", "-1"):
                return next(listings)
            if args[:2] == ("shell", "cmd"):
                return '{"androidAppfunctionsReturnValue":[{"success":[false],"code":[1]}]}'
            return ""

        with self.assertRaises(RuntimeError):
            desk._app_function_screenshot(Mock(side_effect=invoke))
        self.assertTrue(any(args[:3] == ("shell", "rm", "-f") for args, _ in calls))
        self.assertEqual(calls[0][0][:4], ("shell", "cmd", "power", "wakeup"))

    def test_storage_root_is_passed_without_shell_interpretation(self):
        adb = Mock(return_value="")
        device_files.run(adb, "list", "", storage="/storage/AB-CD")
        command = adb.call_args.args[2]
        self.assertIn('storage=$5', command)
        self.assertNotIn(";", command.split("storage=$5", 1)[1].split("root=$PWD", 1)[0])


if __name__ == "__main__":
    unittest.main()

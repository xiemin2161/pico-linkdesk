"""Offline tests of PICO wireless enrollment and connection workflows."""
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[3]
with patch.dict(os.environ, {"FORGE_ROOT": str(ROOT)}):
    spec = importlib.util.spec_from_file_location("wireless_backend", ROOT / "tools/deploy/wireless.py")
    wireless = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wireless)

TOKEN = hashlib.sha256(b"test-serial").hexdigest()
IP = "192.168.1.8"
ENDPOINT = IP + ":5555"


class WirelessTests(unittest.TestCase):
    def setUp(self):
        self.records = {}
        self.usb = False
        self.online = False
        self.usb_marker = True
        self.mixed_markers = False
        self.usb_count = 1
        self.serial = "test-serial"
        self.remote_serial = "test-serial"
        self.model = "PICO 4"
        self.manufacturer = "Pico"
        self.tcp_port = "-1"
        self.commands = []

    def adb(self, *args):
        self.commands.append(args)
        if args == ("devices", "-l"):
            devices = ["List of devices attached"]
            if self.usb:
                for i in range(self.usb_count):
                    marker = " usb:1" if self.usb_marker and (not self.mixed_markers or i == 0) else ""
                    devices.append(f"usb-device{i} device{marker} model:PICO_4")
            if self.online:
                devices.append(f"{ENDPOINT} device model:PICO_4")
            return "\n".join(devices)
        if args == ("-d", "get-serialno"):
            if self.usb_count > 1:
                raise subprocess.CalledProcessError(1, args)
            return "usb-device0"
        if args[0] == "connect":
            self.online = True
            return "connected"
        if args[0] == "disconnect":
            self.online = False
            return "disconnected"
        if args[2] == "tcpip":
            self.tcp_port = args[3]
            return "restarting"
        if args[2] == "usb":
            self.tcp_port = "-1"
            self.online = False
            return "restarting"
        command = args[3:]
        props = {"ro.serialno": self.remote_serial if args[1] == ENDPOINT else self.serial,
                 "ro.product.model": self.model, "ro.product.manufacturer": self.manufacturer,
                 "ro.product.brand": self.manufacturer, "ro.adb.secure": "1",
                 "service.adb.tcp.port": self.tcp_port}
        if command[:1] == ("getprop",):
            return props[command[1]]
        if command == ("ip", "-4", "-o", "addr", "show", "wlan0"):
            return f"2: wlan0 inet {IP}/24"
        raise AssertionError(f"Unexpected adb command: {args}")

    def save(self, records, token, ip, model):
        records.pop(token, None)
        records[token] = [ip, model]
        self.records = records.copy()

    def run_mode(self, mode, ip=None, windows=False):
        with patch.object(wireless, "windows", windows), \
             patch.object(wireless, "read_records", side_effect=lambda: self.records.copy()), \
             patch.object(wireless, "save", side_effect=self.save), \
             patch.object(wireless, "adb", side_effect=self.adb), \
             patch.object(wireless.time, "sleep"), \
             patch.object(wireless.cache.__class__, "exists", return_value=False):
            return wireless.run(mode, ip)

    def enrolled(self):
        self.records[TOKEN] = [IP, "PICO 4"]

    def test_usb_enrollment_enables_and_verifies_wireless(self):
        self.usb = True
        self.run_mode("on")
        self.assertEqual(self.records[TOKEN], [IP, "PICO 4"])
        self.assertTrue(self.online)
        self.assertIn(("-s", "usb-device0", "tcpip", "5555"), self.commands)
        self.assertIn(("-s", ENDPOINT, "shell", "getprop", "ro.serialno"), self.commands)

    def test_unknown_usb_cannot_be_registered_by_connect(self):
        self.usb = True
        with self.assertRaisesRegex(RuntimeError, "登记"):
            self.run_mode("connect")
        self.assertEqual(self.records, {})
        self.assertFalse(any(c[0] == "connect" for c in self.commands))

    def test_enrollment_preserves_other_records(self):
        self.records["previous"] = ["10.0.0.1", "PICO 4"]
        self.usb = True
        self.run_mode("on")
        self.assertEqual(set(self.records), {"previous", TOKEN})

    def test_reconnect_verifies_identity(self):
        self.enrolled()
        self.run_mode("connect")
        self.assertTrue(self.online)
        self.assertIn(("-s", ENDPOINT, "shell", "getprop", "ro.serialno"), self.commands)

    def test_wrong_wireless_identity_disconnects_new_connection(self):
        self.enrolled()
        self.remote_serial = "other-serial"
        with self.assertRaisesRegex(RuntimeError, "不符"):
            self.run_mode("connect")
        self.assertFalse(self.online)
        self.assertIn(("disconnect", ENDPOINT), self.commands)

    def test_disconnect_keeps_wireless_mode_enabled(self):
        self.enrolled()
        self.online = True
        self.tcp_port = "5555"
        self.run_mode("disconnect")
        self.assertFalse(self.online)
        self.assertEqual(self.tcp_port, "5555")

    def test_off_checks_usb_listener_is_closed(self):
        self.enrolled()
        self.usb = True
        self.tcp_port = "5555"
        self.run_mode("off")
        self.assertEqual(self.tcp_port, "-1")
        self.assertIn(("-s", "usb-device0", "shell", "getprop", "service.adb.tcp.port"), self.commands)

    def test_windows_finds_usb_without_usb_marker(self):
        self.usb = True
        self.usb_marker = False
        self.run_mode("on", windows=True)
        self.assertIn(("-d", "get-serialno"), self.commands)
        self.assertIn(TOKEN, self.records)

    def test_windows_multiple_unmarked_usb_are_rejected(self):
        self.usb = True
        self.usb_count = 2
        self.usb_marker = False
        with self.assertRaisesRegex(RuntimeError, "一台"):
            self.run_mode("on", windows=True)
        self.assertEqual(self.records, {})

    def test_multiple_marked_usb_are_rejected(self):
        self.usb = True
        self.usb_count = 2
        with self.assertRaisesRegex(RuntimeError, "USB"):
            self.run_mode("on")
        self.assertEqual(self.records, {})

    def test_non_pico_device_is_rejected(self):
        self.usb = True
        self.manufacturer = "Other"
        with self.assertRaisesRegex(RuntimeError, "PICO"):
            self.run_mode("on")
        self.assertEqual(self.records, {})

    def test_b3110_still_requires_pico_manufacturer_or_brand(self):
        self.usb = True
        self.model = "B3110"
        self.manufacturer = "Other"
        with self.assertRaisesRegex(RuntimeError, "PICO"):
            self.run_mode("on")
        self.assertEqual(self.records, {})

    def test_windows_rejects_mixed_marked_and_unmarked_usb(self):
        self.usb = True
        self.usb_count = 2
        self.mixed_markers = True
        with self.assertRaisesRegex(RuntimeError, "一台"):
            self.run_mode("on", windows=True)
        self.assertIn(("-d", "get-serialno"), self.commands)
        self.assertEqual(self.records, {})

    def test_reads_legacy_single_device_record(self):
        cache = Mock()
        cache.exists.return_value = True
        cache.read_text.return_value = f"{TOKEN} {IP}\n"
        with patch.object(wireless, "cache", cache):
            self.assertEqual(wireless.read_records(), {TOKEN: [IP, "B3110"]})
        cache.read_text.assert_called_once_with(encoding="utf-8")

    def test_known_image_mappings_have_existing_assets(self):
        cases = {"B3110": ("PICO Space Pro", "space-pro.png"),
                 "PICO 4 Ultra": ("PICO 4 Ultra", "ultra.png"),
                 "PICO 4": ("PICO 4", "four.png"),
                 "A8110": ("PICO 4", "four.png"),
                 "A8G10": ("PICO 4", "four.png")}
        for model, expected in cases.items():
            with self.subTest(model=model):
                self.assertEqual(wireless.display(model), expected)
                self.assertTrue((ROOT / "tools/wireless/images" / expected[1]).is_file())
        self.assertEqual(wireless.display("PICO unknown"), ("PICO unknown", ""))


if __name__ == "__main__":
    unittest.main()

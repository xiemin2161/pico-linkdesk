"""Offline tests of PICO wireless enrollment and connection workflows."""
import hashlib
import io
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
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
        self.alternate_devices = []
        self.usb_port = 17483
        self.routed = []
        self.preferred = "auto"
        self.wlan_available = True
        self.live_ip = IP

    def adb(self, *args):
        if args[0] == "-P":
            self.routed.append(args)
            args = args[2:]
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
        if args[0] == "mdns":
            return getattr(self, "services", "")
        if args[0] == "connect":
            if getattr(self, "refused", False):
                return "Connection refused"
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
            if not self.wlan_available:
                raise subprocess.CalledProcessError(1, args)
            return f"2: wlan0 inet {self.live_ip}/24"
        raise AssertionError(f"Unexpected adb command: {args}")

    def save(self, records, token, ip, model):
        records.pop(token, None)
        records[token] = [ip, model]
        self.records = records.copy()

    def run_mode(self, mode, ip=None, windows=False):
        routes = {}
        if self.alternate_devices:
            routes[16227] = [[ENDPOINT, "device"]] if self.online else []
            routes[self.usb_port] = [[serial, "device"] + (["usb:1"] if self.usb_marker else [])
                                     for serial in self.alternate_devices]
        with patch.object(wireless, "windows", windows), \
             patch.object(wireless, "connection_mode", return_value=self.preferred), \
             patch.object(wireless, "read_records", side_effect=lambda: self.records.copy()), \
             patch.object(wireless, "save", side_effect=self.save), \
             patch.object(wireless, "adb", side_effect=self.adb), \
             patch.object(wireless, "local_servers", return_value=list(routes)), patch.object(wireless, "server_devices", side_effect=routes.get), \
             patch.object(wireless.time, "sleep"), \
             patch.object(wireless.cache.__class__, "exists", return_value=False):
            return wireless.run(mode, ip)

    def enrolled(self):
        self.records[TOKEN] = [IP, "PICO 4"]

    def test_reboot_refusal_preserves_pairing_and_recovers_with_usb(self):
        self.enrolled()
        self.refused = True
        with self.assertRaisesRegex(RuntimeError, "拒绝连接.*USB"):
            self.run_mode("connect")
        self.assertIn(TOKEN, self.records)
        self.refused = False
        self.usb = True
        self.run_mode("on")
        self.assertTrue(self.run_mode("status")["online"])

    def test_rediscover_changed_address(self):
        self.records[TOKEN] = ["192.168.1.22", self.model]
        self.services = "adb-test-serial-abc _adb._tcp " + ENDPOINT
        self.run_mode("connect")
        self.assertEqual(self.records[TOKEN][0], IP)
        self.records[TOKEN][0] = "192.168.1.32"
        self.assertTrue(self.run_mode("status")["online"])
        self.assertEqual(self.records[TOKEN][0], IP)

    def test_quest_usb_target_without_wireless(self):
        self.manufacturer, self.model, self.usb = "Oculus", "Quest 3", True
        self.assertEqual(self.run_mode("status")["vendor"], "quest")
        self.assertEqual(self.run_mode("target"), (TOKEN, self.model, None, "usb-device0"))

    def test_preference_persists_without_accessing_adb(self):
        work = Path(os.environ.get("LINKDESK_TEST_WORK", ROOT / ".codex" / "work" / "test-wireless"))
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temporary, \
             patch.object(wireless, "folder", Path(temporary)), \
             patch.object(wireless, "local_servers") as servers, \
             patch.object(wireless, "adb") as adb:
            self.assertEqual(wireless.connection_mode(), "auto")
            wireless.run("prefer-usb")
            self.assertEqual(wireless.connection_mode(), "usb")
            wireless.run("prefer-wifi")
            self.assertEqual(wireless.connection_mode(), "wifi")
            adb.assert_not_called()
            servers.assert_not_called()

    def test_both_transports_use_selected_server_on_mac_and_windows(self):
        self.enrolled()
        self.online = True
        self.alternate_devices = ["usb-device0"]
        for windows in (False, True):
            for mode, server, target in (("auto", self.usb_port, "usb-device0"),
                                         ("usb", self.usb_port, "usb-device0"),
                                         ("wifi", 16227, ENDPOINT)):
                with self.subTest(windows=windows, mode=mode):
                    self.preferred = mode
                    status = self.run_mode("status", windows=windows)
                    self.assertEqual((status["mode"], status["token"]), (mode, TOKEN))
                    self.assertTrue(status["usb"] and status["online"])
                    self.assertEqual(self.run_mode("target", windows=windows),
                                     (TOKEN, self.model, server, target))
        self.assertFalse(any(c[0] in ("connect", "disconnect") or "tcpip" in c for c in self.commands))

    def test_selected_usb_needs_no_wireless_enrollment_or_network(self):
        self.preferred = "usb"
        self.usb = True
        self.wlan_available = False
        status = self.run_mode("status")
        self.assertEqual((status["token"], status["mode"]), (TOKEN, "usb"))
        self.assertFalse(status["online"] or status["enrolled"])
        self.assertEqual(self.run_mode("target"), (TOKEN, self.model, None, "usb-device0"))

    def test_missing_preferred_transport_never_falls_back(self):
        self.enrolled()
        for preferred, usb, wifi in (("usb", False, True), ("wifi", True, False)):
            with self.subTest(preferred=preferred):
                self.preferred, self.usb, self.online = preferred, usb, wifi
                status = self.run_mode("status")
                self.assertEqual((status["token"], status["usb"], status["online"]), ("", usb, wifi))
                with self.assertRaisesRegex(RuntimeError, "USB" if preferred == "usb" else "无线"):
                    self.run_mode("target")

    def test_enabling_wireless_over_usb_respects_preferred_wifi_target(self):
        self.preferred = "wifi"
        self.usb = True
        status = self.run_mode("status")
        self.assertTrue(status["usb"] and status["live"])
        self.assertEqual((status["token"], status["endpoint"]), ("", ENDPOINT))
        self.run_mode("on")
        self.assertEqual(self.run_mode("target"), (TOKEN, self.model, None, ENDPOINT))
        self.assertEqual(self.run_mode("status")["mode"], "wifi")

    def test_wifi_preference_cannot_select_wireless_device_other_than_current_usb(self):
        self.enrolled()
        before = self.records.copy()
        self.preferred = "wifi"
        self.usb = self.online = True
        self.serial = "new-usb-headset"
        self.live_ip = "192.168.1.44"
        for windows in (False, True):
            with self.subTest(windows=windows):
                status = self.run_mode("status", windows=windows)
                self.assertEqual((status["token"], status["endpoint"]), ("", self.live_ip + ":5555"))
                self.assertTrue(status["live"] and status["usb"])
                self.assertFalse(status["online"] or status["enrolled"])
                with self.assertRaisesRegex(RuntimeError, "验证头显的无线"):
                    self.run_mode("target", windows=windows)
        self.assertEqual(self.records, before)
        self.assertFalse(any(c[0] in ("connect", "disconnect") or "tcpip" in c for c in self.commands))

    def test_unverified_wireless_does_not_block_selected_usb(self):
        self.enrolled()
        self.preferred = "usb"
        self.usb = self.online = True
        self.remote_serial = "other-serial"
        self.assertEqual(self.run_mode("status")["token"], TOKEN)
        self.assertFalse(self.run_mode("status")["online"])
        self.assertEqual(self.run_mode("target"), (TOKEN, self.model, None, "usb-device0"))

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

    def test_windows_server_discovery_hides_powershell_window(self):
        with patch.object(subprocess, "run", return_value=Mock(stdout="32991\n18603\n")) as run:
            self.assertEqual(set(wireless.windows_servers()), {32991, 18603})
        kwargs = run.call_args.kwargs
        self.assertTrue(kwargs.get("capture_output"))
        self.assertTrue(kwargs.get("text"))
        self.assertTrue(kwargs.get("check"))
        self.assertEqual(kwargs.get("creationflags"), 0x08000000)

    def test_windows_server_discovery_failure_degrades_to_default(self):
        for error in (OSError("unavailable"), subprocess.CalledProcessError(1, "powershell"),
                      subprocess.TimeoutExpired("powershell", 3)):
            with self.subTest(error=type(error).__name__), \
                 patch.object(subprocess, "run", side_effect=error):
                self.assertEqual(wireless.windows_servers(), [])

    def test_windows_local_server_discovery_uses_windows_provider(self):
        with patch.object(wireless, "windows", True), \
             patch.object(wireless, "windows_servers", return_value=[24680]) as provider:
            self.assertEqual(wireless.local_servers(), [24680])
            provider.assert_called_once_with()

    def test_windows_dynamic_unmarked_usb_and_wifi_route_separately(self):
        self.enrolled()
        self.online = True
        self.usb_marker = False
        self.alternate_devices = ["usb-device0"]
        for self.usb_port in (18713, 34001, 59001):
            self.routed.clear()
            result = self.run_mode("status", windows=True)
            self.assertTrue(result["usb"] and result["online"])
            self.assertIn(("-P", str(self.usb_port), "-d", "get-serialno"), self.routed)
            self.assertIn(("-P", str(self.usb_port), "-s", "usb-device0", "shell", "getprop", "ro.serialno"), self.routed)
            self.assertIn(("-P", "16227", "-s", ENDPOINT, "shell", "getprop", "ro.serialno"), self.routed)

    def test_windows_dynamic_wrong_wireless_device_is_rejected(self):
        self.enrolled()
        self.online = True
        self.usb_marker = False
        self.alternate_devices = ["usb-device0"]
        self.remote_serial = "other-serial"
        with self.assertRaisesRegex(RuntimeError, "其他设备|不符"):
            self.run_mode("on", windows=True)
        self.assertFalse(any(c[0] in ("connect", "disconnect") or "tcpip" in c for c in self.commands))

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

    def test_mac_alternate_usb_and_wireless_are_same_device(self):
        self.enrolled()
        self.online = True
        self.alternate_devices = ["usb-device0"]
        result = self.run_mode("status")
        self.assertTrue(result["usb"])
        self.assertTrue(result["online"])
        self.assertIn(("-s", "usb-device0", "shell", "getprop", "ro.serialno"), self.commands)
        self.assertIn(("-s", ENDPOINT, "shell", "getprop", "ro.serialno"), self.commands)

    def test_mac_alternate_usb_and_wireless_mismatch_is_rejected(self):
        self.enrolled()
        self.online = True
        self.alternate_devices = ["usb-device0"]
        self.remote_serial = "other-serial"
        with self.assertRaisesRegex(RuntimeError, "其他设备|不符"):
            self.run_mode("on")
        self.assertFalse(any(c[0] in ("connect", "disconnect") or "tcpip" in c for c in self.commands))

    def test_mac_unmarked_usb_uses_direct_usb_selector(self):
        self.usb = True
        self.usb_marker = False
        self.assertTrue(self.run_mode("status")["usb"])
        self.assertIn(("-d", "get-serialno"), self.commands)

    def test_usb_server_can_move_while_wifi_stays_on_another_port(self):
        self.enrolled()
        self.online = True
        self.alternate_devices = ["usb-device0"]
        for self.usb_port in (18603, 32991, 58712):
            self.routed.clear()
            self.assertTrue(self.run_mode("status")["online"])
            self.assertEqual({cmd[1] for cmd in self.routed if cmd[3] == "usb-device0"}, {str(self.usb_port)})
            self.assertEqual({cmd[1] for cmd in self.routed if cmd[3] == ENDPOINT}, {"16227"})

    def test_only_local_adb_listeners_are_considered(self):
        output = "p231\ncadb\nn127.0.0.1:39000\nn127.0.0.1:39876\nn*:32100\nn127.0.0.1:39000\n"
        with patch.object(wireless.sys, "platform", "darwin"), patch.object(subprocess, "run", side_effect=[Mock(stdout=output), Mock(stdout="231 adb -L tcp:39000 fork-server server")]), patch.object(wireless.os, "getuid", return_value=42, create=True):
            self.assertEqual(wireless.local_servers(), [39000])

    def test_mac_alternate_usb_can_enable_wireless(self):
        self.alternate_devices = ["usb-device0"]
        self.run_mode("on")
        self.assertIn(TOKEN, self.records)
        self.assertIn(("-s", "usb-device0", "tcpip", "5555"), self.commands)

    def test_mac_rejects_mixed_usb_markers(self):
        self.usb = True
        self.usb_count = 2
        self.mixed_markers = True
        with self.assertRaisesRegex(RuntimeError, "一台"):
            self.run_mode("on")

    def test_adb_discovery_rejects_bad_or_truncated_responses(self):
        row = b"test-device device usb:1\n"
        header = b"OKAY%04x" % len(row)
        for reply, expected in [(header + row, [["test-device", "device", "usb:1"]]),
                                (header + row[:-1], None), (b"FAIL", None), (b"OKAY0000", [])]:
            with patch.object(wireless.socket, "create_connection") as connect:
                sock = connect.return_value.__enter__.return_value
                sock.makefile.return_value = io.BytesIO(reply)
                self.assertEqual(wireless.server_devices(28761), expected)
                sock.sendall.assert_called_once_with(b"000ehost:devices-l")
        with patch.object(wireless.socket, "create_connection", side_effect=TimeoutError):
            self.assertIsNone(wireless.server_devices(28761))

    def test_dynamic_connect_and_disconnect(self):
        self.enrolled()
        self.alternate_devices = ["usb-device0"]
        self.run_mode("connect")
        self.assertIn(("-P", str(self.usb_port), "connect", ENDPOINT), self.routed)
        self.run_mode("disconnect")
        self.assertIn(("-P", "16227", "disconnect", ENDPOINT), self.routed)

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

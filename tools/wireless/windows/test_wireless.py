"""Offline tests of PICO wireless enrollment and connection workflows."""
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[3]
with patch.dict(os.environ, {"FORGE_ROOT": str(ROOT)}), \
     patch.object(sys, "path", [str(ROOT / "tools/deploy"), *sys.path]):
    spec = importlib.util.spec_from_file_location("wireless_backend", ROOT / "tools/deploy/wireless.py")
    wireless = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wireless)

REAL_PAIRING_STATUS = wireless.pairing_status
TOKEN = hashlib.sha256(b"test-serial").hexdigest()
IP = "192.168.1.8"
ENDPOINT = IP + ":5555"


class WirelessTests(unittest.TestCase):
    def test_passive_usb_removal_is_a_completed_check(self):
        for online in (True, False):
            steps = wireless.connection_log(False, "未检测到 USB 头显。", online)
            self.assertEqual([s["code"] for s in steps], [
                "USB_ABSENT", "WIFI_CONNECTED" if online else "WIFI_DISCONNECTED", "CONNECTION_CHECKED"])
            self.assertTrue(all(s["state"] == "succeeded" and not s["action"] for s in steps))
        self.assertEqual(wireless.usb_diagnostic("未检测到 USB 头显。")[0], "USB_NOT_FOUND")
        self.assertEqual(wireless.connection_log(True, "", False)[0]["code"], "USB_CONNECTED")

    def test_passive_usb_errors_keep_remediation_even_when_wifi_works(self):
        for hint, code in [("尚未授权", "USB_UNAUTHORIZED"), ("当前离线", "USB_OFFLINE"),
                           (wireless.MULTIPLE_USB_HEADSETS, "MULTIPLE_USB_HEADSETS"),
                           ("无法确认是否只有一台", "USB_SELECTION_UNCERTAIN"), ("查询失败", "USB_QUERY_FAILED")]:
            first, wifi, last = wireless.connection_log(False, hint, True)
            self.assertEqual((first["code"], wifi["code"], last["state"]), (code, "WIFI_CONNECTED", "failed"))
            self.assertTrue(first["action"])

    def setUp(self):
        self.enterContext(patch.object(wireless, "paired_peer", return_value={"headsetToken": TOKEN, "token": "b"*64}))
        self.enterContext(patch.object(wireless, "pairing_status", return_value=1))
        self.records = {}
        self.usb = False
        self.online = False
        self.usb_marker = True
        self.usb_state = "device"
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
        self.network_target = ENDPOINT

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
                    devices.append(f"usb-device{i} {self.usb_state}{marker} model:PICO_4")
            if self.online:
                devices.append(f"{self.network_target} device model:PICO_4")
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
        if args[2:] == ("shell", "settings", "get", "global", "adb_wifi_enabled"):
            return getattr(self, "wifi_setting", "0")
        if args[2:] == ("shell", "settings", "put", "global", "adb_wifi_enabled", "0"):
            self.wifi_setting = "0"
            return ""
        if args[2] == "install":
            return "Success"
        if args[2] == "tcpip":
            self.tcp_port = args[3]
            return "restarting"
        if args[2] == "usb":
            self.tcp_port = "-1"
            self.online = False
            return "restarting"
        command = args[3:]
        props = {"ro.serialno": self.remote_serial if args[1] == self.network_target else self.serial,
                 "ro.product.model": self.model, "ro.product.manufacturer": self.manufacturer,
                 "ro.product.brand": self.manufacturer, "ro.adb.secure": "1",
                 "service.adb.tcp.port": self.tcp_port, "ro.build.version.sdk": "29",
                 "service.adb.tls.port": getattr(self, "tls_port", "")}
        if command == (wireless.IDENTITY_COMMAND,):
            return "\n".join([props[part.split()[1]] for part in command[0].split("; ")[:-1]] + ["END"])
        if command == (wireless.SPACE_PRO_IDENTITY_COMMAND,):
            return "\n".join(("BEGIN", self.model, self.manufacturer, self.manufacturer, "1", "END"))
        if command[:1] == ("getprop",):
            return props[command[1]]
        if command[:2] == ("am", "start"):
            return "Status: ok"
        if command == ("pm", "list", "packages", wireless.COMPANION_PACKAGE):
            return ""
        if command == ("ip", "-4", "-o", "addr", "show", "wlan0"):
            if not self.wlan_available:
                raise subprocess.CalledProcessError(1, args)
            return f"2: wlan0 inet {self.live_ip}/24"
        raise AssertionError(f"Unexpected adb command: {args}")

    def save(self, records, token, ip, model):
        records.pop(token, None)
        records[token] = [ip, model]
        self.records = records.copy()

    def run_mode(self, mode, ip=None, windows=False, *, live_assistant=False):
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
            return wireless.run(mode, ip, authenticated_peer=wireless.paired_peer() if live_assistant else None)

    def enrolled(self):
        self.records[TOKEN] = [IP, "PICO 4"]

    def test_saved_pair_without_live_confirmation_does_not_reconnect(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True, tls_endpoint=ENDPOINT)
        self.services = "adb-test-serial _adb._tcp " + ENDPOINT
        status = self.run_mode("status")
        self.assertFalse(any(cmd[0] == "connect" for cmd in self.commands))
        self.assertFalse(status["autoActive"] or status["online"])
        self.assertTrue(status["autoEnabled"] and status["autoPending"])
        self.assertTrue(wireless.auto_state(TOKEN)["enabled"])

    def test_auto_route_requires_headset_confirmation_before_success(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True, tls_endpoint=ENDPOINT)
        trace = []
        with patch.object(wireless.events, "_listener", trace.append), patch.object(wireless, "pairing_status", return_value=3), patch.object(wireless, "disconnect_revoked_wifi"):
            status = self.run_mode("status", live_assistant=True)
        self.assertTrue(status["wifiPairingRevoked"])
        self.assertFalse(status["online"] or status["autoEnabled"])
        self.assertFalse({"WIFI_AUTO_VERIFIED", "WIFI_VERIFIED"} & {row["code"] for row in trace})
        self.assertFalse(wireless.auto_state(TOKEN)["enabled"])

    def test_unpaired_local_records_cannot_enable_or_use_wireless(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True)
        with patch.object(wireless, "paired_peer", return_value=None), patch.object(wireless, "auto_route") as route:
            self.assertFalse(self.run_mode("status")["online"])
            route.assert_not_called()
            for mode in ("connect", "target"):
                with self.assertRaises(RuntimeError):
                    self.run_mode(mode)
            self.online = True
            self.assertEqual(self.run_mode("status")["hint"], wireless.MISSING_PAIRING)
            self.usb = True
            for mode in ("auto-on", "on"):
                with self.assertRaisesRegex(RuntimeError, "先通过 USB"):
                    self.run_mode(mode, TOKEN if mode == "auto-on" else None)
            self.assertEqual(self.run_mode("target")[3], "usb-device0")

    def test_headset_revocation_blocks_saved_transport_status_targets_and_manual_reconnect(self):
        self.auto_workspace()
        self.enrolled()
        self.online = True
        wireless.save_auto(TOKEN, enabled=True, tls_endpoint=ENDPOINT)
        peer = {"headsetToken": TOKEN, "token": "b" * 64}
        with patch.object(wireless, "paired_peer", return_value=peer), \
             patch.object(wireless, "pairing_status", return_value=3) as status, \
             patch.object(wireless, "disconnect_revoked_wifi") as disconnect:
            found = self.run_mode("status")
            self.assertTrue(found["wifiPairingRevoked"])
            self.assertFalse(found["online"] or found["autoEnabled"] or found["enrolled"])
            self.assertEqual(found["endpoint"], "")
            self.assertEqual(found["hint"], wireless.REVOKED_PAIRING)
            self.assertTrue(wireless.pairing_revoked(TOKEN))
            disconnect.assert_called_once()
            for mode in ("target", "connect"):
                with self.assertRaisesRegex(RuntimeError, "已撤销本机配对"):
                    self.run_mode(mode)
            status.assert_called_once()

    def test_wireless_probe_logs_only_fixed_diagnostics(self):
        self.auto_workspace()
        self.enrolled()
        self.online = True
        with patch.object(wireless, "verify_auto_peer", return_value=""):
            failures = []
            self.assertEqual(REAL_PAIRING_STATUS(TOKEN, None, ENDPOINT, wireless.paired_peer(),
                                                 failures=failures), 0)
            self.assertEqual(failures, ["IDENTITY"])
        for reason, state, receipt in (("COMPANION", "unknown", (1, "revision")),
                                       ("RECEIPT", "ready", (0, "")),
                                       ("REVISION", "ready", (1, "")),
                                       ("RECEIPT", "ready", RuntimeError("private-data"))):
            wireless.save_auto(TOKEN, enabled=True, tls_endpoint=ENDPOINT)
            trace = []
            with self.subTest(reason=reason), patch.object(wireless.events, "_listener", trace.append), \
                 patch.object(wireless, "pairing_status", REAL_PAIRING_STATUS), \
                 patch.object(wireless, "certificate_pin", return_value="c" * 64), \
                 patch.object(wireless, "companion_state", return_value=state), \
                 patch.object(wireless, "pairing_receipt", side_effect=[receipt, receipt]):
                status = self.run_mode("status", live_assistant=True)
                code = "WIFI_PAIRING_" + reason
                self.assertEqual(status["connectionLog"][1]["code"], code)
                self.assertEqual(trace[-1]["code"], code)
                with patch.object(wireless, "run", side_effect=wireless.PairingProbeError(reason)):
                    with self.assertRaises(wireless.PairingProbeError):
                        wireless.run_logged("connect")
                self.assertEqual(trace[-1]["code"], code)
                for private in ("private-data", TOKEN, ENDPOINT, "b" * 64, "c" * 64):
                    self.assertNotIn(private, json.dumps(trace))

    def test_bound_wifi_retries_once_and_honors_revocation_after_usb_removal(self):
        self.auto_workspace()
        self.enrolled()
        self.online = True
        wireless.save_auto(TOKEN, enabled=True, tls_endpoint=ENDPOINT)
        with patch.object(wireless, "pairing_status", side_effect=[0, 1, 0, 2]) as probe, \
             patch.object(wireless, "disconnect_revoked_wifi") as disconnect:
            recovered = self.run_mode("status")
            self.assertTrue(recovered["online"] and recovered["pairingVerified"])
            self.assertFalse(recovered["wifiVerificationPending"])
            revoked = self.run_mode("status")
            self.assertTrue(revoked["wifiPairingRevoked"])
            self.assertFalse(revoked["online"] or revoked["autoEnabled"] or revoked["wifiVerificationPending"])
            disconnect.assert_called_once()
            self.assertEqual(probe.call_count, 4)

    def test_unknown_pairing_withholds_wireless_access_without_clearing_auto_setting(self):
        self.auto_workspace()
        self.enrolled()
        self.online = True
        wireless.save_auto(TOKEN, enabled=True, tls_endpoint=ENDPOINT)
        peer = {"headsetToken": TOKEN, "token": "b" * 64}
        with patch.object(wireless, "paired_peer", return_value=peer), \
             patch.object(wireless, "pairing_status", return_value=0):
            found = self.run_mode("status")
            self.assertFalse(found["online"] or found["wifiPairingRevoked"])
            self.assertTrue(found["autoEnabled"])
            self.assertEqual(found["hint"], wireless.UNVERIFIED_PAIRING)
            self.assertTrue(found["wifiVerificationPending"])
            self.assertEqual(found["connectionLog"][1]["code"], "WIFI_PAIRING_NOT_VERIFIED")
            self.assertEqual(found["connectionLog"][-1]["state"], "failed")
            self.assertFalse(wireless.pairing_revoked(TOKEN))
            with self.assertRaisesRegex(RuntimeError, "暂时无法核验"):
                self.run_mode("target")

    def test_wireless_rechecks_after_failed_companion_probe(self):
        self.auto_workspace()
        with patch.object(Path, "is_file", return_value=True), patch.object(
                wireless, "inspect_companion", side_effect=["ready", "unknown", "ready"]) as inspect:
            with patch.object(wireless.time, "time", return_value=100):
                self.assertEqual(wireless.companion_state("usb", None, TOKEN, True), "ready")
            with patch.object(wireless.time, "time", return_value=146):
                self.assertEqual(wireless.companion_state(ENDPOINT, None, TOKEN, True), "unknown")
                self.assertEqual(wireless.companion_state(ENDPOINT, None, TOKEN, True), "ready")
                self.assertEqual(inspect.call_count, 3)

    def auto_workspace(self):
        work = Path(os.environ.get("LINKDESK_TEST_WORK", ROOT / ".codex" / "work" / "test-wireless"))
        work.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(temporary.cleanup)
        folder_patch = patch.object(wireless, "folder", Path(temporary.name))
        folder_patch.start()
        self.addCleanup(folder_patch.stop)

    def test_pico4_ultra_and_space_pro_share_universal_companion(self):
        with patch.object(wireless, "shell", return_value="34"):
            spatial = wireless.supports_wireless_setup("usb", None, "PICO4ULTRA")
        self.assertFalse(spatial)
        self.assertEqual(wireless.companion_apk(spatial).name, "LinkDeskCompanion.apk")
        with patch.object(wireless, "shell", return_value="36"):
            spatial = wireless.supports_wireless_setup("usb", None, "B3110")
        self.assertTrue(spatial)
        self.assertEqual(wireless.companion_apk(spatial).name, "LinkDeskCompanion.apk")

    def test_auto_opt_in_requires_same_usb_identity_and_launches_companion(self):
        self.auto_workspace()
        self.usb = True
        before = self.run_mode("status")
        self.assertTrue(before["autoAvailable"] and before["autoOffer"])
        self.assertEqual(before["autoToken"], TOKEN)
        with self.assertRaisesRegex(RuntimeError, "USB 头显已变化"):
            self.run_mode("auto-on", "0" * 64)
        self.assertFalse(any("install" in command for command in self.commands))
        is_file = Path.is_file
        with patch.object(Path, "is_file", lambda path: path.name == "LinkDeskCompanion.apk" or is_file(path)):
            self.run_mode("auto-on", TOKEN)
        self.assertTrue(any("install" in command and command[-1].endswith("LinkDeskCompanion.apk")
                            for command in self.commands))
        self.assertTrue(any(command[-2:] == ("-n", wireless.COMPANION_PACKAGE + "/.MainActivity") for command in self.commands))
        status = self.run_mode("status")
        self.assertTrue(status["autoEnabled"] and status["autoActive"] and status["enrolled"])
        self.assertFalse(status["autoOffer"])
        self.assertFalse(any("tcpip" in command or command[0] == "connect" for command in self.commands))

    def test_auto_later_persists_per_usb_headset(self):
        self.auto_workspace()
        self.usb = True
        self.run_mode("auto-later", TOKEN)
        self.assertFalse(self.run_mode("status")["autoOffer"])
        self.serial = "other-usb"
        self.assertTrue(self.run_mode("status")["autoOffer"])

    def test_wireless_setup_verifies_permission_without_silent_network_authorization(self):
        with patch.object(wireless, "verify_auto_peer", return_value="B3110"), \
             patch.object(wireless, "peers", return_value=[["usb-device0", "device", "usb:1"]]), \
             patch.object(wireless, "shell", side_effect=["", "android.permission.WRITE_SECURE_SETTINGS: granted=true"]) as shell:
            wireless.configure_wireless("usb-device0", None, TOKEN)
            self.assertEqual([call.args[1:3] for call in shell.call_args_list], [("pm", "grant"), ("dumpsys", "package")])

    def test_wireless_setup_rejects_changed_usb_before_grant(self):
        with patch.object(wireless, "verify_auto_peer", return_value=""), \
             patch.object(wireless, "peers", return_value=[["usb-device0", "device", "usb:1"]]), \
             patch.object(wireless, "shell") as shell:
            with self.assertRaisesRegex(RuntimeError, "USB 头显已变化"):
                wireless.configure_wireless("usb-device0", None, TOKEN)
            shell.assert_not_called()

    def test_wireless_setup_fails_when_permission_not_granted(self):
        with patch.object(wireless, "verify_auto_peer", return_value="B3110"), \
             patch.object(wireless, "peers", return_value=[["usb-device0", "device", "usb:1"]]), \
             patch.object(wireless, "shell", side_effect=["", "granted=false"]):
            with self.assertRaisesRegex(RuntimeError, "未授予"):
                wireless.configure_wireless("usb-device0", None, TOKEN)

    def test_companion_state_checks_signer_version_and_activity(self):
        package = "package:" + wireless.COMPANION_PACKAGE
        for version, pin, spatial, expected in (
            (57_002, "trusted", True, "update"),
            (72_001, "trusted", True, "update"),
            (76_000, "trusted", True, "update"),
            (85_000, "trusted", True, "ready"),
            (48_001, "trusted", False, "update"),
            (76_000, "untrusted", True, "unknown"),
            (85_000, "trusted", False, "unknown"),
        ):
            with self.subTest(expected=expected, version=version, spatial=spatial), \
                 patch.object(wireless, "shell", side_effect=[
                     package, "", "LINKDESK_COMPANION " + json.dumps(dict(version=version, certificate=pin, spatial=spatial)), "",
                 ]), patch.object(wireless, "via"), patch.object(Path, "is_file", return_value=True), \
                 patch.object(wireless, "companion_certificate", return_value="trusted"):
                self.assertEqual(wireless.inspect_companion("usb-device0", None, True), expected)

    def test_ensure_companion_only_installs_missing_or_older_trusted_versions(self):
        self.auto_workspace()
        for state in ("ready", "update", "missing", "unknown"):
            with self.subTest(state=state), patch.object(Path, "is_file", return_value=True), \
                 patch.object(wireless, "identity", return_value=(TOKEN, self.model)), \
                 patch.object(wireless, "shell", return_value="1"), \
                 patch.object(wireless, "companion_state", return_value=state), \
                 patch.object(wireless, "via", return_value="Success") as via:
                if state == "unknown":
                    with self.assertRaisesRegex(RuntimeError, "无法核验"):
                        wireless.ensure_companion("usb-device0", None, TOKEN, True)
                else:
                    wireless.ensure_companion("usb-device0", None, TOKEN, True)
                self.assertEqual(via.call_count, int(state in ("update", "missing")))

    def test_usb_repair_only_reinstalls_missing_companion_without_launching(self):
        self.auto_workspace()
        self.usb = True
        self.wlan_available = False
        with patch.object(Path, "is_file", return_value=True), \
             patch.object(wireless, "companion_state", return_value="update") as state:
            self.assertIn("已安装", self.run_mode("repair-companion", TOKEN, windows=True))
            self.assertFalse(any("install" in command for command in self.commands))
            state.assert_called_with("usb-device0", None, TOKEN, False, refresh=True)
            self.commands.clear()
            state.return_value = "missing"
            self.assertIn("已补装", self.run_mode("repair-companion", TOKEN, windows=True))
            self.assertEqual(sum("install" in command for command in self.commands), 1)
            self.assertFalse(any(command[2:5] in (("shell", "am", "start"), ("shell", "pm", "grant"))
                                 for command in self.commands))
            self.commands.clear()
            with self.assertRaisesRegex(RuntimeError, "USB 头显已变化"):
                self.run_mode("repair-companion", "0" * 64, windows=True)
            self.assertFalse(any("install" in command for command in self.commands))

    def test_registered_spatial_headset_waits_for_tls_instead_of_enabling_legacy(self):
        self.auto_workspace()
        self.enrolled()
        self.usb = True
        wireless.save_auto(TOKEN, enabled=True)
        with patch.object(wireless, "supports_wireless_setup", return_value=True):
            with self.assertRaises(wireless.PairedTLSError) as failure:
                self.run_mode("on")
        self.assertEqual(failure.exception.code, "WIFI_SYSTEM_NOT_ENABLED")
        self.assertFalse(any("tcpip" in command for command in self.commands))

    def test_republished_tls_endpoint_after_restart(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True)
        self.network_target = "192.168.1.22:34705"
        self.services = ("adb-test-serial-random _adb-tls-connect._tcp 192.168.1.22:42977\n"
                         "adb-test-serial-random (2) _adb-tls-connect._tcp 192.168.1.22:34705")
        self.assertTrue(self.run_mode("status", live_assistant=True)["online"])
        self.assertIn(("connect", self.network_target), self.commands)

    def test_auto_connection_is_ready_before_unplugging_usb(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True)
        self.usb = True
        self.network_target = IP + ":33763"
        self.services = "adb-test-serial-random _adb-tls-connect._tcp " + self.network_target
        with patch.object(wireless.time, "time", return_value=100):
            self.assertTrue(self.run_mode("status", windows=True)["online"])
        self.usb = False
        self.preferred = "wifi"
        self.services = ""
        self.assertEqual(self.run_mode("target", windows=True)[-1], self.network_target)
        self.online = False
        self.commands.clear()
        with patch.object(wireless.time, "time", return_value=111):
            self.assertTrue(self.run_mode("status", windows=True, live_assistant=True)["online"])
        self.assertIn(("connect", self.network_target), self.commands)

    def test_connected_tls_routes_verify_identity_without_discovery(self):
        named = "adb-test-serial-random._adb-tls-connect._tcp"
        numeric = IP + ":33763"
        routes = {None: [[named, "device"]], 12345: [[numeric, "device"]]}
        with patch.object(wireless, "verify_auto_peer", return_value=self.model) as verify, \
             patch.object(wireless, "auto_services") as services:
            self.assertEqual(wireless.auto_route(TOKEN, routes, True, numeric)[:3],
                             (12345, numeric, numeric))
            self.assertEqual(wireless.auto_route(TOKEN, {None: routes[None]}, True)[:3],
                             (None, named, named))
            self.assertEqual(verify.call_args_list[0].args, (TOKEN, 12345, numeric))
            self.assertEqual(verify.call_args_list[1].args, (TOKEN, None, named))
            services.assert_not_called()

    def test_passive_lookup_does_not_scan_mdns_without_a_network_transport(self):
        with patch.object(wireless, "auto_services") as services:
            self.assertIsNone(wireless.auto_route(TOKEN, {None: [["usb-device0", "device", "usb:1"]]}, False))
            services.assert_not_called()

    def test_target_prefers_authorized_usb_without_wireless_discovery(self):
        self.auto_workspace()
        self.enrolled()
        self.usb = True
        wireless.save_auto(TOKEN, enabled=True)
        with patch.object(wireless, "auto_route") as resolve:
            self.assertEqual(self.run_mode("target", windows=True)[-1], "usb-device0")
            resolve.assert_not_called()

    def test_auto_setup_verifies_wireless_even_when_usb_is_selected(self):
        self.auto_workspace()
        self.preferred = "usb"
        self.usb = True
        self.network_target = IP + ":33763"
        self.services = "adb-test-serial-random _adb-tls-connect._tcp " + self.network_target
        usb_shell = self.adb

        def adb(*args):
            if args[-4:] == ("settings", "get", "global", "adb_wifi_enabled"):
                return "1"
            return usb_shell(*args)

        self.adb = adb
        with patch.object(wireless, "supports_wireless_setup", return_value=True), \
             patch.object(wireless, "install_companion"):
            self.assertIn("可以拔下 USB 线", self.run_mode("auto-on", TOKEN, windows=True))
        self.assertEqual(wireless.connection_mode(), "auto")
        self.assertIn(("connect", self.network_target), self.commands)
        self.assertEqual(wireless.auto_state(TOKEN)["tlsEndpoint"], self.network_target)

    def test_manual_space_pro_connection_uses_verified_usb_endpoint_without_mdns(self):
        self.auto_workspace()
        self.enrolled()
        self.usb = True
        self.model = "B3110"
        self.wifi_setting = "1"
        self.tls_port = "33763"
        self.network_target = IP + ":" + self.tls_port
        wireless.save_auto(TOKEN, enabled=True, tls_endpoint=IP + ":33762")
        with patch.object(wireless, "supports_wireless_setup", return_value=True):
            self.assertIn("可以拔下 USB 线", self.run_mode("on", windows=True))
        self.assertEqual([cmd for cmd in self.commands if cmd[0] == "connect"],
                         [("connect", self.network_target)])
        self.assertEqual(wireless.auto_state(TOKEN)["tlsEndpoint"], self.network_target)

    def test_auto_setup_does_not_guess_headset_preference_from_system_setting(self):
        self.auto_workspace()
        self.usb = True
        self.wifi_setting = "0"
        with patch.object(wireless, "supports_wireless_setup", return_value=True), \
             patch.object(wireless, "install_companion"):
            with self.assertRaises(wireless.PairedTLSError) as failure:
                self.run_mode("auto-on", TOKEN, windows=True)
        self.assertEqual(failure.exception.code, "WIFI_SYSTEM_NOT_ENABLED")
        self.assertIn("系统", str(failure.exception))
        self.assertFalse(wireless.auto_state(TOKEN).get("enabled"))
        self.assertFalse(any(command[0] == "connect" for command in self.commands))

    def test_auto_setup_keeps_enabled_preference_when_system_is_on_but_service_is_pending(self):
        self.auto_workspace()
        self.usb = True
        self.wifi_setting = "1"
        with patch.object(wireless, "supports_wireless_setup", return_value=True), \
             patch.object(wireless, "install_companion"):
            with self.assertRaises(wireless.PairedTLSError) as failure:
                self.run_mode("auto-on", TOKEN, windows=True)
        self.assertEqual(failure.exception.code, "WIFI_SERVICE_NOT_FOUND")
        self.assertTrue(wireless.auto_state(TOKEN)["enabled"])

    def test_running_space_pro_tls_transport_requires_same_headset(self):
        self.auto_workspace()
        self.enrolled()
        self.usb = True
        self.model = "B3110"
        self.wifi_setting = "1"
        self.tls_port = "33763"
        self.network_target = IP + ":" + self.tls_port
        self.remote_serial = "different-headset"
        with patch.object(wireless, "supports_wireless_setup", return_value=True):
            with self.assertRaises(wireless.PairedTLSError) as failure:
                self.run_mode("on", windows=True)
        self.assertEqual(failure.exception.code, "WIFI_TLS_IDENTITY_MISMATCH")
        self.assertNotIn("tlsEndpoint", wireless.auto_state(TOKEN))
        self.assertIn(("disconnect", self.network_target), self.commands)

    def test_explicit_wireless_failure_writes_specific_terminal_record(self):
        error = wireless.PairedTLSError("WIFI_SYSTEM_NOT_ENABLED", "头显系统无线调试尚未开启。", "请检查系统设置。")
        with patch.object(wireless, "run", side_effect=error), \
             patch.object(wireless.events, "deliver") as deliver:
            with self.assertRaises(wireless.PairedTLSError):
                wireless.run_logged("auto-on", TOKEN)
        records = [call.args[0] for call in deliver.call_args_list]
        self.assertEqual([record["code"] for record in records], ["TASK_STARTED", "WIFI_SYSTEM_NOT_ENABLED"])
        self.assertEqual(records[-1]["state"], "failed")
        self.assertTrue(records[-1]["terminal"])

    def test_status_reports_system_setting_independently_of_computer_automatic_setting(self):
        self.auto_workspace()
        self.enrolled()
        self.usb = True
        self.wifi_setting = "1"
        state = self.run_mode("status", windows=True)
        self.assertIs(state["headsetWifiEnabled"], True)
        self.assertFalse(state["autoEnabled"])
        self.wifi_setting = "null"
        self.assertIsNone(self.run_mode("status", windows=True)["headsetWifiEnabled"])

    def test_automatic_status_recovers_via_verified_usb_when_mdns_has_no_service(self):
        self.auto_workspace()
        self.enrolled()
        self.usb = True
        self.model = "B3110"
        self.wifi_setting = "1"
        self.tls_port = "33763"
        self.network_target = IP + ":" + self.tls_port
        wireless.save_auto(TOKEN, enabled=True)
        with patch.object(wireless, "supports_wireless_setup", return_value=True):
            state = self.run_mode("status", windows=True)
        self.assertTrue(state["online"])
        self.assertEqual(wireless.auto_state(TOKEN)["tlsEndpoint"], self.network_target)

    def test_manual_reconnect_resolves_tls_port_even_after_auto_is_stopped(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=False, enrolled=True, paused=True)
        self.network_target = IP + ":33763"
        self.services = "adb-test-serial-random _adb-tls-connect._tcp " + self.network_target
        self.run_mode("connect", windows=True)
        self.assertIn(("connect", self.network_target), self.commands)
        self.assertNotIn(("connect", ENDPOINT), self.commands)
        status = self.run_mode("status", windows=True)
        self.assertTrue(status["online"])
        self.assertFalse(status["autoEnabled"])

    def test_auto_connect_uses_dynamic_tls_and_stops_after_disconnect(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True)
        self.network_target = "adb-test-serial-random._adb-tls-connect._tcp"
        self.services = ("adb-foreign-random _adb-tls-connect._tcp 192.168.1.20:33763\n"
                         "adb-test-serial-random _adb-tls-pairing._tcp 192.168.1.21:33763\n"
                         "adb-test-serial-random _adb-tls-connect._tcp 192.168.1.22:33763")
        self.assertTrue(self.run_mode("status", live_assistant=True)["online"])
        self.assertIn(("connect", "192.168.1.22:33763"), self.commands)
        self.assertEqual(self.run_mode("target")[-1], self.network_target)
        self.run_mode("auto-off")
        self.assertFalse(self.run_mode("status", live_assistant=True)["autoActive"])
        self.assertEqual(self.run_mode("target")[-1], self.network_target)
        self.run_mode("disconnect")
        self.assertIn(("disconnect", self.network_target), self.commands)
        self.commands.clear()
        self.assertFalse(self.run_mode("status", live_assistant=True)["autoActive"])
        self.assertFalse(any(cmd[0] == "connect" for cmd in self.commands))

    def test_auto_rejects_unmatched_then_throttles_failed_attempt(self):
        self.auto_workspace()
        self.enrolled()
        wireless.save_auto(TOKEN, enabled=True)
        self.remote_serial = "impostor"
        self.services = "adb-test-serial _adb._tcp " + ENDPOINT
        with patch.object(wireless.time, "time", return_value=100):
            self.assertFalse(self.run_mode("status", live_assistant=True)["online"])
            self.assertIn(("disconnect", ENDPOINT), self.commands)
            self.commands.clear()
            self.assertFalse(self.run_mode("status", live_assistant=True)["online"])
            self.assertFalse(any(cmd[0] == "connect" for cmd in self.commands))
        self.run_mode("auto-off")
        self.assertFalse(self.run_mode("status", live_assistant=True)["autoEnabled"])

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
        self.services = "adb-test-serial (2) _adb._tcp " + ENDPOINT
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
            with patch.dict(os.environ, {"LINKDESK_AUTO_TRANSPORT": "1"}):
                self.assertEqual(wireless.connection_mode(), "auto")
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

    def test_auto_tracks_cable_removal_without_changing_wifi(self):
        self.enrolled()
        self.preferred = "auto"
        for windows in (False, True):
            for usb, wifi in ((True, False), (True, True), (False, True), (False, False)):
                self.usb, self.online = usb, wifi
                state = self.run_mode("status", windows=windows)
                self.assertEqual((state["usb"], state["online"]), (usb, wifi))
                self.assertEqual(state["token"], TOKEN if usb or wifi else "")
                if usb or wifi:
                    self.assertEqual(self.run_mode("target", windows=windows)[3],
                                     "usb-device0" if usb else ENDPOINT)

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
        self.assertIn(("-s", ENDPOINT, "shell", wireless.IDENTITY_COMMAND), self.commands)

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

    def test_batched_identity_requires_complete_output_and_real_serial(self):
        with patch.object(wireless, "shell", return_value="PICO 4\nPico\n\ntest-serial\nEND") as shell:
            self.assertEqual(wireless.identity(ENDPOINT), (TOKEN, "PICO 4"))
            shell.assert_called_once_with(ENDPOINT, wireless.IDENTITY_COMMAND, server=None)
            for bad in ("PICO 4\nPico\nPico\ntest-serial", "PICO 4\nPico\nPico\n\nEND",
                        "PICO 4\nPico\nPico\nunknown\nEND", "PICO 4\nOther\nOther\ntest-serial\nEND"):
                shell.return_value = bad
                with self.assertRaises(RuntimeError):
                    wireless.identity(ENDPOINT)

    def test_reconnect_verifies_identity(self):
        self.enrolled()
        self.run_mode("connect")
        self.assertTrue(self.online)
        self.assertIn(("-s", ENDPOINT, "shell", wireless.IDENTITY_COMMAND), self.commands)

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

    def test_off_changes_headset_setting_without_local_disconnect(self):
        self.enrolled()
        self.usb = True
        self.wifi_setting = "1"
        self.run_mode("off")
        self.assertEqual(self.wifi_setting, "0")
        self.assertFalse(any(cmd[0] == "disconnect" for cmd in self.commands))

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
        self.assertIn(r"nodaemon\s+server", run.call_args.args[0][-1])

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

    def test_windows_read_only_lookups_share_recent_server_discovery(self):
        with patch.object(wireless, "windows", True), \
             patch.object(wireless, "windows_server_snapshot", (float("-inf"), [])), \
             patch.object(wireless.time, "monotonic", side_effect=[10.0, 10.1, 11.0, 14.0, 14.1]), \
             patch.object(wireless, "windows_servers", side_effect=[[24680], [24681]]) as provider:
            self.assertEqual(wireless.local_servers(prefer_recent=True), [24680])
            self.assertEqual(wireless.local_servers(prefer_recent=True), [24680])
            self.assertEqual(wireless.local_servers(prefer_recent=True), [24681])
            self.assertEqual(provider.call_count, 2)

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
            self.assertIn(("-P", str(self.usb_port), "-s", "usb-device0", "shell", wireless.IDENTITY_COMMAND), self.routed)
            self.assertIn(("-P", "16227", "-s", ENDPOINT, "shell", wireless.IDENTITY_COMMAND), self.routed)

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
        self.assertNotIn(("-d", "get-serialno"), self.commands)
        self.assertEqual(self.records, {})

    def test_usb_status_provides_diagnostic_without_selecting_inactive_device(self):
        self.assertIn("未检测到 USB", self.run_mode("status", windows=True)["usbHint"])
        self.usb = True
        for state, message in (("unauthorized", "尚未授权"), ("offline", "当前离线")):
            with self.subTest(state=state):
                self.usb_state = state
                status = self.run_mode("status", windows=True)
                self.assertFalse(status["usb"])
                self.assertIn(message, status["usbHint"])
        self.usb_state = "device"
        self.usb_count = 2
        emitted = []
        with patch.object(wireless.events, "_listener", emitted.append), \
             wireless.events.tracked("连接与配对", "刷新状态"):
            status = self.run_mode("status", windows=True)
        self.assertFalse(status["usb"])
        self.assertIn("多台 USB", status["usbHint"])
        self.assertIn("MULTIPLE_USB_HEADSETS", [event["code"] for event in emitted])
        self.assertFalse(any("shell" in command for command in self.commands))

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
        self.assertIn(("-s", "usb-device0", "shell", wireless.IDENTITY_COMMAND), self.commands)
        self.assertIn(("-s", ENDPOINT, "shell", wireless.IDENTITY_COMMAND), self.commands)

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

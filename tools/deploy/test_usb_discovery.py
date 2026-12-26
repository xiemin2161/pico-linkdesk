"""Offline USB discovery regression tests for both desktop platforms."""
from contextlib import ExitStack
import os
import subprocess
import unittest
from unittest.mock import MagicMock, patch

import wireless

TOKEN = "a" * 64
DEVICE = "usb-serial"


class UsbDiscoveryTests(unittest.TestCase):
    def test_wait_for_authorization_before_reading_identity(self):
        with patch.object(wireless, "identity") as read:
            for state in ("authorizing", "unauthorized", "no"):
                usb, hint = wireless.select_usb({5037: [[DEVICE, state, "usb:1"]]}, False)
                self.assertIsNone(usb)
                self.assertIn("尚未授权", hint)
                self.assertEqual(wireless.connection_log(False, hint, False)[-1]["state"], "succeeded")
            read.assert_not_called()
            read.return_value = (TOKEN, "B3110")
            usb, _ = wireless.select_usb({5037: [[DEVICE, "device", "usb:1"]]}, False)
            self.assertEqual(usb[2], TOKEN)
            read.assert_called_once_with(DEVICE, 5037)

    def test_replug_uses_only_live_generation_without_refresh(self):
        rows = [[DEVICE, "offline", "transport_id:1"], [DEVICE, "device", "transport_id:2"]]
        for windows in (True, False):
            with patch.object(wireless, "windows", windows), patch.object(wireless.time, "sleep") as sleep, patch.object(
                    wireless, "server_devices") as refresh, patch.object(
                    wireless, "via", return_value=DEVICE), patch.object(
                    wireless, "identity", return_value=(TOKEN, "B3110")) as identity:
                usb, _ = wireless.select_usb({5037: rows}, False)
                self.assertEqual(usb, (5037, DEVICE, TOKEN, "B3110"))
                identity.assert_called_once_with(DEVICE, 5037)
                refresh.assert_not_called()
                sleep.assert_not_called()

    def test_distinct_headsets_user_choice_and_paired_preference(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        rows = [[s, "device", "usb:1"] for s in ("first", "second")]
        def read(serial, *args, **kwargs):
            return "B3110\nPICO\nPICO\n" + serial + "\nEND"
        with TemporaryDirectory() as tmp, patch.object(wireless, "folder", Path(tmp)), patch.object(
                wireless, "shell", side_effect=read), patch.object(wireless, "paired_peer", return_value=None) as peer, patch.object(
                wireless, "local_servers", return_value=[5037]), patch.object(wireless, "server_devices", return_value=rows):
            view = {}
            with self.assertRaisesRegex(RuntimeError, "一台"):
                wireless.select_usb({5037: rows}, False, view=view)
            self.assertEqual(len(view["usbChoices"]), 2)
            first, second = [wireless.identity(s, 5037) for s in ("first", "second")]
            peer.return_value = dict(headsetToken=first[0], deviceIdentity=first.details)
            self.assertEqual(wireless.run("usb-target")[3], "first")
            wireless.run_logged("select-usb", second[0])
            self.assertEqual(wireless.run("usb-target")[3], "second")
            with self.assertRaises(RuntimeError):
                wireless.run_logged("select-usb", "c" * 64)
            self.assertEqual(wireless.run("usb-target")[3], "second")

    def test_profile_matches_across_servers_and_wifi_or_fails_closed(self):
        base = "B3110\nPICO\nPICO\nserial-a\nEND"
        routes = {5037: [["usb1", "device", "usb:1"]], 3333: [["alias", "device", "usb:2"],
                  ["192.168.1.2:40201", "device"]]}
        with patch.object(wireless, "shell", return_value=base) as shell, patch.object(
                wireless, "paired_peer", return_value=None) as peer:
            current = wireless.identity("usb1", 5037)
            peer.return_value = dict(headsetToken=current[0], deviceIdentity=current.details)
            view = {}
            self.assertEqual(wireless.select_usb(routes, False, view=view)[0][2], current[0])
            self.assertEqual(view["deviceIdentity"], current.details)
            self.assertNotIn("usbChoices", view)
            shell.side_effect = [base, "1"]
            self.assertEqual(wireless.verify_auto_peer(current[0], 3333, "192.168.1.2:40201"), "B3110")
            for index in range(4):
                fields = base.splitlines()
                fields[index] += "-changed"
                changed = "\n".join(fields)
                shell.side_effect = [changed, "1"]
                self.assertEqual(bool(wireless.verify_auto_peer(current[0], 3333, "192.168.1.2:40201")), index != 3)
                shell.side_effect = [base, changed]
                if index == 3:
                    # A different serial is a second device. Keep the bound one.
                    view = {}
                    self.assertEqual(wireless.select_usb(routes, False, view=view)[0][1], "usb1")
                    self.assertEqual(len(view["usbChoices"]), 2)
                else:
                    view = {}
                    self.assertEqual(wireless.select_usb(routes, False, view=view)[0][1], "usb1")
                    self.assertNotIn("usbChoices", view)


    def test_unmarked_phone_excluded_only_on_positive_identification(self):
        def identify(serial, server):
            if serial == "phone":
                raise wireless.UnsupportedDevice("phone")
            return TOKEN, "B3110"
        for windows in (True, False):
            rows = [[DEVICE, "device"], ["phone", "device"], ["adb-peer._ADB-TLS-CONNECT._tcp.LOCAL.", "device"]]
            self.assertEqual(self.route({5037: rows}, windows=windows, identity=identify)[-1], DEVICE)
            with patch.object(wireless, "peers", return_value=rows), patch.object(
                    wireless, "via", return_value=DEVICE), patch.object(wireless, "identity", side_effect=identify), patch.object(
                    wireless, "shell", return_value="1") as secure:
                wireless.verify_wireless_usb(DEVICE, 5037, TOKEN)
                secure.assert_called_once_with(DEVICE, "getprop", "ro.adb.secure", server=5037)
                secure.return_value = "0"
                with self.assertRaises(RuntimeError):
                    wireless.verify_wireless_usb(DEVICE, 5037, TOKEN)
            with patch.object(wireless.time, "sleep"), self.assertRaises(RuntimeError):
                self.route({5037: rows}, windows=windows)

    def route(self, servers, *, windows=True, via=None, identity=None):
        folder = MagicMock()
        (folder / "network-server.local").read_text.side_effect = FileNotFoundError
        if identity is None:
            identity = lambda target, server: (TOKEN, "B3110")
        if via is None:
            via = lambda server, *args: DEVICE
        with ExitStack() as stack:
            stack.enter_context(patch.object(wireless, "windows", windows))
            stack.enter_context(patch.object(wireless, "folder", folder))
            stack.enter_context(patch.object(wireless, "local_servers", return_value=list(servers)))
            stack.enter_context(patch.object(wireless, "server_devices", side_effect=lambda server: servers[server]))
            stack.enter_context(patch.object(wireless, "peers", return_value=[]))
            stack.enter_context(patch.object(wireless, "via", side_effect=via))
            stack.enter_context(patch.object(wireless, "identity", side_effect=identity))
            return wireless.run("usb-target")

    def test_marked_single_device_does_not_depend_on_dash_d(self):
        def failed(*_args):
            raise subprocess.CalledProcessError(1, "adb", stderr=b"transport failure")
        for windows in (True, False):
            with self.subTest(windows=windows):
                self.assertEqual(self.route({5037: [[DEVICE, "device", "usb:1"]]},
                                            windows=windows, via=failed), (TOKEN, "B3110", 5037, DEVICE))

    def test_unmarked_single_device_is_verified_by_dash_d(self):
        self.assertEqual(self.route({5037: [[DEVICE, "device"]]}), (TOKEN, "B3110", 5037, DEVICE))

    def test_unmarked_failed_probe_is_not_misreported_as_multiple(self):
        def failed(*_args):
            raise subprocess.CalledProcessError(1, "adb", stderr=b"transport failure")
        with self.assertRaises(RuntimeError) as error:
            self.route({5037: [[DEVICE, "device"]]}, via=failed)
        self.assertNotIn("只连接一台", str(error.exception))

    def test_repeated_same_serial_across_servers_is_not_two_devices(self):
        route = self.route({5037: [[DEVICE, "device", "usb:1"]],
                            5038: [[DEVICE, "device", "usb:2"]]})
        self.assertEqual((route[0], route[1], route[3]), (TOKEN, "B3110", DEVICE))
        self.assertIn(route[2], (5037, 5038))

    def test_failed_server_does_not_hide_verified_route(self):
        def identity(target, server):
            if server == 5037:
                raise subprocess.CalledProcessError(1, "adb", stderr=b"unavailable")
            return TOKEN, "B3110"
        route = self.route({5037: [[DEVICE, "device", "usb:1"]],
                            5038: [[DEVICE, "device", "usb:2"]]}, identity=identity)
        self.assertEqual(route, (TOKEN, "B3110", 5038, DEVICE))

    def test_another_serial_cannot_be_ignored_when_identity_fails(self):
        def identity(target, server):
            if target != DEVICE:
                raise subprocess.CalledProcessError(1, "adb", stderr=b"unavailable")
            return TOKEN, "B3110"
        with self.assertRaises(RuntimeError):
            self.route({5037: [[DEVICE, "device", "usb:1"]],
                        5038: [["other", "device", "usb:2"]]}, identity=identity)

    def test_two_distinct_usb_devices_are_rejected(self):
        with self.assertRaises(RuntimeError):
            self.route({5037: [[DEVICE, "device", "usb:1"], ["other", "device", "usb:2"]]})

    def test_unresolved_second_candidate_is_not_silently_ignored(self):
        with self.assertRaises(RuntimeError):
            self.route({5037: [[DEVICE, "device", "usb:1"], ["other", "device"]]})

    def test_dash_d_ambiguity_does_not_assert_multiple_physical_usb_devices(self):
        def failed(*_args):
            raise subprocess.CalledProcessError(1, "adb", stderr=b"error: more than one device/emulator")
        with self.assertRaises(RuntimeError) as error:
            self.route({5037: [[DEVICE, "device"]]}, via=failed)
        self.assertEqual(wireless.usb_diagnostic(str(error.exception))[0], "USB_SELECTION_UNCERTAIN")

    @staticmethod
    def proto(serial, transport, connection="USB"):
        return (f'device {{\n  serial: "{serial}"\n  state: DEVICE\n'
                f'  connection_type: {connection}\n  transport_id: {transport}\n}}\n').encode()

    @staticmethod
    def ambiguous(*args):
        raise subprocess.CalledProcessError(1, args, stderr=b"more than one USB device")

    def test_windows_missing_marker_recovered_on_original_server(self):
        for failure in (self.ambiguous, lambda *_: "", lambda *_: (_ for _ in ()).throw(
                subprocess.TimeoutExpired("adb", 12))):
            with patch.object(wireless, "_adb_snapshot", return_value=self.proto(DEVICE, 73)) as snapshot:
                result = self.route({44021: [[DEVICE, "device", "transport_id:73"]], 5037: []}, via=failure)
                self.assertEqual(result, (TOKEN, "B3110", 44021, DEVICE))
                snapshot.assert_called_once_with(44021, b"host:track-devices-proto-text")

    def test_default_server_never_borrows_unrelated_transport_metadata(self):
        rows = [[DEVICE, "device", "transport_id:5"]]
        with patch.dict(os.environ, {"ADB_SERVER_SOCKET": "tcp:localhost:7700"}), \
             patch.object(wireless, "_adb_snapshot") as snapshot, patch.object(wireless, "via", side_effect=self.ambiguous):
            with self.assertRaises(RuntimeError):
                wireless.usb_candidates(None, rows)
            snapshot.assert_not_called()

    def test_ambiguous_metadata_is_never_enough_to_select(self):
        good = self.proto(DEVICE, 5)
        for payload in (None, b"", self.proto(DEVICE, 4), self.proto("other", 5),
                        good.replace(b"DEVICE", b"OFFLINE"), self.proto(DEVICE, 4) + good,
                        good.replace(b"  connection_type", b"  connection_type: SOCKET\n  connection_type")):
            with self.subTest(payload=payload), patch.object(wireless, "_adb_snapshot", return_value=payload):
                with self.assertRaises(RuntimeError):
                    self.route({5037: [[DEVICE, "device", "transport_id:5"]]}, via=self.ambiguous)
        with self.assertRaises(RuntimeError):
            self.route({5037: [[DEVICE, "device", "transport_id:5"], [DEVICE, "device", "transport_id:6"]]})

    def test_only_supported_headset_selected_across_servers(self):
        def identity(serial, server):
            if serial == "phone":
                raise wireless.UnsupportedDevice("other device")
            return TOKEN, "B3110"
        headset = [DEVICE, "device", "usb:1"]
        phone = ["phone", "device", "usb:2"]
        for routes in ({5037: [phone, headset]}, {5037: [phone], 5038: [headset]}):
            self.assertEqual(self.route(routes, identity=identity)[-1], DEVICE)

    def test_exactly_one_supported_device_required_for_unmarked_transports(self):
        rows = [[DEVICE, "device", "transport_id:3"], ["phone", "device", "transport_id:7"]]
        payload = self.proto(DEVICE, 3) + self.proto("phone", 7)
        def identify(target, command, server):
            self.assertEqual(command, wireless.IDENTITY_COMMAND)
            return ("Pixel 7\nGoogle\nGoogle\nphone\nEND" if target == "phone"
                    else "PICO 4\nPICO\nPICO\nnew-serial\nEND")
        with patch.object(wireless, "_adb_snapshot", return_value=payload), \
             patch.object(wireless, "via", side_effect=self.ambiguous), patch.object(wireless, "shell", side_effect=identify):
            self.assertEqual(wireless.select_usb({5037: rows}, False)[0][1], DEVICE)
        with patch.object(wireless, "_adb_snapshot", return_value=payload), self.assertRaises(RuntimeError):
            self.route({5037: rows}, via=self.ambiguous)
        with patch.object(wireless, "_adb_snapshot", return_value=self.proto(DEVICE, 3, "SOCKET")), \
             patch.object(wireless, "via", side_effect=self.ambiguous):
            self.assertEqual(wireless.select_usb({5037: rows[:1]}, False), (None, wireless.NO_USB_HEADSET))

    def test_network_transports_do_not_count_as_usb(self):
        self.assertEqual(self.route({5037: [[DEVICE, "device", "usb:1"],
                                             ["192.168.1.8:5555", "device"],
                                             ["adb-some._adb-tls-connect._tcp", "device"],
                                             ["adb-some._adb-tls-connect._tcp.local.", "device"]]}),
                         (TOKEN, "B3110", 5037, DEVICE))

    def test_unresponsive_server_does_not_hide_other_route(self):
        self.assertEqual(self.route({5037: None, 5038: [[DEVICE, "device", "usb:2"]]}),
                         (TOKEN, "B3110", 5038, DEVICE))

    def test_same_serial_with_conflicting_verified_identity_is_rejected(self):
        def identity(target, server):
            return (TOKEN if server == 5037 else "b" * 64), "B3110"
        with self.assertRaises(RuntimeError):
            self.route({5037: [[DEVICE, "device", "usb:1"]],
                        5038: [[DEVICE, "device", "usb:2"]]}, identity=identity)

    def test_unauthorized_or_offline_never_selected(self):
        def must_not_query(*_args):
            self.fail("an inactive USB transport must never be queried as authorized")
        for state in ("unauthorized", "offline"):
            with self.subTest(state=state), self.assertRaises(RuntimeError):
                self.route({5037: [[DEVICE, state, "usb:1"]]}, identity=must_not_query)

    def test_incomplete_and_unknown_serial_identity_is_rejected(self):
        for data in ("B3110\nPICO\nPICO", "B3110\nPICO\nPICO\nunknown\nEND"):
            with self.subTest(data=data), patch.object(wireless, "shell", return_value=data):
                with self.assertRaises(RuntimeError):
                    wireless.identity(DEVICE, 5037)

    def test_b3110_vendor_fallback_requires_consistent_secure_evidence(self):
        primary = "B3110\nByteDance\nOther\nserial-id\nEND"
        good = "BEGIN\nB3110\nPICO\nPICO\n1\nEND"
        with patch.object(wireless, "shell", side_effect=[primary, good]) as shell:
            self.assertEqual(wireless.identity(DEVICE, 5037)[1], "B3110")
        self.assertEqual(shell.call_count, 2)
        bad = (
            "BEGIN\nOther\nPICO\nPICO\n1\nEND",
            "BEGIN\nB3110\nOther\nOther\n1\nEND",
            "BEGIN\nB3110\nPICO\nPICO\n0\nEND",
            "BEGIN\nB3110\nPICO\nPICO\n1",
        )
        for vendor in bad:
            with self.subTest(vendor=vendor), patch.object(wireless, "shell", side_effect=[primary, vendor]):
                with self.assertRaises(RuntimeError):
                    wireless.identity(DEVICE, 5037)

    def test_vendor_fallback_cannot_turn_other_model_into_b3110(self):
        primary = "UNKNOWN_MODEL\nByteDance\nOther\nserial-id\nEND"
        with patch.object(wireless, "shell", return_value=primary) as shell:
            with self.assertRaises(RuntimeError):
                wireless.identity(DEVICE, 5037)
        shell.assert_called_once()


if __name__ == "__main__":
    unittest.main()

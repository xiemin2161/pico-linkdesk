"""Offline USB discovery regression tests for both desktop platforms."""
from contextlib import ExitStack
import subprocess
import unittest
from unittest.mock import MagicMock, patch

import wireless

TOKEN = "a" * 64
DEVICE = "usb-serial"


class UsbDiscoveryTests(unittest.TestCase):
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

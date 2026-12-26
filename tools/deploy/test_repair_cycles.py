"""Offline desktop and headset unpair / re-pair regression."""
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

with patch.dict(os.environ, FORGE_ROOT=os.environ.get("LINKDESK_TEST_WORK", ".")):
    import direct_session as d


class RepairCycles(TestCase):
    def test_alternating_revocations_require_fresh_confirmation(self):
        profile = dict(manufacturer="PICO", brand="PICO", model="B3110", serial="test-headset")
        headset = hashlib.sha256(profile["serial"].encode()).hexdigest()
        revision = "01234567-89ab-cdef-0123-456789abcdef"
        root = Path(self.enterContext(TemporaryDirectory(dir=os.getenv("LINKDESK_TEST_WORK"))))
        home = root / "direct"
        home.mkdir()
        self.enterContext(patch.multiple(d, HOME=home, CONFIG=home / "peer.json",
                                         route=Mock(return_value="192.168.1.2"),
                                         identity=Mock(return_value=("cert", "key", "pin")), launch=Mock()))

        remote = profile.copy()

        def shell(device, *args, server):
            if args[0] == d.w.IDENTITY_COMMAND:
                if device == "phone":
                    return "Pixel 7\nGoogle\nGoogle\ntest-phone\nEND"
                if ":" in device:
                    return "{model}\n{manufacturer}\n{brand}\n{serial}\nEND".format(**remote)
                return "B3110\nPICO\nPICO\ntest-headset\nEND"
            if args[0] == "getprop":
                return "1"
            return "inet 192.168.1.3/24"

        self.enterContext(patch.multiple(
            d.w, folder=root, DIRECT_FOLDER=home, cache=root / "devices.local",
            companion_state=Mock(return_value="ready"),
            local_servers=Mock(return_value=[5037]), recorded_network_server=Mock(return_value=None),
            server_devices=Mock(return_value=[["usb", "device"], ["phone", "device"],
                                              ["192.168.1.3:39451", "device"]]),
            via=Mock(return_value="usb"),
            shell=shell, ensure_companion=Mock(),
            supports_wireless_setup=Mock(return_value=True), certificate_pin=Mock(return_value="pin"),
            pairing_status=Mock(return_value=1), disconnect_paired_wifi=Mock(return_value=True),
            disconnect_revoked_wifi=Mock(),
            pairing_receipt=Mock(side_effect=lambda *args: (
                1 if args[-1] == "PAIRING_RELEASE" else 3, revision))))

        def start_without_socket(bridge):
            bridge.server, bridge.thread = Mock(), Mock()

        self.enterContext(patch.object(d.Bridge, "start", start_without_socket))
        session = d.Session()
        self.addCleanup(session.close)
        credentials = set()
        for cycle in range(11):
            with self.subTest(cycle=cycle):
                session.handle("pair", token=headset)
                waiting = session.handle("status")
                self.assertEqual(waiting["pairedDeviceLabel"], "")
                self.assertTrue(waiting["awaitingConfirmation"])
                self.assertFalse(waiting["paired"])
                self.assertIsNone(d.w.paired_peer())
                self.assertEqual(d.w.pairing_revoked(headset), cycle > 0)
                bridge = session.bridge
                bridge.publish_manifest("共享文件", {}, True, False)
                ready = session.handle("status")
                self.assertTrue(ready["paired"] and ready["online"])
                self.assertFalse(ready["awaitingConfirmation"])
                self.assertFalse(d.w.pairing_revoked(headset))
                self.assertEqual(d.w.paired_peer(), session.peer)
                self.assertEqual(session.peer["deviceIdentity"], profile)
                expected = "型号 B3110 · 序列号 test-headset"
                self.assertEqual(ready["pairedDeviceLabel"], expected)
                offline = d.Session()
                try:
                    self.assertEqual(offline.handle("status")["pairedDeviceLabel"], expected)
                finally:
                    offline.close()
                d.w.save({}, headset, "192.168.1.3", "B3110")
                both = d.w.run("status")
                self.assertTrue(both["usb"] and both["online"])
                self.assertEqual(both["deviceIdentity"], profile)
                self.assertEqual(both["endpoint"], "192.168.1.3:39451")
                d.w.save(d.w.read_records(), "f" * 64, "192.168.1.8", "B3110")
                with patch.object(d.w, "server_devices", return_value=[["192.168.1.3:39451", "device"]]):
                    unplugged = d.w.run("status")
                    self.assertFalse(unplugged["usb"])
                    self.assertTrue(unplugged["online"])
                    self.assertEqual(unplugged["deviceIdentity"], profile)
                    for changed in ("changed", "", "unknown"):
                        remote["serial"] = changed
                        rejected = d.w.run("status")
                        self.assertFalse(rejected["online"])
                        self.assertFalse(rejected.get("deviceIdentity"))
                    remote.update(profile)
                    remote.update(brand="new", manufacturer="new", model="renamed")
                    renamed = d.w.run("status")
                    self.assertTrue(renamed["online"])
                    self.assertEqual(renamed["deviceIdentity"], remote)
                    remote.update(profile)
                with patch.object(d.w, "server_devices", return_value=[["192.168.1.3:5555", "device"]]):
                    remote["serial"] = "wrong"
                    self.assertFalse(d.w.run("status")["online"])
                    remote.update(profile)
                    self.assertTrue(d.w.run("status")["online"])
                self.assertEqual(d.w.verify_auto_peer(headset, 5037, "192.168.1.3:39451"), "B3110")
                for field in profile:
                    remote[field] = "changed"
                    self.assertEqual(bool(d.w.verify_auto_peer(headset, 5037, "192.168.1.3:39451")), field != "serial")
                    self.assertEqual(d.w.run("status")["online"], field != "serial")
                    remote[field] = profile[field]
                self.assertNotIn(session.peer["token"], credentials)
                credentials.add(session.peer["token"])
                if cycle == 10:
                    break
                if cycle % 2:
                    ack = Mock()
                    bridge.revoke_action(ack)
                    ack.assert_called_once_with()
                else:
                    session.handle("unpair")
                detached = session.handle("status")
                self.assertEqual(detached["pairedDeviceLabel"], "")
                self.assertFalse(detached["paired"] or detached["online"])
                self.assertTrue(bridge.revoked)
                self.assertIsNone(bridge.server)
                self.assertIsNone(d.w.paired_peer())
                self.assertTrue(d.w.pairing_revoked(headset))
                with self.assertRaisesRegex(RuntimeError, d.w.REVOKED_PAIRING):
                    d.w.require_wireless_pairing(headset, 5037, "wifi")
        self.assertEqual(len(credentials), 11)

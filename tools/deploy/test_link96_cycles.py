"""Connection lifecycle tests with real Session, isolated state and simulated devices."""
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

with patch.dict(os.environ, FORGE_ROOT=os.getenv("LINKDESK_TEST_WORK", ".")):
    import direct_link
    import direct_session as d


class SessionLifecycle(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=os.getenv("LINKDESK_TEST_WORK"))))
        home = root / "direct"
        home.mkdir()
        self.events = []
        self.enterContext(patch.object(d.events, "_listener", self.events.append))
        self.enterContext(patch.multiple(
            d, HOME=home, CONFIG=home / "peer.json", launch=Mock(), Bridge=Mock(),
            identity=Mock(return_value=("cert", "key", "pin")),
            verified_usb=Mock(return_value=(5037, "usb", "192.168.1.2"))))
        self.enterContext(patch.multiple(
            d.w, folder=root, DIRECT_FOLDER=home, cache=root / "devices.local",
            disconnect_revoked_wifi=Mock(), disconnect_paired_wifi=Mock(return_value=True),
            verify_auto_peer=Mock(return_value="B3110"), supports_wireless_setup=Mock(return_value=True),
            ensure_companion=Mock(), device_identity=Mock(side_effect=lambda device, server, token:
                dict(manufacturer="PICO", brand="PICO", model="B3110", serial="fixture-" + token[0])),
            pairing_receipt=Mock(return_value=(3, "01234567-89ab-cdef-0123-456789abcdef")),
            run=Mock(), via=Mock(side_effect=AssertionError("live ADB forbidden"))))
        self.session = d.Session()
        self.addCleanup(self.session.close)

    def start_request(self, token):
        self.bridge = d.Bridge.return_value = Mock(revoked=False)
        self.bridge.status.return_value = {"online": False}
        self.bridge.online.return_value = False
        d.w.run.return_value = (token, "B3110", 5037, "usb")
        reply = self.session.request(dict(op="pair", token=token))
        self.assertTrue(reply["ok"], reply)
        self.assertFalse(d.CONFIG.exists())
        return self.session.handle("status")["pairingGeneration"]

    def accept(self, token):
        generation = self.start_request(token)
        self.bridge.online.return_value = True
        self.bridge.status.return_value = dict(online=True)
        state = self.session.handle("status")
        self.assertTrue(state["paired"])
        self.assertEqual(state["pairingGeneration"], generation)
        return generation

    def test_pairing_end_never_recovers_stale_credentials(self):
        token = "a" * 64
        generations = set()
        for cause in ("cancel", "timeout", "refused"):
            with self.subTest(cause=cause):
                generation = self.start_request(token)
                self.assertNotIn(generation, generations)
                generations.add(generation)
                self.assertFalse(self.session.request(dict(op="pair", token=token))["ok"])
                if cause == "cancel":
                    self.session.handle("pair-cancel", pairingGeneration=generation)
                elif cause == "timeout":
                    self.session.deadline = 0
                    self.session.handle("status")
                else:
                    with patch.object(self.session, "pairing_confirmed_via_usb", return_value=(False, "已拒绝")):
                        self.session.handle("status")
                self.bridge.status.return_value = {"online": True}
                self.assertFalse(self.session.handle("status")["paired"])
                self.assertFalse(self.session.recover_pending(token))
        self.assertEqual(d.launch.call_count, 3)
        terminals = Counter(e["taskId"] for e in self.events if e["terminal"])
        self.assertEqual(terminals, {e["taskId"]: 1 for e in self.events})

    def test_old_operations_cannot_remove_new_pair(self):
        previous = ""
        for index, token in enumerate(("a"*64, "a"*64, "b"*64, "a"*64)):
            with self.subTest(index=index):
                generation = self.accept(token)
                self.assertNotEqual(previous, generation)
                if previous:
                    for op in ("unpair", "unpair-local"):
                        reply = self.session.request(dict(op=op, pairingGeneration=previous, id="15"))
                        self.assertFalse(reply["ok"])
                        self.assertIn("配对已变化", reply["error"])
                d.w.save_auto(token, enabled=True, enrolled=True, tls_endpoint="192.168.1.3:37776")
                if index % 2:
                    acknowledged = Mock()
                    self.session.revoke_from_headset(self.session.peer, self.bridge, acknowledged)
                    acknowledged.assert_called_once()
                else:
                    with patch.object(self.session, "release_headset_pairing", return_value=token):
                        self.session.handle("unpair", pairingGeneration=generation)
                previous = generation
                self.assertFalse(self.session.handle("status")["paired"])
                self.assertFalse(d.CONFIG.exists())
                self.assertFalse(d.w.auto_state(token)["enabled"])
                self.assertTrue(d.w.pairing_revoked(token))

    def test_dynamic_port_uses_only_verified_online_wifi(self):
        rows = {5037: [["usb", "device"], ["192.168.1.3:5555", "offline"]],
                3333: [["192.168.1.4:39345", "device"], ["192.168.1.5:40871", "device"]]}
        d.w.verify_auto_peer.side_effect = ["", "B3110"]
        self.assertEqual(d.w.verified_online_route("a"*64, rows), (3333, "192.168.1.5:40871"))
        self.assertEqual(d.w.verify_auto_peer.call_count, 2)


    def test_restart_pending_lifetime_and_launch_failure(self):
        token = "a" * 64
        generation = self.start_request(token)
        stamp = (d.HOME / "pending-peer.json").stat().st_mtime
        self.session.close()
        restarted = d.Session()
        with patch.object(d.time, "time", return_value=stamp + d.PAIRING_TIMEOUT - 1):
            self.assertEqual(d.pairing_generation(restarted.recover_pending(token)), generation)
            self.assertFalse(restarted.recover_pending("b" * 64))
        with patch.object(d.time, "time", return_value=stamp + d.PAIRING_TIMEOUT):
            self.assertFalse(restarted.recover_pending(token))
        d.launch.side_effect = RuntimeError("头显界面不可用")
        self.assertFalse(restarted.request(dict(op="pair", token=token))["ok"])
        self.assertFalse(restarted.recover_pending(token))

    def test_local_only_is_explicit_and_does_not_release_headset(self):
        generation = self.accept("a" * 64)
        request = dict(op="unpair-local", pairingGeneration=generation)
        self.assertFalse(self.session.request(request)["ok"])
        self.bridge.online.return_value = False
        self.bridge.status.return_value = {"online": False}
        source = d.events.action_source.set("menu")
        try:
            with patch.object(self.session, "release_headset_pairing") as release:
                reply = self.session.request(request)
                release.assert_not_called()
        finally:
            d.events.action_source.reset(source)
        self.assertTrue(reply["ok"], reply)
        self.assertIn("仅本机", reply["data"])
        self.assertFalse(d.CONFIG.exists())
        self.assertTrue(any(e["code"] == "PAIR_LOCAL_REMOVED" and "菜单" in e["task"] for e in self.events))
        self.assertNotIn(generation, json.dumps(self.events))

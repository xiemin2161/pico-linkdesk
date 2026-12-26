import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import wireless as w
from direct_session import Session


class SyncTests(unittest.TestCase):
    token = "a" * 64

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(w, "folder", Path(tmp.name)))
        self.rows = []
        self.enterContext(patch.object(w.events, "_listener", self.rows.append))

    def test_bound_to_active_pair(self):
        session = Session()
        peer = session.peer = {"headsetToken": self.token}
        bridge = session.bridge = Mock(revoked=False)
        session.pending = None
        with patch.object(w, "accept_headset_logs", return_value=(["id"], 1)) as sink, patch.object(w, "pairing_revoked", return_value=False):
            self.assertEqual(session.receive_headset_logs(peer, bridge, ["x"]), ["id"])
            self.assertEqual(session.receive_headset_logs(dict(peer), bridge, ["x"]), [])
            self.assertEqual(session.receive_headset_logs(peer, Mock(), ["x"]), [])
            bridge.revoked = True
            self.assertEqual(session.receive_headset_logs(peer, bridge, ["x"]), [])
            bridge.revoked = False
            session.pending = peer
            self.assertEqual(session.receive_headset_logs(peer, bridge, ["x"]), [])
            sink.assert_called_once_with(self.token, ["x"])

    def test_upgrade_drains_retired_batch_before_new_wireless_events(self):
        ids = [str(uuid.uuid4()) for _ in range(32)]
        old = [f"v=1 id={uid} ts=1700000000000 op=bluetooth_wake step=completed" for uid in ids]
        self.assertEqual(w.accept_headset_logs(self.token, old), (ids, 0))
        self.assertFalse(self.rows)
        new = old[0].replace("bluetooth_wake", "wireless_automatic_enable")
        self.assertEqual(w.accept_headset_logs(self.token, [new]), (ids[:1], 1))
        self.assertEqual(len(self.rows), 1)

    def test_retry_overlap_and_task_boundaries(self):
        for cycle in range(10):
            group = uuid.uuid4()
            ids = [str(uuid.uuid4()) for _ in range(3)]
            lines = [f"v=1 id={uid} ts={1700000000000+i} op=wireless_automatic_enable step={step} "
                     f"group={group} final={int(i == 2)} start=1700000000000"
                     for i, (uid, step) in enumerate(zip(ids, ("started", "approved", "completed")))]
            self.assertEqual(w.accept_headset_logs(self.token, lines[:1]), (ids[:1], 1))
            with patch.object(w.events, "deliver", return_value=False):
                self.assertEqual(w.accept_headset_logs(self.token, lines), (ids[:1], 0))
            self.assertEqual(w.accept_headset_logs(self.token, lines), (ids, 2))
            self.assertEqual(w.accept_headset_logs(self.token, lines), (ids, 0))
            rows = self.rows[-3:]
            self.assertEqual(len({row["taskId"] for row in rows}), 1)
            self.assertEqual([row["terminal"] for row in rows], [False, False, True])
            self.assertEqual([row["state"] for row in rows], ["running", "running", "succeeded"])
            self.assertEqual(rows[-1]["elapsedMs"], 2)
            self.assertEqual(rows[-1]["code"], "HEADSET_WIRELESS_AUTOMATIC_ENABLE__COMPLETED")
            self.assertEqual(w.accept_headset_logs(self.token, [
                {}, None, lines[0]+" secret", lines[1].replace("approved", "invalid"),
                lines[0].replace("start=170", "start=180")]), ([], 0))
        self.assertEqual(len({row["taskId"] for row in self.rows}), 10)
        self.assertEqual(w.accept_headset_logs("b"*64, lines), (ids, 3))
        self.assertEqual(w.accept_headset_logs("../escape", lines), ([], 0))

    def test_reconnect_wait_is_one_task_across_processes(self):
        for outcome in ("success", "pause", "off"):
            trace = w.reconnect_task({})
            trace.emit("等待", "running", "WIFI_AUTO_WAITING", "等待服务")
            w.save_auto(self.token, enabled=True, waiting_task=trace, reconnect_result="WIFI_AUTO_WAITING")
            if outcome == "success":
                w.finish_pending_reconnect(self.token)
            else:
                w.save_auto(self.token, enabled=outcome=="pause", paused=True)
            w.finish_pending_reconnect(self.token)
            self.assertEqual(self.rows[-1]["taskId"], trace.id)
            self.assertEqual(self.rows[-1]["state"], "succeeded" if outcome=="success" else "cancelled")
            self.assertNotIn("waitingTask", w.auto_state(self.token))
        self.assertEqual(len(self.rows), 6)

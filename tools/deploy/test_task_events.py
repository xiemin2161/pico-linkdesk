import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import task_events as events


class TaskEventsTests(unittest.TestCase):
    def test_nested_steps_use_one_task_and_a_single_terminal_event(self):
        emitted = []
        with patch.object(events, "_listener", emitted.append), events.tracked("文件管理", "上传文件"):
            with events.tracked("文件管理", "嵌套操作"):
                with events.phase("处理文件", "FILE_APPLY", "处理中。", "重试。"):
                    pass
        self.assertEqual([row["code"] for row in emitted],
                         ["TASK_STARTED", "FILE_APPLY", "FILE_APPLY_DONE", "TASK_COMPLETED"])
        self.assertEqual(len({row["taskId"] for row in emitted}), 1)
        self.assertEqual(sum(row["terminal"] for row in emitted), 1)
        self.assertTrue(all(events.valid_record(row) for row in emitted))

    def test_failure_records_stage_without_exception_details(self):
        emitted = []
        secret = "192.168.1.33 /Users/name/secret 123-token"
        with patch.object(events, "_listener", emitted.append), self.assertRaisesRegex(ValueError, "secret"):
            with events.tracked("文件管理", "上传文件"):
                with events.phase("处理文件", "FILE_APPLY", "处理中。", "检查连接后重试。"):
                    raise ValueError(secret)
        self.assertEqual(emitted[-2]["code"], "FILE_APPLY_FAILED")
        self.assertTrue(emitted[-1]["terminal"])
        self.assertNotIn(secret, json.dumps(emitted, ensure_ascii=False))

    def test_mailbox_creates_only_complete_independent_events(self):
        with tempfile.TemporaryDirectory(dir=os.getenv("LINKDESK_TEST_WORK")) as root, \
             patch.dict(os.environ, LINKDESK_TASK_EVENTS_DIR=root), patch.object(events, "_listener", None):
            with events.tracked("连接与配对", "核验配对"):
                events.step("收到回执", "succeeded", "PAIR_USB_CONFIRMED", "头显已确认。")
            paths = list(Path(root).iterdir())
            self.assertEqual(len(paths), 3)
            self.assertTrue(all(path.suffix == ".json" for path in paths))
            payload = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
            self.assertEqual(len({row["taskId"] for row in payload}), 1)
            self.assertEqual(sum(row["terminal"] for row in payload), 1)

    def test_application_snapshot_keeps_verified_metadata_and_emits_it_once(self):
        emitted = []
        package = "com.example.guide"
        icon = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/xk0AAAAASUVORK5CYII="
        snapshot = events.application_record(package, "空间导览", icon)
        self.assertEqual(snapshot, dict(package=package, name="空间导览", icon=icon))
        self.assertEqual(events.application_record(package, "空间导览", "invalid")["icon"], "")
        self.assertIsNone(events.application_record("/Users/local", "untrusted", icon))
        with patch.object(events, "_listener", emitted.append), events.tracked("应用管理", "卸载", snapshot) as task:
            task.set_application(package)
            task.emit("阶段", "succeeded", "UNINSTALL_CONFIRMED", "已卸载。")
        self.assertEqual([event.get("application") for event in emitted], [snapshot, None, None])
        self.assertTrue(all(events.valid_record(event) for event in emitted))

    def test_delivery_failure_cannot_abort_operation(self):
        def listener(_):
            raise ValueError("broken diagnostics")
        with patch.object(events, "_listener", listener):
            self.assertEqual(events.execute("其他", "操作", lambda: 42), 42)


if __name__ == "__main__":
    unittest.main()

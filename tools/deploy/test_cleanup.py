import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import cleanup as c

TOKEN = "1" * 64
PACKAGE = "com.example.game"
OBB = "Android/obb/" + PACKAGE + "/main.1." + PACKAGE + ".obb"
APK = "Download/example.apk"
DATA = b"verified"
SHA = hashlib.sha256(DATA).hexdigest()


def item(path=APK, **values):
    return dict(dict(path=path, dir=False, size=len(DATA), inode=1, mtime=1, ctime=1), **values)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("LINKDESK_TEST_WORK"))
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = c.home(self.folder, TOKEN)
        self.adb = Mock(return_value="fs 100 93 7")
        self.rows = [item()]
        self.patch("inventory", return_value=(self.rows, False))
        self.apps = self.patch("installed", return_value=set())
        self.check = self.patch("check_file", return_value=("1:8:1:1", SHA))

    def patch(self, name, **kw):
        p = patch.object(c, name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def invoke(self, action, arg=""):
        return c.run(self.folder, TOKEN, self.adb, action, arg)

    def test_unsafe_never_automatic(self):
        self.rows.extend([item(OBB), item("Movies/game.mp4"), item("Download/demo.tmp"),
                          item("Android/obb/com.game/.linkdesk-abcd.tmp")])
        self.invoke("autoClean", "1")
        result = self.invoke("auto")
        self.assertIn("10%", result["warning"])
        self.assertTrue(all(not r["safe"] and not r["canClean"] for r in result["items"]))
        self.check.assert_not_called()
        self.assertFalse(self.invoke("safe")["trash"])

    def test_scan_summary_and_partial_success(self):
        self.assertFalse(self.invoke("state")["scanned"])
        self.assertFalse(self.invoke("auto")["scanned"])
        self.rows.clear()
        for n in ("a","b"):
            name = "linkdesk-" + n*32 + ".dex"
            c.write(self.root/(name + ".receipt"), dict(path="/data/local/tmp/"+name,
                    created=time.time()-8*c.DAY, sha=SHA))
        state = self.invoke("scan")
        self.assertTrue(state["scanned"])
        self.assertEqual(len(state["items"]), 2)
        self.check.side_effect = [None, RuntimeError("校验失败")]
        result = self.invoke("safe")
        self.assertEqual((result["cleanedCount"], result["cleanedBytes"]), (1,8))
        self.assertEqual(len(result["items"]), 1)
        self.assertIn("1 项", result["warning"])
        self.assertEqual((result["totalCleanedBytes"],result["totalCleanedCount"]), (8,1))
        self.assertEqual(self.invoke("state")["cleanedBytes"], 0)
        self.check.side_effect = None
        self.assertFalse(self.invoke("auto")["scanned"])

    def test_empty_and_only_protected_do_not_report_cleaned_bytes(self):
        self.rows[:] = [item("Movies/my.mp4", size=900000000)]
        state = self.invoke("scan")
        self.assertTrue(state["scanned"])
        self.assertEqual(sum(i["size"] for i in state["items"] if i["canClean"]), 0)
        self.assertEqual(self.invoke("safe")["cleanedCount"], 0)
        self.rows.clear()
        self.assertEqual(self.invoke("scan")["items"], [])

    def test_legacy_history_and_new_cleanups_only_count_once(self):
        history = ["2026-12-19 13:00  " + event for event in (
            "已备份并清理 300 字节 · Download/1.apk", "清理工具残留 2 字节 · helper",
            "已还原，电脑备份仍保留 · Download/1.apk", "未确认移除，已保留电脑备份")]
        c.write(self.root / "review.json", dict(history=history, cleanedCount=8, cleanedBytes=900))
        for op in ("state","scan","safe","state"):
            result = self.invoke(op)
            self.assertEqual((result["totalCleanedCount"],result["totalCleanedBytes"]), (2,302))
            self.assertEqual((result["cleanedCount"],result["cleanedBytes"]), (0,0))
        self.assertEqual(c.run(self.folder, "b"*64, self.adb, "state")["totalCleanedCount"], 0)

    def test_home_never_acts_on_manual_review_or_protected_entries(self):
        state = self.invoke("scan")
        self.assertTrue(state["items"][0]["canClean"])
        self.check.reset_mock()
        with patch.object(c.device_files, "run") as transfer:
            result = self.invoke("safe")
            self.assertEqual(result["items"],state["items"])
            self.assertEqual(result["totalCleanedBytes"],0)
            self.check.assert_not_called()
            transfer.assert_not_called()

    def test_totals_outlive_history_and_support_multiple_batches(self):
        self.rows.clear()
        for attempt in range(2):
            name = "linkdesk-" + str(attempt)*32 + ".dex"
            c.write(self.root/(name+".receipt"), dict(path="/data/local/tmp/"+name,
                    created=time.time()-8*c.DAY, sha=SHA))
            self.invoke("scan")
            result = self.invoke("safe")
            self.assertEqual((result["cleanedCount"],result["cleanedBytes"]), (1,8))
            self.assertEqual(result["totalCleanedCount"],attempt+1)
            result["history"] = ["older"]*100
            c.write(self.root/"review.json",result)
        self.assertEqual(self.invoke("state")["totalCleanedBytes"],16)

    def test_disable_scan(self):
        self.invoke("autoScan", "0")
        self.invoke("autoClean", "1")
        self.assertFalse(self.invoke("auto")["items"])
        c.inventory.assert_not_called()

    def test_media_private_and_unknown_protected(self):
        for path in ("DCIM/x.jpg", "Download/backup.zip", "SavedGames/save.apk",
                     "Android/obb/com.game/.linkdesk-123.tmp", "Android/data/com.game"):
            row = c.classify(item(path, size=10**9, dir=path.endswith("com.game")), set(), [])
            self.assertTrue(not row or not row[2])
        for apps in [None, {PACKAGE}]:
            self.assertIsNone(c.classify(item(OBB), apps, []))

    def test_protected_subtree_and_stale_id(self):
        old = self.invoke("scan")["items"][0]
        self.invoke("protect", "/sdcard/download/")
        self.assertFalse(self.invoke("scan")["items"])
        with self.assertRaises(RuntimeError):
            self.invoke("clean", old["id"])
        self.invoke("unprotect", "download")
        self.assertTrue(self.invoke("scan")["items"])

    def test_protection_does_not_replay_scan_warning(self):
        warning = "系统缓存权限受限，仅检查可写的影音缓存"
        c.write(self.root / "review.json", dict(warning=warning, cacheStatus=warning))
        for action, expected in (("protect", "锁定成功"), ("unprotect", "解锁成功")):
            result = self.invoke(action, "Download/example.apk")
            self.assertEqual(result["message"], expected)
            self.assertEqual(result["warning"], "")
            state = self.invoke("state")
            self.assertEqual(state["warning"], "")
            self.assertEqual(state["cacheStatus"], warning)
            self.assertEqual(c.protected("Download/example.apk", state["protected"]), action == "protect")
        with self.assertRaises(RuntimeError):
            self.invoke("protect", "/storage/invalid")

    def test_file_protection_persists_and_unprotect_normalizes(self):
        path = "Download/Deep/Nested/file.apk "
        self.invoke("protect", path)
        self.invoke("protect", "/sdcard/download/deep/nested/FILE.apk ")
        self.assertEqual(self.invoke("state")["protected"], [path])
        self.assertTrue(c.protected(path, self.invoke("state")["protected"]))
        self.assertFalse(c.protected(path.rstrip(), self.invoke("state")["protected"]))
        self.invoke("unprotect", "/sdcard/download/deep/nested/FILE.apk ")
        self.assertFalse(self.invoke("state")["protected"])

    def test_external_absolute_path_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.invoke("protect", "/storage/AB-CD/Download")
        self.assertFalse(self.invoke("state")["protected"])

    def test_parent_protection_inherits_at_any_depth(self):
        self.invoke("protect", "Download/Deep")
        rules = self.invoke("state")["protected"]
        self.assertTrue(c.protected("Download/Deep/a/b/file.apk", rules))
        self.assertFalse(c.protected("Download/Deeper/file.apk", rules))

    def test_reinstalled_package_is_skipped(self):
        self.rows[:] = [item(OBB)]
        row = self.invoke("scan")["items"][0]
        self.apps.return_value = {PACKAGE}
        with self.assertRaises(RuntimeError):
            self.invoke("clean", row["id"])
        self.assertEqual(self.check.call_count, 1)

    def test_changed_digest_is_skipped(self):
        row = self.invoke("scan")["items"][0]
        self.check.return_value = ("1:8:1:1", "b"*64)
        with self.assertRaises(RuntimeError):
            self.invoke("clean", row["id"])
        self.assertFalse(self.invoke("state")["trash"])

    def test_unverified_backup_never_removes_source(self):
        row = self.invoke("scan")["items"][0]
        with patch.object(c.device_files, "run", side_effect=lambda a, b, d, f: Path(f).write_bytes(b"short")):
            with self.assertRaises(RuntimeError):
                self.invoke("clean", row["id"])
        self.assertFalse(any(len(call.args)>2 for call in self.check.call_args_list))

    def test_interrupted_removal_records_recovery_without_claiming_success(self):
        row = self.invoke("scan")["items"][0]
        self.check.side_effect = [("1:8:1:1", SHA), RuntimeError("文件变化")]
        with patch.object(c.device_files, "run", side_effect=lambda a, b, d, f: Path(f).write_bytes(DATA)):
            state = self.invoke("clean", row["id"])
        self.assertEqual((state["cleanedCount"], state["cleanedBytes"]), (0,0))
        self.assertIn("未确认移除", state["warning"])
        self.assertIn("Download/LinkDesk-Recovery-", state["trash"][0]["reason"])
        self.assertTrue((self.root/(row["id"] + ".backup")).exists())
        self.assertFalse(c.classify(item("Download/LinkDesk-Recovery-ab.bak"), set(), [])[2])

    def test_recovery_and_explicit_purge(self):
        row = self.invoke("scan")["items"][0]
        def transfer(adb, action, remote, local):
            if action == "download":
                Path(local).write_bytes(DATA)
            else:
                self.assertEqual(Path(local).read_bytes(), DATA)
        with patch.object(c.device_files, "run", side_effect=transfer):
            state = self.invoke("clean", row["id"])
            self.assertEqual((state["cleanedCount"], state["cleanedBytes"]), (1,len(DATA)))
            self.assertEqual(len(state["trash"]), 1)
            self.assertFalse(state["items"])
            state["warning"] = "系统缓存权限受限，仅检查可写的影音缓存"
            state["cacheStatus"] = state["warning"]
            c.write(self.root / "review.json", state)
            restored = self.invoke("restore", row["id"])
            self.assertTrue(restored["trash"])
            self.assertEqual(restored["warning"], "")
            self.assertEqual(self.invoke("state")["warning"], "")
            self.assertEqual(self.invoke("state")["cacheStatus"], state["cacheStatus"])
            self.assertFalse(self.invoke("purge", row["id"])["trash"])
            current = self.invoke("state")
            self.assertEqual(len(current["history"]), 3)
            self.assertEqual((current["totalCleanedCount"],current["totalCleanedBytes"]), (1,len(DATA)))

    def test_safe_requires_local_expired_matching_receipt(self):
        self.rows.clear()
        self.invoke("autoClean", "1")
        remote = "/data/local/tmp/linkdesk-" + "2"*32 + ".dex"
        receipt = self.root / (Path(remote).name + ".receipt")
        def attempt(age, sha):
            c.write(receipt, dict(path=remote, created=time.time()-age, sha=sha))
            self.invoke("auto")
            return any(len(call.args)>2 for call in self.check.call_args_list)
        self.assertFalse(attempt(1, SHA))
        self.assertFalse(attempt(8*c.DAY, "b"*64))
        self.assertTrue(attempt(8*c.DAY, SHA))
        self.assertFalse(receipt.exists())

    def test_trash_never_crosses_devices(self):
        row = self.invoke("scan")["items"][0]
        with self.assertRaises(RuntimeError):
            c.run(self.folder, "a"*64, self.adb, "clean", row["id"])
        with self.assertRaises(RuntimeError):
            self.invoke("purge", "../bad")


class Profiles(unittest.TestCase):
    def test_other_profiles_and_incomplete_listing(self):
        users = "Users:\n UserInfo{0:x:13} running\n UserInfo{10:y:5}"
        self.assertIn(PACKAGE, c.installed(Mock(side_effect=[users,"package:android","package:android\npackage:"+PACKAGE])))
        self.assertIsNone(c.installed(Mock(side_effect=[users,"package:android","denied"])))


class CacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("LINKDESK_TEST_WORK"))
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.adb = Mock(return_value="fs 100 50 50")
        self.row = dict(uid=10125, installed=101, size=300, active=False, name="测试", package=PACKAGE)
        for key, value in (("inventory", ([], False)), ("installed", set()),
                           ("cache_snapshot", ({PACKAGE:self.row}, 0))):
            patcher = patch.object(c, key, return_value=value)
            self.addCleanup(patcher.stop)
            setattr(self, key, patcher.start())

    def run_op(self, op, arg=""):
        return c.run(self.folder, TOKEN, self.adb, op, arg)

    def test_measured_delta_not_scan_estimate(self):
        self.assertEqual(self.run_op("scan")["items"][0]["size"], 300)
        self.cache_snapshot.side_effect = [({PACKAGE:dict(self.row, size=260)},0),
                                           ({PACKAGE:dict(self.row, size=60)},0)]
        self.adb.return_value = "Success"
        result = self.run_op("safe")
        self.assertEqual((result["cleanedApps"],result["cleanedBytes"],result["cleanedCount"]), (1,200,0))
        self.assertEqual(self.run_op("state")["totalCleanedApps"], 1)
        self.assertEqual(result["items"][0]["size"],60)
        self.assertEqual(self.run_op("state")["cleanedApps"], 0)
        commands = [call.args[2] for call in self.adb.call_args_list if call.args[:2] == ("shell","-T")]
        self.assertEqual(len(commands), 1)
        self.assertTrue(commands[0].endswith("pm clear --cache-only --user 0 " + PACKAGE))

    def test_auto_never_evicts(self):
        self.run_op("autoClean", "1")
        self.run_op("auto")
        self.cache_snapshot.assert_not_called()

    def test_recheck(self):
        for change in (dict(active=True),dict(installed=102),dict(uid=10126),dict(size=0)):
            self.cache_snapshot.return_value = ({PACKAGE:self.row},0)
            self.run_op("scan")
            self.cache_snapshot.return_value = ({PACKAGE:dict(self.row,**change)},0)
            self.adb.reset_mock()
            self.assertEqual(self.run_op("safe")["cleanedApps"],0)
            self.assertFalse(any(call.args[:2] == ("shell","-T") for call in self.adb.call_args_list))

    def test_protect_subdirectory(self):
        self.run_op("scan")
        self.run_op("protect","Android/data/"+PACKAGE+"/cache/offline")
        self.assertFalse(self.run_op("safe")["cleanedApps"])
        self.assertFalse(self.run_op("scan")["items"])

    def test_unverified_or_no_gain(self):
        for response in ("Failure", "Success"):
            self.adb.return_value = "fs 100 50 50"
            self.run_op("scan")
            self.adb.return_value = response
            result = self.run_op("safe")
            self.assertEqual(result["cleanedBytes"],0)
            self.assertIn("未", result["warning"])
        self.adb.return_value = "fs 100 50 50"
        self.cache_snapshot.side_effect = RuntimeError()
        self.assertTrue(self.run_op("scan")["cacheStatus"])


    def test_external_snapshot_and_confirmed_deletes(self):
        import json
        source = dict(self.row, snapshot="a"*43+"=")
        self.cache_snapshot.return_value = ({PACKAGE:source},0)
        self.run_op("scan")
        self.cache_snapshot.return_value = ({PACKAGE:dict(source,snapshot="b"*43+"=")},0)
        with patch.object(c,"run_catalog") as helper:
            self.assertTrue(self.run_op("safe")["unverified"])
            helper.assert_not_called()
            helper.return_value = json.dumps(dict(snapshot=source["snapshot"],removed=210,count=2))
            self.cache_snapshot.side_effect = [({PACKAGE:source},0),({PACKAGE:dict(source,size=110)},0)]
            result = self.run_op("safe")
            self.assertEqual((result["cleanedBytes"],result["cleanedCount"],result["cleanedApps"]), (190,2,1))
            self.assertEqual(helper.call_args.args[3],"--evict")
            self.assertFalse(any("pm clear" in str(call) for call in self.adb.call_args_list))


class CacheGuards(unittest.TestCase):
    def test_help_alone_does_not_enable_system_clear(self):
        adb = Mock(side_effect=["  clear [--cache-only] PACKAGE", "android.permission.DELETE_CACHE_FILES: granted=true","0","UID 0 2000"])
        with patch.object(c, "run_catalog", return_value="CACHES 0") as helper:
            c.cache_snapshot(adb,None,TOKEN)
            self.assertEqual(helper.call_args.args[-1], "--external")


    def test_no_plain_clear_fallback(self):
        adb = Mock(return_value="  clear [--user USER_ID] PACKAGE")
        with self.assertRaises(RuntimeError):
            c.cache_snapshot(adb, None, TOKEN)
        self.assertFalse(any("pm clear" in str(call) for call in adb.call_args_list))
        with self.assertRaises(ValueError):
            c.cache_command("bad.app;echo",10001)

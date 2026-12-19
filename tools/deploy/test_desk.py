import os
import unittest
from unittest.mock import patch, Mock

os.environ.setdefault('FORGE_ROOT', os.getcwd())
import desk
import packages
import wireless as w


class AppCatalogTests(unittest.TestCase):
    def fetch(self, result):
        adb = Mock(side_effect=["package:com.example.demo", "", "", result, ""])
        with patch.object(desk, "bind", return_value=("key", "pico", adb)), patch.object(desk.Path, "is_file", return_value=True):
            items = desk.apps("key")
        self.assertEqual(adb.call_args.args[:3], ("shell","rm","-f"))
        self.assertEqual(adb.call_args.args[-1], adb.call_args_list[1].args[-1])
        return items

    def test_display_and_target(self):
        self.assertEqual(self.fetch('{"package":"com.example.demo","name":"测试应用","icon":"YWJj","size":8100000000}'),
                         [dict(package="com.example.demo",name="测试应用",icon="YWJj",size=8100000000)])

    def test_restricted_firmware(self):
        self.assertEqual(self.fetch(RuntimeError("受限"))[0]["size"], -1)

    def test_cannot_add_an_unlisted_package(self):
        items = self.fetch('{"package":"com.unknown","name":"无关应用","size":42}')
        self.assertEqual([x["package"] for x in items],["com.example.demo"])


class Diagnostics(unittest.TestCase):
    def test_vr_entry_and_latest_exit(self):
        adb = Mock(side_effect=["package:com.example.app", "No activity found",
                               "com.example.app/.VR", "reason=5 (CRASH NATIVE) reason=6 (ANR)"])
        with patch.object(desk, "bind", return_value=("key", "pico", adb)):
            self.assertEqual(desk.diagnose("key", "com.example.app"), "已安装 · 有 VR 入口 · 最近退出原因：原生库崩溃")

    def test_missing_history(self):
        adb = Mock(side_effect=["package:com.example.app", "com.example.app/.Main", ""])
        with patch.object(desk, "bind", return_value=("key", "pico", adb)):
            self.assertIn("未读到退出记录", desk.diagnose("key", "com.example.app"))

    def test_disconnect_hides_transport_details(self):
        with patch.object(desk, "bind", side_effect=OSError("private")):
            with self.assertRaisesRegex(RuntimeError, "^诊断中断，请检查头显连接后重试。$"):
                desk.diagnose("key", "com.example.app")

    def test_changed_headset(self):
        adb = Mock(side_effect=["package:com.example.app", "com.example.app/.Main", ""])
        with patch.object(desk, "bind", side_effect=[("key","pico",adb), RuntimeError("目标头显已变化")]):
            with self.assertRaisesRegex(RuntimeError, "变化"):
                desk.diagnose("key", "com.example.app")

    def test_unlisted_package(self):
        adb = Mock(return_value="package:com.example.app")
        with patch.object(desk, "bind", return_value=("key", "pico", adb)):
            with self.assertRaisesRegex(RuntimeError, "未列出"):
                desk.diagnose("key", "com.other.app")
        self.assertEqual(adb.call_count, 1)


class ConnectionRecovery(unittest.TestCase):
    def test_route_fallback_reuses_another_server(self):
        with patch.object(w, 'via', side_effect=['No route to host','connected']), \
             patch.object(w, 'peers',return_value=[['headset:5555','device']]), \
             patch.object(w,'network_server') as start:
            self.assertEqual(w.connect_route(1111,[1111,2222],'headset:5555'),2222)
            start.assert_not_called()

    def test_private_fallback_once_only(self):
        path = Mock()
        path.read_text.side_effect = [FileNotFoundError(), '3333']
        from unittest.mock import MagicMock
        directory = MagicMock()
        directory.__truediv__.return_value = path
        with patch.object(w, 'folder',directory), patch.object(w.socket,'create_connection'), \
             patch.object(w, 'via',return_value='No route to host'), \
             patch.object(w, 'peers',return_value=[['headset:5555','device']]), \
             patch.object(w,'network_server',return_value=3333) as start:
            self.assertEqual(w.connect_route(1111,[1111,2222],'headset:5555'),3333)
            with self.assertRaisesRegex(RuntimeError, '隐私'):
                w.connect_route(1111,[1111,2222,3333],'headset:5555')
            start.assert_called_once()

    def test_binding_change_blocks_uninstall(self):
        with patch.object(w,'run',return_value=('new','Quest 3',123,'dev')), \
             patch.object(desk.subprocess,'Popen') as child:
            with self.assertRaisesRegex(RuntimeError,'变化'):
                desk.uninstall('old','com.example.app')
            child.assert_not_called()

    def test_retry_requires_same_headset(self):
        route = ("known", "pico", 123, "127.0.0.1:5555")
        with patch.object(w, "run", return_value=route), patch.object(w, "via") as reconnect, \
             patch.object(w, "identity", side_effect=[desk.subprocess.CalledProcessError(1, "adb"), ("other","pico")]), \
             patch.object(desk.subprocess, "Popen") as child:
            with self.assertRaisesRegex(RuntimeError, "变化"):
                desk.bind("known")[2]("push","file","remote")
            reconnect.assert_called_once()
            child.assert_not_called()

    def test_install_never_retried_after_disconnect(self):
        with patch.object(w, "run", return_value=("known", "pico", 123, "127.0.0.1:5555")), \
             patch.object(w, "identity", side_effect=desk.subprocess.TimeoutExpired("adb", 12)), \
             patch.object(w, "via") as reconnect:
            with self.assertRaisesRegex(RuntimeError, "重连"):
                desk.bind("known")[2]("install","-r","file")
            reconnect.assert_not_called()

    def test_commit_protected_against_late_cancel(self):
        cancel = [False]
        def fake_bind(token, stopped):
            return token, 'pico', stopped
        def fake_install(path, stopped, vendor, emit, cancelled, *, original=False, follow=False):
            emit(78,'正在安装 APK')
            cancel[0] = True
            emit(95,'正在应用已校验的 OBB')
            self.assertFalse(stopped())
        with patch.object(desk,'bind',fake_bind), patch.object(packages,'install',fake_install):
            desk.install('known','a.apk',lambda *_:None,lambda:cancel[0])


if __name__ == '__main__':
    unittest.main()


class DeepCleaningTests(unittest.TestCase):
    package = 'com.example.player'
    component = 'com.android.settings/.Settings$AppStorageSettingsActivity'

    def setUp(self):
        self.adb = Mock(side_effect=self.invoke)
        self.rules = []
        self.processes = 'UID 0 2000'
        self.target = self.package
        self.resolver = self.component
        self.row = dict(package=self.package, cacheSize=500, cacheUid=10100)
        for p in (patch.object(desk, 'bind', return_value=('key','pico',self.adb)),
                  patch.object(desk.cleanup, 'run_catalog', side_effect=lambda *a: desk.json.dumps(self.row)),
                  patch.object(desk.cleanup, 'run', return_value=dict(protected=self.rules))):
            p.start()
            self.addCleanup(p.stop)

    def invoke(self, *args, **kw):
        self.assertTrue(args[0] == 'shell')
        if args[1:4] == ('pm','list','packages'):
            return 'package:' + self.package
        self.assertTrue(kw['verify'])
        if args[1:3] == ('am','get-current-user'):
            return '0'
        if args[1] == 'ps':
            return self.processes
        if args[1:4] == ('cmd','package','resolve-activity'):
            return self.resolver
        if args[1:3] == ('am','start'):
            self.assertIn('package:'+self.package, args)
            return 'Status: ok'
        if args[1:] == ('dumpsys','activity','activities'):
            line = 'ActivityRecord{abc u0 ' + self.component + ' t55}'
            return ('topResumedActivity=' + line + '\n* Hist  #0: ' + line +
                    '\n  Intent { act=com.android.settings.APP_STORAGE_SETTINGS dat=package:' + self.target + ' }')
        self.fail('unexpected command')

    def test_only_opens_storage(self):
        result = desk.deep('key',self.package)
        self.assertIn('只点', result['message'])
        self.assertEqual(result['before'], 500)
        self.assertFalse(any('clear' in str(call) or 'input' in str(call) for call in self.adb.call_args_list))

    def test_wrong_target_is_not_success(self):
        self.target += '.other'
        with self.assertRaises(RuntimeError):
            desk.deep('key',self.package)

    def test_fail_closed(self):
        for case in ('protected','active','resolver','empty','no_uid'):
            self.rules[:] = ['Android/data/'+self.package+'/files'] if case=='protected' else []
            self.processes = 'UID 0 10100' if case=='active' else 'UID 0'
            self.resolver = 'untrusted/.Activity' if case=='resolver' else self.component
            self.row.update(cacheSize=0 if case=='empty' else 10,cacheUid=None if case=='no_uid' else 10100)
            with self.assertRaises(RuntimeError):
                desk.deep('key',self.package)
        self.assertFalse(any('start' in call.args for call in self.adb.call_args_list))

    def test_invalid_input(self):
        for token, pkg in [('',self.package),('key','com.example.invalid;foo'),('key','com.unlisted.app')]:
            with self.assertRaises(RuntimeError):
                desk.deep(token,pkg)

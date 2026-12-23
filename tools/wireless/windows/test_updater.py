from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request

import updater


class Response(BytesIO):
    status = 200


def release(tag="v0.23.0", content=b"installer"):
    name = f"VR-LinkDesk-Windows-x64-{tag[1:]}-Setup.exe"
    asset = {"name": name, "size": len(content), "digest": f"sha256:{sha256(content).hexdigest()}",
             "state": "uploaded", "browser_download_url": f"{updater.HOME_PAGE}/releases/download/{tag}/{name}"}
    return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [asset]}


class UpdateTests(unittest.TestCase):
    def test_only_newer_formal_release(self):
        update = updater.select_update(release("v0.23.10"), "0.23.9")
        self.assertEqual(update.version, "0.23.10")
        self.assertEqual(update.name, "VR-LinkDesk-Windows-x64-0.23.10-Setup.exe")
        for payload in (release(), dict(release("v1.0.0"), draft=True), dict(release("v1.0.0"), prerelease=True)):
            self.assertIsNone(updater.select_update(payload, "0.23.0"))
        self.assertIsNone(updater.select_update(release(), "0.23.1"))
        for tag in ("0.23.0", "V0.23.0", "v0.23", "v0.23.1.0", "v0.23.0-rc.1", "v０.23.0", "v01.2.3"):
            with self.subTest(tag=tag), self.assertRaises(updater.UpdateError):
                updater.select_update(release(tag), "0.22.0")

    def test_requires_unique_exact_asset_with_trusted_metadata(self):
        for field, value in (("digest", None), ("digest", "sha256:" + "g" * 64),
                             ("size", 0), ("size", updater.MAX_INSTALLER + 1), ("size", True),
                             ("name", "unofficial.exe"), ("state", "new"),
                             ("browser_download_url", "https://github.com/other/repo/releases/download/fake.exe")):
            with self.subTest(field=field, value=value), self.assertRaises(updater.UpdateError):
                payload = release()
                payload["assets"][0][field] = value
                updater.select_update(payload, "0.22.0")
        payload = release()
        payload["assets"] *= 2
        with self.assertRaises(updater.UpdateError):
            updater.select_update(payload, "0.22.0")

    def test_check_uses_fixed_latest_api_and_bounds_response(self):
        with patch.object(updater, "build_opener") as opener:
            opener.return_value.open.return_value = Response(json.dumps(release()).encode())
            self.assertEqual(updater.check_latest("0.22.0").version, "0.23.0")
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, updater.LATEST_RELEASE)
            self.assertFalse(opener.call_args.args[0].hosts)
            opener.return_value.open.return_value = Response(b" " * (updater.MAX_METADATA + 1))
            with self.assertRaises(updater.UpdateError):
                updater.check_latest("0.22.0")

    def test_redirect_policy(self):
        origin = Request(f"{updater.HOME_PAGE}/releases/download/v1.0.0/file.exe")
        handler = updater.TrustedRedirect(updater.ASSET_HOSTS)
        for host in updater.ASSET_HOSTS:
            target = f"https://{host}/file.exe?signature=token"
            redirected = handler.redirect_request(origin, None, 302, "Found", {}, target)
            self.assertEqual(redirected.full_url, target)
        for target in ("http://release-assets.githubusercontent.com/file.exe", "https://evil.example/file.exe",
                       "https://release-assets.githubusercontent.com.evil.example/x",
                       "https://evil.example@release-assets.githubusercontent.com/x",
                       "https://release-assets.githubusercontent.com:444/x", "https://github.com/other/repo/x"):
            with self.subTest(target=target), self.assertRaises(updater.UpdateError):
                handler.redirect_request(origin, None, 302, "Found", {}, target)

    def test_download_requires_size_and_digest_and_cleans_failures(self):
        update = updater.select_update(release(), "0.22.0")
        with TemporaryDirectory() as parent, patch.object(updater, "build_opener") as opener:
            from tempfile import mkdtemp
            with patch.object(updater, "update_cache", return_value=Path(parent)):
                for content in (b"tamper!!!", b"short", b"installer+"):
                    with self.subTest(content=content), self.assertRaises(updater.UpdateError):
                        opener.return_value.open.return_value = Response(content)
                        updater.download(update)
                    self.assertFalse(list(Path(parent).rglob("*.exe")))
                opener.return_value.open.return_value = Response(b"installer")
                installer = updater.download(update)
                self.assertEqual(installer.name, update.name)
                self.assertEqual(installer.read_bytes(), b"installer")
                updater.discard(installer)
                self.assertEqual(list(Path(parent).iterdir()), [])

    def test_download_reports_written_bytes_before_verification(self):
        content = b"D" * (128 * 1024 + 31)
        update = updater.select_update(release(content=content), "0.22.0")
        progress = Mock()
        with TemporaryDirectory() as parent, patch.object(updater, "build_opener") as opener:
            from tempfile import mkdtemp
            opener.return_value.open.return_value = Response(content)
            with patch.object(updater, "update_cache", return_value=Path(parent)):
                installer = updater.download(update, progress=progress)
            self.assertEqual([call.args for call in progress.call_args_list],
                             [(0, len(content)), (128 * 1024, len(content)),
                              (len(content), len(content)), (0, None)])
            self.assertEqual(installer.read_bytes(), content)
            updater.discard(installer)

    def test_resume_after_interruption(self):
        update = updater.select_update(release(), "0.22.0")
        with TemporaryDirectory() as parent, patch.object(updater, "update_cache", return_value=Path(parent)), patch.object(updater, "build_opener") as opener:
            fetch = opener.return_value.open
            fetch.return_value = Response(b"inst")
            with self.assertRaises(updater.UpdateError):
                updater.download(update)
            part = Response(b"aller")
            part.status = 206
            part.headers = {"Content-Range":"bytes 3-8/9"}
            fetch.return_value = part
            with self.assertRaises(updater.UpdateError):
                updater.download(update)
            part = Response(b"aller")
            part.status = 206
            part.headers = {"Content-Range":"bytes 4-8/9"}
            fetch.return_value = part
            installer = updater.download(update)
            self.assertEqual(fetch.call_args.args[0].get_header("Range"), "bytes=4-")
            self.assertEqual(installer.read_bytes(), b"installer")

    def test_launch_runs_only_the_gui_installer(self):
        installer = Path("test") / "VR-LinkDesk-Windows-x64-0.23.0-Setup.exe"
        with patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), patch.object(subprocess, "Popen") as spawn:
            updater.launch(installer)
        spawn.assert_called_once_with([str(installer), "/LINKDESKUPDATE"], cwd=installer.parent, creationflags=0x08000000,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    unittest.main()

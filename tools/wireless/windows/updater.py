"""Fetch and verify the official VR LinkDesk Windows installer."""
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
import re
import subprocess
from tempfile import mkdtemp
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


HOME_PAGE = "https://github.com/xiemin2161/vr-linkdesk"
LATEST_RELEASE = "https://api.github.com/repos/xiemin2161/vr-linkdesk/releases/latest"
ASSET_HOSTS = frozenset({"release-assets.githubusercontent.com", "objects.githubusercontent.com"})
MAX_METADATA = 1024 * 1024
MAX_INSTALLER = 256 * 1024 * 1024
SOCKET_TIMEOUT = 8
VERSION = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Update:
    version: str
    name: str
    url: str
    size: int
    digest: str


class TrustedRedirect(HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            url = urlsplit(newurl)
            trusted = (url.scheme == "https" and url.hostname in self.hosts and url.port in (None, 443)
                       and url.username is None and url.password is None)
        except ValueError:
            trusted = False
        if not trusted:
            raise UpdateError("已阻止跳转到未经允许的更新地址。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def response_chunks(response, limit, seconds):
    expires = monotonic() + seconds
    received = 0
    while True:
        if monotonic() >= expires:
            raise UpdateError("更新下载超时，请重试。")
        data = response.read1(min(128 * 1024, limit - received + 1))
        if not data:
            return
        received += len(data)
        if received > limit:
            raise UpdateError("更新文件超出允许大小。")
        yield data


def select_update(release, current):
    installed = VERSION.fullmatch(current)
    if not installed or not isinstance(release, dict):
        raise UpdateError("无法识别版本信息。")
    if release.get("draft") is True or release.get("prerelease") is True:
        return None
    if release.get("draft") is not False or release.get("prerelease") is not False:
        raise UpdateError("无法核实发布状态。")
    tag = release.get("tag_name")
    latest = VERSION.fullmatch(tag[1:]) if isinstance(tag, str) and tag.startswith("v") else None
    if not latest:
        raise UpdateError("正式发布的版本标签格式有误。")
    if tuple(map(int, latest.groups())) <= tuple(map(int, installed.groups())):
        return None
    version = latest.group()
    name = f"VR-LinkDesk-Windows-x64-{version}-Setup.exe"
    url = f"{HOME_PAGE}/releases/download/{tag}/{name}"
    assets = release.get("assets")
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name] if isinstance(assets, list) else []
    if len(matches) != 1:
        raise UpdateError(f"新版 {version} 缺少可用的 Windows 安装包。")
    asset = matches[0]
    size = asset.get("size")
    digest = asset.get("digest")
    if asset.get("state") != "uploaded" or asset.get("browser_download_url") != url:
        raise UpdateError("Windows 安装包的发布地址或状态无效。")
    if type(size) is not int or not 0 < size <= MAX_INSTALLER:
        raise UpdateError("Windows 安装包的发布大小无效。")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise UpdateError("正式发布未提供有效的 SHA-256 校验值。")
    return Update(version, name, url, size, digest[7:].lower())


def check_latest(current):
    request = Request(LATEST_RELEASE, headers={"Accept": "application/vnd.github+json",
                                              "X-GitHub-Api-Version": "2022-11-28",
                                              "User-Agent": "VR LinkDesk"})
    try:
        with build_opener(TrustedRedirect(())).open(request, timeout=SOCKET_TIMEOUT) as response:
            release = json.loads(b"".join(response_chunks(response, MAX_METADATA, 15)))
    except (OSError, HTTPException, ValueError, RecursionError) as error:
        raise UpdateError("暂时无法读取 GitHub 正式发布信息，请稍后重试。") from error
    return select_update(release, current)


def download(update, *, progress=None):
    directory = None
    installer = None
    verified = False
    try:
        directory = Path(mkdtemp(prefix="VR-LinkDesk-Update-"))
        installer = directory / update.name
        digest = sha256()
        request = Request(update.url, headers={"User-Agent": "VR LinkDesk"})
        with build_opener(TrustedRedirect(ASSET_HOSTS)).open(request, timeout=SOCKET_TIMEOUT) as response:
            if response.status != 200:
                raise UpdateError("未能下载完整的 Windows 安装包。")
            with installer.open("xb") as output:
                if progress is not None:
                    progress(0, update.size)
                for data in response_chunks(response, update.size, 240):
                    output.write(data)
                    digest.update(data)
                    if progress is not None:
                        progress(output.tell(), update.size)
                if progress is not None:
                    progress(0, None)
                if output.tell() != update.size or digest.hexdigest() != update.digest:
                    raise UpdateError("安装包大小或 SHA-256 校验不一致，请重新检测更新。")
        verified = True
        return installer
    except (OSError, HTTPException, ValueError) as error:
        raise UpdateError("未能下载 Windows 安装包，请检查网络和磁盘空间后重试。") from error
    finally:
        if not verified and directory is not None:
            discard(installer)


def discard(installer):
    try:
        installer.unlink(missing_ok=True)
        installer.parent.rmdir()
    except OSError:
        pass


def launch(installer):
    subprocess.Popen([str(installer), "/LINKDESKUPDATE"], cwd=installer.parent, creationflags=subprocess.CREATE_NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

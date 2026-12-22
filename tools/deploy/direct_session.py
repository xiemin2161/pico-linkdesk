"""One explicitly paired companion per computer. USB is used only for setup."""
import base64
import json
import os
from pathlib import Path
import re
import secrets
import socket
import shlex
import time
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
import wireless as w
import desk
from direct_link import Bridge, HEX_ID, ProtocolError

FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
HOME = w.DIRECT_FOLDER
CONFIG = HOME / "peer.json"
HEARTBEAT_INTERVAL = 10


def private_file(path, data):
    with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(data)


def identity():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert, key = HOME / "server.pem", HOME / "server.key"
    if not (cert.exists() and key.exists()):
        with tempfile.TemporaryDirectory(dir=HOME) as scratch:
            scratch = Path(scratch)
            store = scratch / "identity.p12"
            password = secrets.token_hex(32)
            def java(tool, *args):
                exe = ROOT / "jre/bin" / (tool + ".exe" if w.windows else tool)
                return subprocess.run([str(exe), *args], check=True, timeout=30, cwd=scratch,
                                      input=password.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      creationflags=FLAGS, env=dict(os.environ, VRLD_STORE=password)).stdout
            java("keytool", "-genkeypair", "-alias", "direct", "-keyalg", "RSA", "-keysize", "2048",
                 "-dname", "CN=VR LinkDesk", "-validity", "3650", "-storetype", "PKCS12",
                 "-storepass:env", "VRLD_STORE", "-keystore", str(store))
            public, secret = java("java", "-cp", str(ROOT / "linkdesk.jar"), "LinkDeskIdentity", str(store)).splitlines()
            for path, label, data in ((key, b"PRIVATE KEY", secret), (cert, b"CERTIFICATE", public)):
                temp = scratch / path.name
                private_file(temp, b"-----BEGIN " + label + b"-----\n" + base64.encodebytes(base64.b64decode(data))
                             + b"-----END " + label + b"-----\n")
                temp.replace(path)
    return cert, key, w.certificate_pin(cert)


def route(ip):
    w.address(ip)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((ip, 43821))
        host = sock.getsockname()[0]
    w.address(host)
    return host


def verified_usb(token):
    if not token or not re.fullmatch(r"[0-9a-f]{64}", token):
        raise RuntimeError("请先用 USB 连接并允许调试。")
    current, _, server, device = w.run("usb-target")
    if current != token:
        raise RuntimeError("USB 头显已变化，请重新配对。")
    fields = w.shell(device, "ip", "-4", "-o", "addr", "show", "wlan0", server=server).split()
    try:
        return server, device, route(fields[fields.index("inet")+1].split("/")[0])
    except (OSError, ValueError, IndexError):
        raise RuntimeError("请检查头显和电脑是否接入同一 Wi-Fi。") from None


def launch(server, device, peer, host, pin, token):
    current = w.identity(device, server)
    if current[0] != peer or w.shell(device, "getprop", "ro.adb.secure", server=server) != "1":
        raise RuntimeError("USB 头显身份已变化，已取消配对。")
    spatial = w.supports_wireless_setup(device, server, current[1])
    w.ensure_companion(device, server, peer, spatial)
    if w.identity(device, server)[0] != peer:
        raise RuntimeError("设备已更换，请重新配对。")
    # Pass the name as one shell argument. Never expose the pairing token in process arguments.
    name = shlex.quote(w.computer_name())
    activity = "SpatialActivity" if spatial else "MainActivity"
    command = (f"am start -W -n {w.COMPANION_PACKAGE}/.{activity} "
               f"--es computerName {name} --es host {host} --es pin {pin} --es token {token}")
    result = w.companion_command(server, device, command, timeout=20)
    if result.returncode or b"Status: ok" not in result.stdout.splitlines():
        raise RuntimeError("无法打开头显配对页面，请检查 USB 和安装权限。")


class Session:
    def __init__(self):
        self.bridge = None
        self.pending = None
        self.peer = json.loads(CONFIG.read_text("utf-8")) if CONFIG.is_file() else None
        self.pin = ""
        self.heartbeat_route = None
        self.heartbeat_headset = ""
        self.verified_legacy_usb = ""
        self.heartbeat_retry_at = 0

    def start(self, peer):
        cert, key, pin = identity()
        self.pin = pin
        w.address(peer["host"])
        bridge = Bridge(peer["host"], peer["token"], cert, key)
        bridge.computer_name = w.computer_name()
        bridge.awake_action = lambda action: self.awake(peer, bridge, action)
        bridge.disconnect_action = lambda: self.disconnect_wifi(peer, bridge)
        bridge.start()
        self.bridge = bridge
        return pin

    def awake(self, peer, bridge, action):
        if self.pending or self.peer is not peer or self.bridge is not bridge:
            raise ProtocolError(403, "请先在头显中确认配对。")
        token = peer.get("headsetToken")
        if not isinstance(token, str) or not HEX_ID.fullmatch(token):
            raise ProtocolError(403, "请通过 USB 重新配对以核验头显身份。")
        try:
            return desk.test_awake(token, action)
        except RuntimeError as exc:
            raise ProtocolError(409, str(exc)) from exc
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ProtocolError(503, "头显状态操作失败，请检查调试连接。") from exc

    def disconnect_wifi(self, peer, bridge):
        if self.pending or self.peer is not peer or self.bridge is not bridge:
            raise ProtocolError(403, "请先在头显中确认配对。")
        route, headset = self.heartbeat_route, self.heartbeat_headset
        if not route or not w.wireless_heartbeat_secret(peer, headset):
            raise ProtocolError(409, "尚未核验这台电脑的无线连接。")
        server, device, pin, secret = route
        try:
            with w.auto_lock(headset):
                if not w.verify_auto_peer(headset, server, device):
                    raise ProtocolError(409, "无线头显身份已变化。")
                if not w.wireless_heartbeat(server, device, pin, secret, False):
                    raise ProtocolError(403, "头显未确认此电脑的配对身份。")
                automatic = w.auto_state(headset)
                if automatic.get("enrolled"):
                    w.save_auto(headset, enabled=False, enrolled=True, paused=True,
                                tls_endpoint=automatic.get("tlsEndpoint", ""))
                self.heartbeat_route = None
                self.heartbeat_headset = ""
                self.heartbeat_retry_at = 0
                w.via(server, "disconnect", device)
                if any(row[0] == device for row in w.peers(server)):
                    raise ProtocolError(409, "无线连接尚未断开。")
            return {"ok": True}
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            raise ProtocolError(503, "断开无线连接失败，请检查调试连接。") from exc

    def close(self):
        self.stop_wireless_heartbeat()
        if self.bridge:
            self.bridge.stop()
            self.bridge = None

    def stop_wireless_heartbeat(self):
        route = self.heartbeat_route
        self.heartbeat_route = None
        self.heartbeat_headset = ""
        self.heartbeat_retry_at = 0
        if route:
            try:
                w.wireless_heartbeat(*route, online=False)
            except (OSError, subprocess.SubprocessError):
                pass

    def refresh_wireless_heartbeat(self, headset):
        secret = w.wireless_heartbeat_secret(self.peer, headset)
        if self.pending or not secret:
            self.stop_wireless_heartbeat()
            return
        now = time.monotonic()
        if now < self.heartbeat_retry_at:
            return
        self.heartbeat_retry_at = now + HEARTBEAT_INTERVAL
        if not self.pin:
            return
        try:
            current, _, server, device = w.run("target", wifi_target=True)
            if current != headset:
                return
            with w.auto_lock(headset):
                if w.shell(device, "getprop", "ro.adb.secure", server=server) != "1":
                    return
                route = (server, device, self.pin, secret)
                if w.wireless_heartbeat(*route, online=True):
                    self.heartbeat_route = route
                    self.heartbeat_headset = headset
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            pass

    def verify_legacy_usb(self, token):
        if not self.peer or not self.pin or not w.wireless_heartbeat_secret(self.peer, token):
            return False
        try:
            current, _, server, device = w.run("usb-target")
            return (current == token and w.verify_auto_peer(token, server, device)
                    and w.wireless_heartbeat(server, device, self.pin, self.peer["token"],
                                             online=self.heartbeat_headset == token))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return False

    def handle(self, op, token="", path="", id="", wirelessToken=None, usbToken=None):
        if self.pending and op != "unpair":
            if self.bridge.status()["online"]:
                with tempfile.TemporaryDirectory(dir=HOME) as scratch:
                    temp = Path(scratch) / "peer"
                    private_file(temp, json.dumps(self.pending).encode())
                    temp.replace(CONFIG)
                self.peer = self.pending
                self.pending = None
            elif time.monotonic() >= self.deadline:
                self.close()
                self.pending = None
        if op == "unpair":
            self.pending = None
            self.close()
            CONFIG.unlink(missing_ok=True)
            self.peer = None
            self.verified_legacy_usb = ""
            return "已解除本机配对。"
        if op == "pair":
            server, device, host = verified_usb(token)
            peer = dict(headsetToken=token, host=host, token=secrets.token_hex(32))
            self.close()
            self.pending = None
            self.verified_legacy_usb = ""
            try:
                pin = self.start(peer)
                launch(server, device, token, host, pin, peer["token"])
                self.pending = peer
                self.deadline = time.monotonic() + 180
            except Exception:
                self.close()
                raise
            return "请在头显中核对电脑地址并确认配对。"
        if self.peer and not self.bridge:
            try:
                self.start(self.peer)
            except OSError:
                if op != "status":
                    raise RuntimeError("无法监听原电脑地址，请检查局域网或通过 USB 重新配对。") from None
        if op == "status":
            if wirelessToken is not None:
                self.refresh_wireless_heartbeat(wirelessToken)
            if self.bridge and usbToken is not None:
                bound = (self.peer or {}).get("headsetToken")
                if not bound:
                    if usbToken != self.verified_legacy_usb:
                        self.verified_legacy_usb = usbToken if self.verify_legacy_usb(usbToken) else ""
                    bound = self.verified_legacy_usb
                self.bridge.usb_seen = (time.monotonic() if not self.pending and bound and usbToken == bound
                                        else None)
            state = self.bridge.status() if self.bridge else dict(online=False, folder="")
            current = self.pending or self.peer
            return dict(paired=bool(self.peer) and self.pending is None, awaitingConfirmation=bool(self.pending),
                        host=current["host"] if current else "", headsetToken=current.get("headsetToken", "") if current else "",
                        awakeRevision=state.get("awakeRevision", ""), online=bool(state["online"]), folder=state.get("folder") or "",
                        canDelete=state.get("canDelete") is True)
        if not self.bridge or not self.bridge.status()["online"]:
            raise RuntimeError("助手未连接，请检查头显与电脑是否在同一 Wi-Fi。")
        if op == "list":
            return self.bridge.list()
        if op == "delete":
            return self.bridge.delete(id)
        if not Path(path).is_absolute():
            raise RuntimeError("请选择本机文件。")
        if op == "send":
            return self.bridge.send(path)
        if op == "receive":
            return self.bridge.receive(id, path)
        raise RuntimeError("不支持此操作。")

    def request(self, args):
        try:
            return dict(ok=True, data=self.handle(**args))
        except Exception as exc:
            message = str(exc) if isinstance(exc, RuntimeError) and re.search("[一-龥]", str(exc)) else "直连操作失败，请检查网络、文件及头显授权。"
            return dict(ok=False, error=message)


if __name__ == "__main__":
    session = Session()
    try:
        for line in sys.stdin.buffer:
            print(json.dumps(session.request(json.loads(line)), ensure_ascii=False), flush=True)
    finally:
        session.close()

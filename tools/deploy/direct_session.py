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
import task_events as events
from direct_link import Bridge, HEX_ID, ProtocolError, UpdateGate

FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
HOME = w.DIRECT_FOLDER
CONFIG = HOME / "peer.json"
HEARTBEAT_INTERVAL = 10
PAIRING_TIMEOUT = 180
PAIRING_USB_INTERVAL = 6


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
        self.work_gate = UpdateGate()
        self.pending = None
        self.peer = json.loads(CONFIG.read_text("utf-8")) if CONFIG.is_file() else None
        self.pin = ""
        self.heartbeat_route = None
        self.heartbeat_headset = ""
        self.verified_legacy_usb = ""
        self.heartbeat_retry_at = 0
        self.pairing_usb_retry_at = 0
        self.restore_usb_checked = ""
        self.restore_usb_target = None
        self.restore_retry_at = 0
        self.restore_retryable = False
        self.restore_attempts = 0
        self.pairing_hint = ""
        self.pairing_task = None
        self.last_assistant_online = None

    def start(self, peer):
        cert, key, pin = identity()
        self.pin = pin
        w.address(peer["host"])
        bridge = Bridge(peer["host"], peer["token"], cert, key)
        bridge.work_gate = self.work_gate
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
        if self.pairing_task:
            self.pairing_task.emit("等待头显同意", "cancelled", "PAIR_CANCELLED",
                                   "已停止等待本次配对。", terminal=True)
            self.pairing_task = None
        self.last_assistant_online = None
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

    def pairing_confirmed_via_usb(self, usb_token):
        headset = self.pending["headsetToken"]
        now = time.monotonic()
        if usb_token != headset or now < self.pairing_usb_retry_at:
            return False
        self.pairing_usb_retry_at = now + PAIRING_USB_INTERVAL
        try:
            connected, _, server, device = w.run("usb-target")
            return (connected == headset and w.verify_auto_peer(headset, server, device)
                    and w.confirm_pairing(server, device, self.pin, self.pending["token"]))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return False

    def verify_paired_usb(self, usb_token):
        peer = self.peer or {}
        if not usb_token or usb_token != peer.get("headsetToken") or not self.pin:
            return False
        try:
            connected, _, server, device = w.run("usb-target")
            return (connected == usb_token and w.verify_auto_peer(usb_token, server, device)
                    and w.confirm_pairing(server, device, self.pin, peer["token"]))
        except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return False

    def restore_wireless_permission(self, token):
        self.restore_retryable = False
        if not w.auto_state(token).get("enabled", False):
            return ""
        try:
            connected, model, server, device = w.run("usb-target")
            if (connected != token or w.verify_auto_peer(token, server, device) != model
                    or not w.supports_wireless_control(device, server)):
                return ""
            spatial = w.supports_wireless_setup(device, server, model)
            if w.companion_state(device, server, token, spatial, refresh=True) != "ready":
                return "头显助手来源或版本未能核验，请在电脑端重新设置无线自动重连。"
            permission = "android.permission.WRITE_SECURE_SETTINGS"
            state = w.shell(device, "dumpsys", "package", w.COMPANION_PACKAGE, server=server)
            if permission + ": granted=true" in state:
                return ""
            w.shell(device, "pm", "grant", w.COMPANION_PACKAGE, permission, server=server)
            state = w.shell(device, "dumpsys", "package", w.COMPANION_PACKAGE, server=server)
            if permission + ": granted=true" not in state:
                raise RuntimeError("permission not granted")
            return ""
        except (OSError, subprocess.TimeoutExpired):
            self.restore_retryable = True
            return "头显连接暂时不可用，正在等待重试；请保持 USB 连接。"
        except (RuntimeError, ValueError, subprocess.SubprocessError):
            return "无法恢复头显助手权限，请保持 USB 连接并在电脑端重新设置无线自动重连。"

    def advance_pairing(self, usb_token):
        if not self.pending:
            return
        if time.monotonic() >= self.deadline:
            if self.pairing_task:
                self.pairing_task.emit("等待头显同意", "failed", "PAIR_CONFIRM_TIMEOUT", "等待本次配对确认超时。",
                                       "保持 USB 连接，在头显内确认后再试。", terminal=True)
            self.close()
            self.pending = None
            self.pairing_hint = "未收到本次配对确认。请保持 USB 连接，再试一次配对。"
            return
        online = self.bridge.status()["online"]
        if not online and not self.pairing_confirmed_via_usb(usb_token):
            return
        if time.monotonic() >= self.deadline:
            return
        with tempfile.TemporaryDirectory(dir=HOME) as scratch:
            temp = Path(scratch) / "peer"
            private_file(temp, json.dumps(self.pending).encode())
            temp.replace(CONFIG)
        self.peer = self.pending
        self.pending = None
        if self.pairing_task:
            self.pairing_task.emit("等待头显同意", "succeeded", "PAIR_LAN_CONFIRMED" if online else "PAIR_USB_CONFIRMED",
                                   "通过局域网收到头显确认。" if online else "通过已核验的 USB 收到头显确认。")
            self.pairing_task.finish(message="本次配对已确认。")
            self.pairing_task = None

    def handle(self, op, token="", path="", id="", wirelessToken=None, usbToken=None, verifyPairing=False):
        pending_before = self.pending
        if op not in ("pair", "unpair") and self.pending and self.work_gate.enter():
            try:
                self.advance_pairing(usbToken if op == "status" else None)
            finally:
                self.work_gate.leave()
        if op == "unpair":
            current = self.pending or self.peer or {}
            bound = current.get("headsetToken") or self.verified_legacy_usb
            self.stop_wireless_heartbeat()
            with events.phase("断开无线调试", "UNPAIR_WIFI", "正在核验并断开对应头显的无线连接。", "请检查无线调试状态后重试。"):
                verified = w.disconnect_paired_wifi(bound)
            self.pending = None
            self.close()
            CONFIG.unlink(missing_ok=True)
            self.peer = None
            self.verified_legacy_usb = ""
            self.pairing_hint = ""
            if not verified:
                return "已解除本机配对，无法核验部分无线连接，请检查 Wi-Fi 调试状态。"
            return "已解除本机配对。"
        if op == "pair":
            task = events.Task("连接与配对", "电脑与头显配对")
            task.emit("核验 USB", "running", "PAIR_USB_CHECK", "正在核验 USB 头显身份与授权。")
            try:
                with events.bound(task):
                    server, device, host = verified_usb(token)
            except Exception:
                task.finish("failed", "PAIR_USB_FAILED", "无法核验配对所需的 USB 与局域网。",
                            "请检查 USB 调试授权，以及两端是否接入同一局域网。")
                raise
            task.emit("核验 USB", "succeeded", "PAIR_USB_VERIFIED", "USB 头显及局域网路由已核验。")
            peer = dict(headsetToken=token, host=host, token=secrets.token_hex(32))
            self.close()
            self.pending = None
            self.verified_legacy_usb = ""
            self.pairing_hint = ""
            self.pairing_usb_retry_at = 0
            try:
                try:
                    task.emit("启动助手服务", "running", "PAIR_LISTENER_START", "正在启动本机助手服务。")
                    pin = self.start(peer)
                except OSError as error:
                    task.emit("启动助手服务", "failed", "PAIR_LISTENER_FAILED", "本机助手服务无法绑定局域网地址。",
                              "请检查电脑当前网络和端口占用。", terminal=True)
                    raise RuntimeError("电脑无法在当前局域网地址启动头显助手服务，请检查网络或端口占用。") from error
                task.emit("启动助手服务", "succeeded", "PAIR_LISTENER_READY", "本机助手服务已启动。")
                with events.bound(task):
                    launch(server, device, token, host, pin, peer["token"])
                self.pending = peer
                self.pairing_task = task
                self.deadline = time.monotonic() + PAIRING_TIMEOUT
                task.emit("等待头显同意", "running", "PAIR_REQUEST_SENT", "已打开本次配对确认页。")
            except Exception:
                task.finish("failed", "PAIR_LAUNCH_FAILED", "无法打开头显配对确认页。",
                            "请检查 USB 状态以及头显助手安装情况。")
                self.close()
                raise
            return "请在头显中核对电脑地址并确认配对。"
        listener_unavailable = False
        if self.peer and not self.bridge:
            try:
                self.start(self.peer)
            except OSError:
                if op != "status":
                    raise RuntimeError("无法监听原电脑地址，请检查局域网或通过 USB 重新配对。") from None
                listener_unavailable = True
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
            if self.peer and not self.pending:
                online = bool(state["online"])
                if online != self.last_assistant_online:
                    connection = events.Task("连接与配对", "头显助手局域网连接")
                    if online:
                        connection.finish(code="ASSISTANT_LAN_ONLINE", message="已收到头显助手的认证连接。")
                    else:
                        connection.finish("failed", "ASSISTANT_LAN_OFFLINE", "已配对，尚未收到头显助手的局域网连接。",
                                          "请检查两端网络及电脑本地网络权限。")
                    self.last_assistant_online = online
            current = self.pending or self.peer
            hint = self.pairing_hint
            if self.pending:
                hint = "请在头显内确认本次配对。已确认时，请保持 USB 连接以便电脑核验。"
            elif listener_unavailable and not hint:
                hint = "助手服务无法使用原配对地址。若电脑已切换网络，请通过 USB 重新配对。"
            elif self.peer and not state["online"] and not hint:
                hint = ("配对已确认，助手直连尚未建立。请检查两端是否接入同一局域网，以及 Windows 私有网络防火墙是否允许 VR LinkDesk 通信。"
                        if w.windows else "配对已确认，助手直连尚未建立。请检查两端是否接入同一局域网及本地网络权限。")
            if usbToken != self.restore_usb_target:
                self.restore_usb_target = usbToken
                self.restore_usb_checked = ""
                self.restore_retry_at = 0
                self.restore_attempts = 0
            should_restore = bool(usbToken and self.peer and usbToken == self.peer.get("headsetToken")
                                  and self.restore_usb_checked != usbToken and self.restore_attempts < 3
                                  and not self.work_gate.in_handoff()
                                  and w.auto_state(usbToken).get("enabled", False)
                                  and time.monotonic() >= self.restore_retry_at)
            if should_restore:
                self.restore_attempts += 1
                self.restore_retry_at = time.monotonic() + PAIRING_USB_INTERVAL * self.restore_attempts
            usb_verified = bool(not self.pending and self.peer and usbToken and (
                (pending_before is self.peer and not state["online"] and usbToken == self.peer.get("headsetToken"))
                or ((verifyPairing is True or should_restore) and self.verify_paired_usb(usbToken))))
            if should_restore and not usb_verified and self.restore_attempts >= 3:
                self.pairing_hint = hint = "无法核验头显配对，请重新连接 USB 并在电脑端重新配对。"
            if usb_verified and (should_restore or pending_before is self.peer) and self.work_gate.enter():
                try:
                    permission_hint = self.restore_wireless_permission(usbToken)
                    if not self.restore_retryable:
                        self.restore_usb_checked = usbToken
                    if self.restore_retryable and self.restore_attempts >= 3:
                        permission_hint = "头显连接未恢复，请重新连接 USB 并在电脑端重新设置无线自动重连。"
                    if permission_hint:
                        self.pairing_hint = hint = permission_hint
                    elif self.pairing_hint.startswith("头显连接暂时不可用"):
                        self.pairing_hint = hint = ""
                finally:
                    self.work_gate.leave()
            return dict(paired=bool(self.peer) and self.pending is None, awaitingConfirmation=bool(self.pending),
                        usbPairingVerified=usb_verified,
                        pairingHint=hint,
                        host=current["host"] if current else "", headsetToken=current.get("headsetToken", "") if current else "",
                        headsetAddress=state.get("headsetAddress") if self.peer and self.pending is None else None,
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
        op = args.get("op")
        if op == "begin-update-handoff":
            return dict(ok=True, data=self.work_gate.begin())
        if op == "end-update-handoff":
            self.work_gate.end()
            return dict(ok=True, data=True)
        guarded = op in ("pair", "unpair", "send", "receive", "delete")
        if guarded and not self.work_gate.enter():
            return dict(ok=False, error="电脑正在准备更新，请稍后重试。")
        try:
            title = {"unpair": "解除头显配对", "send": "发送文件到头显", "receive": "接收头显文件",
                     "delete": "删除头显共享文件", "list": "读取头显共享目录"}.get(args.get("op"))
            if title is None:
                return dict(ok=True, data=self.handle(**args))
            category = "连接与配对" if args["op"] == "unpair" else "文件管理"
            return dict(ok=True, data=events.execute(category, title, self.handle, **args))
        except Exception as exc:
            message = str(exc) if isinstance(exc, RuntimeError) and re.search("[一-龥]", str(exc)) else "直连操作失败，请检查网络、文件及头显授权。"
            return dict(ok=False, error=message)
        finally:
            if guarded:
                self.work_gate.leave()


if __name__ == "__main__":
    session = Session()
    try:
        for line in sys.stdin.buffer:
            print(json.dumps(session.request(json.loads(line)), ensure_ascii=False), flush=True)
    finally:
        session.close()

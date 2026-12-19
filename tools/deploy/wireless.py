"""USB enrollment and verified wireless ADB for PICO and Quest headsets."""
import argparse
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import time

windows = os.name == "nt"
folder = (Path(os.environ["LOCALAPPDATA"]) / "PicoForge" if windows else
          Path(os.environ["FORGE_ROOT"]) / "environment")
cache = folder / "pico-wireless.local"
port = "5555"


def windows_servers():
    """Match the logged-in user's adb.exe -L arguments to actual loopback listeners."""
    script = r"""
$ErrorActionPreference = 'Stop'
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$servers = @{}
foreach ($process in (Get-CimInstance Win32_Process -Filter "Name='adb.exe'")) {
    $match = [regex]::Match([string]$process.CommandLine, '(?:^|\s)"?-L"?\s+"?tcp:(?:127\.0\.0\.1:|localhost:)?([0-9]{1,5})"?(?:\s|$)')
    if (-not $match.Success) { continue }
    $portNumber = [int]$match.Groups[1].Value
    try {
        $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
        if ($owner.Sid -eq $sid) { $servers[[int]$process.ProcessId] = $portNumber }
    } catch { continue }
}
if ($servers.Count) {
    foreach ($tcp in (Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -ErrorAction SilentlyContinue)) {
        if ($servers[[int]$tcp.OwningProcess] -eq $tcp.LocalPort) { $tcp.LocalPort }
    }
}
"""
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
             "-Command", script], capture_output=True, text=True, errors="replace", timeout=6,
            check=True, creationflags=0x08000000)  # CREATE_NO_WINDOW
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted({int(value) for value in result.stdout.splitlines()
                   if re.fullmatch(r"[0-9]{1,5}", value) and 0 < int(value) <= 65535})


def local_servers():
    """Inspect only local TCP listeners belonging to this user's adb processes."""
    if windows:
        return windows_servers()
    if sys.platform != "darwin":
        return []
    try:
        result = subprocess.run(
            ["/usr/sbin/lsof", "-w", "-nP", "-a", "-u", str(os.getuid()),
             "-c", "/^adb$/", "-iTCP", "-sTCP:LISTEN", "-Fpcn"],
            capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return []
    listeners = {}
    pid = None
    for line in result.stdout.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = line[1:]
        if pid and line.startswith("n127.0.0.1:"):
            value = line.rsplit(":", 1)[1]
            if value.isdecimal() and 0 < int(value) <= 65535:
                listeners.setdefault(pid, set()).add(int(value))
    if not listeners:
        return []
    # adb forward also creates listeners. Only use the daemon's own -L socket.
    try:
        processes = subprocess.run(
            ["/bin/ps", "-ww", "-p", ",".join(listeners), "-o", "pid=,args="],
            capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return []
    servers = set()
    for line in processes.stdout.splitlines():
        match = re.search(r"^\s*(\d+)\s+.*? -L tcp:(?:127\.0\.0\.1:|localhost:)?(\d+)(?:\s|$)", line)
        if match and int(match[2]) in listeners.get(match[1], set()):
            servers.add(int(match[2]))
    return sorted(servers)


def server_devices(server):
    # Read the smart socket without starting an ADB daemon on a stale port.
    try:
        with socket.create_connection(("127.0.0.1", server), timeout=0.6) as sock:
            sock.sendall(b"000ehost:devices-l")
            with sock.makefile("rb") as stream:
                if stream.read(4) != b"OKAY":
                    return None
                size = int(stream.read(4), 16)
                if not 0 <= size <= 65535:
                    return None
                raw = stream.read(size)
                if len(raw) != size:
                    return None
    except (OSError, ValueError):
        return None
    return [line.split() for line in raw.decode(errors="replace").splitlines()
            if len(line.split()) >= 2 and line.split()[1] == "device"]


def via(server, *args):
    return adb(*args) if server is None else adb("-P", str(server), *args)


def adb(*args):
    exe = Path(__file__).with_name("adb.exe") if windows else "adb"
    return subprocess.run([str(exe), *args], text=True, timeout=12, check=True,
                          creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def shell(target, *args, server=None):
    return via(server, "-s", target, "shell", *args)


def product(target, server):
    model = shell(target, "getprop", "ro.product.model", server=server)
    brands = {shell(target, "getprop", "ro.product." + key, server=server).casefold()
              for key in ("manufacturer", "brand")}
    pico = brands.intersection(("pico", "pico interactive", "pico technology", "picoxr", "pico vr"))
    quest = brands.intersection(("oculus", "meta", "meta platforms", "meta platforms, inc.")) and "quest" in model.lower()
    if not model or not (pico or quest):
        raise RuntimeError("未识别到 PICO 或 Quest 头显，请检查型号和授权。")
    return model


def identity(target, server=None):
    model = product(target, server)
    serial = shell(target, "getprop", "ro.serialno", server=server)
    if serial.casefold() in ("", "unknown", "null", "0123456789abcdef"):
        raise RuntimeError("无法核验头显序列号。")
    return hashlib.sha256(serial.encode()).hexdigest(), model


def display(model):
    key = model.upper().replace(" ", "").replace("_", "")
    if key in ("A8110", "A8G10"):
        key = "PICO4"
    return {"B3110": ("PICO Space Pro", "space-pro.png"),
            "PICOSPACEPRO": ("PICO Space Pro", "space-pro.png"),
            "PICO4ULTRA": ("PICO 4 Ultra", "ultra.png"),
            "PICO4": ("PICO 4", "four.png")}.get(key, (model, ""))


def address(ip):
    host = ipaddress.IPv4Address(ip)
    if not any(host in ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise RuntimeError("请使用可信局域网的内网地址。")
    return f"{host}:{port}"


def peers(server=None):
    return [line.split() for line in via(server, "devices", "-l").splitlines()[1:]
            if len(line.split()) >= 2 and line.split()[1] == "device"]


def read_records():
    if not cache.exists():
        return {}
    raw = cache.read_text(encoding="utf-8").strip()
    if raw.startswith("{"):
        return json.loads(raw)
    token, ip = raw.split()
    return {token: [ip, "B3110"]}


def save(records, token, ip, model):
    records.pop(token, None)
    records[token] = [ip, model]
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp-" + str(os.getpid()))
    tmp.write_text(json.dumps(records), encoding="utf-8")
    tmp.replace(cache)


def advertised(server, token):
    """Only use legacy ADB advertisements whose serial matches our USB record."""
    try:
        services = via(server, "mdns", "services")
    except (OSError, subprocess.SubprocessError):
        return ""
    for row in services.splitlines():
        parts = row.split()
        if len(parts) != 3 or parts[1].rstrip(".") != "_adb._tcp":
            continue
        instance, _, endpoint = parts
        serial = instance.removeprefix("adb-").rsplit("-", 1)[0]
        if not serial or hashlib.sha256(serial.encode()).hexdigest() != token:
            continue
        host = endpoint.partition(":")[0]
        try:
            if address(host) == endpoint:
                return host
        except (ValueError, RuntimeError):
            continue
    return ""


def network_server():
    # Dedicated loopback listener, no USB capture. Never kill another app's ADB.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = listener.getsockname()[1]
    adb("-P", str(server), "--one-device", "linkdesk-network-only", "start-server")
    if server_devices(server) is None:
        raise RuntimeError("独立无线服务启动失败，请检查本机权限。")
    return server


def connect_route(preferred, routes, endpoint):
    candidates = list(dict.fromkeys([preferred, *routes]))
    failed_route = False
    result = ""
    # Retry through other detected ADB servers before creating a private one.
    for server in candidates:
        try:
            result = via(server, "connect", endpoint).lower()
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            result = ""
        if "authenticate" in result or "unauthorized" in result:
            raise RuntimeError("请在头显内允许 USB 调试，再重新开启无线连接。")
        if "refused" in result or "10061" in result:
            raise RuntimeError("地址拒绝连接。若头显已重启，请插 USB 并点击开启并连接。")
        if any(reason in result for reason in ("no route", "unreachable", "10065", "10051")):
            failed_route = True
            continue
        for delay in (0, .35, .8, 1.5):
            if delay:
                time.sleep(delay)
            if any(row[0] == endpoint for row in peers(server)):
                return server
    if failed_route:
        try:
            with socket.create_connection((endpoint.split(":")[0], int(port)), timeout=2):
                pass
        except OSError:
            raise RuntimeError("局域网无法访问头显，请检查 Wi-Fi 和本地网络权限。") from None
        private = folder / "network-server.local"
        try:
            previous = int(private.read_text())
        except (OSError, ValueError):
            previous = None
        if previous is None or previous not in routes:
            server = network_server()
            folder.mkdir(parents=True, exist_ok=True)
            private.write_text(str(server))
            via(server, "connect", endpoint)
            for delay in (0, .4, 1):
                time.sleep(delay)
                if any(row[0] == endpoint for row in peers(server)):
                    return server
        raise RuntimeError("ADB 无法访问局域网，请在系统隐私设置中允许本应用访问本地网络。")
    raise RuntimeError("未能连接。请唤醒头显并检查同一局域网，重启后请插 USB 重新开启。")


def connection_mode():
    try:
        value = (folder / "connection-mode.local").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "auto"
    return value if value in ("usb", "wifi") else "auto"


def prefer_connection(value):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "connection-mode.local"
    temporary = path.with_suffix(".tmp-" + str(os.getpid()))
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)
    return "已选择 USB 连接。" if value == "usb" else "已选择无线连接。"


def run(mode, ip=None):
    if mode in ("prefer-usb", "prefer-wifi"):
        return prefer_connection(mode.removeprefix("prefer-"))
    preferred = connection_mode() if mode in ("status", "target") else "auto"
    wifi_only = preferred == "wifi"
    # Refresh routes on every invocation. A USB transport and its Wi-Fi
    # counterpart can belong to different servers, even within one session.
    routes = {}
    for server in local_servers():
        rows = server_devices(server)
        if rows is not None:
            routes[server] = rows
    # A network-only fallback cannot see a newly plugged USB headset.
    try:
        private_port = int((folder / "network-server.local").read_text())
    except (OSError, ValueError):
        private_port = None
    if not routes or (private_port is not None and set(routes) == {private_port}):
        routes[None] = peers()
    usb = []
    for server, rows in routes.items():
        marked = [p[0] for p in rows if any(s.startswith("usb:") for s in p)]
        if any((windows or p[0] not in marked) and ":" not in p[0]
               and not p[0].startswith("emulator-")
               and not p[0].endswith("._adb-tls-connect._tcp") for p in rows):
            try:
                serial = via(server, "-d", "get-serialno")
            except subprocess.CalledProcessError:
                raise RuntimeError("请只连接一台已授权的 USB 头显。") from None
            if marked and serial not in marked:
                raise RuntimeError("请只保留目标 USB 头显。")
            if any(p[0] == serial for p in rows):
                marked = [serial]
        usb.extend((server, serial) for serial in marked)
    if len(usb) > 1:
        raise RuntimeError("请只保留目标 USB 头显。")
    usb_server, device = usb[0] if usb else (None, None)
    if preferred == "usb" and mode == "target":
        if not device:
            raise RuntimeError("请连接 USB 线并在头显中允许 USB 调试。")
        token, model = identity(device, usb_server)
        return token, model, usb_server, device
    try:
        records = read_records()
    except (OSError, ValueError):
        if preferred != "usb":
            raise
        records = {}
    known = next(reversed(records), "")
    live_ip = ""
    if device:
        known, model = identity(device, usb_server)
        if mode in ("on", "status", "connect") or wifi_only:
            try:
                fields = shell(device, "ip", "-4", "-o", "addr", "show", "wlan0", server=usb_server).split()
                if "inet" in fields:
                    candidate = fields[fields.index("inet")+1].split("/")[0]
                    address(candidate)
                    live_ip = candidate
            except (IndexError, ValueError, OSError, RuntimeError, subprocess.SubprocessError):
                if preferred == "auto":
                    raise
    else:
        model = records.get(known, ["", ""])[1]
    enrolled = known in records
    host = ip or live_ip or records.get(known, [""])[0]
    try:
        endpoint = address(host) if host else ""
    except (ValueError, RuntimeError):
        if preferred != "usb":
            raise
        endpoint = ""
    # An already authorized transport can survive DHCP changes on another server.
    if enrolled and (not device or (wifi_only and not live_ip)) and not ip and not any(row[0] == endpoint for rows in routes.values() for row in rows):
        for server, rows in routes.items():
            for row in rows:
                candidate = row[0]
                if not candidate.endswith(":" + port):
                    continue
                try:
                    new_host = candidate.split(":")[0]
                    if address(new_host) == candidate and identity(candidate, server)[0] == known:
                        host, endpoint = new_host, candidate
                        break
                except (ValueError, RuntimeError, subprocess.SubprocessError):
                    continue
            else:
                continue
            break
    matches = [server for server, rows in routes.items() if any(p[0] == endpoint for p in rows)]
    online = bool(matches)
    wifi_server = matches[0] if online else (usb_server if device else next(iter(routes)))
    if mode == "connect" and enrolled and not ip and not device and not online:
        for server in routes:
            found = advertised(server, known)
            if found:
                host, endpoint, wifi_server = found, address(found), server
                break
    if mode == "on":
        if not device or not live_ip:
            raise RuntimeError("请连接 USB、允许调试并接入可信 Wi-Fi。")
        if shell(device, "getprop", "ro.adb.secure", server=usb_server) != "1":
            raise RuntimeError("头显未启用 ADB 身份验证。")
    elif not enrolled and mode not in ("status", "target"):
        raise RuntimeError("请先用 USB 登记这台头显。")
    if online and (enrolled or mode == "on"):
        try:
            token, remote = identity(endpoint, wifi_server)
            if token != known:
                raise RuntimeError("无线地址指向其他设备，已停止。")
            model = remote
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if preferred == "auto" or mode != "status":
                raise
            online = False
    if mode == "target":
        if wifi_only:
            if not (online and enrolled):
                raise RuntimeError("请先连接并验证头显的无线连接。")
            return known, model, wifi_server, endpoint
        if not device and not (online and enrolled):
            raise RuntimeError("请先连接并授权目标头显。")
        return (known, model, usb_server if device else wifi_server, device or endpoint)
    if mode == "status":
        try:
            listening = bool(device and shell(device, "getprop", "service.adb.tcp.port", server=usb_server) == port)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if preferred == "auto":
                raise
            listening = False
        if preferred != "usb":
            if enrolled and live_ip and (records[known][0] != live_ip or known != next(reversed(records))):
                save(records, known, live_ip, model)
            if online and enrolled and not device and not ip and records[known][0] != host:
                save(records, known, host, model)
        name, image = display(model)
        hint = ("仅有上次记录。若重启后无线调试已关闭，请插 USB 重新开启。"
                if enrolled and not device and not online else "")

        ready = (bool(device) and not wifi_only) or (preferred != "usb" and online and enrolled)
        return dict(token=known if ready else "", hint=hint, mode=preferred,
                    vendor="quest" if "quest" in model.lower() else "pico", usb=bool(device), online=online and enrolled, listening=listening,
                    endpoint=endpoint, live=bool(live_ip), enrolled=enrolled,
                    model=name, image=image, updated=cache.stat().st_mtime if cache.exists() else 0)
    if mode == "disconnect":
        if online:
            via(wifi_server, "disconnect", endpoint)
            if any(p[0] == endpoint for p in peers(wifi_server)):
                raise RuntimeError("无线连接尚未断开。")
        return "本机已断开，头显仍允许无线调试。"
    if mode == "off" and device:
        target = device
    else:
        if mode == "on" and shell(device, "getprop", "service.adb.tcp.port", server=usb_server) != port:
            save(records, known, host, model)
            via(usb_server, "-s", device, "tcpip", port)
            time.sleep(2)
            online = False
        if not online:
            wifi_server = connect_route(wifi_server, routes, endpoint)
            try:
                token, model = identity(endpoint, wifi_server)
                if token != known:
                    raise RuntimeError("无线设备与登记头显不符，已停止。")
            except (RuntimeError, subprocess.SubprocessError):
                via(wifi_server, "disconnect", endpoint)
                raise
        target = endpoint
    if mode == "off":
        via(usb_server if device else wifi_server, "-s", target, "usb")
        time.sleep(2)
        if device:
            if shell(device, "getprop", "service.adb.tcp.port", server=usb_server) not in ("-1", "0"):
                raise RuntimeError("尚未确认端口关闭。")
            return "无线调试已关闭，USB 调试可用。"
        return "已请求切换到 USB，插线后可核验端口。"
    save(records, known, host, model)
    return "无线连接已验证，可以拔下 USB 线。"


def main():
    parser = argparse.ArgumentParser(description="PICO 无线调试")
    parser.add_argument("mode", choices=["on", "off", "connect", "disconnect", "status", "prefer-usb", "prefer-wifi"])
    parser.add_argument("ip", nargs="?")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.ip and args.mode != "connect":
        parser.error("仅 connect 可指定地址")
    result = run(args.mode, args.ip)
    if args.mode == "status":
        if args.json:
            print(json.dumps(result))
        else:
            print(result["model"], "无线连接已验证" if result["online"] else
                  "仅 USB 已连接" if result["usb"] else "头显未连接", result["endpoint"])
    else:
        print(result)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else "连接失败，请确认 USB 授权和 Wi-Fi 状态再重试。", file=sys.stderr)
        sys.exit(1)

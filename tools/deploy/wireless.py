"""USB enrollment and verified wireless ADB for PICO headsets."""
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
    if not model or not any(
            shell(target, "getprop", "ro.product." + key, server=server).casefold()
            in ("pico", "pico interactive", "pico technology", "picoxr", "pico vr")
            for key in ("manufacturer", "brand")):
        raise RuntimeError("未识别到 PICO 头显，请检查设备型号和授权。")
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


def run(mode, ip=None):
    records = read_records()
    known = next(reversed(records), "")
    # Refresh routes on every invocation. A USB transport and its Wi-Fi
    # counterpart can belong to different servers, even within one session.
    routes = {}
    for server in local_servers():
        rows = server_devices(server)
        if rows is not None:
            routes[server] = rows
    if not routes:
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
    live_ip = ""
    if device:
        known, model = identity(device, usb_server)
        if mode in ("on", "status", "connect"):
            fields = shell(device, "ip", "-4", "-o", "addr", "show", "wlan0", server=usb_server).split()
            if "inet" in fields:
                live_ip = fields[fields.index("inet")+1].split("/")[0]
                address(live_ip)
    else:
        model = records.get(known, ["", ""])[1]
    enrolled = known in records
    host = ip or live_ip or records.get(known, [""])[0]
    endpoint = address(host) if host else ""
    matches = [server for server, rows in routes.items() if any(p[0] == endpoint for p in rows)]
    online = bool(matches)
    wifi_server = matches[0] if online else (usb_server if device else next(iter(routes)))
    if mode == "on":
        if not device or not live_ip:
            raise RuntimeError("请连接 USB、允许调试并接入可信 Wi-Fi。")
        if shell(device, "getprop", "ro.adb.secure", server=usb_server) != "1":
            raise RuntimeError("头显未启用 ADB 身份验证。")
    elif not enrolled and mode != "status":
        raise RuntimeError("请先用 USB 登记这台 PICO 头显。")
    if online and (enrolled or mode == "on"):
        token, remote = identity(endpoint, wifi_server)
        if token != known:
            raise RuntimeError("无线地址指向其他设备，已停止。")
        model = remote
    if mode == "status":
        listening = bool(device and shell(device, "getprop", "service.adb.tcp.port", server=usb_server) == port)
        if enrolled and live_ip and (records[known][0] != live_ip or known != next(reversed(records))):
            save(records, known, live_ip, model)
        name, image = display(model)
        return dict(usb=bool(device), online=online and enrolled, listening=listening,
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
            via(wifi_server, "connect", endpoint)
            if not any(p[0] == endpoint for p in peers(wifi_server)):
                raise RuntimeError("无线未连通，请检查同一 Wi-Fi、授权及 USB 连接。")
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
    parser.add_argument("mode", choices=["on", "off", "connect", "disconnect", "status"])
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

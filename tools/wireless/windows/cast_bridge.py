"""Video-only PICO receiver. The desktop owns the child and its control pipes."""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
from threading import Thread
from urllib.parse import urlsplit

NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def cast_url(value):
    text = (value or "").strip()
    if not text or any(ch in text for ch in "?#@") or any(ch.isspace() for ch in text):
        return None
    try:
        url = urlsplit(text if "://" in text else "http://" + text)
        host = ipaddress.IPv4Address(url.hostname)
        if (url.scheme in ("http", "https") and url.port in (None, 3342)
                and url.path in ("", "/", "/cast", "/cast/")
                and any(host in network for network in NETWORKS)):
            return f"{url.scheme}://{host}:3342/cast"
    except ValueError:
        pass
    return None


def verified_address(status, direct):
    if status.get("vendor") == "pico" and (status.get("live") or status.get("online")):
        address = cast_url((status.get("endpoint") or "").partition(":")[0])
        if address:
            return address
    target = status.get("autoToken") or status.get("token")
    if (direct.get("online") and direct.get("paired") and direct.get("headsetToken")
            and (not target or direct["headsetToken"] == target)):
        return cast_url(direct.get("headsetAddress"))
    return None


class Receiver:
    def __init__(self, address, folder, notify):
        if not address or cast_url(address) != address:
            raise ValueError("投屏地址无效")
        base = Path(__file__).resolve().parent / "PicoCast"
        profile = Path(os.environ["LOCALAPPDATA"]) / "VR LinkDesk" / "PicoCast"
        profile.mkdir(parents=True, exist_ok=True)
        folder.mkdir(parents=True, exist_ok=True)
        self.ready = False
        self.tasks = {}
        self.exiting = False
        self.process = subprocess.Popen(
            [base / "runtime/electron.exe", base / "component/main.cjs", address, profile, folder],
            cwd=base, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, text=True, encoding="utf-8", errors="replace",
            env={k:v for k,v in os.environ.items() if not k.startswith(("ELECTRON_", "NODE_"))})
        Thread(target=self._read, args=(notify,), daemon=True).start()

    def _read(self, notify):
        with self.process.stdout as output:
            for line in output:
                notify(self, line.strip())
        self.process.wait()
        self.process.stdin.close()
        notify(self, "exited")

    def command(self, action):
        try:
            self.process.stdin.write(json.dumps({"command": action}) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass

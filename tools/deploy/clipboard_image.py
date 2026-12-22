"""One-shot clipboard transport. Payloads only travel through pipes."""
import contextlib
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desk


def transfer(mode, token, source):
    if mode not in ("get-text", "set-text", "get-image", "set-image") or not token:
        raise ValueError()
    adb = desk.bind(token)[2]
    remote = "/data/local/tmp/linkdesk-" + uuid.uuid4().hex + ".dex"
    try:
        adb("push", str(Path(__file__).with_name("catalog.dex")), remote)
        adb("shell", "chmod", "444", remote, verify=True)
        reply = adb("shell", "-T", "CLASSPATH=" + remote, "app_process", "/system/bin",
                    "AppCatalog", "--clip", mode, verify=True, timeout=30,
                    source=source if mode.startswith("set") else None)
        for line in reply.splitlines():
            if line.startswith("LINKDESK_CLIP "):
                return line.split(" ", 1)[1]
        raise RuntimeError()
    finally:
        with contextlib.suppress(RuntimeError, OSError):
            adb("shell", "rm", "-f", remote, verify=True)


if __name__ == "__main__":
    try:
        print(transfer(sys.argv[1], sys.argv[2], sys.stdin.buffer))
    except Exception:
        sys.exit("头显剪贴板不可用，请检查连接、系统权限和内容格式。")

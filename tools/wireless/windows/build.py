"""Build on Apple Silicon macOS with Python 3.12. All downloads are hash pinned."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import zipfile

src = Path(__file__).resolve().parent
root = src.parents[2]
work = root / ".codex/work/win-pico"
dist = root / "dist"
version = (root / "VERSION").read_text().strip()
name = f"VR-LinkDesk-Windows-x64-{version}-Setup.exe"
adb_binaries = {"adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"}
work.mkdir(parents=True, exist_ok=True)
(dist / "history").mkdir(parents=True, exist_ok=True)
if (dist / name).exists():
    raise SystemExit("版本已打包，请先更新 VERSION。")
state = dict(taskId="win-pico", status="running", startedAtUtc=datetime.now(timezone.utc).isoformat())
(work / "cleanup-state.json").write_text(json.dumps(state))


def fetch(file, url, digest):
    path = work / file
    if not path.exists() or sha256(path.read_bytes()).hexdigest() != digest:
        subprocess.run(["curl", "-fsSL", "--retry", "2", url, "-o", path], check=True)
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit("依赖校验失败，请核对官方版本：" + file)
    return path


jre = fetch("jre.zip", "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jre_x64_windows_hotspot_17.0.21.1_2.zip",
            "739d8f2fd286dc2736d55cc8c9260980baefd275ad48cda242335bb0f08e0795")
python = fetch("python.zip", "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",
               "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3")
wx = fetch("wx.zip", "https://files.pythonhosted.org/packages/1a/25/ca90e9dc793c328fb97cc011ae92d48337c1a8ef8c54576979840d74226f/wxpython-4.2.3-cp312-cp312-win_amd64.whl",
           "9231853d8a15b0610a6153cbef65f392164c17f234c65916df499619f7e75bd9")
adb = fetch("adb.zip", "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
            "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d")
zig = fetch("zig.zip", "https://files.pythonhosted.org/packages/e6/14/3587387c715175ed5bb103c94c0df554fabac5bc97de153e9eec2fa905aa/ziglang-0.13.0-py3-none-macosx_12_0_arm64.whl",
            "5408ad3a6cb342fb4e4e2351a3725adfcae82eaadebe85fdbbdad9c0ac8b1e24")
compiler = work / "ziglang/zig"
with zipfile.ZipFile(zig) as z:
    z.extractall(work)
compiler.chmod(0o755)
env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(work/"global"),
           ZIG_LOCAL_CACHE_DIR=str(work/"local"), TMPDIR=str(work))
subprocess.run([compiler, "cc", "-target", "x86_64-windows-gnu", "-Os",
                "-Wl,--subsystem,windows", src/"launcher.c", "-luser32", "-o", "launcher.exe"],
               cwd=work, env=env, check=True)
subprocess.run(["bash", src.parent/"catalog.sh", work/"catalog"], check=True)
stage = work / "payload.zip"
with zipfile.ZipFile(stage, "w", zipfile.ZIP_DEFLATED) as out:
    with zipfile.ZipFile(jre) as runtime:
        for item in runtime.namelist():
            if not item.endswith("/"):
                out.writestr("runtime/jre/" + item.split("/", 1)[1], runtime.read(item))
    out.write(work/"catalog/classes.dex", "runtime/catalog.dex")
    out.write(work/"launcher.exe", "VR LinkDesk.exe")
    out.write(src/"使用说明.txt", "使用说明.txt")
    out.write(src/"updater.py", "runtime/updater.py")
    for f in [root/"VERSION", src/"assistant.py", src/"start.py", root/"tools/deploy/wireless.py", root/"tools/deploy/desk.py", root/"tools/deploy/device_files.py", root/"tools/deploy/cleanup.py", root/"tools/deploy/packages.py", root/"tools/deploy/openxr_port.py", work/"catalog/linkdesk.jar", work/"catalog/android-notice.txt"]:
        out.write(f, "runtime/" + f.name)
    for f in (src.parent/"images").glob("*.png"):
        out.write(f, "runtime/images/" + f.name)
    for package in (python, wx, adb):
        with zipfile.ZipFile(package) as z:
            for item in z.namelist():
                if item.endswith("/") or item == "python.exe":
                    continue
                dest = item
                if package == adb:
                    dest = Path(item).name
                    if dest not in adb_binaries | {"NOTICE.txt", "source.properties"}:
                        continue
                out.writestr("runtime/" + dest, z.read(item))
with zipfile.ZipFile(stage) as z:
    if z.testzip() or len(set(z.namelist())) != len(z.namelist()):
        raise SystemExit("压缩包校验失败。")
    for file in ("VR LinkDesk.exe", "runtime/pythonw.exe"):
        data = z.read(file)
        pe = int.from_bytes(data[60:64], "little")
        if data[pe+4:pe+6] != b'\x64\x86' or data[pe+92:pe+94] != b'\x02\x00':
            raise SystemExit("启动程序不是 x64 图形应用。")
payload = work / ("payload-" + version)
with zipfile.ZipFile(stage) as z:
    z.extractall(payload)
manifest = work / "uninstall.nsh"
preflight = work / "preflight.nsh"
with manifest.open("w", encoding="utf-8-sig") as uninstall, preflight.open("w", encoding="utf-8-sig") as locks:
    for item in sorted(payload.rglob("*"), reverse=True):
        command = "RMDir" if item.is_dir() else "Delete"
        path = str(item.relative_to(payload)).replace("/", chr(92)).replace("$", "$$")
        print(f'{command} "$INSTDIR{chr(92)}{path}"', file=uninstall)
        if item.is_file() and not (item.parent == payload / "runtime" and item.name in adb_binaries):
            print(f'!insertmacro CheckWritable "{path}"', file=locks)
stage = work / name
subprocess.run(["makensis", "-V2", "-INPUTCHARSET", "UTF8", f"-DVERSION={version}",
                f"-DOUTPUT={stage}", f"-DPAYLOAD={payload}", f"-DMANIFEST={manifest}", f"-DPREFLIGHT={preflight}",
                src / "setup.nsi"], check=True)
for old in [*dist.glob("PICO-LinkDesk-Windows-x64-*"), *dist.glob("VR-LinkDesk-Windows-x64-*")]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    old.rename(dist / "history" / f"{old.stem}-{stamp}{old.suffix}")
stage.rename(dist / name)
print(sha256((dist/name).read_bytes()).hexdigest(), name)
state.update(status="succeeded", completedAtUtc=datetime.now(timezone.utc).isoformat())
(work / "cleanup-state.json").write_text(json.dumps(state))

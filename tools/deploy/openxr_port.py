"""Local manifest adaptation for portable Android OpenXR applications."""
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parent
ARM = "lib/arm64-v8a/"
QUEST = "com.oculus.intent.category.VR"
PICO = "com.picovr.intent.category.VR"
INFO = "android.intent.category.INFO"
LAUNCHER = "android.intent.category.LAUNCHER"


def adapt(data):
    from packages import ANDROID_NS, _string_pool
    # Append strings so the resource map and all existing indices remain intact.
    pool = struct.unpack_from("<H", data, 2)[0]
    kind, header, size, count, styles, flags, start, style_pos = struct.unpack_from(
        "<HH6I", data, pool)
    if kind != 1 or styles or style_pos or start != header + 4 * count:
        raise ValueError
    string = _string_pool(data, pool, header, pool + size)
    body = bytearray(data[pool + size:])
    extra = bytearray()
    indexes = bytearray()

    def replace(attr, value):
        index = count + len(indexes) // 4
        indexes.extend(struct.pack("<I", size - start + len(extra)))
        if flags & 256:
            extra.extend(bytes([len(value), len(value)]) + value.encode() + b'\0')
        else:
            extra.extend(struct.pack("<H", len(value)) + value.encode("utf-16le") + b'\0\0')
        struct.pack_into("<IHBBI", body, attr + 8, index, 8, 0, 3, index)

    pos = 0
    categories = {}
    category_start = None
    in_filter = main = converted = metadata = False
    while pos < len(body):
        kind, h, length = struct.unpack_from("<HHI", body, pos)
        if length < 8 or pos + length > len(body):
            raise ValueError
        if kind == 0x102:
            ext = pos + h
            _, name, first, stride, n = struct.unpack_from("<IIHHH", body, ext)
            tag = string(name)
            fields = {}
            for i in range(n):
                attr = ext + first + stride * i
                ns, key = struct.unpack_from("<II", body, attr)
                if string(ns) == ANDROID_NS:
                    fields[string(key)] = attr
            a = fields.get("name")
            value = string(struct.unpack_from("<I", body, a + 16)[0]) if a and body[a+15] == 3 else None
            if tag == "intent-filter":
                categories, in_filter, main = {}, True, False
            elif in_filter and tag == "action" and value == "android.intent.action.MAIN":
                main = True
            elif in_filter and tag == "category":
                categories[value] = a
                if value == QUEST:
                    category_start = pos
                    category_end = pos + length
            elif tag == "meta-data" and value == "com.oculus.supportedDevices" and "value" in fields:
                replace(a, "pvr.app.type")
                replace(fields["value"], "vr")
                metadata = True
        elif kind == 0x103 and string(struct.unpack_from("<I", body, pos+h+4)[0]) == "intent-filter":
            if main and QUEST in categories:
                replace(categories[QUEST], PICO)
                if LAUNCHER not in categories and INFO in categories:
                    replace(categories[INFO], LAUNCHER)
                elif LAUNCHER not in categories:
                    # Copy just the complete empty VR category, including its end tag.
                    end_kind, end_header, end_size = struct.unpack_from("<HHI", body, category_end)
                    if (end_kind != 0x103 or end_header < 16 or end_header + 8 > end_size
                            or category_end + end_size > pos
                            or string(struct.unpack_from("<I", body, category_end + end_header + 4)[0]) != "category"):
                        raise ValueError
                    clone = body[category_start:category_end + end_size]
                    body[pos:pos] = clone
                    replace(pos + categories[QUEST] - category_start, LAUNCHER)
                    pos += len(clone)
                converted = True
            in_filter = False
        pos += length
    if not converted or not metadata:
        raise ValueError
    extra.extend(bytes(-len(extra) % 4))
    out = bytearray(data[:pool+start]) + indexes + data[pool+start:pool+size] + extra + body
    struct.pack_into("<I", out, 4, len(out))
    struct.pack_into("<5I", out, pool+4, size+len(indexes)+len(extra),
                     count+len(indexes)//4, 0, flags & ~1, start+len(indexes))
    return out


def run(tool, args, message, cancelled, env=None):
    from packages import _check_cancelled
    _check_cancelled(cancelled)
    exe = ROOT / "jre/bin" / (tool + (".exe" if os.name == "nt" else ""))
    try:
        with subprocess.Popen([exe, *args], env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            deadline = time.monotonic() + 180
            try:
                while proc.poll() is None:
                    _check_cancelled(cancelled)
                    if time.monotonic() >= deadline:
                        raise RuntimeError(message)
                    time.sleep(0.1)
                if proc.returncode:
                    raise RuntimeError(message)
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(message) from exc


def sign(unsigned, output, cancelled):
    import wireless
    folder = wireless.folder / "openxr-signing"
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key, secret = folder / "local.p12", folder / "password"
    if not folder.exists():
        # Publish the complete pair together. A second instance cannot replace
        # a populated directory and must use the first publisher's identity.
        with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
            pending = Path(temp) / "signing"
            pending.mkdir(mode=0o700)
            password = os.urandom(32).hex()
            (pending / "password").write_text(password)
            run("keytool", ["-genkeypair", "-alias", "linkdesk", "-keyalg", "RSA",
                            "-keysize", "3072", "-validity", "10000", "-dname", "CN=VR LinkDesk",
                            "-keystore", pending / "local.p12", "-storetype", "PKCS12",
                            "-storepass:env", "LINKDESK_PASSWORD"],
                "无法创建本地签名", cancelled, dict(os.environ, LINKDESK_PASSWORD=password))
            try:
                pending.rename(folder)
            except OSError:
                if not folder.is_dir():
                    raise
    if not secret.is_file() or not key.is_file():
        raise RuntimeError("本地签名配置缺失，请恢复原签名文件")
    env = dict(os.environ, LINKDESK_PASSWORD=secret.read_text())
    run("java", ["-cp", ROOT/"linkdesk.jar", "LinkDeskSigner", unsigned, output, key],
        "无法签名或校验适配后的应用", cancelled, env)


class NeedsExternalBuild(RuntimeError):
    """A valid source whose runtime cannot be adapted by LinkDesk."""


def convert(path, stage, emit, cancelled):
    from packages import _check_cancelled
    emit(6, "正在检查 Quest 应用的 OpenXR 兼容性")
    unsigned, output = stage/"unsigned.apk", stage/"pico.apk"
    if path.parent != stage:
        snapshot = stage/"source.apk"
        with path.open("rb") as src, snapshot.open("xb") as dst:
            while block := src.read(1024*1024):
                _check_cancelled(cancelled)
                dst.write(block)
        path = snapshot
    with zipfile.ZipFile(path) as apk:
        names = set(apk.namelist())
        libs = {Path(n).name.lower() for n in names if n.startswith("lib/")}
        if libs & {"libfrda.so", "libfrida-gadget.so", "libfrda.config.so"}:
            if "libvrapi.so" in libs:
                raise NeedsExternalBuild("检测到 Frida 注入组件和 Oculus VrApi，无法自动适配，请使用可信 PICO 版")
            raise NeedsExternalBuild("检测到 Frida 注入组件，已停止转换。请使用可信原版 OpenXR 包或 PICO 版")
        if libs & {"libvrapi.so", "libovrplugin.so", "libovrplatformloader.so", "libovrplatform.so"}:
            raise NeedsExternalBuild("检测到 Oculus 专用运行库，无法仅通过 OpenXR 清单适配，请使用 PICO 版")
        if ARM+"libopenxr_loader.so" not in names:
            raise NeedsExternalBuild("此 Quest 专用包未包含标准 ARM64 OpenXR 加载器，请使用 PICO 版")
        if len(names) != len(apk.infolist()) or sum(i.file_size for i in apk.infolist()) > 2**32-1:
            raise RuntimeError("此 APK 有重复条目或体积过大，无法自动适配")
        try:
            manifest = adapt(apk.read("AndroidManifest.xml"))
        except (IndexError, ValueError, struct.error) as exc:
            raise NeedsExternalBuild("此应用缺少可适配的 Quest 启动入口或设备声明") from exc
        run("java", ["-cp", ROOT/"linkdesk.jar", "LinkDeskSigner", path], "原始 APK 签名校验失败", cancelled)
        emit(8, "正在适配 PICO 启动入口与 VR 应用声明")
        with zipfile.ZipFile(unsigned, "w") as dest:
            for info in apk.infolist():
                _check_cancelled(cancelled)
                name = info.filename
                if re.fullmatch(r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))", name, re.I):
                    continue
                if name == "AndroidManifest.xml":
                    dest.writestr(name, manifest, info.compress_type)
                    continue
                item = zipfile.ZipInfo(name, info.date_time)
                item.compress_type, item.file_size = info.compress_type, info.file_size
                with apk.open(info) as src, dest.open(item, "w") as dst:
                    while block := src.read(1024*1024):
                        _check_cancelled(cancelled)
                        dst.write(block)
    emit(10, "正在使用本机密钥签名并校验")
    sign(unsigned, output, cancelled)
    return output

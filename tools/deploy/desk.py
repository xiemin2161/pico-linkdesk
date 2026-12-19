"""One verified headset per operation. No global ADB selection or shell on host."""
import base64
import json
import uuid
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import threading
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import wireless as w
import device_files
import cleanup
from packages import AwaitOutput


def bind(token=None, cancelled=lambda: False):
    try:
        key, model, server, target = w.run("target")
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("ADB 服务中断，请重新连接头显。") from exc
    if token is not None and (not token or token != key):
        raise RuntimeError("目标头显已变化，请重新选择文件。")
    command = [str(Path(__file__).with_name("adb.exe")) if w.windows else "adb"]
    if server is not None:
        command += ["-P", str(server)]
    command += ["-s", target]

    def invoke(*args, timeout=120, progress=None, verify=False, source=None, destination=None):
        cleanup = args[:2] == ("shell", "rm")
        if not cleanup and cancelled():
            raise RuntimeError("已取消安装。")
        if verify or cleanup or args[0] in ("install", "push", "uninstall", "install-multiple") or args[:2] in (("shell", "mv"), ("shell", "mkdir")) or args[:3] == ("shell", "pm", "path"):
            if w.identity(target, server)[0] != key:
                raise RuntimeError("头显已切换，操作已停止。")
        output = bytearray()
        def drain():
            stream = p.stdout if destination is None else p.stderr
            for data in iter(lambda: stream.read1(8192), b""):
                output.extend(data)
                if progress:
                    matches = re.findall(rb'([0-9]{1,3})%',data)
                    if matches:
                        progress(min(100,int(matches[-1])))
        with subprocess.Popen(command + list(map(str,args)),
                              stdout=subprocess.PIPE if destination is None else destination,
                              stderr=subprocess.STDOUT if destination is None else subprocess.PIPE,
                              stdin=subprocess.DEVNULL if source is None else source,
                              creationflags=0x08000000 if w.windows else 0) as p:
            reader = threading.Thread(target=drain, daemon=True)
            reader.start()
            end = time.monotonic() + (timeout or 3600)
            try:
                while p.poll() is None:
                    if not cleanup and cancelled():
                        raise RuntimeError("已取消安装。")
                    if time.monotonic() > end:
                        raise TimeoutError("设备操作超时，请检查连接。")
                    time.sleep(.08)
            finally:
                if p.poll() is None:
                    p.kill()
                p.wait()
                reader.join()
        result = output.decode("utf-8", errors="replace").strip()
        if p.returncode or (not verify and result.startswith("Failure [")):
            if verify:
                error = device_files.remote_error(result)
                if error:
                    raise RuntimeError(error)
            for code, reason in (("UPDATE_INCOMPATIBLE","签名不一致，已保留原应用。"),
                                 ("VERSION_DOWNGRADE","版本低于已安装版本。"),
                                 ("INSUFFICIENT_STORAGE","头显空间不足。"),
                                 ("Permission denied","设备未授权写入该目录。"),
                                 ("NO_MATCHING_ABIS","处理器架构不兼容。")):
                if code in result:
                    raise RuntimeError(reason)
            if any(msg in result.lower() for msg in ("offline", "closed", "not found", "disconnected",
                    "connection reset", "broken pipe", "protocol fault", "cannot connect", "no devices")):
                raise ConnectionError("ADB 连接中断")
            raise RuntimeError("设备操作失败，请检查连接、存储空间和应用权限。")
        return result

    def adb(*args, timeout=120, progress=None, **streams):
        listing = args[0] == "shell" and args[1].startswith("if [ -d /sdcard/Android/obb/")
        retryable = (listing or args[0] == "push" or args[:2] in
                     (("shell", "sha256sum"), ("shell", "df"), ("shell", "mkdir")))
        try:
            return invoke(*args, timeout=timeout, progress=progress, **streams)
        except (OSError, subprocess.SubprocessError) as exc:
            if cancelled():
                raise RuntimeError("已取消安装。") from exc
            if retryable and re.fullmatch(r"[0-9.]+:[0-9]+", target):
                try:
                    w.via(server, "connect", target)
                    if w.identity(target, server)[0] != key:
                        raise RuntimeError("重连后头显已变化，操作已停止。")
                    return invoke(*args, timeout=timeout, progress=progress, **streams)
                except (OSError, subprocess.SubprocessError):
                    pass
            if args[0] == "install":
                raise RuntimeError("安装时 ADB 连接中断，请重连并刷新应用列表确认安装结果。") from exc
            raise RuntimeError("ADB 连接中断，请重连同一头显后重新选择文件。") from exc

    return key, "quest" if "quest" in model.lower() else "pico", adb


def info():
    key, _, adb = bind()
    data = dict(token=key, battery=-1, charging=False, used=0., total=0.)
    try:
        battery = adb("shell", "dumpsys", "battery", timeout=6)
        level = re.search(r"\blevel:\s*(\d+)", battery)
        if level:
            data.update(battery=min(100,int(level[1])), charging=bool(re.search(r"\bstatus:\s*[25]\b",battery)))
    except RuntimeError:
        pass
    try:
        row = adb("shell","df","-k","/data",timeout=6).splitlines()[-1].split()
        data.update(total=int(row[1])*1024/1e9, used=int(row[2])*1024/1e9)
    except (IndexError,ValueError,RuntimeError):
        pass
    return data


def user_apps(adb):
    lines = adb("shell","pm","list","packages","-3").splitlines()
    return sorted({s[8:] for s in lines if re.fullmatch(r"package:[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+",s)})


def cache_context(adb, token):
    if adb("shell", "am", "get-current-user", verify=True).strip() != "0":
        raise RuntimeError("仅支持头显主用户。")
    rules = cleanup.run(w.folder, token, adb, "state")["protected"]
    processes = adb("shell", "ps", "-A", "-o", "UID", verify=True).split()
    if processes[:1] != ["UID"] or "0" not in processes:
        raise RuntimeError("无法核实应用运行状态。")
    return rules, set(map(int, processes[1:]))


def cache_blocked(package, row, context):
    if context is None:
        return "无法核实保护设置或运行状态"
    rules, active = context
    uid = row.get("cacheUid")
    if type(uid) is not int or not 10000 <= uid < 20000:
        return "无法核实应用身份"
    if uid in active:
        return "应用运行中，请先退出"
    if not cleanup.cache_allowed(package, dict(active=False, size=1), rules):
        return "已受保护"
    return ""


def deep(token, package):
    """Open a verified system page only. Never submit an action on the headset."""
    if not token or not cleanup.PACKAGE.fullmatch(package):
        raise RuntimeError("请重新选择头显和应用。")
    adb = bind(token)[2]
    if package not in user_apps(adb):
        raise RuntimeError("应用已变化，请刷新列表。")
    raw = cleanup.run_catalog(adb, w.folder, token, package)
    row = next((json.loads(line) for line in raw.splitlines() if line.startswith("{")), {})
    if row.get("package") != package or type(row.get("cacheSize")) is not int or row["cacheSize"] <= 0:
        raise RuntimeError("未能确认可用缓存，请刷新列表。")
    blocked = cache_blocked(package, row, cache_context(adb, token))
    if blocked:
        raise RuntimeError(blocked)
    action = "com.android.settings.APP_STORAGE_SETTINGS"
    component = "com.android.settings/.Settings$AppStorageSettingsActivity"
    uri = "package:" + package
    resolved = adb("shell", "cmd", "package", "resolve-activity", "--brief", "--user", "0",
                   "-a", action, "-d", uri, verify=True).strip().splitlines()
    if not resolved or resolved[-1] != component:
        raise RuntimeError("头显未提供可验证的系统存储页，请在头显设置中查看。")
    result = adb("shell", "am", "start", "-W", "--user", "0", "-a", action,
                 "-d", uri, "-n", shlex.quote(component), "--es", "package", package,
                 "--es", "packageName", package, "--es", "android.intent.extra.PACKAGE_NAME",
                 package, verify=True, timeout=15)
    if "Status: ok" not in result.splitlines():
        raise RuntimeError("系统未确认打开存储页。")
    activities = adb("shell", "dumpsys", "activity", "activities", verify=True)
    for record in activities.split("* Hist  #")[1:]:
        header, _, rest = record.partition("\n")
        intent = next((line for line in rest.splitlines() if "Intent {" in line), "")
        if (component in header.split() and "u0" in header.split()
                and "dat=" + uri in intent.split() and "act=" + action in intent.split()
                and header.partition("ActivityRecord{")[2].split(" ")[0] in re.findall(
                    r"topResumedActivity=ActivityRecord\{(\w+) u0 ", activities)):
            return dict(before=row["cacheSize"], message="请在头显核对应用，只点「清除缓存」。如有重要离线内容，请保留。完成后刷新复测。")
    raise RuntimeError("未确认目标存储页仍在前台，请核对头显。")



def apps(token):
    adb = bind(token)[2]
    ids = user_apps(adb)
    items = {key: dict(package=key, name=key, icon="", size=-1) for key in ids}
    helper = Path(__file__).with_name("catalog.dex")
    if not ids or not helper.is_file():
        return list(items.values())
    context = None
    context_checked = False
    remote = "/data/local/tmp/linkdesk-" + uuid.uuid4().hex + ".dex"
    try:
        adb("push", str(helper), remote)
        adb("shell", "chmod", "444", remote)
        for index in range(0, len(ids), 100):
            data = adb("shell", "CLASSPATH=" + remote, "app_process", "/system/bin",
                       "AppCatalog", *ids[index:index+100], timeout=60)
            for line in data.splitlines():
                if not line.startswith("{"):
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                key = row.get("package")
                if key in items and isinstance(row.get("name"), str) and isinstance(row.get("size"), int):
                    items[key].update(name=" ".join(row["name"].split()) or key,
                                      size=row["size"], icon=row.get("icon") or "")
                    if type(row.get("usageSize")) is int and row["usageSize"] >= 0:
                        items[key]["usageSize"] = row["usageSize"]
                    if type(row.get("cacheSize")) is int and row["cacheSize"] >= 0:
                        if not context_checked:
                            context_checked = True
                            try:
                                context = cache_context(adb, token)
                            except cleanup.CACHE_ERRORS:
                                pass
                        items[key].update(cacheSize=row["cacheSize"], cacheBlocked=cache_blocked(key, row, context))
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # Restricted firmware may allow pm but not shell app_process.
        pass
    finally:
        try:
            adb("shell", "rm", "-f", remote)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            cleanup.receipt(w.folder, token, remote)
    return sorted(items.values(), key=lambda item: item["name"].casefold())


def diagnose(token, package):
    try:
        return _diagnose(token, package)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("诊断中断，请检查头显连接后重试。") from exc


def _diagnose(token, package):
    adb = bind(token)[2]
    if package not in user_apps(adb):
        raise RuntimeError("当前设备未列出该应用，请刷新应用列表。")
    entry = "未找到桌面或 VR 入口"
    for category, title in (("android.intent.category.LAUNCHER", "有桌面入口"),
                            ("com.picovr.intent.category.VR", "有 VR 入口"),
                            ("com.oculus.intent.category.VR", "有 Quest 入口")):
        try:
            result = adb("shell", "cmd", "package", "resolve-activity", "--brief",
                         "-a", "android.intent.action.MAIN", "-c", category, "-p", package, timeout=8)
        except RuntimeError:
            entry = "入口查询受限"
            break
        if any(line.strip().startswith(package + "/") for line in result.splitlines()):
            entry = title
            break
    try:
        result = adb("shell", "dumpsys", "activity", "exit-info", package, timeout=8)
        reason = re.search(r"\breason=(\d+)\b", result)
        if reason:
            label = {1:"自行退出", 2:"收到系统信号", 3:"内存不足", 4:"应用崩溃",
                     5:"原生库崩溃", 6:"应用无响应", 7:"初始化失败", 9:"资源占用过高",
                     10:"用户请求退出", 11:"用户停止", 16:"应用更新"}
            status = "最近退出原因：" + label.get(int(reason[1]), "其他或未知")
        else:
            status = "未读到退出记录"
    except RuntimeError:
        status = "退出记录查询受限"
    bind(token)  # Discard the result if the headset changed during the checks.
    return f"已安装 · {entry} · {status}"


def uninstall(token, package):
    adb = bind(token)[2]
    if package not in user_apps(adb):
        raise RuntimeError("只能卸载当前头显上列出的第三方应用。")
    if "Success" not in adb("uninstall", package):
        raise RuntimeError("未能确认卸载成功。")
    cleanup.remember_uninstall(w.folder, token, package)
    return {"ok":True}


def thumbs(token, path, *names):
    device_files.validate_path(path)
    if not token or not 1 <= len(names) <= 12:
        raise RuntimeError("请连接头显并选择最多 12 个媒体文件。")
    for name in names:
        device_files.validate_path(name)
        if not name or "/" in name:
            raise RuntimeError("媒体文件名无效。")
    adb = bind(token)[2]
    helper = Path(__file__).with_name("catalog.dex")
    remote = "/data/local/tmp/linkdesk-" + uuid.uuid4().hex + ".dex"
    images = {}
    # Only encode the directory once. No device filename is interpreted as shell syntax.
    payload = base64.b64encode(json.dumps([path, *names], ensure_ascii=False).encode()).decode()
    try:
        adb("push", str(helper), remote)
        adb("shell", "chmod", "444", remote, verify=True)
        data = adb("shell", "CLASSPATH=" + remote, "app_process", "/system/bin",
                   "AppCatalog", "--thumbs", payload, verify=True, timeout=35)
        for line in data.splitlines():
            index, sep, image = line.partition(":")
            if sep and index.isascii() and index.isdecimal() and len(index) <= 2 and int(index) < len(names):
                images[names[int(index)]] = image
    finally:
        try:
            adb("shell", "rm", "-f", remote)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            cleanup.receipt(w.folder, token, remote)
    return {"images":images}


def clean(token, action, arg=""):
    adb = bind(token)[2]
    try:
        return cleanup.run(w.folder, token, adb, action, arg)
    except (RuntimeError, OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError("无法读取或验证清理记录，请检查设备连接和电脑可用空间。") from exc


def files(token, action, path, local=""):
    if not token:
        raise RuntimeError("请先选择头显。")
    return device_files.run(bind(token)[2], action, path, local)


def install(token, path, emit, cancelled, *, original=False, resume=None):
    import packages
    committing = False

    def report(percent, message):
        nonlocal committing
        if percent >= 78:
            committing = True
        emit(percent, message)

    _, vendor, adb = bind(token, lambda: not committing and cancelled())
    return packages.install(path, adb, vendor, report, cancelled, original=original, follow=resume or True)


def main(op, *args):
    if op in ("install", "install-original"):
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        def report(percent, message):
            print(json.dumps(dict(percent=percent,message=message)),flush=True)
        try:
            install(*args[:2], report, stop.is_set, original=op == "install-original",
                    resume=args[2] if len(args) == 3 else None)
        except AwaitOutput as pending:
            if stop.is_set():
                raise RuntimeError("安装已取消")
            print(json.dumps(dict(percent=7, message=str(pending), output=pending.output,
                                  stamp=pending.stamp)), flush=True)
            sys.exit(42)
    else:
        print(json.dumps({"info":info,"apps":apps,"uninstall":uninstall,"diagnose":diagnose,"deep":deep,"files":files,"thumbs":thumbs,"clean":clean}[op](*args)))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception as error:
        print(str(error) if isinstance(error,RuntimeError) else "操作失败，请检查头显授权和文件。",file=sys.stderr)
        sys.exit(1)

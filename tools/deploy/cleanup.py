"""Conservative, device-bound storage review. Shared storage is never auto-deleted."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import time
import uuid
import unicodedata

import device_files

DAY = 86400
DEX = re.compile(r"/data/local/tmp/linkdesk-[a-f0-9]{32}\.dex")
PACKAGE = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+")
HASH = re.compile("[0-9a-f]{64}")
HELPER = Path(__file__).with_name("catalog.dex")
ARCHIVE = {".apk", ".apks", ".xapk", ".7z", ".zip", ".rar"}
MEDIA = {".jpg", ".jpeg", ".png", ".mp4", ".mov", ".mkv", ".webm"}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, value):
    tmp = path.with_name(uuid.uuid4().hex + ".new")
    with tmp.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def home(folder, token):
    if not HASH.fullmatch(token or ""):
        raise RuntimeError("无法确认头显身份。")
    root = folder / "cleanup" / token
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def receipt(folder, token, remote):
    # Only record failed cleanups of this instance's uniquely named helpers.
    if DEX.fullmatch(remote) and HASH.fullmatch(token or ""):
        try:
            write(home(folder, token) / (remote.rsplit("/", 1)[1] + ".receipt"),
                  dict(path=remote, sha=digest(HELPER), created=int(time.time())))
        except OSError:
            pass


def remember_uninstall(folder, token, package):
    if HASH.fullmatch(token or "") and PACKAGE.fullmatch(package):
        try:
            write(home(folder, token) / ("removed-" + package + ".json"), int(time.time()))
        except OSError:
            pass


def installed(adb):
    """Unknown users or incomplete results make uninstall inference unsafe."""
    try:
        users = adb("shell", "pm", "list", "users", verify=True).splitlines()
        ids = []
        for line in users:
            if line.strip() in ("Users:", ""):
                continue
            match = re.search(r"UserInfo\{(\d+):", line)
            if not match:
                return None
            ids.append(match[1])
        if "0" not in ids:
            return None
        packages = set()
        for user in ids:
            rows = adb("shell", "pm", "list", "packages", "-u", "--user", user, verify=True).splitlines()
            if "package:android" not in rows or not all(row.startswith("package:") for row in rows):
                return None
            packages.update(row[8:].casefold() for row in rows)
        return packages
    except (OSError, RuntimeError):
        return None


def run_catalog(adb, folder, token, mode, eviction=None):
    remote = "/data/local/tmp/linkdesk-" + uuid.uuid4().hex + ".dex"
    try:
        adb("push", str(HELPER), remote)
        adb("shell", "chmod", "444", remote, verify=True)
        args = ["CLASSPATH=" + remote, "app_process", "/system/bin", "AppCatalog", mode]
        if eviction:
            pkg, row = eviction
            args.extend([pkg, str(row["uid"]), str(row["installed"]), row["snapshot"]])
            command = idle_guard(pkg, row["uid"]) + shlex.join(args)
            text = adb("shell", "-T", command, timeout=60, verify=True)
        else:
            text = adb("shell", *args, timeout=60, verify=True)
    finally:
        try:
            adb("shell", "rm", "-f", remote)
        except (RuntimeError, OSError):
            receipt(folder, token, remote)
    return text


def inventory(adb, folder, token):
    text = run_catalog(adb, folder, token, "--inventory")
    rows = []
    for line in text.splitlines():
        if line.startswith("{"):
            row = json.loads(line)
            name = row["path"]
            if not name or any(ord(c) < 32 or c == "\ufffd" for c in name):
                continue
            device_files.validate_path(name)
            rows.append(row)
    if not any(line in ("DONE", "PARTIAL") for line in text.splitlines()):
        raise RuntimeError("头显未返回完整的扫描状态，请重试。")
    return rows, "PARTIAL" in text.splitlines()


def normalized(path):
    return unicodedata.normalize("NFC", path).casefold().strip("/")


def protected(path, rules):
    path = normalized(path)
    return any(path == normalized(rule) or path.startswith(normalized(rule) + "/") for rule in rules)


def classify(row, apps, rules):
    path = row["path"]
    parts = path.split("/")
    low = normalized(path)
    if protected(path, rules):
        return None
    suffix = Path(path).suffix.lower()
    large = row["size"] >= 500 * 1024**2
    if parts[-1].startswith("LinkDesk-Recovery-"):
        return "中断保护文件", "请通过文件管理下载核对，不自动删除", False
    if parts[-1].startswith(".linkdesk-"):
        return "传输暂存", "可能用于安装或断点续传，已保护", False
    if low.startswith("android/"):
        if len(parts) < 3 or not PACKAGE.fullmatch(parts[2]):
            return None
        package = parts[2]
        if apps is None or package.casefold() in apps:
            return None
        if row["dir"] and low.startswith("android/data/"):
            return "疑似卸载残留", "可能含存档，不清理。目录大小未统计", False
        if low.startswith("android/obb/"):
            standard = len(parts) == 4 and re.fullmatch(r"(main|patch)\.\d+\." + re.escape(package) + r"\.obb", parts[-1])
            return "疑似卸载资源", "未找到对应应用，请核对后备份到电脑" if standard else "资源用途不明，已保护", bool(standard)
        return None
    if row["dir"]:
        return None
    if suffix in ARCHIVE:
        # Restrict manual actions to standard downloads outside personal backup trees.
        allowed = len(parts) == 2 and parts[0] == "Download" and suffix in (".apk", ".xapk", ".apks")
        return ("安装包" if suffix in (".apk", ".xapk", ".apks") else "压缩包",
                "仅手动确认，先备份到电脑" if allowed else "个人下载或备份，仅供查看", allowed)
    if large:
        return "大文件", "超过 500 MB，仅供查看", False
    if suffix in (".tmp", ".log"):
        return "临时文件与日志", "来源不确定，已保护", False
    if row["mtime"] > 0 and time.time() - row["mtime"] > 180 * DAY:
        return "长期未修改", "超过 180 天未修改，仅供查看", False
    return None


def signature(row):
    return ":".join(str(row[key]) for key in ("inode", "size", "mtime", "ctime"))


def check_file(adb, row, expected=""):
    # Both the snapshot check and final removal run with the same physical parent.
    remote = row["path"] if row["safe"] else "/sdcard/" + row["path"]
    cmd = r"""
set -e
f=$1
if [ "$4" = shared ]; then
    cd -P /sdcard
    base=$PWD
    f=${f#/sdcard/}
    cd -P "./${f%/*}"
    [ "$PWD" = "$base/${f%/*}" ]
    f=./${f##*/}
fi
[ ! -L "$f" ] && [ -f "$f" ] || exit 1
stamp() { stat -c '%i:%s:%Y:%Z' "$f"; }
before=$(stamp)
[ -z "$2" ] || [ "$before" = "$2" ] || exit 1
hash=$(sha256sum "$f")
hash=${hash%% *}
[ "$before" = "$(stamp)" ] || exit 1
if [ -n "$3" ]; then
    [ "$hash" = "$3" ] || exit 1
    # Detach the name before the final check. Never unlink the original path.
    stage="./LinkDesk-Recovery-$5.bak"
    if [ "$4" = helper ]; then stage="/data/local/tmp/.linkdesk-review-$5"; fi
    [ ! -e "$stage" ] && [ ! -L "$stage" ] || exit 1
    rollback() {
        if [ -e "$stage" ] || [ -L "$stage" ]; then
            mv -nT "$stage" "$f" || true
        fi
    }
    trap rollback EXIT
    trap 'exit 1' HUP INT TERM
    mv -nT "$f" "$stage"
    [ -f "$stage" ] && [ ! -L "$stage" ] || exit 1
    after=$(stat -c '%i:%s:%Y' "$stage")
    [ "$after" = "${before%:*}" ] || exit 1
    hash=$(sha256sum "$stage")
    [ "${hash%% *}" = "$3" ] || exit 1
    rm "$stage"
    trap - EXIT HUP INT TERM
else
    printf '%s %s' "$before" "$hash"
fi
"""
    if row["safe"] and not DEX.fullmatch(remote):
        raise RuntimeError("临时文件来源不明。")
    if not row["safe"]:
        device_files.validate_path(row["path"])
    command = shlex.join(["sh", "-c", cmd, "linkdesk", remote, row.get("stamp", ""), expected,
                          "helper" if row["safe"] else "shared", row.get("stageId") or uuid.uuid4().hex])
    result = adb("shell", "-T", command, timeout=3600, verify=True)
    if expected:
        return
    stamp, _, value = result.partition(" ")
    if not re.fullmatch(r"\d+:\d+:\d+:\d+", stamp) or not HASH.fullmatch(value):
        raise RuntimeError("文件验证失败，已跳过。")
    return stamp, value


def make_item(path, size, kind, reason, allowed, safe=False, **extra):
    return dict(id=uuid.uuid4().hex, path=path, name=path.rsplit("/", 1)[-1], size=size,
                kind=kind, reason=reason, canClean=allowed, safe=safe, **extra)


def add_history(state, text):
    state["history"] = [time.strftime("%Y-%m-%d %H:%M  ") + text] + state["history"][:99]


def space(adb, state):
    fields = adb("shell", "df", "-k", "/sdcard", verify=True).splitlines()[-1].split()
    state.update(total=int(fields[1])*1024, free=int(fields[3])*1024)


CACHE_ERRORS = (OSError, RuntimeError, ValueError, KeyError, TypeError, IndexError)


def cache_snapshot(adb, folder, token):
    help_text = adb("shell", "pm", "help", verify=True)
    # Some Android builds advertise --cache-only but silently ignore shell requests.
    # Use only known, writable external cache layouts when the grant is absent.
    grant = adb("shell", "dumpsys", "package", "com.android.shell", verify=True)
    system = ("android.permission.INTERNAL_DELETE_CACHE_FILES: granted=true" in grant
              and re.search(r"(?m)^\s*clear [^\n]*\[--cache-only\] PACKAGE", help_text))
    if adb("shell", "am", "get-current-user", verify=True).strip() != "0":
        raise RuntimeError("当前用户不支持缓存清理")
    lines = run_catalog(adb, folder, token, "--caches" if system else "--external").splitlines()
    if not lines or not re.fullmatch(r"CACHES \d+", lines[-1]):
        raise RuntimeError("缓存统计未完成")
    running = adb("shell", "ps", "-A", "-o", "UID", verify=True).split()
    if running[:1] != ["UID"] or "0" not in running:
        raise RuntimeError("无法核实运行状态")
    active = set(map(int, running[1:]))
    apps = {}
    for line in lines[:-1]:
        if not line.startswith("{"):
            continue
        row = json.loads(line)
        pkg = row["package"]
        if (not PACKAGE.fullmatch(pkg) or pkg in apps or not 10000 <= row["uid"] < 20000
                or row["installed"] <= 0 or row["size"] < 0):
            raise ValueError("缓存统计无效")
        if not system and not re.fullmatch(r"[a-zA-Z0-9_-]{43}=", row["snapshot"]):
            raise ValueError("缓存快照无效")
        row["active"] = row["uid"] in active
        apps[pkg] = row
    return apps, int(lines[-1].split()[1])


def cache_allowed(pkg, row, rules):
    base = "Android/data/" + pkg
    return (not row["active"] and row["size"] > 0 and not protected(pkg, rules) and not protected(base, rules)
            and not any(normalized(rule).startswith(normalized(base) + "/") for rule in rules))


def scan_caches(adb, folder, token, state, items):
    try:
        apps, errors = cache_snapshot(adb, folder, token)
    except CACHE_ERRORS:
        return "无法读取缓存或系统不支持仅清缓存"
    for pkg, row in apps.items():
        if cache_allowed(pkg, row, state["protected"]):
            item = make_item(pkg, row["size"], "应用缓存",
                             "视频流或缩略图缓存，可能需重新加载" if "snapshot" in row else "系统缓存，可能需重新加载", True, True,
                             snapshot=row.get("snapshot"),
                             package=pkg, uid=row["uid"], installed=row["installed"])
            item["name"] = row["name"] or pkg
            items.append(item)
    if errors:
        return "部分应用缓存无法读取"
    return "系统缓存权限受限，仅检查可写的影音缓存" if any("snapshot" in r for r in apps.values()) else ""


def idle_guard(pkg, uid):
    if not PACKAGE.fullmatch(pkg) or type(uid) is not int or not 10000 <= uid < 20000:
        raise ValueError("应用信息无效")
    # Recheck owner, package and running processes immediately before eviction.
    return f'''[ "$(am get-current-user)" = 0 ] &&
[ "$(pm list packages -3 -U --user 0 --uid {uid})" = "package:{pkg} uid:{uid}" ] &&
pids=$(ps -A -o UID) &&
printf '%s\\n' "$pids" | awk 'NR==1 {{if ($1!="UID") bad=1; next}} $1 !~ /^[0-9]+$/ || $1=={uid} {{bad=1}} $1==0 {{root=1}} END {{exit (bad || !root)}}' &&
'''


def cache_command(pkg, uid):
    return idle_guard(pkg, uid) + f"pm clear --cache-only --user 0 {pkg}"


def clear_caches(adb, folder, token, state, db, only):
    targets = [i for i in state["items"] if i["kind"] == "应用缓存" and i["safe"]
               and i["canClean"] and (not only or i["id"] == only)]
    if not targets:
        return 0
    try:
        before, _ = cache_snapshot(adb, folder, token)
    except CACHE_ERRORS:
        return len(targets)
    confirmed = {}
    external = {}
    for item in targets:
        pkg = item.get("package")
        row = before.get(pkg)
        if (not row or pkg in confirmed or item["path"] != pkg
                or item.get("snapshot") != row.get("snapshot")
                or not cache_allowed(pkg, row, state["protected"])
                or any(row[k] != item.get(k) for k in ("uid", "installed"))):
            continue
        try:
            if "snapshot" in row:
                result = json.loads(run_catalog(adb, folder, token, "--evict", (pkg, row)))
                if (result["snapshot"] == row["snapshot"] and 0 < result["removed"] <= row["size"]
                        and result["count"] > 0):
                    confirmed[pkg] = item
                    external[pkg] = result
                continue
            cmd = cache_command(pkg, row["uid"])
            if adb("shell", "-T", cmd, timeout=45, verify=True).strip() == "Success":
                confirmed[pkg] = item
        except (ConnectionError, TimeoutError):
            break
        except CACHE_ERRORS:
            continue
    if not confirmed:
        return len(targets)
    try:
        after, _ = cache_snapshot(adb, folder, token)
    except CACHE_ERRORS:
        return len(targets)
    skipped = len(targets)
    for pkg, item in confirmed.items():
        row = after.get(pkg)
        if not row or any(row[k] != item[k] for k in ("uid", "installed")):
            continue
        if ("snapshot" in row) != (pkg in external):
            continue
        delta = before[pkg]["size"] - row["size"]
        if pkg in external:
            delta = min(delta, external[pkg]["removed"])
        if delta <= 0:
            continue
        skipped -= 1
        if cache_allowed(pkg, row, state["protected"]):
            item.update(size=row["size"], snapshot=row.get("snapshot"))
        else:
            state["items"].remove(item)
        if pkg in external:
            state["cleanedCount"] += external[pkg]["count"]
            state["totalCleanedCount"] += external[pkg]["count"]
        state["cleanedApps"] += 1
        state["totalCleanedApps"] += 1
        state["cleanedBytes"] += delta
        state["totalCleanedBytes"] += delta
        add_history(state, f"清理应用缓存 {delta} 字节 · {pkg}")
        write(db, state)
    return skipped


def scan(adb, folder, token, root, state, manual):
    rows, partial = inventory(adb, folder, token)
    apps = installed(adb)
    notes = []
    if partial:
        notes.append("部分目录受限或已达到扫描上限")
    if apps is None:
        notes.append("无法核实全部用户，已跳过卸载残留")
    items = []
    groups = Counter(row["size"] for row in rows if not row["dir"])
    seen = {}
    skipped = False
    budget = 1024**3
    hashes = 64
    for row in rows:
        path = row["path"]
        if protected(path, state["protected"]):
            continue
        category = classify(row, apps, state["protected"])
        size = row["size"]
        item = make_item(path, size, *(category or ("", "", False)), stamp=signature(row))
        if category and category[0].startswith("疑似卸载") and (root/("removed-" + path.split("/")[2] + ".json")).is_file():
            item["reason"] = "有本机卸载记录。" + item["reason"]
        duplicate_candidate = (manual and groups[size] > 1 and size > 0 and not row["dir"]
                               and "/" in path and not normalized(path).startswith("android/")
                               and Path(path).suffix.lower() in MEDIA | ARCHIVE)
        if duplicate_candidate and (not hashes or size > budget):
            skipped = True
        if duplicate_candidate and hashes and size <= budget:
            hashes -= 1
            budget -= size
            try:
                _, value = check_file(adb, item)
            except (OSError, RuntimeError):
                value = None
            if value and value in seen:
                item.update(kind="重复文件", reason="内容与 " + seen[value] + " 相同，仅供查看", canClean=False)
            elif value:
                seen[value] = path
        if item["canClean"]:
            # Automatic inventory must not hash GBs of game data on every connection.
            if manual:
                try:
                    item["sha"] = check_file(adb, item)[1]
                except (OSError, RuntimeError):
                    item.update(canClean=False, reason="无法验证文件，已保护")
            else:
                item.update(canClean=False, reason="手动扫描并核对内容后才可清理")
        if item["kind"]:
            items.append(item)
    if skipped:
        notes.append("重复校验已达本次上限")
    for record in root.glob("*.dex.receipt"):
        try:
            proof = json.loads(record.read_text())
            path = proof["path"]
            if not DEX.fullmatch(path) or record.name != path.rsplit("/", 1)[1] + ".receipt" or time.time() - proof["created"] < 7 * DAY or protected(path, state["protected"]):
                continue
            item = make_item(path, 0, "工具临时组件", "本机遗留超过 7 天，内容已验证", True, True)
            stamp, value = check_file(adb, item)
            if value == proof["sha"] and 0 < int(stamp.split(":")[2]) < time.time() - 7 * DAY:
                item.update(stamp=stamp, sha=value, size=int(stamp.split(":")[1]))
                items.append(item)
        except (OSError, ValueError, KeyError, RuntimeError):
            continue
    state["cacheStatus"] = scan_caches(adb, folder, token, state, items) if manual else ""
    if state["cacheStatus"]:
        notes.append(state["cacheStatus"])
    state.update(items=sorted(items, key=lambda x: (not x["safe"], -x["size"])),
                 warning="。".join(notes), message="扫描完成" if manual else "")


def select(rows, identifier):
    if re.fullmatch("[0-9a-f]{32}", identifier):
        for row in rows:
            if row["id"] == identifier:
                return row
    raise RuntimeError("记录已失效，请刷新后重试。")


def initialize_totals(state):
    # Older versions retained up to 100 text records. Only migrate known successes.
    if "totalCleanedCount" in state and "totalCleanedBytes" in state:
        return
    sizes = []
    for line in state["history"]:
        match = re.match(r"^\d{4}-\d\d-\d\d \d\d:\d\d  (?:清理工具残留|已备份并清理) (\d+) 字节 · ", line)
        if match:
            sizes.append(int(match[1]))
    state.update(totalCleanedCount=len(sizes), totalCleanedBytes=sum(sizes))


def record_removal(state, item, label):
    size = item["size"]
    state["cleanedBytes"] += size
    state["cleanedCount"] += 1
    state["totalCleanedBytes"] += size
    state["totalCleanedCount"] += 1
    name = item["name"] if item["safe"] else item["path"]
    add_history(state, f"{label} {size} 字节 · {name}")


def run(folder, token, adb, action, arg=""):
    root = home(folder, token)
    db = root / "review.json"
    state = dict(items=[], trash=[], protected=[], history=[], autoScan=True, autoClean=False,
                 total=0, free=0, warning="", scanned=False, cacheStatus="", totalCleanedApps=0)
    if db.exists():
        state.update(json.loads(db.read_text(encoding="utf-8")))
    initialize_totals(state)
    state["warning"] = ""
    # Completion figures are per operation, never replayed from saved history.
    state.update(message="", unverified=False, cleanedApps=0, cleanedBytes=0, cleanedCount=0)
    rules = state["protected"]
    single = action == "clean" and select(state["items"], arg)["safe"]
    if single:
        action = "safe"
    if action in ("scan", "auto"):
        state["scanned"] = action == "scan"
        space(adb, state)
        if action == "scan" or state["autoScan"]:
            scan(adb, folder, token, root, state, action == "scan")
        if state["free"] * 10 < state["total"]:
            state["warning"] = "可用空间不足 10%。" + state["warning"]
    elif action in ("autoScan", "autoClean") and arg in ("1", "0"):
        state[action] = arg == "1"
        state["message"] = "设置已更新"
    elif action in ("protect", "unprotect"):
        if arg.startswith("/") and not arg.startswith("/sdcard/"):
            raise RuntimeError("仅支持内部共享存储路径。")
        path = arg.removeprefix("/sdcard/").rstrip("/")
        device_files.validate_path(path)
        if not path or "\\" in path or any(ord(ch) < 32 for ch in path):
            raise RuntimeError("此文件或文件夹的路径不支持设置保护。")
        if action == "protect":
            if not any(normalized(rule) == normalized(path) for rule in rules):
                rules.append(path)
            state["items"] = [r for r in state["items"] if not protected(r["path"], rules)
                              and (r["kind"] != "应用缓存" or cache_allowed(r["package"], dict(active=False, size=r["size"]), rules))]
        else:
            rules[:] = [rule for rule in rules if normalized(rule) != normalized(path)]
        state["message"] = "锁定成功" if action == "protect" else "解锁成功"
    elif action in ("restore", "purge"):
        row = select(state["trash"], arg)
        backup = root / (arg + ".backup")
        if backup.is_symlink() or not backup.is_file() or digest(backup) != row["sha"]:
            raise RuntimeError("电脑备份缺失或已变化，已停止。")
        if action == "restore":
            device_files.run(adb, "upload", row["path"], str(backup))
            if check_file(adb, dict(row, stamp="", safe=False))[1] != row["sha"]:
                raise RuntimeError("还原校验失败，电脑备份已保留。")
            message = "已还原，电脑备份仍保留"
        else:
            backup.unlink()
            state["trash"].remove(row)
            message = "已永久删除电脑备份"
        add_history(state, message + " · " + row["path"])
        state["message"] = message
    elif action == "clean":
        item = select(state["items"], arg)
        path = item["path"]
        classification = classify(dict(path=path, size=item["size"], dir=False, mtime=0),
                                  installed(adb), rules)
        if not item["canClean"] or not classification or not classification[2]:
            raise RuntimeError("该文件已受保护或应用状态已变化，请重新扫描。")
        if shutil.disk_usage(root).free < item["size"] * 2 + 64 * 1024**2:
            raise RuntimeError("电脑备份空间不足，未清理。")
        _, original = check_file(adb, item)
        if original != item.get("sha"):
            raise RuntimeError("扫描后文件已变化，未清理。")
        backup = root / (arg + ".backup")
        device_files.run(adb, "download", path, str(backup))
        with backup.open("rb+") as f:
            os.fsync(f.fileno())
        if digest(backup) != original:
            raise RuntimeError("电脑备份校验失败，未清理。")
        when = time.strftime("%Y-%m-%d %H:%M")
        stage_id = uuid.uuid4().hex
        recovery = path.rpartition("/")[0] + "/LinkDesk-Recovery-" + stage_id + ".bak"
        entry = dict(item, sha=original, reason=when + " 已备份，未确认移除。请核对原文件及 " + recovery)
        state["trash"].insert(0, entry)
        state["items"].remove(item)
        write(db, state)
        final = classify(dict(path=path, size=item["size"], dir=False, mtime=0), installed(adb), rules)
        if not final or not final[2]:
            raise RuntimeError("应用状态已变化，已保留原文件和备份。")
        try:
            check_file(adb, dict(item, stageId=stage_id), original)
        except (OSError, RuntimeError):
            state["warning"] = "未确认移除，已保留电脑备份。请在文件管理核对原文件及可能的保护副本 " + recovery
            add_history(state, state["warning"])
            write(db, state)
            return state
        entry["reason"] = when + " 已备份并清理，建议保留 7 天"
        record_removal(state, item, "已备份并清理")
        state["message"] = "已备份到电脑并清理"
    elif action not in ("state", "safe"):
        raise RuntimeError("无法识别清理操作。")

    if action == "safe" or (action == "auto" and state["autoScan"] and state["autoClean"]):
        skipped = clear_caches(adb, folder, token, state, db, arg if single else "") if action == "safe" else 0
        for item in list(state["items"]):
            if single and item["id"] != arg:
                continue
            if not (item["safe"] and item["canClean"]):
                continue
            path = item["path"]
            if not DEX.fullmatch(path) or protected(path, rules):
                continue
            record = root / (path.rsplit("/", 1)[1] + ".receipt")
            try:
                proof = json.loads(record.read_text())
                if (proof["path"] != path or proof["sha"] != item["sha"]
                        or time.time() - proof["created"] < 7*DAY or not HASH.fullmatch(proof["sha"])):
                    skipped += 1
                    continue
                check_file(adb, item, proof["sha"])
            except (OSError, RuntimeError, ValueError, KeyError):
                skipped += 1
                continue
            state["items"].remove(item)
            record_removal(state, item, "清理工具残留")
            # Preserve partial progress if the app exits during a batch.
            write(db, state)
            try:
                record.unlink()
            except OSError:
                pass
        count = state["cleanedCount"]
        if action == "safe" or count:
            state["message"] = f"本次清理 {count} 个文件" if count else "没有可确认的安全项，未删除文件"
        if state["cleanedApps"]:
            state["message"] = f"已清理 {state['cleanedApps']} 个应用的缓存" + (f"、{count} 个文件" if count else "")
        if skipped:
            state["warning"] = f"{skipped} 项未通过复核或无法确认释放量，未计入结果，请重新扫描。"
            if not count and not state["cleanedApps"]:
                state["unverified"] = True
                state["message"] = "未确认释放空间，请重新扫描"
    if action in ("safe", "clean", "restore") or (action == "auto" and state["autoClean"]):
        try:
            space(adb, state)
        except (OSError, RuntimeError, ValueError, IndexError):
            pass
    if action != "state":
        write(db, state)
    return state

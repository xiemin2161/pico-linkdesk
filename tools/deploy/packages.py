"""Inspect and install the selected Android game on the bound ADB device."""

import hashlib
import os
import re
import shutil
import stat
import struct
import subprocess
import time
import tempfile
import uuid
import zipfile
from collections import namedtuple
from pathlib import Path, PurePosixPath


PACKAGE_NAME = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
OBB_PREFIX = re.compile(r"(main|patch|overflow[0-9]+)(?:\.([0-9]+|pakchunk[A-Za-z0-9_-]+))?")
MAX_MANIFEST_SIZE = 4 * 1024 * 1024
COPY_BLOCK_SIZE = 1024 * 1024
ANDROID_NS = "http://schemas.android.com/apk/res/android"
QUEST_MARKERS = {
    "com.oculus.supportedDevices",
    "com.oculus.intent.category.VR",
    "oculus.software.handtracking",
}
PICO_MARKERS = {
    "com.picovr.intent.category.VR",
    "com.picovr.type",
    "pvr.app.type",
}
Source = namedtuple("Source", "name path member")
Build = namedtuple("Build", "source path package split targets version label", defaults=("",))


def _check_cancelled(cancelled):
    if cancelled():
        raise RuntimeError("安装已取消")


def _utf_length(data, offset, end, utf8):
    size = 1 if utf8 else 2
    if offset + size > end:
        raise ValueError
    value = int.from_bytes(data[offset:offset + size], "little")
    offset += size
    high_bit = 1 << (size * 8 - 1)
    if value & high_bit:
        if offset + size > end:
            raise ValueError
        continuation_bits = 8 if utf8 else 16
        value = ((value & (high_bit - 1)) << continuation_bits) | int.from_bytes(
            data[offset:offset + size], "little"
        )
        offset += size
    return value, offset


def _string_pool(data, offset, header, end):
    if header < 28:
        raise ValueError
    count, _, flags, strings_start, styles_start = struct.unpack_from(
        "<5I", data, offset + 8
    )
    indexes_end = offset + header + count * 4
    start = offset + strings_start
    strings_end = offset + styles_start if styles_start else end
    if not indexes_end <= start <= strings_end <= end:
        raise ValueError

    utf8 = bool(flags & 0x100)
    width = 1 if utf8 else 2

    def string(index):
        if index == 0xFFFFFFFF:
            return None
        if index >= count:
            raise ValueError
        relative, = struct.unpack_from("<I", data, offset + header + index * 4)
        length, cursor = _utf_length(data, start + relative, strings_end, utf8)
        if utf8:
            length, cursor = _utf_length(data, cursor, strings_end, True)
        terminator = cursor + length * width
        if terminator + width > strings_end or any(data[terminator:terminator + width]):
            raise ValueError
        return data[cursor:terminator].decode("utf-8" if utf8 else "utf-16-le")

    return string


def _manifest(data):
    kind, header, end = struct.unpack_from("<HHI", data)
    if kind != 0x0003 or not 8 <= header <= end == len(data):
        raise ValueError
    offset = header
    string = None
    package = None
    label = ""
    split = None
    depth = 0
    targets = set()
    version = None
    major = 0
    while offset < end:
        kind, header, size = struct.unpack_from("<HHI", data, offset)
        if not 8 <= header <= size <= end - offset:
            raise ValueError
        chunk_end = offset + size
        if kind == 0x0001:
            string = _string_pool(data, offset, header, chunk_end)
        elif kind == 0x0102:
            extension = offset + header
            if string is None or header < 16 or extension + 20 > chunk_end:
                raise ValueError
            namespace, name, start, stride, count = struct.unpack_from(
                "<IIHHH", data, extension
            )
            tag = string(name)
            if start < 20 or stride < 20 or extension + start + stride * count > chunk_end:
                raise ValueError
            fields = set()
            if depth == 0 and package is None and tag == "manifest" and string(namespace) is None:
                fields = {(None, "package"), (None, "split"), (ANDROID_NS, "versionCode"), (ANDROID_NS, "versionCodeMajor")}
            elif depth == 1 and tag == "application":
                fields = {(ANDROID_NS, "label")}
            elif tag in ("uses-feature", "meta-data", "category"):
                fields = {(ANDROID_NS, "name")}
            for i in range(count if fields else 0):
                attr = extension + start + stride * i
                ns, name, raw, _, _, value_type, value = struct.unpack_from(
                    "<IIIHBBI", data, attr
                )
                field = (string(ns), string(name))
                if field not in fields:
                    continue
                if field[1] in ("versionCode", "versionCodeMajor"):
                    if value_type not in (16, 17):
                        raise ValueError
                    if field[1] == "versionCode":
                        version = value
                    else:
                        major = value
                    continue
                value = string(raw) if raw != 0xFFFFFFFF else (
                    string(value) if value_type == 3 else None
                )
                if field == (None, "package"):
                    package = value
                elif field == (None, "split"):
                    split = value
                elif field == (ANDROID_NS, "label"):
                    if value_type == 3 and value and not value.startswith("@"):
                        label = value
                elif value in QUEST_MARKERS:
                    targets.add("quest")
                elif value in PICO_MARKERS:
                    targets.add("pico")
            depth += 1
        elif kind == 0x0103:
            depth -= 1
            if depth < 0:
                raise ValueError
        offset = chunk_end
    if depth or not package or not re.fullmatch(PACKAGE_NAME, package):
        raise ValueError
    return package, split, targets, (None if version is None else (major << 32) | version), label


def _inspect_apk(path, source, *, manifest_only=False):
    try:
        with zipfile.ZipFile(path) as apk:
            info = apk.getinfo("AndroidManifest.xml")
            if info.file_size > MAX_MANIFEST_SIZE:
                raise ValueError
            package, split, targets, version, label = _manifest(apk.read(info))
    except (KeyError, ValueError, struct.error, zipfile.BadZipFile, RuntimeError) as exc:
        raise RuntimeError(f"无法读取 APK 的应用清单（{source.name.name}）") from exc

    return Build(source, path, package, split, targets if manifest_only else targets or _named_targets(source.name), version, label)


def _named_targets(path):
    tokens = set(re.split(r"[^a-z0-9]+", str(path).lower()))
    targets = {"pico"} if "pico" in tokens else set()
    if {"quest", "oculus"} & tokens:
        targets.add("quest")
    return targets


def _zip_sources(archive):
    sources = []
    for member in archive.infolist():
        raw = member.orig_filename.rstrip("/")
        name = PurePosixPath(raw)
        if (
            not raw or "\\" in raw or ":" in raw or "\x00" in raw
            or raw.startswith("/") or ".." in name.parts
            or stat.S_ISLNK(member.external_attr >> 16)
        ):
            raise RuntimeError("ZIP 含有不安全的路径或符号链接")
        if "__MACOSX" in name.parts or name.name.startswith("._"):
            continue
        if not member.is_dir() and name.suffix.lower() in (".apk", ".obb"):
            sources.append(Source(name, None, member))
    return sources


def _local_sources(path):
    if path.is_file() and path.suffix.lower() == ".apk":
        sources = [Source(PurePosixPath(path.name), path, None)]
        for sibling in path.parent.iterdir():
            if sibling.suffix.lower() == ".obb" and sibling.is_file() and not sibling.is_symlink():
                sources.append(Source(PurePosixPath(sibling.name), sibling, None))
        return sources
    sources = []
    if path.is_dir():
        for folder, directories, files in os.walk(path):
            base = Path(folder)
            directories[:] = sorted(name for name in directories if name != "__MACOSX" and not (base / name).is_symlink())
            for name in sorted(files):
                if name.startswith("._"):
                    continue
                item = base / name
                if item.suffix.lower() in (".apk", ".obb") and item.is_file() and not item.is_symlink():
                    sources.append(Source(PurePosixPath(item.relative_to(path).as_posix()), item, None))
    return sources


def _materialize(source, archive, stage, cancelled):
    _check_cancelled(cancelled)
    if source.path is not None:
        return source.path
    if source.member.file_size > shutil.disk_usage(stage).free:
        raise RuntimeError("本机可用空间不足，无法解压安装文件")
    # Archive member names never become local extraction paths.
    target = stage / (uuid.uuid4().hex + source.name.suffix.lower())
    with archive.open(source.member) as entry, target.open("xb") as dest:
        while True:
            _check_cancelled(cancelled)
            data = entry.read(COPY_BLOCK_SIZE)
            if not data:
                break
            dest.write(data)
    return target


def _select_build(builds, vendor):
    packages = {build.package for build in builds}
    if len(packages) != 1:
        raise RuntimeError("安装来源包含多个应用，请分别选取各自的安装文件")
    compatible = [build for build in builds if not build.targets or vendor in build.targets]
    if not compatible:
        if vendor == "pico":
            raise RuntimeError("此安装包标记为 Quest 专用，请提供同一应用的 PICO 版本")
        raise RuntimeError("此安装包标记为 PICO 专用，请提供同一应用的 Quest 版本")
    if any(build.split for build in compatible):
        raise RuntimeError("检测到拆分 APK，请提供适用于所选设备的完整 APK")
    preferred = [build for build in compatible if vendor in build.targets] or compatible
    if len(preferred) != 1:
        raise RuntimeError("检测到同一应用的多个安装包，请选取一个适用于所选设备的 APK")
    return preferred[0]


def _common_directories(left, right):
    count = 0
    for a, b in zip(left.parent.parts, right.parent.parts):
        if a != b:
            break
        count += 1
    return count


def _match_obb(name, package):
    suffix = f".{package}.obb"
    if name.endswith(suffix):
        return OBB_PREFIX.fullmatch(name[:-len(suffix)])
    return None


def _adjacent_obbs(path, package):
    # Only inspect the selected package directory, never unrelated downloads.
    for parts in ((package,), ("obb", package), ("Android", "obb", package)):
        folder = path.parent
        for part in parts:
            folder = folder / part
            if folder.is_symlink() or not folder.is_dir():
                break
        else:
            for item in sorted(folder.iterdir()):
                if (item.suffix.lower() == ".obb" and not item.name.startswith("._")
                        and not item.is_symlink() and item.is_file()):
                    yield Source(PurePosixPath(*parts, item.name), item, None)


def _select_obbs(sources, build, builds, vendor, direct_apk):
    matches = {}
    has_obbs = False
    other_platforms = [other for other in builds if other.package == build.package
                       and other.targets and vendor not in other.targets]
    stem = build.source.name.stem.removesuffix(".output")
    paired = len(other_platforms) == 1 and (
        other_platforms[0].source.name.parent == build.source.name.parent and
        {other_platforms[0].source.name.stem, build.source.name.stem} == {stem, stem + ".output"}
    )
    for source in sources:
        if source.name.suffix.lower() != ".obb":
            continue
        parent = source.name.parent
        package_folder = parent.name == build.package
        platforms = _named_targets(parent.parent if package_folder else parent)
        if platforms and vendor not in platforms:
            continue
        common = _common_directories(source.name, build.source.name)
        explicit_platform = platforms == {vendor}
        competing_depth = max(
            (_common_directories(source.name, other.source.name) for other in other_platforms),
            default=-1,
        )
        if not explicit_platform and competing_depth > common:
            continue
        has_obbs = True
        parsed = _match_obb(source.name.name, build.package)
        if not parsed:
            continue

        # Prefer OBBs in the selected APK's branch when an archive contains both editions.
        ambiguous = not explicit_platform and competing_depth == common and not (paired and package_folder)
        kind, version = parsed.groups()
        if version and version.startswith("pakchunk"):
            kind += "." + version
        matches.setdefault(kind, []).append((common, explicit_platform, ambiguous, source))
    if has_obbs and not matches and not direct_apk:
        raise RuntimeError("安装来源包含 OBB，但文件名与 APK 包名不一致")
    selected = []
    for kind in sorted(matches):
        candidates = matches[kind]
        closest = max((depth, explicit) for depth, explicit, _, _ in candidates)
        best = [(ambiguous, source) for depth, explicit, ambiguous, source in candidates
                if (depth, explicit) == closest]
        if len(best) != 1:
            raise RuntimeError(f"发现多个可匹配的 {kind} OBB，请保留该版本所需的文件")
        ambiguous, source = best[0]
        if ambiguous:
            raise RuntimeError("安装来源同时包含 PICO 和 Quest 版本，无法确认 OBB 属于哪个版本")
        selected.append(source)
    return selected


def _inspect_sibling_apks(path, sources, build, cancelled):
    if not any(_match_obb(source.name.name, build.package) for source in sources):
        return []
    siblings = []
    for sibling in path.parent.iterdir():
        if (sibling != path and sibling.suffix.lower() == ".apk"
                and sibling.is_file() and not sibling.is_symlink()):
            _check_cancelled(cancelled)
            try:
                siblings.append(_inspect_apk(sibling, Source(PurePosixPath(sibling.name), sibling, None)))
            except RuntimeError:
                continue
    return siblings


def _sha256(path, cancelled):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            _check_cancelled(cancelled)
            block = stream.read(COPY_BLOCK_SIZE)
            if not block:
                return digest.hexdigest()
            digest.update(block)


def _staging_path(remote_dir, name, digest):
    identifier = hashlib.sha256((name + ":" + digest).encode()).hexdigest()
    return f"{remote_dir}/.linkdesk-{identifier}.tmp"


def _resume_obbs(remote_dir, obbs, adb, emit, cancelled, partial=None):
    # Prior versions used random names. Never trust filename or size alone.
    wanted = {}
    for source, _, size, digest in obbs:
        wanted.setdefault((size, digest), []).append(source.name.name)
    listing = adb("shell", f"if [ -d {remote_dir} ]; then "
                  f"for f in {remote_dir}/*.obb {remote_dir}/.linkdesk-*.tmp; do "
                  'if [ -f "$f" ] && [ ! -L "$f" ]; then stat -c "%s %n" "$f"; fi; done; fi',
                  timeout=60)
    expected = {remote_dir + "/" + src.name.name: (size, digest) for src, _, size, digest in obbs}
    staging = {_staging_path(remote_dir, src.name.name, digest): (src.name.name, size, digest)
               for src, _, size, digest in obbs}
    seen = set()
    verified = {}
    sizes = {size for size, _ in wanted}
    for line in listing.splitlines():
        _check_cancelled(cancelled)
        length, _, remote = line.partition(" ")
        if not re.fullmatch("[0-9]{1,20}", length) or remote in seen:
            continue
        planned = staging.get(remote)
        if planned:
            # Only our exact content-addressed destination can be overwritten.
            # A full-length interrupted write still has to pass SHA-256.
            if partial is not None:
                partial[planned[0]] = min(int(length), planned[1])
            if int(length) != planned[1]:
                continue
        if int(length) not in sizes:
            continue
        final = expected.get(remote)
        if final:
            if final[0] != int(length):
                continue
        elif not planned and not re.fullmatch(re.escape(remote_dir) + r"/\.linkdesk-[a-f0-9]{32}\.tmp", remote):
            continue
        seen.add(remote)
        emit(14, f"正在核验上次传输，已匹配 {len(verified)}/{len(obbs)} 个文件")
        result = adb("shell", "sha256sum", remote, timeout=7200).split()
        if not result:
            continue
        identity = (int(length), result[0].lower())
        candidates = wanted.get(identity)
        if not candidates:
            continue
        if final or planned:
            name = planned[0] if planned else remote.rsplit("/", 1)[-1]
            if (planned[1:] if planned else final) != identity or name not in candidates:
                continue
            candidates.remove(name)
        else:
            name = candidates.pop()
        verified[name] = remote
    return verified


def _install(build, obbs, adb, emit, cancelled, storage_target=None):
    root = storage_target.get("root", "/sdcard") if isinstance(storage_target, dict) else "/sdcard"
    if not isinstance(root, str) or not root.startswith("/storage/") and root != "/sdcard":
        raise RuntimeError("所选安装存储不可用，请刷新存储列表。")
    remote_dir = f"{root}/Android/obb/{build.package}"
    pending = {}
    total = sum(size for _, _, size, _ in obbs)
    done = 0
    reusable = {}
    cleanup = set()
    verified = 0
    try:
        if obbs:
            _check_cancelled(cancelled)
            partial = {}
            reusable = _resume_obbs(remote_dir, obbs, adb, emit, cancelled, partial)
            reclaim = sum(size for name, size in partial.items() if name not in reusable)
            done = sum(size for source, _, size, _ in obbs if source.name.name in reusable)
            verified = len(reusable)
            if verified:
                emit(16, f"已核验 {verified}/{len(obbs)} 个文件，继续传输剩余数据")
            capacity = adb("shell", "df", "-k", "/sdcard", timeout=30).splitlines()
            if len(capacity) >= 2:
                fields = capacity[-1].split()
                if len(fields) >= 4 and fields[3].isdigit() and int(fields[3]) * 1024 < total - done - reclaim:
                    missing = total - done - reclaim - int(fields[3]) * 1024
                    raise RuntimeError(f"头显空间不足，还需释放至少 {(missing + 1048575)//1048576} MB 后重试")
            adb("shell", "mkdir", "-p", remote_dir, timeout=30)
        for source, path, size, digest in obbs:
            _check_cancelled(cancelled)
            if source.name.name in reusable:
                destination = f"{remote_dir}/{source.name.name}"
                if reusable[source.name.name] != destination:
                    pending[reusable[source.name.name]] = destination
                continue
            temporary = _staging_path(remote_dir, source.name.name, digest)
            cleanup.add(temporary)
            pending[temporary] = f"{remote_dir}/{source.name.name}"
            message = f"正在传输 {verified + 1}/{len(obbs)} · {source.name.name}"

            def transfer_progress(percent):
                transferred = done + size * min(100, max(0, percent)) / 100
                emit(18 + int(57 * transferred / max(total, 1)), message)

            transfer_progress(0)
            adb("push", "-Z", str(path), temporary, timeout=7200, progress=transfer_progress)
            done += size
            emit(18 + int(57 * done / max(total, 1)), f"正在校验 {source.name.name}")
            _check_cancelled(cancelled)
            remote_hash = adb("shell", "sha256sum", temporary, timeout=7200).split()
            if not remote_hash or remote_hash[0].lower() != digest:
                raise RuntimeError(f"OBB 校验失败（{source.name.name}）")
            verified += 1
            cleanup.discard(temporary)

        _check_cancelled(cancelled)
        emit(78, "正在安装 APK")
        install_args = ["install", "-r"]
        if storage_target:
            location = storage_target.get("installLocation") if isinstance(storage_target, dict) else None
            if location not in (1, 2):
                raise RuntimeError("所选安装存储不可用，请刷新存储列表。")
            install_args += ["--install-location", str(location)]
        install_args.append(str(build.path))
        output = adb(*install_args, timeout=3600, progress=lambda p: emit(
            78 + min(100, max(0, p)) * 17 // 100, "正在安装 APK"
        ))
        if "Success" not in (line.strip() for line in output.splitlines()):
            raise RuntimeError("设备未确认 APK 安装成功")
        emit(95, "正在应用已校验的 OBB" if pending else "正在确认安装结果")
        for temporary, destination in tuple(pending.items()):
            # Once the APK has committed, finish its OBBs even if cancellation was requested.
            try:
                adb("shell", "test", "!", "-d", destination, timeout=30)
                adb("shell", "mv", "-f", temporary, destination, timeout=30)
            except RuntimeError as exc:
                raise RuntimeError("APK 已安装，OBB 未完整写入，请检查目标目录和连接后重试") from exc
            del pending[temporary]
    except RuntimeError as exc:
        if cancelled() or "取消" in str(exc):
            cleanup.update(set(pending) - set(reusable.values()))
        elif verified and pending:
            raise RuntimeError(f"{exc} 已校验 {verified}/{len(obbs)} 个数据包，重试时将重新核验并复用。") from exc
        raise
    finally:
        if cleanup:
            try:
                adb("shell", "rm", "-f", *cleanup, timeout=30)
            except (RuntimeError, OSError, subprocess.SubprocessError):
                pass
    emit(98, "正在向头显核对安装路径")
    try:
        paths = adb("shell", "pm", "path", "--user", "current", build.package, timeout=15)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("安装命令已成功，未能回查安装路径，请刷新应用列表确认") from exc
    if not any(line.startswith("package:/") and line.endswith(".apk") for line in paths.splitlines()):
        raise RuntimeError("安装命令已成功，但当前用户下未查到 APK，请刷新应用列表确认")
    emit(100, f"已核实安装（{build.package}）")
    return build.package


def _file_stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError("只接受普通 APK 文件，不能使用链接或目录")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _snapshot_output(output, ready, cancelled):
    with output.open("rb") as src, ready.open("wb") as dst:
        while block := src.read(COPY_BLOCK_SIZE):
            _check_cancelled(cancelled)
            dst.write(block)


class AwaitOutput(RuntimeError):
    def __init__(self, output, stamp):
        super().__init__("请手动转换，结果出现后自动安装")
        self.output = str(output)
        self.stamp = ",".join(map(str, stamp))


def _follow_output(source, output, stage, emit, cancelled, *, resuming=False):
    from openxr_port import ROOT, run
    baseline = _file_stamp(source.path)
    if not baseline or source.version is None:
        raise RuntimeError("无法确认原应用版本，未自动安装")
    _check_cancelled(cancelled)
    if not _file_stamp(output):
        raise AwaitOutput(output, baseline)
    emit(7, "发现转换结果，正在确认写入完成")
    deadline = time.monotonic() + 15
    ready = stage / "verified-output.apk"
    previous = None
    incomplete = 0
    while True:
        _check_cancelled(cancelled)
        if time.monotonic() >= deadline:
            raise AwaitOutput(output, baseline)
        if _file_stamp(source.path) != baseline:
            raise RuntimeError("原 APK 已变动，请重新选择应用")
        current = _file_stamp(output)
        if current and current == previous:
            try:
                if resuming and not zipfile.is_zipfile(output):
                    raise AwaitOutput(output, baseline)
                _snapshot_output(output, ready, cancelled)
                if _file_stamp(output) != current:
                    previous = None
                    continue
                with zipfile.ZipFile(ready) as z:
                    if len(z.namelist()) != len(set(z.namelist())):
                        raise RuntimeError("转换结果含重复文件，请重新导出")
                break
            except (FileNotFoundError, PermissionError, zipfile.BadZipFile):
                if resuming:
                    raise AwaitOutput(output, baseline)
                incomplete += 1
                if incomplete >= 5:
                    raise RuntimeError("转换结果尚未写完或已损坏，请完成导出后重新选择")
        else:
            incomplete = 0
        previous = current
        for _ in range(6):
            _check_cancelled(cancelled)
            time.sleep(0.2)
    emit(9, "正在核对转换结果的包名、版本和签名")
    result = _inspect_apk(ready, Source(PurePosixPath(output.name), output, None), manifest_only=True)
    if result.package != source.package or result.version != source.version:
        raise RuntimeError("转换结果的包名或版本与原 APK 不一致，未安装")
    if result.split or "pico" not in result.targets:
        raise RuntimeError("转换结果缺少 PICO 声明或不是完整 APK，未安装")
    run("java", ["-cp", ROOT/"linkdesk.jar", "LinkDeskSigner", ready],
        "转换结果签名校验失败，未安装", cancelled)
    if _file_stamp(output) != current or _file_stamp(source.path) != baseline:
        raise RuntimeError("校验期间文件发生变化，请重新选择")
    return result._replace(source=source.source)


def _prepare(path, archive, stage, adb, vendor, emit, cancelled, original, follow,
             storage_target=None, describe=None):
    if not archive and path.is_dir():
        emit(4, "正在扫描文件夹中的 APK 和数据包")
    sources = _zip_sources(archive) if archive else _local_sources(path)
    apks = [source for source in sources if source.name.suffix.lower() == ".apk"]
    if not apks:
        raise RuntimeError("未找到 APK，请选择 APK、包含 APK 的 ZIP 或目录")
    # Bind one explicitly selected source to one sibling result. Ignore partial
    # output while reading the original manifest, even during a folder drop.
    pair = None
    if follow and not original and vendor == "pico" and not archive:
        roots = [x for x in apks if not x.path.name.lower().endswith(".output.apk")]
        if len(roots) == 1:
            expected = roots[0].path.with_suffix(".output.apk")
            if all(x == roots[0] or x.path == expected for x in apks):
                pair = expected
                apks = roots
        elif path.is_file() and path.name.lower().endswith(".output.apk"):
            candidate = path.with_name(path.name[:-len(".output.apk")] + ".apk")
            if _file_stamp(candidate):
                pair = path
                apks = [Source(PurePosixPath(candidate.name), candidate, None)]
    builds = []
    for source in apks:
        local = _materialize(source, archive, stage, cancelled)
        builds.append(_inspect_apk(local, source))
    source_vendor = vendor
    if vendor == "pico" and len(builds) == 1 and builds[0].targets == {"quest"}:
        source_vendor = "quest"
    build = _select_build(builds, source_vendor)
    if describe is not None:
        describe(build.package, build.label)
    if pair and source_vendor != "quest" and pair != path:
        pair = None
    if isinstance(follow, str):
        if not pair or source_vendor != "quest" or ",".join(map(str, _file_stamp(build.path) or ())) != follow:
            raise RuntimeError("等待期间原 APK 已变化，请重新选择应用")
        build = _follow_output(build, pair, stage, emit, cancelled, resuming=True)
    elif original:
        emit(6, "正在匹配原包数据，保留原始 APK 和签名")
    elif pair and (_file_stamp(pair) or pair == path):
        build = _follow_output(build, pair, stage, emit, cancelled)
    elif source_vendor != vendor:
        from openxr_port import NeedsExternalBuild, convert
        try:
            output = convert(build.path, stage, emit, cancelled)
        except NeedsExternalBuild:
            if not pair:
                raise
            build = _follow_output(build, pair, stage, emit, cancelled)
        else:
            adapted = _inspect_apk(output, build.source)
            if adapted.package != build.package or "pico" not in adapted.targets or adapted.split:
                raise RuntimeError("适配后的应用信息校验失败")
            build = adapted
    if follow and not original and vendor == "pico" and build.source.name.name.lower().endswith(".output.apk"):
        from openxr_port import ROOT, run
        if not archive:
            snapshot = stage / "standalone.apk"
            _snapshot_output(build.path, snapshot, cancelled)
            build = build._replace(path=snapshot)
        checked = _inspect_apk(build.path, build.source, manifest_only=True)
        if checked.package != build.package or checked.version != build.version or checked.split:
            raise RuntimeError("转换结果发生变化，未安装")
        if "pico" not in checked.targets:
            raise RuntimeError("转换结果缺少 PICO 声明，请检查所选 APK")
        run("java", ["-cp", ROOT/"linkdesk.jar", "LinkDeskSigner", build.path],
            "转换结果签名校验失败，未安装", cancelled)
    followed = build.path == stage / "verified-output.apk"
    if followed:
        # The user can finish copying the data directory while exporting.
        sources = _local_sources(path)
    direct_apk = path.is_file() and archive is None
    if direct_apk:
        sources.extend(_adjacent_obbs(path, build.package))
        builds.extend(other for other in _inspect_sibling_apks(path, sources, build, cancelled)
                      if other.path not in (pair, build.source.path))
    obbs = []
    selected = _select_obbs(sources, build, builds, source_vendor, direct_apk)
    if followed:
        emit(11, f"已确认转换结果，匹配到 {len(selected)} 个数据包")
    for index, source in enumerate(selected, 1):
        emit(12, f"正在读取 {index}/{len(selected)} · {source.name.name}")
        local = _materialize(source, archive, stage, cancelled)
        obbs.append((source, local, local.stat().st_size, _sha256(local, cancelled)))
    return _install(build, obbs, adb, emit, cancelled, storage_target)


def install(path, adb, vendor, emit, cancelled, *, original=False, follow=False, storage_target=None, describe=None):
    """Install a single APK or an APK and matching OBBs from one ZIP/folder."""
    _check_cancelled(cancelled)
    if vendor not in ("pico", "quest"):
        raise RuntimeError("请连接并选择 PICO 或 Quest 设备")
    path = Path(path).expanduser()
    if path.is_symlink() or not (path.is_file() or path.is_dir()):
        raise RuntimeError("无法读取所选安装文件")
    emit(2, "正在检查安装文件")
    try:
        if path.is_file() and path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path, allowZip64=True) as archive:
                with tempfile.TemporaryDirectory(prefix="linkdesk-package-") as stage:
                    return _prepare(path, archive, Path(stage), adb, vendor, emit, cancelled, original, follow, storage_target, describe)
        with tempfile.TemporaryDirectory(prefix="linkdesk-package-") as stage:
            return _prepare(path, None, Path(stage), adb, vendor, emit, cancelled, original, follow, storage_target, describe)
    except (OSError, ValueError, NotImplementedError, zipfile.BadZipFile) as exc:
        raise RuntimeError("无法读取或解压安装文件") from exc

#!/usr/bin/env python3
"""Build the Android companion with the SDK tools and a persistent local signing identity."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile


SOURCE = Path(__file__).resolve().parent
PROJECT = SOURCE.parents[2]
PLATFORM = PROJECT.parents[2]
TASK_ID = "linkdesk-companion-build"
MIN_SDK = "30"
TARGET_SDK = "36"


def environment_path(keys, fallback):
    for key in keys:
        if os.environ.get(key):
            return Path(os.environ[key]).expanduser()
    return fallback


def run(env, *command):
    subprocess.run([str(argument) for argument in command], check=True, env=env)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def workspace():
    work = PROJECT / ".codex/work" / TASK_ID
    work.mkdir(parents=True, exist_ok=True)
    lock = work / ".active.lock"
    # Both desktop builds may request the same signing identity concurrently.
    for _ in range(120):
        try:
            lock.mkdir()
            break
        except FileExistsError:
            time.sleep(0.5)
    else:
        raise RuntimeError("头显助手打包仍被占用，请检查并行构建任务。")
    state = work / "cleanup-state.json"
    progress = {"taskId": TASK_ID, "status": "running", "startedAtUtc": timestamp()}
    try:
        state.write_text(json.dumps(progress) + "\n", encoding="utf-8")
        yield work
        progress.update(status="succeeded", completedAtUtc=timestamp())
    finally:
        if progress["status"] == "running":
            progress.update(status="failed", completedAtUtc=timestamp())
        try:
            state.write_text(json.dumps(progress) + "\n", encoding="utf-8")
        finally:
            lock.rmdir()


def identity(env, java, scratch):
    signer = PROJECT / ".codex/signing/linkdesk-companion"
    if not signer.exists():
        signer.parent.mkdir(parents=True, exist_ok=True)
        candidate = scratch / "signer"
        candidate.mkdir(mode=0o700)
        password = candidate / "password"
        fd = os.open(password, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(secrets.token_hex(32) + "\n")
        run(env, java / "bin/keytool",
            "-genkeypair", "-keystore", candidate / "key.p12", "-storetype", "PKCS12",
            "-alias", "linkdesk-companion", "-storepass:file", password,
            "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000",
            "-dname", "CN=VR LinkDesk Companion")
        (candidate / "key.p12").chmod(0o600)
        candidate.rename(signer)
    key = signer / "key.p12"
    password = signer / "password"
    if not key.is_file() or not password.is_file():
        raise RuntimeError("本地签名文件缺失，请恢复原签名目录以继续签发升级包。")
    return key, password


def build(output):
    version = (PROJECT / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2}", version):
        raise RuntimeError("VERSION 必须是各段小于 1000 的语义版本号。")
    major, minor, patch = map(int, version.split("."))
    version_code = max(1, major * 1_000_000 + minor * 1_000 + patch)
    sdk = environment_path(("ANDROID_SDK_ROOT", "ANDROID_HOME"), PLATFORM / "environment/android")
    java = environment_path(("JAVA_HOME",), PLATFORM / "environment/java/temurin-17/Contents/Home")
    tools = sdk / "build-tools/36.0.0"
    android_jar = sdk / f"platforms/android-{TARGET_SDK}/android.jar"
    for dependency in (java / "bin/javac", java / "bin/keytool", android_jar, tools / "aapt2",
                       tools / "d8", tools / "zipalign", tools / "apksigner"):
        if not dependency.is_file():
            raise RuntimeError(f"缺少构建依赖：{dependency}")

    with workspace() as work, tempfile.TemporaryDirectory(dir=work, prefix="apk-") as directory:
        scratch = Path(directory)
        env = {**os.environ, "JAVA_HOME": str(java), "TMPDIR": directory}
        classes = scratch / "classes"
        dex = scratch / "dex"
        classes.mkdir()
        dex.mkdir()
        sources = sorted((SOURCE / "src").rglob("*.java"))
        run(env, java / "bin/javac", "--release", "8", "-encoding", "UTF-8",
            "-classpath", android_jar, "-d", classes, *sources)
        run(env, tools / "d8", "--min-api", MIN_SDK, "--lib", android_jar,
            "--output", dex, *sorted(classes.rglob("*.class")))
        unsigned = scratch / "unsigned.apk"
        aligned = scratch / "aligned.apk"
        signed = scratch / "signed.apk"
        resources = scratch / "resources.zip"
        run(env, tools / "aapt2", "compile", "--dir", SOURCE / "res", "-o", resources)
        run(env, tools / "aapt2", "link", resources, "-I", android_jar, "--manifest", SOURCE / "AndroidManifest.xml",
            "--min-sdk-version", MIN_SDK, "--target-sdk-version", TARGET_SDK,
            "--version-code", version_code, "--version-name", version, "-o", unsigned)
        with ZipFile(unsigned, "a") as archive:
            for bytecode in sorted(dex.glob("classes*.dex")):
                archive.write(bytecode, bytecode.name)
        run(env, tools / "zipalign", "-f", "4", unsigned, aligned)
        key, password = identity(env, java, scratch)
        run(env, tools / "apksigner", "sign", "--ks", key, "--ks-key-alias", "linkdesk-companion",
            "--ks-pass", f"file:{password}", "--out", signed, aligned)
        run(env, tools / "apksigner", "verify", "--print-certs", signed)
        with ZipFile(signed) as archive:
            required = {"AndroidManifest.xml", "classes.dex"}
            if not required.issubset(archive.namelist()) or archive.testzip():
                raise RuntimeError("APK 内容不完整。")
        output.parent.mkdir(parents=True, exist_ok=True)
        signed.replace(output)


def main():
    parser = argparse.ArgumentParser(description="构建 VR LinkDesk 头显助手 APK")
    parser.add_argument("output", type=Path, metavar="输出APK完整路径")
    output = parser.parse_args().output
    if not output.is_absolute() or output.suffix.lower() != ".apk":
        parser.error("请指定以 .apk 结尾的完整路径。")
    try:
        build(output)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"构建失败：{error}", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

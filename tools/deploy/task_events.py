"""Versioned task records shared by the desktop clients and their backends."""
from base64 import b64decode
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4


CATEGORIES = ("连接与配对", "头显日志", "应用管理", "文件管理", "空间管理", "截图、录屏与投屏", "更新与设置", "其他")
STATES = {"recorded", "running", "succeeded", "failed", "cancelled"}
_active = ContextVar("linkdesk_task", default=None)
action_source = ContextVar("linkdesk_action_source", default="")
_listener = None


def set_listener(listener):
    global _listener
    _listener = listener


def deliver(event):
    try:
        if _listener is not None:
            _listener(event)
            return True
        mailbox = os.environ.get("LINKDESK_TASK_EVENTS_DIR")
        if not mailbox:
            return
        target = Path(mailbox) / (event["id"] + ".json")
        temporary = target.with_suffix(".part")
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as output:
            json.dump(event, output, ensure_ascii=False)
        temporary.replace(target)
        return True
    except Exception:
        # Diagnostics must never change the outcome of the operation.
        pass


def application_record(package, name="", icon=""):
    if (not isinstance(package, str) or len(package) > 255
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package)):
        return None
    name = " ".join(name.split())[:120] if isinstance(name, str) else ""
    if name == package:
        name = ""
    if icon and isinstance(icon, str) and len(icon) <= 65_536:
        try:
            png = b64decode(icon, validate=True)
            if (png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR") and len(png) >= 33
                    and all(1 <= int.from_bytes(png[i:i+4], "big") <= 128 for i in (16, 20))):
                return dict(package=package, name=name or "", icon=icon)
        except ValueError:
            pass
    return dict(package=package, name=name or "", icon="")


class Task:
    def __init__(self, category, title):
        self.id = uuid4().hex
        self.category = category
        source = action_source.get() or os.environ.get("LINKDESK_ACTION_SOURCE")
        self.title = "菜单 · " + title if source == "menu" and category == "连接与配对" else title
        self.started_at = time.time()
        self.started = time.monotonic()
        self.stages = {}
        self.terminal = False
        self.application = None
        self._application_pending = False

    def set_application(self, package, name="", icon=""):
        candidate = application_record(package, name, icon)
        if not candidate or self.terminal:
            return
        if self.application and self.application["package"] == package:
            candidate = {key: value or self.application[key] for key, value in candidate.items()}
        if candidate != self.application:
            self.application = candidate
            self._application_pending = True

    def emit(self, stage, state, code, message, action="", *, terminal=False):
        if self.terminal:
            return
        self.terminal = terminal
        now = time.monotonic()
        if state == "running":
            self.stages[stage] = now
        stage_start = self.stages.get(stage, now)
        record = dict(id=uuid4().hex, taskId=self.id, category=self.category, task=self.title,
                     stage=stage, state=state, code=code, message=message, action=action,
                     at=time.time(), startedAt=self.started_at,
                     elapsedMs=max(0, int((now - self.started) * 1000)),
                     stageElapsedMs=max(0, int((now - stage_start) * 1000)),
                     terminal=terminal)
        if self._application_pending:
            record["application"] = self.application
            self._application_pending = False
        deliver(record)

    def finish(self, state="succeeded", code="TASK_COMPLETED", message="操作已完成。", action=""):
        self.emit("结束", state, code, message, action, terminal=True)


def current():
    return _active.get()


@contextmanager
def bound(task):
    context = _active.set(task)
    try:
        yield
    finally:
        _active.reset(context)


@contextmanager
def tracked(category, title, application=None):
    previous = current()
    if previous:
        yield previous
        return
    task = Task(category, title)
    if application:
        task.set_application(**application)
    task.emit("开始", "running", "TASK_STARTED", "正在执行。")
    with bound(task):
        try:
            yield task
        except Exception:
            task.finish("failed", "TASK_FAILED", "操作未完成。", "请查看本任务的失败阶段后重试。")
            raise
        else:
            task.finish()


def execute(category, title, function, *args, task_application=None, **kwargs):
    with tracked(category, title, task_application) as task:
        result = function(*args, **kwargs)
        if isinstance(result, dict) and result.get("ok") is False:
            task.finish("failed", "TASK_REJECTED", "操作未获确认。", "请检查当前状态后重试。")
        return result


def step(stage, state, code, message, action=""):
    task = current()
    if task:
        task.emit(stage, state, code, message, action)


@contextmanager
def phase(stage, code, message, action):
    step(stage, "running", code, message)
    try:
        yield
    except Exception:
        step(stage, "failed", code + "_FAILED", "该阶段未完成。", action)
        raise
    else:
        step(stage, "succeeded", code + "_DONE", "该阶段已完成。")


def valid_record(event):
    return (isinstance(event, dict) and event.get("category") in CATEGORIES
            and event.get("state") in STATES and all(isinstance(event.get(key), str)
            for key in ("id", "taskId", "task", "stage", "code", "message", "action"))
            and all(type(event.get(key)) in (float, int) and 0 <= event[key] < 253_402_300_799
                    for key in ("at", "startedAt", "elapsedMs"))
            and type(event.get("terminal", False)) is bool
            and type(event.get("stageElapsedMs", 0)) is int and event.get("stageElapsedMs", 0) >= 0)

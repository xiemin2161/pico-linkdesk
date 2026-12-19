"""Windows VR LinkDesk。设备操作和缩略图读取分别串行执行。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PureWindowsPath
import os
from tempfile import TemporaryDirectory
from time import monotonic
from re import fullmatch
from time import localtime, strftime

from base64 import b64decode
from io import BytesIO
from collections import deque

import wx
import wx.adv
from wx.lib.wordwrap import wordwrap
import wireless
import desk
import updater
from threading import Event


APPS_PAGE = 1
FILES_PAGE = 2
SPACE_PAGE = 3
INSTALL_TAB = 0
UNINSTALL_TAB = 1
CLEANUP_TAB = 0
DEEP_TAB = 1
IMAGE_TYPES = {
    ".png": wx.BITMAP_TYPE_PNG, ".jpg": wx.BITMAP_TYPE_JPEG, ".jpeg": wx.BITMAP_TYPE_JPEG,
    ".gif": wx.BITMAP_TYPE_GIF, ".bmp": wx.BITMAP_TYPE_BMP,
}
VIDEO_TYPES = {".mp4", ".m4v", ".mov", ".avi", ".wmv", ".webm", ".mkv"}
DEVICE_FILE_DRAG = "VR-LinkDesk-Device-File"


def selected_transport(s):
    if s.get("mode") in ("usb", "wifi"):
        return s["mode"]
    return "usb" if s.get("usb") else "wifi"


def describe(s):
    if selected_transport(s) == "usb":
        if s.get("token"):
            return "USB 已连接", "可以通过数据线安装应用、管理文件和清理空间。"
        return "等待 USB 连接或授权", "请用数据线连接一台头显，在头显里允许 USB 调试。"
    if s["online"] and s.get("token"):
        return "无线已连接", "可以通过 Wi-Fi 安装应用和调试。"
    if s["usb"]:
        if s["listening"]:
            return "等待无线连接", "端口已开启，点击无线连接即可继续调试。"
        return "无线未连接", "请将头显和电脑接入同一可信局域网，再开启无线连接。"
    if s["enrolled"]:
        return "无线未连接", "重启或更换网络后，请插线重新读取地址。"
    return "无线未连接", "首次开启无线调试，请插入数据线并在头显内授权。"


def connection_label(s):
    if not s:
        return "未连接"
    transport = "USB" if selected_transport(s) == "usb" else "Wi-Fi"
    return transport + (" 已连接" if s.get("token") else " 未连接")


CHECK_PATH = "M16.242641 16.242641A6 6 0 1 1 16.242641 7.757359L17.36 8.88 M13.68 8.88H17.36V5.2"


def rolling_arrow(shift):
    # Clip both copies to the center strip before rendering with wx SVG.
    parts = []
    for top in (6 - shift, 24 - shift):
        if top + 12 <= 4 or top >= 20:
            continue
        parts.append(f"M12 {max(top, 4)}V{min(top + 12, 20)}")
        start, end = max(0, 4 - top), min(5, 20 - top)
        if start < end:
            for side in (-1, 1):
                parts.append(f"M{12 + side * start} {top + start}L{12 + side * end} {top + end}")
    return " ".join(parts)


def icon_bitmap(size, path, circle=None, angle=0, stroke=None):
    background = f'<circle cx="12" cy="12" r="12" fill="{circle}"/>' if circle else ""
    stroke = stroke or ("#FFFFFF" if circle else "#28558A")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
           f'{background}<path transform="rotate({angle} 12 12)" d="{path}" fill="none" '
           f'stroke="{stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pixels = wx.Size(size, size)
    return wx.BitmapBundle.FromSVG(svg, pixels).GetBitmap(pixels)


def connection_icons(size):
    paths = {
        "usb": "M9 9V3H15V9 M11.5 6H12.5 M7 9H17V14Q17 17 14 17H10Q7 17 7 14Z M12 17V22",
        "wifi": "M2 8Q12 -0.5 22 8 M5.5 12Q12 6 18.5 12 M9 16Q12 13 15 16 M11.8 20H12.2",
        "source": "M19 9C19 14 12 21 12 21S5 14 5 9A7 7 0 0 1 19 9Z M14.5 9A2.5 2.5 0 1 1 9.5 9A2.5 2.5 0 1 1 14.5 9Z",
        "model": "M2 9Q2 6 6 6H18Q22 6 22 9V15Q21 20 16 17L13 15H11L8 17Q3 20 2 15Z",
    }
    return {key: icon_bitmap(size, path) for key, path in paths.items()}


def request(mode):
    message = ""
    failed = False
    if mode != "status":
        try:
            message = wireless.run(mode)
        except RuntimeError as exc:
            message, failed = str(exc), True
        except Exception:
            message, failed = "操作失败，请检查设备和调试工具。", True
    try:
        return wireless.run("status"), message, failed
    except RuntimeError as exc:
        return None, message if failed else str(exc), True
    except Exception:
        return None, message if failed else "未能读取状态，请检查调试工具。", True


class Drop(wx.FileDropTarget):
    def __init__(self, frame):
        super().__init__()
        self.frame = frame

    def OnDropFiles(self, x, y, filenames):
        return self.frame.enqueue(filenames)


class HeadsetFileDrop(wx.DropTarget):
    def __init__(self, frame, view=None):
        super().__init__()
        self.frame = frame
        self.view = view
        self.highlight = wx.NOT_FOUND
        self.data = wx.DataObjectComposite()
        self.local_files = wx.FileDataObject()
        self.data.Add(self.local_files)
        self.data.Add(wx.CustomDataObject(wx.DataFormat(DEVICE_FILE_DRAG)))
        self.SetDataObject(self.data)

    def folder_at(self, x, y):
        if self.view is not None and self.view is self.frame.file_list:
            index, _ = self.view.HitTest((x, y))
            if 0 <= index < len(self.frame.file_items) and self.frame.file_items[index]["dir"]:
                return index
        return wx.NOT_FOUND

    def drop_folder(self, x, y):
        ready = self.frame.file_actions_ready()
        index = self.folder_at(x, y) if ready else wx.NOT_FOUND
        drag = self.frame.file_drag
        if drag and (index == wx.NOT_FOUND or drag[0] != self.frame.file_context()
                     or drag[1] == self.frame.child_file_path(self.frame.file_items[index]["name"])):
            return wx.NOT_FOUND
        return index

    def OnDragOver(self, x, y, default):
        index = self.drop_folder(x, y)
        if index != self.highlight:
            self.OnLeave()
            if index != wx.NOT_FOUND:
                self.view.SetItemBackgroundColour(index, "#CFE2FF")
                self.highlight = index
        if self.frame.file_drag:
            return wx.DragMove if index != wx.NOT_FOUND else wx.DragNone
        return wx.DragCopy if self.frame.file_actions_ready() else wx.DragNone

    def OnEnter(self, x, y, default):
        return self.OnDragOver(x, y, default)

    def OnLeave(self):
        if 0 <= self.highlight < len(self.frame.file_items):
            self.view.SetItemBackgroundColour(self.highlight, self.view.GetBackgroundColour())
        self.highlight = wx.NOT_FOUND

    def OnDrop(self, x, y):
        return self.frame.file_actions_ready() and (not self.frame.file_drag or self.drop_folder(x, y) != wx.NOT_FOUND)

    def OnData(self, x, y, default):
        self.OnLeave()
        if not self.GetData():
            return wx.DragNone
        folder = self.drop_folder(x, y)
        destination = self.frame.file_path
        if folder != wx.NOT_FOUND:
            destination = self.frame.child_file_path(self.frame.file_items[folder]["name"])
        source_format = self.data.GetReceivedFormat()
        if source_format.GetType() == wx.DF_FILENAME:
            if self.frame.upload_files(self.frame.file_context(), destination, self.local_files.GetFilenames()):
                return wx.DragCopy
        elif source_format.GetId() == DEVICE_FILE_DRAG and self.frame.file_drag and folder != wx.NOT_FOUND:
            context, source = self.frame.file_drag
            if self.frame.move_file(context, source, destination):
                return wx.DragMove
        return wx.DragNone


def space_size(size):
    if size >= 1024**3:
        return f"{size / 1024**3:.2f} GB"
    if size >= 1024**2:
        return f"{size / 1024**2:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def app_storage_size(item):
    usage = item.get("usageSize")
    if type(usage) is int and usage >= 0:
        return usage, True
    return item.get("size", -1), False


def app_cache_size(item):
    size = item.get("cacheSize")
    return size if type(size) is int and size >= 0 else -1


def app_cache_blocked(item):
    if item.get("cacheBlocked"):
        return item["cacheBlocked"]
    size = app_cache_size(item)
    if size < 0:
        return "无法读取缓存容量"
    return "暂无可清理的缓存" if size == 0 else ""


def cache_comparison(before, after):
    if after is None:
        return ""
    if after < 0:
        return "本次无法复测缓存"
    delta = after - before
    if delta == 0:
        return "复测无变化"
    direction = "增加" if delta > 0 else "减少"
    return f"复测{direction} {space_size(abs(delta))}"


class CleanupRing(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.SetMinSize(self.FromDIP((280, 236)))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.caption = ""
        self.value = ""
        self.spinning = ""
        self.angle = 0
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_PAINT, self.paint)
        self.Bind(wx.EVT_TIMER, self.tick, self.timer)

    def show_value(self, caption, value, spinning):
        self.caption, self.value, self.spinning = caption, value, spinning
        self.SetName(f"{caption} {value}".strip())
        if spinning and not self.timer.IsRunning():
            self.angle = 0
            self.timer.Start(33)
        elif not spinning:
            self.timer.Stop()
        self.Refresh(False)

    def tick(self, event):
        self.angle = (self.angle + (0.15 if self.spinning == "clean" else 0.10)) % 6.283185
        self.Refresh(False)

    def paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush("#FFFFFF"))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        if not gc:
            return
        width, height = self.GetClientSize()
        diameter = min(width, height, self.FromDIP(230))
        x, y = (width - diameter) / 2, (height - diameter) / 2
        inset = self.FromDIP(11)
        if diameter <= 2 * inset:
            return
        gc.SetPen(wx.TRANSPARENT_PEN)
        gradient = gc.CreateLinearGradientBrush(x, y, x + diameter, y + diameter,
                                                 wx.Colour("#245EFF"), wx.Colour("#00C9DE"))
        gc.SetBrush(wx.Brush("#E6EFFA") if self.spinning else gradient)
        gc.DrawEllipse(x, y, diameter, diameter)
        gc.SetBrush(wx.Brush("#FFFFFF"))
        gc.DrawEllipse(x + inset, y + inset, diameter - 2 * inset, diameter - 2 * inset)
        if self.spinning:
            radius = (diameter - inset) / 2
            cleaning = self.spinning == "clean"
            segments = 42 if cleaning else 26
            for segment in range(segments):
                t = segment / (segments - 1)
                colour = (wx.Colour(round(207 - 207 * t), round(245 - 72 * t), round(235 - 85 * t))
                          if cleaning else wx.Colour(round(216 - 203 * t), round(234 - 65 * t), round(249 - 22 * t)))
                gc.SetPen(wx.Pen(colour, inset))
                arc = gc.CreatePath()
                start = self.angle + segment * 0.055
                arc.AddArc(width / 2, height / 2, radius, start, start + 0.061, True)
                gc.StrokePath(arc)
        font = self.GetFont()
        gc.SetFont(font.Larger().Bold(), wx.Colour("#435A72"))
        w, h = gc.GetTextExtent(self.caption)[:2]
        gc.DrawText(self.caption, (width - w) / 2, (height - h) / 2 - (self.FromDIP(24) if self.value else 0))
        if self.value:
            value_font = font.Bold()
            value_font.SetPointSize(25)
            gc.SetFont(value_font, wx.Colour("#132D50"))
            w, h = gc.GetTextExtent(self.value)[:2]
            gc.DrawText(self.value, (width - w) / 2, (height - h) / 2 + self.FromDIP(13))


class CleanupPage:
    def __init__(self, frame, page):
        self.frame = frame
        self.token = ""
        self.needs_state = True
        self.busy = False
        self.data = {}
        self.last_warning = ""
        self.phase = "initial"
        self.cleaned_bytes = 0
        self.cleaned_count = 0
        self.cleaned_apps = 0
        dip = frame.FromDIP
        body = page.GetSizer()
        navigation = wx.BoxSizer(wx.HORIZONTAL)
        navigation.AddStretchSpacer()
        self.navigation = []
        self.sections = sections = wx.Simplebook(page)
        for index, label in enumerate(("清理首页", "明细", "回收站", "保护", "历史", "设置")):
            button = wx.Button(page, label=label, style=wx.BU_EXACTFIT)
            button.Bind(wx.EVT_BUTTON, lambda _, selected=index: self.show_section(selected))
            navigation.Add(button, 0, wx.LEFT, dip(8))
            self.navigation.append(button)
        body.Add(navigation, 0, wx.EXPAND | wx.BOTTOM, dip(8))
        body.Add(sections, 1, wx.EXPAND)
        home = wx.Panel(sections)
        home.SetBackgroundColour("#FFFFFF")
        sections.AddPage(home, "清理首页")
        layout = wx.BoxSizer(wx.VERTICAL)
        home.SetSizer(layout)
        layout.AddStretchSpacer()
        self.ring = CleanupRing(home)
        layout.Add(self.ring, 0, wx.ALIGN_CENTER_HORIZONTAL)
        self.summary = wx.StaticText(home, label=" ", style=wx.ALIGN_CENTER_HORIZONTAL)
        layout.Add(self.summary, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, dip(8))
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.scan = wx.Button(home, label="开始扫描", size=dip((145, 38)))
        self.scan.SetBackgroundColour("#095EE8")
        self.scan.SetForegroundColour(wx.WHITE)
        self.scan.Bind(wx.EVT_BUTTON, lambda _: self.primary_action())
        actions.Add(self.scan)
        layout.Add(actions, 0, wx.ALIGN_CENTER_HORIZONTAL)
        layout.AddStretchSpacer()
        self.tables = {}
        self.details = {}
        self.actions = {}
        for key, title in (("items", "扫描结果"), ("trash", "电脑回收站")):
            section = wx.Panel(sections)
            sections.AddPage(section, title)
            section.SetSizer(wx.BoxSizer(wx.VERTICAL))
            layout = section.GetSizer()
            if key == "items":
                self.cumulative = wx.StaticText(section, label="累计清理 0 B · 0 个文件")
                self.cumulative.SetFont(self.cumulative.GetFont().Bold())
                layout.Add(self.cumulative, 0, wx.TOP | wx.LEFT | wx.RIGHT, dip(8))
            table = wx.ListCtrl(section, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.LC_HRULES)
            self.tables[key] = table
            table.SetName(title)
            for column, (name, width) in enumerate((("名称", 153), ("分类", 112), ("大小", 82),
                                                     ("判定", 100), ("路径", 142), ("原因", 200))):
                table.InsertColumn(column, name, width=dip(width))
            for event_type in (wx.EVT_LIST_ITEM_SELECTED, wx.EVT_LIST_ITEM_DESELECTED):
                table.Bind(event_type, self.update_controls)
            layout.Add(table, 1, wx.EXPAND | wx.ALL, dip(8))
            details = wx.TextCtrl(section, size=dip((-1, 50)), style=wx.TE_READONLY | wx.TE_MULTILINE)
            details.SetName(title + "所选项目的路径和原因")
            self.details[key] = details
            layout.Add(details, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, dip(8))
            footer = wx.BoxSizer(wx.HORIZONTAL)
            if key == "trash":
                footer.Add(wx.StaticText(section, label="建议保留备份 7 天"), 0, wx.ALIGN_CENTER_VERTICAL)
            footer.AddStretchSpacer()
            for action, label in ((("clean", "清理所选"),) if key == "items"
                                  else (("restore", "恢复"), ("purge", "永久删除"))):
                button = wx.Button(section, label=label)
                button.Bind(wx.EVT_BUTTON, lambda _, operation=action: self.selected_action(operation))
                self.actions[action] = button
                footer.Add(button, 0, wx.LEFT, dip(8))
            layout.Add(footer, 0, wx.EXPAND | wx.ALL, dip(8))

        protection = wx.Panel(sections)
        sections.AddPage(protection, "保护目录")
        protection.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.protected = wx.ListBox(protection, style=wx.LB_HSCROLL)
        self.protected.Bind(wx.EVT_LISTBOX, self.update_controls)
        protection.GetSizer().Add(self.protected, 1, wx.EXPAND | wx.ALL, dip(8))
        protected_actions = wx.BoxSizer(wx.HORIZONTAL)
        self.protect = wx.Button(protection, label="添加保护目录")
        self.unprotect = wx.Button(protection, label="移除保护")
        self.protect.Bind(wx.EVT_BUTTON, self.add_protected)
        self.unprotect.Bind(wx.EVT_BUTTON, lambda _: self.remove_protected())
        protected_actions.Add(self.protect, 0, wx.RIGHT, dip(8))
        protected_actions.Add(self.unprotect)
        protection.GetSizer().Add(protected_actions, 0, wx.ALL, dip(8))
        history = wx.Panel(sections)
        sections.AddPage(history, "清理历史")
        history.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.history = wx.ListBox(history, style=wx.LB_HSCROLL)
        history.GetSizer().Add(self.history, 1, wx.EXPAND | wx.ALL, dip(8))
        settings = wx.Panel(sections)
        sections.AddPage(settings, "设置")
        settings.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.auto_scan = wx.CheckBox(settings, label="连接后自动扫描")
        self.auto_clean = wx.CheckBox(settings, label="自动清理工具残留")
        self.auto_clean.SetToolTip("开启自动扫描后生效。应用缓存需手动清理。")
        self.auto_scan.Bind(wx.EVT_CHECKBOX, lambda event: self.set_auto("autoScan", event.IsChecked()))
        self.auto_clean.Bind(wx.EVT_CHECKBOX, lambda event: self.set_auto("autoClean", event.IsChecked()))
        for control in (self.auto_scan, self.auto_clean):
            settings.GetSizer().Add(control, 0, wx.ALL, dip(8))
        self.sections.SetSelection(0)
        self.render()

    def reset(self, token):
        if self.token != token:
            self.token = token
            self.needs_state = True
            self.busy = False
            self.data = {}
            self.last_warning = ""
            self.phase = "initial"
            self.cleaned_bytes = 0
            self.cleaned_count = 0
            self.cleaned_apps = 0
            self.sections.SetSelection(0)
            self.render()

    def show_section(self, index):
        if not self.busy:
            self.sections.SetSelection(index)
            self.update_controls()

    def primary_action(self):
        if not self.busy:
            self.run("safe" if self.phase == "summary" and not self.cache_unavailable() else "scan")

    def cache_unavailable(self):
        return bool(self.data.get("cacheStatus")) and not any(
            row["safe"] and row["canClean"] for row in self.data.get("items", [])
        )

    @staticmethod
    def cleaned_items(files, apps):
        if apps <= 0:
            return f"{files} 个文件"
        caches = f"{apps} 个应用的缓存"
        return f"{files} 个文件 · {caches}" if files > 0 else caches

    def render_overview(self):
        phase = self.phase
        safe = [row for row in self.data.get("items", []) if row["safe"] and row["canClean"]]
        caption, value, label = "头显可用空间", "—", "开始扫描"
        overview = ""
        if phase == "initial" and self.data.get("total", 0) > 0:
            value = space_size(self.data["free"])
        elif phase in ("scan", "clean"):
            caption, value = ("正在扫描" if phase == "scan" else "正在清理"), ""
            label = "请稍候"
        elif phase == "summary":
            caption = "可清理空间估算"
            if self.cache_unavailable():
                value, label = "不可用", "重新扫描"
                overview = self.data["cacheStatus"]
            else:
                value = space_size(sum(max(0, row["size"]) for row in safe))
                label = "开始清理"
                overview = f"共 {len(safe)} 项 · 缓存清理后部分内容可能需要重新下载" if safe else "暂无安全项"
        elif phase == "success":
            caption = "本次清理"
            value = space_size(self.cleaned_bytes)
            overview = "本次清理 " + self.cleaned_items(self.cleaned_count, self.cleaned_apps)
            label = "重新扫描"
        elif phase in ("failed-scan", "failed-clean"):
            caption, value, label = ("扫描失败" if phase == "failed-scan" else "清理失败"), "", "重新扫描"
            if phase == "failed-clean" and self.data.get("unverified"):
                caption = "结果未核实"
        self.ring.show_value(caption, value, phase if phase in ("scan", "clean") else "")
        self.summary.SetLabel(overview or " ")
        self.scan.SetLabel(label)
        self.ring.GetParent().Layout()

    def ready(self):
        app = self.frame
        return bool(self.token and self.token == app.token and not self.busy and not app.pending and not app.queue
                    and not app.closing and not app.file_thumb_pending)

    def selected(self, key):
        items = self.data.get(key, [])
        index = self.tables[key].GetFirstSelected()
        return items[index] if 0 <= index < len(items) else None

    def update_controls(self, event=None):
        enabled = bool(self.token and not self.busy)
        item = self.selected("items")
        trashed = self.selected("trash")
        self.scan.Enable(enabled)
        for index, button in enumerate(self.navigation):
            button.Enable(not self.busy)
            active = self.sections.GetSelection() == index
            button.SetBackgroundColour("#CFE2FF" if active else "#EDF1F8")
        self.actions["clean"].Enable(enabled and bool(item and item["canClean"]))
        self.actions["restore"].Enable(enabled and trashed is not None)
        self.actions["purge"].Enable(enabled and trashed is not None)
        self.protect.Enable(enabled)
        self.unprotect.Enable(enabled and self.protected.GetSelection() != wx.NOT_FOUND)
        self.auto_scan.Enable(enabled and bool(self.data))
        self.auto_clean.Enable(enabled and bool(self.data.get("autoScan")))
        for key, selected in (("items", item), ("trash", trashed)):
            self.details[key].ChangeValue(f"{selected['path']}\n{selected['reason']}" if selected else "")

    def render(self):
        self.render_overview()
        cumulative_bytes = space_size(self.data.get("totalCleanedBytes", 0))
        cumulative_items = self.cleaned_items(self.data.get("totalCleanedCount", 0),
                                              self.data.get("totalCleanedApps", 0))
        self.cumulative.SetLabel(f"累计清理 {cumulative_bytes} · {cumulative_items}")
        self.auto_scan.SetValue(bool(self.data.get("autoScan")))
        self.auto_clean.SetValue(bool(self.data.get("autoClean")))
        self.protected.Set(self.data.get("protected", []))
        self.history.Set(self.data.get("history", []))
        for key, table in self.tables.items():
            table.Freeze()
            try:
                table.DeleteAllItems()
                for i, item in enumerate(self.data.get(key, [])):
                    allowed = ("已备份" if key == "trash" else "不可清理" if not item["canClean"]
                               else "安全" if item["safe"] else "需复核")
                    table.InsertItem(i, item["name"])
                    size = space_size(max(0, item["size"]))
                    if item["kind"] == "应用缓存":
                        size = "约 " + size
                    for column, text in enumerate((item["kind"], size,
                                                   allowed, item["path"], item["reason"]), start=1):
                        table.SetItem(i, column, text)
            finally:
                table.Thaw()
        self.update_controls()

    def run(self, action, argument=""):
        app = self.frame
        if not self.ready():
            app.toast("请先连接头显，并等待当前操作结束。", True)
            return False
        token = self.token
        if action == "state":
            self.needs_state = False
        transition = "clean" if action in ("clean", "safe") else action
        rings = transition in ("scan", "clean")
        started = monotonic()
        if rings:
            self.phase = transition
            self.sections.SetSelection(0)
            self.render_overview()
        self.busy = True
        self.update_controls()

        def complete(result, error):
            if app.closing or token != self.token or token != app.token:
                return
            self.busy = False
            if transition == "clean" and not error:
                count = result.get("cleanedCount") if isinstance(result, dict) else None
                size = result.get("cleanedBytes") if isinstance(result, dict) else None
                apps = result.get("cleanedApps", 0) if isinstance(result, dict) else None
                if (type(count) is not int or type(size) is not int or type(apps) is not int
                        or count < 0 or size < 0 or apps < 0 or (count == 0 and apps == 0 and size != 0)):
                    error = "无法核对本次清理结果，请重新扫描。"
            if error:
                if rings:
                    self.phase = "failed-" + transition
                if action in ("clean", "safe", "restore", "purge"):
                    self.needs_state = True
                self.render()
                if action != "auto" or (app.book.GetSelection() == SPACE_PAGE
                                        and app.space_tabs.GetSelection() == CLEANUP_TAB):
                    app.toast(error, True)
                return
            self.needs_state = False
            self.data = result
            if result.get("cleanedApps", 0) > 0:
                app.apps_token = ""
            if transition == "scan":
                self.phase = "summary"
            elif transition == "clean":
                self.phase = "failed-clean" if result.get("unverified") else "success"
                self.cleaned_bytes = result.get("cleanedBytes", 0)
                self.cleaned_count = result.get("cleanedCount", 0)
                self.cleaned_apps = result.get("cleanedApps", 0)
            self.render()
            warning = result.get("warning", "")
            fresh_warning = warning if warning != self.last_warning else ""
            message = result.get("message", "") if action != "state" else ""
            self.last_warning = warning
            feedback = "\n".join(text for text in (message, fresh_warning) if text)
            if feedback:
                app.toast(feedback, bool(fresh_warning))
            if message and action in ("auto", "clean", "safe", "restore", "purge"):
                app.record(message)

        def done(result, error):
            remaining = 1000 - int((monotonic() - started) * 1000) if transition == "clean" else 0
            if remaining > 0 and not app.closing:
                def after_animation():
                    complete(result, error)
                    if not app.closing:
                        app.start(quiet=True)
                wx.CallLater(remaining, after_animation)
            else:
                complete(result, error)

        app.submit(lambda: desk.clean(token, action, argument), done)
        return True

    def confirm(self, action, argument, title, message, label):
        app = self.frame
        if not self.ready():
            app.toast("请先连接头显，并等待当前操作结束。", True)
            self.render()
            return
        app.poll.Stop()
        with wx.MessageDialog(app, message, title, wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING) as dialog:
            dialog.SetYesNoLabels(label, "取消")
            if dialog.ShowModal() == wx.ID_YES and self.run(action, argument):
                return
        self.render()
        app.advance()

    def selected_action(self, action):
        item = self.selected("items" if action == "clean" else "trash")
        if not item:
            return
        if action == "clean" and item["canClean"]:
            if item["kind"] == "应用缓存":
                policy = "将清理该应用的缓存。应用可能需要重新下载缓存内容。"
            elif item["safe"]:
                policy = "该过期临时组件有本机记录且已通过校验，将直接移除。"
            else:
                policy = "先备份到电脑回收站，再从头显移除。"
            message = f"{item['path']}\n\n{item['reason']}\n\n{policy}"
            self.confirm(action, item["id"], "清理所选项目", message, "清理" if item["safe"] else "备份并清理")
        elif action == "purge":
            message = f"{item['path']}\n\n将永久删除电脑回收站中的备份，删除后无法恢复。"
            self.confirm(action, item["id"], "永久删除备份", message, "永久删除")
        elif action == "restore":
            self.run(action, item["id"])

    def set_auto(self, action, enabled):
        if enabled and (action == "autoClean" or (action == "autoScan" and self.data.get("autoClean"))):
            message = "连接并自动扫描后，移除本机有记录且校验相符的过期临时组件。应用缓存需手动清理。"
            self.confirm(action, "1", "开启自动清理", message, "开启自动清理")
        elif not self.run(action, "1" if enabled else "0"):
            self.render()

    def add_protected(self, event):
        app = self.frame
        if not self.ready():
            app.toast("请先连接头显，并等待当前操作结束。", True)
            return
        app.poll.Stop()
        with wx.TextEntryDialog(app, "输入相对 /sdcard 的目录，例如 DCIM/相机", "添加保护目录") as dialog:
            dialog.FindWindow(wx.ID_OK).SetLabel("添加")
            dialog.FindWindow(wx.ID_CANCEL).SetLabel("取消")
            if dialog.ShowModal() == wx.ID_OK:
                path = dialog.GetValue().strip()
                if not path or any(part in ("", ".", "..") for part in path.split("/")) or "\\" in path:
                    app.toast("请输入共享存储中的有效相对目录。", True)
                elif self.run("protect", path):
                    return
        app.advance()

    def remove_protected(self):
        if self.protected.GetSelection() != wx.NOT_FOUND:
            path = self.protected.GetStringSelection()
            self.confirm("unprotect", path, "移除目录保护", f"{path}\n\n此目录将恢复一般的清理规则。", "移除保护")


class AppList:
    def __init__(self, frame, page, *, deep):
        self.frame = frame
        self.deep = deep
        self.descending = True
        dip = frame.FromDIP
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.search = wx.SearchCtrl(page)
        self.search.SetDescriptiveText("搜索应用名或包名")
        self.search.Bind(wx.EVT_TEXT, lambda _: frame.render_apps(self))
        self.reload = wx.Button(page, label="刷新复测" if deep else "刷新列表")
        self.reload.Bind(wx.EVT_BUTTON, lambda _: frame.load_apps())
        self.sort = wx.Button(page)
        self.sort.Bind(wx.EVT_BUTTON, self.toggle_sort)
        self.update_sort()
        actions.Add(self.search, 1, wx.EXPAND | wx.RIGHT, dip(12))
        actions.Add(self.sort, 0, wx.RIGHT, dip(8))
        actions.Add(self.reload)
        self.header_gap = actions.AddSpacer(0)
        body = page.GetSizer()
        body.Add(actions, 0, wx.EXPAND | wx.BOTTOM, dip(12))
        if deep:
            instructions = wx.StaticText(page, label=(
                "在头显里只点「清除缓存」，不要点「清除数据」。缓存可能包含离线内容。\n"
                "复测差额仅供参考，不计入清理量。"))
            instructions.SetForegroundColour("#526275")
            body.Add(instructions, 0, wx.EXPAND | wx.BOTTOM, dip(8))
        self.view = wx.ScrolledWindow(page, style=wx.VSCROLL | wx.BORDER_NONE)
        self.view.SetScrollRate(0, dip(12))
        self.view.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.view.Bind(wx.EVT_SIZE, self.align)
        body.Add(self.view, 1, wx.EXPAND)

    def align(self, event=None):
        if event:
            event.Skip()
        width = max(0, self.view.GetSize().width - self.view.GetClientSize().width)
        if self.header_gap.GetMinSize().width != width:
            self.header_gap.SetMinSize((width, 0))
            self.view.GetParent().Layout()

    def update_sort(self):
        kind = "缓存" if self.deep else "容量"
        self.sort.SetLabel(f"{kind} {'↓' if self.descending else '↑'}")
        direction = "从大到小" if self.descending else "从小到大"
        self.sort.SetName(f"{kind}{direction}")
        self.sort.SetToolTip(f"{kind}{direction}，点击切换顺序")

    def toggle_sort(self, event):
        self.descending = not self.descending
        self.update_sort()
        self.frame.render_apps(self)


class Assistant(wx.Frame):
    def __init__(self):
        version = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
        super().__init__(None, title=f"VR LinkDesk  {version}")
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.thumb_worker = ThreadPoolExecutor(max_workers=1)
        self.update_worker = ThreadPoolExecutor(max_workers=1)
        self.current_version = version
        self.available_update = None
        self.checking_update = False
        self.updating = False
        self.pending = None
        self.closing = False
        self.last_error = ""
        self.mode = "connect"
        self.token = ""
        self.queue = []
        self.waiting = {}
        self.resume = {}
        self.active = None
        self.apps_token = ""
        self.cache_measurements = {}
        self.file_token = ""
        self.file_path = ""
        self.file_items = []
        self.file_ready = False
        self.file_refresh_needed = True
        self.file_preview = None
        self.file_drag = None
        self.file_picker_open = False
        self.file_thumb_epoch = 0
        self.file_thumb_pending = False
        self.file_thumb_rows = deque()
        self.cleanup_auto_token = ""
        self.interval = 4000
        panel = self.panel = wx.Panel(self)
        panel.SetBackgroundColour("#FFFFFF")
        panel.SetForegroundColour("#182335")
        dip = self.FromDIP
        layout = wx.BoxSizer(wx.HORIZONTAL)
        side = wx.Panel(panel, size=dip((190, -1)))
        side.SetBackgroundColour("#EDF1F8")
        nav = wx.BoxSizer(wx.VERTICAL)
        side.SetSizer(nav)
        brand = wx.StaticText(side, label="◉  VR LinkDesk")
        brand.SetFont(brand.GetFont().Larger().Larger().Bold())
        nav.Add(brand, 0, wx.ALL, dip(22))
        self.tabs = []
        self.names = ("我的设备", "应用管理", "文件管理", "空间管理", "任务记录", "设置")
        for i, name in enumerate(self.names):
            if name == "设置":
                nav.AddStretchSpacer()
            tab = wx.Button(side, label=("◉", "⬇", "▤", "◇", "◷", "⚙")[i] + "    " + name,
                            size=dip((-1, 43)), style=wx.BORDER_NONE | wx.BU_LEFT)
            tab.SetName(name)
            tab.Bind(wx.EVT_BUTTON, lambda _, n=i: self.select(n))
            nav.Add(tab, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, dip(10))
            self.tabs.append(tab)
        layout.Add(side, 0, wx.EXPAND)
        main = wx.BoxSizer(wx.VERTICAL)
        layout.Add(main, 1, wx.EXPAND | wx.ALL, dip(22))
        self.heading = wx.StaticText(panel)
        self.heading.SetFont(brand.GetFont().Larger())
        page_title = wx.BoxSizer(wx.HORIZONTAL)
        page_title.Add(self.heading, 1, wx.ALIGN_CENTER_VERTICAL)
        self.section_switches = {}
        section_labels = {APPS_PAGE: ("安装", "卸载"), SPACE_PAGE: ("清理", "深度清理")}
        for page_index, labels in section_labels.items():
            switches = self.section_switches[page_index] = []
            for index, label in enumerate(labels):
                button = wx.ToggleButton(panel, label=label)
                button.Bind(wx.EVT_TOGGLEBUTTON, lambda _, page=page_index, tab=index: self.select_section(page, tab))
                page_title.Add(button, 0, wx.LEFT, dip(8))
                button.Hide()
                switches.append(button)
        main.Add(page_title, 0, wx.EXPAND | wx.BOTTOM, dip(14))
        main.Add(wx.StaticLine(panel), 0, wx.EXPAND)
        header = wx.BoxSizer(wx.HORIZONTAL)
        self.preview = wx.Panel(panel, size=dip((144, 96)))
        self.placeholder = wx.StaticText(self.preview, label="VR")
        self.placeholder.SetFont(brand.GetFont())
        self.placeholder.Centre()
        self.photo = wx.StaticBitmap(self.preview, bitmap=wx.Bitmap(1, 1))
        self.photo.Hide()
        self.image_name = ""
        header.Add(self.preview, 0, wx.RIGHT, dip(16))
        identity = wx.BoxSizer(wx.VERTICAL)
        self.model = wx.Button(panel, label="正在识别头显…", style=wx.BORDER_NONE | wx.BU_LEFT)
        self.model.SetFont(brand.GetFont())
        self.model.Bind(wx.EVT_BUTTON, lambda _: self.select(0))
        self.link = wx.StaticText(panel)
        identity.Add(self.model, 0, wx.EXPAND)
        identity.Add(self.link, 0, wx.EXPAND | wx.TOP, dip(8))
        header.Add(identity, 1, wx.ALIGN_CENTER_VERTICAL)
        storage = wx.BoxSizer(wx.VERTICAL)
        self.storage = wx.StaticText(panel, label="存储空间\n—")
        self.meter = wx.Gauge(panel, size=dip((195, 10)))
        storage.Add(self.storage)
        storage.Add(self.meter, 0, wx.TOP, dip(8))
        header.Add(storage, 0, wx.ALIGN_CENTER_VERTICAL)
        main.Add(header, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, dip(9))
        main.Add(wx.StaticLine(panel), 0, wx.EXPAND | wx.BOTTOM, dip(16))
        self.book = wx.Simplebook(panel)
        main.Add(self.book, 1, wx.EXPAND)
        pages = []
        for name in self.names:
            page = wx.Panel(self.book)
            page.SetSizer(wx.BoxSizer(wx.VERTICAL))
            pages.append(page)
            self.book.AddPage(page, name)
        panel, apps, files, space, records, settings = pages
        self.app_tabs, install, uninstall = self.section_pages(apps, section_labels[APPS_PAGE], INSTALL_TAB)
        self.space_tabs, cleanup, deep = self.section_pages(space, section_labels[SPACE_PAGE], CLEANUP_TAB)
        body = panel.GetSizer()
        header = wx.BoxSizer(wx.HORIZONTAL)
        self.title = wx.StaticText(panel, label="正在读取头显…")
        self.title.SetFont(self.title.GetFont().Larger().Bold())
        header.Add(self.title, 1, wx.ALIGN_CENTER_VERTICAL)
        self.refresh = wx.Button(panel, label="刷新")
        header.Add(self.refresh)
        body.Add(header, 0, wx.EXPAND | wx.BOTTOM, dip(18))
        transport = wx.BoxSizer(wx.HORIZONTAL)
        self.usb_mode = wx.Button(panel, label="USB 有线")
        self.wifi_mode = wx.Button(panel, label="Wi-Fi 无线")
        icons = connection_icons(dip(18))
        self.usb_mode.SetBitmap(icons["usb"])
        self.wifi_mode.SetBitmap(icons["wifi"])
        self.usb_mode.Bind(wx.EVT_BUTTON, lambda _: self.start("prefer-usb"))
        self.wifi_mode.Bind(wx.EVT_BUTTON, lambda _: self.start("prefer-wifi"))
        transport.Add(self.usb_mode, 0, wx.RIGHT, dip(8))
        transport.Add(self.wifi_mode)
        body.Add(transport, 0, wx.BOTTOM, dip(15))
        self.values = []
        self.device_rows = []
        self.copy = wx.Button(panel, label="复制地址")
        for label, icon in (("头显型号", "model"), ("无线地址", "wifi"), ("地址来源", "source"), ("USB 连接", "usb")):
            row = wx.BoxSizer(wx.HORIZONTAL)
            row.Add(wx.StaticBitmap(panel, bitmap=icons[icon]), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, dip(8))
            row.Add(wx.StaticText(panel, label=label, size=dip((86, -1))), 0, wx.ALIGN_CENTER_VERTICAL)
            value = wx.StaticText(panel, label="—", size=dip((245, 24)),
                                  style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
            self.values.append(value)
            row.Add(value, 1, wx.ALIGN_CENTER_VERTICAL)
            if icon == "wifi":
                row.Add(self.copy, 0, wx.ALIGN_CENTER_VERTICAL)
            body.Add(row, 0, wx.EXPAND | wx.BOTTOM, dip(10))
            self.device_rows.append(row)
            if icon != "model":
                body.Hide(row)
        self.device_body = body
        self.hint = wx.StaticText(panel, label="正在核对设备身份…")
        body.Add(self.hint, 0, wx.TOP | wx.BOTTOM | wx.EXPAND, dip(18))
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.primary = wx.Button(panel, label="无线连接", size=dip((-1, 38)))
        self.off = wx.Button(panel, label="关闭无线调试", size=dip((-1, 38)))
        actions.Add(self.primary, 1)
        actions.AddSpacer(dip(10))
        actions.Add(self.off, 1)
        body.Add(actions, 0, wx.EXPAND)
        self.wifi_notice = wx.StaticText(panel, label="断开只影响本机，关闭会停止头显的无线调试。\n连接未加密，请仅在可信网络使用。")
        body.Add(self.wifi_notice, 0, wx.TOP, dip(14))
        for control in (self.primary, self.off, self.wifi_notice):
            control.Hide()
        self.original = wx.CheckBox(install, label="原包安装（仅下一批）")
        self.original.SetToolTip("仅安装可信文件。保留 APK 和签名，自动匹配数据包，不做平台转换，可能无法运行。")
        options = wx.BoxSizer(wx.HORIZONTAL)
        options.Add(self.original, 0, wx.ALIGN_CENTER_VERTICAL)
        options.AddStretchSpacer()
        instructions = wx.Button(install, label="安装说明")
        instructions.Bind(wx.EVT_BUTTON, self.show_install_guide)
        options.Add(instructions)
        install.GetSizer().Add(options, 0, wx.EXPAND | wx.BOTTOM, dip(10))
        self.drop = wx.Panel(install)
        self.drop.SetBackgroundColour("#EDF6FF")
        self.drop.SetDropTarget(Drop(self))
        self.drop.Bind(wx.EVT_PAINT, self.paint_drop)
        install.SetDropTarget(Drop(self))
        install.GetSizer().Add(self.drop, 1, wx.EXPAND)
        self.drop_title = wx.StaticText(self.drop, label="将应用拖到这里")
        self.drop_title.SetFont(brand.GetFont())
        self.art = wx.StaticBitmap(self.drop, bitmap=wx.ArtProvider.GetBitmap(
            wx.ART_FOLDER_OPEN, wx.ART_OTHER, dip((68, 68))))
        self.help = wx.StaticText(self.drop, label="支持 APK、ZIP 或解压后的整个文件夹")
        self.help.SetForegroundColour("#495D73")
        self.choose = wx.Button(self.drop, label="选择文件", size=dip((145, 38)))
        self.choose.SetBackgroundColour("#095EE8")
        self.choose.SetForegroundColour(wx.WHITE)
        self.choose.Bind(wx.EVT_BUTTON, self.pick)
        self.folder = wx.Button(self.drop, label="选择文件夹", style=wx.BORDER_NONE)
        self.folder.Bind(wx.EVT_BUTTON, self.pick_folder)
        self.note = wx.StaticText(self.drop, label="手动转换后，同目录的 .output.apk 会自动匹配数据包并安装")
        self.original.Bind(wx.EVT_CHECKBOX, self.update_mode)
        self.note.SetForegroundColour("#495D73")
        self.count = wx.StaticText(install)
        self.count.SetFont(brand.GetFont())
        install.GetSizer().Add(self.count, 0, wx.TOP | wx.BOTTOM, dip(16))
        self.rows = wx.ScrolledWindow(install, style=wx.VSCROLL)
        self.rows.SetScrollRate(0, dip(12))
        self.rows.SetSizer(wx.BoxSizer(wx.VERTICAL))
        install.GetSizer().Add(self.rows, 1, wx.EXPAND)
        self.compact = None
        self.update_drop()
        self.app_items = []
        self.uninstall_list = AppList(self, uninstall, deep=False)
        self.deep_list = AppList(self, deep, deep=True)
        self.build_files_page(files)
        self.cleanup = CleanupPage(self, cleanup)
        self.history = wx.ListBox(records, style=wx.LB_HSCROLL)
        records.GetSizer().Add(self.history, 1, wx.EXPAND)
        clear = wx.Button(records, label="清空本次记录")
        clear.Bind(wx.EVT_BUTTON, lambda _: self.history.Clear())
        records.GetSizer().Add(clear, 0, wx.TOP, dip(12))
        settings_page = settings
        settings = wx.ScrolledWindow(settings_page, style=wx.VSCROLL | wx.BORDER_NONE)
        settings.SetScrollRate(0, dip(12))
        settings.SetSizer(wx.BoxSizer(wx.VERTICAL))
        settings_page.GetSizer().Add(settings, 1, wx.EXPAND)
        rate = wx.RadioBox(settings, label="自动刷新设备状态", choices=["4 秒", "10 秒", "30 秒"])
        rate.Bind(wx.EVT_RADIOBOX, lambda e: self.set_interval(e.GetSelection()))
        settings.GetSizer().Add(rate, 0, wx.EXPAND)
        settings.GetSizer().Add(wx.StaticText(settings, label="设置和任务记录仅在本次运行中保留"),
                                0, wx.TOP, dip(12))
        about = wx.StaticBoxSizer(wx.VERTICAL, settings, "关于 VR LinkDesk")
        box = about.GetStaticBox()
        version_row = wx.BoxSizer(wx.HORIZONTAL)
        version_row.Add(wx.StaticText(box, label=f"版本 {version}"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.update_badge = wx.StaticText(box, label=" 有新版本 ")
        self.update_badge.SetForegroundColour("#14733C")
        self.update_badge.SetBackgroundColour("#DEF7E7")
        self.update_badge.Hide()
        version_row.Add(self.update_badge, 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, dip(8))
        def button_frame(path, angle=0):
            return icon_bitmap(dip(30), path, "#E0EFFF", angle, "#096BD9")

        self.check_frames = [button_frame(CHECK_PATH, i * 15) for i in range(24)]
        self.install_frames = [button_frame(rolling_arrow(i * 18 / 28)) for i in range(28)]
        self.spin_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.spin_update, self.spin_timer)
        self.check_update_button = wx.BitmapButton(box, bitmap=self.check_frames[0],
                                                  size=dip((32, 32)), style=wx.BORDER_NONE)
        self.check_update_button.SetName("检测更新")
        self.check_update_button.SetToolTip("检测更新")
        self.check_update_button.Bind(wx.EVT_BUTTON, lambda event: self.install_update(event)
                                      if self.available_update else self.check_updates(manual=True))
        version_row.Add(self.check_update_button, 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, dip(8))
        about.Add(version_row, 0, wx.EXPAND | wx.ALL, dip(8))
        settings.GetSizer().Add(about, 0, wx.EXPAND | wx.TOP, dip(22))
        guide = wx.StaticBoxSizer(wx.VERTICAL, settings, "关于 overport")
        box = guide.GetStaticBox()
        def guide_line(parent, sizer, text):
            line = wx.StaticText(parent, label=text)
            dc = wx.ClientDC(line)
            dc.SetFont(line.GetFont())
            line.SetLabelText(wordwrap(text, dip(530), dc))
            sizer.Add(line, 0, wx.LEFT | wx.RIGHT | wx.TOP, dip(8))

        guide_line(box, guide, "安装普通 APK 无需 overport。若 Quest 应用需要外部转换，请先在电脑上安装 overport，并手动完成转换。VR LinkDesk 不会代你操作 overport。")
        guide_line(box, guide, "overport 由 ovrport 团队独立开发。")
        links = wx.BoxSizer(wx.HORIZONTAL)
        for label, url in (("VR LinkDesk 官方主页", updater.HOME_PAGE),
                           ("overport 官方下载", "https://github.com/ovrport/app/releases/latest"),
                           ("查看 overport 项目与许可", "https://github.com/ovrport/app")):
            links.Add(wx.adv.HyperlinkCtrl(box, wx.ID_ANY, label, url), 0, wx.ALL, dip(8))
        guide.Add(links, 0, wx.EXPAND)
        settings.GetSizer().Add(guide, 0, wx.EXPAND | wx.TOP, dip(12))
        settings.FitInside()
        panel = self.panel
        panel.SetSizer(layout)
        self.SetClientSize(dip((990, 655)))
        self.SetMinSize(self.GetSize())
        self.select(APPS_PAGE)
        self.Centre()
        self.notice = wx.Panel(panel)
        self.notice.Hide()
        self.notice_text = wx.StaticText(self.notice)
        self.notice_styles = {
            "success": ("#E5F6EB", "#155F32", icon_bitmap(dip(18), "M6 12L10 16L18 8", "#20AE55")),
            "error": ("#FDE9E9", "#922424", icon_bitmap(dip(18), "M8 8L16 16M16 8L8 16", "#E63636")),
            "info": ("#E8F2FF", "#1B538F", icon_bitmap(dip(18), "M12 7V7.2M12 11V17", "#287BE1")),
        }
        self.notice_icon = wx.StaticBitmap(self.notice, bitmap=self.notice_styles["success"][2])
        box = wx.BoxSizer(wx.HORIZONTAL)
        box.Add(self.notice_icon, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, dip(12))
        box.Add(self.notice_text, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, dip(10))
        self.notice.SetSizer(box)
        self.expiry = wx.Timer(self)
        self.poll = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _: self.notice.Hide(), self.expiry)
        self.Bind(wx.EVT_TIMER, lambda _: self.start(quiet=True), self.poll)
        self.Bind(wx.EVT_CLOSE, self.close)
        self.refresh.Bind(wx.EVT_BUTTON, lambda _: self.start())
        self.primary.Bind(wx.EVT_BUTTON, lambda _: self.start(self.mode))
        self.off.Bind(wx.EVT_BUTTON, self.confirm)
        self.copy.Bind(wx.EVT_BUTTON, self.copy_address)
        self.start()
        self.check_updates()

    def show_install_guide(self, event):
        with wx.Dialog(self, title="安装说明", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
            dip = dialog.FromDIP
            layout = wx.BoxSizer(wx.VERTICAL)
            body = wx.ScrolledWindow(dialog, style=wx.VSCROLL | wx.BORDER_NONE)
            body.SetScrollRate(0, dip(12))
            content = wx.BoxSizer(wx.VERTICAL)
            body.SetSizer(content)
            for title, steps in (
                ("安装 APK、ZIP 或文件夹", (
                    "连接头显，确认目标设备。将可信的 APK、ZIP 或文件夹拖入安装区，也可以点击「选择文件」或「选择文件夹」。拖入后即开始安装。",
                    "每个文件夹只放一个应用，保留 APK 和配套的 OBB 数据包。安装进度见队列，完成后可在「任务记录」查看结果。",
                )),
                ("Quest 转 PICO（需要手动转换时）", (
                    "在电脑上安装 overport，连接 PICO 并关闭「原包安装」。ZIP 请先解压。",
                    "把原 APK 或应用文件夹拖入 VR LinkDesk。若提示手动转换，软件会尝试打开 overport。没有弹出窗口时，请自行打开。",
                    "把同一个原 APK 再拖入 overport，点击转换。即使上一步拖入的是文件夹，这一步也只拖 APK。VR LinkDesk 不会代你执行转换。",
                    "将结果导出到原 APK 所在文件夹，不要覆盖原文件。\n例如，保留「游戏.apk」，将结果保存为「游戏.output.apk」。",
                    "保持头显连接和 VR LinkDesk 运行。校验通过后会自动匹配数据包并继续安装。若等待超过 30 分钟，请在导出后重新拖入原文件夹。",
                )),
            ):
                heading = wx.StaticText(body, label=title)
                heading.SetFont(heading.GetFont().Larger().Bold())
                content.Add(heading, 0, wx.BOTTOM, dip(10))
                for number, text in enumerate(steps, 1):
                    line = wx.StaticText(body)
                    dc = wx.ClientDC(line)
                    dc.SetFont(line.GetFont())
                    line.SetLabelText(wordwrap(f"{number}. {text}", dip(515), dc))
                    content.Add(line, 0, wx.BOTTOM, dip(12))
            layout.Add(body, 1, wx.EXPAND | wx.ALL, dip(18))
            footer = wx.BoxSizer(wx.HORIZONTAL)
            footer.Add(wx.adv.HyperlinkCtrl(dialog, wx.ID_ANY, "overport 官方下载",
                                            "https://github.com/ovrport/app/releases/latest"),
                       0, wx.ALIGN_CENTER_VERTICAL)
            footer.AddStretchSpacer()
            footer.Add(wx.Button(dialog, wx.ID_CANCEL, "关闭"))
            layout.Add(footer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, dip(18))
            dialog.SetSizer(layout)
            dialog.SetMinClientSize(dip((580, 320)))
            dialog.SetClientSize(dip((590, 500)))
            body.FitInside()
            dialog.CentreOnParent()
            dialog.ShowModal()

    @staticmethod
    def section_pages(parent, labels, default):
        book = wx.Simplebook(parent)
        parent.GetSizer().Add(book, 1, wx.EXPAND)
        panels = []
        for label in labels:
            panel = wx.Panel(book)
            panel.SetSizer(wx.BoxSizer(wx.VERTICAL))
            book.AddPage(panel, label)
            panels.append(panel)
        book.SetSelection(default)
        return book, *panels

    def select(self, index):
        previous = self.book.GetSelection()
        if previous == SPACE_PAGE and index != SPACE_PAGE and self.cleanup.phase in ("scan", "clean"):
            return
        self.heading.SetLabel(self.names[index])
        self.book.SetSelection(index)
        for i, tab in enumerate(self.tabs):
            tab.SetBackgroundColour("#CFE2FF" if i == index else "#EDF1F8")
            tab.SetForegroundColour("#0652BB" if i == index else "#172135")
        for page in self.section_switches:
            self.update_section_switches(page)
        self.panel.Layout()
        if previous == FILES_PAGE and index != FILES_PAGE:
            self.invalidate_file_thumbs()
        if index == FILES_PAGE and self.file_refresh_needed and self.token and not self.pending:
            self.load_files(self.file_path)
        elif index == FILES_PAGE and previous != FILES_PAGE and self.file_list is self.file_grid:
            self.render_files(self.selected_file())
        elif index in self.section_switches:
            self.refresh_section()

    def update_section_switches(self, page):
        sections = self.app_tabs if page == APPS_PAGE else self.space_tabs
        for index, button in enumerate(self.section_switches[page]):
            button.Show(self.book.GetSelection() == page)
            button.SetValue(index == sections.GetSelection())

    def select_section(self, page, index):
        if self.book.GetSelection() != page:
            return
        sections = self.app_tabs if page == APPS_PAGE else self.space_tabs
        if page != SPACE_PAGE or self.cleanup.phase not in ("scan", "clean"):
            sections.SetSelection(index)
        self.update_section_switches(page)
        self.refresh_section()

    def active_app_list(self):
        page = self.book.GetSelection()
        if page == APPS_PAGE and self.app_tabs.GetSelection() == UNINSTALL_TAB:
            return self.uninstall_list
        if page == SPACE_PAGE and self.space_tabs.GetSelection() == DEEP_TAB:
            return self.deep_list
        return None

    def refresh_section(self):
        if self.book.GetSelection() == SPACE_PAGE and self.space_tabs.GetSelection() == CLEANUP_TAB:
            self.advance_cleanup()
        else:
            listing = self.active_app_list()
            if listing is not None:
                self.render_apps(listing)
                if self.token and self.apps_token != self.token and not self.pending and not self.cleanup.busy:
                    self.load_apps()

    def set_interval(self, index):
        self.interval = (4000, 10000, 30000)[index]
        if self.poll.IsRunning():
            self.poll.StartOnce(self.interval)

    def paint_drop(self, event):
        dc = wx.PaintDC(self.drop)
        dc.SetBackground(wx.Brush("#EDF6FF"))
        dc.Clear()
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        dc.SetPen(wx.Pen("#5686E2", 1, wx.PENSTYLE_SHORT_DASH))
        w, h = self.drop.ClientSize
        dc.DrawRoundedRectangle(1, 1, max(1, w-2), max(1, h-2), self.FromDIP(12))

    def update_mode(self, event=None):
        self.note.SetLabel("仅安装可信原包，保留签名和数据包，不转换，可能无法运行"
                           if self.original.GetValue() else "手动转换后，同目录的 .output.apk 会自动匹配数据包并安装")
        self.drop.Layout()

    def update_drop(self):
        compact = bool(self.queue)
        self.count.SetLabel(f"安装队列   {len(self.queue)}")
        if self.compact == compact:
            return
        self.compact = compact
        parent = self.drop.GetParent()
        parent.GetSizer().GetItem(self.drop).SetProportion(0 if compact else 1)
        self.rows.Show(compact)
        self.count.Show(compact)
        if self.drop.GetSizer():
            self.drop.GetSizer().Clear(False)
        box = wx.BoxSizer(wx.HORIZONTAL if compact else wx.VERTICAL)
        self.drop.SetSizer(box)
        self.drop_title.SetLabel("拖入更多应用" if compact else "将应用拖到这里")
        for item in (self.art, self.help, self.note):
            item.Show(not compact)
        if compact:
            box.Add(self.drop_title, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, self.FromDIP(18))
            box.AddStretchSpacer()
            for item in (self.folder, self.choose):
                box.Add(item, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, self.FromDIP(10))
        else:
            box.AddStretchSpacer()
            for item in (self.art, self.drop_title, self.help, self.choose, self.folder, self.note):
                box.Add(item, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.ALL, self.FromDIP(6))
            box.AddStretchSpacer()
        self.drop.InvalidateBestSize()
        parent.Layout()
        self.drop.Layout()

    def pick(self, event):
        with wx.FileDialog(self, "选择应用", wildcard="应用文件 (*.apk, *.zip)|*.apk;*.zip",
                           style=wx.FD_OPEN | wx.FD_MULTIPLE | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self.enqueue(dlg.GetPaths())

    def pick_folder(self, event):
        with wx.DirDialog(self, "选择应用文件夹", style=wx.DD_DIR_MUST_EXIST) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self.enqueue([dlg.GetPath()])

    def record(self, message):
        self.history.Insert(strftime("%H:%M:%S    ") + message, 0)

    def enqueue(self, paths):
        if self.updating:
            self.toast("正在准备更新，请稍候。", info=True)
            return False
        if not self.token or self.closing:
            self.toast("请先在「我的设备」中连接并授权头显。", True)
            return False
        added = False
        for filename in paths:
            path = Path(filename)
            if not path.is_dir() and path.suffix.lower() not in (".apk", ".zip"):
                self.toast("仅支持 APK、ZIP 和应用文件夹。", True)
                continue
            row = wx.Panel(self.rows)
            layout = wx.BoxSizer(wx.VERTICAL)
            line = wx.BoxSizer(wx.HORIZONTAL)
            name = wx.StaticText(row, style=wx.ST_ELLIPSIZE_MIDDLE, size=self.FromDIP((180, 28)))
            name.SetLabelText(("原包 · " if self.original.GetValue() else "") + path.name)
            name.SetFont(name.GetFont().Larger().Bold())
            kind = "文件夹" if path.is_dir() else path.suffix[1:].upper()
            badge = wx.StaticText(row, label=kind, size=self.FromDIP((62, 42)),
                                  style=wx.ALIGN_CENTER_HORIZONTAL | wx.ALIGN_CENTER_VERTICAL)
            badge.SetBackgroundColour("#EAF3FF")
            badge.SetForegroundColour("#0956BF")
            line.Add(badge, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, self.FromDIP(12))
            line.Add(name, 1, wx.ALIGN_CENTER_VERTICAL)
            state = wx.StaticText(row, label="等待安装", style=wx.ST_ELLIPSIZE_END,
                                  size=self.FromDIP((235, 24)))
            state.SetForegroundColour("#0652BB")
            line.Add(state, 0, wx.ALIGN_CENTER_VERTICAL)
            cancel = wx.Button(row, label="取消")
            line.Add(cancel)
            layout.Add(line, 0, wx.EXPAND)
            bar = wx.Gauge(row, size=self.FromDIP((-1, 11)))
            layout.Add(bar, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, self.FromDIP(12))
            row.SetSizer(layout)
            job = (self.token, path, Event(), row, state, bar, cancel, self.original.GetValue())
            cancel.Bind(wx.EVT_BUTTON, lambda _, j=job: self.cancel(j))
            self.queue.append(job)
            self.rows.GetSizer().Add(row, 0, wx.EXPAND | wx.BOTTOM, self.FromDIP(15))
            added = True
        if added:
            self.original.SetValue(False)
            self.update_mode()
        self.update_drop()
        self.rows.Layout()
        self.rows.FitInside()
        self.advance()
        return added

    def cancel(self, job):
        if job is self.active:
            job[2].set()
            job[4].SetLabel("正在取消…")
            job[6].Disable()
        elif job in self.queue:
            self.complete(job, "已取消")

    def complete(self, job, message):
        self.record(f"{job[1].name}    {message}")
        self.waiting.pop(job[2], None)
        self.resume.pop(job[2], None)
        self.queue.remove(job)
        self.rows.GetSizer().Detach(job[3])
        job[3].Destroy()
        self.rows.Layout()
        self.rows.FitInside()
        self.update_drop()

    def progress(self, job, value, message):
        if not self.closing and self.active is job and not job[2].is_set():
            if value >= 78:
                job[6].Disable()
            job[4].SetLabelText(f"{value}%   {message}")
            job[4].SetToolTip(message)
            job[5].SetValue(max(0, min(100, int(value))))

    def show_converter(self, job):
        for base in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            if not os.environ.get(base):
                continue
            for subdir in ("overport", "Programs/overport"):
                exe = Path(os.environ[base]) / subdir / "overport.exe"
                if exe.is_file():
                    try:
                        self.toast("请在 overport 手动转换，并保存到原 APK 旁。", info=True)
                        os.startfile(str(exe))
                        return
                    except OSError:
                        continue
        self.toast("未在常用目录找到可用的 overport，请手动打开。", True)

    def observe(self, job):
        stop = job[2]
        if self.closing or stop not in self.waiting:
            return
        if monotonic() >= self.resume[stop][1]:
            message = "30 分钟内未收到转换结果，请转换后重新拖入"
            self.complete(job, message)
            self.toast(message, True)
        elif self.waiting[stop].is_file():
            self.waiting.pop(stop)
            job[4].SetLabelText("转换结果已就绪")
        else:
            wx.CallLater(2000, self.observe, job)
            return
        self.advance()

    def advance(self):
        if self.closing or self.pending or self.cleanup.busy:
            return
        job = next((item for item in self.queue if item[2] not in self.waiting), None)
        if job is None:
            if self.active_app_list() is not None and self.token and self.apps_token != self.token:
                self.load_apps()
            elif not self.queue and self.book.GetSelection() == FILES_PAGE and self.token and self.file_refresh_needed:
                self.load_files(self.file_path)
            elif not self.advance_cleanup():
                self.poll.StartOnce(self.interval)
            return
        if job[0] != self.token:
            self.complete(job, "原头显已断开，任务已取消")
            self.toast("原头显已断开，请重新连接后添加应用。", True)
            wx.CallAfter(self.advance)
            return
        self.active = job
        token, path, stop = job[:3]
        self.progress(job, 0, "准备安装")
        stamp = self.resume.get(stop, (None,))[0]
        def run():
            try:
                desk.install(token, str(path), lambda n, msg: wx.CallAfter(self.progress, job, n, msg),
                             stop.is_set, original=job[7], resume=stamp)
            except desk.AwaitOutput as pause:
                return pause
        def done(value, error):
            self.active = None
            if isinstance(value, desk.AwaitOutput):
                if stop.is_set():
                    self.complete(job, "已取消")
                    return
                self.waiting[stop] = Path(value.output)
                self.resume.setdefault(stop, (value.stamp, monotonic()+1800))
                job[4].SetLabelText("请在 overport 手动转换")
                job[4].SetToolTip("请手动转换并保存到原 APK 旁，完成后自动安装")
                wx.CallLater(2000, self.observe, job)
                if not stamp:
                    self.show_converter(job)
                return
            self.apps_token = ""
            message = error or ("原包已安装，未验证运行" if job[7] else "安装完成")
            self.complete(job, message)
            self.toast(message, bool(error))
        self.submit(run, done)

    def advance_cleanup(self):
        if (not self.cleanup.ready() or self.queue or self.file_drag or self.file_picker_open):
            return False
        if self.cleanup_auto_token != self.token:
            self.cleanup_auto_token = self.token
            return self.cleanup.run("auto")
        if (self.book.GetSelection() == SPACE_PAGE and self.space_tabs.GetSelection() == CLEANUP_TAB
                and self.cleanup.needs_state):
            return self.cleanup.run("state")
        return False

    def build_files_page(self, page):
        dip = self.FromDIP
        body = page.GetSizer()
        nav = wx.BoxSizer(wx.HORIZONTAL)
        self.file_root = wx.Button(page, label="根目录", style=wx.BU_EXACTFIT)
        self.file_up = wx.Button(page, label="上一级", style=wx.BU_EXACTFIT)
        self.file_reload = wx.Button(page, label="刷新", style=wx.BU_EXACTFIT)
        mode_list = wx.RadioButton(page, label="列表", style=wx.RB_GROUP)
        mode_grid = wx.RadioButton(page, label="缩略图")
        mode_list.SetValue(True)
        mode_list.Bind(wx.EVT_RADIOBUTTON, lambda _: self.switch_file_mode(False))
        mode_grid.Bind(wx.EVT_RADIOBUTTON, lambda _: self.switch_file_mode(True))
        self.file_root.Bind(wx.EVT_BUTTON, lambda _: self.load_files(""))
        self.file_up.Bind(wx.EVT_BUTTON, lambda _: self.load_files(self.file_path.rpartition("/")[0]))
        self.file_reload.Bind(wx.EVT_BUTTON, lambda _: self.load_files(self.file_path))
        self.file_location = wx.StaticText(page, label="/sdcard", style=wx.ST_ELLIPSIZE_START | wx.ST_NO_AUTORESIZE)
        self.file_location.SetMinSize((dip(80), -1))
        self.file_location.SetToolTip("/sdcard")
        for button in (self.file_root, self.file_up):
            nav.Add(button, 0, wx.RIGHT, dip(8))
        nav.Add(self.file_location, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, dip(8))
        nav.Add(self.file_reload, 0, wx.RIGHT, dip(8))
        nav.Add(mode_list, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, dip(10))
        nav.Add(mode_grid, 0, wx.ALIGN_CENTER_VERTICAL)
        body.Add(nav, 0, wx.EXPAND | wx.BOTTOM, dip(12))

        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.file_upload = wx.Button(page, label="上传文件")
        self.file_mkdir = wx.Button(page, label="新建文件夹")
        self.file_download = wx.Button(page, label="下载")
        self.file_view = wx.Button(page, label="预览")
        self.file_move = wx.Button(page, label="移动")
        self.file_delete = wx.Button(page, label="删除")
        self.file_upload.SetBackgroundColour("#095EE8")
        self.file_upload.SetForegroundColour(wx.WHITE)
        self.file_upload.SetToolTip("也可从电脑拖入多个文件，拖到文件夹上可上传到该文件夹")
        self.file_upload.Bind(wx.EVT_BUTTON, self.pick_upload)
        self.file_mkdir.Bind(wx.EVT_BUTTON, self.make_folder)
        self.file_download.Bind(wx.EVT_BUTTON, self.download_file)
        self.file_view.Bind(wx.EVT_BUTTON, self.preview_file)
        self.file_move.Bind(wx.EVT_BUTTON, self.pick_move_folder)
        self.file_delete.Bind(wx.EVT_BUTTON, self.delete_file)
        for button in (self.file_upload, self.file_mkdir):
            actions.Add(button, 0, wx.RIGHT, dip(8))
        actions.AddStretchSpacer()
        for button in (self.file_download, self.file_view, self.file_move, self.file_delete):
            actions.Add(button, 0, wx.LEFT, dip(8))
        body.Add(actions, 0, wx.EXPAND | wx.BOTTOM, dip(10))

        self.file_report = self.file_list = wx.ListCtrl(page, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.LC_HRULES)
        self.file_grid = wx.ListCtrl(page, style=wx.LC_ICON | wx.LC_SINGLE_SEL | wx.LC_ALIGN_TOP | wx.LC_AUTOARRANGE)
        self.file_list.SetName("头显文件列表")
        self.file_grid.SetName("头显文件缩略图")
        self.file_grid.Hide()
        self.file_list.InsertColumn(0, "名称")
        self.file_list.InsertColumn(1, "类型", width=dip(94))
        self.file_list.InsertColumn(2, "大小", wx.LIST_FORMAT_RIGHT, dip(108))
        images = wx.ImageList(dip(16), dip(16))
        for art in (wx.ART_FOLDER, wx.ART_NORMAL_FILE):
            images.Add(wx.ArtProvider.GetBitmap(art, wx.ART_OTHER, dip((16, 16))))
        self.file_list.AssignImageList(images, wx.IMAGE_LIST_SMALL)
        self.file_list.Bind(wx.EVT_SIZE, self.align_files)
        for view in (self.file_report, self.file_grid):
            view.Bind(wx.EVT_LIST_ITEM_SELECTED, self.update_file_actions)
            view.Bind(wx.EVT_LIST_ITEM_DESELECTED, self.update_file_actions)
            view.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.open_file_row)
            view.Bind(wx.EVT_LIST_BEGIN_DRAG, self.begin_file_drag)
            view.SetDropTarget(HeadsetFileDrop(self, view))
            body.Add(view, 1, wx.EXPAND)
        page.SetDropTarget(HeadsetFileDrop(self))
        self.update_file_actions()

    def switch_file_mode(self, grid):
        selected = self.selected_file()
        self.file_list.Hide()
        self.file_list = self.file_grid if grid else self.file_report
        self.file_list.Show()
        self.file_list.GetParent().Layout()
        self.render_files(selected)

    def align_files(self, event):
        view = self.file_report
        if view.GetColumnCount() == 3:
            other_columns = view.GetColumnWidth(1) + view.GetColumnWidth(2)
            width = view.GetClientSize().width - other_columns - self.FromDIP(18)
            view.SetColumnWidth(0, max(self.FromDIP(100), width))
        event.Skip()

    def file_context(self):
        return self.file_token, self.file_path

    def file_actions_ready(self):
        return bool(self.file_ready and self.file_token and self.file_token == self.token
                    and not self.pending and not self.closing)

    def check_file_context(self, context):
        if not self.file_actions_ready() or self.file_context() != context:
            self.toast("请等待当前操作结束并刷新头显文件列表。", True)
            return False
        return True

    def selected_file(self):
        index = self.file_list.GetFirstSelected()
        return self.file_items[index] if 0 <= index < len(self.file_items) else None

    def child_file_path(self, name):
        return f"{self.file_path}/{name}" if self.file_path else name

    def update_file_actions(self, event=None):
        connected = bool(self.token and self.file_token == self.token)
        ready = connected and self.file_ready
        item = self.selected_file()
        regular = ready and item is not None and not item["dir"]
        self.file_reload.Enable(connected)
        self.file_root.Enable(connected and bool(self.file_path))
        self.file_up.Enable(connected and bool(self.file_path))
        self.file_upload.Enable(ready)
        self.file_mkdir.Enable(ready)
        self.file_download.Enable(regular)
        suffix = Path(item["name"]).suffix.lower() if regular else ""
        self.file_view.Enable(suffix in IMAGE_TYPES or suffix in VIDEO_TYPES)
        self.file_move.Enable(ready and item is not None)
        self.file_delete.Enable(ready and item is not None)

    def render_files(self, selected=None):
        self.invalidate_file_thumbs()
        location = "/sdcard"
        if self.file_path:
            location += "/" + self.file_path
        self.file_location.SetLabelText(location)
        self.file_location.SetToolTip(location)
        view = self.file_list
        grid = view is self.file_grid
        view.Freeze()
        try:
            view.DeleteAllItems()
            if grid:
                images = wx.ImageList(*self.FromDIP((96, 72)))
                for art in (wx.ART_FOLDER, wx.ART_NORMAL_FILE, wx.ART_MISSING_IMAGE, wx.ART_GO_FORWARD):
                    icon = wx.ArtProvider.GetBitmap(art, wx.ART_OTHER, self.FromDIP((32, 32))).ConvertToImage()
                    images.Add(self.file_tile(icon, enlarge=False))
                view.AssignImageList(images, wx.IMAGE_LIST_NORMAL)
            for index, item in enumerate(self.file_items):
                directory = item["dir"]
                name = item["name"]
                icon = 0 if directory else 1
                if grid and not directory:
                    suffix = Path(name).suffix.lower()
                    if suffix in IMAGE_TYPES or suffix in VIDEO_TYPES:
                        icon = 2 if suffix in IMAGE_TYPES else 3
                        self.file_thumb_rows.append((index, name))
                view.InsertItem(index, name, icon)
                if not grid:
                    view.SetItem(index, 1, "文件夹" if directory else "文件")
                    size = item["size"]
                    view.SetItem(index, 2, "—" if directory or size < 0 else f"{size:,} B")
                if item is selected:
                    view.Select(index)
                    view.Focus(index)
                    view.EnsureVisible(index)
        finally:
            view.Thaw()
        self.update_file_actions()
        self.fetch_file_thumbs()

    def file_tile(self, image, enlarge=True):
        width, height = self.FromDIP((96, 72))
        if not image.IsOk():
            return wx.Bitmap(width, height)
        source_w, source_h = image.GetSize()
        ratio = min(width / source_w, height / source_h)
        if not enlarge:
            ratio = min(ratio, 1)
        w, h = max(1, round(source_w * ratio)), max(1, round(source_h * ratio))
        if (w, h) != (source_w, source_h):
            image = image.Scale(w, h, wx.IMAGE_QUALITY_HIGH)
        tile = wx.Image(width, height)
        tile.SetRGB(wx.Rect(0, 0, width, height), 255, 255, 255)
        tile.Paste(image, (width - w) // 2, (height - h) // 2)
        return wx.Bitmap(tile)

    def invalidate_file_thumbs(self):
        self.file_thumb_epoch += 1
        self.file_thumb_rows.clear()

    def fetch_file_thumbs(self):
        if (self.closing or self.pending or self.file_thumb_pending or not self.file_thumb_rows
                or not self.file_ready or self.file_list is not self.file_grid or self.book.GetSelection() != FILES_PAGE):
            return
        epoch = self.file_thumb_epoch
        token, path = self.file_context()
        rows = [self.file_thumb_rows.popleft() for _ in range(min(12, len(self.file_thumb_rows)))]
        names = [name for _, name in rows]
        self.file_thumb_pending = True
        result = self.thumb_worker.submit(desk.thumbs, token, path, *names)
        result.add_done_callback(lambda future: wx.CallAfter(self.finish_file_thumbs, future, epoch, rows))

    def finish_file_thumbs(self, future, epoch, rows):
        self.file_thumb_pending = False
        if self.closing:
            return
        if epoch == self.file_thumb_epoch and self.file_list is self.file_grid and self.book.GetSelection() == FILES_PAGE:
            try:
                images = future.result()["images"]
            except (OSError, RuntimeError, ValueError):
                self.file_thumb_rows.clear()
            else:
                view = self.file_grid
                tiles = view.GetImageList(wx.IMAGE_LIST_NORMAL)
                for index, name in rows:
                    encoded = images.get(name)
                    if not isinstance(encoded, str) or not encoded or len(encoded) > 512 * 1024:
                        continue
                    try:
                        with wx.LogNull():
                            image = wx.Image(BytesIO(b64decode(encoded, validate=True)), wx.BITMAP_TYPE_JPEG)
                        if image.IsOk():
                            view.SetItemImage(index, tiles.Add(self.file_tile(image)))
                    except (ValueError, wx.wxAssertionError):
                        continue
        if not self.advance_cleanup():
            self.fetch_file_thumbs()

    def load_files(self, path):
        if not self.token or self.pending or self.closing:
            return
        token = self.token
        self.file_refresh_needed = False
        self.invalidate_file_thumbs()

        def done(value, error):
            if token != self.token or token != self.file_token:
                return
            if error:
                self.toast(error, True)
                if path == self.file_path:
                    self.file_ready = False
                    self.file_items = []
                self.render_files(self.selected_file())
                return
            self.file_path = path
            self.file_ready = True
            self.file_items = sorted(value["items"], key=lambda item: (not item["dir"], item["name"].casefold()))
            self.render_files()

        self.submit(lambda: desk.files(token, "list", path), done)

    def open_file_row(self, event):
        if not self.file_actions_ready():
            return
        index = event.GetIndex()
        if not 0 <= index < len(self.file_items):
            return
        item = self.file_items[index]
        if item["dir"]:
            self.load_files(self.child_file_path(item["name"]))
        else:
            self.preview_file(item=item)

    def begin_file_drag(self, event):
        index = event.GetIndex()
        if (self.file_drag or not self.file_actions_ready()
                or event.GetEventObject() is not self.file_list or not 0 <= index < len(self.file_items)):
            return
        item = self.file_items[index]
        data = wx.CustomDataObject(wx.DataFormat(DEVICE_FILE_DRAG))
        data.SetData(b"1")
        source = wx.DropSource(self.file_list)
        source.SetData(data)
        self.poll.Stop()
        self.file_drag = (self.file_context(), self.child_file_path(item["name"]))
        try:
            source.DoDragDrop(wx.Drag_DefaultMove)
        finally:
            self.file_drag = None
            self.advance()

    def pick_move_folder(self, event):
        context = self.file_context()
        item = self.selected_file()
        if not item or not self.check_file_context(context):
            return
        source = self.child_file_path(item["name"])
        token, path = context
        destination = path
        loaded = False
        self.poll.Stop()
        self.file_picker_open = True
        try:
            with wx.Dialog(self, title=f"移动「{item['name']}」", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
                dip = self.FromDIP
                body = wx.BoxSizer(wx.VERTICAL)
                navigation = wx.BoxSizer(wx.HORIZONTAL)
                root = wx.Button(dialog, label="根目录", style=wx.BU_EXACTFIT)
                up = wx.Button(dialog, label="上一级", style=wx.BU_EXACTFIT)
                location = wx.StaticText(dialog, style=wx.ST_ELLIPSIZE_START | wx.ST_NO_AUTORESIZE)
                navigation.Add(root, 0, wx.RIGHT, dip(8))
                navigation.Add(up, 0, wx.RIGHT, dip(8))
                navigation.Add(location, 1, wx.ALIGN_CENTER_VERTICAL)
                body.Add(navigation, 0, wx.EXPAND | wx.ALL, dip(12))
                folders = wx.ListBox(dialog, size=dip((440, 235)))
                folders.SetName("目标文件夹")
                body.Add(folders, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, dip(12))
                actions = wx.BoxSizer(wx.HORIZONTAL)
                enter = wx.Button(dialog, label="打开文件夹")
                cancel = wx.Button(dialog, wx.ID_CANCEL, label="取消")
                move = wx.Button(dialog, wx.ID_OK, label="移动到此")
                actions.Add(enter)
                actions.AddStretchSpacer()
                actions.Add(cancel, 0, wx.RIGHT, dip(8))
                actions.Add(move)
                body.Add(actions, 0, wx.EXPAND | wx.ALL, dip(12))

                def update(_=None):
                    root.Enable(loaded and bool(destination))
                    up.Enable(loaded and bool(destination))
                    enter.Enable(loaded and folders.GetSelection() != wx.NOT_FOUND)
                    move.Enable(loaded and destination != path)

                def load(target):
                    nonlocal loaded
                    if self.pending:
                        return
                    loaded = False
                    update()

                    def done(value, error):
                        nonlocal destination, loaded
                        if not self.file_picker_open:
                            return
                        if error:
                            dialog.EndModal(wx.ID_CANCEL)
                            self.toast(error, True)
                            return
                        destination = target
                        full_path = "/sdcard" + ("/" + destination if destination else "")
                        location.SetLabelText(full_path)
                        location.SetToolTip(full_path)
                        prefix = destination + "/" if destination else ""
                        folders.Set(sorted((entry["name"] for entry in value["items"]
                                            if entry["dir"] and prefix + entry["name"] != source), key=str.casefold))
                        loaded = True
                        update()

                    self.submit(lambda: desk.files(token, "list", target), done)

                def open_folder(_):
                    if loaded and folders.GetSelection() != wx.NOT_FOUND:
                        name = folders.GetStringSelection()
                        load(f"{destination}/{name}" if destination else name)

                root.Bind(wx.EVT_BUTTON, lambda _: load(""))
                up.Bind(wx.EVT_BUTTON, lambda _: load(destination.rpartition("/")[0]))
                enter.Bind(wx.EVT_BUTTON, open_folder)
                folders.Bind(wx.EVT_LISTBOX, update)
                folders.Bind(wx.EVT_LISTBOX_DCLICK, open_folder)
                dialog.SetSizerAndFit(body)
                dialog.CentreOnParent()
                load(destination)
                chosen = dialog.ShowModal() == wx.ID_OK and loaded
        finally:
            self.file_picker_open = False
        if chosen and self.move_file(context, source, destination):
            return
        self.advance()

    def move_file(self, context, source, destination):
        if (destination == source or destination.startswith(source + "/")
                or destination == source.rpartition("/")[0]):
            return False
        return self.file_change(context, "move", source, "已移动", destination)

    def pick_upload(self, event):
        context = self.file_context()
        if not self.check_file_context(context):
            return
        self.poll.Stop()
        with wx.FileDialog(self, "选择要上传的文件", style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE) as dlg:
            if dlg.ShowModal() == wx.ID_OK and self.upload_files(context, context[1], dlg.GetPaths()):
                return
        self.advance()

    def upload_files(self, context, destination, filenames):
        if not self.check_file_context(context):
            return False
        files = [Path(name) for name in filenames]
        if not files or not all(path.is_file() for path in files):
            self.toast("请选择要上传的文件。", True)
            return False
        token, _ = context

        def upload():
            completed = 0
            for path in files:
                remote = f"{destination}/{path.name}" if destination else path.name
                try:
                    desk.files(token, "upload", remote, str(path))
                except RuntimeError as exc:
                    return completed, str(exc)
                completed += 1
            return completed, ""

        def done(result, error):
            if context != self.file_context():
                return
            self.file_refresh_needed = True
            if error:
                self.toast(error, True)
                return
            completed, error = result
            message = f"已上传 {completed} 个文件" if not error else f"已上传 {completed}/{len(files)} 个文件\n{error}"
            self.toast(message, bool(error))

        self.toast(f"正在上传 {len(files)} 个文件…", info=True)
        self.submit(upload, done)
        return True

    def make_folder(self, event):
        context = self.file_context()
        if not self.check_file_context(context):
            return
        self.poll.Stop()
        with wx.TextEntryDialog(self, "输入文件夹名称", "新建文件夹") as dlg:
            dlg.FindWindow(wx.ID_OK).SetLabel("新建")
            dlg.FindWindow(wx.ID_CANCEL).SetLabel("取消")
            if dlg.ShowModal() == wx.ID_OK:
                name = dlg.GetValue()
                if not name.strip() or name in (".", "..") or any(char in name for char in '/\\\0'):
                    self.toast("请输入有效的文件夹名称。", True)
                elif self.file_change(context, "mkdir", self.child_file_path(name), "已新建文件夹"):
                    return
        self.advance()

    def delete_file(self, event):
        context = self.file_context()
        item = self.selected_file()
        if not item or not self.check_file_context(context):
            return
        path = self.child_file_path(item["name"])
        prompt = ("仅可删除空文件夹。确定删除？" if item["dir"] else "删除后无法撤销。确定删除？")
        self.poll.Stop()
        with wx.MessageDialog(self, f"{item['name']}\n\n{prompt}", "删除", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING) as dlg:
            dlg.SetYesNoLabels("删除", "取消")
            if dlg.ShowModal() == wx.ID_YES and self.file_change(context, "delete", path, "已删除"):
                return
        self.advance()

    def download_file(self, event):
        context = self.file_context()
        item = self.selected_file()
        if not item or item["dir"] or not self.check_file_context(context):
            return
        name = item["name"]
        suggestion = name if (not PureWindowsPath(name).is_reserved() and name == name.rstrip(". ")
                              and fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+', name)) else "头显文件"
        remote = self.child_file_path(name)
        self.poll.Stop()
        with wx.FileDialog(self, "保存头显文件", defaultFile=suggestion, style=wx.FD_SAVE) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                destination = dlg.GetPath()
                if os.path.lexists(destination):
                    self.toast("同名文件已存在，请另存为其他名称。", True)
                elif self.file_change(context, "download", remote, "已保存文件", destination):
                    return
        self.advance()

    def file_change(self, context, action, path, message, local=""):
        if not self.check_file_context(context):
            return False
        token, _ = context

        def done(value, error):
            if context == self.file_context():
                if action != "download":
                    self.file_refresh_needed = True
                self.toast(error or message, bool(error))

        if action == "download":
            self.toast("正在下载文件…", info=True)
        self.submit(lambda: desk.files(token, action, path, local), done)
        return True

    def preview_file(self, event=None, item=None):
        context = self.file_context()
        item = item or self.selected_file()
        if not item or item["dir"] or not self.check_file_context(context):
            return
        name = item["name"]
        suffix = Path(name).suffix.lower()
        if suffix not in IMAGE_TYPES and suffix not in VIDEO_TYPES:
            self.toast("此文件格式暂不支持预览，可下载后打开。", True)
            return
        token, _ = context
        remote = self.child_file_path(name)

        def fetch():
            cache = TemporaryDirectory(prefix="VR-LinkDesk-Preview-", ignore_cleanup_errors=True)
            target = Path(cache.name) / ("preview" + suffix)
            try:
                desk.files(token, "download", remote, str(target))
            except Exception:
                cache.cleanup()
                raise
            return cache, target

        def done(result, error):
            if error:
                self.toast(error, True)
                return
            cache, target = result
            if context != self.file_context() or self.book.GetSelection() != FILES_PAGE:
                cache.cleanup()
                return
            self.show_file_preview(name, cache, target)

        self.toast("正在准备预览…", info=True)
        self.submit(fetch, done)

    def show_file_preview(self, name, cache, target):
        self.close_file_preview()
        dialog = wx.Dialog(self, title=name, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.file_preview = (dialog, cache)
        dip = self.FromDIP
        body = wx.BoxSizer(wx.VERTICAL)
        dialog.SetSizer(body)
        close = wx.Button(dialog, wx.ID_CLOSE, label="关闭")
        close.Bind(wx.EVT_BUTTON, lambda _: self.close_file_preview())
        dialog.Bind(wx.EVT_CLOSE, lambda _: self.close_file_preview())
        try:
            with wx.LogNull():
                if target.suffix in IMAGE_TYPES:
                    image = wx.Image(str(target), IMAGE_TYPES[target.suffix])
                    if not image.IsOk():
                        raise ValueError
                    width, height = image.GetSize()
                    max_width, max_height = dip((720, 490))
                    scale = min(1, max_width / width, max_height / height)
                    if scale < 1:
                        image = image.Scale(max(1, round(width * scale)), max(1, round(height * scale)),
                                            wx.IMAGE_QUALITY_HIGH)
                    content = wx.StaticBitmap(dialog, bitmap=wx.Bitmap(image))
                else:
                    from wx import media

                    content = media.MediaCtrl(dialog, size=dip((640, 390)))

                    def play(_):
                        content.ShowPlayerControls()
                        content.Play()

                    content.Bind(media.EVT_MEDIA_LOADED, play)
                    if not content.Load(str(target)):
                        raise ValueError
        except (ImportError, ValueError, RuntimeError, OSError, wx.wxAssertionError):
            self.close_file_preview()
            self.toast("无法预览此文件，可下载后使用本地应用打开。", True)
            return
        body.Add(content, 1, wx.EXPAND | wx.ALL, dip(12))
        body.Add(close, 0, wx.ALIGN_RIGHT | wx.RIGHT | wx.BOTTOM, dip(12))
        dialog.SetEscapeId(wx.ID_CLOSE)
        body.SetSizeHints(dialog)
        dialog.CentreOnParent()
        dialog.Show()

    def close_file_preview(self):
        if self.file_preview:
            dialog, cache = self.file_preview
            self.file_preview = None
            dialog.DestroyChildren()
            dialog.Destroy()
            cache.cleanup()

    def load_apps(self):
        if self.pending or self.cleanup.busy or not self.token:
            self.toast("请等待当前操作结束并确认头显已连接。", True)
            return
        token = self.token
        def done(items, error):
            if token != self.token:
                return
            self.apps_token = token
            self.app_items = items or []
            if not error:
                for item in self.app_items:
                    key = token, item["package"]
                    if key in self.cache_measurements:
                        before, _ = self.cache_measurements[key]
                        self.cache_measurements[key] = before, app_cache_size(item)
            self.render_apps()
            if error:
                self.toast(error, True)
            elif not items:
                self.toast("未找到第三方应用。", info=True)
        self.submit(lambda: desk.apps(token), done)

    def set_apps_enabled(self, enabled):
        for listing in (self.uninstall_list, self.deep_list):
            listing.reload.Enable(enabled)
            listing.view.Enable(enabled)

    def render_apps(self, listing=None):
        if listing is None:
            listing = self.active_app_list()
        if listing is None:
            return
        view = listing.view
        rows = view.GetSizer()
        dip = self.FromDIP
        query = listing.search.GetValue().strip().casefold()
        deep = listing.deep
        items = self.app_items if self.apps_token and self.apps_token == self.token else []

        def by_capacity(item):
            size = app_cache_size(item) if deep else app_storage_size(item)[0]
            return size < 0, -size if listing.descending else size

        view.Freeze()
        try:
            view.Scroll(0, 0)
            rows.Clear(True)
            for item in sorted(items, key=by_capacity):
                package, name = item["package"], item["name"] or item["package"]
                if query not in name.casefold() and query not in package.casefold():
                    continue
                row = wx.BoxSizer(wx.HORIZONTAL)
                side = dip(44)
                bitmap = wx.NullBitmap
                if item["icon"]:
                    try:
                        image = wx.Image(BytesIO(b64decode(item["icon"])), wx.BITMAP_TYPE_PNG)
                        if image.IsOk():
                            bitmap = wx.Bitmap(image.Scale(side, side, wx.IMAGE_QUALITY_HIGH))
                    except (ValueError, wx.wxAssertionError):
                        pass
                if not bitmap.IsOk():
                    bitmap = wx.ArtProvider.GetBitmap(wx.ART_EXECUTABLE_FILE, wx.ART_OTHER, (side, side))
                row.Add(wx.StaticBitmap(view, bitmap=bitmap), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, dip(12))
                labels = wx.BoxSizer(wx.VERTICAL)
                texts = [name, package]
                if deep:
                    blocked = app_cache_blocked(item)
                    measured = self.cache_measurements.get((self.apps_token, package))
                    comparison = cache_comparison(*measured) if measured else ""
                    texts.append(" · ".join(filter(None, (blocked, comparison))) or " ")
                for index, text in enumerate(texts):
                    primary = index == 0
                    label = wx.StaticText(view, style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
                    label.SetLabelText(text)
                    label.SetToolTip(text)
                    font = label.GetFont()
                    label.SetFont(font.Larger().Bold() if primary else font.Smaller())
                    if not primary:
                        label.SetForegroundColour("#526275")
                    label.SetMinSize((1, label.GetCharHeight() + dip(4)))
                    labels.Add(label, 0, wx.EXPAND)
                row.Add(labels, 1, wx.ALIGN_CENTER_VERTICAL)
                if deep:
                    size = app_cache_size(item)
                    value = "缓存未知" if size < 0 else f"缓存 · {space_size(size)}"
                    size_hint = "Android 系统报告的应用缓存"
                else:
                    size, system_usage = app_storage_size(item)
                    scope = "系统占用" if system_usage else "安装包与 OBB"
                    value = "大小未知" if size < 0 else f"{scope} · {space_size(size)}"
                    size_hint = ("Android 统计的应用本体和数据，含缓存" if system_usage
                                 else "安装包大小包含 APK、拆分包和 OBB，不含存档和缓存")
                badge = wx.StaticText(view, label="  " + value + "  ")
                badge.SetBackgroundColour("#E9EFF6")
                badge.SetForegroundColour("#526275")
                badge.SetToolTip(size_hint)
                row.Add(badge, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, dip(12))
                if deep:
                    action = wx.Button(view, label="打开清理页")
                    action.SetName(f"打开 {name} 的清理页")
                    action.SetToolTip(blocked or "在头显中打开应用设置，由你手动清除缓存")
                    action.Enable(not blocked)
                    action.Bind(wx.EVT_BUTTON, lambda _, p=package, t=self.apps_token: self.open_cache_settings(p, t))
                    row.Add(action, 0, wx.ALIGN_CENTER_VERTICAL)
                else:
                    check = wx.Button(view, label="诊断", style=wx.BU_EXACTFIT)
                    check.SetName(f"诊断 {name}")
                    check.SetToolTip("检查启动入口和最近一次退出原因，不启动应用")
                    check.Bind(wx.EVT_BUTTON, lambda _, p=package, t=self.apps_token: self.diagnose(p, t))
                    row.Add(check, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, dip(8))
                    remove = wx.Button(view, label="卸载")
                    remove.SetName(f"卸载 {name}")
                    remove.Bind(wx.EVT_BUTTON, lambda _, p=package, t=self.apps_token: self.uninstall(p, t))
                    row.Add(remove, 0, wx.ALIGN_CENTER_VERTICAL)
                rows.Add(row, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, dip(12))
                rows.Add(wx.StaticLine(view), 0, wx.EXPAND)
            view.FitInside()
            view.Layout()
            listing.align()
        finally:
            view.Thaw()

    def open_cache_settings(self, package, token):
        if (self.pending or self.cleanup.busy or not token or token != self.token or token != self.apps_token
                or self.active_app_list() is not self.deep_list):
            self.toast("请连接头显并刷新应用缓存列表。", True)
            return
        item = next((item for item in self.app_items if item["package"] == package), None)
        if item is None:
            self.toast("请刷新应用缓存列表后重试。", True)
            return
        blocked = app_cache_blocked(item)
        if blocked:
            self.toast(blocked, True)
            return

        def done(result, error):
            if token != self.token:
                return
            if error:
                self.toast(error, True)
                return
            self.cache_measurements[(token, package)] = result["before"], None
            self.render_apps()
            self.toast(result["message"])

        self.submit(lambda: desk.deep(token, package), done)

    def diagnose(self, package, token):
        if (self.pending or self.cleanup.busy or not token or token != self.token or token != self.apps_token
                or self.active_app_list() is not self.uninstall_list):
            self.toast("请等待设备连接后刷新列表。", True)
            return
        def done(value, error):
            if token != self.token:
                return
            if not error:
                self.record(package + " · " + value)
            self.toast(error or value, bool(error))
        self.submit(lambda: desk.diagnose(token, package), done)

    def uninstall(self, package, token):
        if (not package or not token or self.token != token or self.apps_token != token or self.pending
                or self.cleanup.busy or self.active_app_list() is not self.uninstall_list):
            self.toast("请先刷新并选择要卸载的应用。", True)
            return
        self.poll.Stop()
        with wx.MessageDialog(self, f"卸载 {package} 将删除其本地数据。", "确认卸载？",
                              wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING) as dlg:
            dlg.SetYesNoLabels("卸载", "取消")
            if dlg.ShowModal() != wx.ID_YES:
                self.advance()
                return
        def done(value, error):
            self.apps_token = ""
            if not error:
                self.cache_measurements.pop((token, package), None)
            self.record(f"{package}    {error or '已卸载'}")
            self.toast(error or "已卸载", bool(error))
        self.submit(lambda: desk.uninstall(token, package), done)

    def submit(self, action, done):
        self.poll.Stop()
        for button in (self.primary, self.off, self.refresh, self.usb_mode, self.wifi_mode):
            button.Disable()
        self.set_apps_enabled(False)
        self.pending = self.worker.submit(action)
        self.pending.add_done_callback(lambda f: wx.CallAfter(self.finished, f, done))

    def finished(self, future, done):
        self.pending = None
        if self.closing:
            self.Destroy()
            return
        try:
            result = future.result()
        except Exception as exc:
            done(None, str(exc) or "操作失败")
        else:
            done(result, "")
        if not self.file_picker_open:
            self.start(quiet=True)

    def show_device(self, name):
        if name == self.image_name:
            return
        self.image_name = name
        self.photo.Hide()
        self.placeholder.Show()
        if not name or not fullmatch(r"[A-Za-z0-9_-]+\.png", name):
            return
        path = Path(__file__).with_name("images") / name
        if not path.is_file():
            return
        with wx.LogNull():
            image = wx.Image(str(path), wx.BITMAP_TYPE_PNG)
        if not image.IsOk():
            return
        w, h = image.GetWidth(), image.GetHeight()
        width, height = self.preview.GetClientSize()
        factor = min(width / w, height / h)
        scaled = image.Scale(max(1, round(w * factor)), max(1, round(h * factor)),
                             wx.IMAGE_QUALITY_HIGH)
        self.photo.SetBitmap(wx.Bitmap(scaled))
        self.photo.SetSize(scaled.GetWidth(), scaled.GetHeight())
        self.photo.Centre()
        self.placeholder.Hide()
        self.photo.Show()

    def toast(self, text, error=False, *, info=False):
        bg, fg, bitmap = self.notice_styles["error" if error else "info" if info else "success"]
        self.notice.SetBackgroundColour(bg)
        self.notice_icon.SetBitmap(bitmap)
        self.notice_text.SetForegroundColour(fg)
        dc = wx.ClientDC(self.notice_text)
        dc.SetFont(self.notice_text.GetFont())
        limit = self.FromDIP(280)
        lines = []
        for line in text.split("\n"):
            start = offset = 0
            widths = dc.GetPartialTextExtents(line) if line else []
            for i, width in enumerate(widths):
                if width - offset > limit and i > start:
                    lines.append(line[start:i])
                    start, offset = i, widths[i - 1]
            lines.append(line[start:])
        self.notice_text.SetLabelText("\n".join(lines))
        self.notice_text.InvalidateBestSize()
        self.notice.Layout()
        self.notice.Fit()
        self.notice.Move((self.panel.ClientSize.width - self.notice.Size.width - self.FromDIP(10),
                          self.FromDIP(10)))
        self.notice.Show()
        self.notice.Refresh()
        self.notice.Raise()
        self.expiry.StartOnce(5500 if error else 2800)

    def check_updates(self, *, manual=False):
        if self.closing or self.checking_update or self.updating:
            return
        self.checking_update = True
        self.check_update_button.Disable()
        self.check_manual = manual
        self.update_animation_start = monotonic()
        self.check_future = self.update_worker.submit(updater.check_latest, self.current_version)
        self.spin_timer.Start(29)

    def spin_update(self, event):
        if self.closing or not (self.checking_update or self.updating):
            self.spin_timer.Stop()
            return
        elapsed = monotonic() - self.update_animation_start
        if self.checking_update and self.check_future.done() and (not self.check_manual or elapsed >= 0.7):
            self.spin_timer.Stop()
            self.finish_update_check(self.check_future, self.check_manual)
            return
        frames, period = (self.install_frames, 0.8) if self.updating else (self.check_frames, 0.7)
        frame = frames[int(elapsed * len(frames) / period) % len(frames)]
        self.check_update_button.SetBitmapDisabled(frame)
        self.check_update_button.Refresh()

    def finish_update_check(self, future, manual):
        if self.closing:
            return
        self.checking_update = False
        self.check_update_button.Enable()
        self.available_update = None
        error = ""
        try:
            self.available_update = future.result()
        except updater.UpdateError as exc:
            error = str(exc)
        except Exception:
            error = "无法检测更新，请稍后重试。"
        available = self.available_update
        action = f"更新至 v{available.version}" if available else "检测更新"
        self.update_badge.Show(bool(available))
        icon = self.install_frames[0] if available else self.check_frames[0]
        self.check_update_button.SetBitmap(icon)
        self.check_update_button.SetBitmapDisabled(icon)
        self.check_update_button.SetName(action)
        self.check_update_button.SetToolTip(action)
        self.check_update_button.GetParent().GetParent().Layout()
        if manual:
            message = f"发现新版 {available.version}。" if available else "已是最新版本。"
            self.toast(error or message, bool(error))

    def can_install_update(self):
        return not (self.closing or self.pending or self.queue or self.active or self.cleanup.busy
                    or self.file_drag or self.file_picker_open or self.file_thumb_pending or self.file_preview)

    def install_update(self, event):
        available = self.available_update
        if self.updating or self.checking_update or not available:
            return
        if not self.can_install_update():
            self.toast("请等当前操作结束后再更新。", True)
            return
        self.updating = True
        self.update_animation_start = monotonic()
        self.check_update_button.Disable()
        self.spin_timer.Start(29)
        self.toast("正在下载并校验安装包…", info=True)

        def done(installer, error):
            self.spin_timer.Stop()
            self.updating = False
            self.check_update_button.SetBitmapDisabled(self.install_frames[0])
            self.check_update_button.Enable()
            if error:
                self.toast(error, True)
                return
            if not self.can_install_update():
                updater.discard(installer)
                self.toast("当前有操作进行，请稍后重新更新。", True)
                return
            try:
                updater.launch(installer)
            except OSError:
                updater.discard(installer)
                self.toast("无法启动 Windows 安装向导，请重试。", True)
                return
            self.Close()

        self.submit(lambda: updater.download(available), done)

    def copy_address(self, event):
        copied = False
        if wx.TheClipboard.Open():
            try:
                copied = wx.TheClipboard.SetData(wx.TextDataObject(self.values[1].GetLabelText()))
            finally:
                wx.TheClipboard.Close()
        self.toast("地址已复制" if copied else "无法复制地址，请重试。", not copied)

    def confirm(self, event):
        self.poll.Stop()
        with wx.MessageDialog(self, "所有无线调试连接将断开。下次开启需要用 USB 连接头显。",
                              "关闭头显的无线调试？", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING) as dlg:
            dlg.SetYesNoLabels("关闭无线调试", "取消")
            if dlg.ShowModal() == wx.ID_YES:
                self.start("off")
            else:
                self.poll.StartOnce(self.interval)

    def start(self, mode="status", quiet=False):
        if self.pending or self.closing or self.file_drag or self.file_picker_open or self.cleanup.busy:
            return
        self.poll.Stop()
        for button in (self.refresh, self.primary, self.off, self.copy, self.usb_mode, self.wifi_mode):
            button.Disable()
        self.set_apps_enabled(False)
        if not quiet:
            self.title.SetLabel({"on": "正在开启并连接…", "connect": "正在连接…",
                                 "disconnect": "正在断开…", "off": "正在关闭…",
                                 "prefer-usb": "正在切换到 USB…", "prefer-wifi": "正在切换到无线…",
                                 "status": "正在读取头显…"}[mode])
        def read():
            status, message, failed = request(mode)
            info = {}
            if status and status.get("token"):
                try:
                    info = desk.info()
                except Exception:
                    pass
            return status, message, failed, info
        self.pending = self.worker.submit(read)
        self.pending.add_done_callback(lambda result: wx.CallAfter(self.finish, result, quiet))

    def finish(self, result, quiet):
        self.pending = None
        if self.closing:
            self.Destroy()
            return
        s, message, failed, info = result.result()
        self.token = (s or {}).get("token") or ""
        if self.cleanup.token != self.token:
            self.cleanup_auto_token = ""
            self.cleanup.reset(self.token)
        if self.file_token != self.token:
            self.close_file_preview()
            self.file_token = self.token
            self.file_path = ""
            self.file_items = []
            self.file_ready = False
            self.file_refresh_needed = True
            self.render_files()
        if self.apps_token != self.token:
            self.app_items = []
            self.apps_token = ""
            self.render_apps()
        self.set_apps_enabled(bool(self.token))
        self.model.SetLabelText(((s or {}).get("model") or "连接头显") + "  ▾")
        self.placeholder.SetLabel("Quest" if (s or {}).get("vendor") == "quest" else "VR")
        self.placeholder.Centre()
        connection = connection_label(s)
        if self.token and info and info.get("token") == self.token:
            if info.get("battery", -1) >= 0:
                connection += "    ·    " + ("充电中 " if info.get("charging") else "") + str(info["battery"]) + "%"
            total, used = info.get("total", 0), info.get("used", 0)
        else:
            total = used = 0
        self.link.SetLabel(connection)
        self.link.SetForegroundColour("#08784D" if self.token else "#576679")
        self.storage.SetLabel("存储空间\n" + (f"{used:g} GB / {total:g} GB" if total > 0 else "—"))
        self.meter.SetValue(max(0, min(100, round(100 * used / total))) if total > 0 else 0)
        self.show_device(s.get("image", "") if s and (s["usb"] or s["online"]) else "")
        self.refresh.Enable()
        self.usb_mode.Enable()
        self.wifi_mode.Enable()
        if s is None:
            title, hint = "无法读取状态", "请检查设备授权及调试工具，然后刷新。"
            values = ["—"] * 4
        else:
            title, hint = describe(s)
            wifi_mode = selected_transport(s) == "wifi"
            if wifi_mode and not s["usb"] and not s["online"]:
                hint = s.get("hint") or hint
            for button in (self.usb_mode, self.wifi_mode):
                selected = button is (self.wifi_mode if wifi_mode else self.usb_mode)
                button.SetBackgroundColour("#CFE2FF" if selected else "#EDF1F8")
                button.SetForegroundColour("#0652BB" if selected else "#172135")
            usb, online, listening = s["usb"], s["online"], s["listening"]
            endpoint = s["endpoint"]
            source = ("无线已核验" if online else "实时读取" if s["live"]
                      else "上次记录" if endpoint else "等待头显")
            if s["updated"] and not s["live"]:
                source += strftime("  %m-%d %H:%M", localtime(s["updated"]))
            values = (s.get("model") or "等待识别", endpoint or "未获取", source,
                      "已授权" if usb else "未连接")
            self.mode = "disconnect" if online else "on" if usb else "connect"
            self.primary.SetLabel("断开连接" if online else "开启并连接" if usb and not listening else "无线连接")
            self.primary.Enable(wifi_mode and bool(online or usb or (s["enrolled"] and endpoint)))
            self.off.Enable(wifi_mode and bool(online or listening or (s["enrolled"] and not usb)))
            self.copy.Enable(wifi_mode and bool(endpoint))
        transport = selected_transport(s) if s else None
        for row, mode in zip(self.device_rows[1:], ("wifi", "wifi", "usb")):
            self.device_body.Show(row, transport == mode)
        for control in (self.primary, self.off, self.wifi_notice):
            control.Show(transport == "wifi")
        self.book.GetPage(0).Layout()
        self.title.SetLabel(title)
        self.hint.SetLabel(hint)
        for control, value in zip(self.values, values):
            control.SetLabelText(value)
        self.panel.Layout()
        if message and (not quiet or message != self.last_error):
            self.toast(message, failed)
            if not quiet:
                self.record(message)
        self.last_error = message if failed else ""
        self.advance()
        self.fetch_file_thumbs()

    def close(self, event):
        if self.updating and event.CanVeto():
            self.toast("正在准备更新，请等待安装向导打开。", info=True)
            event.Veto()
            return
        self.poll.Stop()
        self.expiry.Stop()
        self.spin_timer.Stop()
        self.closing = True
        self.close_file_preview()
        self.thumb_worker.shutdown(wait=False, cancel_futures=True)
        self.update_worker.shutdown(wait=False, cancel_futures=True)
        if self.active:
            self.active[2].set()
        self.worker.shutdown(wait=False)
        if self.pending and event.CanVeto():
            event.Veto()
            self.Hide()
        else:
            self.Destroy()


def main():
    app = wx.App(False)
    frame = Assistant()
    frame.Show()
    app.MainLoop()


if __name__ == "__main__":
    main()

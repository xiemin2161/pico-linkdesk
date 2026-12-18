"""Windows PICO 无线调试。所有设备请求在单一后台线程串行执行。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from re import fullmatch
from time import localtime, strftime

import wx
import wireless


def describe(s):
    if s["online"]:
        return "无线已连接", "已核对头显身份，可以拔下 USB 线。" if s["usb"] else "可以通过 Wi-Fi 安装应用和调试。"
    if s["usb"]:
        if not s["live"]:
            return "USB 已连接", "请将头显和电脑接入同一可信局域网。"
        if s["listening"]:
            return "等待无线连接", "端口已开启，点击无线连接即可继续调试。"
        return "USB 已连接", "已读取地址，请在无线连接成功后拔线。"
    if s["enrolled"]:
        return "无线未连接", "重启或更换网络后，请插线重新读取地址。"
    return "等待 USB 连接或授权", "请用数据线连接一台头显，在头显里允许 USB 调试。"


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


class Assistant(wx.Frame):
    def __init__(self):
        version = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
        super().__init__(None, title=f"PICO 无线调试  {version}")
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.closing = False
        self.last_error = ""
        self.mode = "connect"
        panel = self.panel = wx.Panel(self)
        dip = self.FromDIP
        layout = wx.BoxSizer(wx.VERTICAL)
        body = wx.BoxSizer(wx.VERTICAL)
        layout.Add(body, 1, wx.EXPAND | wx.ALL, dip(20))
        header = wx.BoxSizer(wx.HORIZONTAL)
        self.title = wx.StaticText(panel, label="正在读取头显…")
        self.title.SetFont(self.title.GetFont().Larger().Bold())
        header.Add(self.title, 1, wx.ALIGN_CENTER_VERTICAL)
        self.refresh = wx.Button(panel, label="刷新")
        header.Add(self.refresh)
        body.Add(header, 0, wx.EXPAND)
        self.preview = wx.Panel(panel, size=dip((260, 126)))
        self.placeholder = wx.StaticText(self.preview, label="PICO")
        self.placeholder.SetFont(self.title.GetFont())
        self.placeholder.Centre()
        self.photo = wx.StaticBitmap(self.preview, bitmap=wx.Bitmap(1, 1))
        self.photo.Hide()
        self.image_name = ""
        body.Add(self.preview, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, dip(10))
        body.AddSpacer(dip(16))
        grid = wx.FlexGridSizer(cols=3, vgap=dip(12), hgap=dip(14))
        grid.AddGrowableCol(1)
        self.values = []
        self.copy = wx.Button(panel, label="复制地址")
        for label in ("头显型号", "无线地址", "地址来源", "USB 连接"):
            grid.Add(wx.StaticText(panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            value = wx.StaticText(panel, label="—", size=dip((245, 24)),
                                  style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
            self.values.append(value)
            grid.Add(value, 0, wx.ALIGN_CENTER_VERTICAL)
            if label == "无线地址":
                grid.Add(self.copy)
            else:
                grid.AddSpacer(1)
        body.Add(grid, 0, wx.EXPAND)
        self.hint = wx.StaticText(panel, label="正在核对设备身份及无线连接…")
        body.Add(self.hint, 0, wx.TOP | wx.BOTTOM | wx.EXPAND, dip(18))
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.primary = wx.Button(panel, label="无线连接", size=dip((-1, 38)))
        self.off = wx.Button(panel, label="关闭无线调试", size=dip((-1, 38)))
        actions.Add(self.primary, 1)
        actions.AddSpacer(dip(10))
        actions.Add(self.off, 1)
        body.Add(actions, 0, wx.EXPAND)
        body.Add(wx.StaticText(panel, label="断开只影响本机，关闭会停止头显的无线调试。\n连接未加密，请仅在可信网络使用。"),
                 0, wx.TOP, dip(14))
        panel.SetSizer(layout)
        self.SetClientSize(layout.GetMinSize())
        self.SetMinSize(self.GetSize())
        self.Centre()
        self.notice = wx.Panel(panel)
        self.notice.Hide()
        self.notice_text = wx.StaticText(self.notice)
        self.notice_text.SetForegroundColour(wx.WHITE)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(self.notice_text, 0, wx.ALL, dip(12))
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

    def toast(self, text, error=False):
        self.notice.SetBackgroundColour("#982F30" if error else "#135848")
        self.notice_text.SetLabelText(text)
        self.notice_text.Wrap(self.FromDIP(330))
        self.notice.Fit()
        self.notice.Move((self.panel.ClientSize.width - self.notice.Size.width - self.FromDIP(10),
                          self.FromDIP(10)))
        self.notice.Show()
        self.notice.Raise()
        self.expiry.StartOnce(5500 if error else 2800)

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
                self.poll.StartOnce(3000)

    def start(self, mode="status", quiet=False):
        if self.pending or self.closing:
            return
        self.poll.Stop()
        for button in (self.refresh, self.primary, self.off, self.copy):
            button.Disable()
        if not quiet:
            self.title.SetLabel({"on": "正在开启并连接…", "connect": "正在连接…",
                                 "disconnect": "正在断开…", "off": "正在关闭…",
                                 "status": "正在读取头显…"}[mode])
        self.pending = self.worker.submit(request, mode)
        self.pending.add_done_callback(lambda result: wx.CallAfter(self.finish, result, quiet))

    def finish(self, result, quiet):
        self.pending = None
        if self.closing:
            self.Destroy()
            return
        s, message, failed = result.result()
        self.show_device(s.get("image", "") if s and (s["usb"] or s["online"]) else "")
        self.refresh.Enable()
        if s is None:
            title, hint = "无法读取状态", "请检查设备授权及调试工具，然后刷新。"
            values = ["—"] * 4
        else:
            title, hint = describe(s)
            usb, online, listening = s["usb"], s["online"], s["listening"]
            endpoint = s["endpoint"]
            source = ("USB 实时读取" if s["live"] else "无线已核验" if online
                      else "上次记录" if endpoint else "等待头显")
            if s["updated"] and not s["live"]:
                source += strftime("  %m-%d %H:%M", localtime(s["updated"]))
            values = (s.get("model") or "等待识别", endpoint or "未获取", source,
                      "已授权" if usb else "未连接")
            self.mode = "disconnect" if online else "on" if usb else "connect"
            self.primary.SetLabel("断开连接" if online else "开启并连接" if usb and not listening else "无线连接")
            self.primary.Enable(bool(online or (s["live"] if usb else s["enrolled"] and endpoint)))
            self.off.Enable(bool(online or listening or (s["enrolled"] and not usb)))
            self.copy.Enable(bool(endpoint))
        self.title.SetLabel(title)
        self.hint.SetLabel(hint)
        for control, value in zip(self.values, values):
            control.SetLabelText(value)
        self.panel.Layout()
        if message and (not quiet or message != self.last_error):
            self.toast(message, failed)
        self.last_error = message if failed else ""
        self.poll.StartOnce(4000)

    def close(self, event):
        self.poll.Stop()
        self.expiry.Stop()
        self.closing = True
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

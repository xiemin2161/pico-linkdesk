"""Windowed startup for the private embedded runtime."""
import ctypes
import os
from pathlib import Path
import sys
import traceback


def startup_message(error):
    # Omit exception messages, full paths, source lines and locals. They can
    # contain clipboard text or device data. Keep only the latest failure.
    kind = type(error).__name__
    message = f"启动失败（{kind}）。"
    if isinstance(error, ImportError):
        message += "请检查程序文件及 Microsoft Visual C++ 2015–2022 x64 运行库。"
    try:
        version = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
        log = Path(os.environ["LOCALAPPDATA"]) / "PicoForge" / "startup.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        frames = [f"{Path(frame.f_code.co_filename).name}:{line} {frame.f_code.co_name}"
                  for frame, line in traceback.walk_tb(error.__traceback__)]
        log.write_text("\n".join([f"VR LinkDesk {version}", kind, *frames]), encoding="utf-8")
    except (KeyError, OSError, UnicodeError):
        return message + "请将此提示和软件版本反馈给开发者。"
    return message + "\n请将以下诊断文件反馈给开发者：\n" + str(log)


def main():
    login_background = sys.argv[1:] == ["--login-start"]
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        import assistant
        if login_background:
            assistant.main(login_background=True)
        else:
            assistant.main()
    except Exception as error:
        message = startup_message(error)
        if not login_background:
            ctypes.windll.user32.MessageBoxW(None, message, "VR LinkDesk", 16)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

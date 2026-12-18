"""Windowed startup for the private embedded runtime."""
import ctypes

try:
    ctypes.windll.user32.SetProcessDPIAware()
    import assistant
    assistant.main()
except Exception as error:
    message = ("请安装 Microsoft Visual C++ 2015–2022 x64 运行库，再重新打开。"
               if isinstance(error, ImportError) else "启动失败，请确认已完整解压安装包。")
    ctypes.windll.user32.MessageBoxW(None, message, "PICO 无线调试", 16)

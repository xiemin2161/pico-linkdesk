# 安全与隐私

只在可信局域网使用。ADB TCP 5555 未加密。首次开启要求 USB 授权及 ro.adb.secure 为 1。厂商属性和序列号摘要用于减少误连，不能替代加密认证。结束后关闭无线调试。关闭会中断连接同一头显的其他调试客户端。

Mac 桌面版记录位于 ~/Library/Application Support/PICO LinkDesk/environment/pico-wireless.local，源码命令行记录位于 environment/pico-wireless.local，Windows 记录位于 %LOCALAPPDATA%\PicoForge\pico-wireless.local。文件包含序列号 SHA-256 摘要、局域网地址及型号。摘要仍可关联设备，请勿上传。ADB 自身的密钥和授权由 ADB 管理。

若需重置本机记录，先关闭无线调试并退出工具，将上述记录文件移到私有备份目录，再插线重新登记。此操作不会撤销头显已有的 USB 授权。若需撤销授权，请在头显开发者设置中操作。

反馈故障时只提供系统、版本、型号、脱敏后的错误及复现步骤。不要提供序列号、真实地址、调试密钥或完整配对文件。

## 更新检查

启动和手动检查时会向 GitHub 请求公开的最新正式版元数据。更新检查不上传头显序列号、配对记录或文件列表。安装包和 SHA-256 摘要来自同一个 GitHub 发布渠道，摘要用于核对文件完整性，不能替代独立的开发者签名。

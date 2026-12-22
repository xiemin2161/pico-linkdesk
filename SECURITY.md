# 安全与隐私

## 报告安全漏洞

请勿在公开 Issue、讨论或社交媒体发布漏洞复现步骤、利用代码或其他安全细节。GitHub 私密漏洞报告已启用，请使用[私密漏洞报告入口](https://github.com/xiemin2161/vr-linkdesk/security/advisories/new)，或在仓库的 Security and quality → Advisories 页面选择 Report a vulnerability。

请提供受影响版本、电脑系统或头显型号、影响范围和最小化复现说明。提交前清除设备序列号、真实局域网地址、ADB 密钥、完整配对记录及日志中的私人内容。漏洞处理期间请勿公开披露细节。

只在可信局域网使用。ADB TCP 5555 未加密。首次开启要求 USB 授权及 ro.adb.secure 为 1。厂商属性和序列号摘要用于减少误连，不能替代加密认证。结束后关闭无线调试。关闭会中断连接同一头显的其他调试客户端。

Mac 桌面版记录位于 ~/Library/Application Support/PICO LinkDesk/environment/pico-wireless.local，源码命令行记录位于 environment/pico-wireless.local，Windows 记录位于 %LOCALAPPDATA%\PicoForge\pico-wireless.local。文件包含序列号 SHA-256 摘要、局域网地址及型号。摘要仍可关联设备，请勿上传。ADB 自身的密钥和授权由 ADB 管理。

若需重置本机记录，先关闭无线调试并退出工具，将上述记录文件移到私有备份目录，再插线重新登记。此操作不会撤销头显已有的 USB 授权。若需撤销授权，请在头显开发者设置中操作。

反馈故障时只提供系统、版本、型号、脱敏后的错误及复现步骤。不要提供序列号、真实地址、调试密钥或完整配对文件。

## 更新检查

启动和手动检查时会向 GitHub 请求公开的最新正式版元数据。更新检查不上传头显序列号、配对记录或文件列表。安装包和 SHA-256 摘要来自同一个 GitHub 发布渠道，摘要用于核对文件完整性，不能替代独立的开发者签名。

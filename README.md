# VR LinkDesk

在 Mac 和 Windows 上连接 PICO 或 Quest 头显，安装应用、传输文件、清理存储空间。支持 PICO 网页投屏的头显还可以把画面传到电脑上，直接截图或录屏。

[下载安装](#下载-08310) · [设备兼容性](#设备兼容性) · [首次连接](#首次连接) · [常见问题](#常见问题) · [更新日志](CHANGELOG.md)

## 头显实时投屏

![Mac 实时投屏窗口中的 PICO Space Pro 画面与截图、录制工具栏](docs/screenshots/0.83.7/mac-cast.png)

在「其他功能」中点击「实时画面」，就能在 Mac 或 Windows 上查看支持 PICO 网页投屏的头显画面。使用窗口左下角的按钮保存截图或开始录制。[查看投屏步骤](#其他功能)

本文图片均为 Mac 客户端 0.83.3 连接 PICO Space Pro 时的实拍截图。后续版本的界面可能已有调整。

## 下载 0.83.10

头显助手为通用 APK，最低要求 Android 11（API 30）和 ARM64。使用桌面端时通常无需手动下载。

| 平台 | 安装包 |
| --- | --- |
| Mac（Apple Silicon，macOS 14 及以上） | [VR-LinkDesk-macOS-arm64-0.83.10.dmg](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.10/VR-LinkDesk-macOS-arm64-0.83.10.dmg) |
| Windows 10 / 11（x64） | [VR-LinkDesk-Windows-x64-0.83.10-Setup.exe](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.10/VR-LinkDesk-Windows-x64-0.83.10-Setup.exe) |
| 通用头显助手 | [VR-LinkDesk-PICO-arm64-0.83.10.apk](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.10/VR-LinkDesk-PICO-arm64-0.83.10.apk) |

查看 [0.83.10 发布页](https://github.com/xiemin2161/vr-linkdesk/releases/tag/v0.83.10)。电脑端通过 USB 连接后会检查内置头显助手，缺少时可按提示安装。

SHA-256：

- Mac DMG：da194128038b9781e9d89b84a1df0712d1d22e80080b3056b83e753389fe86f7
- Windows 安装包：b80035ac9a26dc7a8720d22b59bca3fcdc8ecb2352ebae1c0b55f05aaee38e9c
- 通用助手 APK：72d62ebfe6964e0305ae4efa096fa7fc0ffe880cc88838896f2901ec1a94b54a

Mac DMG 使用 Apple Development 签名，未经 Apple 公证。Gatekeeper 可能阻止它在未信任该开发证书的 Mac 上启动。请保持系统安全设置，不要绕过系统拦截。Windows 安装包未做代码签名；部分电脑可能需要安装头显 USB 驱动或 [VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe)。

[查看完整更新日志](CHANGELOG.md) · [下载 SHA-256 校验文件](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.10/SHA256SUMS.txt)

## 设备兼容性

| 设备 | 预期界面与验证范围 |
| --- | --- |
| PICO Space Pro | B3110 或 PICO Space Pro 且 API 36 及以上使用空间界面。空间入口有独立的设备与系统条件。 |
| PICO 4、4 Ultra、Neo3 | 普通界面。已模拟识别，安装、启动和配对待真机验证。 |
| Quest 2、3、3S、Pro | 普通界面。已模拟识别，需启用开发者模式并授权 USB 调试。尚未完成真机验证。 |
| PICO 4 Pro 及其他机型 | 满足系统和架构要求时默认使用普通界面，具体型号与功能待验证。 |

APK 已通过 API 30、32、34、36 的签名检查。设备策略、调试权限和厂商服务仍会影响实际可用功能。

普通助手的无线控制最低要求 Android API 30，不限定 B3110。实际使用需要安全设置权限及系统允许更改无线调试。支持安装普通助手不代表该设备已验证无线功能。PICO OS 6.4.0 的无线连接与唤醒仍待真机验证。

## 首次连接

![我的设备与无线调试详情](docs/screenshots/0.83.7/mac-device.png)

1. 在头显开启开发者模式和 USB 调试。Quest 用户可参考 [Meta 开发者模式指南](https://developers.meta.com/vr/documentation/android-apps/enable-developer-mode/)。
2. 用支持数据传输的 USB 线连接电脑，戴上头显，允许这台电脑进行调试。在「我的设备」确认型号和 USB 调试状态。
3. 按提示打开头显助手，在头显里确认电脑配对。需要无线连接时，让两台设备接入同一可信局域网，在「Wi-Fi 无线调试」中连接。
4. 等到「Wi-Fi 无线调试」显示「已连接」后再拔线。「已配对」表示电脑已获配对确认，Wi-Fi 是否连通要单独看。

**重启后如何免插线？** 在系统允许无线调试的设备上，首次通过 USB 完成授权和配对，在电脑端设置无线连接，并在头显系统弹窗中确认当前 Wi-Fi 的调试授权。随后在头显助手中开启「自动开启无线调试」。保留授权和配对信息，重启后打开助手，保持电脑客户端运行。如果没有自动连上，回到「我的设备」点击连接。

**助手在线但 USB 和 Wi-Fi 调试都断开？** 先确认两端在同一可信网络，并在「我的设备」重试无线连接。仍无法连接时，用数据线接入已配对头显，唤醒并允许 USB 调试，保持连接等待电脑核验配对和恢复权限。若提示助手来源或版本无法核验，请在电脑端重新设置无线自动重连。看到 Wi-Fi 无线调试已连接后再拔线。

点击 Mac 菜单栏或右键点击 Windows 托盘的头显图标，可以查看电量、存储和四项连接状态。USB 或 Wi-Fi 任一接通时图标为绿色，两者都未连接时为红色。

## 应用管理

把 APK、ZIP 或解压后的文件夹拖进安装区。有 OBB 数据包时，把 APK 和配套文件夹一起拖入。需要保留原始签名时，勾选「原包安装（仅下一批）」。

![应用安装区](docs/screenshots/0.83.7/mac-install.png)

符合条件的 ARM64 标准 OpenXR 包可自动适配。涉及第三方运行库、登录或特定外设的应用，安装完成后仍需检查运行情况。卸载前请核对包名并备份存档。

![Mac 应用管理中的已安装应用与占用空间](docs/screenshots/0.83.7/mac-apps.png)

## 文件管理

先在头显中选好目标目录，再从电脑拖入文件或文件夹。点击文件右侧的操作按钮可以下载、复制或移动文件。整个文件夹可打包成 ZIP 下载。

![头显文件列表](docs/screenshots/0.83.7/mac-files.png)

## 空间管理

先在「文件保护」中检查需要保留的文件和目录，再回到「清理」开始扫描。确认清理范围和文件列表后再执行，重要数据请先下载备份。

![空间扫描与文件保护入口](docs/screenshots/0.83.7/mac-space.png)

## 其他功能

![二维码、双向剪贴板、截图和投屏](docs/screenshots/0.83.7/mac-tools.png)

- **实时画面**　打开头显的 PICO 网页投屏，让电脑和头显接入同一局域网。客户端可以使用已核验的地址，也可手动输入头显显示的投屏地址。头显弹出确认时选择允许。视频中断可点击重试。
- **截图与录屏**　在实时画面窗口保存 PNG 截图或 MP4 视频。单次录屏最长 3 分钟。清除本机文件会移到回收站或废纸篓，清除头显文件则会永久删除对应内容。
- **二维码与剪贴板**　先在头显中显示二维码，再点击「显示二维码」。双向剪贴板可以传递文本，Mac 还可以发送图片到头显。

## 操作日志

按功能分类后，再选「成功」或「失败」缩小范围。右上角「清空日志」会清除所有分类已结束的本机记录，包括被筛选隐藏的条目。进行中的任务和确认期间新增的记录会保留。

![操作日志与结果筛选](docs/screenshots/0.83.7/mac-logs.png)

## 设置

**更新客户端**　Mac 检测到新版时，点击绿色版本标签旁的圆形箭头，外圈会显示下载进度。下载失败时可在「操作日志」查看原因。

从 0.83.7 起，Mac 和 Windows 会在本机保留下载进度。断网或重启后，再次点击更新即可续传同一个安装包。如果服务器不支持续传，客户端会重新下载。早于 0.83.7 的版本升级时仍使用旧的下载方式，遇到问题可直接使用本页顶部的安装包。

在左下角打开「设置」，可检查版本、设置开机启动和关闭窗口后的行为。Mac 还提供输入设备锁定与收音保护，查看输入电平需要麦克风权限。

![客户端设置](docs/screenshots/0.83.7/mac-settings.png)

## 常见问题

**PICO 4 Ultra 提示要求 API 35？** 请确认下载的是 0.83.10 通用助手。旧版空间包要求 API 35，新版最低要求 API 30。若仍被拒绝，请在 [Issue #2](https://github.com/xiemin2161/vr-linkdesk/issues/2) 提供系统版本和脱敏后的报错。

**电脑看不到头显？** 先确认数据线支持传输，再检查头显内是否授权 USB 调试。排查时只连接一台头显。

**配对成功却无法投屏？** 配对、ADB 调试与网页投屏是独立功能。先确认头显支持 PICO 网页投屏，然后核对投屏地址和局域网连接。Quest 无法使用此入口。

## 反馈与许可

QQ 交流群 **1138840046** · [使用与排障](docs/使用与排障.md) · [提交问题](https://github.com/xiemin2161/vr-linkdesk/issues)

请附电脑系统、客户端版本、头显型号、固件版本、复现步骤和错误提示。请遮挡序列号、局域网地址、调试密钥和配对记录。

项目有权授权的原创源码采用 [Apache-2.0](LICENSE)。第三方依赖和素材按各自许可使用。

[开发与构建](docs/开发与构建.md) · [安全与隐私](SECURITY.md) · [第三方声明](NOTICE.md)

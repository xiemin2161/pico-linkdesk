# VR LinkDesk

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

> [!TIP]
> **头显重启后，无需重新插 USB 数据线**
>
> 以下自动无线调试流程适用于 PICO Space Pro OS 6.3.1。首次用 USB 完成调试授权、电脑配对和无线设置后，在头显打开「VR LinkDesk 头显助手」并保持「自动开启无线调试」开启。配对信息和授权仍保留时，重启后手动打开头显助手，无需再插 USB 或手动开启无线调试；电脑与头显处于同一局域网、电脑客户端已打开时，头显可通过 Wi-Fi 连接。若没有自动连上，在电脑端「我的设备」点 Wi-Fi 连接即可。首次配对仍需 USB。

VR LinkDesk 是用于 Mac 和 Windows 的 PICO / Quest 头显管理工具，提供 USB 和 Wi-Fi 调试连接、应用安装、文件传输、空间清理及头显助手功能。

本仓库原创源码中由项目有权授权的部分按 [Apache-2.0](LICENSE) 许可；第三方代码、依赖和素材仍按各自许可处理，见 [NOTICE.md](NOTICE.md)。

[自动无线调试](#首次配对与无线调试) · [读取头显二维码与双向剪贴板](#二维码剪贴板与录屏)

## 下载 0.83.3

| 平台 | 安装包 |
| --- | --- |
| Mac（Apple Silicon，macOS 14 及以上） | [VR-LinkDesk-macOS-arm64-0.83.3.dmg](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.3/VR-LinkDesk-macOS-arm64-0.83.3.dmg) |
| Windows 10 / 11（x64） | [VR-LinkDesk-Windows-x64-0.83.3-Setup.exe](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.3/VR-LinkDesk-Windows-x64-0.83.3-Setup.exe) |
| PICO 空间版头显助手 | [VR-LinkDesk-PICO-arm64-0.83.3.apk](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.3/VR-LinkDesk-PICO-arm64-0.83.3.apk) |

也可查看 [0.83.3 发布页](https://github.com/xiemin2161/vr-linkdesk/releases/tag/v0.83.3)。电脑端通过 USB 连接后会检查内置头显助手，缺少时自动安装；APK 通常不用手动下载。

SHA-256：

- Mac DMG：9c4e1ba654979966470e0861c0e56c07c1795edf76af4711f4f8df869d674c1d
- Windows 安装包：416421469a0da9c7976621af26194ab8669df3021ea0bc2aa9a13beabbc8d05a
- PICO 助手 APK：ba9327c41028144cfc15df865f106664effc4af60951c5b5f588c29be5a7c424

0.83.3 Mac DMG 使用 Apple Development 签名，不是 Developer ID 签名，也未经 Apple 公证。Gatekeeper 可能阻止它在未信任该开发证书的 Mac 上启动；此包用于获授权的开发验证环境。请保持 macOS 安全设置，不要绕过系统拦截。Windows 安装包未做代码签名；部分电脑可能需要安装头显 USB 驱动或 [VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe)。

[查看完整更新日志](CHANGELOG.md) · [下载 SHA-256 校验文件](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.83.3/SHA256SUMS.txt)

以下 Windows 设备页使用模拟设备数据。Mac 截图取自 0.72.1，部分布局和名称已有调整。

## 首次配对与无线调试

1. 头显开启开发者模式和 USB 调试。电脑与头显接入同一可信局域网，用支持数据传输的 USB 线连接。
2. 在头显内允许这台电脑调试。电脑端打开「我的设备」，确认识别到目标头显。
3. 按电脑端提示安装或打开头显助手，在助手里完成配对并设置自动开启无线调试。按头显上的系统提示授权设置并确认电脑。
4. 等电脑端显示「无线已连接」后再拔 USB。仅显示“已配对”不代表 Wi-Fi 调试已经连通。
5. 头显重启后手动打开头显助手。若状态显示「未开启」，点「立即开启」。保持电脑客户端打开；自动连接有延迟时，在「我的设备」的「Wi-Fi 无线调试」处手动连接。

自动开启无线调试适用于 PICO Space Pro OS 6.3.1。头显助手不会自行随头显开机启动。其他头显的无线调试方式取决于型号和系统。无线 ADB 流量未加密，请只在可信局域网使用，不要将调试端口暴露到公网。更多步骤见[使用与排障](docs/使用与排障.md)。

## 设备连接

启动后默认打开「我的设备」。顶部显示头显型号、连接方式、电量和存储空间，「应用管理」也会显示同一组信息。点击 Mac 菜单栏或右键点击 Windows 托盘中的头显图标即可查看设备摘要。USB 或 Wi-Fi 任一接通时图标为绿色，均未连接时为红色。

![Windows 无线调试详情](docs/screenshots/0.83.3/windows-device.png)

「我的设备」分别显示 USB 调试、电脑与头显配对、Wi-Fi 无线调试和头显助手连接状态。USB 与 Wi-Fi 同时可用时优先使用 USB；拔线后可切换到已核验的 Wi-Fi 连接。多台电脑可分别配对，头显助手中可以查看并管理每台电脑的状态。

支持的 PICO 系统可启用「保持头显唤醒」，方便摘下头显后继续调试。此功能会更改头显自动息屏设置并增加耗电；完成后从电脑关闭开关以恢复原设置。

![Mac 设备连接与状态](docs/screenshots/0.72.1/mac-device.png)

## 应用安装与卸载

「应用管理 → 安装」接受 APK、ZIP 或应用文件夹，可将多个应用排队安装，并自动匹配同一应用的 OBB 资源。带资源包的游戏可把 APK 和配套文件夹放在一起，整体拖入安装区。

「原包安装（仅下一批）」会保留原始 APK 和签名，跳过平台转换，仍会匹配 OBB。安装 Quest 应用时，符合条件的 ARM64 标准 OpenXR 包可由工具自动适配；其他需要转换的应用，请先在独立的 overport 中完成转换。适配或安装成功不保证应用的第三方运行库、登录和外设功能兼容。

「应用管理 → 卸载」可搜索、排序和查看应用占用空间。卸载会删除应用及其本地数据，操作前请备份存档并核对包名。

![Mac 应用安装页](docs/screenshots/0.72.1/mac-install.png)

![Mac 应用卸载页](docs/screenshots/0.72.1/mac-uninstall.png)

## 文件传输

「文件管理」可浏览头显内部存储和系统实际枚举到的其他可写存储。打开目标目录后，拖入电脑上的文件或文件夹即可上传；也可选择文件上传。头显中的文件可下载或预览，文件夹可打包为 ZIP 下载。支持新建文件夹、复制和移动。删除前会确认目标；非空文件夹不能直接删除。

头显助手提供「VR LinkDesk 文件夹」作为电脑与头显之间的共享位置。传输完成后列表会刷新；若未更新，可手动刷新。

![Mac 文件管理页](docs/screenshots/0.72.1/mac-files.png)

## 空间管理与文件保护

空间管理可扫描并清理系统允许处理的缓存和工具临时文件，也提供清理明细、回收站与深度清理入口。深度清理会在头显打开系统页面，由你确认操作；请核对应用，只清除缓存，不要清除数据。

文件保护可按路径锁定内部存储中的文件或文件夹，避免它们进入 VR LinkDesk 的清理范围。保护文件夹也会保护其下内容；这不阻止你在文件管理中主动删除文件。

![Mac 空间管理页](docs/screenshots/0.72.1/mac-space.png)

![Mac 文件保护页](docs/screenshots/0.72.1/mac-protection.png)

## 二维码、剪贴板与录屏

Mac 和 Windows 均支持查看头显实时画面、截图和录屏。在「其他功能」中打开「截图、录屏与投屏」，点击「实时画面」。

- Windows 通过 USB 或 Wi-Fi 调试连接（ADB）获取画面，请保持头显连接并唤醒。
- Mac 使用 PICO 网页投屏。使用已认证的头显助手地址或手动输入投屏地址后，可在电脑上保存 PNG 截图和 MP4 录屏。退出实时画面时会先保存录屏，再尝试结束投屏。

「其他功能」中的二维码入口会读取并显示头显当前画面里的二维码。请先在头显上打开并展示二维码，再在电脑端开始读取；电脑端不会从本地图片生成二维码。

双向剪贴板可在头显和电脑之间传递文本。Mac 还支持发送图片到头显，头显会保留图片副本。该页也能查看头显截图和录屏；录屏时长上限为 3 分钟。清除电脑文件会将本工具文件移入废纸篓，清除头显截图或录屏则会永久删除匹配到的 PICO 系统文件，请在确认前核对位置和数量。

![Mac 二维码与剪贴板入口](docs/screenshots/0.72.1/mac-clipboard.png)

## 操作日志与设置

在「操作日志」中，可按分类和「全部结果」「成功」「失败」组合筛选。右上角的「清空日志」会清除所有分类中已结束的本机记录，即使当前只查看某一类。进行中的任务和确认期间新增的记录会保留。

设置提供版本检查、开机启动、关闭窗口后的运行方式以及平台相关的权限和依赖信息。无线连接操作位于「我的设备」的 Wi-Fi 行，展开后可查看并复制无线地址、查看地址来源、设置自动重连。连接状态下的「断开连接」只断开本机 Wi-Fi；「关闭无线调试」会关闭自动重连，系统配对的头显仍需在头显开发者设置中关闭无线调试。

![Mac 设置页](docs/screenshots/0.72.1/mac-settings.png)

<details>
<summary>Mac 麦克风设置与收音保护</summary>

Mac 可选择系统输入设备、设为默认输入并锁定所选设备；允许麦克风访问后可查看输入电平，VR LinkDesk 不保存声音。

0.69.19 增加持续电平和采样状态检查，可区分设备断开、采样停更与单纯安静。低电平或安静本身不会触发重连。确认静音由 PICO 互联引起并已解除后，只有同一魔杖转发仍在运行、电脑接收开启且输入设备就绪时才尝试重连。手动关闭的接收和手动静音会保留。

![Mac 收音保护与输入状态](docs/screenshots/0.72.1/mac-tools.png)

</details>

## 兼容与反馈

QQ 交流群：1138840046

VR LinkDesk 支持允许 ADB 调试的 PICO 和 Quest 头显；可用功能取决于型号、固件和权限。头显助手自动开启无线调试目前适用于 PICO Space Pro OS 6.3.1。

遇到问题请先查看[使用与排障](docs/使用与排障.md)。提交 [GitHub Issue](https://github.com/xiemin2161/vr-linkdesk/issues) 时，请附电脑系统、软件版本、头显型号、操作步骤和脱敏后的错误提示；不要公开设备序列号、局域网地址、调试密钥或配对记录。

[更新日志](CHANGELOG.md) · [开发与构建](docs/开发与构建.md) · [安全与隐私](SECURITY.md) · [第三方素材与依赖](NOTICE.md) · [项目主页](https://github.com/xiemin2161/vr-linkdesk)

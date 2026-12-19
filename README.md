# VR LinkDesk

**用 Wi-Fi 调试 VR 头显，把唯一的 USB-C 接口留给充电器。**

我用 PICO Space Pro 开发时，头显只有一个 USB-C 接口。插线调试占用了充电口，电脑供电又跟不上头显的耗电，开发到一半就得停下来充电。VR LinkDesk 可以先通过 USB 授权，再切换到 Wi-Fi 调试。看到「无线已连接」后，就能拔掉数据线，接上充电器继续开发。实际充电速度取决于电源、线材和头显负载。

## 下载 VR LinkDesk 0.24.0

| 适用系统 | 官方安装包 | 安装方法 |
| --- | --- | --- |
| macOS 14 及以上，Apple 芯片 | [下载 Mac 版 DMG](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.24.0/VR-LinkDesk-macOS-arm64-0.24.0.dmg) | 双击打开，拖入「应用程序」 |
| Windows 10 / 11，x64 | [下载 Windows 安装向导](https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.24.0/VR-LinkDesk-Windows-x64-0.24.0-Setup.exe) | 双击 Setup.exe，按向导安装 |

[最新正式版](https://github.com/xiemin2161/vr-linkdesk/releases/latest) · [本版说明和 SHA-256](https://github.com/xiemin2161/vr-linkdesk/releases/tag/v0.24.0) · [更新日志](CHANGELOG.md) · [项目主页](https://github.com/xiemin2161/vr-linkdesk)

两个安装包均内置 Python 和 ADB。Mac 版使用临时签名，未经 Apple 公证。Windows 版未做代码签名，可能需要安装 [VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe) 和头显 USB 驱动。请从本项目的 GitHub Releases 下载。

## 第一次连接

1. 在头显开启开发者模式和 USB 调试。用数据线连接电脑，戴上头显确认授权。
2. 打开「我的设备」。只需有线操作时选「USB 有线」。需要边充边调试时，让电脑和头显接入同一可信局域网，选「Wi-Fi 无线」并开启无线调试。
3. 确认「无线已连接」后再拔线。头显重启或网络变化后，可能需要重新插线。
4. 「断开连接」只影响当前电脑。「关闭无线调试」会影响所有使用该头显无线调试的客户端。

**请勿将 ADB 端口暴露到公网。** 无线 ADB TCP 调试流量未加密。支持符合连接条件的 PICO 和 Quest，具体权限由固件决定。工具不提供画面串流或投屏。

## 管理应用、文件和存储

| 模块 | 可以做什么 |
| --- | --- |
| 我的设备 | 切换 USB 和 Wi-Fi，自动查找本机 ADB 服务，核对头显身份 |
| 应用管理 → 安装 | 拖入可信 APK、ZIP 或解压文件夹，识别 APK 和配套 OBB，查看安装队列 |
| 应用管理 → 卸载 | 按占用排序、搜索应用、诊断启动问题，确认后卸载。卸载可能删除本地数据 |
| 文件管理 | 切换列表和缩略图，拖放上传或移动，下载、预览图片和视频 |
| 空间管理 → 清理 | 扫描可处理的缓存和已核实的工具残留，点击清理后显示复核结果 |
| 空间管理 → 深度清理 | 按应用缓存排序，打开头显系统存储页，返回电脑刷新复测 |

深度清理只打开系统页面。请核对目标应用，**只点「清除缓存」，不要点「清除数据」**。缓存可能含离线内容，不确定时请保留。普通清理和深度清理的估算可能重叠。

## 检查更新

从 0.23.0 起，启动时会在后台检查本仓库的 GitHub 最新正式版，也可以在「设置」中手动检查。在 0.24.0 中，点击版本号后的环形箭头即可检测。发现新版时会显示绿色「有新版本」标签，点击向上箭头即可下载。工具核对安装包名称、大小和 SHA-256，校验失败会停止更新。Mac 更新后需手动重新打开，无法自动替换时按提示拖动安装。Windows 会打开安装向导。低于 0.23.0 的用户请先从上方链接手动升级一次。

## 应用兼容性

部分标准 OpenXR 应用可调整启动入口和声明。不同平台的专用运行库、授权和服务可能不兼容，安装成功不代表可以运行。仅处理你有权安装或修改的应用。

overport 是由 ovrport 团队独立开发的可选工具。VR LinkDesk 没有内置其引擎或运行库。需要外部转换时，由用户手动完成，工具可识别输出 APK 并匹配原有数据包。[overport 官方下载](https://github.com/ovrport/app/releases/latest) · [项目与许可](https://github.com/ovrport/app) · [操作步骤](docs/使用与排障.md#转换结果自动安装)

## 更多资料

[使用与排障](docs/使用与排障.md) · [开发与构建](docs/开发与构建.md) · [安全与隐私](SECURITY.md) · [第三方素材与依赖](NOTICE.md)

本项目为独立工具，原名 PICO LinkDesk。没有逐台验证所有头显。Windows 版已做离线测试和安装包结构检查，尚未在 Windows 真机完成安装验收。

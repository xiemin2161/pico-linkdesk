# PICO LinkDesk

**让电脑通过 Wi-Fi 调试，让头显的 USB-C 接口留给充电器。**

## 下载 0.7.9

| 系统 | 直接下载 | 安装方法 |
| --- | --- | --- |
| macOS 14 或更高版本，Apple 芯片 | [下载 Mac 版 DMG](https://github.com/xiemin2161/pico-linkdesk/releases/download/v0.7.9/PICO-LinkDesk-macOS-arm64-0.7.9.dmg) | 双击 DMG，把左侧应用图标拖到右侧「应用程序」快捷方式，完成后推出磁盘映像 |
| Windows 10/11 x64 | [下载 Windows 安装程序](https://github.com/xiemin2161/pico-linkdesk/releases/download/v0.7.9/PICO-LinkDesk-Windows-x64-0.7.9-Setup.exe) | 双击 Setup.exe，按向导选择快捷方式和安装位置，点击「安装」 |

[发行说明与 SHA-256 校验值](https://github.com/xiemin2161/pico-linkdesk/releases/tag/v0.7.9) · 两个版本均已内置 Python 和 ADB，无需下载源码。Mac 版使用临时签名，未经 Apple 公证。Windows 版未做代码签名，系统可能提示无法验证开发者。

## 为什么做这个工具

我用 PICO Space Pro 开发时，遇到了一个很实际的问题。头显只有一个 USB-C 接口，插上连接电脑的调试线，就没法同时接上充电器。长时间调试时，电脑 USB 口的供电跟不上头显的耗电，电量越用越少，最后只能中断调试，等头显充电。

我做了 PICO LinkDesk，让调试和供电可以同时进行。首次连接时，先用 USB 数据线完成授权。工具会自动读取头显的 Wi-Fi 地址，开启无线 ADB 并核对设备身份。**看到「无线已连接」后，就可以拔掉电脑数据线，把充电器直接插到头显上。** 电脑继续通过 Wi-Fi 调试，头显同时由充电器供电，长时间开发也不必频繁停下来换线。

PICO LinkDesk 支持 macOS 和 Windows。实际充电速度取决于充电器、线材和头显负载。重启头显或更换网络后，可能需要重新插线开启无线调试。

[使用与排障](docs/使用与排障.md) · [开发与构建](docs/开发与构建.md) · [更新日志](CHANGELOG.md) · [安全与隐私](SECURITY.md) · [第三方素材](NOTICE.md)

<img src="tools/wireless/images/space-pro.png" width="220" alt="PICO Space Pro 正面图">

## 快速开始

1. 让电脑和头显接入同一可信局域网。启用头显开发者模式和 USB 调试，用数据线连接一台头显，在头显内允许调试。
2. Windows 用户安装后从开始菜单打开「PICO 无线调试」。Mac 用户从「应用程序」打开「PICO无线调试.app」。源码仓库不包含预编译包。
3. 核对型号和地址，点击「开启并连接」或「无线连接」。看到「无线已连接」后拔线。
4. 临时退出用「断开连接」。结束调试用「关闭无线调试」，此操作会影响头显上的其他无线调试会话。

## 多个调试工具同时运行

电脑上可能同时运行多个 ADB 服务。LinkDesk 每次刷新都会重新查找当前用户的本机服务，分别核对 USB 和无线连接，不需要手填电脑端口。Windows 通过系统自带的 PowerShell 在后台查询。若系统策略禁止查询，会回退到默认 ADB 服务。

## 兼容范围

| 项目 | 支持条件 |
| --- | --- |
| macOS | Apple 芯片，macOS 14 及以上，内置 Python 和 Android 调试桥 |
| Windows | Windows 10/11 x64 安装包，内含 Python、wxPython 和 ADB，可能需要 VC++ x64 运行库及 USB 驱动 |
| 头显 | 可识别的 PICO 厂商或品牌，支持 USB 授权、序列号读取、wlan0 私网 IPv4、启用身份验证的 ADB TCP 5555 |
| 产品图 | Space Pro、PICO 4、PICO 4 Ultra 有匹配素材。未知型号显示设备上报的名称和占位图 |

本工具不提供画面串流、投屏或自动安装游戏。没有逐台验证所有 PICO 设备。Windows 安装包已经过结构检查，尚未在 Windows 真机验证。请以 [VERSION](VERSION) 和 [更新日志](CHANGELOG.md) 区分源码及历史安装包。

**仅在可信网络使用。** ADB TCP 调试流量未加密。不要把端口映射到公网。

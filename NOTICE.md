# 第三方素材与依赖

VR LinkDesk 是独立项目，与 PICO 官方没有隶属关系。除另有说明外，项目自有源代码按仓库根目录的 [Apache License 2.0](LICENSE) 提供。该许可不覆盖第三方软件、图片、图标、商标、产品名称或 SDK；本文件只记录来源和已核对的许可，不替第三方权利人授予许可。

## v0.69.19 发行组件核对

仓库发布页列出 Mac DMG、Windows x64 安装包和 PICO ARM64 APK。下表区分构建脚本或本地暂存包中已核实的内容与具体公开发行件尚未验证的部分。Android SDK 许可协议限制分发 SDK 本身；其中采用开源许可的组件按各自许可执行，不能据此把整个 SDK 当成可再分发包。[Android SDK 许可协议](https://developer.android.com/studio/terms)

| 组件 | 已核实内容 | 许可与发行备注 |
| --- | --- | --- |
| Windows x64 | v0.69.19 构建暂存包包含 Temurin JRE 17.0.21.1+2、Python 3.12.10 嵌入包、wxPython 4.2.3，以及 Google Platform-Tools 37.0.3 的 `adb.exe`、配套 DLL、`NOTICE.txt` 和 `source.properties`。构建脚本对下载档案做 SHA-256 校验。Zig 0.13.0 仅用于编译启动器，没有放进应用运行包。 | Python 的 PSF License Version 2、wxPython 的 wxWindows Library Licence 3.1、Temurin 的 GPLv2 with Classpath Exception，以及各自随包附带的其他许可文本保留在暂存运行目录中。Platform-Tools `NOTICE.txt` 含 Apache License 2.0 文本。最终 Setup.exe 未在本次核对中解包，不能将暂存目录检查表述为最终安装器的独立解包审计。 |
| macOS | 当前源码构建脚本复制 Python 3.12.15、配置的 Android SDK 中的 ADB 和 `NOTICE.txt`，并从本机 `JAVA_HOME` 通过 `jlink` 生成 Java 17 运行时。 | 当前构建脚本要求指定的 Apple Development 或 Developer ID 签名，明确禁止 ad-hoc 签名；因此无法用该脚本重现公开的 v0.69.19 ad-hoc DMG。公开 DMG 未在本次核对中解包，不能确认它的完整文件清单、ADB 修订号或 Java 补丁版本。源码构建路径不是该发行件的完整清单证明。 |
| PICO ARM64 APK | 已打开 v0.69.19 APK 清单。它包含 PICO Spatial SDK 6.3.4 相关包名标记、AndroidX 组件及其部分 `META-INF` 许可文本，也包含 Lucide、Feather 和 Bootstrap Icons 的许可文本。 | 仓库引用 PICO Spatial SDK BOM 6.3.4，但 BOM 元数据和 APK 中均未找到该 SDK 的许可文本或独立再分发条款。PICO 官方示例源代码采用 Apache-2.0 不能证明 SDK 二进制也采用该许可。SDK 及 APK 的完整传递依赖许可清单尚未生成。 |
| Android 构建组件 | 构建使用 Android Build Tools 36.0.0。`catalog.sh` 从 `apksigner.jar` 只提取 `com.android.apksig` 类，随 `linkdesk.jar` 使用，并复制 Build Tools `NOTICE.txt`。 | 整套 Android SDK/Build Tools 不随安装包分发；随应用提供的组件仍按其各自许可和附带通知执行。 |

Python 的许可与许可栈见 [Python 3.12 许可说明](https://docs.python.org/3.12/license.html)。wxPython 官方说明其采用 wxWindows Library Licence，二进制分发例外及完整条款见 [wxPython License](https://wxpython.org/pages/license/index.html)。Eclipse Temurin 官方说明其二进制采用 GPLv2 with Classpath Exception，仍须保留下载包附带许可文件，见 [Adoptium FAQ](https://adoptium.net/docs/faq/)。

## 品牌、图片及图标

- `tools/wireless/images/space-pro.png` 的项目来源记录为 PICO 互联 20.6.7；`four.png`、`ultra.png` 记录为 PICO 官网产品导航资源 `pico4-0211`、`pico4-ultra-0211`。`auto-wireless-debug.png` 是 PICO 界面截图，但仓库没有记录其拍摄来源和再分发授权。
- Mac、Windows 构建会复制 `tools/wireless/images/`，并从 `tools/wireless/companion/spatial/src/main/res/drawable/icon_3d_layer_1.png` 和 `icon_3d_layer_2.png` 生成桌面图标。上述图片与图标图层的来源可以部分追溯，但仓库没有提供能证明向公众再分发的许可文件；它们不属于本项目 Apache-2.0 授权范围。
- PICO 的文字、Logo、产品图像和其他品牌标识属于各自权利人。PICO 中国大陆最终用户协议说明 PICO 内容的权利归属，并限制未经许可使用其标识；PICO 开发者内容审核规则要求开发者拥有应用内容权利或取得权利人授权。[PICO 最终用户许可协议和使用条款](https://www.picoxr.com/cn/terms/user_terms.html)、[PICO 开发者内容审核规范](https://developer.picoxr.com/document/distribute/content-review-for-mainland-china/)。本仓库没有找到涵盖上述图片或商标公开再分发的书面授权，因此仅注明来源不等于已获授权；发布者须另行取得授权或替换相关素材。
- overport 转换引擎由 [ovrport 项目](https://github.com/ovrport/app) 独立开发；当前版本未内置或调用其引擎及运行库。

## Lucide link-broken, link, power

https://lucide.dev/icons/link-broken

ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

---

The following Lucide icons are derived from the Feather project:

airplay, alert-circle, alert-octagon, alert-triangle, aperture, arrow-down-circle, arrow-down-left, arrow-down-right, arrow-down, arrow-left-circle, arrow-left, arrow-right-circle, arrow-right, arrow-up-circle, arrow-up-left, arrow-up-right, arrow-up, at-sign, calendar, cast, check, chevron-down, chevron-left, chevron-right, chevron-up, chevrons-down, chevrons-left, chevrons-right, chevrons-up, circle, clipboard, clock, code, columns, command, compass, corner-down-left, corner-down-right, corner-left-down, corner-left-up, corner-right-down, corner-right-up, corner-up-left, corner-up-right, crosshair, database, divide-circle, divide-square, dollar-sign, download, external-link, feather, frown, hash, headphones, help-circle, info, italic, key, layout, life-buoy, link-2, link, loader, lock, log-in, log-out, maximize, meh, minimize, minimize-2, minus-circle, minus-square, minus, monitor, moon, more-horizontal, more-vertical, move, music, navigation-2, navigation, octagon, pause-circle, percent, plus-circle, plus-square, plus, power, radio, rss, search, server, share, shopping-bag, sidebar, smartphone, smile, square, table-2, tablet, target, terminal, trash-2, trash, triangle, tv, type, upload, x-circle, x-octagon, x-square, x, zoom-in, zoom-out

The MIT License (MIT) (for the icons listed above)

Copyright (c) 2013-present Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Bootstrap Icons 1.13.1

Windows and Apple glyphs adapted from https://github.com/twbs/icons/tree/v1.13.1/icons for platform identification. MIT license included in the headset app.

The MIT License (MIT)

Copyright (c) 2019-2024 The Bootstrap Authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

## Windows 二维码识别（0.79.2 起）

Windows 客户端使用 [ZXing-C++ 2.3.0](https://github.com/zxing-cpp/zxing-cpp/tree/v2.3.0) 在本机识别二维码。随包保留组件元数据与 Apache License 2.0 文本。

# 第三方组件与许可声明

本项目的原创源代码以 GNU Affero General Public License v3.0 or later 发布（见根目录 `LICENSE`）。发布用的 Windows ZIP 还含以下开源组件；它们不是本项目提供的担保，各自保留原版权与许可。

| 组件 | 用途 | 许可 / 归属 |
| --- | --- | --- |
| CPython 3.14.x | 打包运行时 | Python Software Foundation License Version 2；全文随包 `licenses/Python-LICENSE.txt` |
| Tcl/Tk 9.x | Tk 窗口与显示库 | Tcl/Tk License Terms；全文见 `licenses/TclTk-license.html` 或 https://www.tcl-lang.org/software/tcltk/license.html |
| PyYAML 6.0.x | 读取 DSH 的 `.credentials.yaml`（只为本地 Key 指纹） | MIT；全文见 `licenses/PyYAML-LICENSE.txt`，版权归 Ingy döt Net、Kirill Simonov 及贡献者 |
| PyInstaller 6.x（含编译后的 bootloader） | 将 Python 程序打成 Windows 可执行包 | GPL-2.0-or-later，附 Bootloader Exception；全文见 `licenses/PyInstaller-COPYING.txt`。该例外允许把构建出的程序按本项目许可证分发 |
| pyinstaller-hooks-contrib | PyInstaller 构建钩子（构建期） | 全文见 `licenses/pyinstaller-hooks-contrib-LICENSE.txt` |

打包的 Tcl/Tk、OpenSSL、SQLite 等 CPython 自带库还适用各自随附的许可条款；完整名单以 CPython 的 `LICENSE.txt` 及其分发目录内的许可文件为准。若再分发 ZIP，请保留本文件、根 `LICENSE` 与 `licenses/` 目录。

PyInstaller 的 bootloader 例外不是把主项目改成闭源或排除 AGPL；本项目的整体许可仍是 AGPL-3.0-or-later。

“DeepSeek”名称和标识归其权利人所有。本项目只说明兼容的 API 和模型，未使用官方 Logo，也不代表深度求索的推荐、认证或合作；本项目与 DSH 项目、AstrBot 项目也无隶属或官方背书关系。

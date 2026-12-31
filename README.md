# Every token sidecar GUI

**EveryToken Sidecar GUI — a Windows desktop app that shows DSH and QQ (AstrBot) DeepSeek token usage and estimated cost side by side in one window.**

**EveryToken Sidecar GUI —— Windows 桌面图形程序：在同一个窗口里并排查看 DSH 与 QQ（AstrBot）两侧的 DeepSeek Token 用量和估算花费。**

**Every token. Every turn. One readable row.**

给 DeepSeek 用户的一本本地 Token 逐轮账本：图形界面、旁路采集、不改你的请求。

**v0.2.0 预览版，仅支持 Windows x64。** 本项目不是 DeepSeek 官方产品，与深度求索没有隶属、合作或背书关系；“DeepSeek”仅用于说明兼容的 API 与模型。

> 同一个轻量小程序同时查看 QQ 与 DSH 两侧的 Token 和估算花费，各填各的 Key，不再来回切换页面。

## 它能做什么

- **图形化**：Windows 桌面程序（Tk），打开就是窗口；不用浏览器、不用命令行。
- **每一笔**：一次用户可见的回复算一轮。同一轮里的多次模型调用合并成一行，不是简单按 HTTP 请求计数。
- **旁路**：不设代理、不换 api_base、不装根证书、不改请求、不改回复。停止记录或关掉窗口，DSH 和 QQ 照常聊天。
- **两侧各填各的 Key**：DSH 侧、QQ（AstrBot）侧各有一个 API Key 输入框；至少填一侧才能开始。每侧只显示与该侧 Key 指纹匹配的轮次，不把 Key 原文写进账本或导出文件。
- **一个窗口看两侧**：DSH 与 QQ 的轮次按时间列在同一张画布里，顶部有两侧合计和各自的轮数、Token、估算花费；不再需要来回切两个页面。
- **所见即所导**：画布只显示当前场次、已填 Key 对应侧的轮次；CSV / JSON 只导出画布当前可见的内容。
- **看得懂**：每行有时间、来源、模型、未命中输入、命中输入、输出、总 Token、命中率、估算人民币。

支持的来源：

| 来源 | 采集方式 | 需要另装东西吗 |
| --- | --- | --- |
| DSH（DeepSeek Harness） | 只读 `~/.dsh/sessions` 下的会话日志，按轮统计 usage | 不用装 DSH 插件 |
| AstrBot（QQ） | 在 AstrBot 进程内旁挂用量调用的只读观察插件 | 需要另装独立的 AstrBot 插件包（见下文） |

两个适配器都不是 DeepSeek 的公开接口契约。DSH / AstrBot 升级后如果内部结构改变，需要更新适配器；欢迎带版本号报告问题。

## 立即使用（Windows 免安装包）

发布包是**自包含**的：解压后双击 `EveryTokenSidecarGUI.exe` 即可，不需要系统先装 Python，也不需要安装 PyYAML 或其它依赖。只支持 Windows x64；macOS、Linux 不能直接运行这个包。

1. 从 GitHub Releases 下载 `EveryTokenSidecarGUI-0.2.0-win-x64.zip` 并解压到一个目录（不要直接在压缩包里运行）。
2. 双击 `EveryTokenSidecarGUI.exe`。首次打开是空白账本。
3. 在 **DSH 侧** 和 **QQ 侧（AstrBot）** 填入各自实际使用的 DeepSeek API Key（只用一侧就填一侧），点 **开始监听**。
4. 正常聊天。DSH 的轮次会在回复写入会话日志后出现；装好 QQ 插件的 AstrBot 一轮会在回复结束后出现。两侧账目会出现在同一个画布里。
5. 点 **停止监听** 结束本场（窗口保留，可继续导出）；点 **历史场次** 看以前的场次。
6. 底部的 **导出 CSV**、**导出 JSON** 只导出当前画布看到的行；导出位置自己选。

**没有 Python 的电脑能用吗？** 用这里的发布 ZIP，能。Python 已经打进包里了，对方电脑有没有 Python、是什么版本都不影响这个 exe。它仍然需要 Windows x64，且当前包还没有代码签名，可能出现 SmartScreen“未知发布者”，需要你自己判断是否运行。

**新电脑第一次打开？** 它是账本，不是聊天客户端，也不会替你调用 DeepSeek。要先让 DSH / AstrBot 真正使用对应一侧填入的 Key 发消息，窗口里才会出现记录。Key 分别保存在本机 Windows 当前用户的加密存储里；换一台电脑或换 Windows 用户要重新填。导出的文件、账本不包含 Key 原文。

**从 v0.1.x 升级：** 新版会先尝试读取旧的单 Key；只有指纹与旧账或当前 DSH Key 对得上的那一侧才会自动填入，另一侧请手动填。迁移成功后旧密文保留为 `data\key.dpapi.pre-v0.2.bak`，确认不再需要回退后可自行删除。

## 来源设置

### DSH

默认情况下，程序直接读取当前 Windows 用户目录中的 `~/.dsh/sessions` 与 DSH 当前配置来识别 Key，不需要改 DSH 的配置，也没有 DSH 插件要装。DSH 的会话日志是 zstd 压缩的 JSONL；不兼容的日志会被忽略并等待后续兼容。

DSH 适配器读的是已落盘的 usage。开始监听之前已完成的轮次不会计入；一轮如果在你停止时还没有落盘，可能要等它写完才出现。这是“旁路读账”的边界，不是网络拦截器。

### AstrBot（QQ）

QQ 来源的适配器是另一个 **AstrBot 插件 ZIP**，不包含在 Windows 主程序包中。用 AstrBot 面板自带的本地安装入口即可，不需要自己找插件目录：

1. 从同一 Releases 页面下载 `EveryTokenAstrBotPlugin-0.2.0.zip`。
2. 打开 AstrBot 的 Web 管理面板，进入 **插件** 页。
3. 点右下角 **+** → **安装插件** → **从文件安装** → **选择文件**，选中刚下载的插件 ZIP。
4. 按面板提示完成安装；若插件尚未生效，重启 AstrBot 或在面板里重载插件。本版在 AstrBot 4.29.4 实测；`metadata.yaml` 声明的最低版本是 4.29.0。

插件只观察模型调用的 usage 并写入本机共享目录，不改路由或回复。安装后 AstrBot 的日志里会出现插件已加载、httpx 旁路已挂载的提示。没有安装它时，QQ 来源不会出现账目，DSH 来源不受影响。

主程序和插件默认共用 `%LOCALAPPDATA%\EveryTokenSidecarGUI\data`。想换保存位置，给两边设同一个环境变量 `EVERYTOKEN_HOME` 即可。QQ 插件是给本项目配套写的，不是 AstrBot 官方插件。

## Token 和人民币怎么算

界面字段与口径：

| 字段 | 含义 |
| --- | --- |
| 未命中 | 未命中缓存的输入 Token；DeepSeek usage 里的 miss / uncached input |
| 命中 | 命中缓存的输入 Token；DeepSeek usage 里的 cached input |
| 输出 | 模型输出 Token（含服务端计入的 reasoning/thinking Token） |
| 总Token | 未命中 + 命中 + 输出 |
| 命中率 | 命中 ÷（命中 + 未命中）× 100%；没有输入时为 0 |
| 估算人民币 | 按北京时间的高峰/空闲价与对应模型的公开单价计算，保留 9 位小数 |
| 来源 | `DSH` 或 `QQ`；每侧按各自填入的 Key 指纹匹配，不按来源筛选，来源仍显示在列里 |
| 轮 / 次 | 画布中的“轮”是一行；“次”是这几轮合并的实际模型调用次数 |

价格是离线快照（`deepseek-cny-2026-12-27`），不是 DeepSeek 账单。官方改价、免费额度、优惠券、余额扣减、不同账单币种等以 DeepSeek 为准。模型名不在快照里时，轮次仍会记录 Token，金额显示为“未全收录”并标明估算不完整。详细口径见 [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md)。

## 隐私和本地数据

默认数据目录是 `%LOCALAPPDATA%\EveryTokenSidecarGUI`（可用 `EVERYTOKEN_HOME` 覆盖）：

```text
data/
  sessions/       每次点“开始监听”的逐轮账本（JSONL）
  state.json      当前场次、时间、Key 指纹（不是 Key）
  keys/dsh.dpapi   DSH 侧的 Key 密文（Windows DPAPI，本机当前用户可解密）
  keys/qq.dpapi    QQ（AstrBot）侧的 Key 密文（Windows DPAPI，本机当前用户可解密）
  inbox/          QQ 适配器写入的轮次事件
  logs/           QQ 适配器诊断日志
exports/          默认导出位置
```

账本不记录对话正文，也不记录 API Key 原始值。DPAPI 密文离开本机/当前用户后不能直接解密，所以拷贝导出文件不会带走 Key。删除 `%LOCALAPPDATA%\EveryTokenSidecarGUI` 即可清掉本机账本、Key 密文和场次；已导出的 CSV / JSON 请自己另行处理。详见 [PRIVACY.md](PRIVACY.md)。

## 已知边界

- Windows x64 专用；Tk 窗口依赖系统桌面，不能当无界面服务或容器程序使用。
- 没有自动更新、托盘常驻、开机启动或云同步。
- 没有代码签名；SmartScreen 可能提示“未知发布者”。
- DSH / AstrBot 的适配读取本机结构和内部事件，是非官方集成，不是从 DeepSeek 平台云端拉账单。
- “一轮”口径以用户可见回复为边界，会做辅助调用排除、跨来源去重和未配对调用的保守处理；无法保证对所有第三方插件/自定义工作流都完美覆盖，遇到漏记可开 Issue 带版本和复现步骤。
- 当前显示人民币估算，不提供官方账单对账或税票数据。

## 从源码运行和测试

需要 **Windows、Python 3.14.x**，并安装本项目的唯一通用运行依赖 PyYAML；QQ 插件的测试额外需要 httpx。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe run_everytoken.py
```

程序需要从仓库根目录运行，或使用 `python -m sidecar.app`。源码运行不会自动打开别人电脑的 DSH 数据；它使用当前用户的 `%LOCALAPPDATA%\EveryTokenSidecarGUI`。

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m unittest sidecar.tests.test_core -v
.\.venv\Scripts\python.exe -m unittest sidecar.tests.test_dsh_log -v
# 需要 httpx（通常 AstrBot 自己的 venv 就有）
$env:EVERYTOKEN_QQ_PLUGIN_DIR = (Join-Path (Get-Location) 'extensions\astrbot_plugin_chazhang_tap')
.\.venv\Scripts\python.exe -m unittest sidecar.tests.test_qq_tap -v
```

构建 Windows 包：安装 `PyInstaller>=6.16`，在仓库根目录运行 `powershell -NoProfile -File packaging\build.ps1 -Python <python.exe>`；产物在 `release\EveryTokenSidecarGUI\`。构建脚本会把 README、主许可证和第三方声明放进产物目录。AstrBot 插件独立打包：运行 `python packaging\build_astrbot_plugin.py`。

```text
sidecar/          主程序：Tk 界面、账本/定价、DSH 日志读取、DPAPI Key 存储、测试
extensions/       AstrBot QQ 适配器源码（用于构建独立插件 ZIP）
packaging/        PyInstaller spec、Windows 构建脚本与插件 ZIP 打包脚本
docs/             架构、数据口径
```

## 许可证、署名和安全

Copyright (C) 2026 Sunboyang2026。本项目以 **GNU Affero General Public License v3.0 or later（AGPL-3.0-or-later）** 发布；见 [LICENSE](LICENSE)。这会载入 AstrBot 的 QQ 适配器随主项目同许可证发布。第三方组件许可与归属见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

- 安全报告请走私密渠道，不要公开贴 Key 或真实账本，见 [SECURITY.md](SECURITY.md)。
- 参与贡献前看 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 本项目与 DeepSeek、DSH 项目、AstrBot 项目均无隶属或官方背书关系。

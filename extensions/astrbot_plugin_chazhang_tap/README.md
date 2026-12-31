# astrbot_plugin_chazhang_tap

[EveryToken Sidecar GUI](../../README.md)（查帐每一笔）的可选 AstrBot 只读旁路插件。

## 作用

在 AstrBot 进程内旁挂 httpx 发送/响应观察点，收集 DeepSeek 模型调用的 usage，并按用户可见回复归并为一轮，写入本地 inbox 给桌面账本读取。不改路由、不改请求和回复、不保存提示词或回复正文。

## 安装

1. 下载发布页的 `EveryTokenAstrBotPlugin-0.2.0.zip`（不要解压）。
2. 打开 AstrBot 的 Web 管理面板，进入 **插件** 页。
3. 点右下角 **+** → **安装插件** → **从文件安装** → **选择文件**，选中刚下载的插件 ZIP。
4. 按面板提示完成安装；若插件尚未生效，重启 AstrBot 或在面板里重载插件。
5. 启动 EveryToken Sidecar GUI，在 **QQ 侧（AstrBot）** 填 AstrBot 实际使用的 DeepSeek API Key，点“开始监听”。

本插件默认把事件写到 `%LOCALAPPDATA%\EveryTokenSidecarGUI\data\inbox\`，与主程序默认目录一致。你的 AstrBot 以别的 Windows 用户运行，或主程序设了 `EVERYTOKEN_HOME` 时，两边必须设同一个值才能对上；也可用插件支持的环境变量单独覆盖。

## 兼容与边界

- 最低声明 AstrBot 4.29.0；开发环境实测 4.29.4。
- 只读观察，不是 AstrBot 官方插件，也不保证对自定义插件或未来版本的所有调用形态都能完美归轮。失败只写本地诊断，不影响主回复流程；这仍是在 AstrBot 同一进程内运行的插件，不能等同于“绝无额外风险”。
- 不采正文，不采 API Key 原文，不联网上传。

## 测试

`tap.py` 的纯标准库核心可离线单测；测试需要 httpx、PyYAML、AstrBot 所在环境的相应包。仓库根目录执行：

```powershell
$env:PYTHONPATH = (Get-Location).Path
$env:EVERYTOKEN_QQ_PLUGIN_DIR = (Join-Path (Get-Location) 'extensions\astrbot_plugin_chazhang_tap')
.\.venv\Scripts\python.exe -m unittest sidecar.tests.test_qq_tap -v
```

## 许可

本项目整体以 AGPL-3.0-or-later 发布；见仓库根目录 `LICENSE` 与 `THIRD_PARTY_NOTICES.md`。

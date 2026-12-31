# 架构与边界

## 总览

```text
DSH 会话日志 (~/.dsh/sessions)
          │ 只读：按轮读取 assistant usage
          ▼
   sidecar/dsh_log.py ───────────┐
                                 ▼
AstrBot 进程                      data/inbox/qq_turns.jsonl
  └─ astrbot_plugin_chazhang_tap      │
       只读观察 httpx 发送/响应 ───────┘
                                     ▼
                     Tk 窗口（sidecar/app.py）
                     core.py：场次、Key 指纹筛选、汇总、导出
```

主程序和 QQ 插件只共享本机 `%LOCALAPPDATA%\EveryTokenSidecarGUI\data`（或 `EVERYTOKEN_HOME`）。它们不修改 DSH / AstrBot 的请求、模型地址、路由或回复文本。没有 HTTP 代理、没有根证书、没有网络上传。

## 各模块

- `sidecar/core.py`：账本 JSONL 的读写、开始/停止场次、双侧 Key 指纹筛选、一轮的合并与汇总、CSV/JSON 导出。它不依赖 Tk，可以单独测试。
- `sidecar/dsh_log.py`：只读 DSH zstd 压缩的会话日志。挑选开始时间之后的根轮次，合并其子代理调用，按 `(turn, step)` 去重；只保留 usage、模型、时间和必要标识。只读 `~/.dsh/.credentials.yaml` 计算当前 Key 指纹，不保存 YAML 内容。
- `sidecar/keystore.py`：Windows DPAPI 当前用户加密/解密；未填写过 Key 时没有密文文件。DSH 与 QQ 各用一个独立密文文件。
- `sidecar/pricing.py`：离线价格快照与高峰/空闲价计算；没有网络调用。
- `sidecar/app.py`：Tk 界面、DSH / QQ 双侧 Key 输入与每侧小计、同屏账目、定时读 inbox、场次历史、文件保存对话框。两侧都在一张画布里，按各自的 Key 指纹筛选。
- `extensions/astrbot_plugin_chazhang_tap/`：AstrBot 只读插件。`tap.py` 是纯标准库核心；`main.py` 是接入壳。

## “一轮一账”

一轮是用户最终看到的一次回复，不是一次 HTTP 请求。核心口径：

1. 只统计同一场次开始之后、绑定到本轮回复的模型调用。
2. DSH 按根 session 的 `turn` 归并 assistant usage；同轮的子代理调用合并；按轮次/步骤去重。目录切换或并发会话不会只因为是同一 Key 就自动硬凑成同一轮。
3. QQ 插件按上下文中的用户消息/运行 ID 归并；辅助任务（标题生成、压缩、表情/记忆整理等不应算入本轮回复的）尽量排除；没有可靠轮次 ID 的调用单独诊断，不硬拼到相邻回复。
4. 同一轮跨来源不重复计费：按调用 ID/轮次标识去重，不能确定时宁可少记并在诊断中留下证据，不重复累加。
5. 统计对象为主模型用量；不把图片/语音等非文本 Token 或平台账单项强行计入人民币。

DSH 与 QQ 的准确合并策略和已知边界以源码与测试为准。适配器依赖 DSH / AstrBot 的内部格式，不是 DeepSeek 官方契约；升级后可能需更新。

## 旁路的限制

- 开始监听前已结束的轮次不算。
- 轮次正在生成时，DSH 日志可能尚未写出完整 usage；窗口周期读取，等落盘后出现。
- 不是每个失败请求都有 usage；没有 usage 的调用无法可靠计费，不编造数字。
- 本发行版为 Windows 专用：Tk、DPAPI、AstrBot 的 Windows 服务路径均不能直接移植到容器或服务器。

## 测试边界

现有单元测试覆盖：轮次汇总/多调用归并、Key 指纹与筛选、场次、价格（含高峰/空闲与未知模型）、导出；DSH 日志解析/去重/字段归并；QQ 适配器事件归并与诊断。真实端到端试账只在开发机记录，不随仓库分发真实数据。

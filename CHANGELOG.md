# 更新记录

## 0.1.0 — 2026-12-28

首个公开预览版。

- Windows x64 Tk 图形界面的本地逐轮 Token 账本。
- DSH 会话日志旁路读取（不需要 DSH 插件）。
- AstrBot 只读 QQ 适配器（随包附带，需安装到 AstrBot）。
- 按 API Key 指纹筛选；必填 Key，启动后记住（Windows DPAPI）。
- 开始 / 停止分场；旧场历史查看。
- 每轮一行：时间、来源、模型、未命中、命中、输出、总 Token、命中率、估算人民币。
- 只导出当前画布可见内容的 CSV（UTF-8 BOM）与 JSON。
- 离线人民币估算：DeepSeek 官方公开价格快照 `deepseek-cny-2026-12-27`，不是官方账单。
- 32 项单元测试：主程序 12、AstrBot 适配器 20；真实 DSH / QQ 用量开发期实测见 docs。

### 已知限制

- 只支持 Windows x64，无 Docker、无 Linux/macOS 包，无代码签名。
- DSH / AstrBot 适配为非官方集成；升级后可能随内部格式变化。
- 不统计当前监听开始前已完成的轮次；停止边界以已落盘轮次为准。

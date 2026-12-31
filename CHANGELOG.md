# 更新记录

## 0.2.0 — 2026-12-31

同一窗口，两侧各用各的 Key：

同一个轻量小程序同时查看 QQ 与 DSH 两侧的 Token 和估算花费，各填各的 Key，不再来回切换页面。

- Tk 界面改为 DSH 侧、QQ（AstrBot）侧两把 API Key 的输入框；Key 分别用 Windows DPAPI 加密保存在 `data/keys/dsh.dpapi`、`data/keys/qq.dpapi`。
- 同一张画布按时间显示两侧的轮次，顶部新增两侧合计和每侧轮数、Token、估算花费。
- 按每行来源与对应一侧的 Key 指纹匹配；空着的那侧不显示，至少填一侧才能开始监听。
- v0.1.x 的单个 Key 会按指纹自动迁移到对得上的那一侧；旧密文保留为 `data/key.dpapi.pre-v0.2.bak`，确认无需回退后可删除。
- CSV / JSON 导出口径不变：只导出当前画布筛选后可见的行。

## 0.1.1 — 2026-12-30

修正 AstrBot 插件的分发与安装说明：

- README 主标题统一为 “Every token sidecar GUI”，项目介绍改为中英双语。
- 新增独立插件包 `EveryTokenAstrBotPlugin-0.1.1.zip`；AstrBot 用户在面板里用 **插件 → + → 安装插件 → 从文件安装** 选择 ZIP 即可，不再需要手动复制目录。
- 更正 0.1.0 Windows 主程序包未实际包含插件目录的问题；主包继续只含桌面程序，插件单独发布。
- 版本号同步到 0.1.1；桌面程序功能与 0.1.0 相同。

## 0.1.0 — 2026-12-28

首个公开预览版。

- Windows x64 Tk 图形界面的本地逐轮 Token 账本。
- DSH 会话日志旁路读取（不需要 DSH 插件）。
- AstrBot 只读 QQ 适配器（仅源码随仓提供；0.1.0 的 Windows 包未包含，0.1.1 起改发独立插件 ZIP）。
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

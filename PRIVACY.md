# 隐私说明

EveryToken Sidecar GUI 是离线桌面程序。它不登录 DeepSeek，不向任何服务器上传账本或 Key，也不要求联网运行。它只读取本机已经存在的 DSH / AstrBot 用量信息，并写入你自己的本机目录。

## 保存了什么

默认在 `%LOCALAPPDATA%\EveryTokenSidecarGUI`（可用 `EVERYTOKEN_HOME` 改到别处）：

- `data/sessions/`：每次开始监听的逐轮账本。含时间、来源、模型、未命中/命中/输出 Token、合计、调用次数、Key 指纹和计费口径；**不含对话正文**。
- `data/state.json`：当前场次编号、开始/停止时间、心跳、当前两侧的 Key 指纹。
- `data/keys/dsh.dpapi`、`data/keys/qq.dpapi`：分别保存 DSH 侧与 QQ（AstrBot）侧的 Key，只在用户填写并开始监听后保存；用 Windows DPAPI 当前用户范围加密。只有当前 Windows 用户能解密；它们不是可携带的加密文件。账本、CSV、JSON 不写 Key 原文，只写不可逆指纹用于匹配。
- `data/key.dpapi.pre-v0.2.bak`：从 v0.1.x 升级时自动迁移成功后留下的旧单 Key DPAPI 密文；不再需要回退时可删除。
- `data/inbox/`：AstrBot QQ 适配器写入的轮次事件；含用量字段、时间、模型、来源与 Key 指纹，不含提示词或回复正文。
- `data/logs/` 与 `data/raw_events/`：适配器诊断信息。诊断可能包含错误摘要、调用编号或来源标识，但设计上不写请求/回复正文或 Key；请勿将未检查的日志直接公开贴出。
- `exports/`：你自己导出的 CSV / JSON。导出文件含当前画布可见行的汇总与明细，不含完整 Key。

Key 指纹是本地计算的不可逆摘要，用于从已有账本中筛出“这哪一个 Key”。它不能用于调用 API。你的 Key 仍应像密码一样保管：不要把 Key 原文写进 Issue、截图、聊天记录或日志。

## 删除

1. 关闭程序。
2. 删除 `%LOCALAPPDATA%\EveryTokenSidecarGUI` 整目录（若设置过 `EVERYTOKEN_HOME`，删除那个目录）。
3. 删除你另行保存的导出文件和 `data\inbox` 的副本。
4. 如果曾把 AstrBot 插件放到 `data\plugins`，删除该插件目录并重载 AstrBot。

删除后历史场次不能恢复。Key 删除后无法从密文还原，需要重新输入。

## 对外分享账本前

导出文件可能暴露模型调用时间、模型名、用量和估算花费；截图还可能有本机路径或 Key 指纹。分享前请检查并自行脱敏。不要直接公开整个 `data` 目录。

## 权限边界

程序只读当前用户可读的 `~/.dsh/sessions`、`~/.dsh/.credentials.yaml`（只为计算当前 Key 指纹）和 AstrBot 插件写入的 inbox。它与 DeepSeek 平台账号余额、账单、历史聊天记录无关。本程序没有遥测、崩溃上报或自动更新。

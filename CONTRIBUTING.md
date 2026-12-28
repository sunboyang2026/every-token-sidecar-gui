# 参与贡献

欢迎 Issue 和 Pull Request。提交前请记住：这是处理 API Key 与 Token 账本的工具，安全、准确的边界比花哨功能重要。

## 报告问题

- 普通 bug 请用 GitHub Issue；安全和敏感数据问题按 [SECURITY.md](SECURITY.md) 私密报告。
- 请写明 Windows 版本、程序版本、来源（DSH / AstrBot 及版本）、步骤、预期与实际。日志和导出请先脱敏；**不要贴真实 API Key**。
- 数据格式差异请附合成（非真实对话）的最小样例，并说明是否包含提示词/回复原文；默认不要把原文发到公开 Issue。

## 本地测试

需要 Windows、Python 3.14.x；运行依赖 `PyYAML`，AstrBot 适配器测试需要 `httpx`。在仓库根目录执行 README「从源码运行和测试」的三组 unittest。提交前至少让这三组测试通过：

- `sidecar.tests.test_core`：场次、筛选、金额、导出
- `sidecar.tests.test_dsh_log`：DSH 日志读取与去重
- `sidecar.tests.test_qq_tap`：AstrBot / QQ 适配器

涉及真实 DSH 或 AstrBot 的改动请写明验证用的版本与结果；不要用真实 API Key 写进测试用例。测试数据请用合成 Key 与合成用量。

## 提交

- 保持提交聚焦、说明改了什么和为什么；不要顺手格式化无关文件。
- 不提交 `sidecar/data`、真实账本、Key、`.dpapi`、日志、截图中的真实数据、构建产物、venv。
- 新增来源适配器请单独建目录，带自身许可与隐私说明；当前仓库整体使用 AGPL-3.0-or-later。
- 提交贡献即表示你同意按本仓库的 AGPL-3.0-or-later 许可证提供该贡献，并确认你有权提交。
- 新依赖须先讨论：请说明许可证、可移植性、隐私影响和是否有标准库替代。

## 方向

当前优先：修复已报告的数据口径/隐私问题、补适用版本测试、验证新 DSH / AstrBot 版本兼容性。暂不接受把程序改成云端服务、代理修改网络、自动上传或要求交出 API Key 的功能。

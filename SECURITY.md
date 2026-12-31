# 安全政策

## 支持的版本

| 版本 | 支持 |
| --- | --- |
| 0.2.x | 支持安全修复 |

## 私密报告

请使用 GitHub 仓库 Security 页的 **Report a vulnerability**（Privately report a vulnerability）提交，不要开公开 Issue 贴 Key、会话日志、真实账本或完整网络抓包。

报告时尽量给出：版本号、Windows 版本、DSH / AstrBot 版本、最小复现步骤，以及对安全影响的说明。可以先用假 Key 和合成账本复现。

## 设计边界

- Key 原文不写日志、不写账本、不进导出。Windows 上使用当前用户 DPAPI 保存密文（`data/keys/dsh.dpapi` 与 `data/keys/qq.dpapi`）；该密文不能安全地从别的 Windows 用户或另一台电脑解密。
- 主程序不做中间人代理，不装根证书，不改 DSH 或 AstrBot 的请求目标。QQ 适配器在 AstrBot 进程内旁挂 httpx 观察用量；如果适配器自身出错，设计为记录诊断并让原来的聊天继续。
- 适配器依赖第三方内部结构。请只从本仓库的 Release 或源码获取程序，不要从陌生网盘运行改过的 exe。
- v0.2.0 没有代码签名，Windows 可能提示“未知发布者”；下载后请核对 Release 页面公布的 SHA-256。

## 已知限制

这是本地桌面工具，不是硬件钱包或反作弊产品：拥有你 Windows 用户权限的人可以读取你的本地账本，也可以在你的输入框里截屏。不要把 API Key 存入公共脚本、公开笔记本或聊天截图。

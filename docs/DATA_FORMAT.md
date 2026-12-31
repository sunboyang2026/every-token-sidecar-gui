# 数据格式和口径

## 每轮账本与 CSV

sessions 下的账本是 JSONL（一行一个 JSON）。CSV/JSON 导出不包含原始请求正文或回复正文，只包含以下九列/字段：

| 列名（CSV 与 JSON 相同） | 类型 | 说明 |
| --- | --- | --- |
| 时间 | 字符串 | 本地时间 `YYYY-MM-DD HH:MM:SS`（Asia/Shanghai） |
| 来源 | 字符串 | `DSH` 或 `QQ` |
| 模型 | 字符串 | 回答用的模型标识，例如 `deepseek-flash` |
| 未命中 | 非负整数 | 未命中缓存的输入 Token |
| 命中 | 非负整数 | 命中缓存的输入 Token |
| 输出 | 非负整数 | 输出 Token（usage.output；按服务端定义可能含 reasoning） |
| 总Token | 非负整数 | 未命中 + 命中 + 输出 |
| 命中率 | 数值（JSON）或百分比文本（CSV） | 命中 / (命中 + 未命中)；没有输入时为 0 |
| 估算人民币 | 数字或 null | 按离线快照估价，9 位小数；`未全收录` / null 表示未完整估算 |

CSV 以 UTF-8 BOM 写入、CRLF 换行，列顺序固定为上面九列。JSON 的顶层字段包括 `application`、`version`、`exported_at`、`session`（场次元信息）、`scope`、`summary`、`currency_note`、`pricing_snapshot` 与 `records`。`summary` 是扁平结构：`turns`、`calls`、`hit`、`miss`、`output`、`total`、`hit_rate`、`estimated_cost_cny`、`priced_turns`。`calls` 是该场次中一轮里的实际模型调用次数之和；某轮若不知道调用次数，按 0 计但不影响用量。只要有一轮费用为 null，`estimated_cost_cny` 就为 null（仍给出 `priced_turns`），不把不完整估值冒充总额。

导出只包含当前画布此刻可见的行（按已填 DSH / QQ 各侧 Key 筛选、当前场次、当前顺序）；不可见行不在文件中。历史场次打开后可按同样规则导出。

## 金额计算

- 快照标识：`deepseek-cny-2026-12-27`；来源为 DeepSeek 开放平台官方价格页，2026-12-27 本地检查。
- 市场价格：`deepseek-flash` 高峰 命中输入 0.04、未命中输入 2、输出 8 元/百万 Token；空闲分别为 0.02、1、4。`deepseek-v4-pro` 高峰 0.30、9.0、27；空闲 0.15、4.5、13.5。这里只列 README 阐述时常用的快照摘要，完整别名和价目以 `sidecar/pricing.py` 为准。
- 高峰时段：北京时间工作日 09:00–12:00、14:00–18:00，法定节假日除外；2026 年节假日表内置。时区固定 UTC+8，不依赖系统时区。
- 每条轮次按整轮开始时间归入高峰/空闲，按对应三项价格乘 Token 数除以一百万，保留 9 位小数（ROUND_HALF_UP）。
- 这是估算，不是账单。DeepSeek 的余额扣减、优惠、赠送额度、四舍五入、账单币种与平台最终结算为准。未知模型不编造金额；轮次仍显示 Token，并标“未全收录”。

## JSON 示例（合成）

```json
{
  "application": "查帐每一笔",
  "version": "EveryToken Sidecar GUI 0.2.0",
  "exported_at": "2026-12-28T00:00:00+08:00",
  "session": {"session_id": "demo", "started_ts": 0, "started_at": "2026-12-28T00:00:00+08:00"},
  "scope": "仅包含本次画布此刻筛选后可见的轮次；不可见记录不在本文件中。",
  "summary": {
    "turns": 1,
    "calls": 2,
    "hit": 896,
    "miss": 153,
    "output": 2,
    "total": 1051,
    "hit_rate": 0.8541468064823642,
    "estimated_cost_cny": 0.00017892,
    "priced_turns": 1
  },
  "currency_note": "人民币为按官方公开单价做的估算，不是 DeepSeek 官方账单。",
  "pricing_snapshot": "deepseek-cny-2026-12-27",
  "records": [
    {"时间": "2026-12-27 21:02:56", "来源": "DSH", "模型": "deepseek-flash", "未命中": 153, "命中": 896, "输出": 2, "总Token": 1051, "命中率": "85.4%", "估算人民币": 0.00017892}
  ]
}
```

示例是手写的口径演示，不代表任何人的真实账单。`currency_note` 与 `session` 的具体文字/元信息随导出会话变化，字段以实际导出为准；本文件只描述 v0.2.0 的稳定字段。

## 本地数据

详见 [PRIVACY.md](../PRIVACY.md)。账本不含提示词或回复正文；`keys/dsh.dpapi` 与 `keys/qq.dpapi` 是 Windows DPAPI 当前用户加密的密文；导出文件和账本只含 Key 不可逆指纹用于筛选。源代码或文档不预置任何真实 Key、个人路径、真实账本或截图。

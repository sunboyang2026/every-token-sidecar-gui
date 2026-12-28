#!/usr/bin/env python3
"""查帐每一笔 · 官方人民币单价估算（无网络、无第三方依赖）。

从 2026-12-27 已核验的快照提取，仅用于估算，不是 DeepSeek 官方账单。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

APP_VERSION = "0.1.0"
SCHEMA_VERSION = 1
CN_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
PRICING_SNAPSHOT_ID = "deepseek-cny-2026-12-27"
PRICING_SOURCE_URL = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
PRICING_CHECKED_AT = "2026-12-27T18:46:39+08:00"
PRICING_DISCLAIMER = "人民币为按官方公开单价做的估算，不是 DeepSeek 官方账单。"
COST_QUANT = Decimal("0.000000001")
MILLION = Decimal("1000000")
PRICE_ROWS = {
    "deepseek-flash": {
        "model_key": "deepseek-flash",
        "model_version": "DeepSeek-V4.1-Flash-1214",
        "aliases": ["deepseek-v4-flash", "deepseek-v4-flash-vision-exp"],
        "peak": {"cache_hit_input": "0.04", "cache_miss_input": "2", "output": "8"},
        "off_peak": {"cache_hit_input": "0.02", "cache_miss_input": "1", "output": "4"},
    },
    "deepseek-v4-pro": {
        "model_key": "deepseek-v4-pro",
        "model_version": "DeepSeek-V4-Pro-0813",
        "aliases": [],
        "peak": {"cache_hit_input": "0.30", "cache_miss_input": "9.0", "output": "27"},
        "off_peak": {"cache_hit_input": "0.15", "cache_miss_input": "4.5", "output": "13.5"},
    },
}

HOLIDAYS_2026 = frozenset(
    {
        "2026-01-01", "2026-01-02", "2026-01-03",
        "2026-02-15", "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19",
        "2026-02-20", "2026-02-21", "2026-02-22", "2026-02-23",
        "2026-04-04", "2026-04-05", "2026-04-06",
        "2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04", "2026-05-05",
        "2026-06-19", "2026-06-20", "2026-06-21",
        "2026-09-25", "2026-09-26", "2026-09-27",
        "2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04", "2026-10-05",
        "2026-10-06", "2026-10-07",
    }
)

_MODEL_ALIASES: dict[str, str] = {}
for _key, _row in PRICE_ROWS.items():
    for _name in [_key, _row["model_version"], *_row["aliases"]]:
        _MODEL_ALIASES[_name.strip().lower()] = _key

_RATE_DECIMALS: dict[str, dict[str, dict[str, Decimal]]] = {}
for _key, _row in PRICE_ROWS.items():
    _RATE_DECIMALS[_key] = {}
    for _period in ("peak", "off_peak"):
        _RATE_DECIMALS[_key][_period] = {
            _name: Decimal(_value) for _name, _value in _row[_period].items()
        }


def now_cn() -> datetime:
    return datetime.now(CN_TZ)


def iso_time(value: datetime) -> str:
    return value.astimezone(CN_TZ).isoformat(timespec="milliseconds")


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _json_copy(value: Any) -> Any:
    """只保留能直接写 JSON 的内容，断开与原对象的共享引用。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_copy(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_copy(v) for v in value]
    return str(value)


def canonical_model(model: Any) -> str | None:
    if not isinstance(model, str) or not model.strip():
        return None
    return _MODEL_ALIASES.get(model.strip().lower())


def price_period_for(when: datetime) -> str:
    """按北京时间返回 peak / off_peak。中国法定节假日（2026）全天算空闲。"""
    if when.tzinfo is None:
        when = when.replace(tzinfo=CN_TZ)
    local = when.astimezone(CN_TZ)
    minutes = local.hour * 60 + local.minute
    is_weekday = local.weekday() < 5
    is_holiday = local.date().isoformat() in HOLIDAYS_2026
    in_hours = (9 * 60 <= minutes < 12 * 60) or (14 * 60 <= minutes < 18 * 60)
    return "peak" if (is_weekday and not is_holiday and in_hours) else "off_peak"


def pricing_snapshot() -> dict[str, Any]:
    models = []
    for name in ("deepseek-flash", "deepseek-v4-pro"):
        row = PRICE_ROWS[name]
        models.append(
            {
                "model_key": row["model_key"],
                "model_version": row["model_version"],
                "aliases": list(row["aliases"]),
                "peak": {k: float(v) for k, v in row["peak"].items()},
                "off_peak": {k: float(v) for k, v in row["off_peak"].items()},
            }
        )
    return {
        "snapshot_id": PRICING_SNAPSHOT_ID,
        "currency": "CNY",
        "unit": "per_1m_tokens",
        "source_url": PRICING_SOURCE_URL,
        "checked_at": PRICING_CHECKED_AT,
        "timezone": "Asia/Shanghai (UTC+8, fixed offset)",
        "peak_hours": ["09:00-12:00", "14:00-18:00"],
        "peak_days": "周一至周五，不含中国法定节假日及周末",
        "holiday_calendar_year": 2026,
        "holiday_dates": sorted(HOLIDAYS_2026),
        "models": models,
        "disclaimer": PRICING_DISCLAIMER,
        "notes": [
            "单价为人民币元 / 百万 tokens；空闲时段价格为高峰时段的一半。",
            "按请求开始时刻判断高峰/空闲；节假日只内置 2026 年国务院办公厅放假安排。",
            "Anthropic 协议的 cache_creation_input_tokens 暂按缓存未命中输入单价估算。",
            "仅估算模型 Token；其他收费项目、汇率换算和 DeepSeek 官方优惠不在内。",
            "未收录或无法识别的模型不估算金额，保留 null，不编造单价。",
        ],
    }


def estimate_cost(
    normalized: dict[str, int] | None,
    *,
    requested_model: Any,
    response_model: Any,
    started_at: str | datetime,
) -> dict[str, Any] | None:
    """按快照估算一笔费用；未知模型返回 None。"""
    if not normalized:
        return None
    model_key = canonical_model(response_model) or canonical_model(requested_model)
    if model_key is None:
        return None
    if isinstance(started_at, str):
        try:
            when = datetime.fromisoformat(started_at)
        except ValueError:
            return None
    else:
        when = started_at
    period = price_period_for(when)
    rates = _RATE_DECIMALS[model_key][period]
    raw_parts = {
        "cache_hit_input_cny": Decimal(normalized["cache_hit_input_tokens"]) * rates["cache_hit_input"] / MILLION,
        "cache_miss_input_cny": Decimal(normalized["cache_miss_input_tokens"]) * rates["cache_miss_input"] / MILLION,
        "output_cny": Decimal(normalized["output_tokens"]) * rates["output"] / MILLION,
    }
    parts = {name: value.quantize(COST_QUANT, rounding=ROUND_HALF_UP) for name, value in raw_parts.items()}
    total = sum(parts.values()).quantize(COST_QUANT, rounding=ROUND_HALF_UP)
    return {
        "estimated_cost_cny": float(total),
        "estimated_cost_breakdown_cny": {name: float(value) for name, value in parts.items()},
        "price_period": period,
        "pricing_model": model_key,
        "pricing_snapshot_id": PRICING_SNAPSHOT_ID,
    }

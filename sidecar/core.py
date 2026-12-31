#!/usr/bin/env python3
"""查帐每一笔 · 旁路版的数据格式、场次和导出。

只保存 Token 用量、模型、时间与不可逆的 API Key 指纹；不保存 prompt、回复或 Key 原文。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    from . import pricing
    from .pricing import CN_TZ, PRICING_DISCLAIMER, PRICING_SNAPSHOT_ID
except ImportError:  # 直接运行 app.py 时
    import pricing
    from pricing import CN_TZ, PRICING_DISCLAIMER, PRICING_SNAPSHOT_ID


APP_TITLE = "查帐每一笔"
APP_NAME_EN = "EveryToken Sidecar GUI"
APP_KIND = "sidecar"
SCHEMA_VERSION = 1
KEYFP_PREFIX = "chazhang-key-v1:"
KEY_SIDES = ("dsh", "qq")


def default_app_home() -> Path:
    """Return the per-user data root shared by the GUI and the QQ tap.

    Set EVERYTOKEN_HOME to keep data somewhere else (for example on a
    portable drive).  The default is %LOCALAPPDATA%\\EveryTokenSidecarGUI
    on Windows and ~/.everytoken-sidecar-gui elsewhere.
    """
    override = os.environ.get("EVERYTOKEN_HOME", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if sys.platform == "win32" and local:
        return Path(local) / "EveryTokenSidecarGUI"
    return Path.home() / ".everytoken-sidecar-gui"


APP_HOME = default_app_home()
DATA_DIR = APP_HOME / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
STATE_PATH = DATA_DIR / "state.json"
KEY_PATH = DATA_DIR / "key.dpapi"
EXPORT_DIR = APP_HOME / "exports"
RAW_EVENTS_DIR = DATA_DIR / "raw_events"
INBOX_DIR = DATA_DIR / "inbox"


def key_path(side: str) -> Path:
    """Per-side DPAPI key file.  v0.2 stores two keys separately."""
    side = side.strip().lower()
    if side not in KEY_SIDES:
        raise ValueError(f"unknown key side: {side!r}")
    return DATA_DIR / "keys" / f"{side}.dpapi"


def now_ts() -> float:
    return time.time()


def now_cn() -> datetime:
    return datetime.now(CN_TZ)


def iso_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), CN_TZ).isoformat(timespec="milliseconds")


def ts_from_any(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if v > 10_000_000_000:  # milliseconds
            v /= 1000.0
        return v if v > 0 else None
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def format_local_time(ts: float | None) -> str:
    if ts is None:
        return "—"
    return datetime.fromtimestamp(float(ts), CN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def fingerprint(key: str) -> str:
    """不可逆的 API Key 指纹，用于本地筛选；不保存原 Key。"""
    return hashlib.sha256((KEYFP_PREFIX + key.strip()).encode("utf-8")).hexdigest()[:32]


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(line)


def _write_json_atomic(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def write_active_state(session: dict[str, Any], keyfps: dict[str, str]) -> None:
    """Write the active state without ever storing an API key in plaintext.

    ``keyfps`` maps each source (``dsh`` / ``qq``) to the fingerprint of the
    key typed into that side's field.  An unfilled side is stored as ``""``.
    """
    fps = {side: str(keyfps.get(side) or "").lower() for side in KEY_SIDES}
    _write_json_atomic(STATE_PATH, {
        "active": True,
        "session_id": session["session_id"],
        "path": str(Path(session["path"]).resolve()),
        "started_ts": float(session["started_ts"]),
        "started_at": iso_from_ts(float(session["started_ts"])),
        "keyfps": fps,
        "heartbeat_ts": time.time(),
    })


def heartbeat_state() -> None:
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if state.get("active"):
        state["heartbeat_ts"] = time.time()
        try:
            _write_json_atomic(STATE_PATH, state)
        except OSError:
            pass


def write_inactive_state(last_session: str | Path | None = None) -> None:
    obj: dict[str, Any] = {"active": False, "heartbeat_ts": time.time(), "closed_at": time.time()}
    if last_session:
        obj["last_session"] = str(Path(last_session).resolve())
    _write_json_atomic(STATE_PATH, obj)


def read_state() -> dict[str, Any]:
    try:
        value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def new_session() -> dict[str, Any]:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    started_ts = time.time()
    when = datetime.fromtimestamp(started_ts, CN_TZ)
    session_id = when.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    path = SESSIONS_DIR / f"session_{session_id}.jsonl"
    meta = {
        "type": "session",
        "version": SCHEMA_VERSION,
        "session_id": session_id,
        "started_ts": started_ts,
        "started_at": iso_from_ts(started_ts),
        "app": APP_KIND,
        "note": "只存用量元数据；不存 prompt、回复、Key 原文。",
    }
    _append_jsonl(path, meta)
    return dict(meta, path=str(path))


def end_session_file(path: str | Path) -> None:
    try:
        p = Path(path)
        if p.exists():
            _append_jsonl(p, {"type": "session_end", "ended_ts": time.time()})
    except OSError:
        pass


def list_sessions() -> list[dict[str, Any]]:
    """Return session metadata with counts, newest first."""
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    result: list[dict[str, Any]] = []
    for path in SESSIONS_DIR.glob("session_*.jsonl"):
        try:
            with path.open("r", encoding="utf-8") as f:
                first = f.readline()
                meta = json.loads(first)
                if meta.get("type") != "session":
                    continue
                turns = []
                for line in f:
                    try:
                        event = json.loads(line)
                        if event.get("type") == "turn":
                            turns.append(event)
                    except ValueError:
                        continue
            meta = dict(meta)
            meta["path"] = str(path)
            meta["turns"] = len(turns)
            meta["total_tokens"] = sum(int(t.get("total") or t.get("total_tokens") or 0) for t in turns)
            result.append(meta)
        except (OSError, ValueError, TypeError):
            continue
    result.sort(key=lambda m: float(m.get("started_ts") or 0), reverse=True)
    return result


def _first_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        number = int(float(value))
    except (ValueError, TypeError, OverflowError):
        return 0
    return number if number > 0 else 0


def prepare_turn(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Normalise one turn event for display.  Return None for non-turn lines."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("type") or raw.get("kind")
    if kind != "turn":
        return None
    hit = _first_int(raw.get("hit", raw.get("hit_tokens", 0)))
    miss = _first_int(raw.get("miss", raw.get("miss_tokens", 0)))
    output = _first_int(raw.get("output", raw.get("output_tokens", 0)))
    total = _first_int(raw.get("total", raw.get("total_tokens", 0))) or (hit + miss + output)
    keyfp = str(raw.get("keyfp") or "").lower()
    ts_start = ts_from_any(raw.get("ts_start")) or ts_from_any(raw.get("started_at"))
    ts_end = ts_from_any(raw.get("ts_end")) or ts_from_any(raw.get("ended_at")) or ts_start
    source = str(raw.get("source") or "未知").strip().lower()
    label = {"dsh": "DSH", "qq": "QQ"}.get(source, source.upper() or "未知")
    model = str(raw.get("model") or "未标注")
    if isinstance(raw.get("models"), list) and raw["models"]:
        models = [str(x) for x in raw["models"] if x]
        if models:
            model = " + ".join(dict.fromkeys(models))
    denom = hit + miss
    rate = (hit / denom) if denom else 0.0
    cost: float | None = None
    p = pricing.estimate_cost(
        {"cache_hit_input_tokens": hit, "cache_miss_input_tokens": miss, "output_tokens": output},
        requested_model=model, response_model=None,
        started_at=iso_from_ts(ts_start) if ts_start is not None else iso_from_ts(time.time()),
    )
    if p is not None:
        cost = float(p["estimated_cost_cny"])
    elif isinstance(raw.get("cost"), (int, float)):
        cost = float(raw["cost"])
    return {
        "turn_id": str(raw.get("turn_id") or raw.get("id") or ""),
        "ts_start": ts_start,
        "ts_end": ts_end,
        "time": format_local_time(ts_start),
        "source": source,
        "source_label": label,
        "model": model,
        "miss": miss,
        "hit": hit,
        "output": output,
        "total": total,
        "hit_rate": rate,
        "calls": _first_int(raw.get("calls")) or 1,
        "keyfp": keyfp,
        "cost": cost,
        "pricing_model": p["pricing_model"] if p else None,
        "price_period": p["price_period"] if p else None,
    }


def read_turns(path: str | Path | None) -> list[dict[str, Any]]:
    if not path:
        return []
    rows: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    obj = json.loads(line)
                    prepared = prepare_turn(obj)
                    if prepared is not None:
                        rows.append(prepared)
                except (ValueError, TypeError):
                    continue
    except OSError:
        return []
    rows.sort(key=lambda r: r["ts_start"] or 0)
    return rows


def _ingest_key(row: dict[str, Any]) -> tuple[str, str, float]:
    return (
        str(row.get("source") or ""),
        str(row.get("turn_id") or ""),
        round(float(row.get("ts_start") or 0), 3),
    )


def ingest_inbox(session_path: str | Path | None, *, since_ts: float) -> int:
    r"""把本轮监听开始后由旁路观察器写出的回合并入当前场次。

    观察器只负责写 data\inbox\*.jsonl；本函数负责按场次边界筛选、
    按 (来源, turn_id, 开始时间) 去重，并把稳定的回合字段追加进当前场次。
    只读用量元数据，不读取或保存对话正文、Key 原文。
    """
    if not session_path:
        return 0
    path = Path(session_path)
    existing = {_ingest_key(r) for r in read_turns(path)}
    found: list[dict[str, Any]] = []
    inbox = Path(INBOX_DIR)
    try:
        files = sorted(inbox.glob("*.jsonl"))
    except OSError:
        return 0
    for source_path in files:
        try:
            with source_path.open("r", encoding="utf-8") as f:
                for line in f:
                    try:
                        prepared = prepare_turn(json.loads(line))
                    except (ValueError, TypeError):
                        continue
                    if prepared is None:
                        continue
                    if not prepared.get("keyfp"):
                        continue
                    started = prepared.get("ts_start")
                    if started is None or float(started) < float(since_ts):
                        continue
                    key = _ingest_key(prepared)
                    if key in existing:
                        continue
                    existing.add(key)
                    found.append({
                        "type": "turn",
                        "turn_id": prepared["turn_id"],
                        "ts_start": prepared["ts_start"],
                        "ts_end": prepared["ts_end"],
                        "source": prepared["source"],
                        "model": prepared["model"],
                        "hit": prepared["hit"],
                        "miss": prepared["miss"],
                        "output": prepared["output"],
                        "total": prepared["total"],
                        "calls": prepared["calls"],
                        "keyfp": prepared["keyfp"],
                    })
        except OSError:
            continue
    if not found:
        return 0
    found.sort(key=lambda r: r["ts_start"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for row in found:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    return len(found)


def filter_by_key(rows: Iterable[dict[str, Any]], keyfp: str) -> list[dict[str, Any]]:
    if not keyfp:
        return []
    return [r for r in rows if r.get("keyfp") == keyfp]


def filter_by_keys(rows: Iterable[dict[str, Any]], keyfps: dict[str, str]) -> list[dict[str, Any]]:
    """Filter each source by its own key fingerprint, then keep visible rows.

    DSH rows must match the DSH field and QQ rows must match the QQ field.
    A blank field hides its side; if both sides use the same key, both match.
    """
    clean = {side: str(keyfps.get(side) or "").strip().lower() for side in KEY_SIDES}
    if not any(clean.values()):
        return []
    return [
        row for row in rows
        if clean.get(str(row.get("source") or "").lower())
        and row.get("keyfp") == clean.get(str(row.get("source") or "").lower())
    ]


def summary(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    values = list(rows)
    hit = sum(r["hit"] for r in values)
    miss = sum(r["miss"] for r in values)
    output = sum(r["output"] for r in values)
    total = sum(r["total"] for r in values)
    priced = [r["cost"] for r in values if r.get("cost") is not None]
    return {
        "turns": len(values),
        "calls": sum(int(r.get("calls") or 0) for r in values),
        "hit": hit,
        "miss": miss,
        "output": output,
        "total": total,
        "hit_rate": (hit / (hit + miss)) if (hit + miss) else 0.0,
        "estimated_cost_cny": round(sum(priced), 9) if len(priced) == len(values) else None,
        "priced_turns": len(priced),
    }


def display_values(row: dict[str, Any]) -> dict[str, str]:
    rate = float(row.get("hit_rate") or 0.0)
    cost = row.get("cost")
    return {
        "time": row.get("time") or "—",
        "source": row.get("source_label") or "—",
        "model": row.get("model") or "—",
        "miss": f"{int(row.get('miss') or 0):,}",
        "hit": f"{int(row.get('hit') or 0):,}",
        "output": f"{int(row.get('output') or 0):,}",
        "total": f"{int(row.get('total') or 0):,}",
        "hit_rate": f"{rate * 100:.1f}%",
        "cost": f"¥{cost:.9f}" if isinstance(cost, (int, float)) else "未收录",
    }


def row_to_export(row: dict[str, Any]) -> dict[str, Any]:
    v = display_values(row)
    return {
        "时间": v["time"],
        "来源": v["source"],
        "模型": v["model"],
        "未命中": int(row.get("miss") or 0),
        "命中": int(row.get("hit") or 0),
        "输出": int(row.get("output") or 0),
        "总Token": int(row.get("total") or 0),
        "命中率": v["hit_rate"],
        "估算人民币": (round(float(row["cost"]), 9) if row.get("cost") is not None else None),
    }


EXPORT_FIELDS = ["时间", "来源", "模型", "未命中", "命中", "输出", "总Token", "命中率", "估算人民币"]


def export_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=EXPORT_FIELDS, lineterminator="\r\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row_to_export(row))
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def export_payload(rows: list[dict[str, Any]], *, session_path: str | Path | None) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if session_path:
        try:
            with open(session_path, "r", encoding="utf-8") as f:
                first = json.loads(f.readline())
                if first.get("type") == "session":
                    meta = {k: first.get(k) for k in ("session_id", "started_ts", "started_at")}
        except (OSError, ValueError):
            pass
    return {
        "application": APP_TITLE,
        "version": f"{APP_NAME_EN} {pricing.APP_VERSION}",
        "exported_at": now_cn().isoformat(timespec="seconds"),
        "session": meta,
        "scope": "仅包含本次画布此刻筛选后可见的轮次；不可见记录不在本文件中。",
        "summary": summary(rows),
        "currency_note": PRICING_DISCLAIMER,
        "pricing_snapshot": PRICING_SNAPSHOT_ID,
        "records": [row_to_export(r) for r in rows],
    }


def export_json_bytes(rows: list[dict[str, Any]], *, session_path: str | Path | None) -> bytes:
    payload = export_payload(rows, session_path=session_path)
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

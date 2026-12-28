#!/usr/bin/env python3
"""从 DSH 自己写的会话日志里抄出每轮 Token 用量（不装插件的退路）。

DSH 的 `assistant/message` 事件带 `inputTokens`（未命中）、
`cacheReadTokens`（命中）、`outputTokens`（输出）和 `totalTokens`。
本模块只读这些用量和时间字段，不读出、不保存对话正文。

按根会话的 `turn`（用户发出的一句话到这一轮回复完成）归并，
把落在场次窗口内的同一轮模型调用合为一行。子会话按 `parentSession`
归属到根会话，再按调用的 `step/start` 时间放进根会话的对应轮。
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

try:
    from . import core
except ImportError:  # 直接运行 app.py 时
    import core

DSH_SESSIONS_ROOT = Path.home() / ".dsh" / "sessions"
DSH_CREDENTIALS = Path.home() / ".dsh" / ".credentials.yaml"

# 只为解析最近仍在写的文件；老文件不会参与本轮时间窗。
_CANDIDATE_SLACK_SEC = 86_400.0
_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}


def clear_cache() -> None:
    _CACHE.clear()


def _read_key_refs() -> dict[str, str]:
    """读取 DSH 本地 Key 引用，只在内存里算指纹，不返回、不输出原文。"""
    try:
        import yaml  # 本机 Python 已带 PyYAML
        raw = yaml.safe_load(DSH_CREDENTIALS.read_text(encoding="utf-8"))
        refs = raw.get("refs") if isinstance(raw, dict) else None
        if isinstance(refs, dict):
            return {str(k): str(v) for k, v in refs.items() if isinstance(v, str) and v.strip()}
    except Exception:
        pass
    return {}


def current_dsh_keyfp() -> str:
    """DSH 官方 provider 默认用 DEEPSEEK_API_KEY；只按这个引用归属。

    日志本身不记录请求头里的 Key，因此这里得到的是“DSH 当前配置使用的 Key”
    的指纹，不是每个请求逐一从网络头观测到的指纹。
    """
    refs = _read_key_refs()
    key = refs.get("DEEPSEEK_API_KEY")
    return core.fingerprint(key) if key else ""


def _open_session(path: Path):
    if path.name.lower().endswith(".zstd"):
        from compression import zstd
        return zstd.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open("r", encoding="utf-8", errors="replace")


def _new_turn() -> dict[str, Any]:
    return {"start_ms": None, "end_ms": None, "ended": False, "steps": {}}


def _parse_session(path: Path) -> dict[str, Any]:
    """Parse one DSH session file into metadata and usage records only."""
    result: dict[str, Any] = {
        "path": str(path),
        "session_id": path.parent.name,
        "parent": None,
        "origin": None,
        "depth": 0,
        "turns": {},
        "records": [],
    }
    raw_turns: dict[int, dict[str, Any]] = {}
    try:
        f = _open_session(path)
    except Exception:
        return result
    try:
        with f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(obj, dict):
                    continue
                typ = obj.get("type")
                if typ == "session":
                    result["session_id"] = str(obj.get("id") or result["session_id"])
                    result["parent"] = obj.get("parentSession")
                    result["origin"] = obj.get("origin")
                    try:
                        result["depth"] = int(obj.get("delegationDepth") or 0)
                    except (TypeError, ValueError):
                        result["depth"] = 0
                    continue
                if typ not in ("turn/start", "step/start", "assistant/message", "turn/end"):
                    continue
                data = obj.get("data")
                if not isinstance(data, dict):
                    continue
                try:
                    turn_no = int(data.get("turn"))
                except (TypeError, ValueError):
                    continue
                turn = raw_turns.setdefault(turn_no, _new_turn())
                ev_time = obj.get("time")
                if not isinstance(ev_time, (int, float)):
                    continue
                ev_time = int(ev_time)
                if typ == "turn/start":
                    turn["start_ms"] = ev_time
                elif typ == "turn/end":
                    turn["end_ms"] = ev_time
                    turn["ended"] = True
                elif typ == "step/start":
                    try:
                        step_no = int(data.get("step"))
                    except (TypeError, ValueError):
                        continue
                    turn["steps"].setdefault(step_no, {})["start_ms"] = ev_time
                elif typ == "assistant/message":
                    usage = data.get("usage")
                    if not isinstance(usage, dict):
                        continue
                    try:
                        step_no = int(data.get("step"))
                    except (TypeError, ValueError):
                        continue
                    msg = data.get("message") if isinstance(data.get("message"), dict) else {}
                    src = msg.get("source") if isinstance(msg.get("source"), dict) else {}
                    model = str(src.get("model") or "unknown")
                    provider = str(src.get("provider") or "")
                    record = {
                        "session_key": result["session_id"],
                        "turn_no": turn_no,
                        "step_no": step_no,
                        "start_ms": int(turn["steps"].get(step_no, {}).get("start_ms") or ev_time),
                        "end_ms": ev_time,
                        "model": model,
                        "provider": provider,
                        "hit": max(0, int(usage.get("cacheReadTokens") or 0)),
                        "miss": max(0, int(usage.get("inputTokens") or 0)),
                        "output": max(0, int(usage.get("outputTokens") or 0)),
                        "cache_write": max(0, int(usage.get("cacheWriteTokens") or 0)),
                        "total": max(0, int(usage.get("totalTokens") or 0)),
                    }
                    if not record["total"]:
                        record["total"] = record["hit"] + record["miss"] + record["output"]
                    result["records"].append(record)
    except Exception:
        # 正在追加写的 .zstd 可能暂时读到不完整帧；保留已解析的前缀，下个周期再读。
        pass
    result["turns"] = raw_turns
    return result


def _load_recent(sessions_root: Path, since_ts: float) -> dict[str, dict[str, Any]]:
    """Return recently modified session logs; cache by (mtime, size)."""
    cutoff = since_ts - _CANDIDATE_SLACK_SEC
    loaded: dict[str, dict[str, Any]] = {}
    root = Path(sessions_root)
    try:
        candidates = list(root.glob("*/*/session.v4.jsonl.zstd"))
        candidates += list(root.glob("*/*/session*.jsonl"))
    except OSError:
        candidates = []
    for path in candidates:
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            continue
        sig = (st.st_mtime_ns, st.st_size)
        key = str(path.resolve())
        cached = _CACHE.get(key)
        if cached and cached[0] == sig:
            data = cached[1]
        else:
            data = _parse_session(path)
            _CACHE[key] = (sig, data)
        loaded[str(data["session_id"])] = data
    return loaded


def _descendants(sessions: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    children: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for data in sessions.values():
        parent = data.get("parent")
        if parent:
            children[str(parent)].append(data)
    return children


def _collect_root_records(
    root: dict[str, Any],
    children: dict[str, list[dict[str, Any]]],
) -> tuple[dict[int, list[dict[str, Any]]], dict[int, dict[str, Any]]]:
    """把根会话自己和后代会话的模型调用归到根会话的轮里。"""
    turns = root["turns"]
    ordered = sorted(
        ((no, t) for no, t in turns.items() if t.get("start_ms") is not None),
        key=lambda kv: kv[1]["start_ms"],
    )
    assigned: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for rec in root["records"]:
        if rec["turn_no"] in turns:
            assigned[rec["turn_no"]].append(dict(rec, child=False))

    def walk(session: dict[str, Any], seen: set[str]) -> Iterable[dict[str, Any]]:
        key = str(session["session_id"])
        if key in seen:
            return
        seen.add(key)
        for child in children.get(key, []):
            yield from walk(child, seen)
            yield child

    # 空集合起步：若一开始就把根放进 seen，生成器会在第一行直接 return。
    descendants = list(walk(root, set()))
    for child in descendants:
        for rec in child["records"]:
            t = rec["start_ms"]
            owner = None
            for no, turn in ordered:
                lo = turn["start_ms"]
                hi = turn["end_ms"]
                if lo <= t and (hi is None or t <= hi):
                    owner = no
                    break
            if owner is not None:
                assigned[owner].append(dict(rec, child=True, child_id=child["session_id"]))
    return assigned, turns


def _make_row(
    root: dict[str, Any], turn_no: int, recs: list[dict[str, Any]]
) -> dict[str, Any] | None:
    if not recs:
        return None
    hit = sum(int(r.get("hit") or 0) for r in recs)
    miss = sum(int(r.get("miss") or 0) for r in recs)
    output = sum(int(r.get("output") or 0) for r in recs)
    total = sum(int(r.get("total") or 0) for r in recs)
    models = Counter(str(r.get("model") or "unknown") for r in recs)
    return {
        "type": "turn",
        "turn_id": f"dsh:{root['session_id']}:{turn_no}",
        "ts_start": min(r["start_ms"] for r in recs) / 1000.0,
        "ts_end": max(r["end_ms"] for r in recs) / 1000.0,
        "source": "dsh",
        "model": models.most_common(1)[0][0],
        "hit": hit,
        "miss": miss,
        "output": output,
        "total": total,
        "calls": len(recs),
    }


def collect_turns(
    since_ts: float,
    until_ts: float | None = None,
    *,
    include_open: bool = False,
    sessions_root: str | Path = DSH_SESSIONS_ROOT,
) -> list[dict[str, Any]]:
    """Return all root-session turn rows whose included calls started in window."""
    since_ms = float(since_ts) * 1000.0
    until_ms = None if until_ts is None else float(until_ts) * 1000.0
    sessions = _load_recent(Path(sessions_root), since_ts)
    children = _descendants(sessions)
    roots = [
        d for d in sessions.values()
        if not d.get("parent") and (d.get("origin") != "subagent") and int(d.get("depth") or 0) == 0
    ]
    rows: list[dict[str, Any]] = []
    for root in roots:
        assigned, turns = _collect_root_records(root, children)
        for turn_no, recs in assigned.items():
            turn = turns.get(turn_no, {})
            if not turn.get("ended") and not include_open:
                continue
            kept = []
            for rec in recs:
                t = rec["start_ms"]
                if t < since_ms:
                    continue
                if until_ms is not None and t > until_ms:
                    continue
                kept.append(rec)
            row = _make_row(root, turn_no, kept)
            if row is not None:
                rows.append(row)
    rows.sort(key=lambda r: float(r.get("ts_start") or 0))
    return rows


def ingest_dsh(
    session_path: str | Path | None,
    *,
    since_ts: float,
    until_ts: float | None = None,
    keyfp: str | None = None,
    include_open: bool = False,
    sessions_root: str | Path = DSH_SESSIONS_ROOT,
) -> int:
    """把符合时间窗的 DSH 轮写入当前场次，按轮幂等去重。

    DSH 的日志不记录每个请求带的 Key。这里只在该日志确实来自**当前**
    DSH 配置的 DEEPSEEK_API_KEY 时，才把它的用量算到用户填的指纹下；
    否则宁可不记，也不能把另一把 Key 的花费记混。
    """
    if not session_path:
        return 0
    configured_fp = current_dsh_keyfp().strip().lower()
    requested_fp = configured_fp if keyfp is None else str(keyfp).strip().lower()
    # 没有配置凭据、用户没填 Key，或填的 Key 不是 DSH 正在使用的那一把，
    # 都不能给 DSH 日志贴一个假的归属。
    if not configured_fp or not requested_fp or requested_fp != configured_fp:
        return 0
    keyfp = requested_fp
    path = Path(session_path)
    existing = {core._ingest_key(r) for r in core.read_turns(path)}
    rows = collect_turns(since_ts, until_ts, include_open=include_open, sessions_root=sessions_root)
    added: list[dict[str, Any]] = []
    for raw in rows:
        raw = dict(raw, keyfp=keyfp)
        prepared = core.prepare_turn(raw)
        if prepared is None:
            continue
        key = core._ingest_key(prepared)
        if key in existing:
            continue
        existing.add(key)
        raw["ts_start"] = prepared["ts_start"]
        raw["ts_end"] = prepared["ts_end"]
        added.append(raw)
    if not added:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for row in added:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    return len(added)

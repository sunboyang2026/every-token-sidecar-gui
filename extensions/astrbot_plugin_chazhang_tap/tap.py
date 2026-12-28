"""查帐每一笔 · AstrBot 旁路观测核心（纯标准库，可离线单测）。

设计红线：
- 只观察：不重建请求/客户端、不改 route、不改返回对象、不吞异常。
- 不保存 prompt / 回复正文；只保留 usage、model、时间、key 指纹、调用栈定位。
- 任何观测代码自身出错都只记诊断，绝不影响 AstrBot 正常回复。
"""

from __future__ import annotations

import asyncio
import collections
import contextvars
import hashlib
import importlib
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

KEY_PREFIX = "chazhang-key-v1:"


def _default_app_home() -> str:
    override = os.environ.get("EVERYTOKEN_HOME", "").strip()
    if override:
        return os.path.expanduser(os.path.expandvars(override))
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if sys.platform == "win32" and local:
        return os.path.join(local, "EveryTokenSidecarGUI")
    return os.path.join(os.path.expanduser("~"), ".everytoken-sidecar-gui")


APP_HOME = _default_app_home()
_DATA_DIR = os.path.join(APP_HOME, "data")
DEFAULT_INBOX = os.path.join(_DATA_DIR, "inbox", "qq_turns.jsonl")
DEFAULT_DIAG = os.path.join(_DATA_DIR, "logs", "qq_tap_diagnostics.jsonl")
DEFAULT_STATE = os.path.join(_DATA_DIR, "state.json")

DEFAULT_AUX_MARKERS = (
    "astrbot/core/agent/context/compressor.py",
    "agent_sub_stages/webchat.py",
    "companion_v2/memory/reflection.py",
    "companion_v2/memory/reflection_recovery.py",
)

# 当前 asyncio 上下文（每事件一个 task）里正在进行的 turn_id。
ACTIVE_TURN: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "chazhang_active_turn", default=None
)


def _norm_path(path: str) -> str:
    return str(path).replace("\\", "/").lower()


def _message_id(event: Any) -> str:
    for holder in (getattr(event, "message_obj", None), event):
        if holder is None:
            continue
        try:
            mid = getattr(holder, "message_id", None)
        except Exception:
            mid = None
        if mid is not None and str(mid) != "":
            return str(mid)
    return ""


def _stack_info(aux_markers: tuple[str, ...]) -> tuple[bool, str]:
    """返回 (是否辅助调用, 最近一处 astrbot/companion_v2 调用栈定位)。不取源码行文本。"""
    try:
        frames = traceback.extract_stack(limit=120)
    except Exception:
        return False, ""
    aux = False
    caller = ""
    markers = tuple(_norm_path(m) for m in aux_markers)
    for frame in reversed(frames):
        p = _norm_path(frame.filename)
        if not aux and any(m in p for m in markers):
            aux = True
        if not caller:
            for key in ("/astrbot/", "/companion_v2/"):
                if key in p:
                    caller = f"{key.strip('/')}/{p.split(key, 1)[1]}:{frame.lineno}"
                    break
        if aux and caller:
            break
    return aux, caller[:260]


def keyfp_from_headers(headers: Any) -> str:
    """SHA-256('chazhang-key-v1:' + 实际 API Key) 的前 32 位 hex；绝不保存 key 原文。"""
    if headers is None:
        return ""
    auth = ""
    for name in ("authorization", "Authorization", "x-api-key", "X-API-Key", "api-key"):
        try:
            value = headers.get(name)
        except Exception:
            value = None
        if value:
            auth = str(value)
            break
    if not auth:
        return ""
    auth = auth.strip()
    parts = auth.split(None, 1)
    if len(parts) == 2 and parts[0].lower() in ("bearer", "token"):
        key = parts[1].strip()
    else:
        key = auth
    if not key:
        return ""
    return hashlib.sha256((KEY_PREFIX + key).encode("utf-8")).hexdigest()[:32]


def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    try:
        s = str(v).strip()
        if s and s.lstrip("-").isdigit():
            return int(s)
    except Exception:
        pass
    return None


def normalize_usage(usage: Any) -> Optional[tuple[int, int, int, int]]:
    """(miss, hit, output, total)。miss 恒等于 uncached prompt = prompt - hit。"""
    if not isinstance(usage, dict):
        return None
    prompt = _int(usage.get("prompt_tokens"))
    completion = _int(usage.get("completion_tokens"))
    total = _int(usage.get("total_tokens"))
    details = usage.get("prompt_tokens_details")
    if not isinstance(details, dict):
        details = {}
    hit = _int(usage.get("prompt_cache_hit_tokens"))
    if hit is None:
        hit = _int(details.get("cached_tokens"))
    if prompt is None:
        if total is not None and completion is not None:
            prompt = total - completion
    if completion is None:
        if total is not None and prompt is not None:
            completion = total - prompt
    if prompt is None or completion is None:
        return None
    if prompt < 0 or completion < 0:
        return None
    if hit is None:
        hit = 0
    hit = max(0, min(hit, prompt))
    miss = prompt - hit  # 以 prompt 为准，保证 miss + hit == prompt
    if total is None or total < 0:
        total = prompt + completion
    return miss, hit, completion, total


def parse_sse_usage(body: bytes) -> tuple[Optional[dict], str]:
    """从 SSE 响应体找最后一次出现的 usage（不保留正文）。"""
    last_usage = None
    last_model = ""
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith(":"):
            continue
        if s.startswith("data:"):
            payload = s[5:].strip()
        elif s.startswith("{"):
            payload = s
        else:
            continue
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if isinstance(obj.get("usage"), dict):
            last_usage = obj["usage"]
        if obj.get("model"):
            last_model = str(obj.get("model"))
    return last_usage, last_model


def _json_usage(content: Any) -> tuple[Optional[dict], str]:
    if isinstance(content, (bytes, bytearray)):
        try:
            obj = json.loads(content.decode("utf-8", "replace"))
        except Exception:
            return None, ""
    elif isinstance(content, str):
        try:
            obj = json.loads(content)
        except Exception:
            return None, ""
    else:
        return None, ""
    if not isinstance(obj, dict):
        return None, ""
    usage = obj.get("usage")
    return (usage if isinstance(usage, dict) else None), str(obj.get("model") or "")


def _request_path(request: Any) -> str:
    try:
        url = getattr(request, "url", None)
        return str(getattr(url, "path", "") or "")
    except Exception:
        return ""


def _header(headers: Any, name: str) -> str:
    try:
        value = headers.get(name)
        if value is not None:
            return str(value)
    except Exception:
        pass
    return ""


def _is_chat_completions(path: str) -> bool:
    return path.rstrip("/").endswith("/chat/completions")


@dataclass
class CallRecord:
    ts_start: float
    ts_end: float
    model: str
    miss: int
    hit: int
    output: int
    total: int
    keyfp: str
    aux: bool = False
    caller: str = ""


@dataclass
class Turn:
    turn_id: str
    message_id: str
    kind: str
    ts_start: float
    event: Any = None
    event_ids: set = field(default_factory=set)
    task_ids: set = field(default_factory=set)
    calls: list = field(default_factory=list)
    fallback_handle: Any = None
    fallback_scheduled: bool = False


class Observer:
    """一个插件实例的观测状态机：开轮 → 归并 HTTP calls → after_message_sent 收尾落盘。"""

    def __init__(
        self,
        inbox_path: Optional[str] = None,
        diag_path: Optional[str] = None,
        state_path: Optional[str] = None,
        *,
        fallback_sec: Optional[float] = None,
        aux_markers: Optional[tuple[str, ...]] = None,
        heartbeat_max_age: float = 60.0,
        max_open_turns: int = 200,
        turn_ttl: float = 900.0,
        clock=time.time,
    ) -> None:
        self.inbox_path = (
            inbox_path
            or os.environ.get("CHAZHANG_QQ_TAP_INBOX")
            or DEFAULT_INBOX
        )
        self.diag_path = (
            diag_path
            or os.environ.get("CHAZHANG_QQ_TAP_DIAG")
            or DEFAULT_DIAG
        )
        if state_path is None:
            state_path = os.environ.get("CHAZHANG_QQ_TAP_STATE", DEFAULT_STATE)
        # 显式 state_path="" 表示跳过保护（仅供离线性测试/演练）。
        self.state_path: Optional[str] = state_path or None
        if fallback_sec is None:
            try:
                fallback_sec = float(os.environ.get("CHAZHANG_QQ_TAP_FALLBACK_SEC", "20"))
            except Exception:
                fallback_sec = 20.0
        self.fallback_sec = max(0.0, float(fallback_sec))
        env_markers = os.environ.get("CHAZHANG_QQ_TAP_AUX_MARKERS", "")
        if aux_markers is None and env_markers:
            aux_markers = tuple(m.strip() for m in env_markers.split(";") if m.strip())
        self.aux_markers = tuple(aux_markers or DEFAULT_AUX_MARKERS)
        self.heartbeat_max_age = float(heartbeat_max_age)
        self.max_open_turns = int(max_open_turns)
        self.turn_ttl = float(turn_ttl)
        self._clock = clock
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self.turns: dict[str, Turn] = {}
        self.event_map: dict[int, str] = {}
        self.mid_map: dict[str, str] = {}
        self.task_map: dict[int, str] = {}
        self.enabled = True

    # ---------- 事件生命周期 ----------

    def open_turn(self, event: Any, now: Optional[float] = None) -> Optional[str]:
        """on_waiting_llm_request 时调用：每个进入回复流程的事件先占一个空 turn。

        真正落盘只在收到用户可见回复边界（after_message_sent）或兜底时发生；
        空 turn（群聊旁听、无模型调用）不会写盘。
        """
        if not self.enabled:
            return None
        now = float(self._clock() if now is None else now)
        mid = _message_id(event)
        kind = "proactive" if mid.startswith("proactive:") else "user"
        eid = id(event)
        task_id = None
        try:
            task = asyncio.current_task()
            if task is not None:
                task_id = id(task)
        except Exception:
            task_id = None
        with self._lock:
            old = self.event_map.get(eid)
            if old is not None and old in self.turns:
                turn = self.turns[old]
                turn.event = event
                if task_id is not None:
                    turn.task_ids.add(task_id)
                    self.task_map[task_id] = old
                ACTIVE_TURN.set(old)
                return old
            self._gc_locked(now)
            safe = re.sub(r"[^A-Za-z0-9_.:-]+", "_", mid)[:80] or "nomsg"
            tid = f"qq-{kind}-{safe}-{int(now * 1000)}-{uuid.uuid4().hex[:6]}"
            turn = Turn(
                turn_id=tid,
                message_id=mid,
                kind=kind,
                ts_start=now,
                event=event,
                event_ids={eid},
                task_ids=set(),
            )
            self.turns[tid] = turn
            self.event_map[eid] = tid
            if mid:
                self.mid_map[mid] = tid
            if task_id is not None:
                turn.task_ids.add(task_id)
                self.task_map[task_id] = tid
            ACTIVE_TURN.set(tid)
            return tid

    def close_turn(
        self, event: Any, now: Optional[float] = None, reason: str = "after_message_sent"
    ) -> Optional[dict]:
        """after_message_sent：实际用户可见发送完成，收尾并写一行 turn。"""
        now = float(self._clock() if now is None else now)
        with self._lock:
            tid = self.event_map.get(id(event)) or ACTIVE_TURN.get()
            if not tid or tid not in self.turns:
                return None
            return self._finish_turn_locked(tid, now, reason)

    def arm_fallback(self, event: Any) -> bool:
        """on_llm_response 时兜底：若 after_message_sent 未到，延迟收尾（默认 20s）。

        after_message_sent 是优先边界；兜底只处理少数 lost-hook 情况，诊断里标明
        closed_by=fallback，ts_end 取最后一次已计 usage 调用的结束时刻。
        """
        if not self.enabled or self.fallback_sec <= 0:
            return False
        tid = None
        with self._lock:
            tid = self.event_map.get(id(event)) or ACTIVE_TURN.get()
            if not tid or tid not in self.turns:
                return False
            turn = self.turns[tid]
            if turn.fallback_scheduled:
                return True
            turn.fallback_scheduled = True
            try:
                loop = asyncio.get_running_loop()
            except Exception:
                return False
            handle = loop.call_later(self.fallback_sec, self._fallback_fire, tid)
            turn.fallback_handle = handle
            return True

    def _fallback_fire(self, tid: str) -> None:
        try:
            with self._lock:
                turn = self.turns.get(tid)
                if turn is None:
                    return
                counted = [c for c in turn.calls if not c.aux]
                end = max([c.ts_end for c in counted], default=self._clock())
                self._finish_turn_locked(tid, max(end, turn.ts_start), "fallback_on_llm_response")
        except Exception:
            pass

    def _finish_turn_locked(self, tid: str, now: float, reason: str) -> Optional[dict]:
        turn = self.turns.pop(tid, None)
        if turn is None:
            return None
        handle, turn.fallback_handle = turn.fallback_handle, None
        if handle is not None:
            try:
                handle.cancel()
            except Exception:
                pass
        for eid in list(turn.event_ids):
            if self.event_map.get(eid) == tid:
                self.event_map.pop(eid, None)
        for task_id in list(turn.task_ids):
            if self.task_map.get(task_id) == tid:
                self.task_map.pop(task_id, None)
        if turn.message_id and self.mid_map.get(turn.message_id) == tid:
            self.mid_map.pop(turn.message_id, None)
        if ACTIVE_TURN.get() == tid:
            ACTIVE_TURN.set(None)

        counted = [c for c in turn.calls if not c.aux]
        aux = [c for c in turn.calls if c.aux]
        if aux:
            self._diag_locked(
                "aux_excluded",
                turn_id=tid,
                calls=len(aux),
                hit=sum(c.hit for c in aux),
                miss=sum(c.miss for c in aux),
                output=sum(c.output for c in aux),
            )
        if not counted:
            self._diag_locked("turn_dropped_no_counted_calls", turn_id=tid, close_reason=reason)
            return None

        key_counts = collections.Counter(c.keyfp for c in counted if c.keyfp)
        if not key_counts:
            self._diag_locked("turn_dropped_no_keyfp", turn_id=tid, close_reason=reason)
            return None
        keyfp = key_counts.most_common(1)[0][0]
        if len(key_counts) > 1:
            self._diag_locked("mixed_keyfp", turn_id=tid, counts=dict(key_counts))

        models: list[str] = []
        for c in counted:
            m = c.model or "unknown"
            if m not in models:
                models.append(m)

        max_call_end = max(c.ts_end for c in counted)
        if reason.startswith("fallback"):
            ts_end = max(max_call_end, turn.ts_start)
        else:
            ts_end = max(float(now), max_call_end, turn.ts_start)
        ts_start = min([turn.ts_start] + [c.ts_start for c in counted])

        row = {
            "type": "turn",
            "source": "qq",
            "turn_id": tid,
            "ts_start": round(float(ts_start), 3),
            "ts_end": round(float(ts_end), 3),
            "model": " + ".join(models),
            "miss": int(sum(c.miss for c in counted)),
            "hit": int(sum(c.hit for c in counted)),
            "output": int(sum(c.output for c in counted)),
            "total": int(sum(c.total for c in counted)),
            "calls": int(len(counted)),
            "keyfp": keyfp,
        }

        ok, why = self._guard_ok(float(ts_start), now=float(now))
        if not ok:
            self._diag_locked("turn_dropped_guard", turn_id=tid, guard=why)
            return None
        try:
            self._append_jsonl(self.inbox_path, row)
        except Exception as exc:
            self._diag_locked("inbox_write_error", turn_id=tid, error_type=type(exc).__name__)
            return None
        if reason.startswith("fallback"):
            self._diag_locked("turn_closed_by_fallback", turn_id=tid, ts_end=row["ts_end"])
        return row

    def _gc_locked(self, now: float) -> None:
        expired = [tid for tid, t in self.turns.items() if now - t.ts_start > self.turn_ttl]
        if len(self.turns) - len(expired) >= self.max_open_turns:
            ordered = sorted(self.turns.items(), key=lambda kv: kv[1].ts_start)
            need = len(self.turns) - len(expired) - self.max_open_turns + 1
            expired.extend(tid for tid, _ in ordered[: max(0, need)])
        for tid in set(expired):
            turn = self.turns.get(tid)
            if turn is None:
                continue
            self._diag_locked("turn_expired", turn_id=tid, calls=len(turn.calls))
            handle = turn.fallback_handle
            if handle is not None:
                try:
                    handle.cancel()
                except Exception:
                    pass
            self.turns.pop(tid, None)
            for eid in list(turn.event_ids):
                if self.event_map.get(eid) == tid:
                    self.event_map.pop(eid, None)
            for task_id in list(turn.task_ids):
                if self.task_map.get(task_id) == tid:
                    self.task_map.pop(task_id, None)
            if turn.message_id and self.mid_map.get(turn.message_id) == tid:
                self.mid_map.pop(turn.message_id, None)
            if ACTIVE_TURN.get() == tid:
                ACTIVE_TURN.set(None)

    # ---------- HTTP 观测入口（由 httpx patch 调用） ----------

    def _current_turn_id(self) -> Optional[str]:
        tid = ACTIVE_TURN.get()
        if tid:
            return tid
        try:
            task = asyncio.current_task()
        except Exception:
            task = None
        if task is not None:
            tid = self.task_map.get(id(task))
            if tid:
                return tid
        # AstrBot 的模型调用有时被派到没有继承 ContextVar 的新 task（实测网页
        # 聊天就是这样）。若此刻只有一个尚未收尾的 turn，把它当作唯一归属；
        # 多个同时开着时宁可不猜，诊断会记 orphan_call，不能混到别的轮上。
        with self._lock:
            now = float(self._clock())
            candidates = [
                t for t in self.turns.values()
                if t.ts_start <= now and now - t.ts_start <= self.turn_ttl
            ]
            if len(candidates) == 1:
                return candidates[0].turn_id
        return None

    def begin_http(self, request: Any) -> Optional[dict]:
        """若有归属 turn 则返回本次请求的观测上下文；否则只记 orphan 诊断并返回 None。"""
        if not self.enabled:
            return None
        path = _request_path(request)
        if not _is_chat_completions(path):
            return None
        body: dict = {}
        try:
            raw = getattr(request, "content", b"") or b""
            if isinstance(raw, (bytes, bytearray)):
                parsed = json.loads(bytes(raw).decode("utf-8", "replace"))
                if isinstance(parsed, dict):
                    body = parsed
            elif isinstance(raw, str) and raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    body = parsed
        except Exception:
            body = {}
        try:
            headers = getattr(request, "headers", None)
            keyfp = keyfp_from_headers(headers)
            stream_opts = body.get("stream_options")
            include_usage = bool(
                isinstance(stream_opts, dict) and stream_opts.get("include_usage")
            )
            stream = bool(body.get("stream")) or include_usage
            model = str(body.get("model") or "")
            try:
                aux, caller = _stack_info(self.aux_markers)
            except Exception:
                aux, caller = False, ""
            tid = self._current_turn_id()
            if not tid or tid not in self.turns:
                self.diag(
                    "orphan_call",
                    model=model,
                    stream=stream,
                    aux=aux,
                    caller=caller,
                    keyfp=keyfp,
                )
                return None
            return {
                "turn_id": tid,
                "ts_start": float(self._clock()),
                "model": model,
                "stream": stream,
                "include_usage": include_usage,
                "keyfp": keyfp,
                "aux": aux,
                "caller": caller,
            }
        except Exception as exc:
            self.diag_safe("begin_http_error", error_type=type(exc).__name__)
            return None

    async def attach_http_response(self, response: Any, ctx: dict) -> None:
        """调用原 send 成功后：非流式读已读 content；流式包 aiter_bytes（原样转发）。"""
        try:
            status = _int(getattr(response, "status_code", 200))
            if status is None:
                status = 200
            if status >= 400:
                self.diag(
                    "http_error_status",
                    status=status,
                    model=ctx.get("model", ""),
                    caller=ctx.get("caller", ""),
                    turn_id=ctx.get("turn_id", ""),
                )
                return
            ctype = _header(getattr(response, "headers", None), "content-type").lower()
            is_stream = bool(ctx.get("stream")) or ("text/event-stream" in ctype)
            if not is_stream:
                try:
                    content = getattr(response, "content", b"")
                except Exception:
                    content = None
                if content is None:
                    try:
                        aread = getattr(response, "aread", None)
                        if aread is not None:
                            await aread()
                        content = getattr(response, "content", b"")
                    except Exception as exc:
                        self.diag(
                            "response_read_error",
                            error_type=type(exc).__name__,
                            caller=ctx.get("caller", ""),
                            turn_id=ctx.get("turn_id", ""),
                        )
                        return
                usage, model = _json_usage(content)
                if usage is None:
                    self.diag(
                        "response_no_usage",
                        status=status,
                        model=ctx.get("model", ""),
                        caller=ctx.get("caller", ""),
                        turn_id=ctx.get("turn_id", ""),
                    )
                    return
                self._record_usage(ctx, usage, model, float(self._clock()))
            else:
                self._wrap_stream(response, ctx)
        except Exception as exc:
            self.diag_safe(
                "attach_response_error",
                error_type=type(exc).__name__,
                turn_id=ctx.get("turn_id", ""),
            )

    def _wrap_stream(self, response: Any, ctx: dict) -> None:
        orig = getattr(response, "aiter_bytes", None)
        if not callable(orig):
            self.diag(
                "stream_unsupported",
                caller=ctx.get("caller", ""),
                turn_id=ctx.get("turn_id", ""),
            )
            return
        state = {"buf": bytearray(), "finished": False}

        async def _wrapped_aiter_bytes(*args: Any, **kwargs: Any):
            completed = False
            try:
                async for chunk in orig(*args, **kwargs):
                    try:
                        state["buf"].extend(chunk)
                    except Exception:
                        pass
                    yield chunk
                completed = True
            finally:
                if not state["finished"]:
                    state["finished"] = True
                    try:
                        if completed:
                            body = bytes(state["buf"])
                            usage, model = parse_sse_usage(body)
                            if usage is None:
                                self.diag(
                                    "stream_no_usage",
                                    model=ctx.get("model", ""),
                                    include_usage=bool(ctx.get("include_usage")),
                                    bytes=len(body),
                                    caller=ctx.get("caller", ""),
                                    turn_id=ctx.get("turn_id", ""),
                                )
                            else:
                                self._record_usage(ctx, usage, model, float(self._clock()))
                        else:
                            self.diag(
                                "stream_abandoned",
                                bytes=len(state["buf"]),
                                caller=ctx.get("caller", ""),
                                turn_id=ctx.get("turn_id", ""),
                            )
                    except Exception as exc:
                        self.diag_safe(
                            "finish_stream_error",
                            error_type=type(exc).__name__,
                            turn_id=ctx.get("turn_id", ""),
                        )

        try:
            setattr(response, "aiter_bytes", _wrapped_aiter_bytes)
        except Exception as exc:
            self.diag(
                "stream_wrap_error",
                error_type=type(exc).__name__,
                caller=ctx.get("caller", ""),
                turn_id=ctx.get("turn_id", ""),
            )

    def _record_usage(self, ctx: dict, usage: dict, response_model: str, ts_end: float) -> None:
        norm = normalize_usage(usage)
        if norm is None:
            self.diag(
                "usage_unrecognized",
                caller=ctx.get("caller", ""),
                turn_id=ctx.get("turn_id", ""),
            )
            return
        miss, hit, output, total = norm
        model = str(response_model or ctx.get("model") or "")
        with self._lock:
            turn = self.turns.get(ctx.get("turn_id", ""))
            if turn is None:
                self.diag_safe(
                    "orphan_usage",
                    turn_id=ctx.get("turn_id", ""),
                    caller=ctx.get("caller", ""),
                    model=model,
                    total=total,
                )
                return
            rec = CallRecord(
                ts_start=float(ctx.get("ts_start") or ts_end),
                ts_end=float(ts_end),
                model=model,
                miss=miss,
                hit=hit,
                output=output,
                total=total,
                keyfp=str(ctx.get("keyfp") or ""),
                aux=bool(ctx.get("aux")),
                caller=str(ctx.get("caller") or ""),
            )
            turn.calls.append(rec)

    # ---------- 写盘 & 诊断 ----------

    def _guard_ok(self, ts_start: float, now: Optional[float] = None) -> tuple[bool, str]:
        if self.state_path is None:
            return True, ""
        try:
            with open(self.state_path, "r", encoding="utf-8-sig") as f:
                state = json.load(f)
        except FileNotFoundError:
            return False, "state_missing"
        except Exception:
            return False, "state_read_error"
        if not isinstance(state, dict) or state.get("active") is not True:
            return False, "inactive"
        hb = _number(state.get("heartbeat_ts", state.get("heartbeat")))
        started = _number(state.get("started_ts"))
        if hb is None or started is None:
            return False, "state_fields_missing"
        if now is None:
            now = float(self._clock())
        if now - hb > self.heartbeat_max_age:
            return False, "stale_heartbeat"
        if ts_start < started:
            return False, "before_start"
        return True, ""

    def diag(self, reason: str, **fields: Any) -> None:
        """诊断只含元信息（类型、计数、调用栈定位、key 指纹），绝不含正文/密钥原文。"""
        try:
            payload = {"type": "diag", "ts": round(float(self._clock()), 3), "reason": str(reason)}
            for k, v in fields.items():
                if isinstance(v, (str, int, float, bool)) or v is None:
                    payload[k] = v
                elif isinstance(v, dict):
                    payload[k] = {str(a): b for a, b in v.items() if isinstance(b, (str, int, float, bool))}
            self._append_jsonl(self.diag_path, payload)
        except Exception:
            pass

    def diag_safe(self, reason: str, **fields: Any) -> None:
        self.diag(reason, **fields)

    def _diag_locked(self, reason: str, **fields: Any) -> None:
        self.diag(reason, **fields)

    def _append_jsonl(self, path: str, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        parent = os.path.dirname(os.path.abspath(path))
        with self._write_lock:
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(data)

    def shutdown(self) -> None:
        """插件 terminate 时调用：取消兜底定时器；不写半截 turn（未到可见边界）。"""
        self.enabled = False
        with self._lock:
            for turn in list(self.turns.values()):
                handle = turn.fallback_handle
                if handle is not None:
                    try:
                        handle.cancel()
                    except Exception:
                        pass
                    turn.fallback_handle = None
            self.turns.clear()
            self.event_map.clear()
            self.mid_map.clear()
            self.task_map.clear()

    def stats(self) -> dict:
        with self._lock:
            return {
                "open_turns": len(self.turns),
                "calls_buffered": sum(len(t.calls) for t in self.turns.values()),
            }


def _number(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# httpx / httpx2 AsyncClient.send 旁路
# ---------------------------------------------------------------------------


async def _observed_send(holder: dict, client: Any, request: Any, *args: Any, **kwargs: Any):
    obs: Optional[Observer] = holder.get("observer")
    orig = holder["orig"]
    ctx = None
    if obs is not None:
        try:
            ctx = obs.begin_http(request)
        except Exception:
            ctx = None
    try:
        response = await orig(client, request, *args, **kwargs)
    except BaseException:
        # 原样抛出；不吞、不改异常、不把失败尝试计 usage。
        raise
    if obs is not None and ctx is not None:
        try:
            await obs.attach_http_response(response, ctx)
        except Exception as exc:
            try:
                obs.diag_safe("attach_http_response_error", error_type=type(exc).__name__)
            except Exception:
                pass
    return response


def install_http_tap(observer: Optional[Observer]) -> dict:
    """幂等安装 AsyncClient.send 包装。重复调用（含 reload 新模块）只重绑 observer。"""
    report = {"httpx": False, "httpx2": False, "rebound": False}
    for name in ("httpx", "httpx2"):
        try:
            mod = importlib.import_module(name)
        except Exception:
            continue
        cls = getattr(mod, "AsyncClient", None)
        if cls is None:
            continue
        send = getattr(cls, "send", None)
        if send is None:
            continue
        holder = getattr(send, "_chazhang_holder", None)
        if isinstance(holder, dict):
            holder["observer"] = observer
            report[name] = True
            report["rebound"] = True
            continue
        holder = {"observer": observer, "module": name, "orig": send}

        async def _send(self: Any, request: Any, *args: Any, _h=holder, **kwargs: Any):
            return await _observed_send(_h, self, request, *args, **kwargs)

        setattr(_send, "_chazhang_holder", holder)
        setattr(_send, "__wrapped__", send)
        try:
            cls.send = _send
            report[name] = True
        except Exception:
            continue
    return report


def detach_http_tap(observer: Optional[Observer]) -> None:
    """插件 terminate 时摘掉 observer：旧 wrapper 仍在但只透传；不改变网络行为。"""
    for name in ("httpx", "httpx2"):
        mod = sys.modules.get(name)
        if mod is None:
            continue
        cls = getattr(mod, "AsyncClient", None)
        if cls is None:
            continue
        send = getattr(cls, "send", None)
        holder = getattr(send, "_chazhang_holder", None)
        if isinstance(holder, dict) and holder.get("observer") is observer:
            holder["observer"] = None


def http_tap_status() -> dict:
    out = {}
    for name in ("httpx", "httpx2"):
        mod = sys.modules.get(name)
        if mod is None:
            out[name] = "not_imported"
            continue
        cls = getattr(mod, "AsyncClient", None)
        send = getattr(cls, "send", None) if cls is not None else None
        holder = getattr(send, "_chazhang_holder", None) if send is not None else None
        out[name] = "patched" if isinstance(holder, dict) else "unpatched"
    return out

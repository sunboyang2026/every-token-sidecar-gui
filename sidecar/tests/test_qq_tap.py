r"""离线单测：不联网、不读现网、不装插件、不发 QQ 消息。

运行：
    python -m unittest sidecar.tests.test_qq_tap -v
需要 httpx（AstrBot 环境已自带，或在开发环境 pip install httpx）。
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import os
import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import httpx

HERE = Path(__file__).resolve().parent
PLUGIN_DIR = Path(os.environ.get(
    "EVERYTOKEN_QQ_PLUGIN_DIR",
    HERE.parent.parent / "extensions" / "astrbot_plugin_chazhang_tap",
))
sys.path.insert(0, str(PLUGIN_DIR))
import tap  # noqa: E402

KEY = "sk-test-abc-123"
KEYFP = hashlib.sha256(("chazhang-key-v1:" + KEY).encode("utf-8")).hexdigest()[:32]
URL = "https://api.example.test/v1/chat/completions"


class FakeEvent:
    def __init__(self, mid: str):
        self.message_obj = types.SimpleNamespace(message_id=mid)


def usage(prompt=100, hit=40, completion=20):
    """带 DeepSeek 顶层 cache 字段 + OpenAI details 的响应 usage。"""
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "prompt_cache_hit_tokens": hit,
        "prompt_cache_miss_tokens": prompt - hit,
        "prompt_tokens_details": {"cached_tokens": hit},
        "completion_tokens_details": {"reasoning_tokens": 5},
    }


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.inbox = str(self.dir / "inbox" / "qq_turns.jsonl")
        self.diag = str(self.dir / "logs" / "qq_tap_diagnostics.jsonl")
        self.obs = None

    def tearDown(self):
        if self.obs is not None:
            try:
                tap.detach_http_tap(self.obs)
            except Exception:
                pass
            try:
                self.obs.shutdown()
            except Exception:
                pass
        self.tmp.cleanup()

    def make_obs(self, **kw):
        fallback = kw.pop("fallback_sec", 0)
        self.obs = tap.Observer(
            inbox_path=self.inbox,
            diag_path=self.diag,
            state_path=kw.pop("state_path", ""),
            fallback_sec=fallback,
            **kw,
        )
        tap.install_http_tap(self.obs)
        return self.obs

    def rows(self):
        p = Path(self.inbox)
        if not p.exists():
            return []
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]

    def diags(self):
        p = Path(self.diag)
        if not p.exists():
            return []
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]

    def all_logs(self):
        out = ""
        for p in (Path(self.inbox), Path(self.diag)):
            if p.exists():
                out += p.read_text(encoding="utf-8")
        return out

    @staticmethod
    def auth(key=KEY):
        return {"Authorization": f"Bearer {key}"}


class UsageAndKeyTests(unittest.TestCase):
    def test_normalize_deepseek_top_level_and_details(self):
        u = usage(prompt=4625, hit=2816, completion=745)
        self.assertEqual(tap.normalize_usage(u), (1809, 2816, 745, 5370))

    def test_normalize_details_only(self):
        u = {"prompt_tokens": 100, "completion_tokens": 10,
             "prompt_tokens_details": {"cached_tokens": 30}}
        self.assertEqual(tap.normalize_usage(u), (70, 30, 10, 110))

    def test_normalize_miss_is_prompt_minus_hit(self):
        u = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110,
             "prompt_cache_hit_tokens": 30, "prompt_cache_miss_tokens": 999}
        miss, hit, output, total = tap.normalize_usage(u)
        self.assertEqual((miss, hit, output, total), (70, 30, 10, 110))
        self.assertEqual(miss + hit, 100)

    def test_normalize_invalid(self):
        self.assertIsNone(tap.normalize_usage(None))
        self.assertIsNone(tap.normalize_usage({}))
        self.assertIsNone(tap.normalize_usage({"prompt_tokens": "x", "completion_tokens": 1}))

    def test_parse_sse_usage_last_wins(self):
        body = (
            b'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"x"}}]}\n\n'
            b'data: {"model":"deepseek-flash","choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}\n\n'
            b'data: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":1,"total_tokens":10}}\n\n'
            b'data: [DONE]\n\n'
        )
        u, m = tap.parse_sse_usage(body)
        self.assertEqual(u["prompt_tokens"], 9)
        self.assertEqual(m, "deepseek-flash")

    def test_keyfp_formula_and_headers(self):
        self.assertEqual(tap.keyfp_from_headers({"Authorization": f"Bearer {KEY}"}), KEYFP)
        self.assertEqual(tap.keyfp_from_headers({"authorization": f"bearer   {KEY} "}), KEYFP)
        self.assertEqual(tap.keyfp_from_headers({"x-api-key": KEY}), KEYFP)
        self.assertEqual(tap.keyfp_from_headers({}), "")
        self.assertEqual(len(KEYFP), 32)
        self.assertNotIn(KEY, KEYFP)


class HttpObservationTests(Base):
    async def test_nonstream_contract_no_body_leak(self):
        obs = self.make_obs()
        ev = FakeEvent("msg-10001")
        obs.open_turn(ev)
        seen = {}

        def handler(request: httpx.Request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers.get("authorization")
            seen["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json={
                "id": "chatcmpl-x",
                "model": "deepseek-flash",
                "choices": [{"message": {"role": "assistant", "content": "SECRET_REPLY_TEXT"}}],
                "usage": usage(4625, 2816, 745),
            })

        payload = {"model": "deepseek-flash", "messages": [
            {"role": "user", "content": "SECRET_PROMPT_TEXT"}]}
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            r = await client.post(URL, json=payload, headers=self.auth())

        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["choices"][0]["message"]["content"], "SECRET_REPLY_TEXT")
        self.assertEqual(seen["url"], URL)
        self.assertEqual(seen["auth"], f"Bearer {KEY}")
        self.assertEqual(seen["body"], payload)

        row = obs.close_turn(ev)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], row)
        row = rows[0]
        self.assertEqual(set(row), {
            "type", "source", "turn_id", "ts_start", "ts_end", "model",
            "miss", "hit", "output", "total", "calls", "keyfp",
        })
        self.assertEqual(row["type"], "turn")
        self.assertEqual(row["source"], "qq")
        self.assertEqual(row["model"], "deepseek-flash")
        self.assertEqual((row["miss"], row["hit"], row["output"], row["total"]), (1809, 2816, 745, 5370))
        self.assertEqual(row["calls"], 1)
        self.assertEqual(row["keyfp"], KEYFP)
        self.assertGreaterEqual(row["ts_start"], 0)
        self.assertGreaterEqual(row["ts_end"], row["ts_start"])
        self.assertNotIn("SECRET_PROMPT_TEXT", self.all_logs())
        self.assertNotIn("SECRET_REPLY_TEXT", self.all_logs())
        self.assertNotIn(KEY, self.all_logs())

    async def test_tool_loop_multiple_calls_and_error_not_counted(self):
        obs = self.make_obs()
        ev = FakeEvent("msg-tools")
        obs.open_turn(ev)
        calls_seen = {"n": 0}

        async def handler(request: httpx.Request):
            calls_seen["n"] += 1
            n = calls_seen["n"]
            if n == 2:
                raise httpx.ConnectError("simulated outage", request=request)
            usage_n = usage(1000 * n, 400 * n, 100 * n)
            return httpx.Response(200, json={
                "model": "deepseek-flash", "choices": [{"message": {"content": "x"}}], "usage": usage_n})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            r1 = await client.post(URL, json={"model": "deepseek-flash", "messages": []}, headers=self.auth())
            self.assertEqual(r1.status_code, 200)
            with self.assertRaises(httpx.ConnectError):
                await client.post(URL, json={"model": "deepseek-flash", "messages": []}, headers=self.auth())
            r3 = await client.post(URL, json={"model": "deepseek-flash", "messages": []}, headers=self.auth())
            self.assertEqual(r3.status_code, 200)

        self.assertEqual(calls_seen["n"], 3)
        row = obs.close_turn(ev)
        self.assertIsNotNone(row)
        row = self.rows()[0]
        self.assertEqual(row["calls"], 2)
        self.assertEqual(row["hit"], 400 + 1200)
        self.assertEqual(row["miss"], 600 + 1800)
        self.assertEqual(row["output"], 100 + 300)
        self.assertEqual(row["total"], row["hit"] + row["miss"] + row["output"])
        self.assertNotIn("simulated outage", self.all_logs())

    async def test_streaming_sse_usage_and_bytes_passthrough(self):
        obs = self.make_obs()
        ev = FakeEvent("msg-stream")
        obs.open_turn(ev)
        sse = (
            b'data: {"id":"x","model":"deepseek-flash","choices":[{"delta":{"content":"he"}}]}\n\n'
            b'data: {"id":"x","model":"deepseek-flash","choices":[{"delta":{"content":"llo"}}]}\n\n'
            b'data: {"id":"x","model":"deepseek-flash","choices":[],"usage":'
            b'{"prompt_tokens":500,"completion_tokens":30,"total_tokens":530,'
            b'"prompt_cache_hit_tokens":200,"prompt_cache_miss_tokens":300}}\n\n'
            b'data: [DONE]\n\n'
        )
        got_request = {}

        def handler(request: httpx.Request):
            got_request["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse)

        body = {"model": "deepseek-flash", "stream": True,
                "stream_options": {"include_usage": True}, "messages": []}
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with client.stream("POST", URL, json=body, headers=self.auth()) as resp:
                self.assertEqual(resp.status_code, 200)
                got = b"".join([chunk async for chunk in resp.aiter_bytes()])

        self.assertEqual(got, sse)
        self.assertEqual(got_request["body"], body)
        row = obs.close_turn(ev)
        self.assertIsNotNone(row)
        row = self.rows()[0]
        self.assertEqual((row["miss"], row["hit"], row["output"], row["total"]), (300, 200, 30, 530))
        self.assertEqual(row["calls"], 1)
        self.assertEqual(row["model"], "deepseek-flash")

    async def test_stream_without_usage_is_diagnostic_only(self):
        obs = self.make_obs()
        ev = FakeEvent("msg-stream-nousage")
        obs.open_turn(ev)
        sse = b'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'

        def handler(request: httpx.Request):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with client.stream("POST", URL, json={"model": "deepseek-flash", "stream": True},
                                     headers=self.auth()) as resp:
                got = b"".join([chunk async for chunk in resp.aiter_bytes()])
        self.assertEqual(got, sse)
        self.assertIsNone(obs.close_turn(ev))
        self.assertEqual(self.rows(), [])
        reasons = [d["reason"] for d in self.diags()]
        self.assertIn("stream_no_usage", reasons)

    async def test_auxiliary_calls_excluded_from_turn(self):
        obs = self.make_obs()
        ev = FakeEvent("msg-aux")
        obs.open_turn(ev)

        def handler(request: httpx.Request):
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [],
                                             "usage": usage(100, 20, 10)})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with mock.patch.object(tap, "_stack_info", return_value=(False, "astrbot/core/provider/sources/openai_source.py:590")):
                await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())
            with mock.patch.object(tap, "_stack_info", return_value=(True, "astrbot/core/agent/context/compressor.py:30")):
                await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())
            with mock.patch.object(tap, "_stack_info", return_value=(False, "")):
                await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())

        row = obs.close_turn(ev)
        self.assertIsNotNone(row)
        row = self.rows()[0]
        self.assertEqual(row["calls"], 2)
        self.assertEqual(row["hit"], 40)
        self.assertEqual(row["miss"], 160)
        self.assertEqual(row["output"], 20)
        reasons = [d["reason"] for d in self.diags()]
        self.assertIn("aux_excluded", reasons)

    async def test_concurrent_turns_context_isolation(self):
        obs = self.make_obs()
        ev_a = FakeEvent("msg-A")
        ev_b = FakeEvent("msg-B")
        key_a, key_b = "sk-key-A", "sk-key-B"

        async def handler(request: httpx.Request):
            await asyncio.sleep(0.02)
            auth = request.headers.get("authorization", "")
            if key_a in auth:
                return httpx.Response(200, json={"model": "deepseek-flash", "choices": [], "usage": usage(111, 11, 1)})
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [], "usage": usage(222, 22, 2)})

        transport = httpx.MockTransport(handler)

        async def work(ev, key):
            obs.open_turn(ev)
            await asyncio.sleep(0.005)
            async with httpx.AsyncClient(transport=transport) as client:
                await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth(key))
            await asyncio.sleep(0.005)
            obs.close_turn(ev)

        await asyncio.gather(work(ev_a, key_a), work(ev_b, key_b))
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        by_mid = {}
        for r in rows:
            if "msg-A" in r["turn_id"]:
                by_mid["A"] = r
            elif "msg-B" in r["turn_id"]:
                by_mid["B"] = r
        self.assertEqual(by_mid["A"]["hit"], 11)
        self.assertEqual(by_mid["A"]["miss"], 100)
        self.assertEqual(by_mid["A"]["calls"], 1)
        self.assertEqual(by_mid["A"]["keyfp"], hashlib.sha256(("chazhang-key-v1:" + key_a).encode()).hexdigest()[:32])
        self.assertEqual(by_mid["B"]["hit"], 22)
        self.assertEqual(by_mid["B"]["miss"], 200)
        self.assertEqual(by_mid["B"]["calls"], 1)
        self.assertNotEqual(by_mid["A"]["keyfp"], by_mid["B"]["keyfp"])
        self.assertEqual(by_mid["A"]["turn_id"].split("-")[1], "user")

    async def test_single_open_turn_owns_call_from_fresh_task_context(self):
        """真实网页聊天里模型调用在未继承 ContextVar 的新 task 中执行。"""
        obs = self.make_obs()
        ev = FakeEvent("msg-fresh-task")
        obs.open_turn(ev)

        def handler(request: httpx.Request):
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [],
                                             "usage": usage(300, 200, 40)})

        async def detached_call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())

        await asyncio.create_task(detached_call(), context=contextvars.Context())
        row = obs.close_turn(ev)
        self.assertIsNotNone(row)
        self.assertEqual(self.rows()[0]["calls"], 1)
        self.assertEqual((self.rows()[0]["hit"], self.rows()[0]["miss"], self.rows()[0]["output"]),
                         (200, 100, 40))

    async def test_fresh_task_with_two_open_turns_is_not_guessed(self):
        obs = self.make_obs()
        ev_a = FakeEvent("msg-fresh-A")
        ev_b = FakeEvent("msg-fresh-B")
        obs.open_turn(ev_a)
        obs.open_turn(ev_b)

        def handler(request: httpx.Request):
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [],
                                             "usage": usage(300, 200, 40)})

        async def detached_call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())

        await asyncio.create_task(detached_call(), context=contextvars.Context())
        self.assertIsNone(obs.close_turn(ev_a))
        self.assertIsNone(obs.close_turn(ev_b))
        self.assertEqual(self.rows(), [])
        self.assertIn("orphan_call", [d["reason"] for d in self.diags()])

    async def test_unknown_path_is_not_observed(self):
        obs = self.make_obs()
        ev = FakeEvent("msg-embed")
        obs.open_turn(ev)

        def handler(request: httpx.Request):
            return httpx.Response(200, json={"data": [], "usage": {"prompt_tokens": 1, "total_tokens": 1}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            r = await client.post("https://api.example.test/v1/embeddings", json={"model": "embedding"},
                                  headers=self.auth())
            self.assertEqual(r.status_code, 200)
        self.assertIsNone(obs.close_turn(ev))
        self.assertEqual(self.rows(), [])

    async def test_after_message_sent_missing_falls_back_for_proactive(self):
        obs = self.make_obs(fallback_sec=0.08)
        ev = FakeEvent("proactive:abc-123")
        obs.open_turn(ev)

        def handler(request: httpx.Request):
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [], "usage": usage(60, 10, 5)})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())
        self.assertTrue(obs.arm_fallback(ev))
        await asyncio.sleep(0.3)

        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertTrue(row["turn_id"].startswith("qq-proactive-proactive:abc-123-"))
        self.assertEqual(row["calls"], 1)
        self.assertEqual((row["hit"], row["miss"], row["output"]), (10, 50, 5))
        self.assertIsNone(obs.close_turn(ev))
        self.assertEqual(len(self.rows()), 1)
        reasons = [d["reason"] for d in self.diags()]
        self.assertIn("turn_closed_by_fallback", reasons)

    async def test_reload_rebinds_without_double_wrap(self):
        old = self.make_obs()
        ev_old = FakeEvent("msg-old")
        old.open_turn(ev_old)
        new = tap.Observer(inbox_path=self.inbox, diag_path=self.diag, state_path="", fallback_sec=0)
        self.obs = new
        report = tap.install_http_tap(new)
        self.assertTrue(report.get("rebound") or report.get("httpx"))

        ev = FakeEvent("msg-new")
        new.open_turn(ev)

        def handler(request: httpx.Request):
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [], "usage": usage(80, 30, 9)})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())
        row = new.close_turn(ev)
        self.assertIsNotNone(row)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["calls"], 1)
        self.assertEqual(self.rows()[0]["hit"], 30)

        tap.detach_http_tap(new)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            r = await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())
            self.assertEqual(r.status_code, 200)
        self.assertEqual(new.stats()["open_turns"], 0)
        old.shutdown()


class GuardTests(Base):
    async def _post(self):
        def handler(request: httpx.Request):
            return httpx.Response(200, json={"model": "deepseek-flash", "choices": [], "usage": usage(70, 20, 3)})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await client.post(URL, json={"model": "deepseek-flash"}, headers=self.auth())

    async def test_guard_active_fresh_writes(self):
        state = self.dir / "state.json"
        obs = self.make_obs(state_path=str(state))
        ev = FakeEvent("msg-guard-ok")
        t0 = time.time()
        obs.open_turn(ev)
        state.write_text(json.dumps({"active": True, "session_id": "s1", "started_ts": t0 - 5,
                                     "heartbeat_ts": time.time(), "keyfp": KEYFP}), encoding="utf-8")
        await self._post()
        row = obs.close_turn(ev)
        self.assertIsNotNone(row)
        self.assertEqual(len(self.rows()), 1)

    async def test_guard_inactive_is_dropped(self):
        state = self.dir / "state.json"
        obs = self.make_obs(state_path=str(state))
        ev = FakeEvent("msg-guard-off")
        t0 = time.time()
        obs.open_turn(ev)
        state.write_text(json.dumps({"active": False, "started_ts": t0 - 5,
                                     "heartbeat_ts": time.time()}), encoding="utf-8")
        await self._post()
        self.assertIsNone(obs.close_turn(ev))
        self.assertEqual(self.rows(), [])
        self.assertTrue(any(d["reason"] == "turn_dropped_guard" and d.get("guard") == "inactive"
                            for d in self.diags()))

    async def test_guard_stale_heartbeat_and_before_start(self):
        state = self.dir / "state.json"
        obs = self.make_obs(state_path=str(state))
        ev = FakeEvent("msg-guard-stale")
        t0 = time.time()
        obs.open_turn(ev)
        state.write_text(json.dumps({"active": True, "started_ts": t0 - 5,
                                     "heartbeat_ts": t0 - 3600}), encoding="utf-8")
        await self._post()
        self.assertIsNone(obs.close_turn(ev))

        ev2 = FakeEvent("msg-guard-before")
        obs.open_turn(ev2)
        state.write_text(json.dumps({"active": True, "started_ts": t0 + 1000,
                                     "heartbeat_ts": time.time()}), encoding="utf-8")
        await self._post()
        self.assertIsNone(obs.close_turn(ev2))
        self.assertEqual(self.rows(), [])
        guards = [d.get("guard") for d in self.diags() if d["reason"] == "turn_dropped_guard"]
        self.assertIn("stale_heartbeat", guards)
        self.assertIn("before_start", guards)


if __name__ == "__main__":
    unittest.main(verbosity=2)

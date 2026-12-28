from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core  # noqa: E402
import dsh_log  # noqa: E402


def _line(t_s: float, kind: str, data: dict | None = None) -> str:
    obj = {"time": round(t_s * 1000), "type": kind}
    if data is not None:
        obj["data"] = data
    return json.dumps(obj, ensure_ascii=False)


def _header(t_s: float, **fields) -> str:
    # 真实 DSH 的 session 头字段在顶层，不是 data 里。
    return json.dumps({"time": round(t_s * 1000), "type": "session", **fields}, ensure_ascii=False)


def _usage(hit: int, miss: int, output: int) -> dict:
    return {
        "inputTokens": miss,
        "outputTokens": output,
        "cacheReadTokens": hit,
        "cacheWriteTokens": 0,
        "totalTokens": hit + miss + output,
    }


class DshLogTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "sessions"
        dsh_log.clear_cache()
        self._old_sessions = core.SESSIONS_DIR
        self._old_data = core.DATA_DIR
        self._old_state = core.STATE_PATH
        self._old_exports = core.EXPORT_DIR
        self._old_credentials = dsh_log.DSH_CREDENTIALS
        core.SESSIONS_DIR = self.tmp / "out-sessions"
        core.DATA_DIR = self.tmp / "out-data"
        core.STATE_PATH = self.tmp / "out-data" / "state.json"
        core.EXPORT_DIR = self.tmp / "out-exports"
        dsh_log.DSH_CREDENTIALS = self.tmp / ".credentials.yaml"
        dsh_log.DSH_CREDENTIALS.write_text(
            "refs:\n  DEEPSEEK_API_KEY: sk-fixture-dsh-key\n", encoding="utf-8"
        )
        self.keyfp = core.fingerprint("sk-fixture-dsh-key")

        root_file = self.root / "demo-workspace" / "root-1" / "session.v4.jsonl"
        root_file.parent.mkdir(parents=True)
        root_lines = [
            _header(99.0, id="root-1", cwd="C:/demo"),
            _line(100.0, "turn/start", {"turn": 1}),
            _line(100.0, "step/start", {"turn": 1, "step": 1}),
            _line(101.0, "assistant/message", {
                "turn": 1, "step": 1, "content": "ROOT_SECRET_PROMPT_AND_REPLY",
                "usage": _usage(10, 20, 5),
                "message": {"source": {"provider": "deepseek-official", "model": "deepseek-flash"}},
            }),
            _line(102.0, "step/start", {"turn": 1, "step": 2}),
            _line(103.0, "assistant/message", {
                "turn": 1, "step": 2, "content": "ANOTHER_SECRET",
                "usage": _usage(0, 30, 4),
                "message": {"source": {"provider": "deepseek-official", "model": "deepseek-flash"}},
            }),
            _line(104.0, "turn/end", {"turn": 1}),
            _line(105.0, "turn/start", {"turn": 2}),
            _line(106.0, "step/start", {"turn": 2, "step": 1}),
            _line(106.5, "assistant/message", {
                "turn": 2, "step": 1, "usage": _usage(1, 1, 1),
                "message": {"source": {"provider": "deepseek-official", "model": "deepseek-pro"}},
            }),
            _line(107.0, "turn/end", {"turn": 2}),
            # 无 turn 的辅助事件不属于任何一轮，不统计。
            _line(107.5, "auxiliary-usage", {"usage": _usage(1000, 1000, 1000)}),
            _line(108.0, "turn/start", {"turn": 3}),
            _line(108.0, "step/start", {"turn": 3, "step": 1}),
            _line(108.5, "assistant/message", {
                "turn": 3, "step": 1, "usage": _usage(0, 8, 2),
                "message": {"source": {"provider": "deepseek-official", "model": "deepseek-flash"}},
            }),
            # turn 3 故意不写 turn/end，代表仍在回复中。
        ]
        root_file.write_text("\n".join(root_lines) + "\n", encoding="utf-8")

        child_dir = self.root / "demo-workspace" / "child-1"
        child_dir.mkdir(parents=True)
        child_lines = [
            _header(99.0, id="child-1", parentSession="root-1", origin="subagent", delegationDepth=1),
            _line(102.5, "turn/start", {"turn": 1}),
            _line(102.5, "step/start", {"turn": 1, "step": 1}),
            _line(103.5, "assistant/message", {
                "turn": 1, "step": 1, "content": "CHILD_SECRET",
                "usage": _usage(5, 6, 7),
                "message": {"source": {"provider": "deepseek-official", "model": "deepseek-flash"}},
            }),
            _line(104.0, "turn/end", {"turn": 1}),
        ]
        (child_dir / "session.v4.jsonl").write_text("\n".join(child_lines) + "\n", encoding="utf-8")

    def tearDown(self):
        dsh_log.clear_cache()
        core.SESSIONS_DIR = self._old_sessions
        core.DATA_DIR = self._old_data
        core.STATE_PATH = self._old_state
        core.EXPORT_DIR = self._old_exports
        dsh_log.DSH_CREDENTIALS = self._old_credentials
        self._tmp.cleanup()

    def test_window_is_per_call_and_child_belongs_to_root_turn(self):
        rows = dsh_log.collect_turns(102.0, 104.5, sessions_root=self.root)
        self.assertEqual([r["turn_id"] for r in rows], ["dsh:root-1:1"])
        row = rows[0]
        # 根会话 step1 开始于 101 秒，窗外；只计 step2 和 102.5 秒的子会话调用。
        self.assertEqual((row["hit"], row["miss"], row["output"], row["total"]), (5, 36, 11, 52))
        self.assertEqual(row["calls"], 2)
        self.assertEqual(row["ts_start"], 102.0)
        self.assertEqual(row["ts_end"], 103.5)
        self.assertEqual(row["source"], "dsh")

    def test_until_stops_at_step_start_and_open_turn_requires_opt_in(self):
        rows = dsh_log.collect_turns(102.0, 105.5, sessions_root=self.root)
        self.assertEqual([r["turn_id"] for r in rows], ["dsh:root-1:1"])
        rows = dsh_log.collect_turns(102.0, sessions_root=self.root, include_open=True)
        self.assertEqual([r["turn_id"] for r in rows], ["dsh:root-1:1", "dsh:root-1:2", "dsh:root-1:3"])
        self.assertEqual(rows[-1]["calls"], 1)
        self.assertEqual(rows[-1]["total"], 10)

    def test_ingest_dsh_is_idempotent_and_keeps_no_prompt_text(self):
        session = core.new_session()
        path = Path(session["path"])
        added = dsh_log.ingest_dsh(
            path, since_ts=102.0, until_ts=200.0, keyfp=self.keyfp, sessions_root=self.root,
        )
        self.assertEqual(added, 2)
        self.assertEqual(
            dsh_log.ingest_dsh(path, since_ts=102.0, until_ts=200.0, keyfp=self.keyfp, sessions_root=self.root),
            0,
        )
        rows = core.read_turns(path)
        self.assertEqual([r["turn_id"] for r in rows], ["dsh:root-1:1", "dsh:root-1:2"])
        self.assertEqual(rows[0]["calls"], 2)
        self.assertEqual(rows[0]["total"], 52)
        self.assertEqual(rows[0]["keyfp"], self.keyfp)
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("SECRET", text)
        self.assertNotIn("content", text)
        # include_open 的这次写入只新增在途的第 3 轮。
        self.assertEqual(
            dsh_log.ingest_dsh(path, since_ts=102.0, until_ts=200.0, keyfp=self.keyfp,
                               include_open=True, sessions_root=self.root),
            1,
        )
        self.assertEqual(core.read_turns(path)[-1]["total"], 10)

    def test_other_key_must_not_be_attributed_to_dsh(self):
        session = core.new_session()
        path = Path(session["path"])
        added = dsh_log.ingest_dsh(
            path, since_ts=102.0, until_ts=200.0,
            keyfp=core.fingerprint("sk-some-other-key"), sessions_root=self.root,
        )
        self.assertEqual(added, 0)
        self.assertEqual(core.read_turns(path), [])

    def test_current_keyfp_comes_from_local_credential_ref(self):
        old = dsh_log.DSH_CREDENTIALS
        try:
            dsh_log.DSH_CREDENTIALS = self.tmp / ".credentials.yaml"
            dsh_log.DSH_CREDENTIALS.write_text("refs:\n  DEEPSEEK_API_KEY: sk-fixture-not-real\n", encoding="utf-8")
            self.assertEqual(dsh_log.current_dsh_keyfp(), core.fingerprint("sk-fixture-not-real"))
            self.assertNotIn("sk-fixture", dsh_log.current_dsh_keyfp())
            dsh_log.DSH_CREDENTIALS.write_text("refs: {}\n", encoding="utf-8")
            self.assertEqual(dsh_log.current_dsh_keyfp(), "")
        finally:
            dsh_log.DSH_CREDENTIALS = old


if __name__ == "__main__":
    unittest.main()

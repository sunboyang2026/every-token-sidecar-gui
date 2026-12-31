from __future__ import annotations

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core  # noqa: E402


class CoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._old = (core.SESSIONS_DIR, core.DATA_DIR, core.STATE_PATH, core.EXPORT_DIR, core.INBOX_DIR)
        core.SESSIONS_DIR = self.tmp / "sessions"
        core.DATA_DIR = self.tmp
        core.STATE_PATH = self.tmp / "state.json"
        core.EXPORT_DIR = self.tmp / "导出"
        core.INBOX_DIR = self.tmp / "inbox"
        self.session = core.new_session()
        self.path = Path(self.session["path"])
        self.rows = [
            {"type": "turn", "turn_id": "a", "ts_start": "2026-12-27T23:00:00+08:00",
             "source": "dsh", "model": "deepseek-flash", "hit": 896, "miss": 153,
             "output": 2, "total": 1051, "calls": 2, "keyfp": "aa"},
            {"type": "turn", "turn_id": "b", "ts_start": "2026-12-27T23:01:00+08:00",
             "source": "qq", "model": "deepseek-flash", "hit": 10, "miss": 20,
             "output": 5, "keyfp": "bb"},
            {"type": "turn", "turn_id": "c", "ts_start": "2026-12-27T23:02:00+08:00",
             "source": "qq", "model": "deepseek-flash", "hit": 0, "miss": 30,
             "output": 5, "keyfp": "aa"},
        ]
        with self.path.open("a", encoding="utf-8") as f:
            for row in self.rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def tearDown(self):
        core.SESSIONS_DIR, core.DATA_DIR, core.STATE_PATH, core.EXPORT_DIR, core.INBOX_DIR = self._old
        self._tmp.cleanup()

    def test_read_and_filter_by_key_only(self):
        rows = core.read_turns(self.path)
        self.assertEqual([r["turn_id"] for r in rows], ["a", "b", "c"])
        self.assertEqual([r["turn_id"] for r in core.filter_by_key(rows, "aa")], ["a", "c"])
        self.assertEqual(core.filter_by_key(rows, ""), [])
        self.assertEqual(core.filter_by_keys(rows, {"dsh": "aa", "qq": "bb"}), [rows[0], rows[1]])
        self.assertEqual([r["turn_id"] for r in core.filter_by_keys(rows, {"dsh": "aa", "qq": "aa"})], ["a", "c"])
        self.assertEqual(core.filter_by_keys(rows, {"dsh": "", "qq": ""}), [])
        self.assertAlmostEqual(rows[0]["cost"], 0.00017892, places=9)
        self.assertEqual(rows[0]["calls"], 2)
        self.assertEqual(rows[1]["source_label"], "QQ")

    def test_summary_and_hit_rate(self):
        rows = core.filter_by_key(core.read_turns(self.path), "aa")
        s = core.summary(rows)
        self.assertEqual(s["turns"], 2)
        self.assertEqual(s["calls"], 3)  # calls 缺省按 1 计
        self.assertEqual(s["hit"], 896)
        self.assertEqual(s["miss"], 183)
        self.assertEqual(s["output"], 7)
        self.assertAlmostEqual(s["hit_rate"], 896 / 1079)

    def test_csv_has_bom_and_only_given_rows(self):
        rows = core.filter_by_key(core.read_turns(self.path), "aa")
        data = core.export_csv_bytes(rows)
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        text = data.decode("utf-8-sig")
        parsed = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(list(parsed[0].keys()), core.EXPORT_FIELDS)
        self.assertEqual(parsed[0]["未命中"], "153")
        self.assertEqual(parsed[0]["命中"], "896")
        self.assertEqual(parsed[0]["估算人民币"], "0.00017892")
        self.assertNotIn("bb", text)

    def test_json_only_visible_rows(self):
        rows = core.filter_by_key(core.read_turns(self.path), "bb")
        payload = json.loads(core.export_json_bytes(rows, session_path=self.path))
        self.assertEqual(len(payload["records"]), 1)
        self.assertEqual(payload["records"][0]["来源"], "QQ")
        self.assertEqual(payload["summary"]["turns"], 1)
        self.assertEqual(payload["session"]["session_id"], self.session["session_id"])
        self.assertNotIn("keyfp", payload["records"][0])

    def test_state_and_session_list(self):
        core.write_active_state(self.session, {"dsh": "aa", "qq": "bb"})
        st = core.read_state()
        self.assertTrue(st["active"])
        self.assertEqual(st["keyfps"], {"dsh": "aa", "qq": "bb"})
        self.assertNotIn("keyfp", st)
        self.assertEqual(core.key_path("dsh"), self.tmp / "keys" / "dsh.dpapi")
        self.assertEqual(core.key_path("qq"), self.tmp / "keys" / "qq.dpapi")
        with self.assertRaises(ValueError):
            core.key_path("unknown")
        listed = core.list_sessions()
        self.assertEqual(listed[0]["turns"], 3)
        self.assertEqual(listed[0]["path"], str(self.path))
        core.write_inactive_state(self.path)
        self.assertFalse(core.read_state()["active"])

    def test_fingerprint_not_reversible_and_no_key(self):
        fp = core.fingerprint("sk-test-only")
        self.assertEqual(len(fp), 32)
        self.assertNotIn("sk-test-only", fp)
        self.assertNotEqual(core.fingerprint("sk-other"), fp)

    def test_ingest_inbox_boundary_dedupe_and_no_prompt(self):
        core.INBOX_DIR.mkdir(parents=True, exist_ok=True)
        inbox = core.INBOX_DIR / "test.jsonl"
        good = {
            "type": "turn", "turn_id": "d1", "ts_start": 2000.0, "ts_end": 2001.0,
            "source": "dsh", "model": "deepseek-flash", "hit": 896, "miss": 153,
            "output": 2, "total": 1051, "calls": 2, "keyfp": "aa",
            "prompt": "SECRET_PROMPT_SHOULD_NOT_BE_COPIED",
        }
        lines = [
            good,
            {"type": "turn", "turn_id": "old", "ts_start": 500.0, "source": "qq",
             "model": "deepseek-flash", "hit": 1, "miss": 1, "output": 1, "keyfp": "aa"},
            {"type": "turn", "turn_id": "no-key", "ts_start": 2100.0, "source": "qq",
             "model": "deepseek-flash", "hit": 1, "miss": 1, "output": 1, "keyfp": ""},
            {"type": "turn", "turn_id": "q1", "ts_start": 2200.0, "ts_end": 2201.0,
             "source": "qq", "model": "deepseek-flash", "hit": 10, "miss": 20,
             "output": 5, "calls": 3, "keyfp": "bb"},
            good,
        ]
        inbox.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        self.assertEqual(core.ingest_inbox(self.path, since_ts=1000.0), 2)
        self.assertEqual(core.ingest_inbox(self.path, since_ts=1000.0), 0)
        rows = core.read_turns(self.path)
        added = [r for r in rows if r["turn_id"] in {"d1", "q1"}]
        self.assertEqual(len(added), 2)
        self.assertEqual(added[0]["source"], "dsh")
        self.assertEqual(added[0]["total"], 1051)
        self.assertEqual(added[0]["calls"], 2)
        self.assertEqual(added[1]["source_label"], "QQ")
        self.assertEqual(added[1]["calls"], 3)
        self.assertNotIn("SECRET_PROMPT", self.path.read_text(encoding="utf-8"))
        self.assertEqual(core.filter_by_key(rows, "bb")[0]["turn_id"], "q1")


if __name__ == "__main__":
    unittest.main()

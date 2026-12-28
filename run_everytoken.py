#!/usr/bin/env python3
"""Desktop entry point for EveryToken Sidecar GUI.

Ordinary launch opens the Tk window.  ``--self-test <output.json>`` is a
packaging smoke check: it imports the bundled data/pricing modules, checks a
known pricing example, and writes a small result file without opening a window.
"""

from __future__ import annotations

import json
import sys
import traceback


def _self_test(output_path: str) -> int:
    from pathlib import Path

    try:
        from sidecar import core, dsh_log, pricing

        sample = pricing.estimate_cost(
            {"cache_hit_input_tokens": 896, "cache_miss_input_tokens": 153, "output_tokens": 2},
            requested_model="deepseek-flash",
            response_model="deepseek-flash",
            started_at="2026-12-27T21:02:56+08:00",
        )
        result = {
            "app": core.APP_NAME_EN,
            "version": pricing.APP_VERSION,
            "python": sys.version.split()[0],
            "frozen": bool(getattr(sys, "frozen", False)),
            "app_home": str(core.APP_HOME),
            "sample_cost_cny": sample["estimated_cost_cny"] if sample else None,
            "pricing_snapshot": pricing.PRICING_SNAPSHOT_ID,
            "has_dsh_reader": callable(getattr(dsh_log, "collect_turns", None)),
        }
        Path(output_path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if result["sample_cost_cny"] == 0.00017892 else 2
    except BaseException:
        try:
            Path(output_path + ".error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        except BaseException:
            pass
        return 3


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        return _self_test(sys.argv[2])
    from sidecar.app import main as gui_main
    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())

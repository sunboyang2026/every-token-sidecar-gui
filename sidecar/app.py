#!/usr/bin/env python3
"""查帐每一笔 · 最简旁路版（Tkinter）。

一轮一账；只按 API Key 筛选；开始 / 停止分场；当前画布所见即所导。
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

try:
    from . import core, dsh_log, keystore
except ImportError:
    import core
    import dsh_log
    import keystore


APP_TITLE = "查帐每一笔"
APP_SUBTITLE = f"{core.APP_NAME_EN}  ·  DSH + QQ 双侧旁路  ·  一轮一账  ·  数据只留在这一台电脑"

BG = "#f3eee5"
CARD = "#fffdf8"
INK = "#1d2925"
MUTED = "#776e62"
LINE = "#d8cdbd"
ACCENT = "#a63d1d"
ACCENT_DARK = "#812c13"
GOOD = "#1b7558"
BAD = "#b63a25"
BLUE = "#2f50a8"
FONT = "Microsoft YaHei UI"


def _screen_center(win: tk.Tk | tk.Toplevel, width: int, height: int) -> None:
    win.update_idletasks()
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    width = min(width, max(640, sw - 60))
    height = min(height, max(480, sh - 90))
    win.geometry(f"{width}x{height}+{max(0, (sw - width) // 2)}+{max(0, (sh - height) // 3)}")


def _single_instance_lock():
    """Keep one UI instance. Return a handle that must stay alive, or None."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, "Local\\ChazhangYibiSidecarSlim")
        if not handle:
            return True  # 让主程序自己报错，不用锁掩盖
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return None
        return handle
    except Exception:
        return True


def _read_session_meta(path: str | Path | None) -> dict[str, Any]:
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.loads(f.readline())
        return obj if isinstance(obj, dict) and obj.get("type") == "session" else {}
    except (OSError, ValueError):
        return {}


import json  # noqa: E402  (放在上面的小函数之后，保持模块导入清晰)


class SidecarApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.active = False
        self.session_path: str | None = None
        self.session_meta: dict[str, Any] = {}
        self.all_turns: list[dict[str, Any]] = []
        self.visible_rows: list[dict[str, Any]] = []
        self._file_sig: tuple[int, int] | None = None
        self._last_heartbeat = 0.0
        self._key_after = None
        self._render_after = None
        self._row_labels: list[tk.Label] = []
        self._closed = False

        self.key_stores = {side: keystore.KeyStore(core.key_path(side)) for side in core.KEY_SIDES}
        self.key_vars = {side: tk.StringVar(value="") for side in core.KEY_SIDES}
        self.keyfps = {side: "" for side in core.KEY_SIDES}
        self.auto_scroll_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="尚未开始")
        self.notice_var = tk.StringVar(value="")

        self._setup_fonts()
        self._load_initial()
        self._build_ui()
        self._bind_events()
        self._refresh_all()
        self.root.after(500, self._tick)

    # ---------- 初始化 ----------
    def _setup_fonts(self) -> None:
        for name, size in (("TkDefaultFont", 10), ("TkTextFont", 10), ("TkFixedFont", 10)):
            try:
                tkfont.nametofont(name).configure(family=FONT, size=size)
            except tk.TclError:
                pass
        self.font_title = tkfont.Font(family=FONT, size=30, weight="bold")
        self.font_sub = tkfont.Font(family=FONT, size=10)
        self.font_h = tkfont.Font(family=FONT, size=12, weight="bold")
        self.font_section = tkfont.Font(family=FONT, size=11, weight="bold")
        self.font_row = tkfont.Font(family=FONT, size=10)
        self.font_row_bold = tkfont.Font(family=FONT, size=10, weight="bold")
        self.font_stat = tkfont.Font(family=FONT, size=19, weight="bold")
        self.font_small = tkfont.Font(family=FONT, size=9)

    def _load_initial(self) -> None:
        for side in core.KEY_SIDES:
            try:
                self.key_vars[side].set(self.key_stores[side].load())
            except Exception:
                self.key_vars[side].set("")
        if not any(self.key_vars[side].get() for side in core.KEY_SIDES):
            self._migrate_legacy_key()
        state = core.read_state()
        recovered: str | None = None
        if state.get("active"):
            candidate = state.get("path") or state.get("last_session")
            if candidate and Path(candidate).exists():
                recovered = str(candidate)
            core.write_inactive_state(recovered or state.get("last_session"))
        elif state.get("last_session") and Path(str(state["last_session"])).exists():
            recovered = str(state["last_session"])
        if not recovered:
            sessions = core.list_sessions()
            if sessions:
                recovered = sessions[0]["path"]
        if recovered:
            self._set_session(recovered)

    def _migrate_legacy_key(self) -> None:
        """One-time migration from v0.1.x's single key file.

        Assign the old key only to the side(s) whose existing usage rows (or
        current DSH credential) match its fingerprint.  Never copy a DSH key
        into the QQ slot merely because the old UI had only one slot.
        """
        try:
            legacy = keystore.KeyStore(core.KEY_PATH).load()
        except Exception:
            return
        if not legacy:
            return
        fp = core.fingerprint(legacy)
        sides: set[str] = set()
        try:
            if dsh_log.current_dsh_keyfp().strip().lower() == fp:
                sides.add("dsh")
        except Exception:
            pass
        try:
            for meta in core.list_sessions():
                for row in core.read_turns(meta.get("path")):
                    if row.get("keyfp") == fp and row.get("source") in core.KEY_SIDES:
                        sides.add(str(row["source"]))
        except Exception:
            pass
        if not sides:
            sides.add("dsh")
        migrated_paths = []
        for side in sides:
            self.key_vars[side].set(legacy)
            try:
                self.key_stores[side].save(legacy)
                migrated_paths.append(side)
            except Exception:
                pass
        if migrated_paths:
            try:
                core.KEY_PATH.replace(core.KEY_PATH.with_name("key.dpapi.pre-v0.2.bak"))
            except OSError:
                pass

    def _set_session(self, path: str | Path | None) -> None:
        self.session_path = str(path) if path else None
        self.session_meta = _read_session_meta(self.session_path)
        self.all_turns = core.read_turns(self.session_path)
        self._file_sig = self._stat_sig()

    def _stat_sig(self) -> tuple[int, int] | None:
        if not self.session_path:
            return None
        try:
            st = os.stat(self.session_path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    # ---------- 界面 ----------
    def _build_ui(self) -> None:
        root = self.root
        root.title(f"{APP_TITLE} · {core.APP_NAME_EN}")
        root.configure(bg=BG)
        _screen_center(root, 1320, 950)
        root.minsize(1050, 850)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        outer = tk.Frame(root, bg=BG)
        outer.pack(fill="both", expand=True, padx=26, pady=(19, 13))

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side="left", anchor="w")
        tk.Label(title_box, text=APP_TITLE, bg=BG, fg=INK, font=self.font_title).pack(anchor="w")
        tk.Label(title_box, text=APP_SUBTITLE, bg=BG, fg=MUTED, font=self.font_sub).pack(anchor="w", pady=(3, 0))

        actions = tk.Frame(header, bg=BG)
        actions.pack(side="right", anchor="e", pady=(6, 0))
        self.start_btn = self._button(actions, "开始监听", self.start, primary=True)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.stop_btn = self._button(actions, "停止监听", self.stop)
        self.stop_btn.pack(side="left", padx=(0, 8))
        self.history_btn = self._button(actions, "历史场次", self.show_history)
        self.history_btn.pack(side="left")

        # 两侧各一把 Key，各管各的来源；同一个窗口同时显示两侧账目。
        keys_area = tk.Frame(outer, bg=BG)
        keys_area.pack(fill="x", pady=(16, 10))
        keys_area.columnconfigure(0, weight=1, uniform="keycol")
        keys_area.columnconfigure(1, weight=1, uniform="keycol")
        self.key_entries: dict[str, tk.Entry] = {}
        self.key_hints: dict[str, tk.Label] = {}
        self.side_stat_labels: dict[str, tk.Label] = {}
        for col, (side, title) in enumerate((
            ("dsh", "DSH 侧 · API Key"),
            ("qq", "QQ 侧（AstrBot）· API Key"),
        )):
            keycard = tk.Frame(keys_area, bg=CARD, highlightbackground=LINE, highlightthickness=1)
            keycard.grid(row=0, column=col, sticky="nsew", padx=((0, 8) if col == 0 else (8, 0)))
            top = tk.Frame(keycard, bg=CARD)
            top.pack(fill="x", padx=15, pady=(10, 0))
            tk.Label(top, text=title, bg=CARD, fg=INK, font=self.font_section).pack(side="left")
            self.key_hints[side] = tk.Label(top, text="", bg=CARD, fg=GOOD, font=self.font_small)
            self.key_hints[side].pack(side="right")
            row = tk.Frame(keycard, bg=CARD)
            row.pack(fill="x", padx=15, pady=(6, 3))
            entry = tk.Entry(
                row, textvariable=self.key_vars[side], show="•", font=("Microsoft YaHei UI", 11),
                bg="#fffdf7", fg=INK, insertbackground=INK, relief="flat",
                highlightthickness=1, highlightcolor=ACCENT, highlightbackground=LINE,
            )
            entry.pack(side="left", fill="x", expand=True, ipady=6)
            self.key_entries[side] = entry
            tk.Label(
                keycard, text="必填一侧或两侧 · 各管各的来源 · 本机 DPAPI 加密保存",
                bg=CARD, fg=MUTED, font=self.font_small, justify="left",
            ).pack(anchor="w", padx=15)
            self.side_stat_labels[side] = tk.Label(
                keycard, text="本侧可见：—", bg=CARD, fg=INK, font=self.font_row_bold,
                anchor="w", justify="left",
            )
            self.side_stat_labels[side].pack(anchor="w", fill="x", padx=15, pady=(3, 9))

        # 当前场次摘要
        stats = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        stats.pack(fill="x", pady=(0, 10))
        self.stat_labels: list[tk.Label] = []
        for i, title in enumerate(("两侧合计可见", "总 Token", "缓存命中率", "估算人民币（非账单）")):
            cell = tk.Frame(stats, bg=CARD)
            cell.pack(side="left", fill="both", expand=True, padx=(17 if i == 0 else 12), pady=8)
            tk.Label(cell, text=title, bg=CARD, fg=MUTED, font=self.font_small).pack(anchor="w")
            lab = tk.Label(cell, text="—", bg=CARD, fg=INK, font=self.font_stat)
            lab.pack(anchor="w")
            self.stat_labels.append(lab)
        self.stat_labels[3].config(fg=ACCENT)

        # 画布
        canvas_card = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        canvas_card.pack(fill="both", expand=True)
        canvas_top = tk.Frame(canvas_card, bg=CARD)
        canvas_top.pack(fill="x", padx=17, pady=(10, 0))
        tk.Label(canvas_top, text="本场逐轮明细", bg=CARD, fg=INK, font=self.font_section).pack(side="left")
        tk.Label(
            canvas_top, text="每轮一行 = 这一轮回复合并后的用量；未命中 + 命中 + 输出 = 总 Token",
            bg=CARD, fg=MUTED, font=self.font_small,
        ).pack(side="left", padx=(12, 0))
        tk.Checkbutton(
            canvas_top, text="自动滚到最新", variable=self.auto_scroll_var, bg=CARD,
            activebackground=CARD, fg=MUTED, selectcolor=CARD, font=self.font_small,
        ).pack(side="right")

        self.column_header = tk.Label(
            canvas_card,
            text="时间　·　来源　·　模型　·　未命中　·　命中　·　输出　·　总Token　·　命中率　·　估算人民币",
            bg="#f7f0e6", fg=MUTED, font=self.font_small, anchor="w", padx=13, pady=6,
        )
        self.column_header.pack(fill="x", padx=14, pady=(8, 0))

        view_wrap = tk.Frame(canvas_card, bg=CARD)
        view_wrap.pack(fill="both", expand=True, padx=3, pady=(0, 2))
        self.canvas = tk.Canvas(view_wrap, bg=CARD, highlightthickness=0, bd=0)
        self.vbar = ttk.Scrollbar(view_wrap, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=CARD)
        self._inner_window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # 页脚
        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(9, 0))
        left = tk.Frame(footer, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self.status_label = tk.Label(left, textvariable=self.status_var, bg=BG, fg=MUTED, font=self.font_small, anchor="w")
        self.status_label.pack(anchor="w")
        self.notice_label = tk.Label(left, textvariable=self.notice_var, bg=BG, fg=MUTED, font=self.font_small, anchor="w")
        self.notice_label.pack(anchor="w", pady=(2, 0))

        right = tk.Frame(footer, bg=BG)
        right.pack(side="right", anchor="e")
        # Pack the export controls before the flexible status text: on a
        # high-DPI 1320 px window the long status text must yield space to
        # both buttons instead of pushing "导出 JSON" off the window.
        left.pack_forget()
        right.pack_forget()
        right.pack(side="right", anchor="e")
        left.pack(side="left", fill="x", expand=True)
        tk.Label(right, text="仅导出当前画布内容", bg=BG, fg=MUTED, font=self.font_small).pack(side="left", padx=(0, 8))
        self.csv_btn = self._button(right, "导出 CSV", lambda: self.export("csv"))
        self.csv_btn.pack(side="left", padx=(0, 6))
        self.json_btn = self._button(right, "导出 JSON", lambda: self.export("json"))
        self.json_btn.pack(side="left")
        # 页脚先占住底部；窗口再矮也不会被挤没。随后把剩余高度留给画布。
        footer.pack_forget()
        canvas_card.pack_forget()
        footer.pack(side="bottom", fill="x", pady=(9, 0))
        canvas_card.pack(fill="both", expand=True)

    def _button(self, parent, text: str, command, primary: bool = False) -> tk.Button:
        if primary:
            bg, fg, active = ACCENT, "white", ACCENT_DARK
        else:
            bg, fg, active = CARD, INK, "#e9dfd0"
        return tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg, activebackground=active,
            activeforeground=("white" if primary else INK), relief="flat", bd=0,
            highlightthickness=1, highlightbackground=LINE, padx=14, pady=7,
            cursor="hand2", font=(FONT, 10), disabledforeground="#a69e93",
        )

    def _bind_events(self) -> None:
        for side in core.KEY_SIDES:
            self.key_vars[side].trace_add("write", self._on_key_changed)
            self.key_entries[side].bind("<Return>", lambda _e: self.start())
        self.root.bind("<MouseWheel>", self._on_mousewheel)
        self.root.bind("<Control-s>", lambda _e: self.export("csv"))
        self.canvas.bind("<Enter>", lambda _e: self.canvas.focus_set())

    def _on_canvas_configure(self, event) -> None:
        width = max(1, event.width)
        self.canvas.itemconfigure(self._inner_window, width=width)
        wrap = max(320, width - 34)
        for label in self._row_labels:
            label.configure(wraplength=wrap)

    def _on_mousewheel(self, event) -> None:
        try:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except Exception:
            pass

    # ---------- 状态 / 重绘 ----------
    def _keyfp(self, side: str) -> str:
        key = self.key_vars[side].get().strip()
        return core.fingerprint(key) if key else ""

    def _on_key_changed(self, *_args) -> None:
        if self._key_after is not None:
            try:
                self.root.after_cancel(self._key_after)
            except Exception:
                pass
        self._key_after = self.root.after(180, self._apply_key_filter)

    def _apply_key_filter(self) -> None:
        self._key_after = None
        for side in core.KEY_SIDES:
            key = self.key_vars[side].get().strip()
            try:
                if key:
                    self.key_stores[side].save(key)
                else:
                    self.key_stores[side].clear()
            except Exception:
                pass
        self._refresh_all()

    def _refresh_all(self) -> None:
        self.keyfps = {side: self._keyfp(side) for side in core.KEY_SIDES}
        self.visible_rows = core.filter_by_keys(self.all_turns, self.keyfps)
        self._render_rows()
        self._update_stats()
        self._update_controls()

    def _render_rows(self) -> None:
        if self._render_after is not None:
            try:
                self.root.after_cancel(self._render_after)
            except Exception:
                pass
            self._render_after = None
        for child in self.inner.winfo_children():
            child.destroy()
        self._row_labels = []
        if not self.visible_rows:
            hint = "这一场还没有填入的 Key 对应的用量记录。"
            if not self.session_path:
                hint = "还没有场次。在 DSH / QQ 侧填入各自的 API Key，点「开始监听」开第一场。"
            elif not any(self.key_vars[side].get().strip() for side in core.KEY_SIDES):
                hint = "填好 DSH 或 QQ 侧的 API Key 才能看账、筛账和导出。"
            tk.Label(
                self.inner, text=hint, bg=CARD, fg=MUTED, font=self.font_sub,
                pady=66, wraplength=900, justify="center",
            ).pack()
            self.canvas.yview_moveto(0)
            return

        for idx, r in enumerate(self.visible_rows):
            v = core.display_values(r)
            poor = float(r.get("hit_rate") or 0.0) < 0.30
            color = BAD if poor else INK
            row = tk.Frame(self.inner, bg=CARD)
            row.pack(fill="x", padx=13, pady=(9 if idx == 0 else 4, 3))
            line1 = (
                f"{idx + 1:>3}   {v['time']}    {v['source']}    {v['model']}    "
                f"未命中 {v['miss']}    命中 {v['hit']}"
            )
            calls_note = ""
            if int(r.get("calls") or 1) > 1:
                calls_note = f"    （合并 {int(r['calls'])} 次模型调用）"
            line2 = (
                f"      输出 {v['output']}    总Token {v['total']}    "
                f"命中率 {v['hit_rate']}    估算人民币 {v['cost']}{calls_note}"
            )
            lab1 = tk.Label(row, text=line1, bg=CARD, fg=color, font=self.font_row_bold, anchor="w", justify="left")
            lab1.pack(anchor="w", fill="x")
            lab2 = tk.Label(row, text=line2, bg=CARD, fg=color, font=self.font_row, anchor="w", justify="left")
            lab2.pack(anchor="w", fill="x", pady=(2, 0))
            self._row_labels.extend([lab1, lab2])
            sep = tk.Frame(self.inner, bg="#eee5d8", height=1)
            sep.pack(fill="x", padx=13, pady=(5, 0))
        self._row_labels = [w for w in self._row_labels if w.winfo_exists()]
        self.root.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        if self.auto_scroll_var.get():
            self.canvas.yview_moveto(1.0)
        else:
            self.canvas.yview_moveto(0.0)

    def _update_stats(self) -> None:
        s = core.summary(self.visible_rows)
        self.stat_labels[0].config(text=f"{s['turns']} 轮 / {s['calls']} 次")
        self.stat_labels[1].config(text=f"{s['total']:,}")
        self.stat_labels[2].config(text=f"{s['hit_rate'] * 100:.1f}%")
        if s["estimated_cost_cny"] is None:
            self.stat_labels[3].config(text="未全收录")
        else:
            self.stat_labels[3].config(text=f"¥{s['estimated_cost_cny']:.9f}")
        for side in core.KEY_SIDES:
            key = self.key_vars[side].get().strip()
            if key:
                self.key_hints[side].config(text=f"已填 · {self.keyfps[side][:12]}…", fg=GOOD)
            else:
                self.key_hints[side].config(text="未填 Key", fg=BAD)
            side_rows = [r for r in self.visible_rows if r.get("source") == side]
            side_s = core.summary(side_rows)
            if not key:
                text = "本侧未填 Key · 不显示"
            elif side_s["estimated_cost_cny"] is None:
                text = f"本侧 {side_s['turns']} 轮 · {side_s['total']:,} Token · 部分未定价"
            else:
                text = (f"本侧 {side_s['turns']} 轮 · {side_s['total']:,} Token · "
                        f"估算 ¥{side_s['estimated_cost_cny']:.9f}")
            self.side_stat_labels[side].config(text=text)

    def _update_controls(self) -> None:
        self.start_btn.config(state=("disabled" if self.active else "normal"))
        self.stop_btn.config(state=("normal" if self.active else "disabled"))
        self.history_btn.config(state=("disabled" if self.active else "normal"))
        for entry in self.key_entries.values():
            entry.config(state=("readonly" if False else "normal"))
        if self.active:
            start = float(self.session_meta.get("started_ts") or time.time())
            elapsed = max(0, int(time.time() - start))
            mins, secs = divmod(elapsed, 60)
            hours, mins = divmod(mins, 60)
            self.status_label.config(fg=GOOD)
            self.status_var.set(f"● 监听中 · {self.session_meta.get('started_at', '')[:19].replace('T', ' ')} 开始 · 已监听 {hours:02d}:{mins:02d}:{secs:02d}")
        else:
            self.status_label.config(fg=MUTED)
            if self.session_path:
                when = str(self.session_meta.get("started_at") or "")[:19].replace("T", " ")
                self.status_var.set(f"已停止 · 当前是 {when} 开始的场次；再点「开始监听」会新开一场（本场仍保留）。")
            else:
                self.status_var.set("尚未开始 · 填好 API Key 后点「开始监听」")

    def _tick(self) -> None:
        if self._closed:
            return
        if self.active:
            now = time.time()
            try:
                dsh_log.ingest_dsh(
                    self.session_path,
                    since_ts=float(self.session_meta.get("started_ts") or 0),
                    until_ts=now,
                    keyfp=self.keyfps["dsh"],
                )
            except Exception:
                pass
            try:
                core.ingest_inbox(self.session_path, since_ts=float(self.session_meta.get("started_ts") or 0))
            except Exception:
                pass
            sig = self._stat_sig()
            if sig != self._file_sig:
                self._file_sig = sig
                self.all_turns = core.read_turns(self.session_path)
                self._refresh_all()
            now = time.time()
            if now - self._last_heartbeat >= 10:
                self._last_heartbeat = now
                core.heartbeat_state()
            self._update_controls()
        self.root.after(500, self._tick)

    # ---------- 场次 ----------
    def start(self) -> None:
        if self.active:
            return
        keys = {side: self.key_vars[side].get().strip() for side in core.KEY_SIDES}
        if not any(keys.values()):
            messagebox.showwarning("还差 API Key", "先在 DSH 或 QQ 侧填入对应的 DeepSeek API Key，再点「开始监听」。")
            self.key_entries["dsh"].focus_set()
            return
        for side, key in keys.items():
            try:
                if key:
                    self.key_stores[side].save(key)
                else:
                    self.key_stores[side].clear()
            except Exception as exc:
                messagebox.showerror("Key 未能安全保存", f"没有开始监听。\n\n{exc}")
                return
        try:
            session = core.new_session()
        except Exception as exc:
            messagebox.showerror("开新场失败", str(exc))
            return
        self.session_meta = session
        self.session_path = session["path"]
        self.active = True
        self.all_turns = []
        self._file_sig = self._stat_sig()
        self._last_heartbeat = time.time()
        core.write_active_state(session, self.keyfps)
        self.notice_var.set("新的一场已经开始；旧场已保存，可在「历史场次」里找。")
        self._refresh_all()
        # 开新场先清画布（不给旧场内容留在当前画面）
        self.canvas.yview_moveto(0)

    def stop(self) -> None:
        if not self.active:
            return
        self.active = False
        # 最后收一次可能刚到的新数据
        try:
            dsh_log.ingest_dsh(
                self.session_path,
                since_ts=float(self.session_meta.get("started_ts") or 0),
                until_ts=time.time(),
                keyfp=self.keyfps["dsh"],
                include_open=True,
            )
        except Exception:
            pass
        try:
            core.ingest_inbox(self.session_path, since_ts=float(self.session_meta.get("started_ts") or 0))
        except Exception:
            pass
        self.all_turns = core.read_turns(self.session_path)
        core.write_inactive_state(self.session_path)
        core.end_session_file(self.session_path)
        self.notice_var.set("已停止记录。当前画布保留，可继续筛选、导出或打开历史场次。")
        self._refresh_all()

    def show_history(self) -> None:
        if self.active:
            return
        sessions = core.list_sessions()
        top = tk.Toplevel(self.root)
        top.title("历史场次")
        top.configure(bg=BG)
        top.transient(self.root)
        top.grab_set()
        _screen_center(top, 700, 430)
        tk.Label(top, text="历史场次", bg=BG, fg=INK, font=self.font_h).pack(anchor="w", padx=18, pady=(16, 2))
        tk.Label(top, text="点选一场后按「打开这一场」。打开只读历史，不会开始记录。", bg=BG, fg=MUTED, font=self.font_small).pack(anchor="w", padx=18)
        box = tk.Frame(top, bg=BG)
        box.pack(fill="both", expand=True, padx=18, pady=12)
        lb = tk.Listbox(box, bg=CARD, fg=INK, font=self.font_sub, relief="flat", highlightthickness=1, highlightbackground=LINE, activestyle="none")
        sb = ttk.Scrollbar(box, orient="vertical", command=lb.yview)
        lb.configure(yscrollcommand=sb.set)
        lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        items: list[str] = []
        for m in sessions:
            when = str(m.get("started_at") or "")[:19].replace("T", " ")
            label = f"{when}     {m.get('turns', 0)} 轮     {m.get('total_tokens', 0):,} Token"
            lb.insert("end", label)
            items.append(m["path"])
        if not items:
            lb.insert("end", "还没有历史场次。")
        for i, m in enumerate(sessions):
            if m["path"] == self.session_path:
                lb.selection_set(i)
                lb.see(i)

        def open_selected() -> None:
            cur = lb.curselection()
            if not cur or cur[0] >= len(items):
                return
            self._set_session(items[cur[0]])
            self.notice_var.set("已打开历史场次；当前只有点「开始监听」才会开始记录新的一场上。")
            self._refresh_all()
            top.grab_release()
            top.destroy()

        lb.bind("<Double-Button-1>", lambda _e: open_selected())
        bottom = tk.Frame(top, bg=BG)
        bottom.pack(fill="x", padx=18, pady=(0, 14))
        self._button(bottom, "关闭", lambda: (top.grab_release(), top.destroy())).pack(side="right")
        self._button(bottom, "打开这一场", open_selected, primary=True).pack(side="right", padx=(0, 8))

    # ---------- 导出 ----------
    def export(self, fmt: str) -> None:
        fmt = fmt.lower()
        if fmt not in ("csv", "json"):
            return
        rows = list(self.visible_rows)
        if not rows:
            messagebox.showinfo("没有可导出的记录", "当前画布没有可见记录，暂不导出。")
            return
        try:
            core.EXPORT_DIR.mkdir(exist_ok=True)
        except OSError:
            pass
        stamp = time.strftime("%Y%m%d_%H%M%S")
        default_name = f"查账_{stamp}.{fmt}"
        filetypes = [("CSV 文件", "*.csv")] if fmt == "csv" else [("JSON 文件", "*.json")]
        path = filedialog.asksaveasfilename(
            parent=self.root, title="导出当前画布", initialdir=str(core.EXPORT_DIR),
            initialfile=default_name, defaultextension="." + fmt, filetypes=filetypes,
        )
        if not path:
            return
        if not str(path).lower().endswith("." + fmt):
            path = str(path) + "." + fmt
        try:
            if fmt == "csv":
                data = core.export_csv_bytes(rows)
            else:
                data = core.export_json_bytes(rows, session_path=self.session_path)
            Path(path).write_bytes(data)
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))
            return
        self.notice_var.set(f"已导出 {len(rows)} 轮（仅当前画布所见） → {path}")
        messagebox.showinfo("已导出", f"已导出 {len(rows)} 轮，和当前画布完全一致。\n\n{path}")

    # ---------- 关闭 ----------
    def _on_close(self) -> None:
        if self._closed:
            return
        try:
            if self.active:
                self.stop()
            else:
                for side in core.KEY_SIDES:
                    key = self.key_vars[side].get().strip()
                    if key:
                        self.key_stores[side].save(key)
                    else:
                        self.key_stores[side].clear()
        except Exception:
            pass
        self._closed = True
        try:
            self.root.destroy()
        except Exception:
            pass


def main() -> int:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    guard = _single_instance_lock()
    root = tk.Tk()
    if guard is None:
        root.withdraw()
        messagebox.showinfo(APP_TITLE, "查账台已经在运行。看一下任务栏里的窗口。")
        root.destroy()
        return 0
    try:
        SidecarApp(root)
        root.mainloop()
    except Exception:
        import traceback
        try:
            messagebox.showerror(APP_TITLE, "程序启动失败：\n\n" + traceback.format_exc())
        except Exception:
            pass
        raise
    finally:
        # guard 的 ctypes handle 一直保留到这个进程退出即可。
        _ = guard
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

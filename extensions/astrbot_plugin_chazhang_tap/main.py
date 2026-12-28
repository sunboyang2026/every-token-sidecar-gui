"""查帐每一笔 / EveryToken Sidecar GUI · AstrBot 只读旁路观测插件。

装在 AstrBot 进程内：
- patch httpx / httpx2 的 AsyncClient.send，只读观察每次 chat/completions 的 usage；
- on_waiting_llm_request 开轮 → after_message_sent 收尾成“一轮一行”；
- 不更改 route、不改变请求/响应、不阻断异常、不保存 prompt/回复正文。
"""

from __future__ import annotations

import astrbot.api.star as star
from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter

from .tap import Observer, detach_http_tap, http_tap_status, install_http_tap


class ChazhangTapPlugin(star.Star):
    """只读观测插件：插件加载即装 HTTP 旁路，每次 on_waiting 开轮。"""

    def __init__(self, context: star.Context, config=None) -> None:
        super().__init__(context)
        self.config = config
        self.observer = None
        self._install()

    def _install(self) -> None:
        try:
            if self.observer is None:
                self.observer = Observer()
            report = install_http_tap(self.observer)
            logger.info(
                "[chazhang_tap] ready=%s inbox=%s fallback_sec=%s",
                report,
                getattr(self.observer, "inbox_path", ""),
                getattr(self.observer, "fallback_sec", 0),
            )
        except Exception as exc:  # 观测失败不能拖垮 AstrBot
            logger.warning("[chazhang_tap] install failed: %s", type(exc).__name__)

    async def initialize(self) -> None:
        if self.observer is None:
            self._install()
        try:
            logger.info("[chazhang_tap] http status=%s", http_tap_status())
        except Exception:
            pass

    async def terminate(self) -> None:
        try:
            obs = self.observer
            if obs is not None:
                obs.shutdown()
                detach_http_tap(obs)
            logger.info("[chazhang_tap] detached; last http status=%s", http_tap_status())
        except Exception as exc:
            logger.warning("[chazhang_tap] terminate failed: %s", type(exc).__name__)

    # 优先级 900000：早于 private_companion 的 on_waiting(-1000000) 开轮，
    # 从而把它 intake 阶段与 core 回复阶段的所有模型调用归到同一 turn。
    @filter.on_waiting_llm_request(priority=900000)
    async def chazhang_open_turn(self, event: AstrMessageEvent) -> None:
        try:
            obs = self.observer
            if obs is not None:
                obs.open_turn(event)
        except Exception as exc:
            logger.warning("[chazhang_tap] open_turn failed: %s", type(exc).__name__)

    @filter.on_llm_response()
    async def chazhang_arm_fallback(self, event: AstrMessageEvent, response=None) -> None:
        try:
            obs = self.observer
            if obs is not None:
                obs.arm_fallback(event)
        except Exception as exc:
            logger.warning("[chazhang_tap] arm_fallback failed: %s", type(exc).__name__)

    # 优先级 -1000000：晚于 private_companion 的 after_message_sent(1000000) 收尾。
    @filter.after_message_sent(priority=-1000000)
    async def chazhang_close_turn(self, event: AstrMessageEvent) -> None:
        try:
            obs = self.observer
            if obs is not None:
                obs.close_turn(event, reason="after_message_sent")
        except Exception as exc:
            logger.warning("[chazhang_tap] close_turn failed: %s", type(exc).__name__)

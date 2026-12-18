"""Small UI helpers: progress bars and a paced, flood-safe status message."""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from telegram import LinkPreviewOptions, Message, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)
DIVIDER = "━━━━━━━━━━━━━━━"


def bar(done: int, total: int, width: int = 8) -> str:
    total = max(total, 1)
    filled = round(width * done / total)
    return "▰" * filled + "▱" * (width - filled)


def progress_text(title: str, done: int, total: int) -> str:
    pct = int(100 * done / max(total, 1))
    return f"{title}\n<code>{bar(done, total)}</code> {pct}%"


class StatusMessage:
    """A message that is edited through animation frames.

    Every frame stays visible for at least MIN_GAP seconds, which both gives the
    animation a smooth feel and keeps edits under Telegram's flood limits.
    """

    MIN_GAP = 0.8

    def __init__(self, update: Update) -> None:
        self._update = update
        self.message: Optional[Message] = None
        self._last = 0.0

    async def start(self, text: str) -> None:
        self.message = await self._update.effective_message.reply_text(
            text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW
        )
        self._last = time.monotonic()

    async def _pace(self) -> None:
        wait = self.MIN_GAP - (time.monotonic() - self._last)
        if wait > 0:
            await asyncio.sleep(wait)

    async def frame(self, text: str) -> None:
        if self.message is None:
            return
        await self._pace()
        await self._edit(text)

    async def finish(self, text: str) -> None:
        if self.message is None:
            await self._update.effective_message.reply_text(
                text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW
            )
            return
        await self._pace()
        await self._edit(text)

    async def _edit(self, text: str) -> None:
        try:
            await self.message.edit_text(
                text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW
            )
        except BadRequest as exc:
            if "not modified" not in str(exc).lower():
                raise
        except TelegramError:
            pass
        self._last = time.monotonic()
